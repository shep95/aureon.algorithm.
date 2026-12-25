#!/usr/bin/env bash
# Build aureon-mini from Qwen3.5-2B: same template and gateway as aureon, small enough for phones.
#   scripts/build_mini.sh <llama.cpp-dir> [out-dir]
# Downloads the pinned base (4.5 gb), checks it, converts, calibrates and compresses.
# Produces aureon-mini-Q4_K_M.gguf, aureon-mini-Q8_0.gguf, aureon-mini-mmproj-f16.gguf, SHA256SUMS.
set -euo pipefail
# sha256sum on linux and windows git-bash, shasum on macos
sha256() { if command -v sha256sum >/dev/null 2>&1; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }
LLAMA="$(cd "${1:?llama.cpp dir}" && pwd)"
OUT="$(mkdir -p "${2:-dist-mini}" && cd "${2:-dist-mini}" && pwd)"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
REV="15852e8c16360a2fea060d615a32b45270f8a8fc"   # Qwen/Qwen3.5-2B main, 2026-12-25
# AUREON_BASE_URL points at your own copy of these files; the weights are still checksum-checked
URL="${AUREON_BASE_URL:-https://huggingface.co/Qwen/Qwen3.5-2B/resolve/$REV}"
HF="$OUT/.hf"; mkdir -p "$HF"
for f in LICENSE model.safetensors.index.json tokenizer.json model.safetensors-00001-of-00001.safetensors; do
  grep -q " $f\$" "$REPO/scripts/base-mini.sha256" && (cd "$HF" && grep " $f\$" "$REPO/scripts/base-mini.sha256" | sha256 -c - >/dev/null 2>&1) || curl -fL --retry 10 --retry-all-errors -C - -o "$HF/$f" "$URL/$f"
done
(cd "$HF" && sha256 -c "$REPO/scripts/base-mini.sha256")
cp "$REPO"/model-mini/{config.json,chat_template.jinja,tokenizer_config.json,generation_config.json,preprocessor_config.json,video_preprocessor_config.json} "$HF/"
CONVERT=(python3 "$LLAMA/convert_hf_to_gguf.py" "$HF" --metadata "$REPO/model-mini/gguf-metadata.json")
[ -s "$OUT/aureon-mini-bf16.gguf" ] || "${CONVERT[@]}" --outtype bf16 --outfile "$OUT/aureon-mini-bf16.gguf"
[ -s "$OUT/aureon-mini-mmproj-f16.gguf" ] || "${CONVERT[@]}" --mmproj --outtype f16 --outfile "$OUT/aureon-mini-mmproj-f16.gguf"
IMX=()
[ -s "$REPO/model-mini/aureon-mini-imatrix.gguf" ] && IMX=(--imatrix "$REPO/model-mini/aureon-mini-imatrix.gguf")
for q in Q4_K_M Q8_0; do
  [ -s "$OUT/aureon-mini-$q.gguf" ] || "$LLAMA/build/bin/llama-quantize" ${IMX[@]+"${IMX[@]}"} "$OUT/aureon-mini-bf16.gguf" "$OUT/aureon-mini-$q.gguf" "$q"
done
[ "${KEEP_BF16:-0}" = 1 ] || rm -f "$OUT/aureon-mini-bf16.gguf"
rm -rf "$HF"
(cd "$OUT" && sha256 aureon-mini-*.gguf > SHA256SUMS && cat SHA256SUMS)
