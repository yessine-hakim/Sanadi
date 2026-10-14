#!/usr/bin/env bash
# Run ONCE from your machine (az login and gh auth login first).
# Creates the Entra app GitHub Actions uses to start/deallocate the VM, a workflow SSH key,
# and stores the six repository secrets the demo workflow reads. Re-runnable, but each run generates a
# NEW workflow SSH key and overwrites DEMO_SSH_KEY, so re-run 2-setup-vm.sh (authorized_keys) with the
# new public key afterwards.
# Usage: deploy/setup-github-oidc.sh <host>   (the DuckDNS name or the VM's static IP)
set -euo pipefail

HOST="${1:?usage: deploy/setup-github-oidc.sh <host>}"
REPO="yessine-hakim/Sanadi"
RG="sanadi-rg"
APP_NAME="sanadi-github-demo"
ROLE="Virtual Machine Contributor"

gh auth status >/dev/null
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

# Entra app + service principal
app_id="$(az ad app list --display-name "$APP_NAME" --query '[0].appId' -o tsv)"
if [ -z "$app_id" ]; then
  app_id="$(az ad app create --display-name "$APP_NAME" --query appId -o tsv)"
fi
az ad sp show --id "$app_id" >/dev/null 2>&1 || az ad sp create --id "$app_id" >/dev/null

# Trust only workflows running on main
if [ -z "$(az ad app federated-credential list --id "$app_id" --query "[?name=='github-main'].name" -o tsv)" ]; then
  cat > "$tmp/cred.json" <<JSON
{
  "name": "github-main",
  "issuer": "https://token.actions.githubusercontent.com",
  "subject": "repo:$REPO:ref:refs/heads/main",
  "audiences": ["api://AzureADTokenExchange"]
}
JSON
  cred_path="$tmp/cred.json"
  if command -v cygpath >/dev/null; then cred_path="$(cygpath -w "$cred_path")"; fi
  az ad app federated-credential create --id "$app_id" --parameters "@$cred_path" >/dev/null
fi

# Start/deallocate rights on the resource group only
rg_id="$(az group show --name "$RG" --query id -o tsv)"
if [ -z "$(az role assignment list --assignee "$app_id" --role "$ROLE" --scope "$rg_id" --query '[0].id' -o tsv)" ]; then
  az role assignment create --assignee "$app_id" --role "$ROLE" --scope "$rg_id" >/dev/null
fi

# Workflow SSH key (private half goes straight into a secret) and the VM's host key
ssh-keygen -t ed25519 -N "" -C sanadi-github-demo -f "$tmp/key" >/dev/null
known_hosts="$(ssh-keyscan -t ed25519 "$HOST" 2>/dev/null)"
[ -n "$known_hosts" ] || { echo "error: ssh-keyscan found no host key on $HOST (is the VM up?)" >&2; exit 1; }

gh secret set AZURE_CLIENT_ID --repo "$REPO" --body "$app_id"
gh secret set AZURE_TENANT_ID --repo "$REPO" --body "$(az account show --query tenantId -o tsv)"
gh secret set AZURE_SUBSCRIPTION_ID --repo "$REPO" --body "$(az account show --query id -o tsv)"
gh secret set DEMO_HOST --repo "$REPO" --body "$HOST"
gh secret set DEMO_SSH_KNOWN_HOSTS --repo "$REPO" --body "$known_hosts"
gh secret set DEMO_SSH_KEY --repo "$REPO" < "$tmp/key"

echo ""
echo "Secrets set. Workflow public key (pass it to 2-setup-vm.sh on the VM):"
cat "$tmp/key.pub"
