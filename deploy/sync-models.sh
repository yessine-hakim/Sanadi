#!/usr/bin/env bash
# Copies the model weights (gitignored, not in images) to the VM. Re-run after weights change.
# Usage: deploy/sync-models.sh <host>   (needs rsync; on Windows run it from WSL)
set -euo pipefail

HOST="${1:?usage: deploy/sync-models.sh <host>}"
command -v rsync >/dev/null || { echo "error: rsync not found (on Windows use WSL)" >&2; exit 1; }

# Relative paths: rsync reads "C:/..." as host:path.
cd "$(dirname "${BASH_SOURCE[0]}")/../backend/fastapi_ai"

for svc in clinic screening nutrition; do
  [ -d "$svc/models" ] || { echo "error: backend/fastapi_ai/$svc/models is missing" >&2; exit 1; }
done

ssh -- "azureuser@$HOST" 'mkdir -p ~/sanadi/models'
for svc in clinic screening nutrition; do
  rsync -az --delete "$svc/models/" "azureuser@$HOST:sanadi/models/$svc/"
done
echo "synced models to $HOST"
