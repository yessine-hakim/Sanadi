#!/usr/bin/env bash
# A target commit without deploy/remote-deploy.sh must be refused (exit 2) before checkout,
# leaving the VM checkout where it was.
set -eu

script="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/remote-deploy.sh"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$work"

mkdir bin origin
printf '#!/bin/sh\nexit 0\n' > bin/docker # stub: only `docker compose version` runs before the guard
chmod +x bin/docker
git() { command git -c user.email=t@t -c user.name=t "$@"; }

git init -q origin
(cd origin && echo old > f && git add f && git commit -qm old)
old="$(git -C origin rev-parse HEAD)"
(cd origin && mkdir deploy && cp "$script" deploy/ && git add deploy && git commit -qm new)
new="$(git -C origin rev-parse HEAD)"
git clone -q origin sanadi
git -C sanadi checkout -q --detach "$new"

rc=0
err="$(PATH="$work/bin:$PATH" SANADI_DIR="$work/sanadi" bash "$script" "$old" 2>&1 >/dev/null)" || rc=$?
head="$(git -C sanadi rev-parse HEAD)"

if [ "$rc" -ne 2 ] || [[ "$err" != *"predates deploy/remote-deploy.sh"* ]] || [ "$head" != "$new" ]; then
  echo "FAIL: exit $rc, HEAD moved: $([ "$head" != "$new" ] && echo yes || echo no)"
  exit 1
fi
echo PASS
