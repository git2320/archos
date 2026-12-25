#!/usr/bin/env bash
#
# Upload ArchOS ISO files and checksums to Internet Archive.
#
# Usage: scripts/upload-internet-archive.sh <identifier> <title> <file>...
#
# The Internet Archive S3 endpoint rejects uploads with HTTP 503 when its
# global task queue is saturated (the whole upload body is sent before the
# rejection is returned). Poll check_limit first, upload files one at a time,
# and wait for the queue before retrying so a busy archive does not cause
# repeated full-file uploads in a tight loop.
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
command -v curl >/dev/null 2>&1 ||
  fail 'curl is required to query the Internet Archive queue status.'
command -v python3 >/dev/null 2>&1 ||
  fail 'python3 is required to query the Internet Archive queue status.'

[[ "$identifier" =~ ^[a-z0-9][a-z0-9._-]{2,99}$ ]] ||
  fail "invalid Internet Archive identifier: $identifier (use 3-100 lowercase letters, digits, '.', '_' or '-')"

for file in "$@"; do
  [[ -f "$file" ]] || fail "file not found: $file"
done

queue_wait_seconds="${IA_QUEUE_WAIT_SECONDS:-1800}"
upload_attempts="${IA_UPLOAD_ATTEMPTS:-4}"
[[ "$queue_wait_seconds" =~ ^[0-9]+$ ]] ||
  fail "IA_QUEUE_WAIT_SECONDS must be a non-negative integer."
[[ "$upload_attempts" =~ ^[1-9][0-9]*$ ]] ||
  fail "IA_UPLOAD_ATTEMPTS must be a positive integer."

# Print "<over_limit> <total_tasks_queued> <total_global_limit>".
ia_queue_status() {
  local response
  response="$(curl -fsS --connect-timeout 15 --max-time 30 \
    "https://s3.us.archive.org/?check_limit=1&accesskey=${IA_ACCESS_KEY_ID}&bucket=${identifier}")"
  python3 -c '
import json
import sys

data = json.load(sys.stdin)
detail = data.get("detail") or {}
print(
    int(data.get("over_limit", 1)),
    detail.get("total_tasks_queued", "?"),
    detail.get("total_global_limit", "?"),
)
' <<<"$response"
}

wait_for_ia_queue() {
  local deadline=$((SECONDS + queue_wait_seconds))
  local delay=10 attempt=0 status over queued limit

  while :; do
    attempt=$((attempt + 1))
    if status="$(ia_queue_status 2>/dev/null)"; then
      read -r over queued limit <<<"$status"
      if [[ "$over" == "0" ]]; then
        printf 'Internet Archive queue is ready (queued: %s/%s).\n' \
          "$queued" "$limit"
        return 0
      fi
      printf 'Internet Archive queue is busy (queued: %s/%s); waiting %ds before checking again...\n' \
        "$queued" "$limit" "$delay"
    else
      printf 'Could not query the Internet Archive queue status; waiting %ds before checking again...\n' \
        "$delay"
    fi

    if (( SECONDS >= deadline )); then
      fail "Internet Archive upload queue did not become ready within ${queue_wait_seconds}s."
    fi
    sleep "$delay"
    if (( delay < 120 )); then
      delay=$((delay * 2))
      if (( delay > 120 )); then
        delay=120
      fi
    fi
  done
}

upload_file() {
  local file="$1" attempt=1

  while :; do
    wait_for_ia_queue
    printf 'Uploading %s (attempt %d/%d)...\n' \
      "$file" "$attempt" "$upload_attempts"
    if ia upload "$identifier" "$file" \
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
      --retries=0; then
      printf 'Uploaded %s.\n' "$file"
      return 0
    fi
    if (( attempt >= upload_attempts )); then
      fail "failed to upload $file after $upload_attempts attempts."
    fi
    attempt=$((attempt + 1))
    printf 'Upload of %s failed; waiting before attempt %d/%d.\n' \
      "$file" "$attempt" "$upload_attempts" >&2
    sleep 30
  done
}

printf 'Uploading %d files to Internet Archive item %s...\n' "$#" "$identifier"
for file in "$@"; do
  upload_file "$file"
done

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
