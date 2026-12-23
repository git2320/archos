#!/usr/bin/env bash
#
# Build AUR packages that are not available in the official Arch repositories
# (currently Brave browser) into a small local pacman repository.
#
# Usage: scripts/build-aur-repo.sh [repo-dir] [cache-dir]
#
set -Eeuo pipefail

REPO_DIR="${1:-${ARCHOS_AUR_REPO:-/tmp/archos-aur-repo}}"
CACHE_DIR="${2:-${ARCHOS_AUR_CACHE:-/tmp/archos-aur-cache}}"

if (( EUID != 0 )); then
  printf 'Error: run %s as root.\n' "$0" >&2
  exit 1
fi

for cmd in curl makepkg repo-add bsdtar sha256sum; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    printf 'Error: required command not found: %s\n' "$cmd" >&2
    exit 1
  fi
done

mkdir -p -- "$REPO_DIR" "$CACHE_DIR" "$CACHE_DIR/sources"

# Brave's AUR package uses a prebuilt archive, so no compiler toolchain is
# needed; only its runtime dependencies must be present for makepkg's checks.
pacman -Sy --noconfirm archlinux-keyring >/dev/null
pacman -S --noconfirm --needed \
  alsa-lib gtk3 libxss nss ttf-font fakeroot debugedit binutils >/dev/null
if ! command -v fakeroot >/dev/null 2>&1; then
  printf 'Error: fakeroot is required by makepkg.\n' >&2
  exit 1
fi

aur_tarball="$CACHE_DIR/brave-bin.tar.gz"
curl -fsSL 'https://aur.archlinux.org/cgit/aur.git/snapshot/brave-bin.tar.gz' \
  -o "$aur_tarball"
rm -rf -- "$CACHE_DIR/brave-bin"
tar -xzf "$aur_tarball" -C "$CACHE_DIR"

# makepkg 7 refuses to run as root; run it as an unprivileged user with
# writable cache/output directories.
build_user="aurbuilder"
if ! id -u "$build_user" >/dev/null 2>&1; then
  useradd -m -s /bin/bash "$build_user"
fi
chown -R "$build_user:$build_user" -- "$REPO_DIR" "$CACHE_DIR"
printf 'Building brave-bin from AUR...\n'
su -s /bin/bash "$build_user" -c \
  "cd '$CACHE_DIR/brave-bin' && SRCDEST='$CACHE_DIR/sources' PKGDEST='$REPO_DIR' makepkg --noconfirm --clean"

shopt -s nullglob
packages=("$REPO_DIR"/brave-bin-*.pkg.tar.zst)
shopt -u nullglob
if (( ${#packages[@]} != 1 )); then
  printf 'Error: expected one brave-bin package in %s, found %d.\n' \
    "$REPO_DIR" "${#packages[@]}" >&2
  exit 1
fi

# Useful prebuilt packages from Petexy's linexin-repo (paru AUR helper,
# AppImage launcher, legacy libpng12) are added to the same local repo.
petexy_base="https://petexy.github.io/linexin-repo/x86_64"
petexy_packages=(
  appimagelauncher-2.2.0-9-x86_64.pkg.tar.zst
  libpng12-1.2.59-2-x86_64.pkg.tar.zst
  paru-2.1.0-2-x86_64.pkg.tar.zst
)
for pkg_file in "${petexy_packages[@]}"; do
  if [[ ! -f "$REPO_DIR/$pkg_file" ]]; then
    curl -fsSL "$petexy_base/$pkg_file" -o "$REPO_DIR/$pkg_file"
  fi
  packages+=("$REPO_DIR/$pkg_file")
done

repo-add --quiet "$REPO_DIR/archos-aur.db.tar.gz" "${packages[@]}"
printf 'AUR repository is ready at %s (%d packages)\n' "$REPO_DIR" "${#packages[@]}"
