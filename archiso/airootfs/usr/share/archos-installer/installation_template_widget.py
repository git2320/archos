#!/usr/bin/env python3

import os
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw, GLib, GObject, Gdk
from simple_localization_manager import get_localization_manager
from custom_partitioning_dialog import CustomPartitioningDialog, detect_storage
_ = get_localization_manager().get_text

class InstallationTemplateWidget(Gtk.Box):
    """
    A GTK widget for choosing the target disk for an automatic wipe install or
    opening the declarative custom partitioning dialog.
    """

    __gsignals__ = {
        'template-selected': (GObject.SignalFlags.RUN_FIRST, None, (str, object)),
        'continue-to-next-page': (GObject.SignalFlags.RUN_FIRST, None, ())
    }

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        get_localization_manager().register_widget(self)

        self.set_orientation(Gtk.Orientation.VERTICAL)
        self.set_spacing(0)

        # State tracking
        self.selected_template = None
        self.partitions = []
        self.selected_partition = None
        self.selected_disk = None
        self.selected_disk_widget = None
        self.custom_layout_summary = None
        self.custom_layout_data = None
        self.compact_mode = False
        self._compact_applied = False
        # Advanced Setup: use Btrfs (with subvolumes) instead of ext4 for the root filesystem.
        self.use_btrfs = False
        # Advanced Setup: swap file on the root filesystem. Enabled at 4 GB by default.
        self.swap_enabled = True
        self.swap_size_gb = 4

        # Connect map signal to refresh data when widget becomes visible
        self.connect("map", self._on_map)
        
        # Setup CSS
        self.setup_css()

        # --- UI Construction ---
        self.view_stack = Gtk.Stack()
        self.view_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.append(self.view_stack)

        # 1. Main Content View — wrapped in a ScrolledWindow for small screens
        main_scroll = Gtk.ScrolledWindow()
        main_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        main_scroll.set_vexpand(True)
        self.view_stack.add_named(main_scroll, "main")

        self.content_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=30)
        self.content_box.set_margin_top(30)
        self.content_box.set_margin_bottom(30)
        self.content_box.set_margin_start(40)
        self.content_box.set_margin_end(40)
        self.main_scroll = main_scroll
        self.content_box.set_valign(Gtk.Align.CENTER)
        self.content_box.set_vexpand(True)
        main_scroll.set_child(self.content_box)

        # Title & Subtitle
        self.title = Gtk.Label()
        self.title.set_markup('<span size="32000" weight="300">{}</span>'.format(_("Select a partition to install")))
        self.title.set_halign(Gtk.Align.CENTER)
        self.content_box.append(self.title)

        self.subtitle = Gtk.Label()
        self.subtitle.set_markup('<span size="11500">{}</span>'.format(_("The selected disk will be erased and replaced with ArchOS.")))
        self.subtitle.set_halign(Gtk.Align.CENTER)
        self.subtitle.add_css_class('dim-label')
        self.content_box.append(self.subtitle)

        # Scrolled Area
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        scrolled.set_vexpand(True)
        self.content_box.append(scrolled)

        center_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        center_box.set_halign(Gtk.Align.CENTER)
        center_box.set_valign(Gtk.Align.CENTER)
        scrolled.set_child(center_box)

        self.partition_cards_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=24)
        self.partition_cards_box.set_halign(Gtk.Align.CENTER)
        center_box.append(self.partition_cards_box)

        # Info Area
        self.info_area_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=20)
        self.info_area_box.set_halign(Gtk.Align.CENTER)
        self.info_area_box.set_margin_top(30)
        self.content_box.append(self.info_area_box)

        # Info Label
        self.info_label = Gtk.Label()
        self.info_label.set_wrap(True)
        self.info_label.set_max_width_chars(70)
        self.info_label.set_halign(Gtk.Align.CENTER)
        self.info_label.add_css_class('dim-label')
        # Margin is handled by parent box
        self.info_area_box.append(self.info_label)

        # Buttons
        self.button_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=20)
        self.button_box.set_halign(Gtk.Align.CENTER)
        self.button_box.set_margin_bottom(30)
        self.append(self.button_box)
        button_box = self.button_box # Note: We keep buttons outside the stack so they persist, or move inside if you want them hidden

        # Actually, if we want to "wait" effectively, we might want to hide these buttons or disable them.
        # But simpler is to put everything in the stack or just overlay. 
        # Let's move the button_box INTO content_box so it disappears when showing the spinner.
        # Re-appending to content_box instead of self
        self.remove(button_box)
        self.content_box.append(button_box)

        self.btn_back = Gtk.Button(label=_("Back"))
        self.btn_back.add_css_class('back_button')
        self.btn_back.set_size_request(140, 50)
        
        # Add hover effects to back button
        back_hover = Gtk.EventControllerMotion()
        back_hover.connect("enter", lambda c, x, y: self.btn_back.add_css_class("pulse-animation"))
        back_hover.connect("leave", lambda c: self.btn_back.remove_css_class("pulse-animation"))
        self.btn_back.add_controller(back_hover)
        
        button_box.append(self.btn_back)

        self.btn_custom = Gtk.Button(label=_("Custom partitioning..."))
        self.btn_custom.add_css_class('back_button')
        self.btn_custom.set_size_request(200, 50)
        self.btn_custom.connect("clicked", self.on_custom_partitioning_clicked)
        button_box.append(self.btn_custom)

        self.btn_proceed = Gtk.Button(label=_("Continue"))
        self.btn_proceed.add_css_class('suggested-action')
        self.btn_proceed.add_css_class('continue_button')
        self.btn_proceed.set_size_request(140, 50)
        
        # Add hover effects to continue button
        continue_hover = Gtk.EventControllerMotion()
        continue_hover.connect("enter", lambda c, x, y: self.btn_proceed.add_css_class("pulse-animation"))
        continue_hover.connect("leave", lambda c: self.btn_proceed.remove_css_class("pulse-animation"))
        self.btn_proceed.add_controller(continue_hover)
        
        self.btn_proceed.connect("clicked", self.on_continue_clicked)
        self.btn_proceed.set_sensitive(False)
        button_box.append(self.btn_proceed)




        # Initial Detection
        self._detect_partitions()
        self._create_partition_cards()

        get_localization_manager().update_widget_tree(self)

    def on_open_gparted_clicked(self, button=None):
        """External disk editors are disabled; use the custom dialog instead."""
        self._show_error_dialog(
            _("Partitioning"),
            _("Use Custom partitioning... to describe the disk layout. "
              "All disk changes are made by the ArchOS installer after you confirm."),
        )

    def on_advanced_setup_clicked(self, button=None):
        """Open the Advanced Setup dialog with disk/filesystem options.

        Uses a StackSwitcher + Stack (same pattern as the desktop picker's
        Advanced Setup) so more setting pages can be added later. For now it
        exposes a single 'Filesystem' page letting the user pick Btrfs instead
        of ext4 for the partition the system is installed on.
        """
        dialog = Adw.Window()
        dialog.set_title(_("Advanced Setup"))
        dialog.set_modal(True)
        dialog.set_transient_for(self.get_root())
        dialog.set_default_size(560, 420)
        dialog.set_resizable(True)

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        dialog.set_content(main_box)

        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle.new(_("Advanced Setup"), _("Filesystem options")))
        main_box.append(header)

        switcher = Gtk.StackSwitcher()
        switcher.set_halign(Gtk.Align.CENTER)
        switcher.set_margin_top(10)
        switcher.set_margin_bottom(6)
        main_box.append(switcher)

        settings_stack = Gtk.Stack()
        settings_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        settings_stack.set_transition_duration(180)
        settings_stack.set_vexpand(True)
        switcher.set_stack(settings_stack)
        main_box.append(settings_stack)

        # --- Filesystem page ---
        fs_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        fs_page.set_margin_top(16)
        fs_page.set_margin_bottom(16)
        fs_page.set_margin_start(24)
        fs_page.set_margin_end(24)
        fs_page.set_valign(Gtk.Align.START)
        settings_stack.add_titled(fs_page, "filesystem", _("Filesystem"))

        fs_group = Adw.PreferencesGroup()
        fs_group.set_title(_("Root Filesystem"))
        fs_group.set_description(_("Filesystem for the partition ArchOS is installed on. "
                                   "ext4 is the reliable default. Btrfs adds transparent "
                                   "compression and snapshot-capable subvolumes "
                                   "(@ for / and @home for /home)."))
        fs_page.append(fs_group)

        fs_row = Adw.ActionRow()
        fs_row.set_title(_("Filesystem"))
        fs_group.add(fs_row)

        # Segmented selector (same widget GNOME Settings uses for display scaling).
        fs_toggle_group = Adw.ToggleGroup()
        fs_toggle_group.set_valign(Gtk.Align.CENTER)

        ext4_toggle = Adw.Toggle()
        ext4_toggle.set_name("ext4")
        ext4_toggle.set_label("ext4")
        fs_toggle_group.add(ext4_toggle)

        btrfs_toggle = Adw.Toggle()
        btrfs_toggle.set_name("btrfs")
        btrfs_toggle.set_label("Btrfs")
        fs_toggle_group.add(btrfs_toggle)

        fs_toggle_group.set_active_name("btrfs" if self.use_btrfs else "ext4")
        fs_row.add_suffix(fs_toggle_group)

        # --- Swap page ---
        swap_page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        swap_page.set_margin_top(16)
        swap_page.set_margin_bottom(16)
        swap_page.set_margin_start(24)
        swap_page.set_margin_end(24)
        swap_page.set_valign(Gtk.Align.START)
        settings_stack.add_titled(swap_page, "swap", _("Swap"))

        swap_group = Adw.PreferencesGroup()
        swap_group.set_title(_("Swap File"))
        swap_group.set_description(_("A swap file lets the system move idle memory to disk, "
                                     "which helps under heavy load and is required for hibernation. "
                                     "It is created on the root filesystem."))
        swap_page.append(swap_group)

        swap_switch_row = Adw.SwitchRow()
        swap_switch_row.set_title(_("Create a swap file"))
        swap_switch_row.set_active(self.swap_enabled)
        swap_group.add(swap_switch_row)

        swap_size_adj = Gtk.Adjustment(lower=1, upper=128, step_increment=1, page_increment=4,
                                       value=self.swap_size_gb)
        swap_size_row = Adw.SpinRow.new(swap_size_adj, 1, 0)
        swap_size_row.set_title(_("Size (GB)"))
        swap_size_row.set_sensitive(self.swap_enabled)
        swap_group.add(swap_size_row)

        # Size is only editable while the swap file is enabled.
        swap_switch_row.connect(
            "notify::active",
            lambda row, _p: swap_size_row.set_sensitive(row.get_active())
        )

        # Bottom bar
        bottom_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        bottom_bar.set_halign(Gtk.Align.END)
        bottom_bar.set_margin_top(12)
        bottom_bar.set_margin_bottom(16)
        bottom_bar.set_margin_end(24)
        main_box.append(bottom_bar)

        cancel_btn = Gtk.Button(label=_("Cancel"))
        cancel_btn.connect("clicked", lambda b: dialog.close())
        bottom_bar.append(cancel_btn)

        apply_btn = Gtk.Button(label=_("Apply"))
        apply_btn.add_css_class("suggested-action")

        def on_apply(_btn):
            self.use_btrfs = (fs_toggle_group.get_active_name() == "btrfs")
            self.swap_enabled = swap_switch_row.get_active()
            self.swap_size_gb = int(swap_size_row.get_value())
            print(f"Advanced Setup: use_btrfs={self.use_btrfs}, "
                  f"swap_enabled={self.swap_enabled}, swap_size_gb={self.swap_size_gb}")
            # Persist the swap choice so the install step honours it in every flow.
            self._write_swap_config()
            # Refresh the plan description so the chosen filesystem is reflected.
            if self.selected_partition:
                self._update_home_info_label()
            dialog.close()

        apply_btn.connect("clicked", on_apply)
        bottom_bar.append(apply_btn)

        dialog.present()

    def _write_swap_config(self):
        """Persist the Advanced Setup filesystem and swap choices.

        Writes /tmp/installer_config/use_btrfs (1 or 0) and swap_size_mb (the
        requested size in MB, or 0 when swap is disabled) for archos-bridge.
        """
        try:
            config_dir = "/tmp/installer_config"
            os.makedirs(config_dir, exist_ok=True)
            size_mb = self.swap_size_gb * 1024 if self.swap_enabled else 0
            with open(os.path.join(config_dir, "swap_size_mb"), "w") as f:
                f.write(str(int(size_mb)))
            with open(os.path.join(config_dir, "use_btrfs"), "w") as f:
                f.write("1\n" if self.use_btrfs else "0\n")
            print(f"Wrote disk options: use_btrfs={self.use_btrfs}, swap={size_mb} MB")
        except Exception as e:
            print(f"ERROR: Failed to write disk option config: {e}")

    def _on_map(self, widget):
        """Called when the widget becomes visible (mapped)"""
        if not self._compact_applied:
            self._detect_and_apply_compact_mode()
        # Only refresh if we are showing the main view
        if self.view_stack.get_visible_child_name() == "main":
            self.refresh()

    def _detect_and_apply_compact_mode(self):
        """Detect screen resolution and apply compact mode if needed."""
        self._compact_applied = True
        try:
            display = Gdk.Display.get_default()
            if display is None:
                return
            monitors = display.get_monitors()
            if monitors.get_n_items() == 0:
                return
            monitor = monitors.get_item(0)
            geom = monitor.get_geometry()
            screen_height = geom.height
            print(f"DEBUG: Detected screen height: {screen_height}px")
        except Exception as e:
            print(f"DEBUG: Could not detect screen resolution: {e}")
            return

        if screen_height <= 800:
            self.compact_mode = True
            print("DEBUG: Applying compact mode for low resolution")
            self._apply_compact_layout()

    def _apply_compact_layout(self):
        """Reduce sizes and spacing so the widget fits without scrolling on small screens."""
        # Reduce content box spacing and margins
        self.content_box.set_spacing(10)
        self.content_box.set_margin_top(10)
        self.content_box.set_margin_bottom(10)

        # Shrink title and subtitle fonts
        self.title.set_markup('<span size="22000" weight="300">{}</span>'.format(_(
            "Select a partition to install")))
        self.subtitle.set_markup('<span size="10000">{}</span>'.format(_(
            "The selected partition will be replaced with ArchOS.")))

        # Shrink info area margin
        self.info_area_box.set_margin_top(10)

        # Shrink buttons
        self.btn_back.set_size_request(120, 38)
        self.btn_proceed.set_size_request(120, 38)
        self.btn_custom.set_size_request(160, 38)
        self.button_box.set_margin_bottom(10)

        # Rebuild partition cards at compact size
        child = self.partition_cards_box.get_first_child()
        while child:
            next_child = child.get_next_sibling()
            self.partition_cards_box.remove(child)
            child = next_child
        self.partition_cards_box.set_spacing(12)
        self._create_partition_cards()

    def _clear_custom_config(self):
        try:
            conf = "/tmp/installer_config/archos-partitioning.conf"
            if os.path.exists(conf):
                os.remove(conf)
        except OSError as exc:
            print(f"Warning: could not clear custom partitioning config: {exc}")

    def refresh(self):
        """Refreshes the partition list and resets state"""
        # Clear existing cards
        child = self.partition_cards_box.get_first_child()
        while child:
            next_child = child.get_next_sibling()
            self.partition_cards_box.remove(child)
            child = next_child

        # Reset state
        self.selected_template = None
        self.partitions = []
        self.selected_partition = None
        self.selected_disk = None
        self.selected_disk_widget = None
        self.custom_layout_summary = None
        self.custom_layout_data = None
        self._clear_custom_config()

        self.info_label.set_markup("")
        self.btn_proceed.set_sensitive(False)

        self._detect_partitions()
        self._create_partition_cards()

    def on_custom_partitioning_clicked(self, _button=None):
        initial_disk = ""
        if self.selected_partition:
            initial_disk = self.selected_partition.get("parent_disk", "")
        elif self.selected_disk:
            initial_disk = self.selected_disk
        dialog = CustomPartitioningDialog(
            self,
            self._on_custom_layout_applied,
            initial_disk=initial_disk,
        )
        dialog.present()

    def _on_custom_layout_applied(self, data, summary):
        self._write_swap_config()

        if self.selected_disk_widget:
            self.selected_disk_widget.remove_css_class('suggested-action')
            self.selected_disk_widget.check_icon.set_opacity(0)
            self.selected_disk_widget = None
        self.selected_partition = None
        self.selected_template = "custom"
        self.custom_layout_data = data
        self.custom_layout_summary = summary
        escaped = GLib.markup_escape_text(summary)
        self.info_label.set_markup(
            "<b>Custom partitioning selected:</b>\n" + escaped
        )
        self.btn_proceed.set_sensitive(True)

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

    def _detect_partitions(self):
        """Detect whole disks available for an automatic wipe installation.

        Partition reuse and custom layouts are handled by the declarative custom
        partitioning dialog, so only whole disks are offered here. The live
        boot medium and virtual block devices are excluded by detect_storage().
        """
        self.partitions = []
        try:
            disks, _partitions, _uefi = detect_storage()
        except Exception as exc:
            print(f"Warning: disk detection failed: {exc}")
            disks = []
        for disk in disks:
            size_bytes = int(disk.get("size") or 0)
            self.partitions.append({
                'type': 'wholedisk',
                'device': disk["path"],
                'name': disk["name"],
                'display_name': disk.get("model") or disk["name"],
                'size_gb': size_bytes // (1024 ** 3),
                'size_sectors': size_bytes // 512,
                'start_sector': 2048,
                'parent_disk': disk["path"],
            })

    def _create_partition_cards(self):
        if not self.partitions:
            return

        for partition in self.partitions:
            card_button = Gtk.Button()
            card_button.add_css_class('card')
            if self.compact_mode:
                card_button.set_size_request(160, 140)
            else:
                card_button.set_size_request(220, 200)

            overlay = Gtk.Overlay()
            card_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            card_box.set_valign(Gtk.Align.CENTER)

            icon_name = "drive-harddisk-symbolic"
            if partition.get('type') == 'freespace':
                icon_name = "list-add-symbolic"
            elif partition.get('type') == 'wholedisk':
                icon_name = "drive-harddisk-symbolic" # Use disk icon

            icon = Gtk.Image.new_from_icon_name(icon_name)
            icon.set_pixel_size(48 if self.compact_mode else 72)
            icon.set_halign(Gtk.Align.CENTER)
            if partition.get('type') == 'freespace':
                icon.set_opacity(0.5) # Dim the icon for free space
            card_box.append(icon)

            name_lbl = Gtk.Label(label=partition['display_name'])
            name_lbl.add_css_class('title-4')
            card_box.append(name_lbl)

            size_lbl = Gtk.Label(label=f"{partition['size_gb']} GB")
            size_lbl.add_css_class('dim-label')
            card_box.append(size_lbl)

            # Show "Available" instead of path for free space
            sub_text = partition['device'] 
            if partition['type'] == 'freespace':
                sub_text = _("Available for Install")
            elif partition['type'] == 'wholedisk':
                sub_text = _("Uninitialized Disk")
                
            path_lbl = Gtk.Label(label=sub_text)
            path_lbl.add_css_class('caption')
            card_box.append(path_lbl)

            overlay.set_child(card_box)

            check = Gtk.Image.new_from_icon_name("object-select-symbolic")
            check.set_halign(Gtk.Align.END)
            check.set_valign(Gtk.Align.START)
            check.set_margin_top(10)
            check.set_margin_end(10)
            check.set_opacity(0)
            overlay.add_overlay(check)

            card_button.set_child(overlay)
            card_button.partition_data = partition
            card_button.check_icon = check
            card_button.connect("clicked", self._on_partition_card_clicked)

            self.partition_cards_box.append(card_button)

    def _on_partition_card_clicked(self, button):
        if self.selected_disk_widget:
            self.selected_disk_widget.remove_css_class('suggested-action')
            self.selected_disk_widget.check_icon.set_opacity(0)

        button.add_css_class('suggested-action')
        button.check_icon.set_opacity(1)
        self.selected_disk_widget = button

        self.selected_partition = button.partition_data
        self.selected_disk = self.selected_partition['parent_disk']
        self._clear_custom_config()
        self.custom_layout_summary = None
        self.custom_layout_data = None
        try:
            os.makedirs("/tmp/installer_config", exist_ok=True)
            with open("/tmp/installer_config/target_disk", "w") as f:
                f.write(str(self.selected_disk) + "\n")
        except OSError as e:
            print(f"Warning: could not save target disk: {e}")
        self.selected_template = "wipe"

        # Size Validation
        if self.selected_partition['size_gb'] < 25:
             msg = _("<span color='red'><b>Error: Partition is too small!</b></span>\nMinimum required size is 25GB.\nSelected size: {}GB").format(self.selected_partition['size_gb'])
             self.info_label.set_markup(msg)
             self.btn_proceed.set_sensitive(False)
             return

        self._update_home_info_label()
        self.btn_proceed.set_sensitive(True)

    def on_continue_clicked(self, btn):
        if self.selected_template == "custom":
            if not self.custom_layout_summary:
                return
            self.emit('template-selected', "custom", {
                'template': 'custom',
                'summary': self.custom_layout_summary,
            })
            return
        if not self.selected_partition:
            return
        self.emit('template-selected', self.selected_template or "wipe", {
            'template': 'wipe',
            'target_disk': self.selected_partition['device'],
            'parent_disk': self.selected_partition['parent_disk']
        })


    def _show_error_dialog(self, heading, message):
        dialog = Adw.MessageDialog(heading=heading, body=message, transient_for=self.get_root())
        dialog.add_response("ok", "OK")
        dialog.present()

    def _update_home_info_label(self):
        """Show the automatic wipe plan for the selected whole disk."""
        if not self.selected_partition:
            return
        fs_name = "Btrfs" if self.use_btrfs else "ext4"
        base_msg = _(
            "The entire disk <b>{}</b> will be erased and ArchOS will be "
            "installed automatically.\nRoot filesystem: <b>{}</b>"
        ).format(self.selected_partition['device'], fs_name)
        self.info_label.set_markup(base_msg)
