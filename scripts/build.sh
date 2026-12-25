#!/usr/bin/env bash
# Build aureon from verified Qwen3.5-9B files.
#
#   scripts/build.sh <base-dir> <llama.cpp-dir> [out-dir]
#
# Produces in out-dir (default ./dist):
#   aureon-9b-Q4_K_M-0000N-of-0000N.gguf  language model + mtp speed-up head, 4-bit, in parts
#   aureon-9b-mmproj-f16.gguf vision encoder, kept at 16-bit
#   SHA256SUMS
#
# Env: QUANTS="Q4_K_M Q3_K_M" (default) or add Q5_K_M, Q6_K, Q8_0; IMATRIX=file to use another importance matrix, KEEP_BF16=1 to keep the
# 18 GB intermediate file. Needs ~45 GB free disk and ~8 GB RAM. Run nothing
# else heavy at the same time: the conversion alone can use most of 8 GB.
set -euo pipefail
# sha256sum on linux and windows git-bash, shasum on macos
sha256() { if command -v sha256sum >/dev/null 2>&1; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }

BASE="$(cd "${1:?base dir}" && pwd)"
LLAMA="$(cd "${2:?llama.cpp dir}" && pwd)"
OUT="$(mkdir -p "${3:-dist}" && cd "${3:-dist}" && pwd)"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
QUANTS="${QUANTS:-Q4_K_M Q3_K_M}"

(cd "$BASE" && sha256 -c "$REPO/scripts/base.sha256")

# aureon's folder: Qwen's weights (hard links, no copy) + aureon's own files.
# vocab.json and merges.txt are left out: tokenizer.json already holds them.
HF="$OUT/.hf"
rm -rf "$HF"; mkdir -p "$HF"
for f in "$BASE"/model.safetensors-*.safetensors "$BASE"/model.safetensors.index.json "$BASE"/tokenizer.json "$BASE"/LICENSE; do
  ln -f "$f" "$HF/" 2>/dev/null || cp "$f" "$HF/"
done
cp "$REPO"/model/{config.json,chat_template.jinja,tokenizer_config.json,generation_config.json,preprocessor_config.json,video_preprocessor_config.json} "$HF/"

CONVERT=(python3 "$LLAMA/convert_hf_to_gguf.py" "$HF" --metadata "$REPO/model/gguf-metadata.json" --use-temp-file)
BF16="$OUT/aureon-9b-bf16.gguf"
[ -s "$BF16" ] || "${CONVERT[@]}" --outtype bf16 --outfile "$BF16"
[ -s "$OUT/aureon-9b-mmproj-f16.gguf" ] || "${CONVERT[@]}" --mmproj --outtype f16 --outfile "$OUT/aureon-9b-mmproj-f16.gguf"

# calibrated compression: the importance matrix (shipped in model/) tells the
# quantizer which weights matter most. it measures, it doesn't train.
IMATRIX="${IMATRIX:-$REPO/model/aureon-imatrix.gguf}"
IMX=()
[ -s "$IMATRIX" ] && IMX=(--imatrix "$IMATRIX")
for q in $QUANTS; do
  dst="$OUT/aureon-9b-$q.gguf"
  [ -s "$dst" ] || "$LLAMA/build/bin/llama-quantize" ${IMX[@]+"${IMX[@]}"} "$BF16" "$dst" "$q"
done

[ "${KEEP_BF16:-0}" = 1 ] || rm -f "$BF16"
rm -rf "$HF"

# split each model into parts under GitHub's 2 GB release limit
for q in $QUANTS; do
  whole="$OUT/aureon-9b-$q.gguf"
  if [ "$(wc -c < "$whole")" -gt 2000000000 ]; then
    "$LLAMA/build/bin/llama-gguf-split" --split --split-max-size 1900M "$whole" "$OUT/aureon-9b-$q"
    rm -f "$whole"
  fi
done
(cd "$OUT" && sha256 aureon-9b-*.gguf > SHA256SUMS && cat SHA256SUMS)
