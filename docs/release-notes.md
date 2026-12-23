# ArchOS 0.1.0

First public ArchOS live ISO and offline installer.

## What is included

- Minimal Arch Linux live ISO built with `archiso`, using `linux-zen`.
- Two live sessions:
  - **Xfce** is the default live session with automatic login.
  - **Cinnamon** is available from the LightDM greeter after logging out.
- Offline `dialog` installer that installs **exactly one** desktop environment,
  chosen by the user:
  - Xfce
  - Cinnamon
- Target configuration with locale, timezone, hostname, user account, wheel
  `sudo`, NetworkManager, LightDM, and GRUB for both BIOS and UEFI systems.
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

1. Boot the ISO on a UEFI or BIOS x86_64 machine.
2. Open **Install ArchOS** from the desktop and choose Xfce or Cinnamon.
3. Select the disk to erase, then configure hostname, user, password, locale,
   and timezone.
4. Confirm and wait for the offline installation to finish, then reboot.

The installation uses only the package repository embedded in the ISO. Only
the selected desktop environment is installed on the target.

## Downloads

- `archos-YYYY.MM.DD-x86_64.iso` — bootable hybrid ISO (BIOS and UEFI)
- `archos-YYYY.MM.DD-x86_64.iso.sha256` — SHA-256 checksum

Verify the ISO before booting:

```bash
sha256sum -c archos-YYYY.MM.DD-x86_64.iso.sha256
```

## Notes

- `linux-zen`, all `linux-firmware` packages, and the largest shared/Cinnamon
  packages are reused from the live root filesystem by the installer rather
  than duplicated in the offline repository. The Cinnamon-only set is copied
  only when Cinnamon is selected, so an Xfce installation stays lean.
- ISO size is checked during CI and must remain below 2 GiB (GitHub release
  asset limit).
- The target pacman keyring is initialized during installation so future
  online updates can use the standard Arch repositories once networking is
  available; the offline repository itself is not kept on the target.
