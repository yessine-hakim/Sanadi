#!/usr/bin/env bash
# Deploys one commit on the demo VM. Usage: bash ~/sanadi/deploy/remote-deploy.sh <40-hex-sha>
# Exit codes: 0 deployed, 2 bad argument, 3 dirty checkout, 4 migrate failed (old stack still
# running), 5 unhealthy after start. The SHA is untrusted input: validate first, quote always.
set -euo pipefail

SHA="${1:-}"
if ! [[ "$SHA" =~ ^[0-9a-f]{40}$ ]]; then
  echo "error: argument is not a full commit SHA (expected 40 lowercase hex characters)" >&2
  exit 2
fi

REPO="${SANADI_DIR:-$HOME/sanadi}"
DOMAIN="${DEMO_DOMAIN:-sanadi.duckdns.org}"
SERVICES=(caddy litellm django_app worker beat redis fastapi_ai)

docker compose version

cd "$REPO"

# Check out the target commit, then re-run the copy from that commit so steps below always
# match the code being deployed.
if [ "${SANADI_REEXEC:-}" != "1" ]; then
  if [ -n "$(git status --porcelain)" ]; then
    echo "error: $REPO has uncommitted changes; refusing to deploy" >&2
    exit 3
  fi
  git fetch --prune origin
  # An older commit has no script to re-exec into, and would strand the VM without one.
  git cat-file -e "$SHA:deploy/remote-deploy.sh" 2>/dev/null || {
    echo "error: $SHA predates deploy/remote-deploy.sh; cannot deploy it with this pipeline" >&2
    exit 2
  }
  git checkout --detach "$SHA"
  exec env SANADI_REEXEC=1 bash "$REPO/deploy/remote-deploy.sh" "$SHA"
fi

export SANADI_SHA="$SHA"
compose() { docker compose -f docker-compose.demo.yml "$@"; }

supabase_hint() {
  echo "hint: if the database is unreachable, the Supabase free project may be paused; restore it from the Supabase dashboard" >&2
}

unhealthy() {
  echo "error: $1" >&2
  for svc in "${SERVICES[@]}"; do
    echo "--- $svc (last 50 lines) ---" >&2
    compose logs --tail 50 "$svc" >&2 || true
  done
  supabase_hint
  exit 5
}

compose build

if ! compose run --rm migrate; then
  echo "error: migrate failed; the previous stack is still running" >&2
  supabase_hint
  exit 4
fi

compose up -d --wait --wait-timeout 900 || unhealthy "containers did not become healthy"

for path in health healthz; do
  curl -fsS --retry 10 --retry-delay 6 --retry-all-errors -o /dev/null "https://$DOMAIN/$path" \
    || unhealthy "https://$DOMAIN/$path did not answer"
done

# Keep the 3 newest sanadi-* images per repository (docker lists newest first).
for repo in sanadi-django sanadi-fastapi; do
  { docker image ls "$repo" --format '{{.Tag}}' | grep -E '^[0-9a-f]{40}$' || true; } | tail -n +4 |
    while read -r tag; do docker rmi "$repo:$tag" || true; done
done

echo "deployed $SHA to https://$DOMAIN"
