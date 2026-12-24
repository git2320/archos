# ArchOS

ArchOS is a minimal Arch Linux live ISO family built with
[archiso](https://github.com/archlinux/archiso). Each flavour boots a
`linux-zen` live environment with a single desktop and installs that desktop
offline to disk.

## Highlights

- **Two flavours:** `archos-xfce` and `archos-cinnamon` ISOs, each containing
  only its own desktop packages and offline repository. This leaves room in the
  2 GiB ISO limit for additional default applications.
- **Default browser (Xfce flavour):** Brave (`brave-bin` from the AUR) is
  preinstalled and set as the default browser. Keeping it on the Xfce flavour
  keeps the Cinnamon ISO below the 2 GiB limit.
- **Extra tools from Petexy's linexin-repo:** `paru` (AUR helper),
  `appimagelauncher`, and `libpng12` are built into the local package
  repository and reused by the offline installer.
- **Online or offline:** the GTK installer always works completely offline;
  when internet is available it can optionally install extra applications
  (`vlc`, `firefox`) on the installed system.
- **LUKS2 encryption:** the GTK installer can encrypt the root filesystem with
  LUKS2 (on UEFI the ESP stays at `/boot`; on BIOS a separate 1 GiB ext4
  `/boot` partition is created so GRUB can load the kernel).
- **Live environment:** automatic login to the flavour's desktop. The Xfce
  flavour uses Manjaro-style panel, Whisker Menu, keyboard shortcuts, and
  theming.
- **Offline installer:** a GTK4 installer (adapted from
  [Linexin Installer](https://github.com/Petexy/linexin-installer), GPL-3.0)
  backed by the ArchOS offline installer. It collects language, timezone,
  keyboard, disk, and user settings, then installs from the local package
  repository on the ISO without a network connection. The `dialog` TUI remains
  available as `sudo archos-install` (or
  `sudo archos-install --config FILE` for non-interactive use).
- **Kernel:** `linux-zen` with a conservative subset of Garuda Linux-inspired
  performance tuning (zram with zstd, swappiness, CFS bandwidth slice, TCP
  FIN timeout, console log level, NMI watchdog, file descriptor limits, and
  zswap disabled).
- **Small image:** `linux-zen`, all `linux-firmware` packages, and the largest
  shared/desktop packages are copied from the live root filesystem by the
  installer instead of being duplicated in the offline repository.

## Live credentials

| Account | Password | Notes |
| --- | --- | --- |
| `archos` | `archos` | Member of `wheel`; passwordless `sudo` in the live session |
| `root` | *(empty)* | Locked on installed systems |

The installed system has no default password: the installer creates the user
account and password you choose.

## Installing

1. Boot the ISO on a UEFI or BIOS x86_64 machine.
2. On the live desktop, open **Install ArchOS** (or run
   `sudo archos-install` in a terminal).
3. Choose Xfce or Cinnamon, select the target disk, and fill in the hostname,
   user, password, locale, and timezone. Optionally enable **Encrypt root
   filesystem (LUKS2)** and enter a disk passphrase.
4. Confirm the summary and wait for the installation to finish. The selected
   disk is erased completely.

Both a local console and a graphical desktop are installed on the target, with
LightDM starting the desktop you selected. NetworkManager is enabled, so the
installed system can connect to a network later for package updates.

## Requirements

- x86_64 machine with BIOS or UEFI firmware
- At least 4 GiB of RAM for the live environment
- A disk that can be dedicated to the installation (all data on it is erased)
- For the CI build: GitHub Actions provides the x86_64 environment; local
  builds require an x86_64 Arch Linux host with root privileges

## Building locally

On an up-to-date x86_64 Arch Linux host:

```bash
sudo pacman -S --needed archiso git shellcheck fakeroot
sudo ./scripts/build.sh --flavor xfce
sudo ./scripts/build.sh --flavor cinnamon
```

The build automatically creates a local AUR repository containing Brave via
`scripts/build-aur-repo.sh` (downloaded once into `/tmp/archos-aur-cache`). To
share that repository between builds, set `ARCHOS_AUR_REPO` to its path.

The script:

1. stages the `archiso/` profile into `work/profile`,
2. generates the live package list from the selected flavour's
   `packages/*.list` files,
3. runs `scripts/build-offline-repo.sh --flavor <flavour>` to download the
   offline dependency closure into `work/profile/airootfs/opt/archos/repo`
   and index it as `archos.db`,
4. runs `mkarchiso`, and
5. writes `out/archos-<flavour>-YYYY.MM.DD-x86_64.iso` and its `.sha256`
   checksum.

## Testing

The QEMU smoke test boots the built ISO, logs in on the serial console as
`archos`, and checks that:

- the flavour-selected desktop starts via LightDM and the other desktop is
  absent,
- all shared live packages are installed and the offline installer commands,
  manifests, and indexed offline repository are present,
- the live user has passwordless `sudo` and the live root password is empty,
- `linux-zen`, zram swap, NetworkManager, and the performance tuning are active,
- the Xfce installer launcher is trusted by Xfce, and shared packages are not
  duplicated in the offline repository.

Run it locally on an x86_64 Arch Linux host with the test dependencies:

```bash
sudo pacman -S --needed python qemu-base seabios edk2-ovmf
sudo ./scripts/test-iso.sh out/archos-YYYY.MM.DD-x86_64.iso
```

Pass `bios` or `uefi` after the ISO path to test a single firmware mode. The
script uses KVM when `/dev/kvm` is usable and falls back to TCG otherwise, and
writes serial logs to `out/qemu-live-*.log`.

The full installation test boots the ISO, runs `archos-install --config` against
a blank disk with LUKS2 encryption enabled, reboots the installed disk, unlocks
the encrypted root, logs in as the newly created user, and runs
`scripts/check-installed.sh`:

```bash
sudo ./scripts/test-install.sh out/archos-YYYY.MM.DD-x86_64.iso xfce uefi
sudo ./scripts/test-install.sh out/archos-YYYY.MM.DD-x86_64.iso cinnamon bios
```

CI runs both encrypted install tests after the live smoke tests.

## Releases and CI

The workflow in `.github/workflows/build.yml` runs on pushes to `main`, pull
requests, manual `workflow_dispatch`, and `v*` tags. It:

- runs ShellCheck and validates the test scripts,
- builds the ISO in a privileged `archlinux:latest` container with `archiso`,
- verifies the SHA-256 checksum and rejects ISOs of 2 GiB or larger,
- boots both flavours in QEMU with both BIOS and UEFI firmware and runs the
  live smoke checks,
- performs full encrypted offline installations on UEFI (Xfce) and BIOS
  (Cinnamon), then boots and checks the installed systems,
- uploads the ISOs, checksums, and QEMU serial logs as workflow artifacts, and
- on tag builds, creates or updates the GitHub Release with both ISOs and their
  checksums attached only after all boot and installation tests pass.

To publish a release:

```bash
git tag v0.1.0
git push origin v0.1.0
```

## Verifying a release

```bash
sha256sum -c archos-YYYY.MM.DD-x86_64.iso.sha256
```

## Project layout

```text
archiso/                 archiso profile, live root filesystem and boot config
  airootfs/              live files, users, LightDM config and installer
  efiboot/               systemd-boot configuration
  syslinux/              BIOS boot configuration
packages/                package manifests
  target-common.list     packages installed for both desktops
  target-xfce.list       packages installed only for Xfce
  target-cinnamon.list   packages installed only for Cinnamon
  shared-from-live.list  packages copied from the live rootfs by the installer
  shared-from-live-cinnamon.list  Cinnamon-only packages copied from live rootfs
  live-only.list         packages present only in the live environment
scripts/
  build-offline-repo.sh  downloads and indexes the offline target repository
  build.sh               builds the ISO and checksum
  check-live.sh          live-environment smoke checks run inside the VM
  check-installed.sh     smoke checks run on a booted installed system
  qemu-smoke.py          boots the ISO over serial and runs the live checks
  qemu-install.py        performs an offline install in QEMU and boots it
  test-iso.sh            BIOS/UEFI QEMU live-test wrapper
  test-install.sh        encrypted offline-install and boot test wrapper
.github/workflows/       GitHub Actions build, test, and release workflow
docs/release-notes.md    release notes attached to GitHub Releases
```

## Limitations

- The installer targets one dedicated disk with a straightforward GPT/UEFI or
  MBR/BIOS layout, optionally with LUKS2 root encryption. It does not provide
  custom partitioning, LVM, RAID, or resizing/shrinking of existing partitions.
- It erases the selected disk completely, so it does not implement guided
  dual-boot installation. GRUB has os-prober enabled for detecting another OS
  already present on a different disk, but this is not a tested or supported
  dual-boot workflow.
- Installation itself is completely offline. The target pacman keyring is
  initialized during installation so standard Arch repositories can be used
  for online updates once the system has network access.
