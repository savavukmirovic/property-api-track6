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
  Only the `api` service has it here; the BFF gets it in its own branch. The agents
  never have it, and their token (`X-Agents-Token`) opens none of these routes. The
  token is compared in constant time. When it is not configured, the reviewer's routes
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
- a run, the worker or an error.

A test walks every key of the answer to check this.

**Reviewer**: everything in the public answer, plus:

- `working`: the newest report in any state (`awaiting_review`, `approved`,
  `rejected`). It has every finding, each with the full text of its cited section, so
  the reviewer can check the evidence offline. It also has the review, if there is
  one, and its own freshness.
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

## Commands

| Command | What it does |
|---|---|
| `make review-stats` | Reports by decision; findings accepted and rejected; rejections by criterion. Each is split between first drafts and drafts asked for again after a review. Counts only |
| `make export-report BBL=1008370012` | Prints the lot's public answer as JSON: the evidence of an approved report, with no reviewer subject or comment. Exits 1 when nothing is approved |

Both run in the API's image on the stack's database.
