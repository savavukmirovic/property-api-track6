#!/usr/bin/env bash
# Build the database image from docker/db and start it for the tests: trust auth, the
# property_api_test database created, published on 127.0.0.1 only. A job's `services:`
# can only pull from a registry, so CI starts it with this script, and so does
# `make ci-local`.
#
# usage: scripts/ci/start-db.sh
# Variables, with their defaults: DB_CONTAINER (db), DB_PORT (5432),
# DB_IMAGE (property-api-db:ci)
set -euo pipefail
cd "$(dirname "$0")/../.."
DB_CONTAINER=${DB_CONTAINER:-db}
DB_PORT=${DB_PORT:-5432}
DB_IMAGE=${DB_IMAGE:-property-api-db:ci}

docker build --tag "$DB_IMAGE" docker/db
docker run --detach --name "$DB_CONTAINER" --publish "127.0.0.1:$DB_PORT:5432" \
  --env POSTGRES_DB=property_api_test --env POSTGRES_USER=property_api \
  --env POSTGRES_HOST_AUTH_METHOD=trust "$DB_IMAGE" >/dev/null
# initdb runs first, on a socket only, so this waits for the server that listens on TCP.
for _ in $(seq 1 60); do
  if docker exec "$DB_CONTAINER" pg_isready -h 127.0.0.1 -U property_api -d property_api_test; then
    exit 0
  fi
  sleep 2
done
docker logs "$DB_CONTAINER"
exit 1
