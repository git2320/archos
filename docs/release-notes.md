# ArchOS 0.3.0

Two dedicated live ISO flavours, GTK4 installer, Manjaro-style Xfce defaults,
and Brave browser preinstalled.

## What is included

- Two minimal Arch Linux live ISOs built with `archiso`, using `linux-zen`:
  - `archos-xfce-*.iso` — Xfce live session with Manjaro-style panel, Whisker
    Menu, shortcuts, and theming.
  - `archos-cinnamon-*.iso` — Cinnamon live session.
  - Each flavour installs only its own desktop and offline package repository,
    leaving room for additional default applications under the 2 GiB limit.
- Brave browser (`brave-bin` from the AUR) is preinstalled and set as the
  default browser on the Xfce flavour.
- `paru`, `appimagelauncher`, and `libpng12` are included from Petexy's
  `linexin-repo` for AUR and AppImage support.
- The GTK installer works completely offline and can optionally install
  online extra packages (`vlc`, `firefox`) when internet is available.
- Optional LUKS2 root encryption in the GTK installer. UEFI installs keep the
  ESP unencrypted at `/boot`; BIOS encrypted installs use a separate unencrypted
  1 GiB `/boot` partition so GRUB can load the kernel before unlocking root.
- GTK4 graphical installer adapted from Linexin Installer and wired to the
  ArchOS offline backend; desktop launchers are trusted automatically. The
  `dialog` installer remains available as `sudo archos-install`.
- Target configuration with locale, timezone, hostname, user account, wheel
  `sudo`, NetworkManager, LightDM, and GRUB for both BIOS and UEFI systems.
- CI additionally performs full encrypted offline installations and boots the
  installed systems under both UEFI and BIOS.
- Conservative Garuda Linux-inspired performance tuning:
  - `zram-generator` with zstd
  - `vm.swappiness=133`
  - `kernel.sched_cfs_bandwidth_slice_us=3000`
  - `net.ipv4.tcp_fin_timeout=5`
  - `kernel.nmi_watchdog=0`
  - higher system/user file descriptor and process limits
  - zswap disabled via `systemd-tmpfiles`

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
3. Select the disk to erase, then configure language, timezone, keyboard,
   hostname, user, and password.
4. Confirm and wait for the offline installation to finish, then reboot.

The installation uses only the package repository embedded in the ISO and
installs the flavour's desktop environment.

## Downloads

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
- ISO size is checked during CI and must remain below 2 GiB (GitHub release
  asset limit).
- The target pacman keyring is initialized during installation so future
  online updates can use the standard Arch repositories once networking is
  available; the offline repository itself is not kept on the target.
- The installer still erases one selected disk and does not implement LVM,
  RAID, custom partitioning, or guided dual-boot installation.
- The Xfce flavour includes `gvfs` so desktop launchers can store trusted
  checksum metadata.
