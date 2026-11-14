# Track 1 handover note for Track 2

The API lives in `apps/api`. The commands below run from the repository root. `make generate` writes `packages/shared` from this service's OpenAPI schema.

## Run it

```sh
cp .env.example .env       # set POSTGRES_PASSWORD
docker compose up --build  # db -> migrate -> api :8000, bff :3001, web :3000
make ingest-all            # PLUTO, building footprints, ACRIS codes; required, slow
curl localhost:8000/properties/1015590019   # the canary: 1493 York Avenue
curl 'localhost:8000/search?q=1493%20York%20Avenue'
```

Contract: <http://localhost:8000/openapi.json> (interactive: `/docs`). Without PLUTO loaded, `/properties/{bbl}` answers `503 data_not_loaded`. The first request for a lot takes seconds (violations, permits and ACRIS are fetched live, then cached 1 day; ACRIS 7 days).

## Deviations from the requirements contract

- `GET /search` returns `{"results": [...]}` (not a bare array) and accepts `limit` (1-10, default 5). Frozen.
- `risk` is never null; band `unknown` (score 0) means not scorable, with drivers naming the unavailable sources.
- `sources[]` items carry an extra `status` field: `ok` | `unavailable` | `not_covered` (`not_covered` is never emitted today).

## Reading the data

- `null` means the source failed or was not loaded. `[]` means it answered and found nothing. Never render them alike.
- Missing or untrustworthy:
  - Co-op apartment transfers are not in ACRIS.
  - Condo billing lots show unit sales, and take the owner from PLUTO.
  - Staten Island has only transfer-tax returns (deeds are with the county clerk).
  - Tax liens are not ingested.
  - ACRIS runs about six weeks behind; PLUTO months behind.
  - BBLs absent from PLUTO (condo unit lots) return 404.
  - The risk score is a first heuristic over open violations; it is `unknown` when any violation source is down.
  - A PLUTO `--limit` load still counts as loaded and records `as_of` (ingest_pluto.py gap).
- Not built: keyset pagination, bulk CSV path, watermarks, owner clustering.

## Weak types in the generated client

From reading the schema; the `npx openapi-typescript` check was not run (see below). None changed in this pass; each needs a shape change.

- Money (`Sale.amount`, `EcbViolation.penalty_imposed`, `.balance_due`) is a decimal **string**, no format hint. Do not `Number()` it.
- `far_built`, `far_max`, `percent_trans` are floats. `far_max` is derived (largest of three PLUTO FAR columns).
- Free text, not enums: `Permit.status`, `Permit.work_type`, `DobViolation.violation_type`, `Sale.doc_type`, `Sale.class_code_description`. BIS and DOB NOW vocabularies differ.
- `Ownership.source` is the whole `Dataset` enum; only `pluto` and `acris_parties` occur.
- `HpdViolation.violation_class` is an inline literal union; other enums are named types.
- `RiskDriver.label` and `.evidence` are prose; counts and violation IDs are inside a string. `contribution` has no bounds.
- `Bbl` and `Bin` regex patterns become plain `string`. Nullable fields are required `T | null`.

## For a human

- Re-record `tests/fixtures/geosearch/1493-york-avenue.json` with curl (it was captured through WebFetch). `CANARY_LABEL` is now `1493 YORK AVENUE, New York, NY, USA` to match it; its confidence is 0.8.
- Run the TypeScript check: `npx openapi-typescript http://localhost:8000/openapi.json -o /tmp/api.d.ts`, then search it for `any`, `unknown`, `Record<string, never>`.
