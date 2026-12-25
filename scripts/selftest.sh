#!/usr/bin/env bash
# Test aureon on your own machine, with no hosted service or CI involved.
#
#   scripts/selftest.sh                                        unit tests
#   scripts/selftest.sh <model-dir> <llama-server> [--offline] plus the whole running stack
#
# --offline (linux) runs everything with no network at all, only this machine's loopback.
# Env as for serve.sh, for example AUREON_MODEL=mini AUREON_LOCAL_BUILD=1.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
export PYTHONDONTWRITEBYTECODE=1

if [ "${3:-}" = --offline ] && [ -z "${AUREON_IN_SANDBOX:-}" ]; then
  exec env AUREON_IN_SANDBOX=1 unshare -rn "$0" "$@"
fi
if [ -n "${AUREON_IN_SANDBOX:-}" ]; then
  # a new network namespace starts with loopback down; bring it up (no other interface exists)
  python3 - <<'PY'
import fcntl, socket, struct
s = socket.socket()
flags = struct.unpack("16sH", fcntl.ioctl(s, 0x8913, struct.pack("16sH", b"lo", 0))[:18])[1]
fcntl.ioctl(s, 0x8914, struct.pack("16sH", b"lo", flags | 1))
PY
  if python3 -c 'import socket; socket.create_connection(("1.1.1.1", 443), 3)' 2>/dev/null; then
    echo "offline mode failed: the internet is still reachable" >&2; exit 1
  fi
  echo "offline: no route to the internet"
fi

bash -n "$REPO"/scripts/*.sh
(cd "$REPO" && python3 -m pytest tests -q -p no:cacheprovider)
[ $# -ge 2 ] || exit 0

WORK="$(mktemp -d)"
export XDG_CONFIG_HOME="$WORK"
"$REPO/scripts/serve.sh" "$1" "$2" > "$WORK/server.log" 2>&1 &
SERVER=$!
trap 'kill "$SERVER" 2>/dev/null || true' EXIT
up=0
for _ in $(seq 1 200); do
  if python3 -c 'import urllib.request as u; u.urlopen("http://127.0.0.1:8080/health", timeout=2)' 2>/dev/null; then up=1; break; fi
  kill -0 "$SERVER" 2>/dev/null || break
  sleep 2
done
[ $up = 1 ] || { echo "model server did not start:" >&2; tail -20 "$WORK/server.log" >&2; exit 1; }
python3 "$REPO/scripts/e2e.py"
