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
luks="${ARCHOS_TEST_LUKS:-0}"

# The installed user has a normal password-protected wheel sudo rule.
as_root() {
  printf '%s\n' "$expected_password" | sudo -S -p '' "$@"
}

[[ "$(id -un)" == "$expected_user" ]] || fail "expected installed user $expected_user, got $(id -un)"
ok "logged in as installed user $expected_user"

[[ "$(uname -r)" == *zen* ]] || fail "installed kernel is not linux-zen: $(uname -r)"
ok "linux-zen is running"

for pkg in linux-zen networkmanager zram-generator lightdm; do
  pacman -Q "$pkg" >/dev/null 2>&1 || fail "installed package is missing: $pkg"
done
ok "core installed packages are present"

if [[ "$expected_flavor" == "xfce" ]]; then
  pacman -Q gvfs xfce4-session >/dev/null 2>&1 || fail "Xfce or gvfs is missing"
  ! pacman -Q cinnamon >/dev/null 2>&1 || fail "Cinnamon should not be installed"
  pacman -Q brave-bin >/dev/null 2>&1 || fail "Brave is missing from the Xfce target"
else
  pacman -Q cinnamon >/dev/null 2>&1 || fail "Cinnamon is missing"
  ! pacman -Q xfce4-session >/dev/null 2>&1 || fail "Xfce should not be installed"
fi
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
