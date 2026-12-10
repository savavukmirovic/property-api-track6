#!/usr/bin/env bash
# `make db-parity`: check the running compose database against what docker/db/Dockerfile
# promises. Postgres 17; the PostGIS library and pgvector versions on the image labels;
# PostGIS objects that need no upgrade; collation versions that match the C library.
# Prints the Alembic revision. Exits 1 if any check fails.
#
# PROJECT and ENV_FILE select another compose project, as for a rehearsal.
set -euo pipefail
cd "$(dirname "$0")/../.."

PROJECT=${PROJECT:-property-api}
ENV_FILE=${ENV_FILE:-.env}

dc() { docker compose -p "$PROJECT" --env-file "$ENV_FILE" "$@"; }

cid=$(dc ps -q db)
if [ -z "$cid" ]; then
  echo "db-parity: the db service of $PROJECT is not running (docker compose up -d db)" >&2
  exit 1
fi
image=$(docker inspect -f '{{.Image}}' "$cid")
postgis_want=$(docker image inspect -f '{{ index .Config.Labels "io.property-api.postgis-version" }}' "$image")
vector_want=$(docker image inspect -f '{{ index .Config.Labels "io.property-api.pgvector-version" }}' "$image")
if [ -z "$postgis_want" ] || [ -z "$vector_want" ]; then
  echo "db-parity: the running db image has no version labels; it is not built from docker/db" >&2
  exit 1
fi
postgis_want=${postgis_want%%+*}   # 3.5.3+dfsg-2.pgdg13+1 -> 3.5.3

out=$(dc exec -T db sh -c \
  'psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v postgis_want="$1" -v vector_want="$2"' \
  sh "$postgis_want" "$vector_want" < scripts/db/health-checks.sql)
printf '%s\n' "$out"
if printf '%s\n' "$out" | grep -q '^FAIL'; then
  exit 1
fi
