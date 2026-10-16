#!/usr/bin/env bash
# Copies the demo env files and LiteLLM config to the VM. Never prints their contents.
# Usage: deploy/push-env.sh <host>   (run after 2-setup-vm.sh, so ~/sanadi exists)
set -euo pipefail

HOST="${1:?usage: deploy/push-env.sh <host>}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# local file -> path on the VM
copies=(
  "backend/.env.demo:sanadi/backend/.env"
  "backend/litellm.env:sanadi/backend/litellm.env"
  "backend/jwt-private.env.demo:sanadi/backend/jwt-private.env"
  "backend/litellm_config.yaml:sanadi/backend/litellm_config.yaml"
)

for pair in "${copies[@]}"; do
  if [ ! -f "${pair%%:*}" ]; then
    src="${pair%%:*}"
    case "$src" in
      backend/.env.demo) tmpl=backend/.env.demo.example ;;
      backend/jwt-private.env.demo) tmpl=backend/jwt-private.env.example ;;
      *) tmpl="$src.example" ;;
    esac
    echo "error: $src is missing (see $tmpl)" >&2
    exit 1
  fi
done

for pair in "${copies[@]}"; do
  scp -- "${pair%%:*}" "azureuser@$HOST:${pair#*:}"
done
ssh -- "azureuser@$HOST" 'chmod 600 ~/sanadi/backend/.env ~/sanadi/backend/litellm.env ~/sanadi/backend/jwt-private.env'
echo "pushed ${#copies[@]} files to $HOST"
