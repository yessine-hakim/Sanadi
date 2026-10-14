#!/bin/bash
# Run this ONCE from your local machine (needs Azure CLI installed + logged in).
# az login   <-- run this first if not logged in
set -euo pipefail

RESOURCE_GROUP="sanadi-rg"
VM_NAME="sanadi-vm"
LOCATION="francecentral"

# 1. Resource group
az group create \
  --name "$RESOURCE_GROUP" \
  --location "$LOCATION"

# 2. VM — B4ms: 4 vCPU, 16 GB RAM, ~$0.166/hour. Standard SKU public IP is static.
az vm create \
  --resource-group "$RESOURCE_GROUP" \
  --name "$VM_NAME" \
  --image Ubuntu2204 \
  --size Standard_B4ms \
  --admin-username azureuser \
  --generate-ssh-keys \
  --public-ip-sku Standard \
  --output table

# 3. Open ports 80 (HTTP, ACME challenge) and 443 (HTTPS) for Caddy. SSH (22) is open by default.
az vm open-port \
  --resource-group "$RESOURCE_GROUP" \
  --name "$VM_NAME" \
  --port 80 \
  --priority 1001

az vm open-port \
  --resource-group "$RESOURCE_GROUP" \
  --name "$VM_NAME" \
  --port 443 \
  --priority 1002

# 4. Print the public IP
echo ""
echo "=== VM Ready ==="
az vm show \
  --resource-group "$RESOURCE_GROUP" \
  --name "$VM_NAME" \
  --show-details \
  --query publicIps \
  --output tsv
