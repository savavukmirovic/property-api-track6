# Project instructions

<!-- This is the single source of truth for shared project context. Cursor reads it
     natively. Claude Code reads it via the @AGENTS.md import in CLAUDE.md.
     Keep it under about 200 lines. -->

## What this is

The NYC Property Due Diligence Copilot. Track 1 (`apps/api`) is the FastAPI property
API and the ingestion pipeline. Track 2 (`apps/bff`, `apps/web`) is the BFF and the
web app. Clients call the BFF, never the Python API. The risk score is computed once,
in the Python service.

## Layout

    apps/api/                 Track 1 — FastAPI, pipelines, migrations, tests (uv)
    apps/bff/                 Track 2 — Node BFF
    apps/web/                 Track 2 — Next.js
    apps/mobile/              Track 3 — placeholder, not started
    apps/agents/              Track 6 — CrewAI agents, corpus, evals (own uv project and lock)
    packages/shared/          Types generated from the API OpenAPI schema
    packages/design-tokens/   Tokens shared by web and, later, Expo
    .cursor/rules/            Per-track rules, globbed by path

## Commands

    make env         Create or complete .env: random secrets where missing, no value printed
    make up          Build and start the whole stack, Track 6 included
    make up-check    Start the stack and wait until every service is healthy (OFFLINE=1: no network)
    make test        API and agents test suites. This is what "the tests pass" means
    make lint        Tracked-file guard, API and agents ruff + mypy, then TypeScript
    make build       TypeScript workspace (turbo)
    make generate    Regenerate packages/shared from the API schema
    make migrate     Apply Alembic migrations to the local database
    make ci-local    Every CI job's commands, on this machine

Track 6 adds its own commands (`make reviewer`, `make agents-report`, `make eval-*`,
`make offline-drill`, and more); `make help` lists them all, and
[docs/track6/handover.md](docs/track6/handover.md) says where each is documented.

`make test-api` and `make lint-api` run inside `apps/api`, `make test-agents` and
`make lint-agents` inside `apps/agents`. The repo-root `.env` is linked into both for
local runs. Compose reads the root `.env` itself. `apps/agents` never imports `app`:
it talks to the API over HTTP and to the database through the schema, whose one
migration history stays in `apps/api`.

## Conventions that apply everywhere

- Python 3.13, typed. TypeScript strict, no `any`.
- Conventional commits.
- Branches are `type/short-description`. PRs are small enough to read in ten minutes.
- Discipline-specific conventions live in `.cursor/rules/`. Read the one matching the
  files you are changing.

## Boundaries

- Never modify generated files, lockfiles, or committed migration versions.
  `packages/shared/src/api.d.ts` is generated. Run `make generate`; do not edit it.
- Never commit secrets or customer data.
- Never run a command against an environment you did not create in this session.
- Never edit a failing test to make it pass. Report it instead.
- Never read a deed (PDF or image), its OCR text or a hand transcription, from `data/`
  or from the database. Work from metadata only: page counts, ppi, hashes and scores,
  as the Track 6 scripts print them. Deeds stay out of every AI tool's context.

## Working style

- For anything non-trivial, plan first and ask about ambiguity before writing code.
- State how you will verify the change, and show the evidence rather than asserting
  success.
- Keep changes scoped to the task. If you notice something else worth fixing, mention
  it — do not fix it in the same diff.
