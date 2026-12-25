#!/usr/bin/env bash
# Check aureon's files against the checksums published with this repo.
#   scripts/verify.sh <dir-with-gguf-files>
set -euo pipefail
# sha256sum on linux and windows git-bash, shasum on macos
sha256() { if command -v sha256sum >/dev/null 2>&1; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }
DIR="${1:?folder with aureon gguf files}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
SUMS="$REPO/SHA256SUMS"
cd "$DIR"
# a model you built yourself has its own checksums (build.sh writes them next to it).
# this is opt-in, so a downloaded folder can't vouch for itself.
if [ "${AUREON_LOCAL_BUILD:-0}" = 1 ]; then
  [ -s SHA256SUMS ] || { echo "AUREON_LOCAL_BUILD=1 but there is no SHA256SUMS in $DIR" >&2; exit 1; }
  SUMS="$PWD/SHA256SUMS"
  REPO=""
fi
# check the files that are present; at least one must be, and any present must match
present=$(awk '{print $2}' "$SUMS" | while read -r f; do if [ -n "$f" ] && [ -f "$f" ]; then echo "$f"; fi; done)
[ -n "$present" ] || { echo "no aureon files found in $DIR" >&2; exit 1; }
if [ -n "$REPO" ] && [ -f "$REPO/SHA256SUMS.sig" ] && [ -f "$REPO/allowed_signers" ]; then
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
grep -F -f <(echo "$present") "$SUMS" | sha256 -c - || {
  echo "if you built these files yourself, run again with AUREON_LOCAL_BUILD=1" >&2; exit 1; }
