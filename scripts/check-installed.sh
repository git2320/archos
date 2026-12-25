#!/usr/bin/env bash
#
# Smoke checks executed inside an installed ArchOS system booted in QEMU.
#
set -Eeuo pipefail

fail() {
  printf 'CHECK FAILED: %s\n' "$*" >&2
  exit 1
}

ok() {
  printf 'CHECK OK: %s\n' "$*"
}

expected_user="${ARCHOS_TEST_USER:-archostest}"
expected_password="${ARCHOS_TEST_PASSWORD:-archostest}"
expected_flavor="${ARCHOS_TEST_FLAVOR:-xfce}"
expected_root_fs="${ARCHOS_TEST_ROOT_FS:-ext4}"
expected_boot_fs="${ARCHOS_TEST_BOOT_FS:-vfat}"
expected_layout="${ARCHOS_TEST_LAYOUT:-automatic}"
expected_disk="${ARCHOS_TEST_DISK:-/dev/vda}"
keep_marker="${ARCHOS_TEST_KEEP_MARKER:-}"
luks="${ARCHOS_TEST_LUKS:-0}"

# The installed user has a normal password-protected wheel sudo rule.
as_root() {
  printf '%s\n' "$expected_password" | sudo -S -p '' "$@"
}

[[ "$(id -un)" == "$expected_user" ]] || fail "expected installed user $expected_user, got $(id -un)"
ok "logged in as installed user $expected_user"

[[ "$(uname -r)" == *zen* ]] || fail "installed kernel is not linux-zen: $(uname -r)"
ok "linux-zen is running"

for pkg in linux-zen networkmanager zram-generator lightdm btrfs-progs; do
  pacman -Q "$pkg" >/dev/null 2>&1 || fail "installed package is missing: $pkg"
done
ok "core installed packages are present"

hardware_packages=(
  blueman bluez bluez-utils modemmanager usb_modeswitch usbutils
  exfatprogs ntfs-3g f2fs-tools xfsprogs udftools jfsutils mdadm lvm2
  bolt power-profiles-daemon sof-firmware alsa-firmware
  vulkan-intel vulkan-radeon intel-media-driver xf86-video-amdgpu
  linux-firmware-realtek linux-firmware-marvell linux-firmware-qcom
)
for pkg in "${hardware_packages[@]}"; do
  pacman -Q "$pkg" >/dev/null 2>&1 || fail "installed hardware package is missing: $pkg"
done
for cmd in \
  blueman-manager bluetoothctl boltctl iw lsusb lspci lvm mdadm \
  mkfs.exfat mkfs.f2fs mkfs.xfs mmcli ntfs-3g usb_modeswitch xfs_repair; do
  command -v "$cmd" >/dev/null 2>&1 || fail "installed hardware tool is missing: $cmd"
done
as_root test -x /usr/local/bin/archos-wifi-recover ||
  fail "archos-wifi-recover is missing from the installed target"
as_root test -f /etc/udev/rules.d/80-archos-wifi-recover.rules ||
  fail "Wi-Fi recovery udev rule is missing from the installed target"
for unit in bluetooth.service ModemManager.service archos-wifi-recover.service; do
  systemctl is-enabled --quiet "$unit" || fail "installed service is not enabled: $unit"
done
systemctl is-active --quiet ModemManager.service ||
  fail "ModemManager service is not active on the installed system"
# Bluetooth may be skipped by systemd when the VM has no Bluetooth hardware.
! systemctl is-failed --quiet bluetooth.service ||
  fail "bluetooth.service failed on the installed system"
! systemctl is-failed --quiet archos-wifi-recover.service ||
  fail "archos-wifi-recover.service failed on the installed system"
as_root /usr/local/bin/archos-wifi-recover >/dev/null ||
  fail "archos-wifi-recover helper failed on the installed system"
ok "connectivity, audio, storage and graphics hardware support is present"

actual_root_fs="$(findmnt -no FSTYPE /)"
[[ "$actual_root_fs" == "$expected_root_fs" ]] ||
  fail "root filesystem is $actual_root_fs, expected $expected_root_fs"
ok "root filesystem is $actual_root_fs"

actual_boot_fs="$(findmnt -no FSTYPE /boot)"
[[ "$actual_boot_fs" == "$expected_boot_fs" ]] ||
  fail "/boot filesystem is $actual_boot_fs, expected $expected_boot_fs"
ok "/boot filesystem is $actual_boot_fs"

if [[ "$expected_layout" == custom-* ]]; then
  [[ "$(as_root lsblk -dno PTTYPE "$expected_disk" | tr -d '[:space:]')" == gpt ]] ||
    fail "custom UEFI layout does not use a GPT partition table on $expected_disk"
  esp_guid="c12a7328-f81f-11d2-ba4b-00a0c93ec93b"
  parttypes="$(as_root lsblk -no PARTTYPE "$expected_disk" |
    tr '[:upper:]' '[:lower:]' |
    sed 's/[[:space:]]//g')"
  grep -qx "$esp_guid" <<<"$parttypes" ||
    fail "no partition on $expected_disk is marked as an EFI system partition"
  ok "custom layout has GPT and an EFI system partition flag"
fi

if [[ -n "$keep_marker" ]]; then
  as_root test -e "$keep_marker" ||
    fail "existing data marker was not preserved: $keep_marker"
  ok "existing partition data was preserved at $keep_marker"
fi

as_root test -s /swapfile || fail "swap file is missing or empty"
swapfile_type="$(as_root blkid -p -o value -s TYPE /swapfile)"
[[ "$swapfile_type" == "swap" ]] ||
  fail "/swapfile does not have a swap signature"
grep -q '^/swapfile[[:space:]]' /etc/fstab || fail "/swapfile is not listed in /etc/fstab"
grep -q '^/swapfile[[:space:]]' /proc/swaps || fail "/swapfile swap is not active"
ok "root swap file is active"

if [[ "$expected_flavor" == "xfce" ]]; then
  pacman -Q gvfs xfce4-session >/dev/null 2>&1 || fail "Xfce or gvfs is missing"
  ! pacman -Q cinnamon >/dev/null 2>&1 || fail "Cinnamon should not be installed"
else
  pacman -Q cinnamon >/dev/null 2>&1 || fail "Cinnamon is missing"
  ! pacman -Q xfce4-session >/dev/null 2>&1 || fail "Xfce should not be installed"
fi
pacman -Q brave-bin libxss >/dev/null 2>&1 ||
  fail "Brave or its libxss dependency is missing from the $expected_flavor target"
grep -qx 'x-scheme-handler/https=brave-browser.desktop' \
  "/home/$expected_user/.config/mimeapps.list" ||
  fail "Brave is not the default browser on the installed target"
ok "only the $expected_flavor desktop is installed"

as_root true || fail "wheel sudo does not work for $expected_user"
ok "wheel sudo works"

# shellcheck disable=SC2016 # awk expression, not shell expansion.
as_root awk -F: '$1 == "root" && $2 ~ /^[!*]/ { found = 1 } END { exit !found }' /etc/shadow ||
  fail "root account is not locked on the installed system"
ok "root account is locked"

! as_root test -e /etc/sudoers.d/10-archos-live ||
  fail "live passwordless sudo rule leaked onto the installed system"
as_root grep -qx '%wheel ALL=(ALL:ALL) ALL' /etc/sudoers.d/10-wheel ||
  fail "wheel sudoers rule is missing"
ok "live sudo rule is absent and wheel sudo is configured"

grep -qx "user-session=$expected_flavor" /etc/lightdm/lightdm.conf.d/50-archos.conf ||
  fail "LightDM user-session is not $expected_flavor"
! grep -q '^autologin-user=' /etc/lightdm/lightdm.conf.d/50-archos.conf ||
  fail "live autologin leaked onto the installed system"
ok "LightDM uses the chosen desktop without autologin"

if [[ "$luks" == "1" ]]; then
  as_root cryptsetup status archos_root >/dev/null 2>&1 ||
    fail "LUKS2 root device archos_root is not active"
  [[ "$(findmnt -no SOURCE /)" == /dev/mapper/archos_root ]] ||
    fail "root filesystem is not on the LUKS2 mapper"
  ok "LUKS2 encrypted root is active"
fi

systemctl is-active --quiet zram-generator@zram0.service ||
  grep -q '^/dev/zram0[[:space:]]' /proc/swaps ||
  fail "zram swap is not active"
ok "zram swap is active"

printf 'CHECK OK: all installed system checks passed\n'
