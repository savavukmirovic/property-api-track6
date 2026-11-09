# Track 1 — Data Engineering & Property API: Build Plan

NYC Property Analytics API. 

Python · FastAPI · Pydantic v2 · httpx · Postgres + PostGIS · Docker Compose · Socrata (NYC Open Data) · NYC GeoSearch v2.

**Critical path:** Steps 0 → 1 → 2 → 7. Ship the stub contract first, then fill in the real data behind it.

---

## Step 0 — Environment setup

Clone the template, start Postgres/PostGIS with `docker compose up`, get a Socrata app token and put it in `.env` as `SOCRATA_APP_TOKEN`.

**Acceptance criteria**
- [ ] The stack comes up from a clean clone with one command
- [ ] The PostGIS extension is enabled
- [ ] The token is read from the environment and never appears in code

---

## Step 1 — Contract-first API stub

Define Pydantic models for `PropertyProfile` and the search result. Build `GET /properties/{bbl}` and `GET /search?q=` returning stub data.

```
GET /properties/{bbl} -> PropertyProfile {
  bbl, bin_list[], address, borough,
  zoning{district, overlay, far_built, far_max}
  ownership{source, name, as_of},
  sales[], permits[], violations{dob[], ecb[], hpd[]},
  risk{score, band, drivers[]},
  sources[{dataset, as_of}]
}
GET /search?q=<address>&limit=<1..10, default 5> -> {results: [{bbl, bin|null, label, confidence 0..1}]}
```

**Acceptance criteria**
- [ ] `/openapi.json` is served and includes every field in the contract
- [ ] Track 2's TypeScript generator runs against it without errors
- [ ] The contract is shared with Track 2 on day 1

---

## Step 2 — PLUTO ingestion (Module 1)

Write `pipelines/ingest_pluto.py` for dataset `64uk-42ks`. Page with `$limit=50000` and `$order=:id`, upsert on BBL, normalise BBL from `'1015590019.00000000'` to 10 characters, use `.get()` for fields that may be missing, and support `--dry-run` (default) and `--limit`.

**Acceptance criteria**
- [ ] Two consecutive real runs produce identical row counts
- [ ] `SELECT count(*) FROM pluto WHERE bbl='1015590019'` returns 1, with a plausible zoning district
- [ ] Each run logs rows fetched, rows upserted and the source's freshness date
- [ ] *Extension:* keyset pagination on `:id`, bulk CSV path (`rows.csv`), incremental runs using a per-dataset watermark

---

## Step 3 — Identity layer (Module 2)

Write `app/identity.py` with `normalise_bbl(borough, block, lot, style)`:

| style | Used by | Format |
|---|---|---|
| `bbl` | canonical | boro(1) + block(5) + lot(4) |
| `unpadded` | ACRIS, HPD | `'1559'`, `'19'` |
| `bis5` | DOB, ECB | `'01559'`, `'00019'` |

Build the BBL↔BIN crosswalk from Building Footprints (`5zhs-2jue`).

**Acceptance criteria**
- [ ] No BBL is formatted inline anywhere; all formatting goes through `normalise_bbl()`
- [ ] The dataset → padding-style mapping is documented, with its source
- [ ] Unit tests cover every style
- [ ] The crosswalk returns the correct BIN(s) for the canary building
- [ ] *Extension:* condo billing lots (7501+) vs unit lots (1001–6999), co-ops, placeholder BINs, block/lot 99999 test records, multi-BIN lots

---

## Step 4 — Violations fetch & joins (Module 2)

On `GET /properties/{bbl}`, fetch DOB (BIS + DOB NOW Safety), ECB and HPD violations from Socrata when the per-dataset TTL has expired; upsert into `dob_violations`, `ecb_violations`, `hpd_violations` and replace the cached set for that lot. Query by padded block/lot **or** any BIN in `bin_list`, dedupe on the record key. Capture `source_as_of` on `bbl_fetches` at fetch time (not live `dataset_freshness`).

**Acceptance criteria**
- [ ] The canary (known dirty) building returns violations from all three sources
- [ ] A test asserts a **non-empty** result, and it fails if the padding style is swapped
- [ ] Re-fetching the same BBL does not duplicate rows (replace-the-set)

---

## Step 5 — Permits fetch

Per-BBL fetch (same TTL/cache pattern as Step 4) into one combined `dob_permits` table with a `source` column (`bis` | `dob_now`).

**Acceptance criteria**
- [ ] Recent permits appear for active buildings (nothing looks as if it stopped in 2019)
- [ ] Date columns are parsed and bounded to [1900, today + 1 year] on ingest
- [ ] Re-fetch is idempotent (replace-the-set)

---

## Step 6 — ACRIS ownership & sale history (Module 3)

Per-BBL fetch (skipped for condo billing lots — report `not_covered`, not an empty list). Chain the four datasets:

1. Legals `8h5j-fqxa`: unpadded borough/block/lot → `document_id` list
2. Master `bnx9-e6tj`: `document_id` → doc_type, document_date, document_amt
3. Parties `636b-3b5g`: `document_id` → names (one-to-many)
4. Codes `7isb-wh4c`: doc_type → party role labels

**Acceptance criteria**
- [ ] BBL `1015590019` returns its 2024 transfer, with grantors and grantee labelled correctly
- [ ] Party roles come from the Codes table, never hardcoded
- [ ] A mortgage on the same lot is not reported as a sale
- [ ] Amounts are stored as `DECIMAL`
- [ ] *Extension:* filter to conveyances by `class_code_description`, dedupe by `document_id`, handle `percent_trans`, cluster owners by C/O address

---

## Step 7 — Real API implementation (Module 4)

Replace the stub with real data in `app/routers/property.py`. SQL lives in repositories, failures go through `AppError`, and `/search` uses NYC GeoSearch v2.

**Acceptance criteria**
- [ ] The canary building returns a full, real profile
- [ ] `sources[]` shows each dataset's **payload** as-of date — from `bbl_fetches.source_as_of` / `ingest_runs.source_as_of` (captured at load time), never live Socrata `rowsUpdatedAt` alone; ACRIS prefers `good_through_date` when present
- [ ] `/search` returns the BBL and BIN for an address
- [ ] The contract shape has not changed since Step 1

---

## Step 8 — Risk score

Return `risk{score, band, drivers[]}`, where every driver names its evidence and source.

**Acceptance criteria**
- [ ] There is never a score without drivers
- [ ] A known dirty building scores higher than a known clean one
- [ ] *Extension:* weighting (HPD class C over A, recent over old)

---

## Step 9 — Hardening (extension)

Per-source cache TTLs live in `app/datasets/registry.py` (permits/violations ~7 days, PLUTO ~6 months). `dataset_freshness` monitors staleness (source ahead of our copy) but does not set `sources[].as_of`. Tighten the OpenAPI schema with examples, enums and no bare types.

**Acceptance criteria**
- [ ] TTL refetch respects each source's configured cache window; stale cache + failed refetch → section `unavailable`
- [ ] First fetch for a BBL may block the request (synchronous parallel Socrata calls) — documented exception to the >1s task-queue rule
- [ ] The generated TypeScript has no `any` or loose types

---

## Step 10 — Rule file

Write `.cursor/rules/data-nyc.mdc`, scoped to `pipelines/**/*.py` and `app/repositories/**/*.py`, based on the corrections you actually made.

**Acceptance criteria**
- [ ] It covers idempotent upserts, explicit `$order=:id`, `.get()` for missing fields, `normalise_bbl()` only, **empty result = suspected bug**, UTC timestamps, `DECIMAL` money, date bounding, never connecting to prod
- [ ] It references `@pipelines/ingest_pluto.py`

---

## Step 11 — Handover to Track 2

Hand over the running API, the OpenAPI URL and a one-page note on what is deliberately missing (for example, **condo sale history** — billing lots report ACRIS as `not_covered`; unit-lot mapping not implemented — or a year-stale tax lien dataset).

**Acceptance criteria: definition of done**
- [ ] The stack comes up from a clean clone (`docker compose up`, then the API answers)
- [ ] Ingestion is idempotent (two runs, identical counts)
- [ ] The canary building shows violations from all three sources
- [ ] The sale history labels parties correctly (a mortgage is not listed as a sale)
- [ ] Every section carries its own as-of date (`sources[]` is populated and accurate)
- [ ] The risk score names its drivers (no bare number)
- [ ] The OpenAPI schema generates clean types (Track 2's generator has been run against it)
