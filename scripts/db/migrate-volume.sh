#!/usr/bin/env bash
# Move the compose database from the PostGIS bullseye image (volume pgdata) to the
# pgvector and PostGIS trixie image (volume pgdata-trixie). docs/track6/db-migration.md
# says why, what each step does, and how to roll back.
#
# Nothing here deletes a volume or a file of yours. The old volume and a verified copy of
# it stay, and .env changes only after the restored database has matched the old one.
# No secret is printed or put on a command line: the new password goes from
# /dev/urandom to the new server and into .env, which first becomes readable only by
# you, and the old POSTGRES_PASSWORD line is saved to a mode-600 file. The old image
# is never pulled: only the image that already ran the old volume reads it.
#
# The script labels the new volume when it creates it, and its last step, after .env,
# records the finished move in $ROLLBACK_DIR/migrate-volume-done-<new volume>. A later
# run that finds both changes nothing.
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
# Every file the script writes, the saved password line, the record and its work files,
# is for its owner only.
umask 077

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
MARKER=$ROLLBACK_DIR/migrate-volume-done-$NEW_VOLUME
CREATED_BY=scripts/db/migrate-volume.sh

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
volume_label() { docker volume inspect -f "{{ index .Labels \"$2\" }}" "$1"; }
volume_created() { docker volume inspect -f '{{ .CreatedAt }}' "$1"; }
# volume_facts <volume>: two lines, its size in bytes and the bytes free on the disk that
# holds Docker's volumes. Measured inside the old image, so it works with Docker Desktop.
volume_facts() {
  docker run --rm --pull=never --network none --platform linux/amd64 -v "$1":/v:ro \
    --entrypoint sh "$OLD_IMAGE" -c 'du -sb /v | cut -f1; df -B1 --output=avail /v | tail -n 1'
}
# Numbers from a container go into shell arithmetic, so they must be digits only.
digits() { case $1 in '' | *[!0-9]*) return 1 ;; esac; }

WORK=$(mktemp -d)
servers_up=0
created_backup=0
created_new=0
writing_env=0
env_written=0
keep_work=0
finished=0
on_exit() {
  local status=$?
  if [ "$finished" -ne 1 ]; then
    if [ "$servers_up" -eq 1 ]; then
      say "stopping the temporary servers"
      mc down >/dev/null 2>&1 || true
    fi
    if [ "$env_written" -eq 1 ]; then
      say "the move finished and $ENV_FILE has the new password, but the record of the move,"
      say "$MARKER, could not be written. Without it a later run cannot tell that the"
      say "move finished. 'If the new volume already exists' in docs/track6/db-migration.md"
      say "shows how to write it."
    elif [ "$writing_env" -eq 1 ]; then
      keep_work=1
      say "writing $ENV_FILE failed, so it may be incomplete. The complete new file is"
      say "$WORK/env, readable only by you. Put it in place with:"
      say "    cat $WORK/env > $ENV_FILE"
      say "The old POSTGRES_PASSWORD line is in $rollback. The move itself finished; then"
      say "record it as 'If the new volume already exists' in docs/track6/db-migration.md shows."
    elif [ "$created_backup" -eq 1 ]; then
      say "$ENV_FILE and $OLD_VOLUME are unchanged. This run created volumes you can remove"
      say "before you try again:"
      say "    docker volume rm $BACKUP_VOLUME   # the copy of $OLD_VOLUME"
      if [ "$created_new" -eq 1 ]; then
        say "    docker volume rm $NEW_VOLUME   # the unfinished new database"
      fi
    fi
  fi
  if [ "$keep_work" -ne 1 ] && [ -n "$WORK" ] && [ -d "$WORK" ]; then
    rm -rf -- "$WORK"
  fi
  exit "$status"
}
trap on_exit EXIT

next "checking preconditions"
command -v docker >/dev/null || die "docker is not installed"
[ -f docker/db/Dockerfile ] || die "docker/db/Dockerfile not found"
[ -f "$ENV_FILE" ] || die "$ENV_FILE not found"
[ -w "$ENV_FILE" ] || die "$ENV_FILE is not writable"
[ "$(grep -c '^POSTGRES_PASSWORD=' "$ENV_FILE")" = 1 ] \
  || die "$ENV_FILE needs exactly one POSTGRES_PASSWORD= line"
mkdir -p "$ROLLBACK_DIR" && [ -w "$ROLLBACK_DIR" ] || die "cannot write to $ROLLBACK_DIR"
if [ -n "$(docker ps -aq --filter "label=com.docker.compose.project=$MOVE_PROJECT")" ]; then
  die "containers of $MOVE_PROJECT exist, so an earlier run did not finish. They are its
    temporary servers. Remove them, then run this again; named volumes stay as they are:
      docker ps -aq --filter label=com.docker.compose.project=$MOVE_PROJECT | xargs docker rm -f -v"
fi

# The new volume exists already: after a finished move (all clones on this machine share
# the volumes), after a run that stopped, or after 'docker compose up' on this branch.
# Only this script labels the volume, and it writes the record last, after .env, with
# the volume's creation time: a volume made again under the same name does not match.
if docker volume inspect "$NEW_VOLUME" >/dev/null 2>&1; then
  made_by=$(volume_label "$NEW_VOLUME" io.property-api.created-by)
  recorded=
  if [ -f "$MARKER" ]; then
    recorded=$(sed -n 's/^volume_created_at=//p' "$MARKER")
  fi
  in_use=$(docker ps --filter "volume=$NEW_VOLUME" --format '{{.Names}}' | head -n 1)
  if [ "$made_by" = "$CREATED_BY" ]; then
    if [ -n "$recorded" ] && [ "$recorded" = "$(volume_created "$NEW_VOLUME")" ]; then
      say "the move into $NEW_VOLUME is done: $MARKER records it."
      say "Nothing to do. Start the stack and run make db-parity to check the database."
      exit 0
    fi
    die "$NEW_VOLUME was made by an earlier run of this script, and nothing records that the
    run finished ($MARKER).${in_use:+ $in_use uses the volume now.} That run did not change
    $OLD_VOLUME. Do not remove $NEW_VOLUME yet: 'If the new volume already exists' in
    docs/track6/db-migration.md shows how to tell a run that stopped from a finished
    move whose record is missing"
  fi
  if ! docker volume inspect "$OLD_VOLUME" >/dev/null 2>&1; then
    say "$NEW_VOLUME was made by docker compose, and there is no $OLD_VOLUME to move."
    say "Nothing to do."
    exit 0
  fi
  die "$NEW_VOLUME was made by docker compose, not by this script, so no move has run into
    it, and your data is still in $OLD_VOLUME.${in_use:+ $in_use uses the volume now.} To
    move the data, stop the stack, remove that volume and run this again:
      docker compose down
      docker volume rm $NEW_VOLUME
    Anything written to $NEW_VOLUME since compose made it is lost with it"
fi

docker volume inspect "$OLD_VOLUME" >/dev/null 2>&1 || die "old volume $OLD_VOLUME not found.
    On a machine that never ran the stack before Track 6 there is nothing to move"
docker image inspect "$OLD_IMAGE" >/dev/null 2>&1 || die "the old image $OLD_IMAGE is not on
    this machine. The script reads the old volume only with the image that ran it, and
    never pulls one. Set OLD_IMAGE, or pull it yourself (docker pull $OLD_IMAGE) and retry"
if docker volume inspect "$BACKUP_VOLUME" >/dev/null 2>&1; then
  die "$BACKUP_VOLUME already exists"
fi
if [ -n "$(docker ps -q --filter "volume=$OLD_VOLUME")" ]; then
  die "a running container uses $OLD_VOLUME. Stop the stack first: docker compose stop"
fi

volume_facts "$OLD_VOLUME" >"$WORK/facts"
old_bytes=$(sed -n 1p "$WORK/facts")
free=$(sed -n 2p "$WORK/facts" | tr -d ' ')
digits "$old_bytes" || die "could not read the size of $OLD_VOLUME"
need=$((old_bytes * 2 + 1073741824))
if digits "$free"; then
  [ "$free" -ge "$need" ] || die "not enough space for Docker's volumes: need about $((need / 1048576)) MiB, $((free / 1048576)) MiB free"
else
  say "    could not read the free space; about $((need / 1048576)) MiB is needed"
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
     (mode 600), make $ENV_FILE readable only by you and write the new password into it
  7. record the finished move in $MARKER
Nothing is deleted. $OLD_VOLUME and $BACKUP_VOLUME stay until you remove them. If a step
fails, both servers stop, $ENV_FILE stays as it is, and the script lists the volumes it made.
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
created_backup=1
docker run --rm --pull=never --network none --platform linux/amd64 \
  -v "$OLD_VOLUME":/from:ro -v "$BACKUP_VOLUME":/to \
  --entrypoint sh "$OLD_IMAGE" -c 'cp -a /from/. /to/'

next "verifying the copy file by file (type, mode, owner, sha256)"
manifest() {
  docker run --rm --pull=never --network none --platform linux/amd64 -v "$1":/v:ro \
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
  --label io.property-api.created-by="$CREATED_BY" \
  "$NEW_VOLUME" >/dev/null
created_new=1
new_created=$(volume_created "$NEW_VOLUME")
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
say "    $(grep -c '^table ' "$WORK/old.parity") tables and $rows rows, identical content:"
awk '/^table / { print "      " $2, $3 }' "$WORK/old.parity" >&2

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
rollback=$ROLLBACK_DIR/POSTGRES_PASSWORD-before-pgvector-$STAMP.env
grep '^POSTGRES_PASSWORD=' "$ENV_FILE" >"$rollback"
chmod 600 "$rollback"
while IFS= read -r line || [ -n "$line" ]; do
  case $line in
    POSTGRES_PASSWORD=*) printf 'POSTGRES_PASSWORD=%s\n' "$NEW_POSTGRES_PASSWORD" ;;
    *) printf '%s\n' "$line" ;;
  esac
done <"$ENV_FILE" >"$WORK/env"
# The file is about to hold the password of a superuser, so only its owner may read it,
# from before the password is in it. Rewrite it in place, so it keeps its owner and any
# link to it.
chmod go-rwx "$ENV_FILE"
writing_env=1
cat "$WORK/env" >"$ENV_FILE"
env_written=1

next "recording the finished move in $MARKER"
{
  printf 'started=%s\n' "$STAMP"
  printf 'finished=%s\n' "$(date -u +%Y%m%dT%H%M%SZ)"
  printf 'old_volume=%s\n' "$OLD_VOLUME"
  printf 'new_volume=%s\n' "$NEW_VOLUME"
  printf 'volume_created_at=%s\n' "$new_created"
  printf 'backup_volume=%s\n' "$BACKUP_VOLUME"
  printf 'old_password_line=%s\n' "$rollback"
} >"$MARKER"
finished=1

cat >&2 <<EOF

migrate-volume: done. The database now lives in $NEW_VOLUME.
  Start the stack:          docker compose up -d   (or: make up)
  Then check it:            make db-parity
  Old volume, for rollback: $OLD_VOLUME
  Verified copy of it:      $BACKUP_VOLUME
  Old password line:        $rollback (mode 600)
  Record of the move:       $MARKER (keep it: a later run reads it)
  $ENV_FILE is now readable only by you.
Rollback and cleanup: docs/track6/db-migration.md
EOF
