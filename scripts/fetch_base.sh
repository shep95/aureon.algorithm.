#!/usr/bin/env bash
# Download the Qwen3.5-9B files aureon is built from, pinned to one revision,
# and refuse to continue unless every large file matches its published sha256.
#
#   scripts/fetch_base.sh [dest]        (default: ./base)
set -euo pipefail
# sha256sum on linux and windows git-bash, shasum on macos
sha256() { if command -v sha256sum >/dev/null 2>&1; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }

DEST="${1:-base}"
REV="c202236235762e1c871ad0ccb60c8ee5ba337b9a"   # Qwen/Qwen3.5-9B main, 2026-12-25
# AUREON_BASE_URL points at your own copy of these files; the large ones are still checksum-checked
URL="${AUREON_BASE_URL:-https://huggingface.co/Qwen/Qwen3.5-9B/resolve/${REV}}"
HERE="$(cd "$(dirname "$0")" && pwd)"

mkdir -p "$DEST"
cd "$DEST"

# small files, plus everything sha256-pinned in base.sha256
files=(LICENSE config.json model.safetensors.index.json tokenizer.json chat_template.jinja)
while read -r _ name; do files+=("$name"); done < "$HERE/base.sha256"

for f in $(printf '%s\n' "${files[@]}" | sort -u); do
  # -C - resumes a partial file; curl writes each byte once, so a retry can't duplicate data
  curl -fL --retry 10 --retry-delay 3 --retry-all-errors -C - -o "$f" "$URL/$f" || {
    echo "download failed: $f" >&2; exit 1; }
done

sha256 -c "$HERE/base.sha256"
echo "base files verified in $(pwd)"
