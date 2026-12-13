# NYC Property Due Diligence Copilot

For a New York City lot (its BBL), the copilot gathers what a due-diligence analyst reads
by hand: the PLUTO profile, ACRIS sales and parties, DOB and HPD permits and violations,
and a risk score with its drivers. For each open violation, it drafts the corrective
action the NYC code requires, cites the section, page and source edition, and holds
the draft until a reviewer approves it.

| Track | What | Where |
|---|---|---|
| 1 | Property API and ingestion: FastAPI, Pydantic v2, httpx, Postgres + PostGIS | `apps/api` |
| 2 | BFF and web app: Node, Next.js | `apps/bff`, `apps/web` |
| 6 | Local agentic layer: CrewAI, Ollama, pgvector, Docling. Runs with the network disconnected | `apps/agents`, [docs/track6/handover.md](docs/track6/handover.md) |

The repo is a monorepo. This API lives in `apps/api`; the commands below run from the repository root. The BFF and the web app are `apps/bff` and `apps/web` (`pnpm build`). Generated API types live in `packages/shared` (`make generate`).

## How it works

```mermaid
flowchart LR
  browser([Browser]) --> web["web<br/>Next.js :3000"]
  web -- "/api/*" --> bff["bff<br/>Node :3001<br/>sessions, viewer and reviewer roles"]
  bff -- "public routes; reviewer routes with X-Internal-Token" --> api["api<br/>FastAPI :8000"]
  api --> db[("db<br/>Postgres 17, PostGIS, pgvector")]
  api -. "on demand, when online" .-> nyc[("NYC Open Data<br/>Socrata, GeoSearch")]

  subgraph airgap ["airgap network: internal, no route out"]
    agents["agents<br/>worker, CrewAI Flow"]
    ollama["ollama<br/>gemma4:12b-it-qat<br/>qwen3-embedding:0.6b"]
    corpus["corpus-load<br/>Docling, sections, chunks"]
  end
  subgraph egress ["egress network: downloads only, no database"]
    pull["ollama-pull<br/>pinned models"]
    setup["agents-setup<br/>NYC code PDFs, Docling models"]
  end

  agents -- "X-Agents-Token: cached violations only" --> api
  agents -- "run queue, reports" --> db
  agents --> ollama
  corpus --> ollama
  corpus --> db
  pull -. "model volume" .-> ollama
  setup -. "file volume" .-> corpus
```

- Clients call the BFF, never the API. The BFF decides the role on the server, and only
  a signed-in reviewer's requests carry the internal token the review routes need.
- Of the running services, only the API reaches NYC Open Data (`demo-seed` and the
  ingest jobs load data ahead of time). The agents read the violations the API has
  cached, so a report needs no network.
- `ollama`, `agents` and `corpus-load` are on an internal network. The downloaders are
  on a network without the database. In the agents, a guard installed before CrewAI is
  imported refuses any connection beyond the stack.

### A corrective-action report

```mermaid
flowchart TD
  gen["Reviewer: Generate draft"] --> queue["api: queue a run<br/>(one per lot, at most 5 queued)"]
  queue --> worker["agents: take the run<br/>FOR UPDATE SKIP LOCKED, advisory lock"]
  worker --> load["load the lot's cached violations<br/>keep open ones, by priority, at most 8 for the model"]
  load --> route{"does the violation<br/>name a section?"}
  route -- "yes, in the corpus" --> drafter
  route -- "yes, not in the corpus" --> na["not analysed, with the reason"]
  route -- "no" --> search["hybrid retrieval<br/>exact key + vector + full text, RRF"]
  search --> matcher["matcher (LLM)<br/>one of the 5 candidates, or none"]
  matcher -- none --> na
  matcher --> drafter["drafter (LLM)<br/>verbatim evidence + corrective action"]
  drafter --> checks{"8 Layer-1 checks<br/>section exists, quote is verbatim, ..."}
  checks -- "fails" --> retry["ask again, at most 3 attempts,<br/>then not analysed"]
  checks -- "passes" --> write["write report, findings and the end of the run<br/>in one transaction"]
  write --> review["Reviewer: accept or reject each finding<br/>(criteria R1 to R4), approve or reject the report"]
  review -- approved --> public["Everyone sees the approved findings,<br/>with the reviewer's name and the model"]
```

The model writes only the section choice, the quoted evidence and the corrective action.
Code adds the violation, page, URL, date and confidence. Every report and review is
append-only, and a report stays a draft until the reviewer approves it. The reviewer
never edits the text: a wrong finding is rejected, and a new draft is generated.

### What was measured

Measured on the tested machine (below), CPU only. Details in
[docs/track6/evaluation.md](docs/track6/evaluation.md), transcripts in
[docs/track6/evidence/](docs/track6/evidence/README.md).

| Check | Result |
|---|---|
| Retrieval, 55 golden queries | recall@5 0.51, MRR 0.38; a section number the parser reads is found first |
| Matcher, 22 cases | `gemma4:12b-it-qat` right on all 12 whose candidates hold the answer; 3 wrong, 7 "none" |
| Demo building report (55 W 35 St) | 8 findings in 16 minutes, about 2 minutes per model call; 6 accepted in review |
| Fabricated citations | `make fabrication-drill` 6 of 6 refused; `make eval-reports` 0 problems over 3 reports |
| OCR, synthetic test document (not a deed) | 10 scanned-like pages, CER 0.033; a second run reads nothing again |
| Network off | two `make offline-drill` windows and `make up-check OFFLINE=1` passed |
| Fresh clone | built with `--pull --no-cache`, first `up` in 46 minutes, worker ready; with the extensions (about 18 GB of models) in 59 minutes, and `make up-check OFFLINE=1` passed on it |
| Reviewer path | 22 curl requests through the BFF; Playwright 14 of 14, axe clean |
| Judge (second opinion), 24 reviewed findings | agrees with the reviewer on 11; flags far more than was rejected (precision 0.20): advice only |
| OCR vision escalation, synthetic document | `gemma4:12b-it-qat` CER 0.001 against RapidOCR's 0.033 when it reads every page |
| Hierarchical crew against the Flow, 10 cases | no more accurate, four to five times slower: production stays on the Flow |
| Shared GPU host | simulated on a CPU: token, TLS and path rules hold, smoke and offline-check pass; no GPU tested |

## Quickstart

On a fresh clone, with Docker, make, git and curl:

```sh
make env                     # .env with random passwords and tokens; prints no value
docker compose up -d --build # the whole system, Track 6 included
make up-check                # optional: waits for every service and names any that failed
```

Then open http://localhost:3000. The demo login is `demo@example.com` / `demo`, a
viewer. The demo building is http://localhost:3000/properties/1008370012.

To generate and approve corrective-action reports you need the reviewer account. Run
`make reviewer EMAIL=you@example.com NAME="Your Name"` in your own terminal: it prints
the password once and keeps only its hash in `.env`. Then run `docker compose up -d bff`
so the BFF picks the account up. Without pnpm on the machine, `make reviewer` runs in
Docker. See [docs/track6/review.md](docs/track6/review.md).

Once `make up-check` says the worker is ready, sign in as the reviewer, open the demo
building and click **Generate draft**; [docs/track6/demo-script.md](docs/track6/demo-script.md)
walks through generating a report and approving it, step by step.

### The first `up`

The first `docker compose up` needs the internet. It takes 45 to 120 minutes, mostly
while the code corpus is converted and embedded on the CPU:

1. It builds the images: the database (Postgres 17 with PostGIS and pgvector), the API,
   the BFF, the web app and the agents.
2. `migrate` creates the schema. Then `demo-seed` loads the Track 1 data for three
   demo lots (`DEMO_BBLS`, see [docs/track6/demo-seed.md](docs/track6/demo-seed.md)).
3. `ollama-pull` downloads the pinned models: about 18 GB, of which 9 GB is the judge
   (`AGENTS_JUDGE_MODEL=` in `.env` skips it). `agents-setup` downloads the
   NYC code PDFs and Docling's models. `corpus-load` converts the code, splits it into
   sections and embeds it.
4. The worker (`agents`) starts once the corpus is loaded.

With the OCR escalation on (the default), `corpus-load` also has the chat model read
again each deed page RapidOCR scored below 0.95, about 2.5 minutes a page on a CPU.
Turning it on or off, or changing its model, OCRs every deed again once.

The API, the BFF and the web app do not wait for Track 6, so the app is usable before the
models are. Until the worker is ready, the reviewer's Generate button stays off and says
why. Every later `docker compose up -d` is quick and needs no network;
`make up-offline` also skips the build and image pulls.

| Need | |
|---|---|
| Docker | Engine 28.3.3 or later (see Ports) and Compose v2 |
| Memory | 24 GB or more. Ollama is capped at 16 GB, the corpus load at 6 GB (`.env`). With 16 GB, run `qwen3.5:9b-q4_K_M` with Ollama at 12 GB (`.env.example` says how) |
| Disk | About 35 GB (estimated): images, about 18 GB of models, code corpus and the database |

### Tested platform

The tested machine is Linux x86_64 (Ubuntu 26.04, kernel 7.0) with 16 cores and 30 GB of
memory, CPU only, running Docker Engine 29.10.1 and Compose 5.8.1. A report of eight
violations took 16 minutes there without the judge and 35 with it (the judge runs after
the drafter has left memory, so 24 GB still holds);
[docs/track6/evaluation.md](docs/track6/evaluation.md) has the measured times.

- **macOS: untested.** Docker Desktop runs containers in a VM without the GPU, so the
  models run on the CPU, slower than on Linux. Give Docker Desktop at least 16 GB.
- **Windows (WSL 2) and arm64 Linux: untested.** The images are multi-arch, with no
  fixed platform.
- **NVIDIA GPU: untested.** Add `compose.gpu.yaml` through `COMPOSE_FILE` (`.env`).
- **A shared GPU host for several stacks: untested on a GPU**, run on a CPU only. See
  [docs/track6/local-inference.md](docs/track6/local-inference.md#a-shared-gpu-host).

### Offline

After the first `up`, the whole stack starts without a network.

- **Track 6** works fully offline: generating a draft, reviewing it and approving it.
  It reads the violations the API has cached and never calls NYC Open Data.
- **Track 1** still runs, but its caches age. A lot's violations and permits are
  fetched again after 1 day, and its ACRIS sales after 7 days, when its profile is
  opened. Offline, such a section says it is unavailable rather than showing the old
  copy.
- **Search** needs NYC GeoSearch, which is online. Offline, open a lot at
  `/properties/<bbl>` or from the watchlist.

`make up-check OFFLINE=1` starts the stack with every Docker network internal, and
`make offline-drill` turns this machine's network off for up to 15 minutes. See
[docs/track6/local-inference.md](docs/track6/local-inference.md).

### Loading more of the city

`docker compose up` loads only the demo lots. Any other lot answers 404, and the PLUTO
and footprints sources say "not loaded". A complete city needs all three bulk loads
(PLUTO, building footprints and the ACRIS control codes), so run `make ingest-all`.
Without the footprints a lot has no BINs, and without the ACRIS codes `sales` is `null`
and the ACRIS sources report `unavailable`.

```sh
make ingest-pluto                    # full load, ~850k rows, slow
make ingest-pluto ARGS="--limit 1000" # quick local check
make ingest-pluto-dry ARGS="--limit 1000" # dry run, no writes
# or, equivalently:
docker compose --profile ingest up

make ingest-footprints               # BBL<->BIN crosswalk, ~1.08M rows
make ingest-acris-codes              # ACRIS document control codes (party role labels)
make ingest-all                      # all three bulk jobs; each has a -dry twin
make demo-seed                       # the demo lots only, as `up` does; exits 1 if any is missing
```

Every job defaults to `--dry-run`, takes `--limit N`, upserts on its business key, and logs rows fetched, upserted and skipped plus the source freshness date. PLUTO and footprints also take `--bbl` (repeatable) to load single lots.

Violations (DOB, ECB, HPD), permits (DOB BIS and DOB NOW) and ACRIS sales are fetched per lot, on demand, when a lot's cached copy is older than its TTL in `app/datasets/registry.py` (1 day, ACRIS 7 days). The first request for a lot takes seconds; a source that fails comes back as `null` with status `unavailable` in `sources[]`. To load or check one lot ahead of time:

```sh
docker compose run --rm ingest python -m pipelines.fetch_bbl --bbl 1015590019              # dry run: counts only
docker compose run --rm ingest python -m pipelines.fetch_bbl --bbl 1015590019 --no-dry-run # writes
```

Setting `SOCRATA_APP_TOKEN` in `.env` avoids Socrata throttling. These targets only talk to the compose `db`.

```sh
curl localhost:8000/ready  # {"status":"ready","database":"ok","postgis_version":"3.5.x"}
curl localhost:3001/health # {"status":"ok"}
```

API docs are at http://localhost:8000/docs; the schema is at `/openapi.json`.

### Ports

Compose publishes the database (5432) and the API (8000) on 127.0.0.1 only. The API has
no auth of its own and clients call the BFF, so neither port belongs on the network. To
reach the API from another machine, use an SSH tunnel rather than widening the binding.

The web app (3000) and the BFF (3001) are on 127.0.0.1 too, unless `PUBLISH_ADDRESS` says
otherwise. Compose reads it from `.env`, and a `PUBLISH_ADDRESS` exported in your shell
overrides `.env`. Before you change it:

- Anyone who can reach port 3000 or 3001 can sign in: the BFF accepts the demo login.
  Without `AUTH_SECRET` in `.env` (`make env` sets it), it also signs tokens with a
  public default. The web app forwards `/api/*` to the BFF, so opening 3000 alone is no
  safer. Open the ports only on a network you trust.
- Prefer this machine's LAN address, for example `PUBLISH_ADDRESS=192.168.1.20`, to
  `0.0.0.0`. `0.0.0.0` publishes on every IPv4 interface, a VPN or a cloud VM's public
  interface included, and ufw does not filter ports that Docker publishes.
- In dev mode (a plain `docker compose up`, which loads `compose.override.yaml`), the
  Next dev server takes its live-reload connection only from `localhost`. A browser on
  another device, such as a phone, keeps reloading the page unless `allowedDevOrigins`
  in `apps/web/next.config.ts` lists the address it opens. On this machine, open
  http://localhost:3000, not 127.0.0.1.

`PUBLISH_ADDRESS` applies only to compose. `pnpm dev` on the host starts the web app and
the BFF on every interface.

On Linux, loopback-only publishing needs Docker Engine 28.3.3 or later. Engines before 28
let other hosts on the same network segment reach ports published on 127.0.0.1
([moby#45610](https://github.com/moby/moby/issues/45610)). From 28.2.0 to 28.3.2, a
firewalld reload removes that protection until dockerd restarts
([CVE-2025-54388](https://github.com/moby/moby/security/advisories/GHSA-x4rx-4gw3-53p4)).
`docker version` shows the engine.

## Local development

```sh
cd apps/api && uv sync      # creates apps/api/.venv with Python 3.13
uv sync --directory apps/agents   # Track 6, its own environment: about 2 GB, CPU-only torch
uv run --project apps/api pre-commit install
make test                 # API and agents; needs the compose db running (throwaway databases)
make lint
make ci-local             # every CI job's commands, on this machine (CI runs only after a push)
```

`apps/agents` is its own uv project: CrewAI needs an older pydantic than the API, so the
two cannot share a lock. Importing its `agents` package installs a guard that refuses
any connection beyond this machine and the stack's own services; its tests run with it.

The database image is built from `docker/db` (Postgres 17 with pgvector and PostGIS). A
machine that ran the stack before Track 6 has its data in the old `pgdata` volume, which
every clone on the machine shares: run `make db-migrate-volume` once, as
[docs/track6/db-migration.md](docs/track6/db-migration.md) describes. On a machine that
never ran the stack there is nothing to move.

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
| `apps/agents/` | Track 6: CrewAI agents, corpus pipelines and evals. Own uv project; never imports `app` |
| `packages/shared/` | Types generated from the API OpenAPI schema |
| `packages/design-tokens/` | Colour, type and touch-target tokens |

## Repository settings (manual)

Configure branch protection on `main`:

- Required checks: `checks`, `test`, `agents` and `docker`
- One human approval
- The AI review is never a required check
