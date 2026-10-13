#!/bin/bash
# WARNING: do not run this script until the production pass is done.
#  - backend/.env now targets the local Docker database, and this script copies it to the server.
#  - docker-compose.prod.yml has no database service, and nothing runs migrations.
#  - These must exist first: the domain sanadi.duckdns.org, the ghcr.io/edamhakim/sanadi-* images,
#    and the Azure resources sanadi-rg and sanadi-vm.
# Run this from your LOCAL machine to copy files and start the stack.
# Usage: bash deploy/3-start.sh 4.211.172.223

# Strip any stray whitespace or carriage returns from the argument
VM_IP=$(printf '%s' "$1" | tr -d '[:space:]\r')

if [ -z "$VM_IP" ]; then
  echo "Usage: bash deploy/3-start.sh <VM_IP>"
  exit 1
fi

echo "==> Copying files to VM ($VM_IP)..."
ssh azureuser@"$VM_IP" "mkdir -p ~/sanadi/backend"
scp docker-compose.prod.yml azureuser@"$VM_IP":~/sanadi/
scp backend/.env azureuser@"$VM_IP":~/sanadi/backend/.env
scp litellm_config.yaml azureuser@"$VM_IP":~/sanadi/litellm_config.yaml
scp backend/litellm.env azureuser@"$VM_IP":~/sanadi/backend/litellm.env

echo "==> Pulling images and starting containers..."
ssh azureuser@"$VM_IP" "cd ~/sanadi && docker compose -f docker-compose.prod.yml pull"
ssh azureuser@"$VM_IP" "cd ~/sanadi && docker compose -f docker-compose.prod.yml up -d"

echo ""
echo "=== Sanadi is live ==="
echo "Django API:  http://$VM_IP:8000"
echo "FastAPI AI:  http://$VM_IP:8001 (internal only)"
echo ""
echo "Logs: ssh azureuser@$VM_IP 'cd ~/sanadi && docker compose -f docker-compose.prod.yml logs -f'"
