#!/usr/bin/env bash
set -euo pipefail

unset DATABASE_URL TEST_DATABASE_URL
project="lineup-ci-$(openssl rand -hex 8)"
LINEUP_TEST_DB_PASSWORD="$(openssl rand -hex 16)"
LINEUP_TEST_DB_TOKEN="$(openssl rand -hex 16)"
export LINEUP_TEST_DB_PASSWORD LINEUP_TEST_DB_TOKEN

if [[ ${GITHUB_ACTIONS:-} == true ]]; then
  printf '::add-mask::%s\n' "$LINEUP_TEST_DB_PASSWORD" "$LINEUP_TEST_DB_TOKEN"
fi

# Override Compose's default .env lookup with an empty file.
env_file="$(mktemp)"
compose=(docker compose --env-file "$env_file" -f compose.test.yaml -p "$project")

cleanup() {
  local status=$?
  if ! "${compose[@]}" down --rmi local && (( status == 0 )); then
    status=1
  fi
  rm -f -- "$env_file"
  exit "$status"
}
trap cleanup EXIT

"${compose[@]}" config --quiet
"${compose[@]}" build tests
"${compose[@]}" up -d --wait --wait-timeout 90 db
"${compose[@]}" run -T --rm --no-deps tests \
  python -m pytest -W error --postgres --require-postgres -p no:cacheprovider
