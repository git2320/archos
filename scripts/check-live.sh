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
xfce_session_running() { pgrep -u archos -x xfce4-session >/dev/null 2>&1; }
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

for path in \
  /usr/local/bin/archos-install \
  /usr/local/bin/archos-trust-launchers \
  /usr/share/archos-installer/installer \
  /usr/share/archos-installer/archos-bridge \
  /etc/xdg/autostart/archos-trust-launchers.desktop \
  /usr/share/applications/org.archos.Installer.desktop \
  /etc/archos/packages/target-common.list \
  /etc/archos/packages/target-xfce.list \
  /etc/archos/packages/target-cinnamon.list \
  /etc/archos/packages/shared-from-live.list \
  /etc/archos/packages/shared-from-live-cinnamon.list \
  /usr/share/xsessions/xfce.desktop \
  /usr/share/xsessions/cinnamon.desktop \
  /etc/lightdm/lightdm.conf.d/50-archos-live.conf \
  /opt/archos/repo/archos.db \
  /opt/archos/repo/archos.db.tar.gz; do
  [[ -e "$path" ]] || fail "required live path is missing: $path"
done
sudo -n test -f /etc/sudoers.d/10-archos-live ||
  fail "live sudoers rule is missing"
sudo -n grep -qx 'archos ALL=(ALL:ALL) NOPASSWD: ALL' /etc/sudoers.d/10-archos-live ||
  fail "live sudoers rule does not grant passwordless sudo to archos"
ok "live files and installer manifests are present"

bash -n /usr/local/bin/archos-install || fail "archos-install has a shell syntax error"
ok "archos-install syntax is valid"

grep -q '^autologin-user=archos$' /etc/lightdm/lightdm.conf.d/50-archos-live.conf ||
  fail "LightDM live autologin user is not archos"
grep -q '^autologin-session=xfce$' /etc/lightdm/lightdm.conf.d/50-archos-live.conf ||
  fail "LightDM live autologin session is not Xfce"
ok "LightDM live autologin is configured for Xfce"

for pkg in \
  lightdm lightdm-gtk-greeter \
  xfce4-session xfce4-panel xfwm4 thunar \
  cinnamon gnome-terminal cinnamon-translations \
  gtk4 libadwaita python-cairo python-gobject \
  networkmanager zram-generator; do
  pacman -Q "$pkg" >/dev/null 2>&1 || fail "live package is missing: $pkg"
done
ok "both desktop environments and live services are installed"

declare -A shared_packages=()
for manifest in /etc/archos/packages/shared-from-live.list \
  /etc/archos/packages/shared-from-live-cinnamon.list; do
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
  arch-chroot dialog efibootmgr genfstab grub-install lsblk mkfs.ext4 mkfs.fat \
  mkinitcpio parted partprobe pacstrap pv sudo sync udevadm useradd visudo wipefs; do
  command -v "$cmd" >/dev/null 2>&1 || fail "required live command is missing: $cmd"
done
ok "offline installer commands are available"

shopt -s nullglob
repo_packages=(/opt/archos/repo/*.pkg.tar.zst)
shopt -u nullglob
(( ${#repo_packages[@]} > 100 )) ||
  fail "offline repository contains too few packages: ${#repo_packages[@]}"
for package_file in "${repo_packages[@]}"; do
  package_name="${package_file##*/}"
  case "$package_name" in
    linux-firmware-*)
      fail "shared firmware package is duplicated in the offline repository: $package_name"
      ;;
  esac
  for shared_pkg in "${!shared_packages[@]}"; do
    if [[ "$package_name" == "$shared_pkg-"* ]]; then
      fail "shared package is duplicated in the offline repository: $package_name"
    fi
  done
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
wait_for "LightDM is active" 180 lightdm_active

for ((attempt = 1; attempt <= 180; attempt++)); do
  if xfce_session_running; then
    break
  fi
  sleep 1
done
if ! xfce_session_running; then
  sudo -n journalctl -b -u lightdm --no-pager | tail -n 40 >&2 || true
  fail "Xfce session is not running"
fi
ok "Xfce session is running"

wait_for "desktop installer launcher is trusted" 60 launcher_trusted

ok "all live smoke checks passed"
