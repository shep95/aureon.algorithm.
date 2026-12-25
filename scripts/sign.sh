#!/usr/bin/env bash
# Sign SHA256SUMS with your ssh key so people can check a release came from you.
#   scripts/sign.sh [~/.ssh/id_ed25519]
# Writes SHA256SUMS.sig. Put your public key in allowed_signers (one line:
#   releases@houseofasher ssh-ed25519 AAAA...) and commit both.
set -euo pipefail
KEY="${1:-$HOME/.ssh/id_ed25519}"
cd "$(dirname "$0")/.."
ssh-keygen -Y sign -f "$KEY" -n aureon-release SHA256SUMS
echo "signed: SHA256SUMS.sig"
