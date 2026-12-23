#!/usr/bin/env bash
#
# Build a self-contained pacman repository containing the complete dependency
# closure of the target packages. The package files are placed in <repo-dir>
# and indexed as archos.db / archos.db.tar.gz for the offline installer.
#
set -Eeuo pipefail

FLAVOR="${ARCHOS_FLAVOR:-}"
if (( $# > 0 )) && [[ "$1" == --flavor ]]; then
  if (( $# < 3 || $# > 4 )); then
    printf 'Usage: %s [--flavor xfce|cinnamon] <repo-dir> [cache-dir]\n' "$0" >&2
    exit 1
  fi
  FLAVOR="$2"
  shift 2
fi
case "$FLAVOR" in
  ''|xfce|cinnamon) ;;
  *)
    printf 'Error: unsupported flavour: %s\n' "$FLAVOR" >&2
    exit 2
    ;;
esac

if (( $# < 1 || $# > 2 )); then
  printf 'Usage: %s [--flavor xfce|cinnamon] <repo-dir> [cache-dir]\n' "$0" >&2
  exit 1
fi

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"
REPO_DIR="$1"
CACHE_DIR="${2:-${TMPDIR:-/tmp}/archos-offline-cache}"
PACMAN_CONF="/etc/pacman.conf"

if (( EUID != 0 )); then
  printf 'Error: run %s as root so pacman can use a temporary database.\n' "$0" >&2
  exit 1
fi

for cmd in awk mkdir mv pacman repo-add rm; do
  if ! command -v "$cmd" >/dev/null 2>&1; then
    printf 'Error: required command not found: %s\n' "$cmd" >&2
    exit 1
  fi
done

read_list() {
  local file="$1" line
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%%#*}"
    line="${line//[[:space:]]/}"
    if [[ -n "$line" ]]; then
      printf '%s\n' "$line"
    fi
  done <"$file"
}

if [[ -n "$FLAVOR" ]]; then
  list_names=(target-common "target-$FLAVOR")
else
  list_names=(target-common target-cinnamon target-xfce)
fi
for name in "${list_names[@]}"; do
  if [[ ! -f "$ROOT_DIR/packages/$name.list" ]]; then
    printf 'Error: missing package list: %s\n' "$ROOT_DIR/packages/$name.list" >&2
    exit 1
  fi
done

mapfile -t target_packages < <(
  for name in "${list_names[@]}"; do
    read_list "$ROOT_DIR/packages/$name.list"
  done | awk 'NF && !seen[$0]++'
)

shared_lists=(shared-from-live)
if [[ -n "$FLAVOR" ]]; then
  flavor_shared="shared-from-live-$FLAVOR"
  if [[ -f "$ROOT_DIR/packages/$flavor_shared.list" ]]; then
    shared_lists+=("$flavor_shared")
  fi
else
  for file in "$ROOT_DIR"/packages/shared-from-live-*.list; do
    if [[ -f "$file" ]]; then
      shared_lists+=("$(basename "$file" .list)")
    fi
  done
fi

declare -A shared_names=()
for name in "${shared_lists[@]}"; do
  if [[ ! -f "$ROOT_DIR/packages/$name.list" ]]; then
    printf 'Error: missing shared package list: %s\n' "$ROOT_DIR/packages/$name.list" >&2
    exit 1
  fi
  while IFS= read -r pkg; do
    if [[ -n "$pkg" ]]; then
      shared_names["$pkg"]=1
    fi
  done < <(read_list "$ROOT_DIR/packages/$name.list")
done

if (( ${#target_packages[@]} == 0 )); then
  printf 'Error: no target packages were found.\n' >&2
  exit 1
fi

rm -rf -- "$CACHE_DIR" "$REPO_DIR"
mkdir -p -- "$CACHE_DIR/db/sync" "$CACHE_DIR/db/local" "$CACHE_DIR/packages" "$REPO_DIR"

pacman_args=(
  --config "$PACMAN_CONF"
  --dbpath "$CACHE_DIR/db"
  --cachedir "$CACHE_DIR/packages"
  --noconfirm
)

printf 'Resolving and downloading the offline target repository...\n'
pacman "${pacman_args[@]}" -Sy
pacman "${pacman_args[@]}" -Syw --needed "${target_packages[@]}"

shopt -s nullglob
downloaded=("$CACHE_DIR/packages"/*.pkg.tar.zst)
shopt -u nullglob

if (( ${#downloaded[@]} == 0 )); then
  printf 'Error: pacman did not download any packages.\n' >&2
  exit 1
fi

# Packages listed in shared-from-live*.list are copied from the live rootfs by
# the installer and must not be duplicated in the offline repository.
repo_packages=()
for pkg in "${downloaded[@]}"; do
  base="${pkg##*/}"
  pkg_name="$(pacman -Qp "$pkg" 2>/dev/null | awk 'NR == 1 { print $1 }')"
  if [[ -z "$pkg_name" ]]; then
    printf 'Error: could not determine package name for %s\n' "$base" >&2
    exit 1
  fi
  if [[ -n "${shared_names[$pkg_name]:-}" || "$pkg_name" == linux-firmware-* ]]; then
    printf 'Reusing %s from the live root filesystem (not added to offline repo).\n' "$pkg_name"
    rm -f -- "$pkg"
    continue
  fi
  dest="$REPO_DIR/$base"
  mv -- "$pkg" "$dest"
  repo_packages+=("$dest")
done

if (( ${#repo_packages[@]} == 0 )); then
  printf 'Error: no packages were added to the offline repository.\n' >&2
  exit 1
fi

printf 'Indexing %d packages into %s...\n' "${#repo_packages[@]}" "$REPO_DIR"
repo-add --quiet "$REPO_DIR/archos.db.tar.gz" "${repo_packages[@]}"

if [[ ! -e "$REPO_DIR/archos.db" ]]; then
  printf 'Error: repo-add did not create the archos.db symlink.\n' >&2
  exit 1
fi

rm -rf -- "$CACHE_DIR"
printf 'Offline repository is ready at %s (%d packages).\n' "$REPO_DIR" "${#repo_packages[@]}"
