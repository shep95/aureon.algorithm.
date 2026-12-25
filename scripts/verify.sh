#!/usr/bin/env bash
# Check aureon's files against the checksums published with this repo.
#   scripts/verify.sh <dir-with-gguf-files>
set -euo pipefail
# sha256sum on linux and windows git-bash, shasum on macos
sha256() { if command -v sha256sum >/dev/null 2>&1; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }
DIR="${1:?folder with aureon gguf files}"
SUMS="$(cd "$(dirname "$0")/.." && pwd)/SHA256SUMS"
cd "$DIR"
# check the files that are present; at least one must be, and any present must match
present=$(awk '{print $2}' "$SUMS" | while read -r f; do if [ -n "$f" ] && [ -f "$f" ]; then echo "$f"; fi; done)
[ -n "$present" ] || { echo "no aureon files found in $DIR" >&2; exit 1; }
REPO="$(dirname "$SUMS")"
if [ -f "$REPO/SHA256SUMS.sig" ] && [ -f "$REPO/allowed_signers" ]; then
  # the checksum list itself must carry the release signature
  ssh-keygen -Y verify -f "$REPO/allowed_signers" -I releases@houseofasher -n aureon-release \
    -s "$REPO/SHA256SUMS.sig" < "$SUMS" || { echo "signature check failed" >&2; exit 1; }
fi
# a split model is only whole when every one of its parts is there
for f in $present; do
  case "$f" in
    *-of-*.gguf)
      set_name="${f%-*-of-*}"
      for part in $(awk '{print $2}' "$SUMS" | grep -F "$set_name-"); do
        [ -f "$part" ] || { echo "missing part: $part" >&2; exit 1; }
      done ;;
  esac
done
grep -F -f <(echo "$present") "$SUMS" | sha256 -c -
