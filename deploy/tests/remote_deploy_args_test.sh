#!/usr/bin/env bash
# remote-deploy.sh must reject anything but a full lowercase 40-hex SHA with exit 2,
# before running any git or docker command. Runs in a non-git temp dir to prove it.
set -u

script="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/remote-deploy.sh"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$work" || exit 1

fail=0
check() {
  local name="$1"
  shift
  local err rc
  err="$(bash "$script" "$@" 2>&1 >/dev/null)"
  rc=$?
  if [ "$rc" -ne 2 ] || [[ "$err" != *"not a full commit SHA"* ]]; then
    echo "FAIL: $name (exit $rc)"
    fail=1
  fi
}

forty="$(printf 'a%.0s' {1..40})"

check "no argument"
check "branch name" main
check "short sha" 89cc964
check "injection" "${forty};id"
check "non-hex char" "${forty:0:39}g"
check "uppercase" "${forty^^}"

# Nothing may have been created by the rejected runs.
if [ -n "$(ls -A "$work")" ]; then
  echo "FAIL: rejected runs left files behind"
  fail=1
fi

[ "$fail" -eq 0 ] && echo PASS
exit "$fail"
