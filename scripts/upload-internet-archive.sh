#!/usr/bin/env bash
#
# Upload ArchOS ISO files and checksums to Internet Archive.
#
# Usage: scripts/upload-internet-archive.sh <identifier> <title> <file>...
#
set -Eeuo pipefail

fail() {
  printf 'Error: %s\n' "$*" >&2
  exit 1
}

if (( $# < 3 )); then
  printf 'Usage: %s <identifier> <title> <file>...\n' "$0" >&2
  exit 2
fi

identifier="$1"
title="$2"
shift 2

[[ -n "${IA_ACCESS_KEY_ID:-}" && -n "${IA_SECRET_ACCESS_KEY:-}" ]] ||
  fail 'IA_ACCESS_KEY_ID and IA_SECRET_ACCESS_KEY must be set.'
command -v ia >/dev/null 2>&1 ||
  fail 'the Internet Archive ia CLI is not installed.'

[[ "$identifier" =~ ^[a-z0-9][a-z0-9._-]{2,99}$ ]] ||
  fail "invalid Internet Archive identifier: $identifier (use 3-100 lowercase letters, digits, '.', '_' or '-')"

for file in "$@"; do
  [[ -f "$file" ]] || fail "file not found: $file"
done

printf 'Uploading %d files to Internet Archive item %s...\n' "$#" "$identifier"
ia upload "$identifier" "$@" \
  --metadata="title:$title" \
  --metadata="mediatype:software" \
  --metadata="collection:open_source_software" \
  --metadata="creator:ArchOS" \
  --metadata="description:ArchOS Linux live and offline installation ISO images for Xfce and Cinnamon." \
  --metadata="subject:ArchOS;Arch Linux;Linux;ISO;live installer" \
  --metadata="licenseurl:https://opensource.org/license/mit" \
  --checksum \
  --verify \
  --no-derive \
  --retries=10 \
  --sleep=30

printf 'Uploaded to https://archive.org/details/%s\n' "$identifier"
for file in "$@"; do
  printf 'Download: https://archive.org/download/%s/%s\n' \
    "$identifier" "$(basename "$file")"
done

if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
  {
    printf 'identifier=%s\n' "$identifier"
    printf 'url=https://archive.org/details/%s\n' "$identifier"
  } >>"$GITHUB_OUTPUT"
fi
