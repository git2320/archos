#!/usr/bin/env bash
#
# Run a full offline ArchOS installation in QEMU and verify the installed disk.
#
# Usage: scripts/test-install.sh <iso> <xfce|cinnamon> <bios|uefi> [profile]
#
# Profiles:
#   standard         LUKS2 encrypted ext4 install (default)
#   custom-btrfs     Custom layout: erase disk, create ESP + LUKS2 Btrfs root (UEFI)
#   custom-existing  Custom layout: reuse existing ESP + ext4 root (UEFI)
#
set -Eeuo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

if (( $# < 3 || $# > 4 )); then
  printf 'Usage: %s <iso> <xfce|cinnamon> <bios|uefi> [standard|custom-btrfs|custom-existing]\n' "$0" >&2
  exit 2
fi

iso="$(realpath -- "$1")"
flavor="$2"
firmware="$3"
profile="${4:-standard}"
case "$flavor" in
  xfce|cinnamon) ;;
  *) printf 'Error: unsupported flavour: %s\n' "$flavor" >&2; exit 2 ;;
esac
case "$firmware" in
  bios|uefi) ;;
  *) printf 'Error: unsupported firmware: %s\n' "$firmware" >&2; exit 2 ;;
esac
case "$profile" in
  standard) ;;
  custom-btrfs|custom-existing)
    if [[ "$firmware" != "uefi" ]]; then
      printf 'Error: profile %s requires UEFI firmware.\n' "$profile" >&2
      exit 2
    fi
    ;;
  *) printf 'Error: unsupported profile: %s\n' "$profile" >&2; exit 2 ;;
esac
[[ -f "$iso" ]] || { printf 'Error: ISO not found: %s\n' "$iso" >&2; exit 1; }

log_dir="${QEMU_LOG_DIR:-$PWD/out}"
mkdir -p -- "$log_dir"
disk_image="$log_dir/install-test-$flavor-$firmware-$profile.img"
install_conf="$log_dir/install-test-$flavor-$firmware-$profile.conf"
prepare_script="$log_dir/install-test-$flavor-$firmware-$profile-prepare.sh"
trap 'rm -f -- "$disk_image" "$install_conf" "$prepare_script"' EXIT

truncate -s 16G "$disk_image"
uefi=0
if [[ "$firmware" == "uefi" ]]; then
  uefi=1
fi

luks_password=""
root_fs="ext4"
boot_fs="vfat"
if [[ "$firmware" == "bios" ]]; then
  boot_fs="ext4"
fi
check_env=()

rm -f -- "$prepare_script"

case "$profile" in
  standard)
    luks_password="archosluks"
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
LUKS_PASSWORD='$luks_password'
SERIAL_CONSOLE=1
EOF
    ;;
  custom-btrfs)
    root_fs="btrfs"
    luks_password="archosluks"
    check_env+=("ARCHOS_TEST_LAYOUT=custom-create")
    cat >"$install_conf" <<EOF
DE='$flavor'
DISK='/dev/vda'
UEFI=1
HOSTNAME='archos-test'
USERNAME='archostest'
USER_PASSWORD='archostest'
LOCALE='en_US.UTF-8'
TIMEZONE='UTC'
ONLINE_EXTRAS=''
LUKS=1
LUKS_PASSWORD='$luks_password'
SERIAL_CONSOLE=1
PARTITION_LAYOUT='custom'
CUSTOM_WIPE_DISK='/dev/vda'
CUSTOM_DEVICES=('' '')
CUSTOM_SIZES=('1GiB' 'rest')
CUSTOM_MOUNTPOINTS=('/boot' '/')
CUSTOM_FILESYSTEMS=('vfat' 'btrfs')
CUSTOM_FORMATS=('1' '1')
CUSTOM_ESP=('1' '0')
CUSTOM_BOOT=('0' '0')
EOF
    ;;
  custom-existing)
    check_env+=("ARCHOS_TEST_LAYOUT=custom-existing")
    check_env+=("ARCHOS_TEST_KEEP_MARKER=/archos-keep-marker")
    cat >"$install_conf" <<EOF
DE='$flavor'
DISK='/dev/vda'
UEFI=1
HOSTNAME='archos-test'
USERNAME='archostest'
USER_PASSWORD='archostest'
LOCALE='en_US.UTF-8'
TIMEZONE='UTC'
ONLINE_EXTRAS=''
LUKS=0
LUKS_PASSWORD=''
SERIAL_CONSOLE=1
PARTITION_LAYOUT='custom'
CUSTOM_WIPE_DISK=''
CUSTOM_DEVICES=('/dev/vda1' '/dev/vda2')
CUSTOM_SIZES=('' '')
CUSTOM_MOUNTPOINTS=('/boot' '/')
CUSTOM_FILESYSTEMS=('vfat' 'ext4')
CUSTOM_FORMATS=('0' '0')
CUSTOM_ESP=('1' '0')
CUSTOM_BOOT=('0' '0')
EOF
    cat >"$prepare_script" <<'EOF'
#!/usr/bin/env bash
set -Eeuo pipefail
disk=/dev/vda
wipefs -a "$disk"
parted -s -a optimal "$disk" mklabel gpt \
  mkpart ESP fat32 1MiB 1025MiB \
  mkpart root ext4 1025MiB 100%
partprobe "$disk"
udevadm settle --timeout=15
# Deliberately leave the ESP flag unset so the installer must set it.
mkfs.fat -F 32 -n OLDBOOT "${disk}1"
mkfs.ext4 -F -L OLDROOT "${disk}2"
mkdir -p /mnt/archos-prep
mount "${disk}2" /mnt/archos-prep
printf 'preserve-me\n' >/mnt/archos-prep/archos-keep-marker
sync
umount /mnt/archos-prep
EOF
    chmod 0700 "$prepare_script"
    ;;
esac
check_env+=("ARCHOS_TEST_ROOT_FS=$root_fs")
check_env+=("ARCHOS_TEST_BOOT_FS=$boot_fs")
check_env+=("ARCHOS_TEST_DISK=/dev/vda")
chmod 0600 "$install_conf"

qemu_args=(
  --iso "$iso"
  --firmware "$firmware"
  --disk-image "$disk_image"
  --install-config "$install_conf"
  --check-script "$SCRIPT_DIR/check-installed.sh"
  --flavor "$flavor"
  --username archostest
  --password archostest
  --log-dir "$log_dir"
)
if [[ -n "$luks_password" ]]; then
  qemu_args+=(--luks-password "$luks_password")
fi
if [[ -f "$prepare_script" ]]; then
  qemu_args+=(--prepare-script "$prepare_script")
fi
for item in "${check_env[@]}"; do
  qemu_args+=(--check-env "$item")
done

python3 "$SCRIPT_DIR/qemu-install.py" "${qemu_args[@]}"
