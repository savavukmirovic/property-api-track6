# Track 1 — Data Engineering & Property API: Requirements

NYC Property Due Diligence Copilot. Ingest NYC open property data, resolve it to one property identity (BBL), and serve a joined due-diligence profile through a FastAPI service. Tracks 2 (BFF/TypeScript client) and 4 (contract tests) consume this track's OpenAPI schema.

## Stack

- Python, FastAPI, Pydantic v2, httpx
- Postgres + PostGIS (via provided Docker Compose)
- Data source: NYC Open Data (Socrata) — PLUTO, ACRIS, DOB, ECB, HPD, Building Footprints; NYC GeoSearch v2 for search
- Socrata app token read from `$SOCRATA_APP_TOKEN`, sent as `X-App-Token` header. Never inlined.

## Given (inherited)

Repository template, Docker Compose with Postgres + PostGIS, foundations rules directory. Nothing else.

## Deliverables (owned)

1. Ingestion jobs
2. Warehouse schema
3. Identity resolution (BBL normalisation, BBL↔BIN crosswalk)
4. Risk score
5. FastAPI service serving a property profile by BBL
6. Stable, documented OpenAPI schema at `/openapi.json`
7. Rule file `.cursor/rules/data-nyc.mdc`
8. Handover package for track 2

## API Contract (the primary deliverable)

Ship this schema on **day one with stub data**, before any implementation is real. The contract must not move afterwards; only the implementation behind it changes.

```
GET /properties/{bbl}
  -> PropertyProfile {
       bbl, bin_list[], address, borough,
       zoning{district, overlay, far_built, far_max},
       ownership{source, name, as_of},
       sales[], permits[], violations{dob[], ecb[], hpd[]},
       risk{score, band, drivers[]},
       sources[{dataset, as_of}]   # per-source freshness
     }

GET /search?q=<address> -> [{bbl, bin, label, confidence}]
```

Contract rules:

- `sources[]` must carry each dataset's real as-of date. Every section must be traceable to its own freshness (permits ~3 days, ACRIS ~4 weeks, PLUTO ~3 months, tax liens >1 year).
- `risk` always returns `{score, band, drivers[]}`. Each driver names its evidence and its source. Never a bare score.
- Schema must generate clean TypeScript types (no bare/weak types).

---

## Module 1 — Ingest PLUTO

**File:** `pipelines/ingest_pluto.py`
**Source:** Socrata dataset `64uk-42ks` — `https://data.cityofnewyork.us/resource/64uk-42ks.json`

Core requirements:

- Paginate with `$limit=50000`, `$offset`, and an explicit `$order=:id` (mandatory; omitting it drops/repeats rows).
- Upsert on `bbl`. Never blind-append.
- Normalise `bbl` from decimal string (`'1015590019.00000000'`) to a 10-char string. Never compare raw.
- Null fields are omitted by Socrata — read with `.get()`, never `[]`.
- CLI flags `--dry-run` and `--limit`. Default is dry-run.
- Log: rows in, rows upserted, source freshness date.
- Note: `borough` is a two-letter code (MN, BX); `borocode` is numeric.

Extension (four-day run only):

- Keyset pagination on `:id` instead of `$offset`
- Bulk CSV path (`rows.csv`) for ACRIS-sized loads
- Per-dataset watermark for incremental runs

**Acceptance:**

- [ ] Two consecutive real runs produce identical row counts
- [ ] `SELECT count(*) FROM pluto WHERE bbl='1015590019'` returns exactly 1
- [ ] That BBL has a plausible zoning district

---

## Module 2 — Identity & Joins

**File:** `app/identity.py`

Core requirements:

- Single function `normalise_bbl(borough, block, lot, style)`, used everywhere. No inline BBL formatting.
  - `'bbl'` → boro(1) + block(5) + lot(4)
  - `'unpadded'` → ACRIS, HPD (e.g. `'1559'`, `'19'`)
  - `'bis5'` → DOB, ECB (e.g. `'01559'`, `'00019'`)
- Before coding, report which datasets use which style and the source of that information.
- Build BBL↔BIN crosswalk from Building Footprints (`5zhs-2jue`). A lot can have multiple buildings — do not key to a single BIN.
- Ingest DOB, ECB and HPD violations; join to one property.
- Test asserting a **non-empty** violations result for a known-dirty "canary" building (not merely "no exception").

Extension (four-day run only):

- Condo billing lots (7501+) vs unit lots (1001–6999)
- Co-ops: apartment transfers are not in ACRIS
- Placeholder BINs and test records at block/lot 99999

**Acceptance:**

- [ ] Canary building returns violations from all three sources (DOB, ECB, HPD)
- [ ] The non-empty assertion fails if the padding style is swapped

---

## Module 3 — ACRIS Ownership & Sale History

No ACRIS dataset has a BBL column. Build the chain in this order:

| Step | Dataset | ID | Input → Output |
|---|---|---|---|
| 1 | Legals | `8h5j-fqxa` | borough/block/lot (**unpadded**) → `document_id` list |
| 2 | Master | `bnx9-e6tj` | `document_id` → `doc_type`, `document_date`, `document_amt` |
| 3 | Parties | `636b-3b5g` | `document_id` → names (one-to-many) |
| 4 | Codes | `7isb-wh4c` | `doc_type` → party role labels |

Core requirements:

- Resolve party roles via document control codes (step 4). Never hardcode `party_type '1'` = seller (it is GRANTOR on a deed, BORROWER on a mortgage).
- `document_amt` is the loan amount on a mortgage, not a sale price. Filter to conveyances before treating as sales.

Extension (four-day run only):

- Filter real conveyances by `class_code_description`
- Dedupe by `document_id` (one deed can cover many lots)
- Handle `percent_trans` (partial transfers)
- Cluster owners by C/O mailing address to surface LLC networks

**Acceptance:**

- [ ] BBL `1015590019` returns its 2024 transfer with grantors and grantee correctly labelled (show the rows)
- [ ] A mortgage on the same lot is not reported as a sale

---

## Module 4 — Property API, Risk Score, Freshness

**File:** `app/routers/property.py`

Core requirements:

- `GET /properties/{bbl}` returning the profile via a Pydantic v2 `response_model`.
- Follow backend rules: repositories own the SQL; failures raise `AppError`.
- `GET /search` backed by NYC GeoSearch v2 (keyless), returning BBL and BIN.
- `sources[]` populated with each dataset's real as-of date.
- First risk score with `drivers[]` (evidence + source per driver).
- Review `/openapi.json` and identify fields that would produce weak TypeScript types for track 2.

Extension (four-day run only):

- Weighted score: HPD class C > A; recent > old
- Per-source cache TTLs (e.g. permits daily, PLUTO twice a year)
- Tightened OpenAPI: examples, enums, no bare types

**Acceptance:**

- [ ] Endpoint returns a full profile for the canary building
- [ ] Every section carries its own as-of date
- [ ] Generated OpenAPI schema produces clean TypeScript

---

## Required Data Handling Rules

These must hold across all code (also encoded in the rule file):

| Trap | Required behaviour |
|---|---|
| Wrong-padded query returns empty, building looks clean | One `normalise_bbl()`; non-empty test against a known-dirty building |
| `party_type 1` hardcoded as seller | Resolve labels through document control codes every time |
| Only legacy BIS permits queried (work appears to stop in 2019) | Union legacy BIS and DOB NOW permit datasets with a source discriminator |
| Condo billing lot used for ACRIS (unit sales missing) | Query the block and filter the lot range; state explicitly that co-op transfers are not in ACRIS |
| `max(issue_date)` trusted (live dataset looks abandoned) | Never trust date column types; parse and bound on ingest |
| Empty lot-query result | Treat as a suspected bug, not a finding |
| Timestamps | Timezone-aware UTC |
| Money | `DECIMAL`, never `FLOAT` |
| Source date columns | Parse and bound to `[1900, today + 1y]` |
| Environments | Never connect to prod; ask which environment |

Process requirements:

- Every module ends with a verifiable query (row counts, a known building, a known deed) and a check against the canary building.
- Cross-review: Cursor writes, Claude reviews.
- Agent must ask (plan mode) on genuine ambiguity, e.g. "which lot is the condo?".

---

## Rule File Artefact

**File:** `.cursor/rules/data-nyc.mdc`

- Frontmatter: `description: NYC open-data ingestion and warehouse rules`, `globs: pipelines/**/*.py, app/repositories/**/*.py`, `alwaysApply: false`
- Sections: Ingestion, Identity, Types and time, Environments (content per the rules table above)
- Reference: `@pipelines/ingest_pluto.py`
- Must be written from the corrections actually made during the track, not copied from the template.

---

## Definition of Done

| # | Check | Proof |
|---|---|---|
| 1 | Stack comes up from a clean clone | `docker compose up`, then the API answers |
| 2 | Ingestion is idempotent | Run twice; identical row counts |
| 3 | Canary building is dirty | Known-violation building shows violations from all three sources |
| 4 | Sale history labels parties correctly | A mortgage is not listed as a sale |
| 5 | Every section has its own as-of date | `sources[]` populated and accurate |
| 6 | Risk score names its drivers | No bare number anywhere in the payload |
| 7 | OpenAPI generates clean types | Track 2's generator run against it now |

## Handover to Track 2

1. The running API
2. The OpenAPI URL (`/openapi.json`)
3. A one-page note of what is deliberately missing or untrustworthy (e.g. incomplete condo sale history, year-stale tax liens)
