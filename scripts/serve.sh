#!/usr/bin/env bash
# Run aureon with llama.cpp's server, locked down by default.
#
#   scripts/serve.sh <dir-with-gguf-files> [llama-server path]
#
# Env:
#   AUREON_HOST     default 127.0.0.1 (this machine only)
#   AUREON_PORT     default 8080
#   AUREON_API_KEY  required for any host other than 127.0.0.1 / localhost
#   AUREON_CTX      context size, default 32768 (the conversation memory is 4-bit, so this stays small)
#   AUREON_KV       conversation memory type: q8_0 (default), q4_0 (smallest) or f16
#   AUREON_QUANT    default Q4_K_M
#   AUREON_THREADS  default: all cores
set -euo pipefail

DIR="$(cd "${1:?folder with aureon gguf files}" && pwd)"
SERVER="${2:-llama-server}"
HOST="${AUREON_HOST:-127.0.0.1}"
QUANT="${AUREON_QUANT:-Q4_K_M}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"

"$REPO/scripts/verify.sh" "$DIR"

# the release splits the model into parts; llama.cpp loads them from the first one
MODEL="$DIR/aureon-9b-$QUANT.gguf"
[ -f "$MODEL" ] || MODEL="$(ls "$DIR"/aureon-9b-"$QUANT"-00001-of-*.gguf 2>/dev/null | head -1)"
[ -f "$MODEL" ] || { echo "no aureon-9b-$QUANT model file in $DIR" >&2; exit 1; }

args=(
  -m "$MODEL"
  --mmproj "$DIR/aureon-9b-mmproj-f16.gguf"        # vision
  --jinja --chat-template-file "$REPO/model/chat_template.jinja"
  # llama-server asks templates to think unless told not to; aureon answers
  # directly. a request can still send chat_template_kwargs {"enable_thinking": true}.
  --chat-template-kwargs '{"enable_thinking":false}'
  --temp 0.7 --top-p 0.8 --top-k 20 --min-p 0 --presence-penalty 1.5
  -c "${AUREON_CTX:-32768}" -n 4096
  # only 8 of aureon's 32 layers keep a conversation memory (the rest use linear attention),
  # so 32k tokens of 8-bit memory is about 0.5 gb. in testing, 8-bit and 4-bit memory changed one
  # near-tie word in three answers versus 16-bit; see MEASUREMENTS.md
  -fa on -ctk "${AUREON_KV:-q8_0}" -ctv "${AUREON_KV:-q8_0}"
  --cache-reuse 256                                  # reuse the cached system prompt / personality between requests
  --host "$HOST" --port "${AUREON_PORT:-8080}"
  --no-slots                                         # hides other users' prompts from /slots
)
[ -n "${AUREON_THREADS:-}" ] && args+=(-t "$AUREON_THREADS")

# the built-in mtp speed-up head guesses tokens ahead and checks them in one batch. that batch
# costs compute: on a 2-core cpu it made aureon slower (2.40 -> 2.34 tok/s at 3 guesses, 1.93 at 6;
# MEASUREMENTS.md), while machines with spare compute gain from it. AUREON_SPEC=on|off overrides.
SPEC="${AUREON_SPEC:-auto}"
if [ "$SPEC" = auto ]; then
  if [ "$(nproc 2>/dev/null || echo 4)" -ge 8 ] || command -v nvidia-smi >/dev/null 2>&1; then SPEC=on; else SPEC=off; fi
fi
[ "$SPEC" = on ] && args+=(--spec-type draft-mtp --spec-draft-n-max 2)

# repacking copies the weights into cpu-friendly layout in ordinary memory: ~21% faster writing on
# a 2-core cpu (2.04 -> 2.48 tok/s), but the 5.4 gb model then can't be paged out, which crashes
# 8 gb machines once vision loads. auto: repack with 12 gb or more. AUREON_REPACK=on|off overrides.
REPACK="${AUREON_REPACK:-auto}"
if [ "$REPACK" = auto ]; then
  if [ -r /proc/meminfo ]; then MEM_KB=$(awk '/MemTotal/{print $2}' /proc/meminfo)
  else MEM_KB=$(( $(sysctl -n hw.memsize 2>/dev/null || echo 0) / 1024 )); fi
  if [ "${MEM_KB:-0}" -ge 12000000 ]; then REPACK=on; else REPACK=off; fi
fi
[ "$REPACK" = off ] && args+=(--no-repack)

case "$HOST" in
  127.0.0.1|localhost|::1) ;;
  *)
    if [ -z "${AUREON_API_KEY:-}" ]; then
      echo "refusing to listen on $HOST without AUREON_API_KEY. put TLS in front of it too." >&2
      exit 1
    fi ;;
esac
# llama-server answers any web page by default, so it always gets a key. without AUREON_API_KEY a
# random one is made and saved where the gateway reads it (~/.config/aureon/upstream.key, owner-only).
# the key goes through the environment, not the command line, so it never shows in `ps`.
KEYFILE="${XDG_CONFIG_HOME:-$HOME/.config}/aureon/upstream.key"
if [ -z "${AUREON_API_KEY:-}" ]; then
  mkdir -p "$(dirname "$KEYFILE")"; chmod 700 "$(dirname "$KEYFILE")"
  [ -s "$KEYFILE" ] || (umask 077; head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n' > "$KEYFILE")
  AUREON_API_KEY="$(cat "$KEYFILE")"
fi
export LLAMA_API_KEY="$AUREON_API_KEY"

exec "$SERVER" "${args[@]}"
