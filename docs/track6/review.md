# Corrective-action reports: the API, review and publishing

A report the worker writes ([worker.md](worker.md)) is a draft. Nobody but a reviewer
sees it until a reviewer approves it. This page covers the API's four routes, who can
call each one, and the review rules. The tables are described in
[reports.md](reports.md).

## Routes

| Route | Caller | Answer |
|---|---|---|
| `GET /properties/{bbl}/corrective-actions` | anyone (public, like the profile) | `CorrectiveActionsPublic` |
| `GET /properties/{bbl}/corrective-actions/review` | the BFF, for a reviewer: `X-Internal-Token` | `CorrectiveActionsReviewer` |
| `POST /properties/{bbl}/corrective-actions/runs` | the BFF, for a reviewer: token and identity | 202 `RunInfo` |
| `POST /properties/{bbl}/corrective-actions/reports/{id}/review` | the BFF, for a reviewer: token and identity | 201 `Review` |

The schemas are in `apps/api/app/schemas/corrective_actions.py`. The TypeScript types
in `packages/shared` are generated from them.

### Who can call what

- **`X-Internal-Token`** (`INTERNAL_API_TOKEN`, written by `make env`) is the BFF's.
  Only the `api` and `bff` services have it. The agents never have it, and their
  token (`X-Agents-Token`) opens none of these routes. The token is compared in
  constant time. When it is not configured, the reviewer's routes
  refuse every caller.
- **The reviewer's identity** comes in `X-Reviewer-Sub` and `X-Reviewer-Name`
  (percent-encoded UTF-8; at most 200 and 100 characters; printable). The API trusts
  these headers only together with the internal token: the BFF sets them from its
  verified session, after checking the reviewer role. The subject is stored on the
  review and on the run (`requested_by = reviewer:<subject, percent-encoded>`), and is
  never served. The display name signs the review.
- The reviewer's answers carry `Cache-Control: no-store`.

## What each answer holds

**Public**, for an anonymous visitor, a viewer or the print page:

- `report`: the newest report with an approved review, and only its **accepted**
  findings. A newer draft, awaiting review or rejected, changes nothing here.
- `notice`: one neutral sentence when nothing is approved.
- `coverage`:
  - the open violations cached now;
  - how many findings were accepted and how many rejected in review;
  - the violations left out, by reason, each with a sentence for people.
- `disclosure`: when the report was approved, the model by digest, the rubric version,
  the corpus version and the code editions cited.
- `freshness`: `current`, or `stale` with its reasons (below).

The public answer never holds:

- a reviewer's subject or comment;
- a rejected finding, a criterion or the cited section's full text;
- a run, the worker or an error;
- the judge's advice.

A test walks every key of the answer to check this.

**Reviewer**: everything in the public answer, plus:

- `working`: the newest report in any state (`awaiting_review`, `approved`,
  `rejected`). It has every finding, each with the full text of its cited section, so
  the reviewer can check the evidence offline. It also has the review, if there is
  one, and its own freshness. Each finding has `judge`: the judge's advice
  ([worker.md](worker.md), step 5), with `outcome` (`judged` or `not_judged`), the
  `concerns` (criteria codes), the reason in a code and in words when there is none,
  the judge model by digest and the judge's prompt version; null when no judge ran.
  The web shows it as one line under the finding, "Second opinion from <tag>, advice
  only: …".
- `run`: the newest run, with its status, progress (`done`, `total`), times and a
  failure code.
- `worker`: whether a worker beat within the last minute, and its state
  (`ready`, `busy` or `setup_incomplete` with a code). The UI uses it to say why it
  cannot generate.

`match_method` comes with a sentence (`match_method_text`). Model text (evidence,
corrective action) is plain text and is shown as such.

## Freshness

A report is stale when any of these holds:

| Reason | When |
|---|---|
| `new_violations` | An open violation is cached that the report does not cover, or one it saw closed has opened again |
| `violations_closed` | A violation with a finding has closed, or is no longer cached |
| `corpus_changed` | The worker's corpus version is newer than the report's |
| `rubric_changed` | The worker's rubric version (rubric and prompt hash) differs from the report's |

The worker writes its corpus and rubric versions with its status. Migration 0014 adds
`rubric_version` to `agents_worker_status` for this. With no worker status, only the
violation reasons are checked.

## Asking for a report

`POST .../runs` queues a run for the lot, with the reviewer as the requester. It
supersedes the newest report, if there is one.

| Answer | When |
|---|---|
| 202 | Queued |
| 404 `not_found` | The lot's violations were never fetched (open its profile once while online) |
| 409 `draft_pending_review` | The newest report has no review yet: decide on it first |
| 409 `conflict` | A run for the lot is queued or running, or the queue holds 5 runs |
| 422 `nothing_to_analyse` | No open violation is cached (a DOB BIS copy of an ECB violation counts once) |

The database enforces the conflicts as well (migration 0013), so a race between two
requests ends with the same 409.

## Reviewing

`POST .../reports/{id}/review` decides on the report and on each of its findings, all
at once and only once.

- **Decision:** `approved` publishes the accepted findings. `rejected` publishes
  nothing; the report stays a draft and the reviewer asks for a new one.
- **Findings:** each finding of the report gets exactly one decision. A finding
  `rejected` names the criteria it fails (R1 to R4, [rubric-v1.md](rubric-v1.md)),
  each once. A finding `accepted` names none. A comment is optional, at most 2000
  characters.
- **A rejected report** needs a rejected finding or a comment, so that it says why.
- **No edits:** a reviewer cannot change the text. If the text is wrong, reject it
  and ask for a new draft.
- **Errors:**
  - 404 if the report is not this lot's;
  - 409 `conflict` if it has been reviewed already, or a newer report exists (only
    the newest is reviewed);
  - 422 `validation_failed` if the decisions do not cover each finding exactly once.

Reviews are append-only (migration 0013).

## The BFF: roles and the reviewer

Clients call the BFF, never the API. The BFF has two roles:

- **viewer**: the demo user, and anyone signed in who is not the reviewer;
- **reviewer**: one account, created with `make reviewer`.

The role is never read from a session token. On every request the BFF looks up the
account by the token's subject; a token for an account that no longer exists, or
whose email does not match, is refused (401).

**The reviewer account.** Run this in your own terminal, not through an assistant:

    make env                                     # AUTH_SECRET, if .env lacks one
    make reviewer EMAIL=reviewer@example.com NAME="Ana Reviewer"
    docker compose up -d bff

`make reviewer` writes `REVIEWER_EMAIL`, `REVIEWER_NAME` and `REVIEWER_PASSWORD_HASH`
into `.env`. The hash is scrypt (N 2^15, r 8, p 1, a random salt), stored as
`scrypt:N:r:p:salt:hash`; the format has no `$`, so compose does not interpolate it.
The password is new and random, printed once, and stored nowhere. No other value of
`.env` is printed or changed. Running the command again replaces the account.

The reviewer exists only when all of these hold:

- `AUTH_SECRET` is strong: 32 characters or more, and not the dev default;
- the hash is valid;
- the name is set;
- the email is not the demo user's.

Otherwise nobody can sign in as reviewer, and the rest of the app works as before.
Passwords are compared in constant time. A wrong email costs as long as a wrong
password.

**Routes** (`apps/bff/src/correctiveActions.ts`). All three answer with
`Cache-Control: no-store` and `Vary: Authorization`. They are never cached or
coalesced, because the answer depends on the role.

| BFF route | Who | API route |
|---|---|---|
| `GET /api/properties/{bbl}/corrective-actions` | anyone; a reviewer gets the reviewer's answer | public, or `.../review` with the token |
| `POST /api/properties/{bbl}/corrective-actions/runs` | reviewer (anonymous 401, viewer 403) | `.../runs` with token and identity |
| `POST /api/properties/{bbl}/corrective-actions/reports/{id}/review` | reviewer (anonymous 401, viewer 403) | `.../review` with token and identity |

- The BFF sends `INTERNAL_API_TOKEN` only for a signed-in reviewer. The identity
  headers it sends with it are the account's ID and display name, percent-encoded.
  They never include the email.
- A request body over 64 KiB is refused with 413, whether or not its length is
  declared.
- The API's 404, 409 and 422 reach the client with the API's code
  (`draft_pending_review`, `conflict`, `nothing_to_analyse`, `validation_failed`).
- The BFF answers 503 when it is missing the token or the API refuses it, because a
  reviewer cannot fix either.

The tests are `apps/bff/test/*.test.ts` (`node:test` through `tsx`). They start the
BFF against a stand-in API on loopback that records each request. `pnpm test` runs
them together with the web app's vitest, as `make test-js` and CI's workspace job do.

## The web app

The property profile has a Corrective actions panel (`apps/web/src/features/correctiveActions/`).

- **Everyone** sees the approved report in the same four states as the other panels:
  loading, failed, nothing approved (the API's notice) and approved. Out of date is
  the stale state, with the server's reasons in words. A failed request never reads
  as "none".
- **The reviewer** also sees Generate draft, with the reason it is off when it is:
  a run is queued or running, the newest draft awaits review, the worker is offline,
  its setup is incomplete (its code in words) or no violation is open. Progress
  ("3 of 8 violations done") is in an `aria-live` region; the page asks again every
  5 s while a run is active. A failed run says why.
- **The review form** shows each finding with its violation record and the text of
  the cited section. The reviewer accepts or rejects each finding (rejecting names
  R1 to R4), then approves or rejects the report, and sends it all at once. The form
  checks what the API checks before sending it.
- Model text (evidence, corrective action) is shown as plain text, never as markdown
  or links. `match_method` is shown in words.
- The query key is the lot, the user and the role, and it is never stale. Signing
  out removes every corrective-actions query, so no draft is left in the tab.
- **The printed report** (`/properties/{bbl}/report`) has a Corrective actions
  section with the approved report only, also when the reviewer prints it. When a
  newer draft awaits review it says that draft is not included.
- `/dev/corrective-actions` shows every state from made-up answers. It is used for
  the screenshots.

`toPublishedState`, `toReviewerView` and the review form's checks have vitest tests.
`apps/web/e2e/correctiveActions.spec.ts` mocks the BFF by session and checks:

- a viewer gets no Generate and no draft;
- failed is not shown as none;
- no draft is left after the reviewer signs out;
- print shows only the approved report;
- axe finds nothing on the panel or the reference page.

`pnpm --filter @property/web test:e2e` runs it; it needs Playwright's browsers
(`pnpm --filter @property/web exec playwright install chromium`).

## Commands

| Command | What it does |
|---|---|
| `make review-stats` | Reports by decision; findings accepted and rejected; rejections by criterion. Each is split between first drafts and drafts asked for again after a review. Counts only |
| `make reviewer EMAIL=... NAME="..."` | Creates or replaces the reviewer account in `.env` and prints its password once (your terminal) |
| `make export-report BBL=1008370012` | Prints the lot's public answer as JSON: the evidence of an approved report, with no reviewer subject or comment. Exits 1 when nothing is approved |

Both run in the API's image on the stack's database.
