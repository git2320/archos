#!/usr/bin/env bash
#
# Smoke checks executed inside a booted ArchOS live environment.
#
set -Eeuo pipefail

fail() {
  printf 'CHECK FAILED: %s\n' "$*" >&2
  exit 1
}

ok() {
  printf 'CHECK OK: %s\n' "$*"
}

wait_for() {
  local description="$1" attempts="$2"
  shift 2
  local attempt
  for ((attempt = 1; attempt <= attempts; attempt++)); do
    if "$@" >/dev/null 2>&1; then
      ok "$description"
      return 0
    fi
    sleep 1
  done
  fail "$description"
}

lightdm_active() { systemctl is-active --quiet lightdm.service; }
networkmanager_active() { systemctl is-active --quiet NetworkManager.service; }
desktop_session_running() {
  if [[ "$FLAVOR" == "xfce" ]]; then
    pgrep -u archos -x xfce4-session >/dev/null 2>&1
  else
    pgrep -u archos -x cinnamon >/dev/null 2>&1
  fi
}
if [[ -z "${XDG_RUNTIME_DIR:-}" && -d "/run/user/$(id -u)" ]]; then
  uid="$(id -u)"
  export XDG_RUNTIME_DIR="/run/user/$uid"
fi
if [[ -z "${DBUS_SESSION_BUS_ADDRESS:-}" && -S "${XDG_RUNTIME_DIR:-/nonexistent}/bus" ]]; then
  export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
fi
launcher_trusted() {
  local launcher="/home/archos/Desktop/archos-install.desktop"
  [[ -x "$launcher" ]] || return 1
  grep -q 'metadata::xfce-exe-checksum:' \
    < <(gio info -a metadata::xfce-exe-checksum "$launcher" 2>/dev/null)
}
zram_swap_active() {
  [[ -b /dev/zram0 ]] || return 1
  grep -q '^/dev/zram0[[:space:]]' /proc/swaps
}
pacman_keyring_ready() {
  sudo -n pacman-key --list-keys 2>/dev/null | grep '^pub' >/dev/null
}
installer_opens() {
  local session_process session_pid session_env
  local display xauthority runtime_dir dbus_address log status
  local -a launch_env
  if [[ "$FLAVOR" == "xfce" ]]; then
    session_process="xfce4-session"
  else
    session_process="cinnamon"
  fi
  session_pid="$(pgrep -o -u archos -x "$session_process" || true)"
  [[ -n "$session_pid" ]] || return 1
  session_env="$(sudo -n cat "/proc/$session_pid/environ" | tr '\0' '\n')" || return 1
  display="$(printf '%s\n' "$session_env" | sed -n 's/^DISPLAY=//p')"
  xauthority="$(printf '%s\n' "$session_env" | sed -n 's/^XAUTHORITY=//p')"
  runtime_dir="$(printf '%s\n' "$session_env" | sed -n 's/^XDG_RUNTIME_DIR=//p')"
  dbus_address="$(printf '%s\n' "$session_env" | sed -n 's/^DBUS_SESSION_BUS_ADDRESS=//p')"
  [[ -n "$display" ]] || display=":0"
  launch_env=("DISPLAY=$display")
  [[ -z "$xauthority" ]] || launch_env+=("XAUTHORITY=$xauthority")
  [[ -z "$runtime_dir" ]] || launch_env+=("XDG_RUNTIME_DIR=$runtime_dir")
  [[ -z "$dbus_address" ]] || launch_env+=("DBUS_SESSION_BUS_ADDRESS=$dbus_address")
  log="/tmp/archos-installer-launch.log"
  status=0
  env "${launch_env[@]}" timeout 6 /usr/share/archos-installer/installer >"$log" 2>&1 || status=$?
  if [[ "$status" -eq 124 ]] && ! grep -q 'Traceback' "$log"; then
    return 0
  fi
  cat "$log" >&2 || true
  return 1
}

[[ "$(id -un)" == "archos" ]] || fail "expected live user archos, got $(id -un)"
ok "logged in as archos"

sudo -n true || fail "passwordless sudo is not available for archos"
ok "passwordless sudo works"

sudo -n awk -F: '$1 == "root" && $2 == "" { found = 1 } END { exit !found }' /etc/shadow ||
  fail "live root account does not have an empty password"
ok "live root password is empty"

[[ "$(uname -r)" == *zen* ]] || fail "running kernel is not linux-zen: $(uname -r)"
pacman -Q linux-zen >/dev/null 2>&1 ||
  fail "linux-zen is not registered in the live package database"
ok "linux-zen is running and installed"

[[ -r /etc/archos/flavor ]] || fail "missing /etc/archos/flavor"
FLAVOR="$(tr -d '[:space:]' </etc/archos/flavor)"
case "$FLAVOR" in
  xfce|cinnamon) ;;
  *) fail "unexpected live flavour: $FLAVOR" ;;
esac
ok "live flavour is $FLAVOR"

for path in \
  /usr/local/bin/archos-install \
  /usr/local/bin/archos-trust-launchers \
  /usr/local/bin/archos-wifi-recover \
  /usr/share/archos-installer/installer \
  /usr/share/archos-installer/archos-bridge \
  /usr/share/archos-installer/custom_partitioning_dialog.py \
  /etc/systemd/system/archos-wifi-recover.service \
  /etc/udev/rules.d/80-archos-wifi-recover.rules \
  /etc/xdg/autostart/archos-trust-launchers.desktop \
  /usr/share/applications/org.archos.Installer.desktop \
  /etc/archos/packages/target-common.list \
  "/etc/archos/packages/target-$FLAVOR.list" \
  /etc/archos/packages/shared-from-live.list \
  "/usr/share/xsessions/$FLAVOR.desktop" \
  /etc/lightdm/lightdm.conf.d/50-archos-live.conf \
  /opt/archos/repo/archos.db \
  /opt/archos/repo/archos.db.tar.gz; do
  [[ -e "$path" ]] || fail "required live path is missing: $path"
done
if [[ "$FLAVOR" == "cinnamon" ]]; then
  [[ -e /etc/archos/packages/shared-from-live-cinnamon.list ]] ||
    fail "missing Cinnamon shared live package manifest"
fi
sudo -n test -f /etc/sudoers.d/10-archos-live ||
  fail "live sudoers rule is missing"
sudo -n grep -qx 'archos ALL=(ALL:ALL) NOPASSWD: ALL' /etc/sudoers.d/10-archos-live ||
  fail "live sudoers rule does not grant passwordless sudo to archos"
ok "live files and installer manifests are present"

wait_for "pacman keyring is initialized" 60 pacman_keyring_ready
systemctl is-active --quiet etc-pacman.d-gnupg.mount ||
  fail "live /etc/pacman.d/gnupg tmpfs mount is not active"
systemctl is-active --quiet pacman-init.service ||
  fail "pacman-init.service is not active"
grep -Eq '^Server = https://' /etc/pacman.d/mirrorlist ||
  fail "live pacman mirrorlist has no enabled HTTPS mirrors"
[[ ! -e /etc/pacman.d/hooks/uncomment-mirrors.hook &&
  ! -e /etc/pacman.d/hooks/zzzz99-remove-custom-hooks-from-airootfs.hook ]] ||
  fail "ISO build hooks leaked into the live airootfs"
ok "live pacman keyring and HTTPS mirrors are ready"

bash -n /usr/local/bin/archos-install || fail "archos-install has a shell syntax error"
ok "archos-install syntax is valid"

grep -q '^autologin-user=archos$' /etc/lightdm/lightdm.conf.d/50-archos-live.conf ||
  fail "LightDM live autologin user is not archos"
grep -qx "^autologin-session=$FLAVOR\$" /etc/lightdm/lightdm.conf.d/50-archos-live.conf ||
  fail "LightDM live autologin session is not $FLAVOR"
ok "LightDM live autologin is configured for $FLAVOR"

live_packages=(
  lightdm lightdm-gtk-greeter
  gtk4 libadwaita python-cairo python-gobject
  paru appimagelauncher libpng12 libxss
  networkmanager zram-generator
  blueman bluez bluez-utils modemmanager usb_modeswitch usbutils
  exfatprogs ntfs-3g f2fs-tools xfsprogs udftools jfsutils mdadm lvm2
  bolt power-profiles-daemon sof-firmware alsa-firmware
  vulkan-intel vulkan-radeon intel-media-driver xf86-video-amdgpu
  linux-firmware-realtek linux-firmware-marvell linux-firmware-qcom
)
if [[ "$FLAVOR" == "xfce" ]]; then
  live_packages+=(
    gvfs xfce4-session xfce4-panel xfwm4 thunar
    xfce4-whiskermenu-plugin xfce4-pulseaudio-plugin
  )
else
  live_packages+=(cinnamon gnome-terminal cinnamon-translations)
fi
for pkg in "${live_packages[@]}"; do
  pacman -Q "$pkg" >/dev/null 2>&1 || fail "live package is missing: $pkg"
done
if [[ "$FLAVOR" == "xfce" ]]; then
  ! pacman -Q cinnamon >/dev/null 2>&1 ||
    fail "Cinnamon packages should not be present in the Xfce flavour"
else
  ! pacman -Q xfce4-session >/dev/null 2>&1 ||
    fail "Xfce packages should not be present in the Cinnamon flavour"
fi
ok "flavour desktop and live services are installed, other desktop is absent"

declare -A shared_packages=()
shared_manifests=(/etc/archos/packages/shared-from-live.list)
if [[ -f "/etc/archos/packages/shared-from-live-$FLAVOR.list" ]]; then
  shared_manifests+=("/etc/archos/packages/shared-from-live-$FLAVOR.list")
fi
for manifest in "${shared_manifests[@]}"; do
  while IFS= read -r line; do
    pkg="${line%%#*}"
    pkg="${pkg//[[:space:]]/}"
    [[ -n "$pkg" ]] || continue
    shared_packages["$pkg"]=1
    pacman -Q "$pkg" >/dev/null 2>&1 ||
      fail "shared live package is missing from the image: $pkg"
  done <"$manifest"
done
ok "all shared live packages are installed"

for cmd in \
  arch-chroot btrfs chattr cryptsetup dialog efibootmgr fallocate genfstab grub-install lsblk \
  mkfs.btrfs mkfs.ext4 mkfs.fat mkinitcpio mkswap parted partprobe pacstrap pv readlink sudo \
  swapoff sync truncate udevadm useradd visudo wipefs; do
  command -v "$cmd" >/dev/null 2>&1 || fail "required live command is missing: $cmd"
done
[[ ! -e /usr/share/archos-installer/disk_utility_widget.py ]] ||
  fail "legacy direct disk-mutating frontend widget is still present"
for cmd in \
  blueman-manager bluetoothctl boltctl iw lsusb lspci lvm mdadm \
  mkfs.exfat mkfs.f2fs mkfs.xfs mmcli ntfs-3g usb_modeswitch xfs_repair; do
  command -v "$cmd" >/dev/null 2>&1 || fail "required hardware tool is missing: $cmd"
done
bash -n /usr/local/bin/archos-wifi-recover ||
  fail "archos-wifi-recover has a shell syntax error"
command -v brave >/dev/null 2>&1 || fail "Brave browser is missing from the $FLAVOR flavour"
grep -qx 'x-scheme-handler/https=brave-browser.desktop' \
  /home/archos/.config/mimeapps.list ||
  fail "Brave is not the default browser in the $FLAVOR flavour"
ok "offline installer commands are available"

shopt -s nullglob
repo_packages=(/opt/archos/repo/*.pkg.tar.zst)
shopt -u nullglob
(( ${#repo_packages[@]} > 100 )) ||
  fail "offline repository contains too few packages: ${#repo_packages[@]}"
for package_file in "${repo_packages[@]}"; do
  package_name="$(pacman -Qp "$package_file" 2>/dev/null | awk 'NR == 1 { print $1 }')"
  [[ -n "$package_name" ]] ||
    fail "cannot read package name from offline repository file: $package_file"
  case "$package_name" in
    linux-firmware-*)
      fail "shared firmware package is duplicated in the offline repository: $package_name"
      ;;
  esac
  if [[ -n "${shared_packages[$package_name]:-}" ]]; then
    fail "shared package is duplicated in the offline repository: $package_name"
  fi
done
ok "offline repository is populated without shared-package duplicates"

check_sysctl() {
  local key="$1" expected="$2" actual
  actual="$(sysctl -n "$key" 2>/dev/null)" || fail "cannot read sysctl $key"
  [[ "$actual" == "$expected" ]] ||
    fail "sysctl $key is '$actual', expected '$expected'"
}
check_sysctl vm.swappiness 133
check_sysctl kernel.sched_cfs_bandwidth_slice_us 3000
check_sysctl net.ipv4.tcp_fin_timeout 5
check_sysctl kernel.nmi_watchdog 0
ok "performance sysctl tuning is active"

if [[ -r /sys/module/zswap/parameters/enabled ]]; then
  [[ "$(< /sys/module/zswap/parameters/enabled)" == "N" ]] ||
    fail "zswap is not disabled"
fi
ok "zswap is disabled"

wait_for "zram swap is active" 30 zram_swap_active
wait_for "NetworkManager is active" 60 networkmanager_active
wait_for "ModemManager service is active" 30 systemctl is-active --quiet ModemManager.service
for unit in bluetooth.service ModemManager.service archos-wifi-recover.service; do
  systemctl is-enabled --quiet "$unit" || fail "live service is not enabled: $unit"
done
# Bluetooth may be skipped by systemd when the VM has no Bluetooth hardware.
! systemctl is-failed --quiet bluetooth.service ||
  fail "bluetooth.service failed in the live image"
! systemctl is-failed --quiet archos-wifi-recover.service ||
  fail "archos-wifi-recover.service failed in the live image"
sudo -n /usr/local/bin/archos-wifi-recover >/dev/null ||
  fail "archos-wifi-recover helper failed to run"
ok "connectivity services and Realtek USB Wi-Fi recovery are ready"
wait_for "LightDM is active" 180 lightdm_active

for ((attempt = 1; attempt <= 180; attempt++)); do
  if desktop_session_running; then
    break
  fi
  sleep 1
done
if ! desktop_session_running; then
  sudo -n journalctl -b -u lightdm --no-pager | tail -n 40 >&2 || true
  fail "$FLAVOR session is not running"
fi
ok "$FLAVOR session is running"

# The autostart helper normally runs with the desktop session; invoke it here
# too so a slow gvfs-metadata startup cannot race with this check.
/usr/local/bin/archos-trust-launchers || true
if ! launcher_trusted; then
  cat /tmp/archos-trust-launchers.log >&2 || true
  sudo -n journalctl -b --user --no-pager | tail -n 30 >&2 || true
  fail "desktop installer launcher is trusted"
fi
ok "desktop installer launcher is trusted"

installer_opens || fail "GTK installer failed to open"
ok "GTK installer opens without crashing"

ok "all live smoke checks passed"
