#!/usr/bin/env python3

import gi
import subprocess
import threading
import time
from enum import Enum
from dataclasses import dataclass
import queue
from typing import List, Callable, Optional


gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, GLib, Pango, GObject, Gdk
from simple_localization_manager import get_localization_manager
_ = get_localization_manager().get_text

class InstallationState(Enum):
    """Enumeration of installation states."""
    IDLE = "idle"
    RUNNING = "running"
    SUCCESS = "success"
    ERROR = "error"
    CANCELLED = "cancelled"

@dataclass
class InstallationStep:
    """Data class representing a single installation step."""
    label: str
    command: List[str]
    description: str = ""
    weight: float = 1.0  # Weight for progress calculation
    critical: bool = True  # If True, failure stops installation
    
class InstallationWidget(Gtk.Box):
    """
    A GTK widget for displaying installation progress with detailed logging.
    Executes shell commands sequentially with progress tracking.
    """
    
    __gsignals__ = {
        'installation-complete': (GObject.SignalFlags.RUN_FIRST, None, ()),
        'installation-error': (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        'installation-cancelled': (GObject.SignalFlags.RUN_FIRST, None, ()),
    }

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.set_orientation(Gtk.Orientation.VERTICAL)
        self.set_spacing(20)
        self.set_margin_top(15)
        self.set_margin_bottom(15)

        
        # State tracking
        self.state = InstallationState.IDLE
        self.current_step = 0
        self.installation_steps: List[InstallationStep] = []
        self.installation_thread = None
        self.should_cancel = False
        self.show_details = False
        self.log_buffer = []
        self.output_queue = queue.Queue()
        self.start_time = None
        
        # Callbacks
        self.on_complete_callback: Optional[Callable] = None
        self.on_error_callback: Optional[Callable] = None
        
        # Build UI
        self._build_ui()
        
        # Setup CSS
        self.setup_css()

    def setup_css(self):
        """Setup CSS styling for buttons"""
        css_provider = Gtk.CssProvider()
        css_data = """
        .back_button {
            border-radius: 20px;
            font-weight: bold;
            font-size: 1em;
            transition: all 0.3s cubic-bezier(0.4, 0, 0.2, 1);
            text-shadow: 0 1px 2px rgba(0,0,0,0.1);
        }
        
        .back_button:hover {
            transform: translateY(-2px);
            box-shadow: 0 4px 15px alpha(@theme_bg_color, 0.3);
        }
        
        .back_button:active {
            transform: translateY(0px);
        }

        .continue_button {
            border-radius: 20px;
            font-weight: bold;
            font-size: 1em;
            transition: all 0.3s cubic-bezier(0.4, 0, 0.2, 1);
            text-shadow: 0 1px 2px rgba(0,0,0,0.1);
        }
        
        .continue_button:hover {
            transform: translateY(-2px);
            box-shadow: 0 4px 15px alpha(@accent_color, 0.3);
        }
        
        .continue_button:active {
            transform: translateY(0px);
        }
        
        @keyframes pulse {
            0% { transform: scale(1); }
            50% { transform: scale(1.05); }
            100% { transform: scale(1); }
        }
        
        .pulse-animation {
            animation: pulse 2s ease-in-out infinite;
        }
        """
        css_provider.load_from_data(css_data.encode())
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    
    def _build_ui(self):
        """Build the modernized user interface."""
        localization_manager = get_localization_manager()
        
        # --- Main Container ---
        # We use a clamp to keep things centered and readable
        clamp = Adw.Clamp(maximum_size=800)
        clamp.set_vexpand(True)
        self.append(clamp)
        
        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        main_box.set_margin_top(20)
        main_box.set_margin_bottom(20)
        clamp.set_child(main_box)
        
        # --- Status Header (Icon + Title + Description) ---
        header_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        header_box.set_halign(Gtk.Align.CENTER)
        main_box.append(header_box)
        
        # Large Status Icon
        self.status_icon = Gtk.Image.new_from_icon_name("system-run-symbolic")
        self.status_icon.set_pixel_size(64)
        self.status_icon.add_css_class('accent')
        self.status_icon.set_halign(Gtk.Align.CENTER)
        header_box.append(self.status_icon)
        
        # Title
        self.title = Gtk.Label()
        self.title.set_markup(f'<span size="xx-large" weight="bold">{localization_manager.get_text("Installing System")}</span>')
        self.title.set_halign(Gtk.Align.CENTER)
        self.title.add_css_class('title-1')
        header_box.append(self.title)
        
        # Spinner (centered below title)
        self.spinner = Gtk.Spinner()
        self.spinner.set_size_request(32, 32)
        self.spinner.set_halign(Gtk.Align.CENTER)
        header_box.append(self.spinner)
        
        # Description / Current Step
        self.operation_label = Gtk.Label(label="Preparing installation...")
        self.operation_label.set_halign(Gtk.Align.CENTER)
        self.operation_label.set_wrap(True)
        self.operation_label.set_justify(Gtk.Justification.CENTER)
        self.operation_label.add_css_class('heading') 
        header_box.append(self.operation_label)
        
        self.step_description = Gtk.Label(label="Please wait while the system prepares for installation")
        self.step_description.set_halign(Gtk.Align.CENTER)
        self.step_description.set_wrap(True)
        self.step_description.set_justify(Gtk.Justification.CENTER)
        self.step_description.add_css_class('body')
        self.step_description.add_css_class('dim-label')
        header_box.append(self.step_description)
        
        # --- Progress Section ---
        progress_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        progress_box.set_margin_start(40)
        progress_box.set_margin_end(40)
        main_box.append(progress_box)
        
        self.progress_bar = Gtk.ProgressBar()
        progress_box.append(self.progress_bar)
        
        meta_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        meta_box.set_halign(Gtk.Align.CENTER)
        progress_box.append(meta_box)
        
        self.step_counter = Gtk.Label(label="Step 0 of 0")
        self.step_counter.add_css_class('dim-label')
        # meta_box.append(self.step_counter) # Optional: Hide if too cluttered
        
        self.time_label = Gtk.Label(label="Elapsed time: 00:00")
        self.time_label.add_css_class('numeric')
        self.time_label.add_css_class('dim-label')
        meta_box.append(self.time_label)

        # --- Terminal / Details Section ---
        details_expander = Adw.ExpanderRow() # Use ExpanderRow for modern look? No, standard reveal is better for custom content
        
        details_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        main_box.append(details_box)
        
        self.toggle_details_btn = Gtk.Button(label=_("View Installation Log"))
        self.toggle_details_btn.set_halign(Gtk.Align.CENTER)
        self.toggle_details_btn.add_css_class('back_button')
        self.toggle_details_btn.set_size_request(180, 50)
        self.toggle_details_btn.connect("clicked", self._on_toggle_details)
        
        # Add hover effects
        details_hover = Gtk.EventControllerMotion()
        details_hover.connect("enter", lambda c, x, y: self.toggle_details_btn.add_css_class("pulse-animation"))
        details_hover.connect("leave", lambda c: self.toggle_details_btn.remove_css_class("pulse-animation"))
        self.toggle_details_btn.add_controller(details_hover)
        
        details_box.append(self.toggle_details_btn)
        
        self.details_revealer = Gtk.Revealer()
        self.details_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        details_box.append(self.details_revealer)
        
        terminal_frame = Gtk.Frame()
        terminal_frame.add_css_class('view') # Adwaita view style
        self.details_revealer.set_child(terminal_frame)
        
        self.scrolled_window = Gtk.ScrolledWindow()
        self.scrolled_window.set_min_content_height(150)
        self.scrolled_window.set_max_content_height(300)
        self.scrolled_window.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        terminal_frame.set_child(self.scrolled_window)
        
        self.terminal_view = Gtk.TextView()
        self.terminal_view.set_editable(False)
        self.terminal_view.set_monospace(True)
        self.terminal_view.set_wrap_mode(Gtk.WrapMode.CHAR)
        self.terminal_view.set_left_margin(12)
        self.terminal_view.set_right_margin(12)
        self.terminal_view.set_top_margin(12)
        self.terminal_view.set_bottom_margin(12)
        
        self.terminal_buffer = self.terminal_view.get_buffer()
        self.terminal_view.add_css_class('console') # Custom or adwaita class
        
        # Create tags
        self.terminal_buffer.create_tag("command", weight=Pango.Weight.BOLD, foreground="#62a0ea") # Blue
        self.terminal_buffer.create_tag("success", foreground="#57e389") # Green
        self.terminal_buffer.create_tag("error", foreground="#ff7b63") # Red
        self.terminal_buffer.create_tag("info", foreground="#f6d32d") # Yellow
        
        self.scrolled_window.set_child(self.terminal_view)
        
        # --- Action Buttons ---
        button_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=20)
        button_box.set_halign(Gtk.Align.CENTER)
        button_box.set_margin_top(12)
        main_box.append(button_box)
        
        self.btn_cancel = Gtk.Button(label="Cancel Installation")
        self.btn_cancel.add_css_class('destructive-action') # Keeping destructive for color, but maybe should use back_button shape? 
        # Actually user wants same styling. Let's add back_button class to get shape/font, but keep destructive-action for color if they compose well.
        # Adwaita destructive-action usually overrides stuff. 
        # I will use back_button class primarily but maybe keep destructive-action for red color.
        # Or better -> Just use the same pill/action style but with our classes.
        self.btn_cancel.add_css_class('back_button') 
        self.btn_cancel.set_size_request(180, 50) # Slightly wider for text
        self.btn_cancel.connect("clicked", self._on_cancel_clicked)
        
        # Add hover effects to cancel button
        cancel_hover = Gtk.EventControllerMotion()
        cancel_hover.connect("enter", lambda c, x, y: self.btn_cancel.add_css_class("pulse-animation"))
        cancel_hover.connect("leave", lambda c: self.btn_cancel.remove_css_class("pulse-animation"))
        self.btn_cancel.add_controller(cancel_hover)
        
        button_box.append(self.btn_cancel)
        
        self.btn_continue = Gtk.Button(label="Restart Computer")
        self.btn_continue.add_css_class('suggested-action')
        self.btn_continue.add_css_class('continue_button')
        self.btn_continue.set_size_request(180, 50) # Slightly wider for text
        self.btn_continue.set_visible(False)
        self.btn_continue.connect("clicked", self._on_continue_clicked)

        # Add hover effects to continue button
        continue_hover = Gtk.EventControllerMotion()
        continue_hover.connect("enter", lambda c, x, y: self.btn_continue.add_css_class("pulse-animation"))
        continue_hover.connect("leave", lambda c: self.btn_continue.remove_css_class("pulse-animation"))
        self.btn_continue.add_controller(continue_hover)

        button_box.append(self.btn_continue)
        
        # Start timer update
        GLib.timeout_add(1000, self._update_timer)

    
    def start_installation(self, loop_device="/dev/loop0"):
        """Delegate installation to the ArchOS offline backend."""
        if self.state == InstallationState.RUNNING:
            return
        steps = [
            InstallationStep(
                label="Installing ArchOS offline",
                command=["sudo", "/usr/share/archos-installer/archos-bridge"],
                description="Installing from the local repository on the ISO",
                weight=1.0,
                critical=True,
            )
        ]
        self.installation_steps = steps
        
        self.state = InstallationState.RUNNING
        self.current_step = 0
        self.should_cancel = False
        self.start_time = time.time()
        self.log_buffer.clear()
        
        # Clear terminal
        self.terminal_buffer.set_text("")
        
        # Update UI
        self.btn_cancel.set_sensitive(True)
        self.btn_continue.set_visible(False)
        localization_manager = get_localization_manager()
        self.title.set_markup(f'<span size="xx-large" weight="bold">{localization_manager.get_text("Installing System")}</span>')

        
        # Start installation thread
        self.spinner.start()
        # Start queue processing (100ms interval)
        GLib.timeout_add(100, self._process_terminal_queue)
        
        self.installation_thread = threading.Thread(target=self._run_installation)
        self.installation_thread.daemon = True
        self.installation_thread.start()

    
    def _run_installation(self):
        """Run the installation process in a separate thread."""
        total_weight = sum(step.weight for step in self.installation_steps)
        # Guard against an empty or zero-weight step list so progress
        # calculation below never divides by zero.
        if total_weight <= 0:
            total_weight = 1.0
        completed_weight = 0.0
        
        for i, step in enumerate(self.installation_steps):
            if self.should_cancel:
                GLib.idle_add(self._on_installation_cancelled)
                return
            
            self.current_step = i
            
            # Update UI
            GLib.idle_add(self._update_step_info, step, i)
            
            # Log command execution - PUSH TO QUEUE
            self.output_queue.put((f"$ {' '.join(step.command)}", "command"))
            
            try:
                # Execute command.
                # encoding+errors="replace" guards against non-UTF-8 bytes in
                # tool output (e.g. efibootmgr EFI device-path data) that
                # would otherwise raise UnicodeDecodeError and abort the step.
                process = subprocess.Popen(
                    step.command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                )

                # Drain stderr on a dedicated thread.
                def _drain_stderr(proc=process):
                    try:
                        for line in proc.stderr:
                            self.output_queue.put((line.rstrip(), "error"))
                    except Exception:
                        pass

                stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
                stderr_thread.start()

                # Read stdout in real-time
                while True:
                    if self.should_cancel:
                        process.terminate()
                        GLib.idle_add(self._on_installation_cancelled)
                        return

                    output = process.stdout.readline()
                    if output:
                        self.output_queue.put((output.rstrip(), None))
                        continue

                    # readline() returns "" only at EOF.
                    if process.poll() is not None:
                        break

                process.wait()
                stderr_thread.join(timeout=5)

                # Check return code
                if process.returncode != 0:
                    if step.critical:
                        error_msg = f"Step failed: {step.label} (exit code: {process.returncode})"
                        self.output_queue.put((error_msg, "error"))
                        GLib.idle_add(self._on_installation_error, error_msg)
                        return
                    else:
                        warning_msg = f"Warning: Non-critical step failed: {step.label}"
                        self.output_queue.put((warning_msg, "info"))
                else:
                    self.output_queue.put((f"✓ {step.label} completed successfully", "success"))
                
            except Exception as e:
                error_msg = f"Error executing step '{step.label}': {str(e)}"
                self.output_queue.put((error_msg, "error"))
                if step.critical:
                    GLib.idle_add(self._on_installation_error, error_msg)
                    return
            
            # Update progress (Finalize step)
            completed_weight += step.weight
            progress = completed_weight / total_weight
            GLib.idle_add(self._update_progress, progress)
            
            # Reduced delay
            time.sleep(0.1)
        
        # Installation complete
        GLib.idle_add(self._on_installation_complete)
    
    def _update_step_info(self, step: InstallationStep, index: int):
        """Update the UI with current step information."""
        localization_manager = get_localization_manager()
        self.operation_label.set_markup(f'<span size="large" weight="bold">{localization_manager.get_text(step.label)}</span>')
        self.step_description.set_text(localization_manager.get_text(step.description))
        self.step_counter.set_text(f"{localization_manager.get_text('Step')} {index + 1} {localization_manager.get_text('of')} {len(self.installation_steps)}")
        return False
    
    def _update_progress(self, progress: float):
        """Update the target progress for the progress bar."""
        self.target_progress = progress
        # Start animation if not running
        if not hasattr(self, '_progress_timer_id') or self._progress_timer_id is None:
             self._progress_timer_id = GLib.timeout_add(16, self._animate_progress) # ~60 FPS
        return False
    
    def _animate_progress(self):
        """Smoothly interpolate progress bar to target value."""
        current_progress = self.progress_bar.get_fraction()
        
        # Calculate diff
        diff = self.target_progress - current_progress
        
        # If very close, just snap and stop
        if abs(diff) < 0.001:
            self.progress_bar.set_fraction(self.target_progress)
            self.progress_bar.set_text(f"{int(self.target_progress * 100)}%")
            self._progress_timer_id = None
            return False # Stop timer
            
        # Interpolate: Move 10% of the remaining distance per frame, or at least 0.001
        step = diff * 0.1
        if abs(step) < 0.001:
            step = 0.001 if diff > 0 else -0.001
            
        new_progress = current_progress + step
        
        # Clamp to target if we overshot
        if (diff > 0 and new_progress > self.target_progress) or \
           (diff < 0 and new_progress < self.target_progress):
           new_progress = self.target_progress
           
        self.progress_bar.set_fraction(new_progress)
        self.progress_bar.set_text(f"{int(new_progress * 100)}%")
        
        return True # Continue timer
    
    
    def _process_terminal_queue(self):
        """Process buffered terminal output in batches to prevent UI lag."""
        if self.output_queue.empty():
            return True 
            
        lines_to_add = []
        try:
            for _ in range(500):
                item = self.output_queue.get_nowait()
                lines_to_add.append(item)
        except queue.Empty:
            pass
                
        if not lines_to_add:
            return True
        
        # Smart Autoscroll Check
        # Check if we are at the bottom BEFORE adding new content
        v_adj = self.scrolled_window.get_vadjustment()
        distance_from_bottom = v_adj.get_upper() - v_adj.get_value() - v_adj.get_page_size()
        # Epsilon of 1.0 ensures slight floating point differences don't break logic
        should_scroll = distance_from_bottom < 50.0 # Tolerance of 50px
            
        # Bulk insert
        end_iter = self.terminal_buffer.get_end_iter()
        for text, tag in lines_to_add:
             if tag:
                 self.terminal_buffer.insert_with_tags_by_name(end_iter, text + "\n", tag)
             else:
                 self.terminal_buffer.insert(end_iter, text + "\n")
             self.log_buffer.append(text)
                 
        # Scroll ONLY if we were already at the bottom
        if should_scroll:
            GLib.idle_add(self._scroll_to_bottom)
        
        return True 
        
    def _scroll_to_bottom(self):
        """Scroll terminal to bottom."""
        adj = self.scrolled_window.get_vadjustment()
        adj.set_value(adj.get_upper() - adj.get_page_size())
        return False 
        
    def _append_to_terminal(self, text: str, tag: Optional[str]):
        """Legacy method: direct append (kept for non-threaded calls if any)."""
        self.output_queue.put((text, tag))
        return False
    
    def _update_timer(self):
        """Update the elapsed time display."""
        if self.state == InstallationState.RUNNING and self.start_time:
            elapsed = int(time.time() - self.start_time)
            minutes = elapsed // 60
            seconds = elapsed % 60
            localization_manager = get_localization_manager()
            self.time_label.set_text(f"{localization_manager.get_text('Elapsed time')}: {minutes:02d}:{seconds:02d}")
        
        return True  # Continue timer
    
    def _on_toggle_details(self, button):
        """Toggle the details view."""
        localization_manager = get_localization_manager()
        self.show_details = not self.show_details
        self.details_revealer.set_reveal_child(self.show_details)
        self.toggle_details_btn.set_label(
            localization_manager.get_text("Hide Details") if self.show_details 
            else localization_manager.get_text("Show Details")
        )
    
    def _on_cancel_clicked(self, button):
        """Handle cancel button click."""
        if self.state != InstallationState.RUNNING:
            return
        
        # Show confirmation dialog
        dialog = Adw.MessageDialog(
            transient_for=self.get_root(),
            heading="Cancel Installation?",
            body="Are you sure you want to cancel the installation? This may leave your system in an incomplete state."
        )
        dialog.add_response("cancel", "Keep Installing")
        dialog.add_response("stop", "Cancel Installation")
        dialog.set_response_appearance("stop", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", self._on_cancel_confirmed)
        dialog.present()
    
    def _on_cancel_confirmed(self, dialog, response):
        """Handle cancel confirmation."""
        if response == "stop":
            self.should_cancel = True
            self.btn_cancel.set_sensitive(False)
            localization_manager = get_localization_manager()
            self.operation_label.set_markup(f'<b>{localization_manager.get_text("Cancelling installation...")}</b>')
    
    def _on_continue_clicked(self, button):
        """Handle continue button click."""
        if self.state in (InstallationState.ERROR, InstallationState.CANCELLED):
            root = self.get_root()
            if root is not None:
                root.close()
            return
        if self.on_complete_callback:
            self.on_complete_callback()
    
    def _on_installation_complete(self):
        """Handle successful installation completion."""
        self.state = InstallationState.SUCCESS
        self.title.set_markup('<span size="xx-large" weight="bold">Installation Complete!</span>')
        self.operation_label.set_markup('<b>System installed successfully</b>')
        self.step_description.set_text("Your system has been installed and is ready to use.")
        self.progress_bar.set_fraction(1.0)
        self.progress_bar.set_text("100%")
        
        # Update buttons
        self.btn_cancel.set_visible(False)
        self.btn_continue.set_visible(True)
        self.btn_continue.set_sensitive(True)
        self.btn_continue.set_label("Finish")
        
        # Add success message to terminal
        self._append_to_terminal("\n" + "="*50, "success")
        self._append_to_terminal("INSTALLATION COMPLETED SUCCESSFULLY!", "success")
        self._append_to_terminal("="*50, "success")
        
        # Emit the signal
        self.emit('installation-complete')
        
        if self.on_complete_callback:
            self.on_complete_callback()
            
        self.spinner.stop()
        self.status_icon.set_from_icon_name("emblem-ok-symbolic")
        self.status_icon.remove_css_class('accent')
        self.status_icon.add_css_class('success')
        
        return False


        

    
    def _on_installation_error(self, error_msg: str):
        """Handle installation error."""
        self.state = InstallationState.ERROR
        localization_manager = get_localization_manager()
        self.title.set_markup(f'<span size="xx-large" weight="bold">{localization_manager.get_text("Installation Failed")}</span>')
        self.operation_label.set_markup(f'<b>{localization_manager.get_text("An error occurred during installation")}</b>')
        self.step_description.set_text(error_msg)

        self.btn_cancel.set_visible(False)
        self.btn_continue.set_visible(True)
        self.btn_continue.set_sensitive(True)
        self.btn_continue.set_label(localization_manager.get_text("Close"))
        
        # Show error dialog
        dialog = Adw.MessageDialog(
            transient_for=self.get_root(),
            heading=localization_manager.get_text("Installation Failed"),
            body=f"{localization_manager.get_text('The installation could not be completed.')}\n\n{localization_manager.get_text('Error')}: {error_msg}\n\n{localization_manager.get_text('Please check the details for more information.')}"
        )
        dialog.add_response("ok", localization_manager.get_text("OK"))
        dialog.present()
        
        if self.on_error_callback:
            self.on_error_callback(error_msg)
            
        self.spinner.stop()
        self.status_icon.set_from_icon_name("dialog-error-symbolic")
        self.status_icon.remove_css_class('accent')
        self.status_icon.add_css_class('error')
        
        return False
    
    def _on_installation_cancelled(self):
        """Handle installation cancellation."""
        self.state = InstallationState.CANCELLED
        localization_manager = get_localization_manager()
        self.title.set_markup(f'<span size="xx-large" weight="bold">{localization_manager.get_text("Installation Cancelled")}</span>')
        self.operation_label.set_markup(f'<b>{localization_manager.get_text("Installation was cancelled by user")}</b>')
        self.step_description.set_text(localization_manager.get_text("The installation process was interrupted."))

        # Keep a Close button visible so the user has a clear way out.
        self.btn_cancel.set_visible(False)
        self.btn_continue.set_visible(True)
        self.btn_continue.set_sensitive(True)
        self.btn_continue.set_label(localization_manager.get_text("Close"))

        self._append_to_terminal(f"\n{localization_manager.get_text('Installation cancelled by user.')}", "info")

        self.spinner.stop()
        self.status_icon.set_from_icon_name("process-stop-symbolic")

        return False

    def get_installation_log(self) -> List[str]:
        """Get the complete installation log."""
        return self.log_buffer.copy()
    
    def save_log_to_file(self, filepath: str):
        """Save the installation log to a file."""
        try:
            with open(filepath, 'w') as f:
                f.write('\n'.join(self.log_buffer))
            return True
        except Exception as e:
            print(f"Error saving log: {e}")
            return False
