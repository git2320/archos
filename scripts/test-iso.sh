#!/usr/bin/env bash
#
# Boot an ArchOS ISO in QEMU under BIOS and UEFI and run live smoke checks.
#
# Usage: scripts/test-iso.sh <iso> [bios|uefi ...]
#
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

usage() {
  printf 'Usage: %s <iso> [bios|uefi ...]\n' "$0" >&2
}

if (( $# < 1 )); then
  usage
  exit 2
fi

iso="$1"
shift
if [[ ! -f "$iso" ]]; then
  printf 'Error: ISO not found: %s\n' "$iso" >&2
  exit 1
fi

if (( $# == 0 )); then
  firmwares=(bios uefi)
else
  firmwares=("$@")
fi
for firmware in "${firmwares[@]}"; do
  case "$firmware" in
    bios|uefi) ;;
    *)
      printf 'Error: unsupported firmware: %s\n' "$firmware" >&2
      usage
      exit 2
      ;;
  esac
done

for cmd in python3 qemu-system-x86_64; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    printf 'Error: required command not found: %s\n' "$cmd" >&2
    exit 1
  fi
done

for firmware in "${firmwares[@]}"; do
  if [[ "$firmware" == "uefi" ]]; then
    for path in /usr/share/edk2/x64/OVMF_CODE.secboot.4m.fd /usr/share/edk2/x64/OVMF_VARS.4m.fd; do
      if [[ ! -f "$path" ]]; then
        printf 'Error: UEFI firmware not found: %s (install edk2-ovmf)\n' "$path" >&2
        exit 1
      fi
    done
  fi
done

iso="$(cd -- "$(dirname -- "$iso")" && pwd)/$(basename -- "$iso")"
log_dir="${QEMU_LOG_DIR:-$PWD/out}"
mkdir -p -- "$log_dir"

for firmware in "${firmwares[@]}"; do
  printf '=== ArchOS live smoke test (%s) ===\n' "$firmware"
  python3 "$SCRIPT_DIR/qemu-smoke.py" \
    --iso "$iso" \
    --firmware "$firmware" \
    --check-script "$SCRIPT_DIR/check-live.sh" \
    --log-dir "$log_dir"
done
