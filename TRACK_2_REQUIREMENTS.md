# Track 2 — Full Stack: the BFF and the Web App

**NYC Property Due Diligence Copilot · Track 2 of 6**

> Source: `Track-2-Full-Stack.pptx` (13 slides incl. speaker notes). This document captures **everything** the deck asks for, organized as buildable requirements.

---

## 1. Goal

Turn Track 1's Property API into something a human can actually use:

- A **Node + TypeScript BFF** (Backend-for-Frontend) that **composes and caches**.
- A **Next.js web app** where searching an address gives you a **due-diligence profile you can trust**.

**Stack:** Node, Next.js, TypeScript, TanStack Query, zod, Playwright, openapi-typescript.

### Guiding principles

| Principle | Meaning |
|---|---|
| **Two services, one contract** | The BFF is the *only* thing clients (web + mobile) call. |
| **Honesty is a feature** | Every panel shows how stale its data is. Track 1's caveats about stale/incomplete data must be *visible in the UI*, not buried. |
| **The contract is the deliverable** | Types are generated from the Python OpenAPI schema, never hand-written. A Track 1 field change must break your build. |
| **Failed ≠ Empty** | "No violations found" and "we could not load violations" must never render the same way. *This is the whole product.* |

---

## 2. System context

```
NYC Open Data  ›  Ingest + warehouse   ›  Property API     ›  BFF              ›  Web        ›  Mobile
(PLUTO, ACRIS,    (Socrata → Postgres/    (FastAPI · Python)   (Node · TS)         (Next.js)     (Expo · RN)
 DOB, ECB, HPD)    PostGIS)                  Track 1             ◀── TRACK 2 ──▶                 Track 3
```

Cross-cutting tracks: **Automated test suite** (contract, data-quality, E2E, load — Track 4), **Platform & delivery** (containers, CI/CD, secrets, scheduled ingestion, observability, freshness SLOs), **Agentic layer V2** (CrewAI + Ollama + PGVector reading deeds/code → corrective-action report — Track 6).

### Why a BFF (not the browser calling Python directly)

1. The property profile is a **fan-out across several sources** — compose it server-side, once, and cache it.
2. The **mobile app (Track 3)** needs the same shaped payload without re-implementing it.
3. **GeoSearch and Socrata tokens belong on a server**, not in a client bundle.

The BFF is **thin** — it composes, caches, shapes, and guards secrets. **It does not own domain logic.** The risk score is computed once, in Python, and never recomputed in the BFF (if computed in two places, the answers diverge).

---

## 3. Scope

### What you inherit
- A running **FastAPI service** + its **OpenAPI schema** (`http://localhost:8000/openapi.json`).
- A written **note from Track 1** about which data is stale or incomplete (e.g., condo sale history, co-op transfers absent from ACRIS).

### What you own
- **Node BFF** — composition, caching, search, auth, rate limiting.
- **Next.js web app** — consumes the BFF.

### What the next tracks need
- **Track 3 (mobile)** calls the *same BFF endpoints* and imports the *same shared types*.
- **Track 4** writes end-to-end tests against your web app.
- **Track 6**'s agent later replaces the hand-built report → build it properly.

---

## 4. Repository layout

```
apps/
  bff/                         # Node BFF (TypeScript)
  web/                         # Next.js app
    src/features/search/       # Module 2
    src/features/property/     # Module 3 — the reference pattern for rules
packages/
  shared/                      # Generated types from Python OpenAPI (day one!)
  design-tokens/               # One token set used by Next.js and Expo
.cursor/rules/frontend-nyc.mdc # Rule file artefact (§10)
```

> **Put the shared types package in place on day one.** If mobile redefines `PropertyProfile` locally, the platform has quietly forked.

---

## 5. BFF API contract

```
GET  /api/search?q=<address>
       -> [{ bbl, bin, label, confidence }]

GET  /api/properties/:bbl
       -> PropertyProfile: the Python payload, plus
          - a per-panel freshness verdict: fresh | lagging | stale
          - any coverage caveats worth showing a user

POST /api/watchlist   { bbl }  -> saved property
GET  /api/watchlist            -> [PropertySummary]
```

- All types live in `packages/shared`, **generated** from the Python OpenAPI schema. Never hand-written or edited.
- No `any`. Strict TS build.

---

## 6. Modules

Each module has a **Core** (always) and an **Extension** (four-day run only).

### Module 1 — The BFF: compose, cache, keep the keys server-side

**Core**
- [ ] Generate TypeScript types from Python `/openapi.json` into `packages/shared` using **openapi-typescript**.
- [ ] `GET /api/properties/:bbl` — calls the Python API, composes and shapes the profile, adds a **per-panel freshness verdict** (`fresh | lagging | stale`) derived from `sources[]`.
- [ ] **Cache per source, not per response**, with TTLs matching real update frequency (e.g., permits change daily; PLUTO twice a year).
- [ ] Tokens stay on the server. Nothing secret reaches the client bundle.

**Extension**
- [ ] **Request coalescing** — concurrent requests for the same BBL → one upstream call.
- [ ] **Error taxonomy** — *upstream down*, *not found*, and *partial data* are three different states.
- [ ] **Rate limiting** — one enthusiastic client cannot exhaust the Socrata quota.

**Constraints:** no secrets in client code, no `any`.

**✓ Done when:** `npm run build` passes strict; deleting `packages/shared` and regenerating changes nothing (regenerate-and-diff); the route returns a shaped profile; no token appears anywhere in the client bundle.

---

### Module 2 — Search: from a typed address to a BBL

Source: **NYC GeoSearch v2** (keyless) — returns BBL and BIN in `properties.addendum.pad`.
- `GET https://geosearch.planninglabs.nyc/v2/autocomplete?text=...` — as the user types
- `GET https://geosearch.planninglabs.nyc/v2/search?text=...&size=5` — on submit

Location: `apps/web/src/features/search/`

**Core**
- [ ] Autocomplete against GeoSearch.
- [ ] Resolve a selection to a BBL and navigate to the profile.
- [ ] All three states: **loading skeleton**, **no results**, **request failed**.
- [ ] Show match confidence — surface `properties.confidence` and `match_type` in each result row. **A low-confidence fallback match must look different from an exact one** ("a fallback match is not a match").
- [ ] Follow frontend rules: real buttons, every input labelled.

**Extension**
- [ ] Debounce and cancel in-flight requests; cache recent lookups.
- [ ] Full keyboard navigation with a visible focus ring.
- [ ] Useful no-result state: suggest a borough, or offer a BBL entry box.
- [ ] Recent searches.

**Note:** GeoSearch often returns **condo billing lots (BBL ending 7501)**. The search is correct, but downstream sale history is incomplete — the user needs to be told (ties to Track 1's condo caveat).

**✓ Done when:** typing an address gives you a BBL, and a fuzzy match is visibly distinguishable from an exact one *before you click it*. Provide screenshots of loading, empty, error states, and a low-confidence match vs. an exact one.

---

### Module 3 — The profile page, and telling the truth about data

**Core**
- [ ] Panels for **ownership, zoning, sale history, permits, violations** (one panel per section).
- [ ] Each panel renders **its own as-of date** from `sources[]`.
- [ ] **Four distinct states per panel** (all four will be checked):

  | State | Meaning | Copy / treatment |
  |---|---|---|
  | **Loaded** | Data, with its as-of date | "as of 12 Aug" (green) |
  | **Empty** | No records exist | "No records found" — stated positively. Not a blank box. |
  | **Stale** | Loaded, but source is behind | "as of Feb 2025 — lagging" (amber); badge escalates with age |
  | **Failed** | We could not load this | "Could not load — retry" (red). **Never** drawn like empty. |

- [ ] **Risk score shows its drivers**, never a bare number (e.g., "62 — 3 open ECB · 1 HPD class C · permit expired 2024").

**Extension**
- [ ] **Coverage caveats** in place (e.g., co-op transfers are absent from ACRIS — say so inside the sale-history panel).
- [ ] **Escalating stale badge** — three days is fine; fourteen months is not.
- [ ] **Print styles** so the profile is legible as a PDF.

**✓ Done when:** with the upstream Python API **stopped**, every panel says it *failed* rather than showing an empty section, and the page is still readable. Provide screenshots of all four states.

> One-day run: it's acceptable to ship the profile page with **two panels instead of five** — the pattern matters, not the coverage.

---

### Module 4 — Accounts, a watchlist, and the report

**Core**
- [ ] **Auth**, protected routes, session restore.
  - Access tokens **in memory** + **httpOnly refresh cookie**. **Never localStorage.**
  - Handle expiry mid-request: **refresh once**, then redirect to login **preserving the route**.
- [ ] **Watchlist** — save a property, list saved properties (`POST/GET /api/watchlist`).
- [ ] **Printable due-diligence report** at `/properties/:bbl/report`. **Every claim carries its source and its as-of date. No claim without both.**
- [ ] **Security review of the auth diff by a *different* tool** than the one that wrote it (fresh context). Review checks:
  - tokens reaching storage or logs
  - routes checking authentication but not authorisation
  - redirect targets taken from user input
  - report file + line; if no impact, say so in one sentence.

**Extension**
- [ ] Server components + streaming for the heavy profile fetch.
- [ ] **Share links** with a scoped, expiring token.
- [ ] **PDF export**, with freshness dates carried into the document.

**✓ Done when:** you stay logged in across a restart; the report prints legibly with every claim sourced and dated; two different tools have reviewed the auth diff.

---

## 7. Design requirements (from the "Design" slide)

![Design reference](assets/design-reference-slide6.png)

**Interactive design canvas (Claude Design):** https://claude.ai/artifact/4grNdcWsVqrBB7cRVCNa9G — web search, web profile (toggle *Upstream API → Down* to see every panel fail honestly), mobile search, mobile profile, and a four-state panel spec. Values in `[BRACKETS]` are placeholders, not real data.

**Agent build guide:** [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md) — exact tokens, the `@nyc/ui` component library spec, page composition, and the agent rule file.

**"One design, two densities."** Track 2 makes these decisions on web; Track 3 honours them on mobile. They are not two designs.

- **One token set** in `packages/design-tokens` — used by both Next.js and Expo.
- **Same information, different density:** web opens panels; mobile collapses them (collapsed by default, "one thumb, one scroll") and keeps search in thumb reach.
- **Accessibility:** **16px minimum text**, **4.5:1 contrast**, **44px touch targets**, real buttons.
- **Freshness is design, never a footnote.**
- **Give the agent the design, not adjectives** — e.g. *"Panel header: source name left, as-of date right, 12px, muted."*

### Screens

| Screen | Contents |
|---|---|
| **Web · search** | Title "NYC Due Diligence"; labelled input "Search an address or BBL"; result rows with a confidence pill — **EXACT** (green) vs **FALLBACK** (amber); helper text: "Match confidence is visible before you click. Due diligence on the wrong building is the expensive mistake." |
| **Web · property profile** | Header "350 5TH AVE · BBL 1008350035"; risk score tile (**62**) next to its **Risk drivers** list; stacked panels (Ownership / Sale history / Violations / Permits) each with as-of date right-aligned and state colour. "Four panels, four different truths." |
| **Mobile · search** | Search input at top, result list, offline banner ("Saved · offline, last synced 2h ago"), bottom tab bar: Search · Saved · Me |
| **Mobile · profile** | Address header, pill "RISK 62 · 3 drivers", collapsible panels (Violations in failed state with retry icon), bottom tab bar |

### State colour language

| State | Colour | Copy |
|---|---|---|
| Loaded | Green | The data, and the date it was true. Every panel carries its own. |
| Empty | Purple/neutral | "No records found" — stated positively. |
| Stale | Amber | Loaded, but behind. Badge escalates with age. |
| Failed | Red | "We could not load this." Never drawn like empty. |

---

## 8. AI practice this track drills

1. **Scoped rules** — a frontend rule attached to `src/**/*.tsx` (and BFF `.ts`) only; never loads for Track 1's Python and vice versa.
2. **Encoding taste** — "Every panel shows its own as-of date" can't be linted; that's what a rule is for.
3. **Visual verification** — screenshots are the done condition. Stop the API and look at the screen; reading a diff won't reveal a missing empty state.
4. **Reviewing for absence** — ask "what is missing?" (empty state, error path, keyboard), not "is this right?"

**The domain trap:** a property with no violations and a property whose violation data failed to load look identical in a naive UI. One is good news; the other is a broken product giving dangerous advice.

---

## 9. Anti-patterns → what to do instead

| ✕ How it goes wrong | ✓ Do instead |
|---|---|
| Failed fetch renders as empty panel → broken app looks like a clean building | Four states per panel; screenshots of all four as the done condition |
| One cache TTL for everything → daily permits served from a week-old entry | Cache per source with TTLs matching real update frequency |
| Hand-written API types drift from the Python schema silently | Generate from OpenAPI; a contract change should break the build |
| Risk score recomputed in the BFF "for convenience"; answers diverge | BFF composes and caches; domain logic lives in exactly one service |
| Happy path ships; empty state discovered by whoever buys the building | Stop the upstream API on purpose, every session, and look at the screen |

---

## 10. Artefact: rule file `.cursor/rules/frontend-nyc.mdc`

```markdown
---
description: Next.js and BFF conventions for the copilot
globs: apps/web/**/*.tsx, apps/bff/**/*.ts
alwaysApply: false
---
## Every data panel handles four states
- loaded, with its own as-of date
- empty  — 'no records found', stated positively
- stale  — loaded, but the source is behind
- failed — we could not load this. Never render this
  the same as empty. A user must not mistake a broken
  fetch for a clean record.
## Types
- API types are generated into packages/shared from
  the Python OpenAPI schema. Never hand-write or edit
  a generated type. No `any`.
## The BFF is thin
- It composes, caches, shapes and guards secrets.
- No domain logic. The risk score is computed once,
  in the Python service, and never recomputed here.
## Components
- Named exports. Under 200 lines. Real buttons and
  links. Every input has a label.
Follow the patterns in @apps/web/src/features/property/
```

Why each line matters: the four-states block encodes taste no linter can check; the shared-types line prevents a platform fork; the freshness line turns an editorial decision into convention; the no-domain-logic line keeps the risk score in one place; the reference at the bottom does more than any instruction above it.

---

## 11. Schedule options

**One-day intensive** (extensions become take-home):

| Time | Block |
|---|---|
| 09:30 | Module 1 core — 75 min |
| 11:00 | Module 2 core — 75 min |
| 13:30 | Module 3 core — 75 min |
| 15:00 | Module 4 core — 75 min |
| 16:30 | Integration check and review — 45 min |

**Four-day in-depth:** Day N = Module N core + extension + peer review; Day 4 adds integration and handover. Two hours/day (or one hour with extension as homework).

---

## 12. Definition of done (end of week)

| # | Check | How you prove it |
|---|---|---|
| 1 | Types are generated, not written | Delete and regenerate; nothing changes |
| 2 | Search resolves an address to a BBL | Including a visible confidence signal |
| 3 | Every panel shows its own as-of date | Open a profile; every section is dated |
| 4 | **Failed never looks like empty** | Stop the API; every panel says so honestly |
| 5 | The risk score shows its drivers | No bare number anywhere in the UI |
| 6 | Auth was reviewed by two tools | One wrote it, the other reviewed it |

## 13. Handover to Track 3

Deliver three things:
1. The **BFF endpoints**.
2. The **shared types package** (`packages/shared`).
3. An **honest note about which panels are thin** (e.g., condo sale history is incomplete — mobile must not present it more confidently than web does).

Expect mobile's first question: *"Can I just call the Python API directly?"* — the answer is **no**, for the three BFF reasons in §2.
