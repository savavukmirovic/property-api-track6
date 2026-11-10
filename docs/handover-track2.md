# Track 1 handover note for Track 2

## Deviations from the requirements contract

- `GET /search` returns `{"results": [...]}` (not a bare array) and accepts `limit` (1–10, default 5). Frozen.
- `risk` is never null; band `unknown` (score 0) means not scorable, with drivers naming the unavailable sources.
- `sources[]` items carry an extra `status` field: `ok` | `unavailable` | `not_covered`.
- The canary stub (1015590019, 1493 York Ave, BIN 1050350) is illustrative except identity and zoning.
