# ArchOS 0.4.0

Custom declarative partitioning, Btrfs and swap options, and a stricter
backend-only disk workflow on top of the existing two-flavour offline ISO.

## What is included

- Two minimal Arch Linux live ISOs built with `archiso`, using `linux-zen`:
  - `archos-xfce-*.iso` — Xfce live session with Manjaro-style panel, Whisker
    Menu, shortcuts, and theming, plus Brave as the default browser.
  - `archos-cinnamon-*.iso` — Cinnamon live session, also with Brave as the
    default browser.
  - Each flavour installs only its own desktop and offline package repository.
- `paru`, `appimagelauncher`, and `libpng12` are included from Petexy's
  `linexin-repo` for AUR and AppImage support.
- The GTK installer works completely offline and can optionally install
  online extra packages (`vlc`, `firefox`) when internet is available.
- **Custom partitioning:** the GTK installer includes a declarative custom
  layout dialog with two modes:
  - erase a selected disk and create a custom partition layout, or
  - reuse existing partitions, choosing mountpoints, filesystems, and whether
    each partition is formatted or kept.
  - Supports ext4, Btrfs, and a FAT32 UEFI ESP mounted at `/boot`; UEFI uses
    GPT and BIOS uses MBR. Existing-partition reuse keeps unformatted data.
  - Optional LUKS2 root encryption remains available. On UEFI the ESP stays at
    `/boot`; BIOS encrypted installs require a separate unencrypted `/boot`
    partition so GRUB can load the kernel.
  - The `dialog` TUI (`sudo archos-install`) offers equivalent automatic,
    custom-create, and custom-existing flows. Both frontends and the
    non-interactive `archos-install --config FILE` interface use the same
    validated declarative layout.
  - The GTK frontend only writes the layout description; all destructive disk
    operations are performed by the offline backend after confirmation. The
    legacy direct disk-mutating frontend widgets and external disk-editor
    launch paths were removed.
  - Validation rejects malformed layouts, missing root or ESP, filesystem
    mismatches on reused partitions, oversized requests, duplicate devices or
    mountpoints, and the live boot disk.
- **Filesystem and swap options:** Advanced Setup in the GTK installer can
  select ext4 or Btrfs for automatic wipe installs. Btrfs automatic installs
  use `@` for `/` and `@home` for `/home`. Swap can be disabled or sized as a
  root swap file (4 GiB by default), including Btrfs-compatible allocation.
- `btrfs-progs` is installed on the target and included in the live image and
  offline repository.
- **Hardware support:** the live image and installed target include the default
  `linux-firmware` packages plus Marvell and Qualcomm firmware, BlueZ with
  Blueman, ModemManager with `usb_modeswitch`, `usbutils`, exFAT/NTFS/F2FS/XFS/
  UDF/JFS/LVM/RAID tools, Thunderbolt and power-profile support, Sound Open
  Firmware and ALSA firmware, and common Intel/AMD Vulkan and VA-API drivers.
  Bluetooth and ModemManager services are enabled, and `archos-wifi-recover`
  retries Realtek USB Wi-Fi adapters whose first `rtl8xxxu` firmware probe
  fails with `-EAGAIN`.
- Optional LUKS2 root encryption, target configuration with locale, timezone,
  hostname, user account, wheel `sudo`, NetworkManager, LightDM, and GRUB for
  both BIOS and UEFI systems.
- Conservative Garuda Linux-inspired performance tuning:
  - `zram-generator` with zstd
  - `vm.swappiness=133`
  - `kernel.sched_cfs_bandwidth_slice_us=3000`
  - `net.ipv4.tcp_fin_timeout=5`
  - `kernel.nmi_watchdog=0`
  - higher system/user file descriptor and process limits
  - zswap disabled via `systemd-tmpfiles`
- CI boots both flavours under BIOS and UEFI for live smoke checks, performs
  encrypted automatic installations under UEFI and BIOS, and performs custom
  create-layout (LUKS2 Btrfs) and existing-partition reuse installations under
  UEFI.

## Live credentials

- User: `archos`
- Password: `archos`
- Live `sudo`: passwordless for user `archos`
- Root password: empty in the live session

Installed systems use the user name and password chosen in the installer;
the root account is locked.

## Installation

1. Boot the `archos-xfce` or `archos-cinnamon` ISO on a UEFI or BIOS x86_64
   machine.
2. Open **Install ArchOS** from the desktop (or run `sudo archos-install`).
3. Select the disk and choose an automatic layout or configure **Custom
   partitioning...**. Configure language, timezone, keyboard, hostname, user,
   and password; optionally enable LUKS2 encryption and Advanced Setup options.
4. Confirm and wait for the offline installation to finish, then reboot.

The installation uses only the package repository embedded in the ISO and
installs the flavour's desktop environment.

## Downloads

ISOs and checksums are published to the Internet Archive because GitHub release
assets are capped at 2 GiB per file:

- `archos-xfce-YYYY.MM.DD-x86_64.iso` (+ `.sha256`)
- `archos-cinnamon-YYYY.MM.DD-x86_64.iso` (+ `.sha256`)

Verify the ISO before booting:

```bash
sha256sum -c archos-<flavour>-YYYY.MM.DD-x86_64.iso.sha256
```

## Notes

- `linux-zen`, all `linux-firmware` packages, Brave, and the largest shared
  packages are reused from the live root filesystem by the installer rather
  than duplicated in the offline repository.
- ISOs are uploaded to the Internet Archive after CI tests pass, removing the
  former 2 GiB GitHub release asset limit.
- The target pacman keyring is initialized during installation so future
  online updates can use the standard Arch repositories once networking is
  available; the offline repository itself is not kept on the target.
- The installer still does not implement LVM, RAID, resizing/shrinking of
  existing partitions, encryption of `/boot` or data partitions, or guided
  dual-boot installation. Existing-partition reuse mounts unformatted
  partitions without erasing them, but installing ArchOS writes system files
  to the root partition. Custom Btrfs layouts use the top-level subvolume.
- The Xfce flavour includes `gvfs` so desktop launchers can store trusted
  checksum metadata.
