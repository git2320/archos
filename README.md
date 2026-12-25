# ArchOS

ArchOS is a minimal Arch Linux live ISO family built with
[archiso](https://github.com/archlinux/archiso). Each flavour boots a
`linux-zen` live environment with a single desktop and installs that desktop
offline to disk.

## Highlights

- **Two flavours:** `archos-xfce` and `archos-cinnamon` ISOs, each containing
  only its own desktop packages and offline repository.
- **Default browser (both flavours):** Brave (`brave-bin` from the AUR) is
  preinstalled and set as the default browser in the live environment and on
  installed systems.
- **Extra tools from Petexy's linexin-repo:** `paru` (AUR helper),
  `appimagelauncher`, and `libpng12` are built into the local package
  repository and reused by the offline installer.
- **Online or offline:** the GTK installer always works completely offline;
  when internet is available it can optionally install extra applications
  (`vlc`, `firefox`) on the installed system.
- **LUKS2 encryption:** the GTK installer can encrypt the root filesystem with
  LUKS2 (on UEFI the ESP stays at `/boot`; on BIOS a separate 1 GiB ext4
  `/boot` partition is created so GRUB can load the kernel).
- **Custom partitioning:** the GTK installer includes a declarative custom
  layout dialog for erasing a disk and creating partitions or reusing existing
  partitions. It supports ext4, Btrfs, and a FAT32 UEFI ESP at `/boot`, with
  optional LUKS2 root encryption. All disk changes are performed by the offline
  backend after confirmation; the frontend never edits disks directly.
- **Filesystem and swap options:** Advanced Setup can select ext4 or Btrfs
  (with `@`/`@home` subvolumes) for automatic wipe installs and configure or
  disable the root swap file (4 GiB by default).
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
- **Hardware and connectivity support:** the kernel's default `linux-firmware`
  set plus Marvell and Qualcomm firmware, NetworkManager/wpa_supplicant, BlueZ
  with the Blueman applet, ModemManager and `usb_modeswitch` for WWAN/USB
  modems, `usbutils`/`pciutils`, exFAT/NTFS/F2FS/XFS/UDF/JFS/LVM/RAID tools,
  Sound Open Firmware and ALSA firmware, and common Intel/AMD Vulkan and
  VA-API drivers. A boot and hotplug helper (`archos-wifi-recover`) retries
  Realtek USB Wi-Fi adapters when the `rtl8xxxu` driver's first firmware probe
  fails with `-EAGAIN` ("Firmware failed to start").
- **Small installer repository:** `linux-zen`, all `linux-firmware` packages,
  hardware support packages, and the largest shared/desktop packages are
  copied from the live root filesystem by the installer instead of being
  duplicated in the offline repository. ISOs are published to the Internet
  Archive without GitHub's 2 GiB release-asset limit.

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
4. For an automatic layout, the selected disk is erased completely. Use
   **Custom partitioning...** to erase a disk with your own partition table or
   to reuse existing partitions (partitions marked Format are erased; unmarked
   partitions keep their data). **Advanced Setup** configures the automatic
   root filesystem (ext4 or Btrfs) and the root swap file.
5. Confirm the summary and wait for the installation to finish.

The GTK frontend only writes the layout description to
`/tmp/installer_config/archos-partitioning.conf`. The offline backend
(`archos-install --config`) validates it and performs all partitioning,
formatting, and encryption after you confirm.

Both a local console and a graphical desktop are installed on the target, with
LightDM starting the desktop you selected. NetworkManager is enabled, so the
installed system can connect to a network later for package updates.

## Requirements

- x86_64 machine with BIOS or UEFI firmware
- At least 4 GiB of RAM for the live environment
- A target disk. Automatic layouts erase it completely; custom layouts can
  erase a selected disk or reuse existing partitions. The live boot disk is
  always excluded and refused as a target.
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
a test disk, reboots the installed disk, logs in as the newly created user,
and runs `scripts/check-installed.sh`:

```bash
# LUKS2 encrypted ext4 automatic layout
sudo ./scripts/test-install.sh out/archos-YYYY.MM.DD-x86_64.iso xfce uefi
sudo ./scripts/test-install.sh out/archos-YYYY.MM.DD-x86_64.iso cinnamon bios

# Declarative custom layouts (UEFI)
sudo ./scripts/test-install.sh out/archos-YYYY.MM.DD-x86_64.iso xfce uefi custom-btrfs
sudo ./scripts/test-install.sh out/archos-YYYY.MM.DD-x86_64.iso cinnamon uefi custom-existing
```

`custom-btrfs` erases a disk, creates an ESP and a LUKS2-encrypted Btrfs root,
and verifies the GPT/ESP flags, filesystem types, active LUKS2 mapper, and
active root swap file. `custom-existing`
prepares existing ESP and ext4 partitions without the ESP flag, preserves a
marker file on the root partition, and verifies that the installer sets the
ESP flag and keeps the data. CI runs both encrypted automatic-layout tests and
both custom-layout tests after the live smoke tests.

## Custom partitioning configuration

The GTK dialog and the `dialog` TUI both produce the declarative layout used by
the offline backend. The same layout can be supplied to
`archos-install --config FILE`:

```bash
PARTITION_LAYOUT='custom'
# Erase this whole disk and create new partitions (empty CUSTOM_DEVICES entries).
CUSTOM_WIPE_DISK='/dev/vda'
CUSTOM_DEVICES=('' '')
CUSTOM_SIZES=('1GiB' 'rest')
CUSTOM_MOUNTPOINTS=('/boot' '/')
CUSTOM_FILESYSTEMS=('vfat' 'btrfs')
CUSTOM_FORMATS=('1' '1')
CUSTOM_ESP=('1' '0')
CUSTOM_BOOT=('0' '0')
```

- `CUSTOM_DEVICES`, `CUSTOM_SIZES`, `CUSTOM_MOUNTPOINTS`, `CUSTOM_FILESYSTEMS`,
  `CUSTOM_FORMATS`, `CUSTOM_ESP`, and `CUSTOM_BOOT` are parallel arrays.
- An empty `CUSTOM_DEVICES` entry creates a new partition on `CUSTOM_WIPE_DISK`
  using its `CUSTOM_SIZES` entry (`512MiB`, `2GiB`, or `rest` for the final
  partition). New partitions must be formatted.
- A non-empty `CUSTOM_DEVICES` entry reuses an existing partition. Set
  `CUSTOM_FORMATS` to `1` to erase/format it or `0` to keep its data; when
  keeping data, the existing filesystem must match `CUSTOM_FILESYSTEMS`.
  Existing partitions must not be on `CUSTOM_WIPE_DISK` or the live boot disk.
- UEFI requires a GPT layout with exactly one vfat ESP mounted at `/boot`.
  BIOS uses MBR (at most four primary partitions) and must not define an ESP;
  BIOS installs with LUKS2 require a separate unencrypted `/boot` partition.
- LUKS2 encrypts the root (`/`) partition and requires that root be formatted.
- `USE_BTRFS='1'` and `SWAP_SIZE_MB` control the automatic wipe layout's root
  filesystem and swap file; custom layouts use their per-entry filesystems and
  still honour `SWAP_SIZE_MB` (`0` disables the swap file).

## Releases and CI

The workflow in `.github/workflows/build.yml` runs on pushes to `main`, pull
requests, manual `workflow_dispatch`, and `v*` tags. It:

- runs ShellCheck and validates the test scripts,
- builds the ISO in a privileged `archlinux:latest` container with `archiso`,
- verifies the SHA-256 checksum,
- boots both flavours in QEMU with both BIOS and UEFI firmware and runs the
  live smoke checks,
- performs full encrypted offline installations on UEFI (Xfce) and BIOS
  (Cinnamon), plus custom create-layout (Btrfs) and existing-partition reuse
  installations on UEFI, then boots and checks the installed systems,
- uploads the ISOs, checksums, and QEMU serial logs as workflow artifacts,
- uploads both ISOs and checksums to the Internet Archive after all tests pass
  (on pushes to `main`, `workflow_dispatch`, and `v*` tags), and
- on tag builds, creates or updates the GitHub Release with release notes and
  the Internet Archive download link only after all tests and the upload pass.

Internet Archive uploads require repository secrets `IA_ACCESS_KEY_ID` and
`IA_SECRET_ACCESS_KEY` from <https://archive.org/account/s3.php>. The aliases
`IA_ACCESS_KEY` and `IA_SECRET_KEY` are also accepted. Without credentials,
non-tag builds skip the upload; tag builds fail rather than publishing a
release without ISO downloads. On `workflow_dispatch`, an optional
`archive_identifier` input selects the destination item; otherwise the
identifier is derived from the Git tag, `main` commit, or run number. Items
are uploaded to the Internet Archive's Community Software collection with
`software` media type and MIT license metadata.

To publish a release:

```bash
git tag v0.1.0
git push origin v0.1.0
```

The manual `.github/workflows/build-iso.yml` workflow builds only the
requested flavour(s) without running the ISO tests. It installs the
`python-internetarchive` CLI, uploads the built ISOs and checksums to the
Internet Archive using the same repository secrets, and creates or updates a
GitHub Release with the Internet Archive download link. It requires
`IA_ACCESS_KEY_ID` and `IA_SECRET_ACCESS_KEY` (or the `IA_ACCESS_KEY` and
`IA_SECRET_KEY` aliases); it fails rather than publishing without credentials.
The upload helper polls the Internet Archive queue limit before uploading each
file, uploads files sequentially, and retries with backoff when the archive
reports `503 SlowDown`; workflow concurrency groups prevent two runs from
uploading the same target at once.
The optional `archive_identifier` input selects the destination item, and the
optional `release_tag` input selects the Git tag; otherwise the tag is derived
from the checked-out tag or a generated `vYYYY.MM.DD-<run number>` tag.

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
  shared-from-live-xfce.list      Xfce-only packages copied from live rootfs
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
  test-install.sh        offline-install and boot test wrapper (automatic and custom layouts)
  upload-internet-archive.sh  uploads ISOs and checksums to archive.org
.github/workflows/       GitHub Actions build, test, and release workflow
docs/release-notes.md    release notes attached to GitHub Releases
```

## Limitations

- The installer supports one straightforward GPT/UEFI or MBR/BIOS layout per
  installation, either automatic or declarative custom, optionally with LUKS2
  root encryption. It does not provide LVM, RAID, resizing/shrinking of
  existing partitions, or encryption of `/boot`/other data partitions.
- Custom Btrfs layouts use the filesystem's top-level subvolume. Automatic
  Btrfs wipe installs create `@` for `/` and `@home` for `/home`; custom
  layouts do not create subvolumes automatically.
- Existing-partition reuse mounts unformatted partitions without erasing them,
  but installing ArchOS still writes system files to the root partition. Use
  the custom create mode to wipe a disk completely.
- It does not implement guided dual-boot installation or automatic OS
  detection for reuse. GRUB has os-prober enabled for detecting another OS
  already present on a different disk, but this is not a tested or supported
  dual-boot workflow.
- Installation itself is completely offline. The target pacman keyring is
  initialized during installation so standard Arch repositories can be used
  for online updates once the system has network access.
