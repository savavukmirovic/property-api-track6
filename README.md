# Property API

Track 1 of the NYC Property Due Diligence Copilot: FastAPI, Pydantic v2, httpx, Postgres + PostGIS. See [track1-plan.md](track1-plan.md) for the build plan.

The repo is a monorepo. This API lives in `apps/api`; the commands below run from the repository root. The BFF and the web app are `apps/bff` and `apps/web` (`pnpm build`). Generated API types live in `packages/shared` (`make generate`).

## Quickstart

Requires Docker and [uv](https://docs.astral.sh/uv/).

```sh
cp .env.example .env      # set POSTGRES_PASSWORD; SOCRATA_APP_TOKEN is optional
docker compose up --build # db -> migrate -> api, then the bff and the web app
curl localhost:8000/ready # {"status":"ready","database":"ok","postgis_version":"3.5.x"}
curl localhost:3001/health # {"status":"ok"}
# web app: http://localhost:3000
```

A fresh stack has an empty `pluto` table, and `GET /properties/{bbl}` answers `503 data_not_loaded` until PLUTO is loaded. A complete profile needs all three bulk loads (PLUTO, building footprints and the ACRIS control codes), so run `make ingest-all`: without the footprints a lot has no BINs, and without the ACRIS codes `sales` is `null` and the ACRIS sources report `unavailable`. `docker compose up` never ingests; loading is an explicit step:

```sh
make ingest-pluto                    # full load, ~850k rows, slow
make ingest-pluto ARGS="--limit 1000" # quick local check
make ingest-pluto-dry ARGS="--limit 1000" # dry run, no writes
# or, equivalently:
docker compose --profile ingest up

make ingest-footprints               # BBL<->BIN crosswalk, ~1.08M rows
make ingest-acris-codes              # ACRIS document control codes (party role labels)
make ingest-all                      # all three bulk jobs; each has a -dry twin
```

Every job defaults to `--dry-run`, takes `--limit N`, upserts on its business key, and logs rows fetched, upserted and skipped plus the source freshness date.

Violations (DOB, ECB, HPD), permits (DOB BIS and DOB NOW) and ACRIS sales are fetched per lot, on demand, when a lot's cached copy is older than its TTL in `app/datasets/registry.py` (1 day, ACRIS 7 days). The first request for a lot takes seconds; a source that fails comes back as `null` with status `unavailable` in `sources[]`. To load or check one lot ahead of time:

```sh
docker compose run --rm ingest python -m pipelines.fetch_bbl --bbl 1015590019              # dry run: counts only
docker compose run --rm ingest python -m pipelines.fetch_bbl --bbl 1015590019 --no-dry-run # writes
```

Setting `SOCRATA_APP_TOKEN` in `.env` avoids Socrata throttling. These targets only talk to the compose `db`.

API docs are at http://localhost:8000/docs; the schema is at `/openapi.json`.

The database (5432) and the API (8000) are published on 127.0.0.1 only. The API has no
auth of its own and clients call the BFF, so neither port belongs on the network. To reach
the API from another machine, use an SSH tunnel rather than widening the binding.

The web app (3000) and the BFF (3001) are on 127.0.0.1 too, unless `PUBLISH_ADDRESS` in
`.env` says otherwise. Set it to `0.0.0.0` to open them to your network, for example to
try the app from a phone. The dev BFF runs with a default `AUTH_SECRET` and a demo login,
so do that only on a network you trust.

On Linux, loopback-only publishing needs Docker Engine 28 or later. Older engines let
other hosts on the same network segment reach ports published on 127.0.0.1
([moby#45610](https://github.com/moby/moby/issues/45610)). `docker version` shows the
engine.

## Local development

```sh
cd apps/api && uv sync      # creates apps/api/.venv with Python 3.13
uv run --project apps/api pre-commit install
make test                 # needs the compose db running (uses property_api_test)
make lint
```

Run `make help` for all targets. `make test-data` runs read-only `@pytest.mark.data` checks against the dev database; they need real ingested data, so they are excluded from `make test` and CI. `make test-live` runs read-only `@pytest.mark.live` canary checks against live NYC Open Data (network, no database), also excluded from `make test` and CI.

## Layout

| Path | Purpose |
|---|---|
| `apps/api/app/routers/` | HTTP layer: parse input, declare `response_model` |
| `apps/api/app/services/` | Business logic; raises `AppError(code, message)` |
| `apps/api/app/repositories/` | The only layer that runs SQL |
| `apps/api/app/clients/` | Socrata and GeoSearch clients on the shared `httpx.AsyncClient` |
| `apps/api/migrations/` | Alembic revisions (never edit one once committed) |
| `apps/api/pipelines/` | Ingestion jobs; open their own httpx client |
| `apps/bff/` | Node BFF. Clients call this, not the Python API |
| `apps/web/` | Next.js app |
| `packages/shared/` | Types generated from the API OpenAPI schema |
| `packages/design-tokens/` | Colour, type and touch-target tokens |

## Repository settings (manual)

Configure branch protection on `main`:

- Required checks: `checks`, `test` and `docker`
- One human approval
- The AI review is never a required check
