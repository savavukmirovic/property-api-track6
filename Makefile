.DEFAULT_GOAL := help
.PHONY: help up down logs migrate ingest-pluto ingest-pluto-dry revision test test-data lint fmt psql

help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

up: ## Start db, run migrations, start api (with reload)
	docker compose up --build -d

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

revision: ## New migration: make revision m="add pluto table"
	uv run alembic revision -m "$(m)"

test: ## Unit and API tests against property_api_test
	uv run pytest

test-data: ## Read-only checks against the dev db with real ingested data
	uv run pytest -m data

lint: ## ruff + mypy
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy

fmt: ## Auto-format and fix
	uv run ruff format .
	uv run ruff check --fix .

psql: ## psql shell in the compose db
	docker compose exec db sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'
