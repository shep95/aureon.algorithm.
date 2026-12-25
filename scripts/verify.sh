#!/usr/bin/env bash
# Check aureon's files against the checksums published with this repo.
#   scripts/verify.sh <dir-with-gguf-files>
set -euo pipefail
DIR="${1:?folder with aureon gguf files}"
SUMS="$(cd "$(dirname "$0")/.." && pwd)/SHA256SUMS"
cd "$DIR"
# check the files that are present; at least one must be, and any present must match
present=$(awk '{print $2}' "$SUMS" | while read -r f; do [ -f "$f" ] && echo "$f"; done)
[ -n "$present" ] || { echo "no aureon files found in $DIR" >&2; exit 1; }
grep -F -f <(echo "$present") "$SUMS" | sha256sum -c -
