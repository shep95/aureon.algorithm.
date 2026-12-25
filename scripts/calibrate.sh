#!/usr/bin/env bash
# Rebuild aureon's importance matrix (model/aureon-imatrix.gguf).
#   scripts/calibrate.sh <aureon-9b-bf16-or-Q8_0-or-Q6_K.gguf> <llama.cpp-dir> [chunks]
# Calibration text: eaddario/imatrix-calibration (combined_all_micro), a public mix of
# text in many languages, code and maths. It is read once to measure which weights
# matter; aureon is not trained on it.
set -euo pipefail
MODEL="${1:?model gguf}"; LLAMA="$(cd "${2:?llama.cpp dir}" && pwd)"; CHUNKS="${3:-40}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
curl -fsSL -o "$TMP/calib.parquet" \
  "https://huggingface.co/datasets/eaddario/imatrix-calibration/resolve/main/combined_all_micro.parquet"
python3 -I -c "import pyarrow.parquet as pq,sys; t=pq.read_table(sys.argv[1]); open(sys.argv[2],'w').write('\n\n'.join(x for x in t.column('content').to_pylist() if x))" \
  "$TMP/calib.parquet" "$TMP/calib.txt"
"$LLAMA/build/bin/llama-imatrix" -m "$MODEL" -f "$TMP/calib.txt" -o "$REPO/model/aureon-imatrix.gguf" -c 512 --chunks "$CHUNKS"
