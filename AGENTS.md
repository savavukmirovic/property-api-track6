# Project instructions

<!-- This is the single source of truth for shared project context. Cursor reads it
     natively. Claude Code reads it via the @AGENTS.md import in CLAUDE.md.
     Keep it under about 200 lines. -->

## What this is

<!-- One paragraph. What the system does, who uses it, and what it must never do.
     Replace this. -->

A REST API and ingestion pipeline serving order data to a web client and a mobile app.

## Layout

    app/          FastAPI service — routers, services, repositories
    pipelines/    Ingestion jobs
    models/       Warehouse SQL models
    src/          React web client
    mobile/       React Native app
    infra/        Terraform and Kubernetes manifests
    tests/        pytest suites
    e2e/          Playwright specs

## Commands

    make dev          Start Postgres, the API and the client locally
    make test         Full test suite. This is what "the tests pass" means
    make lint         Ruff, mypy, eslint, tsc
    make migrate      Apply Alembic migrations to the local database
    make seed         Populate the local database with deterministic sample data

## Conventions that apply everywhere

- Python 3.12, typed. TypeScript strict, no `any`.
- Conventional commits.
- Branches are `type/short-description`. PRs are small enough to read in ten minutes.
- Discipline-specific conventions live in `.cursor/rules/`. Read the one matching the
  files you are changing.

## Boundaries

- Never modify generated files, lockfiles, or committed migration versions.
- Never commit secrets or customer data.
- Never run a command against an environment you did not create in this session.
- Never edit a failing test to make it pass. Report it instead.

## Working style

- For anything non-trivial, plan first and ask about ambiguity before writing code.
- State how you will verify the change, and show the evidence rather than asserting
  success.
- Keep changes scoped to the task. If you notice something else worth fixing, mention
  it — do not fix it in the same diff.
