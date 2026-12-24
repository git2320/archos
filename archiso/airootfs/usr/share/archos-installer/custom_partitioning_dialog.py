#!/usr/bin/env python3
"""Declarative custom partitioning dialog for the ArchOS GTK installer.

The dialog only collects a layout description and writes it to
/tmp/installer_config/archos-partitioning.conf. The offline backend
(archos-install) validates the description and performs all destructive disk
operations after the user confirms the installation.
"""

import json
import os
import re
import subprocess

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw

CONFIG_PATH = "/tmp/installer_config/archos-partitioning.conf"
TARGET_DISK_PATH = "/tmp/installer_config/target_disk"
SIZE_RE = re.compile(r"^(rest|[1-9][0-9]*(MiB|GiB))$")
MOUNTPOINT_RE = re.compile(r"^/[A-Za-z0-9._/-]*$")
RESERVED_PREFIXES = ("/proc", "/sys", "/dev", "/run", "/mnt", "/media")


def shell_quote(value: str) -> str:
    return "'" + str(value).replace("'", "'\\''") + "'"


def _live_disk():
    try:
        result = subprocess.run(
            ["findmnt", "-n", "-o", "SOURCE", "/run/archiso/bootmnt"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        source = result.stdout.strip()
        if not source:
            return ""
        parent = subprocess.run(
            ["lsblk", "-no", "PKNAME", source],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.strip().splitlines()
        if parent:
            return f"/dev/{parent[0].strip()}"
    except Exception:
        pass
    return ""


def _parent_disk(device: str) -> str:
    try:
        result = subprocess.run(
            ["lsblk", "-no", "PKNAME", device],
            capture_output=True,
            text=True,
            timeout=5,
        )
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        if lines:
            return f"/dev/{lines[0]}"
    except Exception:
        pass
    return ""


def detect_storage():
    """Return (disks, partitions, is_uefi) from lsblk."""
    disks = []
    partitions = []
    uefi = os.path.isdir("/sys/firmware/efi")
    live_disk = _live_disk()
    try:
        result = subprocess.run(
            [
                "lsblk",
                "-J",
                "-b",
                "-o",
                "NAME,SIZE,FSTYPE,LABEL,MOUNTPOINT,TYPE,PKNAME,MODEL",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        data = {}
        if result.returncode == 0 and result.stdout.strip():
            data = json.loads(result.stdout)
    except Exception:
        data = {}

    for node in data.get("blockdevices", []):
        name = node.get("name", "")
        node_type = node.get("type")
        path = f"/dev/{name}"
        if node_type != "disk":
            continue
        if name.startswith(("loop", "zram", "ram", "sr", "fd")):
            continue
        if live_disk and path == live_disk:
            continue
        try:
            size = int(node.get("size", 0))
        except (TypeError, ValueError):
            size = 0
        disks.append(
            {
                "name": name,
                "path": path,
                "size": size,
                "model": (node.get("model") or "").strip(),
            }
        )

        def collect_parts(children):
            for child in children or []:
                child_type = child.get("type")
                child_name = child.get("name", "")
                child_path = f"/dev/{child_name}"
                if child_type == "part":
                    try:
                        part_size = int(child.get("size", 0))
                    except (TypeError, ValueError):
                        part_size = 0
                    partitions.append(
                        {
                            "device": child_path,
                            "name": child_name,
                            "parent_disk": path,
                            "size": part_size,
                            "fstype": (child.get("fstype") or "").strip(),
                            "label": (child.get("label") or "").strip(),
                            "mountpoint": (child.get("mountpoint") or "").strip(),
                        }
                    )
                elif child_type == "crypt":
                    # Do not offer LUKS mappings as reusable raw partitions.
                    continue
                if child.get("children"):
                    collect_parts(child.get("children"))

        collect_parts(node.get("children"))

    return disks, partitions, uefi


def _format_size(size_bytes: int) -> str:
    if not size_bytes:
        return "unknown size"
    value = float(size_bytes)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{size_bytes} B"


def _size_to_mib(size: str):
    if size == "rest":
        return None
    if size.endswith("GiB"):
        return int(size[:-3]) * 1024
    if size.endswith("MiB"):
        return int(size[:-3])
    return None


def validate_custom_data(data):
    """Validate a declarative layout dict. Returns (ok, message)."""
    mode = data.get("mode", "")
    wipe_disk = (data.get("wipe_disk") or "").strip()
    entries = data.get("entries", [])
    if mode not in ("create", "existing"):
        return False, "Unknown custom partitioning mode."
    if not entries:
        return False, "Add at least one partition to the custom layout."
    if mode == "create":
        if not wipe_disk.startswith("/dev/"):
            return False, "Select a disk to erase and partition."
    elif wipe_disk:
        return False, "Existing-partition mode must not select a disk to erase."

    disks, partitions, uefi = detect_storage()
    known_partitions = {part["device"] for part in partitions}
    disk_map = {disk["path"]: disk for disk in disks}
    if mode == "create":
        if wipe_disk not in disk_map:
            return False, "The selected disk is not available for installation."
        if not uefi and len(entries) > 4:
            return False, "BIOS installs on a new MBR disk support at most four partitions."

    seen_mountpoints = set()
    seen_devices = set()
    root_count = 0
    esp_count = 0
    rest_seen = False
    fixed_mib = 0
    rest_requested = False

    for entry in entries:
        mountpoint = (entry.get("mountpoint") or "").strip()
        filesystem = (entry.get("filesystem") or "").strip()
        device = (entry.get("device") or "").strip()
        size = (entry.get("size") or "").strip()
        try:
            fmt = int(entry.get("format", 0))
            esp = int(entry.get("esp", 0))
            boot = int(entry.get("boot", 0))
        except (TypeError, ValueError):
            return False, "Format, ESP, and boot flags must be 0 or 1."
        if fmt not in (0, 1) or esp not in (0, 1) or boot not in (0, 1):
            return False, "Format, ESP, and boot flags must be 0 or 1."

        if not mountpoint or not MOUNTPOINT_RE.match(mountpoint):
            return False, f"Invalid mountpoint: {mountpoint or '(empty)'}"
        if mountpoint != "/" and mountpoint.endswith("/"):
            return False, f"Mountpoint must not end with '/': {mountpoint}"
        if ".." in mountpoint or "//" in mountpoint:
            return False, f"Invalid mountpoint path: {mountpoint}"
        if mountpoint != "/" and any(
            mountpoint == prefix or mountpoint.startswith(prefix + "/")
            for prefix in RESERVED_PREFIXES
        ):
            return False, f"Unsupported mountpoint: {mountpoint}"
        if mountpoint in seen_mountpoints:
            return False, f"Mountpoint is used more than once: {mountpoint}"
        seen_mountpoints.add(mountpoint)

        if filesystem not in ("ext4", "btrfs", "vfat"):
            return False, f"Unsupported filesystem '{filesystem}' at {mountpoint}."
        if filesystem == "vfat":
            if mountpoint != "/boot" or esp != 1:
                return False, "vfat is only supported for the UEFI ESP mounted at /boot."
        if mountpoint == "/":
            root_count += 1
            if filesystem == "vfat":
                return False, "The root filesystem cannot be vfat."

        if esp == 1:
            if mountpoint != "/boot":
                return False, "The ESP must be mounted at /boot."
            if filesystem != "vfat":
                return False, "The ESP must use the vfat filesystem."
            esp_count += 1

        if mode == "create":
            if device:
                return False, f"New partition {mountpoint} must not reference an existing device."
            if fmt != 1:
                return False, f"New partition {mountpoint} must be formatted."
            if not SIZE_RE.match(size):
                return False, (
                    f"Invalid size for {mountpoint}: use values such as 512MiB, "
                    "2GiB, or rest."
                )
            if size == "rest":
                if rest_seen:
                    return False, "Only one partition may use the size 'rest'."
                rest_seen = True
                rest_requested = True
            else:
                if rest_seen:
                    return False, "The partition with size 'rest' must be the last one."
                fixed_mib += _size_to_mib(size)
        else:
            if not device.startswith("/dev/"):
                return False, f"Existing partition for {mountpoint} is missing a device."
            if device not in known_partitions:
                return False, (
                    f"Partition is not an available existing partition: {device}"
                )
            if size:
                return False, f"Existing partition {device} must not define a size."
            if device in seen_devices:
                return False, f"Partition is used more than once: {device}"
            seen_devices.add(device)
            if fmt == 0:
                current_fs = (entry.get("current_fs") or "").strip()
                if not current_fs:
                    return False, (
                        f"{device} has no existing filesystem; enable Format for it."
                    )
                if filesystem != current_fs:
                    return False, (
                        f"Filesystem on {device} is {current_fs}; choose {current_fs} "
                        "or enable Format."
                    )

    if root_count != 1:
        return False, "The custom layout must contain exactly one root (/) partition."

    if mode == "create":
        disk_mib = disk_map[wipe_disk]["size"] // (1024 * 1024)
        if rest_requested:
            if fixed_mib + 2 > disk_mib:
                return False, "Partition sizes exceed the selected disk's capacity."
        elif fixed_mib + 1 > disk_mib:
            return False, "Partition sizes exceed the selected disk's capacity."

    if uefi:
        if esp_count != 1:
            return False, "UEFI requires exactly one EFI system partition at /boot."
    elif esp_count != 0:
        return False, "BIOS installs must not define an EFI system partition."

    return True, ""


def build_config_text(data) -> str:
    entries = data.get("entries", [])
    devices = [entry.get("device", "") for entry in entries]
    sizes = [entry.get("size", "") for entry in entries]
    mountpoints = [entry.get("mountpoint", "") for entry in entries]
    filesystems = [entry.get("filesystem", "") for entry in entries]
    formats = [str(int(entry.get("format", 0))) for entry in entries]
    esp = [str(int(entry.get("esp", 0))) for entry in entries]
    boot = [str(int(entry.get("boot", 0))) for entry in entries]

    def shell_array(values):
        return "(" + " ".join(shell_quote(value) for value in values) + ")"

    lines = [
        "# Generated by the ArchOS custom partitioning dialog.",
        "PARTITION_LAYOUT='custom'",
        f"CUSTOM_WIPE_DISK={shell_quote(data.get('wipe_disk') or '')}",
        f"CUSTOM_DEVICES={shell_array(devices)}",
        f"CUSTOM_SIZES={shell_array(sizes)}",
        f"CUSTOM_MOUNTPOINTS={shell_array(mountpoints)}",
        f"CUSTOM_FILESYSTEMS={shell_array(filesystems)}",
        f"CUSTOM_FORMATS={shell_array(formats)}",
        f"CUSTOM_ESP={shell_array(esp)}",
        f"CUSTOM_BOOT={shell_array(boot)}",
    ]
    return "\n".join(lines) + "\n"


def build_summary(data) -> str:
    mode = data.get("mode")
    if mode == "create":
        lines = [f"Erase {data.get('wipe_disk')} and create custom layout:"]
    else:
        lines = ["Custom layout using existing partitions:"]
    for entry in data.get("entries", []):
        device = entry.get("device") or "(new partition)"
        size = entry.get("size") or ""
        size_text = f" {size}" if size else ""
        flags = []
        if int(entry.get("esp", 0)):
            flags.append("ESP")
        if int(entry.get("boot", 0)):
            flags.append("boot")
        if int(entry.get("format", 0)):
            flags.append("format")
        else:
            flags.append("keep data")
        lines.append(
            f"  {entry.get('mountpoint')}  {device}{size_text}  "
            f"{entry.get('filesystem')}  [{', '.join(flags)}]"
        )
    return "\n".join(lines)


def write_custom_config(data):
    """Validate and write the partitioning config plus target_disk file."""
    ok, message = validate_custom_data(data)
    if not ok:
        raise ValueError(message)

    root_entry = next(
        entry for entry in data["entries"] if entry.get("mountpoint") == "/"
    )
    if data["mode"] == "create":
        target_disk = data["wipe_disk"]
    else:
        target_disk = root_entry.get("parent_disk") or _parent_disk(
            root_entry.get("device", "")
        )
    if not target_disk or not target_disk.startswith("/dev/"):
        raise ValueError("Could not determine the target disk for the root partition.")

    os.makedirs("/tmp/installer_config", exist_ok=True)
    config = build_config_text(data)
    temp_path = CONFIG_PATH + ".tmp"
    with open(temp_path, "w", encoding="utf-8") as handle:
        handle.write(config)
    os.chmod(temp_path, 0o600)
    os.replace(temp_path, CONFIG_PATH)
    with open(TARGET_DISK_PATH, "w", encoding="utf-8") as handle:
        handle.write(target_disk + "\n")
    return build_summary(data)


class CustomPartitioningDialog(Adw.Window):
    """GTK dialog for creating a custom partition layout or reusing partitions."""

    def __init__(self, parent, on_apply, initial_disk=""):
        super().__init__()
        self.on_apply = on_apply
        self.disks, self.partitions, self.uefi = detect_storage()
        self.initial_disk = initial_disk
        self.create_rows = []
        self.existing_rows = []

        self.set_title("Custom Partitioning")
        self.set_modal(True)
        self.set_transient_for(parent.get_root())
        self.set_default_size(920, 700)

        main_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.set_content(main_box)

        header = Adw.HeaderBar()
        header.set_title_widget(
            Adw.WindowTitle.new(
                "Custom Partitioning",
                "Create a layout or reuse existing partitions",
            )
        )
        main_box.append(header)

        switcher = Gtk.StackSwitcher()
        switcher.set_halign(Gtk.Align.CENTER)
        switcher.set_margin_top(10)
        switcher.set_margin_bottom(6)
        main_box.append(switcher)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(180)
        self.stack.set_vexpand(True)
        switcher.set_stack(self.stack)
        main_box.append(self.stack)

        self.stack.add_titled(
            self._build_create_page(), "create", "Erase disk & create layout"
        )
        self.stack.add_titled(
            self._build_existing_page(), "existing", "Use existing partitions"
        )

        bottom_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        bottom_bar.set_halign(Gtk.Align.END)
        bottom_bar.set_margin_top(10)
        bottom_bar.set_margin_bottom(16)
        bottom_bar.set_margin_end(24)
        cancel_btn = Gtk.Button(label="Cancel")
        cancel_btn.connect("clicked", lambda _b: self.close())
        bottom_bar.append(cancel_btn)
        apply_btn = Gtk.Button(label="Apply")
        apply_btn.add_css_class("suggested-action")
        apply_btn.connect("clicked", self._on_apply)
        bottom_bar.append(apply_btn)
        main_box.append(bottom_bar)

        self._load_default_create_rows()

    def _build_create_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.set_margin_top(12)
        page.set_margin_bottom(12)
        page.set_margin_start(24)
        page.set_margin_end(24)

        warning = Gtk.Label()
        warning.set_markup(
            "<b>Warning:</b> the selected disk will be completely erased when "
            "installation starts. Existing partitions can be reused instead "
            "on the second page."
        )
        warning.set_wrap(True)
        warning.set_halign(Gtk.Align.START)
        page.append(warning)

        disk_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        disk_row.append(Gtk.Label(label="Disk to erase:"))
        labels = []
        selected_index = 0
        for index, disk in enumerate(self.disks):
            model = f" {disk['model']}" if disk["model"] else ""
            labels.append(
                f"{disk['path']} — {_format_size(disk['size'])}{model}"
            )
            if self.initial_disk and disk["path"] == self.initial_disk:
                selected_index = index
        self.disk_dropdown = Gtk.DropDown(model=Gtk.StringList.new(labels))
        if labels:
            self.disk_dropdown.set_selected(selected_index)
        else:
            self.disk_dropdown.set_sensitive(False)
        self.disk_dropdown.connect("notify::selected", self._on_disk_changed)
        disk_row.append(self.disk_dropdown)
        page.append(disk_row)

        hint = Gtk.Label(
            label=(
                "Sizes use MiB or GiB (for example 1GiB). Use 'rest' for the "
                "final partition. New partitions are formatted when installed."
            )
        )
        hint.add_css_class("dim-label")
        hint.set_wrap(True)
        hint.set_halign(Gtk.Align.START)
        page.append(hint)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.create_rows_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=8
        )
        scrolled.set_child(self.create_rows_box)
        page.append(scrolled)

        add_btn = Gtk.Button(label="Add partition")
        add_btn.set_halign(Gtk.Align.START)
        add_btn.connect("clicked", self._on_add_create_row)
        page.append(add_btn)
        return page

    def _build_existing_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.set_margin_top(12)
        page.set_margin_bottom(12)
        page.set_margin_start(24)
        page.set_margin_end(24)

        info = Gtk.Label(
            label=(
                "Tick the partitions to use, assign mountpoints (one root '/'), "
                "and choose whether to format them. Enable Format for the root "
                "partition if you plan to use LUKS2 encryption. Devices are "
                "never modified until installation starts. If you do not format "
                "a partition, its filesystem must already match the selected type."
            )
        )
        info.set_wrap(True)
        info.set_halign(Gtk.Align.START)
        info.add_css_class("dim-label")
        page.append(info)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_vexpand(True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.existing_rows_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=8
        )
        scrolled.set_child(self.existing_rows_box)
        page.append(scrolled)

        if not self.partitions:
            self.existing_rows_box.append(
                Gtk.Label(
                    label="No existing partitions were found. Use the create page instead."
                )
            )
            return page

        for partition in self.partitions:
            self._add_existing_row(partition)
        return page

    def _add_existing_row(self, partition):
        row = Gtk.Grid(column_spacing=8, row_spacing=2)
        row.set_margin_top(4)
        row.set_margin_bottom(4)
        use_check = Gtk.CheckButton()
        label = (
            f"{partition['device']} ({_format_size(partition['size'])}, "
            f"{partition['fstype'] or 'unformatted'}"
        )
        if partition.get("label"):
            label += f", {partition['label']}"
        label += ")"
        row.attach(use_check, 0, 0, 1, 1)
        row.attach(Gtk.Label(label=label), 1, 0, 1, 1)

        mp_entry = Gtk.Entry()
        mp_entry.set_placeholder_text("/ or /home")
        mp_entry.set_width_chars(12)
        row.attach(mp_entry, 2, 0, 1, 1)

        fmt_check = Gtk.CheckButton(label="Format")
        row.attach(fmt_check, 3, 0, 1, 1)

        fs_combo = Gtk.ComboBoxText()
        for fs_id, fs_label in (
            ("ext4", "ext4"),
            ("btrfs", "Btrfs"),
            ("vfat", "FAT32 (ESP)"),
        ):
            fs_combo.append(fs_id, fs_label)
        detected_fs = partition["fstype"] if partition["fstype"] in (
            "ext4",
            "btrfs",
            "vfat",
        ) else "ext4"
        fs_combo.set_active_id(detected_fs)
        row.attach(fs_combo, 4, 0, 1, 1)

        esp_check = Gtk.CheckButton(label="ESP")
        row.attach(esp_check, 5, 0, 1, 1)
        boot_check = Gtk.CheckButton(label="Boot")
        row.attach(boot_check, 6, 0, 1, 1)

        def on_use_toggled(check, p=partition, mp=mp_entry, fmt=fmt_check,
                           fs=fs_combo, esp=esp_check):
            if check.get_active() and p["fstype"] == "vfat":
                if not mp.get_text().strip():
                    mp.set_text("/boot")
                esp.set_active(True)
                fs.set_active_id("vfat")
                fmt.set_active(False)

        use_check.connect("toggled", on_use_toggled)

        self.existing_rows_box.append(row)
        self.existing_rows.append(
            {
                "widget": row,
                "use": use_check,
                "mp": mp_entry,
                "format": fmt_check,
                "filesystem": fs_combo,
                "esp": esp_check,
                "boot": boot_check,
                "partition": partition,
                "current_fs": partition["fstype"],
                "parent_disk": partition.get("parent_disk", ""),
            }
        )

    def _add_create_row(self, mountpoint="", size="", filesystem="ext4",
                        esp=False, boot=False):
        row = Gtk.Grid(column_spacing=8, row_spacing=2)
        row.set_margin_top(4)
        row.set_margin_bottom(4)

        mp_entry = Gtk.Entry()
        mp_entry.set_placeholder_text("Mountpoint (e.g. /)")
        mp_entry.set_text(mountpoint)
        mp_entry.set_width_chars(16)
        row.attach(mp_entry, 0, 0, 1, 1)

        size_entry = Gtk.Entry()
        size_entry.set_placeholder_text("Size (e.g. 2GiB or rest)")
        size_entry.set_text(size)
        size_entry.set_width_chars(18)
        row.attach(size_entry, 1, 0, 1, 1)

        fs_combo = Gtk.ComboBoxText()
        for fs_id, fs_label in (
            ("ext4", "ext4"),
            ("btrfs", "Btrfs"),
            ("vfat", "FAT32 (ESP)"),
        ):
            fs_combo.append(fs_id, fs_label)
        fs_combo.set_active_id(filesystem)
        row.attach(fs_combo, 2, 0, 1, 1)

        esp_check = Gtk.CheckButton(label="ESP")
        esp_check.set_active(esp)
        row.attach(esp_check, 3, 0, 1, 1)

        boot_check = Gtk.CheckButton(label="Boot")
        boot_check.set_active(boot)
        row.attach(boot_check, 4, 0, 1, 1)

        remove_btn = Gtk.Button.new_from_icon_name("list-remove-symbolic")
        row.attach(remove_btn, 5, 0, 1, 1)
        entry = {
            "widget": row,
            "mp": mp_entry,
            "size": size_entry,
            "filesystem": fs_combo,
            "esp": esp_check,
            "boot": boot_check,
        }
        remove_btn.connect("clicked", lambda _b: self._remove_create_row(entry))
        self.create_rows.append(entry)
        self.create_rows_box.append(row)

    def _remove_create_row(self, entry):
        if entry in self.create_rows:
            self.create_rows.remove(entry)
        parent = entry["widget"].get_parent()
        if parent is not None:
            parent.remove(entry["widget"])

    def _clear_create_rows(self):
        for entry in list(self.create_rows):
            self._remove_create_row(entry)

    def _selected_disk(self):
        if not self.disks:
            return ""
        selected = self.disk_dropdown.get_selected()
        if selected < 0 or selected >= len(self.disks):
            return ""
        return self.disks[selected]["path"]

    def _on_disk_changed(self, *_args):
        if self.disk_dropdown.get_sensitive():
            self._load_default_create_rows()

    def _load_default_create_rows(self):
        self._clear_create_rows()
        if not self.disks:
            return
        if self.uefi:
            self._add_create_row("/boot", "1GiB", "vfat", esp=True)
            self._add_create_row("/", "rest", "ext4")
        else:
            self._add_create_row("/boot", "1GiB", "ext4", boot=True)
            self._add_create_row("/", "rest", "ext4")

    def _on_add_create_row(self, _button):
        self._add_create_row("", "", "ext4")

    def _collect_create(self):
        entries = []
        for row in self.create_rows:
            entries.append(
                {
                    "device": "",
                    "size": row["size"].get_text().strip(),
                    "mountpoint": row["mp"].get_text().strip(),
                    "filesystem": row["filesystem"].get_active_id() or "ext4",
                    "format": 1,
                    "esp": 1 if row["esp"].get_active() else 0,
                    "boot": 1 if row["boot"].get_active() else 0,
                }
            )
        return {
            "mode": "create",
            "wipe_disk": self._selected_disk(),
            "entries": entries,
        }

    def _collect_existing(self):
        entries = []
        for row in self.existing_rows:
            if not row["use"].get_active():
                continue
            partition = row["partition"]
            fmt_active = row["format"].get_active()
            entries.append(
                {
                    "device": partition["device"],
                    "size": "",
                    "mountpoint": row["mp"].get_text().strip(),
                    "filesystem": row["filesystem"].get_active_id() or "ext4",
                    "format": 1 if fmt_active else 0,
                    "esp": 1 if row["esp"].get_active() else 0,
                    "boot": 1 if row["boot"].get_active() else 0,
                    "parent_disk": partition.get("parent_disk", ""),
                    "current_fs": row["current_fs"],
                }
            )
        return {
            "mode": "existing",
            "wipe_disk": "",
            "entries": entries,
        }

    def _show_error(self, message):
        dialog = Adw.MessageDialog(
            transient_for=self,
            heading="Invalid custom layout",
            body=message,
        )
        dialog.add_response("ok", "OK")
        dialog.present()

    def _commit_custom_config(self, data):
        try:
            summary = write_custom_config(data)
        except Exception as exc:
            self._show_error(f"Could not save the custom layout: {exc}")
            return
        try:
            self.on_apply(data, summary)
        except Exception as exc:
            self._show_error(f"Could not apply the custom layout: {exc}")
            return
        self.close()

    def _on_apply(self, _button):
        if self.stack.get_visible_child_name() == "create":
            data = self._collect_create()
        else:
            data = self._collect_existing()
        ok, message = validate_custom_data(data)
        if not ok:
            self._show_error(message)
            return

        preview = build_summary(data)
        if data.get("wipe_disk"):
            warning = (
                f"WARNING: The entire disk {data['wipe_disk']} will be "
                "permanently erased when installation starts."
            )
        elif any(int(entry.get("format", 0)) for entry in data.get("entries", [])):
            warning = (
                "WARNING: Partitions marked 'format' will be permanently erased "
                "when installation starts. Unmarked partitions keep their data."
            )
        else:
            warning = (
                "No partitions will be formatted. Existing data is kept, and "
                "nothing is changed until you start the installation."
            )

        dialog = Adw.MessageDialog(
            transient_for=self,
            heading="Confirm custom partition layout",
            body=f"{preview}\n\n{warning}\n\nContinue with this layout?",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("apply", "Use this layout")
        dialog.set_response_appearance("apply", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def on_response(d, response):
            d.close()
            if response == "apply":
                self._commit_custom_config(data)

        dialog.connect("response", on_response)
        dialog.present()
