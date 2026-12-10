# Moving the database to the pgvector image

Track 6 stores embeddings with pgvector, and the platform rule for this repository is
that Postgres runs the pgvector image. This page covers the one-time move of an existing
database. A fresh clone has nothing to move: `docker compose up` builds the image and
creates the new volume.

## Why the data has to move

- The old image, `postgis/postgis:17-3.5`, is Debian bullseye and amd64 only. PGDG has
  archived bullseye, so pgvector cannot be added to it.
- The new image is built from `docker/db`: `pgvector/pgvector:0.8.7-pg17-trixie` plus
  PostGIS 3.5.3 from PGDG, for amd64 and arm64.
- Trixie ships a newer C library (glibc 2.41, up from 2.31), and that changes how text
  sorts under `en_US.utf8`. A data directory from the old image would keep indexes
  sorted the old way. So the data moves by dump and restore into a new volume, and
  every index is rebuilt.

|  | Before | After |
|---|---|---|
| Image | `postgis/postgis:17-3.5` | built from `docker/db` |
| Volume | `pgdata` | `pgdata-trixie` |
| Database password | the one in `.env` | a new random one, which the script writes into `.env` |

`compose.yaml` no longer declares `pgdata`, so `docker compose down -v` on this branch
and later ones cannot remove it. It is your rollback.

## Before you start

- Stop the stack: `docker compose stop`.
- Be online. The first build pulls the base image and the PostGIS packages.
- Have about twice the old volume's size free. The script checks.
- Know your branches. `main`, `docs/track6-plan`, `fix/bind-localhost` and
  `fix/dev-web-offline` still declare `pgdata`. On those branches,
  `docker compose down -v` deletes the old volume, which is your rollback.

## Run it

```sh
docker compose stop
make db-migrate-volume      # asks before it changes anything
docker compose up -d
make db-parity
make test
```

`scripts/db/migrate-volume.sh --yes` skips the question.

## What the script does

1. **Checks.** The old volume exists and no running container uses it. The new volume
   does not exist yet. `.env` has exactly one `POSTGRES_PASSWORD` line. There is room.
2. **Builds** the image from `docker/db`.
3. **Copies** the old volume into `property-api_pgdata-bullseye-backup-<UTC time>`.
   It then compares the two file by file: type, mode, owner and sha256.
4. **Creates** `property-api_pgdata-trixie` and starts the new image on it with a new
   random password. initdb creates the databases, `property_api_test` included.
5. **Starts** the old image on the old volume. Neither server has a network.
6. **Streams** `pg_dump --format=custom` into
   `pg_restore --single-transaction --exit-on-error`. There is no dump file, and a
   failed restore leaves nothing behind in the database.
7. **Compares** the two databases (`scripts/db/parity-compare.sql`):
   - the row count and a content hash of every table;
   - sequences, indexes, constraints, views, triggers and functions;
   - extensions, roles and databases.

   Lists are sorted with the C collation, so the glibc change cannot reorder them.
8. **Checks** the new server (`scripts/db/health-checks.sql`):
   - it runs Postgres 17;
   - the PostGIS library is the version on the image label, and its objects need no
     upgrade;
   - pgvector is available at the labelled version;
   - each database's collation version matches the C library.
9. **Updates** planner statistics and stops both servers.
10. **Writes the password.** Only now does it save the old `POSTGRES_PASSWORD` line to
    `~/track6-backups/POSTGRES_PASSWORD-before-pgvector-<UTC time>.env` (mode 600),
    and write the new password into `.env`.

If any step fails, the script stops both servers and leaves `.env` as it was. The old
volume, and the stack on the older branches, keep working. No secret is printed or
passed on a command line.

## Roll back

1. `docker compose down`
2. Put the old password line back:

   ```sh
   saved=~/track6-backups/POSTGRES_PASSWORD-before-pgvector-<UTC time>.env
   { grep -v '^POSTGRES_PASSWORD=' .env; cat "$saved"; } > .env.rollback
   cat .env.rollback > .env && rm .env.rollback
   ```

3. Switch to a branch from before this change, for example `git switch main`.
4. `docker compose up -d`. The stack runs on `pgdata` with the old image, as before.

The new volume stays where it is. Remove it only if you will not retry:
`docker volume rm property-api_pgdata-trixie`.

## If the new volume already exists

The script refuses to run when `property-api_pgdata-trixie` exists. That happens in two
ways:

- **An earlier run stopped.** The script printed why. The new volume holds a fresh
  cluster and nothing you need.
- **`docker compose up` ran on this branch before the move.** Compose then created an
  empty `pgdata-trixie`, with the password from `.env`.

In either case, if you have not put data into it yourself, stop the stack and remove
it: `docker volume rm property-api_pgdata-trixie`. Then run the script again.

## Clean up, once you are sure

Nothing here happens automatically. After the new database has been in use for a while:

```sh
docker volume rm property-api_pgdata                            # the old data: the rollback
docker volume ls --filter label=io.property-api.copy-of         # lists the verified copies
docker volume rm property-api_pgdata-bullseye-backup-<UTC time>
rm ~/track6-backups/POSTGRES_PASSWORD-before-pgvector-<UTC time>.env
```

## Versions

- **Base:** `pgvector/pgvector:0.8.7-pg17-trixie`, pinned by its multi-arch index
  digest.
- **PostGIS:** `3.5.3+dfsg-2.pgdg13+1`, from `apt-archive.postgresql.org`, which keeps
  every published version.
- **GEOS, PROJ and the other libraries** come from the package repositories when the
  image is built, so a rebuild can pick up newer releases. `make db-parity` prints
  `postgis_full_version()`, which names them.
- **The old cluster ran PostGIS 3.5.2.** 3.5.3 is a patch release. The restore creates
  the extension at 3.5.3, so no upgrade step is needed.

## Rehearsing

Every name the script uses can be overridden: project, volumes, images, `.env` and the
rollback folder. The header of `scripts/db/migrate-volume.sh` lists them. That is how it
was rehearsed on throwaway volumes before the real move.
