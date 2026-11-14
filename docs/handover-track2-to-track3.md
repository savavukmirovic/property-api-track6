# Track 2 handover to Track 3

## Call the BFF, not Python

Mobile and web both use the same Node BFF (`apps/bff`). Do not call `apps/api` from clients.

- `GET /api/search?q=&mode=autocomplete|search`
- `GET /api/properties/:bbl`
- `POST /api/watchlist` / `GET /api/watchlist` (auth required)
- Auth: `POST /api/auth/login`, `POST /api/auth/refresh`, `POST /api/auth/logout`

Types: `packages/shared` (generated from OpenAPI) plus the shaped profile fields documented in `apps/bff/src/contract.ts`.

## Panels that must stay honest

- **Sale history (ACRIS):** co-op transfers are absent; condo unit sales sit on unit lots; billing lots ending `7501` under-report history.
- **Violations / permits:** live fetches; when a source is down the API returns `null`, not `[]` — mobile must use the same four panel states as web.
- **Risk:** computed only in Python; never recompute in the BFF or UI.
- **Staten Island deeds:** may be thin; transfer-tax returns only.

## Thin vs complete

All five profile panels are wired on web. Zoning and ownership are PLUTO-heavy (months behind). ACRIS panels carry the six-week lag caveat. Violations/permit panels fail distinctly when upstream is stopped — verify by stopping the Property API, not by guessing from empty arrays.