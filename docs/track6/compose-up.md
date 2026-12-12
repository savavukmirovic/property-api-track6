# `docker compose up` brings up everything

One `docker compose up` starts the whole system, Track 6 included, with no profile and no
extra command. This page covers how that is checked. The README's Quickstart covers what
a first `up` does and what it needs.

## The services

| Service | What it does | Network | Kind |
|---|---|---|---|
| db, migrate, api, bff, web | Track 1 and 2. db and api listen on 127.0.0.1 only | default; db and api also `airgap` | as before |
| demo-seed | Loads the demo lots' Track 1 data on an empty database; with the data there, ends without the network | default, database login only | init |
| ollama-pull | Downloads the pinned models and checks their digests | `egress` | init |
| ollama | The model server, context 16384 | `airgap` | long-running |
| agents-setup | Downloads the NYC code PDFs, Docling's models and the tokenizer | `egress` | init |
| corpus-load | Converts, splits and embeds the corpus; OCRs the deeds in `data/deeds/` | `airgap`, database login only | init |
| agents | The worker: takes report runs from the queue | `airgap` | long-running |

An init service never fails `up` for want of the network. It exits 0 and records why
setup is incomplete: the worker reports it through its heartbeat, and the reviewer sees
it next to the disabled Generate button. The api, bff and web do not depend on any
Track 6 service.

## `make up-check`

`scripts/up-check.sh` takes the stack down (volumes are kept), starts it as
`docker compose up -d` does, and waits for these, at most 120 minutes:

- every init service has exited 0;
- every long-running service is running, and healthy where it has a health check.

Compose's own `--wait` is not used, so a one-shot service that exits 0 counts as done
on every Compose version.

It then checks:

| Check | Pass |
|---|---|
| `GET /ready` on the API | 200 |
| `GET /health` on the BFF, `/` on the web app | 200 |
| `GET /properties/1008370012` (`DEMO_BBL`) | 200 |
| `code_sections` | more than 0 rows |
| the worker's last heartbeat | `ready` or `busy`, at most 120 s old |

It prints states, exit codes, HTTP codes and counts, never a log line or a value from
`.env`. It exits 1 if anything failed and names what.

`make up-check OFFLINE=1` adds `compose.offline.yaml`, which makes every network
internal, and starts the stack without building or pulling (at most 20 minutes). Then it
takes the stack down and starts it again on the normal networks. This is the Docker-level
check. `make offline-drill` turns the host's network off.

## `make fresh-clone-test`

`scripts/fresh-clone-test.sh` checks the claim for a new machine. It runs these steps:

1. Clone this repository's HEAD (committed work only) into a temporary folder.
2. Run `make env` there, which writes the clone's own passwords and tokens.
3. Run `docker compose build --pull --no-cache`.
4. Run `up-check` as the separate compose project `property-api-fresh`, on ports
   15432, 18000, 13001 and 13000.

The clone gets its own empty database, models and corpus, so the run downloads what a
first `up` downloads and takes 45 to 120 minutes. BuildKit's cache mounts stay warm from
this machine's earlier builds, and the transcript says so.

Before it starts, stop the main stack's Track 6 services, for memory:
`docker compose stop agents corpus-load ollama`. The script refuses to run while they
are up, or while volumes from an earlier `property-api-fresh` run are left.

At the end it removes only what belongs to `property-api-fresh`: its containers,
volumes and images, and the temporary folder. `FRESH_KEEP=1` keeps them. The transcript
goes to `docs/track6/evidence/fresh-clone-<time>.log`, with the clone's secret values
masked.

## Tests

`apps/agents/tests/test_compose.py` reads the compose files as written:

- networks, secrets, order, memory limits and the dev override;
- `.env.example` names every variable compose reads, set or commented out with its
  default.

The scripts need Docker and, for a first `up`, the network, so `make test` does not run
them.
