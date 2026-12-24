#!/usr/bin/env bash
#
# Build an ArchOS live/offline installation ISO for a single desktop flavour.
#
# Usage: scripts/build.sh [--flavor xfce|cinnamon]
#
# Must run as root on an x86_64 Arch Linux system (or the archlinux container)
# with the archiso package installed.
#
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"
WORK_DIR="${WORK_DIR:-$ROOT_DIR/work}"
OUT_DIR="${OUT_DIR:-$ROOT_DIR/out}"
PROFILE_DIR="$WORK_DIR/profile"
OFFLINE_REPO_DIR="$PROFILE_DIR/airootfs/opt/archos/repo"

FLAVOR="${ARCHOS_FLAVOR:-xfce}"
if (( $# >= 2 )) && [[ "$1" == "--flavor" ]]; then
  FLAVOR="$2"
  shift 2
fi
case "$FLAVOR" in
  xfce|cinnamon) ;;
  *)
    printf 'Error: unsupported flavour: %s (expected xfce or cinnamon)\n' "$FLAVOR" >&2
    exit 2
    ;;
esac
export ARCHOS_FLAVOR="$FLAVOR"

if (( EUID != 0 )); then
  printf 'Error: run %s as root (mkarchiso needs root privileges).\n' "$0" >&2
  exit 1
fi

for cmd in awk cp install mkarchiso mkdir rm sha256sum stat; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    printf 'Error: required command not found: %s\n' "$cmd" >&2
    exit 1
  fi
done

if [[ -z "${SOURCE_DATE_EPOCH:-}" ]]; then
  SOURCE_DATE_EPOCH="$(git -C "$ROOT_DIR" log -1 --format=%ct 2>/dev/null || date +%s)"
  export SOURCE_DATE_EPOCH
fi
printf 'Building ArchOS %s with SOURCE_DATE_EPOCH=%s\n' "$FLAVOR" "$SOURCE_DATE_EPOCH"

rm -rf -- "$WORK_DIR"
mkdir -p -- "$WORK_DIR" "$OUT_DIR"
rm -f -- "$OUT_DIR"/archos-"$FLAVOR"-*.iso "$OUT_DIR"/archos-"$FLAVOR"-*.iso.sha256

cp -a -- "$ROOT_DIR/archiso" "$PROFILE_DIR"

# AUR-only applications (Brave) are provided by a local repository built from
# upstream PKGBUILDs so the live ISO and offline installer stay reproducible.
if [[ -z "${ARCHOS_AUR_REPO:-}" ]]; then
  aur_repo_dir="$WORK_DIR/aur-repo"
  "$ROOT_DIR/scripts/build-aur-repo.sh" \
    "$aur_repo_dir" "${ARCHOS_AUR_CACHE:-/tmp/archos-aur-cache}"
  ARCHOS_AUR_REPO="$aur_repo_dir"
fi
if [[ ! -f "$ARCHOS_AUR_REPO/archos-aur.db.tar.gz" ]]; then
  printf 'Error: AUR repository database not found in %s.\n' "$ARCHOS_AUR_REPO" >&2
  exit 1
fi
cat >>"$PROFILE_DIR/pacman.conf" <<EOF

[archos-aur]
SigLevel = Optional TrustAll
Server = file://$ARCHOS_AUR_REPO
EOF

# Each flavour installs only its own desktop in both the live rootfs and the
# offline repository, leaving room for additional default applications.
live_lists=(target-common "target-$FLAVOR" shared-from-live live-only)
flavor_shared="shared-from-live-$FLAVOR"
if [[ -f "$ROOT_DIR/packages/$flavor_shared.list" ]]; then
  live_lists+=("$flavor_shared")
fi
for name in "${live_lists[@]}"; do
  if [[ ! -f "$ROOT_DIR/packages/$name.list" ]]; then
    printf 'Error: missing package list: %s\n' "$ROOT_DIR/packages/$name.list" >&2
    exit 1
  fi
done
{
  for name in "${live_lists[@]}"; do
    awk '!/^[[:space:]]*#/ && NF { line=$0; gsub(/[[:space:]]/, "", line); print line }' \
      "$ROOT_DIR/packages/$name.list"
  done
} | awk 'NF && !seen[$0]++' >"$PROFILE_DIR/packages.x86_64"

if [[ ! -s "$PROFILE_DIR/packages.x86_64" ]]; then
  printf 'Error: generated live package list is empty.\n' >&2
  exit 1
fi

install -d -m 0755 -- "$PROFILE_DIR/airootfs/etc/archos/packages"
for name in target-common "target-$FLAVOR" shared-from-live; do
  install -m 0644 -- "$ROOT_DIR/packages/$name.list" \
    "$PROFILE_DIR/airootfs/etc/archos/packages/$name.list"
done
if [[ -f "$ROOT_DIR/packages/$flavor_shared.list" ]]; then
  install -m 0644 -- "$ROOT_DIR/packages/$flavor_shared.list" \
    "$PROFILE_DIR/airootfs/etc/archos/packages/$flavor_shared.list"
fi
printf '%s\n' "$FLAVOR" >"$PROFILE_DIR/airootfs/etc/archos/flavor"

# Live LightDM autologin uses the flavour's desktop.
lightdm_conf="$PROFILE_DIR/airootfs/etc/lightdm/lightdm.conf.d/50-archos-live.conf"
sed -i \
  -e "s/^autologin-session=.*/autologin-session=$FLAVOR/" \
  -e "s/^user-session=.*/user-session=$FLAVOR/" \
  "$lightdm_conf"

desktop_label="$FLAVOR"
[[ "$FLAVOR" == "xfce" ]] && desktop_label="Xfce" || desktop_label="Cinnamon"
cat >"$PROFILE_DIR/airootfs/etc/motd" <<EOF

ArchOS $desktop_label Live (linux-zen)
======================================

Desktop: $desktop_label (automatic login)

Live credentials:
  user: archos
  password: archos
  sudo: passwordless for the live user

Install ArchOS offline (UEFI or BIOS):
  Double-click "Install ArchOS" on the desktop, or run:
    sudo archos-install

The installer uses only the local package repository stored on this ISO.

Install additional packages online (after configuring networking):
  sudo pacman -Sy <package>
EOF

"$ROOT_DIR/scripts/build-offline-repo.sh" --flavor "$FLAVOR" \
  "$OFFLINE_REPO_DIR" "$WORK_DIR/offline-cache"

printf 'Running mkarchiso...\n'
mkarchiso -v -w "$WORK_DIR/mkarchiso" -o "$OUT_DIR" "$PROFILE_DIR"

shopt -s nullglob
isos=("$OUT_DIR"/archos-"$FLAVOR"-*-x86_64.iso)
shopt -u nullglob

if (( ${#isos[@]} != 1 )); then
  printf 'Error: expected exactly one %s ISO in %s, found %d.\n' \
    "$FLAVOR" "$OUT_DIR" "${#isos[@]}" >&2
  exit 1
fi

iso_file="${isos[0]}"
iso_base="${iso_file##*/}"
(
  cd -- "$OUT_DIR"
  sha256sum "$iso_base" >"$iso_base.sha256"
)

printf 'Built %s (%s bytes)\n' "$iso_file" "$(stat -c %s "$iso_file")"
printf 'Checksum written to %s.sha256\n' "$iso_file"
