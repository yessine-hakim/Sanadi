#!/bin/bash
# Run this ONCE ON the VM after SSH-ing in:
#   scp deploy/2-setup-vm.sh azureuser@<VM_HOST>:
#   ssh azureuser@<VM_HOST>
#   bash 2-setup-vm.sh "<workflow public key printed by setup-github-oidc.sh>"
set -euo pipefail

WORKFLOW_PUBKEY="${1:-}"
case "$WORKFLOW_PUBKEY" in
  ssh-*) ;;
  *) echo "usage: bash 2-setup-vm.sh \"<workflow public key>\"  (printed by setup-github-oidc.sh)" >&2; exit 2 ;;
esac

REPO_URL="git@github.com:yessine-hakim/Sanadi.git"
KEY="$HOME/.ssh/sanadi_repo"
SSH_CMD="ssh -i $KEY -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"

# 1. Docker (the workflow's SSH login picks up the docker group; this shell does not need it)
if ! command -v docker >/dev/null; then
  curl -fsSL https://get.docker.com | sh
fi
sudo usermod -aG docker azureuser

# 2. Read-only deploy key for the repo
mkdir -p ~/.ssh
chmod 700 ~/.ssh
if [ ! -f "$KEY" ]; then
  ssh-keygen -t ed25519 -N "" -C sanadi-vm-deploy -f "$KEY"
fi
echo ""
echo "Public deploy key:"
cat "$KEY.pub"
echo ""
echo "Add it as a read-only deploy key on GitHub (repo Settings > Deploy keys; leave 'Allow write access' off)."
read -r -p "Press Enter once the key is added... "

# 3. Clone, and remember the key for later fetches
if [ ! -d ~/sanadi/.git ]; then
  GIT_SSH_COMMAND="$SSH_CMD" git clone "$REPO_URL" ~/sanadi
fi
git -C ~/sanadi config core.sshCommand "$SSH_CMD"

# 4. Let the demo workflow SSH in
touch ~/.ssh/authorized_keys
chmod 600 ~/.ssh/authorized_keys
grep -qxF "$WORKFLOW_PUBKEY" ~/.ssh/authorized_keys || echo "$WORKFLOW_PUBKEY" >> ~/.ssh/authorized_keys

echo ""
echo "=== VM ready ==="
echo "Next, from your machine: deploy/push-env.sh <host>, then deploy/sync-models.sh <host>"
