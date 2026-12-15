#!/usr/bin/env bash
set -euo pipefail

unset DATABASE_URL TEST_DATABASE_URL
project="lineup-p906-$(openssl rand -hex 8)"
export LINEUP_TEST_DB_PASSWORD="$(openssl rand -hex 16)"
export LINEUP_TEST_DB_TOKEN="$(openssl rand -hex 16)"
empty_env="$(mktemp)"
compose=(docker compose --env-file "$empty_env" -f compose.test.yaml -p "$project")

cleanup() {
  local status=$?
  if ! "${compose[@]}" down --rmi local >&2; then
    status=1
  fi
  rm -f -- "$empty_env"
  exit "$status"
}
trap cleanup EXIT

"${compose[@]}" build tests >&2
"${compose[@]}" up -d --wait --wait-timeout 90 db >&2
"${compose[@]}" run -T --rm --no-deps tests python - < docs/verification/p906-performance.py
