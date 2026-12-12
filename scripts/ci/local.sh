#!/usr/bin/env bash
# make ci-local: the commands of every job in .github/workflows/ci.yml, run on this
# machine. CI runs only after a push, and these branches stay local until their owner
# pushes them.
#
# The test and agents jobs get a throwaway Postgres container built from docker/db, on
# a free port on 127.0.0.1, removed at the end. The dev stack and its volumes are not
# touched. Images are tagged :ci, as in CI.
set -euo pipefail
cd "$(dirname "$0")/../.."

ACTIONLINT_IMAGE=rhysd/actionlint:1.7.12@sha256:b1934ee5f1c509618f2508e6eb47ee0d3520686341fec936f3b79331f9315667
DB_CONTAINER=property-api-ci-db-$$
started=$(date +%s)

step() { printf '\n== ci-local: %s\n' "$*"; }
remove_db() { docker rm -f -v "$DB_CONTAINER" >/dev/null 2>&1 || true; }
trap remove_db EXIT

step "checks"
make lint-repo
(cd apps/api && uv sync --frozen && uv run ruff check . && uv run ruff format --check . \
  && uv run mypy)

step "test and agents, on Postgres from docker/db ($DB_CONTAINER)"
DB_PORT=$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')
DB_CONTAINER=$DB_CONTAINER DB_PORT=$DB_PORT scripts/ci/start-db.sh
(
  # As in the jobs' env: these override the .env that apps/api and apps/agents link.
  export POSTGRES_HOST=localhost POSTGRES_PORT=$DB_PORT POSTGRES_USER=property_api \
    POSTGRES_PASSWORD=
  (cd apps/api && uv sync --frozen && uv run pytest)
  (cd apps/agents && uv sync --locked)
  make lint-agents
  (cd apps/agents && uv run --locked pytest)
)
remove_db

step "docker"
docker build --tag property-api:ci apps/api
docker build --target bff --tag property-bff:ci --file docker/node.Dockerfile .
docker build --target web --tag property-web:ci --file docker/node.Dockerfile .
docker build --tag property-agents:ci apps/agents
scripts/ci/check-agents-image.sh property-agents:ci

step "workspace"
pnpm install --frozen-lockfile
pnpm build
pnpm lint
pnpm test
uv sync --frozen --directory apps/api
make generate
git diff --exit-code -- packages/shared/src/api.d.ts

step "actionlint"
docker run --rm --network none --volume "$PWD:/repo:ro" --workdir /repo "$ACTIONLINT_IMAGE"

printf '\n== ci-local: every job passed, in %s s\n' "$(( $(date +%s) - started ))"
