# Demo deployment

The demo runs on one Azure VM (`sanadi-vm`, resource group `sanadi-rg`, francecentral) behind Caddy at `https://sanadi.duckdns.org`. The Next.js frontend is on Vercel; the database is a Supabase free project. A GitHub Actions workflow (`.github/workflows/demo.yml`) starts the VM and runs `deploy/remote-deploy.sh <sha>` on it.

## One-time setup, in this order

Run these from the repo root on your machine (Git Bash on Windows), except step 4.

1. **Provision the VM:** `az login`, then `bash deploy/1-provision-vm.sh`. It prints the static public IP.
2. **DuckDNS:** point `sanadi.duckdns.org` at that IP.
3. **GitHub OIDC and secrets:** `az login` and `gh auth login`, then `bash deploy/setup-github-oidc.sh sanadi.duckdns.org`. It creates the Entra app, trusts only `repo:yessine-hakim/Sanadi:ref:refs/heads/main`, grants Virtual Machine Contributor on `sanadi-rg`, and sets the secrets `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `DEMO_HOST`, `DEMO_SSH_KEY` and `DEMO_SSH_KNOWN_HOSTS`. It prints the workflow public key at the end.
4. **VM setup:** `scp deploy/2-setup-vm.sh azureuser@sanadi.duckdns.org:`, SSH in, then `bash 2-setup-vm.sh "<workflow public key>"`. It installs Docker, prints a repo deploy key (add it on GitHub as a **read-only** deploy key, then press Enter), clones the repo to `~/sanadi`, and authorizes the workflow key.
5. **Supabase:** create the project and copy its transaction-pooler URL; you put it in `backend/.env.demo` in the next step.
6. **Env files:** create `backend/.env.demo` from `backend/.env.demo.example` (including the Supabase URL; `FRONTEND_ORIGINS` lists your Vercel origin and `https://sanadi.duckdns.org`, so the Django admin can log in directly on the demo domain), then `bash deploy/push-env.sh sanadi.duckdns.org`. The workflow never sees app secrets.
7. **Model weights:** `bash deploy/sync-models.sh sanadi.duckdns.org`. Run this **before the first deploy**: weights are in neither git nor the images, and the FastAPI container fails without them. It needs `rsync` (use WSL on Windows).
8. **Vercel:** connect the repo, set `BACKEND_URL` and `FASTAPI_URL` to `https://sanadi.duckdns.org`.

## Demo up and down

Actions > Demo > Run workflow.

- **up** deploys `ref` (default `main`). It requires a green CI run for that commit unless `force` is set.
- **down** deallocates the VM, which stops compute billing.
- **Dispatch from `main`.** The Azure credential trusts only `refs/heads/main`. The `ref` input can still name any commit to deploy.

The demo stack also runs `redis` (the Celery broker, not published and not persistent), `worker` and `beat` (both from the Django image). `remote-deploy.sh` starts them with the rest; there are no extra owner steps and no new env values (`REDIS_URL` is set in the compose file). A redeploy recreates the worker (Docker's default 10 s stop grace), so a job running at that moment is killed; the sweeper fails its row after 15 minutes and the user retries.

## Rollback

Run **up** with `ref` set to an earlier commit SHA (CI must have passed for it, or tick `force`). The commit must contain `deploy/remote-deploy.sh`; older commits are refused (exit 2) and the VM stays on its current checkout. Each deploy builds the images for that SHA; the last 3 stay on the VM, so a recent rollback rebuilds from cache.

## Troubleshooting

`remote-deploy.sh` exit codes: 2 bad SHA argument, 3 dirty checkout on the VM, 4 migrate failed (the old stack is still running), 5 unhealthy after start (it prints the last 50 log lines per service).

**Supabase pauses a free project after 7 days of inactivity.** If migrate fails or the app cannot reach the database, restore the project from the Supabase dashboard and run **up** again.
