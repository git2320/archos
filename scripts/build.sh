#!/usr/bin/env bash
#
# Build the ArchOS live/offline installation ISO.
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
printf 'Using SOURCE_DATE_EPOCH=%s\n' "$SOURCE_DATE_EPOCH"

rm -rf -- "$WORK_DIR"
mkdir -p -- "$WORK_DIR" "$OUT_DIR"
rm -f -- "$OUT_DIR"/archos-*.iso "$OUT_DIR"/archos-*.iso.sha256

cp -a -- "$ROOT_DIR/archiso" "$PROFILE_DIR"

# The live image contains both desktop environments plus everything needed to
# run the offline installer. The target manifests themselves are installed into
# the live rootfs so the installer can read them without network access.
live_lists=(target-common target-cinnamon target-xfce shared-from-live live-only)
for file in "$ROOT_DIR"/packages/shared-from-live-*.list; do
  if [[ -f "$file" ]]; then
    live_lists+=("$(basename "$file" .list)")
  fi
done
{
  for name in "${live_lists[@]}"; do
    if [[ ! -f "$ROOT_DIR/packages/$name.list" ]]; then
      printf 'Error: missing package list: %s\n' "$ROOT_DIR/packages/$name.list" >&2
      exit 1
    fi
    awk '!/^[[:space:]]*#/ && NF { line=$0; gsub(/[[:space:]]/, "", line); print line }' \
      "$ROOT_DIR/packages/$name.list"
  done
} | awk 'NF && !seen[$0]++' >"$PROFILE_DIR/packages.x86_64"

if [[ ! -s "$PROFILE_DIR/packages.x86_64" ]]; then
  printf 'Error: generated live package list is empty.\n' >&2
  exit 1
fi

install -d -m 0755 -- "$PROFILE_DIR/airootfs/etc/archos/packages"
for name in target-common target-cinnamon target-xfce shared-from-live; do
  install -m 0644 -- "$ROOT_DIR/packages/$name.list" \
    "$PROFILE_DIR/airootfs/etc/archos/packages/$name.list"
done
for file in "$ROOT_DIR"/packages/shared-from-live-*.list; do
  if [[ -f "$file" ]]; then
    install -m 0644 -- "$file" \
      "$PROFILE_DIR/airootfs/etc/archos/packages/${file##*/}"
  fi
done

"$ROOT_DIR/scripts/build-offline-repo.sh" "$OFFLINE_REPO_DIR" "$WORK_DIR/offline-cache"

printf 'Running mkarchiso...\n'
mkarchiso -v -w "$WORK_DIR/mkarchiso" -o "$OUT_DIR" "$PROFILE_DIR"

shopt -s nullglob
isos=("$OUT_DIR"/archos-*-x86_64.iso)
shopt -u nullglob

if (( ${#isos[@]} != 1 )); then
  printf 'Error: expected exactly one built ISO in %s, found %d.\n' "$OUT_DIR" "${#isos[@]}" >&2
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
