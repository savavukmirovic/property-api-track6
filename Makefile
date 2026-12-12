.DEFAULT_GOAL := help
API := apps/api
AGENTS := apps/agents
.PHONY: help up down logs migrate ingest-pluto ingest-pluto-dry ingest-footprints \
	ingest-footprints-dry ingest-acris-codes ingest-acris-codes-dry ingest-all ingest-all-dry \
	demo-seed \
	revision test test-api test-agents test-data test-live lint lint-repo lint-api lint-agents \
	lint-js fmt psql build generate db-migrate-volume db-parity ci-local models-pull agents-smoke \
	agents-bench offline-check up-offline offline-drill env corpus-setup corpus-load corpus-verify \
	corpus-repin corpus-search eval-retrieval deeds-ocr eval-ocr eval-ocr-synthetic agents-report fabrication-drill \
	eval-reports review-stats export-report reviewer test-js up-check fresh-clone-test eval-matcher eval-judge eval-ocr-vision eval-hierarchical

help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-16s %s\n", $$1, $$2}'

env: ## Create or complete .env: random values for the secrets it lacks. Prints no value
	scripts/init-env.sh

up: ## Build and start the whole stack, Track 6 included (dev mode, with reload)
	docker compose up --build -d

up-check: ## Down, up, then every service healthy, demo profile 200, worker ready. OFFLINE=1: internal networks
	OFFLINE=$(OFFLINE) scripts/up-check.sh

fresh-clone-test: ## Clone HEAD to a temp folder, make env, build --no-cache, up-check as property-api-fresh
	scripts/fresh-clone-test.sh

down: ## Stop the stack (keeps the db volume)
	docker compose down

logs: ## Follow api logs
	docker compose logs -f api

migrate: ## Apply migrations to the compose db
	docker compose run --rm migrate

ingest-pluto: ## Load PLUTO into the compose db (writes). Pass ARGS="--limit 1000" to cap rows
	docker compose run --rm ingest python -m pipelines.ingest_pluto --no-dry-run $(ARGS)

ingest-pluto-dry: ## Dry-run PLUTO ingest against the compose db (no writes)
	docker compose run --rm ingest python -m pipelines.ingest_pluto --dry-run $(ARGS)

ingest-footprints: ## Load Building Footprints (BBL<->BIN crosswalk, ~1.08M rows; writes)
	docker compose run --rm ingest python -m pipelines.ingest_footprints --no-dry-run $(ARGS)

ingest-footprints-dry: ## Dry-run Building Footprints ingest (no writes)
	docker compose run --rm ingest python -m pipelines.ingest_footprints --dry-run $(ARGS)

ingest-acris-codes: ## Load ACRIS document control codes (126 rows; writes)
	docker compose run --rm ingest python -m pipelines.ingest_acris_codes --no-dry-run $(ARGS)

ingest-acris-codes-dry: ## Dry-run ACRIS control codes ingest (no writes)
	docker compose run --rm ingest python -m pipelines.ingest_acris_codes --dry-run $(ARGS)

ingest-all: ingest-pluto ingest-footprints ingest-acris-codes ## Load every bulk dataset (writes)

ingest-all-dry: ingest-pluto-dry ingest-footprints-dry ingest-acris-codes-dry ## Dry-run every bulk ingest

demo-seed: ## Load the demo lots' data if missing (as `up` does). Exits 1 if any is still missing
	docker compose run --rm demo-seed python -m pipelines.demo_seed --strict $(ARGS)

revision: ## New migration: make revision m="add pluto table"
	cd $(API) && uv run alembic revision -m "$(m)"

# Local uv commands run in apps/api and apps/agents. Compose still reads the repo-root
# .env, so link it where each Settings looks (the working directory).
$(API)/.env: .env
	ln -sfn ../../.env $(API)/.env

$(AGENTS)/.env: .env
	ln -sfn ../../.env $(AGENTS)/.env

test: test-api test-agents ## API and agents tests, each against a throwaway database

test-api: $(API)/.env ## Unit and API tests against a throwaway database
	cd $(API) && uv run pytest

# The agents run from their own project folder, so `agents` is the package beside the
# tests. Tests that need Ollama or downloaded models are marked and skipped here.
test-agents: $(API)/.env $(AGENTS)/.env ## Agents tests: guard, settings, a migrated throwaway database
	cd $(AGENTS) && uv run --locked pytest

test-data: $(API)/.env ## Read-only checks against the dev db with real ingested data
	cd $(API) && uv run pytest -m data

test-live: $(API)/.env ## Read-only canary checks against live NYC Open Data (network)
	cd $(API) && uv run pytest -m live

lint: lint-repo lint-api lint-agents lint-js ## Tracked-file guard, API and agents (ruff, mypy), TypeScript

lint-repo: ## Fail if a PDF, a TIFF or anything under data/ is tracked (deeds stay local)
	@tracked="$$(git ls-files -z | tr '\0' '\n' \
		| grep -iE '\.(pdf|tiff?)$$|^data/|(^|/)data/(deeds|golden)/' || true)"; \
	if [ -n "$$tracked" ]; then \
		echo "Never commit these (deeds, OCR text and corpus PDFs stay local):" >&2; \
		echo "$$tracked" >&2; \
		exit 1; \
	fi

lint-api: ## ruff + mypy
	cd $(API) && uv run ruff check .
	cd $(API) && uv run ruff format --check .
	cd $(API) && uv run mypy

# The agents image is python:3.13-slim without GUI libraries, which opencv-python needs.
lint-agents: ## ruff + mypy for the agents, and only the headless OpenCV in their lock
	cd $(AGENTS) && uv run --locked ruff check .
	cd $(AGENTS) && uv run --locked ruff format --check .
	cd $(AGENTS) && uv run --locked mypy
	@extra="$$(grep -E '^name = "opencv' $(AGENTS)/uv.lock | grep -vx 'name = "opencv-python-headless"' || true)"; \
	if [ -n "$$extra" ]; then \
		echo "$(AGENTS)/uv.lock may hold only opencv-python-headless:" >&2; \
		echo "$$extra" >&2; \
		exit 1; \
	fi

lint-js: ## Typecheck the TypeScript workspace
	pnpm lint

fmt: ## Auto-format and fix the API and the agents
	cd $(API) && uv run ruff format .
	cd $(API) && uv run ruff check --fix .
	cd $(AGENTS) && uv run --locked ruff format .
	cd $(AGENTS) && uv run --locked ruff check --fix .

psql: ## psql shell in the compose db
	docker compose exec db sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

db-migrate-volume: ## Once per machine: move the db to the pgvector image (docs/track6/db-migration.md)
	scripts/db/migrate-volume.sh

db-parity: ## Check the running db: Postgres 17, PostGIS and pgvector as built, collation
	scripts/db/parity.sh

generate: ## Regenerate packages/shared from the API OpenAPI schema
	cd $(API) && uv run python -m scripts.export_openapi > $(CURDIR)/packages/shared/.openapi.json
	pnpm --filter @property/shared generate

build: ## Build the TypeScript workspace
	pnpm build

ci-local: ## Every CI job here: images, lint, tests on a throwaway db, generated types, actionlint
	scripts/ci/local.sh

# Track 6, local models (docs/track6/local-inference.md). ollama-pull is the only service
# that downloads, and `docker compose up` runs it too; this is the same, but it fails when
# a model is missing. Ollama is stopped meanwhile, so only one server writes the volume.
models-pull: ## Download the pinned Ollama models (online). MODELS="tag ..." adds bench models
	@running="$$(docker compose ps --quiet --status running ollama)"; \
	if [ -n "$$running" ]; then docker compose stop ollama; fi; \
	status=0; \
	docker compose run --rm --no-deps -e PULL_STRICT=1 \
		$(if $(MODELS),-e OLLAMA_PULL_EXTRA="$(MODELS)") ollama-pull || status=$$?; \
	if [ -n "$$running" ]; then docker compose start ollama; fi; \
	exit $$status

# Ollama (and ollama-pull before it) only: the agents service waits for corpus-load,
# which these do not need.
agents-smoke: ## M1: a crew on the local model, in the airgap network (models pulled)
	docker compose up -d --wait ollama
	docker compose run --rm --no-deps agents python -m agents.smoke

# Alone on the machine and plugged in: the numbers are the point. systemd-inhibit keeps
# the laptop awake where there is one.
agents-bench: ## Bench part 1: seconds, tokens/s, parse rate per model and threads. ARGS="--models ..."
	@inhibit=""; \
	if command -v systemd-inhibit >/dev/null 2>&1; then \
		inhibit="systemd-inhibit --what=sleep:idle --who=property-api --why=agents-bench"; \
	fi; \
	docker compose up -d --wait ollama && \
	$$inhibit docker compose run --rm --no-deps agents python -m agents.bench $(ARGS)

offline-check: ## Track 6 logs: no refused egress, no Ollama 400; network isolation; a control
	scripts/offline-check.sh $(FILES)

up-offline: ## Start the stack from what is on this machine: no build, no image pull
	docker compose up -d --no-build --pull never

offline-drill: ## Network OFF for up to 15 min: stack up, M1 smoke, offline-check (announce it)
	scripts/offline-drill.sh

# Track 6, the code corpus (docs/track6/corpus.md). `docker compose up` runs agents-setup and
# corpus-load as init services, which exit 0 when something is missing; these fail instead.
corpus-setup: ## Download the pinned code PDFs and Docling artifacts (online); fails if any is missing
	docker compose run --rm agents-setup python -m pipelines.corpus.download --strict

corpus-load: ## Load the code PDFs into the corpus tables (offline). ARGS="--only hmc"
	docker compose run --rm corpus-load python -m pipelines.corpus.load_code --no-dry-run --strict $(ARGS)

corpus-verify: ## Check the loaded corpus against the PDFs, read again with PDFium (stack up)
	docker compose run --rm --no-deps corpus-load python -m pipelines.corpus.verify

corpus-repin: ## Accept a new edition of the code PDFs into manifest.json (online, on this machine)
	cd $(AGENTS) && uv run --locked python -m pipelines.corpus.repin

# The query reaches the container as one argument, whatever it holds: the shell reads it
# from the environment ($$Q), never from the recipe's text.
corpus-search: ## Search the loaded corpus by number, meaning and words (stack up). Q="28-301.1"
	@test -n "$$Q" || { echo 'usage: make corpus-search Q="28-301.1"' >&2; exit 2; }
	docker compose up -d --wait ollama
	docker compose run --rm --no-deps corpus-load python -m agents.retrieval "$$Q" $(ARGS)

eval-retrieval: ## Recall@1/5/10 and MRR of the search on the golden set (stack up, corpus loaded)
	docker compose up -d --wait ollama
	docker compose run --rm --no-deps corpus-load python -m evals.retrieval

# Deeds (docs/track6/corpus.md). The OCR manifest is mounted over the image's copy, so a
# deed recorded after the image was built is known; the transcriptions only reach eval-ocr.
OCR_MANIFEST_MOUNT = -v "$(CURDIR)/$(AGENTS)/evals/golden/ocr-manifest.json:/app/evals/golden/ocr-manifest.json:ro"

deeds-ocr: ## OCR the deed PDFs in data/deeds into the corpus tables (offline, stack up)
	docker compose run --rm --no-deps $(OCR_MANIFEST_MOUNT) corpus-load \
		python -m pipelines.corpus.ocr_deeds --no-dry-run --strict

eval-ocr: ## CER of the deed OCR against data/golden/ocr (stack up, deeds OCR'd). Prints numbers only
	docker compose run --rm --no-deps $(OCR_MANIFEST_MOUNT) \
		-v "$(CURDIR)/data/golden/ocr:/var/lib/agents/golden-ocr:ro" corpus-load python -m evals.ocr

eval-ocr-synthetic: ## The deed OCR path on a synthetic test document, in a throwaway database (stack up). Not a deed
	scripts/ocr-synthetic.sh

# The OCR escalation's choice of model and threshold, measured on the synthetic document
# only: every page read by RapidOCR and by each vision model, scored against its exact
# transcription. CPU minutes per page and model.
eval-ocr-vision: ## CER of vision models against RapidOCR on the synthetic document (stack up). ARGS="--models ..."
	@inhibit=""; \
	if command -v systemd-inhibit >/dev/null 2>&1; then \
		inhibit="systemd-inhibit --what=sleep:idle --who=property-api --why=eval-ocr-vision"; \
	fi; \
	docker compose up -d --wait ollama && \
	$$inhibit docker compose run --rm --no-deps corpus-load python -m evals.ocr_vision $(ARGS)

# Track 6, the reports (docs/track6/worker.md). The worker in the `agents` service takes
# the runs; these run beside it, in the same image, on the stack that is up.
agents-report: ## Queue a report for a lot and wait for the worker to write it (stack up). BBL=1008370012
	@test -n "$$BBL" || { echo 'usage: make agents-report BBL=1008370012' >&2; exit 2; }
	docker compose run --rm --no-deps agents python -m agents.report "$$BBL" $(ARGS)

fabrication-drill: ## A chat model that makes things up, against the real corpus: nothing invented is stored
	docker compose up -d --wait ollama
	docker compose run --rm --no-deps agents python -m agents.drill

eval-reports: ## Check every stored report against its own citations (stack up); exits 1 on a problem
	docker compose run --rm --no-deps agents python -m evals.reports

eval-matcher: ## Bench part 2: matcher accuracy per model on the golden set (corpus loaded). ARGS="--models ..."
	@inhibit=""; \
	if command -v systemd-inhibit >/dev/null 2>&1; then \
		inhibit="systemd-inhibit --what=sleep:idle --who=property-api --why=eval-matcher"; \
	fi; \
	docker compose up -d --wait ollama && \
	$$inhibit docker compose run --rm --no-deps agents python -m evals.matcher $(ARGS)

eval-judge: ## The judge's advice against the reviewers' decisions (stack up, reviews stored). ARGS="--model ... --limit N"
	@inhibit=""; \
	if command -v systemd-inhibit >/dev/null 2>&1; then \
		inhibit="systemd-inhibit --what=sleep:idle --who=property-api --why=eval-judge"; \
	fi; \
	docker compose up -d --wait ollama && \
	$$inhibit docker compose run --rm --no-deps agents python -m evals.judge $(ARGS)

# Hierarchical delegation (eval only): a manager that delegates to the matcher and the
# drafter, against the production Flow, on the matcher eval's cases. CPU minutes per case.
eval-hierarchical: ## Hierarchical crew against the Flow on the golden cases (stack up). ARGS="--limit N"
	@inhibit=""; \
	if command -v systemd-inhibit >/dev/null 2>&1; then \
		inhibit="systemd-inhibit --what=sleep:idle --who=property-api --why=eval-hierarchical"; \
	fi; \
	docker compose up -d --wait ollama && \
	$$inhibit docker compose run --rm --no-deps agents python -m evals.hierarchical $(ARGS)

# Reviews (docs/track6/review.md). They run in the API's image, on the stack's database.
review-stats: ## Reviewers' decisions: by criterion R1-R4, first drafts against drafts asked for again
	docker compose run --rm --no-deps api python -m app.tools.review_stats

export-report: ## Print a lot's approved report as the public API serves it (JSON). BBL=1008370012
	@test -n "$$BBL" || { echo 'usage: make export-report BBL=1008370012' >&2; exit 2; }
	@docker compose run --rm --no-deps -T api python -m app.tools.export_report "$$BBL"

# The reviewer (docs/track6/review.md). The password is printed once, here: run it in your
# own terminal, not through an assistant. The values reach the recipe from the
# environment ($$EMAIL), never from the recipe's text.
reviewer: ## Create or replace the reviewer account in .env (your terminal). EMAIL=... NAME="..."
	@EMAIL="$$EMAIL" NAME="$$NAME" scripts/make-reviewer.sh

test-js: ## BFF and web unit tests (node:test, vitest)
	pnpm test
