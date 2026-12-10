#!/usr/bin/env bash
# Move the compose database from the PostGIS bullseye image (volume pgdata) to the
# pgvector and PostGIS trixie image (volume pgdata-trixie). docs/track6/db-migration.md
# says why, what each step does, and how to roll back.
#
# Nothing here deletes a volume or a file of yours. The old volume and a verified copy of
# it stay, and .env changes only after the restored database has matched the old one.
# No secret is printed or put on a command line: the new password goes from
# /dev/urandom to the new server and into .env, and the old POSTGRES_PASSWORD line is
# saved to a mode-600 file.
#
# usage: scripts/db/migrate-volume.sh [--yes]
#
# Variables, with their defaults, for a rehearsal on throwaway volumes:
#   PROJECT        property-api                 compose project that owns the volumes
#   OLD_VOLUME     ${PROJECT}_pgdata
#   NEW_VOLUME     ${PROJECT}_pgdata-trixie     must not exist yet
#   BACKUP_VOLUME  ${PROJECT}_pgdata-bullseye-backup-<UTC time>
#   OLD_IMAGE      postgis/postgis:17-3.5
#   NEW_IMAGE      ${PROJECT}-db                built from docker/db unless you set it
#   ENV_FILE       .env
#   ROLLBACK_DIR   $HOME/track6-backups
set -euo pipefail

cd "$(dirname "$0")/../.."
REPO=$PWD

PROJECT=${PROJECT:-property-api}
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
OLD_VOLUME=${OLD_VOLUME:-${PROJECT}_pgdata}
NEW_VOLUME=${NEW_VOLUME:-${PROJECT}_pgdata-trixie}
BACKUP_VOLUME=${BACKUP_VOLUME:-${PROJECT}_pgdata-bullseye-backup-${STAMP}}
OLD_IMAGE=${OLD_IMAGE:-postgis/postgis:17-3.5}
DEFAULT_NEW_IMAGE=${PROJECT}-db
NEW_IMAGE=${NEW_IMAGE:-$DEFAULT_NEW_IMAGE}
ENV_FILE=${ENV_FILE:-.env}
ROLLBACK_DIR=${ROLLBACK_DIR:-$HOME/track6-backups}
MOVE_PROJECT=${PROJECT}-dbmove

step=0
say() { printf 'migrate-volume: %s\n' "$*" >&2; }
next() { step=$((step + 1)); say "[$step] $*"; }
die() { say "stopped: $*"; exit 1; }

YES=0
case "${1:-}" in
  --yes) YES=1 ;;
  "") ;;
  *) die "unknown argument $1 (usage: $0 [--yes])" ;;
esac

# The two temporary servers (scripts/db/compose.migrate.yaml). NEW_POSTGRES_PASSWORD
# reaches the new one through this process's environment, never a command line.
mc() {
  OLD_IMAGE=$OLD_IMAGE NEW_IMAGE=$NEW_IMAGE OLD_VOLUME=$OLD_VOLUME NEW_VOLUME=$NEW_VOLUME \
    docker compose -p "$MOVE_PROJECT" --env-file "$ENV_FILE" \
    -f scripts/db/compose.migrate.yaml "$@"
}
psql_in() { # psql_in old|new [psql options] < sql
  local service=$1
  shift
  mc exec -T "$service" sh -c \
    'psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At "$@"' sh "$@"
}
image_label() { docker image inspect -f "{{ index .Config.Labels \"$2\" }}" "$1"; }

WORK=$(mktemp -d)
servers_up=0
finished=0
on_exit() {
  local status=$?
  if [ "$finished" -ne 1 ] && [ "$servers_up" -eq 1 ]; then
    say "stopping the temporary servers; $ENV_FILE is unchanged"
    mc down >/dev/null 2>&1 || true
  fi
  if [ -n "$WORK" ] && [ -d "$WORK" ]; then
    rm -rf -- "$WORK"
  fi
  exit "$status"
}
trap on_exit EXIT

next "checking preconditions"
command -v docker >/dev/null || die "docker is not installed"
[ -f docker/db/Dockerfile ] || die "docker/db/Dockerfile not found"
[ -f "$ENV_FILE" ] || die "$ENV_FILE not found"
[ "$(grep -c '^POSTGRES_PASSWORD=' "$ENV_FILE")" = 1 ] \
  || die "$ENV_FILE needs exactly one POSTGRES_PASSWORD= line"
docker volume inspect "$OLD_VOLUME" >/dev/null 2>&1 || die "old volume $OLD_VOLUME not found"
if docker volume inspect "$NEW_VOLUME" >/dev/null 2>&1; then
  die "$NEW_VOLUME already exists, and this script only fills a new volume. If an earlier
    run or a 'docker compose up' made it, see 'If the new volume already exists' in
    docs/track6/db-migration.md"
fi
if docker volume inspect "$BACKUP_VOLUME" >/dev/null 2>&1; then
  die "$BACKUP_VOLUME already exists"
fi
if [ -n "$(docker ps -q --filter "volume=$OLD_VOLUME")" ]; then
  die "a running container uses $OLD_VOLUME. Stop the stack first: docker compose stop"
fi
if [ -n "$(docker ps -aq --filter "label=com.docker.compose.project=$MOVE_PROJECT")" ]; then
  die "containers of $MOVE_PROJECT exist; an earlier run did not finish. Remove them with:
    docker compose -p $MOVE_PROJECT -f scripts/db/compose.migrate.yaml down"
fi

old_bytes=$(docker run --rm --network none --platform linux/amd64 -v "$OLD_VOLUME":/v:ro \
  --entrypoint du "$OLD_IMAGE" -sb /v | cut -f1)
root_dir=$(docker info -f '{{.DockerRootDir}}')
if free=$(df -B1 --output=avail "$root_dir" 2>/dev/null | tail -n 1) && [ -n "$free" ]; then
  need=$((old_bytes * 2 + 1073741824))
  [ "$free" -ge "$need" ] || die "not enough space under $root_dir: need about $((need / 1048576)) MiB, $((free / 1048576)) MiB free"
else
  say "    could not read the free space under $root_dir; about $((old_bytes * 2 / 1048576)) MiB is needed"
fi

cat >&2 <<EOF
migrate-volume: plan
  1. build $NEW_IMAGE from docker/db (unless NEW_IMAGE was given)
  2. copy $OLD_VOLUME ($((old_bytes / 1048576)) MiB) into a new volume $BACKUP_VOLUME, and verify
     the copy file by file
  3. create $NEW_VOLUME and initialise it with a new random password
  4. start the old image on $OLD_VOLUME and the new one on $NEW_VOLUME, both without a network,
     and stream pg_dump into pg_restore (no dump file)
  5. compare the two databases table by table, and check the new server
  6. only if all of that passes: save the POSTGRES_PASSWORD line of $ENV_FILE under $ROLLBACK_DIR
     (mode 600), and write the new password into $ENV_FILE
Nothing is deleted. $OLD_VOLUME and $BACKUP_VOLUME stay until you remove them.
EOF
if [ "$YES" -ne 1 ]; then
  read -r -p "Continue? [y/N] " answer
  case "$answer" in y | Y | yes) ;; *) die "nothing was changed" ;; esac
fi

if [ "$NEW_IMAGE" = "$DEFAULT_NEW_IMAGE" ]; then
  next "building $NEW_IMAGE from docker/db"
  docker build --quiet --tag "$NEW_IMAGE" docker/db >/dev/null
else
  next "using the image $NEW_IMAGE"
  docker image inspect "$NEW_IMAGE" >/dev/null 2>&1 || docker pull --quiet "$NEW_IMAGE" >/dev/null
fi
postgis_want=$(image_label "$NEW_IMAGE" io.property-api.postgis-version)
vector_want=$(image_label "$NEW_IMAGE" io.property-api.pgvector-version)
postgis_want=${postgis_want%%+*}

NEW_POSTGRES_PASSWORD=$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')
[ "${#NEW_POSTGRES_PASSWORD}" -eq 64 ] || die "could not generate a password"
export NEW_POSTGRES_PASSWORD

next "copying $OLD_VOLUME into $BACKUP_VOLUME"
docker volume create --label io.property-api.copy-of="$OLD_VOLUME" "$BACKUP_VOLUME" >/dev/null
docker run --rm --network none --platform linux/amd64 \
  -v "$OLD_VOLUME":/from:ro -v "$BACKUP_VOLUME":/to \
  --entrypoint sh "$OLD_IMAGE" -c 'cp -a /from/. /to/'

next "verifying the copy file by file (type, mode, owner, sha256)"
manifest() {
  docker run --rm --network none --platform linux/amd64 -v "$1":/v:ro \
    -v "$REPO/scripts/db/volume-manifest.sh":/manifest.sh:ro \
    --entrypoint sh "$OLD_IMAGE" /manifest.sh /v
}
manifest "$OLD_VOLUME" >"$WORK/old.manifest"
manifest "$BACKUP_VOLUME" >"$WORK/backup.manifest"
cmp -s "$WORK/old.manifest" "$WORK/backup.manifest" \
  || die "the copy in $BACKUP_VOLUME differs from $OLD_VOLUME"
say "    $(grep -c '^f ' "$WORK/old.manifest") files, identical"

next "creating $NEW_VOLUME and starting the new server; its first start runs initdb"
docker volume create \
  --label com.docker.compose.project="$PROJECT" \
  --label com.docker.compose.volume=pgdata-trixie \
  --label io.property-api.created-by=scripts/db/migrate-volume.sh \
  "$NEW_VOLUME" >/dev/null
servers_up=1
mc up -d --wait --wait-timeout 300 new

next "starting the old server on $OLD_VOLUME"
mc up -d --wait --wait-timeout 300 old

tables=$(psql_in new <<<"SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog', 'information_schema');")
[ "$tables" = 0 ] || die "the new database is not empty ($tables tables)"

next "streaming pg_dump from the old server into pg_restore on the new one"
mc exec -T old sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --format=custom' \
  | mc exec -T new sh -c \
    'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --single-transaction --exit-on-error'

next "comparing the databases: rows and content per table, sequences, indexes, constraints"
psql_in old <scripts/db/parity-compare.sql >"$WORK/old.parity"
psql_in new <scripts/db/parity-compare.sql >"$WORK/new.parity"
if ! diff -u "$WORK/old.parity" "$WORK/new.parity" >"$WORK/parity.diff"; then
  cat "$WORK/parity.diff" >&2
  die "the new database differs from the old one (diff above)"
fi
rows=$(awk '/^table / { sub(/.* rows=/, ""); sub(/ .*/, ""); n += $0 } END { print n + 0 }' "$WORK/old.parity")
say "    $(grep -c '^table ' "$WORK/old.parity") tables and $rows rows, identical content"

next "checking the new server"
psql_in new -v postgis_want="$postgis_want" -v vector_want="$vector_want" \
  <scripts/db/health-checks.sql >"$WORK/health"
sed 's/^/    /' "$WORK/health" >&2
if grep -q '^FAIL' "$WORK/health"; then
  die "the new server failed a check (above)"
fi

next "updating planner statistics on the new server"
mc exec -T new sh -c 'vacuumdb -U "$POSTGRES_USER" -d "$POSTGRES_DB" --analyze-only --quiet'

next "stopping the temporary servers"
mc down >/dev/null 2>&1
servers_up=0

next "saving the old POSTGRES_PASSWORD line, then writing the new password into $ENV_FILE"
(umask 077 && mkdir -p "$ROLLBACK_DIR")
rollback=$ROLLBACK_DIR/POSTGRES_PASSWORD-before-pgvector-$STAMP.env
(umask 077 && grep '^POSTGRES_PASSWORD=' "$ENV_FILE" >"$rollback")
chmod 600 "$rollback"
while IFS= read -r line || [ -n "$line" ]; do
  case $line in
    POSTGRES_PASSWORD=*) printf 'POSTGRES_PASSWORD=%s\n' "$NEW_POSTGRES_PASSWORD" ;;
    *) printf '%s\n' "$line" ;;
  esac
done <"$ENV_FILE" >"$WORK/env"
# Rewrite in place, so the file keeps its mode, its owner and any link to it.
cat "$WORK/env" >"$ENV_FILE"
finished=1

cat >&2 <<EOF

migrate-volume: done. The database now lives in $NEW_VOLUME.
  Start the stack:          docker compose up -d   (or: make up)
  Then check it:            make db-parity
  Old volume, for rollback: $OLD_VOLUME
  Verified copy of it:      $BACKUP_VOLUME
  Old password line:        $rollback
Rollback and cleanup: docs/track6/db-migration.md
EOF
