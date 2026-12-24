#!/usr/bin/env bash
#
# Run a full offline ArchOS installation in QEMU and verify the installed disk.
#
# Usage: scripts/test-install.sh <iso> <xfce|cinnamon> <bios|uefi>
#
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

if (( $# != 3 )); then
  printf 'Usage: %s <iso> <xfce|cinnamon> <bios|uefi>\n' "$0" >&2
  exit 2
fi

iso="$(realpath -- "$1")"
flavor="$2"
firmware="$3"
case "$flavor" in
  xfce|cinnamon) ;;
  *) printf 'Error: unsupported flavour: %s\n' "$flavor" >&2; exit 2 ;;
esac
case "$firmware" in
  bios|uefi) ;;
  *) printf 'Error: unsupported firmware: %s\n' "$firmware" >&2; exit 2 ;;
esac
[[ -f "$iso" ]] || { printf 'Error: ISO not found: %s\n' "$iso" >&2; exit 1; }

log_dir="${QEMU_LOG_DIR:-$PWD/out}"
mkdir -p -- "$log_dir"
disk_image="$log_dir/install-test-$flavor-$firmware.img"
install_conf="$log_dir/install-test-$flavor-$firmware.conf"
trap 'rm -f -- "$disk_image" "$install_conf"' EXIT

truncate -s 12G "$disk_image"
uefi=0
[[ "$firmware" == "uefi" ]] && uefi=1
cat >"$install_conf" <<EOF
DE='$flavor'
DISK='/dev/vda'
UEFI=$uefi
HOSTNAME='archos-test'
USERNAME='archostest'
USER_PASSWORD='archostest'
LOCALE='en_US.UTF-8'
TIMEZONE='UTC'
ONLINE_EXTRAS=''
LUKS=1
LUKS_PASSWORD='archosluks'
SERIAL_CONSOLE=1
EOF
chmod 0600 "$install_conf"

python3 "$SCRIPT_DIR/qemu-install.py" \
  --iso "$iso" \
  --firmware "$firmware" \
  --disk-image "$disk_image" \
  --install-config "$install_conf" \
  --check-script "$SCRIPT_DIR/check-installed.sh" \
  --flavor "$flavor" \
  --username archostest \
  --password archostest \
  --luks-password archosluks \
  --log-dir "$log_dir"
