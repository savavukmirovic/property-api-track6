# Track 6 handover

Track 6 adds a local agentic layer to the NYC Property Due Diligence Copilot. For a BBL's
open violations it finds the NYC code section each one breaches and drafts a corrective
action with a citation. A reviewer approves each finding before anyone else sees it.
It runs on CrewAI, Ollama, pgvector and Docling, with the network disconnected.

This page is the entry point. [plan.md](plan.md) is the design; this page says what was
built, what is proven, what is still to measure, and what is left for you to decide.

## Status

All the code is written, on 21 local stacked branches below this one. Each one passes `make lint` and
`make test`, and the Stop hook was run by hand on each. What needs the models, the
loaded corpus or a real network cut was measured in the verification phase, and the
numbers are in [evaluation.md](evaluation.md). What is still open is marked **pending**
below.

The deck's four extensions were added afterwards, on five more stacked branches; see
[Extensions](#extensions).

## Where things are documented

| Document | Covers | Commands |
|---|---|---|
| [plan.md](plan.md) | design, decisions, deviations, branches | |
| [db-migration.md](db-migration.md) | the move to the pgvector image and a new volume | `make db-migrate-volume`, `make db-parity` |
| [local-inference.md](local-inference.md) | Ollama, models, the egress guard, offline checks | `make models-pull`, `make agents-smoke`, `make agents-bench`, `make offline-check`, `make offline-drill`, `make up-offline` |
| [corpus.md](corpus.md) | the code corpus and the deeds | `make corpus-setup`, `make corpus-load`, `make corpus-verify`, `make corpus-repin`, `make corpus-search`, `make deeds-ocr` |
| [golden-protocols.md](golden-protocols.md), [evaluation.md](evaluation.md) | golden sets, metrics, results | `make eval-retrieval`, `make eval-ocr`, `make eval-matcher`, `make eval-judge`, `make eval-ocr-vision`, `make eval-hierarchical` |
| [reports.md](reports.md) | report tables and the eight checks | |
| [worker.md](worker.md) | the flow, the crews, the worker | `make agents-report`, `make fabrication-drill`, `make eval-reports` |
| [rubric-v1.md](rubric-v1.md), [review.md](review.md) | the rubric, the API's and BFF's routes, the web panel | `make reviewer`, `make review-stats`, `make export-report` |
| [demo-seed.md](demo-seed.md) | Track 1 data for the demo lots on a fresh clone | `make demo-seed` |
| [compose-up.md](compose-up.md) | the whole stack, the fresh-clone test | `make up-check`, `make fresh-clone-test` |
| [demo-script.md](demo-script.md) | the walk-through, the cable pull | |
| [evidence/](evidence/README.md) | transcripts, the exported report, screenshots | |

## Definition of done

| Deck check | Proof in this repository | Status |
|---|---|---|
| It runs with the network disconnected | `make offline-check` with its negative control; the `airgap` network and the egress guard; `make offline-drill` with the host network off | Done: `offline-check` passes with its control; two drill windows passed, the second on `gemma4:12b-it-qat` ([evidence](evidence/offline-20261212T001902Z.log)); `make up-check OFFLINE=1` passed ([evidence](evidence/up-check-offline.log)). |
| OCR is batched and persisted | A second `make deeds-ocr` reports `pages_ocr=0`; a second `make corpus-load` reports `converted=0 embedded=0` | The corpus part was shown in `feat/corpus-loader` ([corpus.md](corpus.md)). The deed path was shown on a synthetic test document: the second run reports `pages_ocr=0` ([evidence](evidence/ocr-synthetic-20261212T104926Z.log)). Real deeds go through the same command once saved in `data/deeds`. |
| Retrieval works on numbers and meaning | A section number and a paraphrase find the same section; recall per query kind, also without the exact step | Done. Numbers in [evaluation.md](evaluation.md#results): R@5 0.51 over 55 queries; a number the parser reads is found at rank 1, the others hardly at all. The weak link of the track. |
| Every finding cites a real section | The eight Layer-1 checks, as guardrail and as gate; foreign keys; `make fabrication-drill`; `make eval-reports` | Done: `make fabrication-drill` 6 of 6 against the real corpus; `make eval-reports` 0 problems over three stored reports, the last one written by `gemma4:12b-it-qat` and approved. |
| You can state the accuracy as numbers | CER, recall@1/5/10 and MRR, matcher accuracy, tokens per second | Done for recall@k and MRR, matcher accuracy and tokens per second ([evaluation.md](evaluation.md)). CER 0.033 over 10 pages of a synthetic test document, not a deed ([evaluation.md](evaluation.md#a-synthetic-test-document)); the CER on real deeds needs saved and transcribed deeds. |
| A human approves before anything ships | Public view without drafts (tests per field), append-only review, the reviewer role in the BFF, the web panel | Done and tested. Playwright passed, 14 of 14 on desktop and phone, axe clean ([evidence](evidence/playwright-corrective-actions.log), [screenshots](evidence/screenshots/)). The curl transcript in `property-api-e2e` passed, 22 requests: anonymous 401, viewer 403, both forged tokens 401, the API without the internal token 401; the reviewer 409 while a draft waits, 422 for an incomplete review, 201, 409 for a second review, 202, 409; neither the public nor the viewer's answer holds a reviewer field or the reviewer's email ([evidence](evidence/e2e-curl.log)). |
| You could do this again alone | The six steps below, each tied to an artefact | Written. |
| `docker compose up` starts everything | `make up-check`, online and with `OFFLINE=1` | Done: both passed ([online](evidence/up-check-online.log), [offline](evidence/up-check-offline.log)). |
| A fresh clone works | `make fresh-clone-test`: profile of the demo building, corpus loaded, worker ready | Done: a clean clone built with `--pull --no-cache`, first `up` in 46 min (models pulled, corpus loaded on the CPU), the demo building's profile 200, 1116 code sections, the worker ready ([evidence](evidence/fresh-clone-20261212T011741Z.log)). |

## The six steps

The method, each step tied to what it left in the repository.

1. **Plan before code.** [plan.md](plan.md) holds the decisions, the deviations from
   the deck and the definition of done. [rubric-v1.md](rubric-v1.md) and
   [golden-protocols.md](golden-protocols.md) were written before the code they
   measure. Each branch's first commit carries its description, with what it adds
   beyond the plan:

       git log --reverse --format=%B <previous branch>..<branch>

2. **Let the machine check what it can.** These run without a person:
   - `make lint` and `make test`, on every branch;
   - the eight Layer-1 checks in `apps/agents/agents/checks.py`;
   - the database's foreign keys, CHECK constraints and append-only triggers;
   - `make offline-check`, `make eval-reports` and `make ci-local`.

   Each branch description lists the rules it broke on purpose, and the test that
   failed for each.

3. **Cross-check with different tools.** No result rests on one tool:
   - the model's answer goes through the guardrail, then the gate before writing,
     then the database constraints;
   - retrieval is scored against a golden set that a leakage test and a pinned
     sha256 protect;
   - the web is tested by vitest, Playwright with axe, and curl against the BFF;
   - a separate security-review agent read the branches that touch auth, the network
     and the database.

4. **Bound the worst case.** When something goes wrong, it stays small:
   - the agents sit on an `internal: true` network, behind an audit-hook guard;
   - a report takes at most 8 violations, within budgets of 8 minutes per violation
     and 60 per report;
   - the model gets 3 attempts, and the queue holds 5;
   - reports, reviews and run steps are append-only;
   - the offline-drill timer brings the network back within 15 minutes;
   - the old database volume and its copy stay until you remove them.

   `make fabrication-drill` shows a lying model ending in `guardrail_failed`, not in a
   report.

5. **Put a person where judgment is needed.** A reviewer accepts or rejects each finding
   against R1 to R4 and never edits model text. You choose the deeds and transcribe them
   blind. You review the golden set and its paraphrases, and you decide the open
   questions below. `make review-stats` turns the decisions into counts by criterion.

6. **Do not merge what you cannot explain.** Each branch can be read in about ten
   minutes; branches 4, 9 and 13 take 45 to 60. After a review fix you get a
   `git range-diff` for every branch it touches.

## Extensions

The deck lists four extensions for a longer run. They were added after the core, each
on its own branch and pull request, stacked in this order: merge them in this order.

| Extension | Branch, PR | What it does | Proven by | Not proven |
|---|---|---|---|---|
| LLM-as-judge | `feat/llm-judge`, #4 (migration 0015) | After a report is assembled, a second model, `qwen3:14b-q4_K_M`, gives each finding the rubric criteria it doubts (R1–R4), or none. The reviewer sees it as a "Second opinion"; viewers and the print page never do. It never approves, edits or blocks a report: a finding it cannot judge is recorded `not_judged` with a fixed reason. On by default; `AGENTS_JUDGE_MODEL=` turns it off | `make eval-judge` on the 24 reviewed findings: agreement 0.46, precision 0.20 and recall 0.75 on rejections. Report 22 with the judge: 34.6 minutes against 16.0 without; `make eval-reports` 0 problems ([evaluation.md](evaluation.md#judge-agreement-with-the-reviewers)) | That its advice helps a reviewer: it flags far more than the reviewers rejected. Why a judge call took 170 s in the report against 47 s in the eval |
| OCR vision escalation | `feat/ocr-vision-escalation`, #5 (migration 0016) | A deed page RapidOCR scored below 0.95 is read again by `gemma4:12b-it-qat`. The reading is taken only where the two agree; both are kept in `corpus_page_readings`. On by default; `AGENTS_VISION_MODEL=` turns it off | `make eval-ocr-vision` on the synthetic document: CER 0.001 against RapidOCR's 0.033; `glm-ocr` read worse than RapidOCR. `make eval-ocr-synthetic` with it on: one page read again, CER 0.032, the second run reads nothing ([evaluation.md](evaluation.md#ocr-escalation-vision-models-against-rapidocr)) | Real deeds. RapidOCR's score hardly picks out the worst page of the synthetic document, so the threshold is a cost choice, not a measured one |
| Hierarchical delegation | `test/hierarchical-eval`, #6 | `make eval-hierarchical`: a CrewAI manager delegating to the matcher and the drafter, against the production Flow, on the same cases and checks. Evals only; a test keeps it out of production | 10 cases: section right 4 against 3, 155 s against 656 s a case, 2.0 against 3.5 calls. Production stays on the Flow ([evaluation.md](evaluation.md#hierarchical-delegation-against-the-flow)) | More than 10 cases, another manager model, a GPU |
| A shared GPU host | `build/shared-gpu-host`, #7 | `deploy/gpu-host`: Ollama on a GPU behind a gateway with a token, TLS from its own CA, and the inference API only. `compose.remote-ollama.yaml` points a stack at it through a proxy named `ollama` | Simulated on a CPU, both sides on one machine: 401 without the token, 403 off the inference paths, another CA refused, preflight, M1 smoke and `make offline-check` through the proxy ([evaluation.md](evaluation.md#shared-gpu-host-simulated-on-a-cpu)). The run found and closed a hole: the gateway served the inference paths without the token | A GPU, two stacks at once, a real LAN. The proxy has a route out: "no route out" then rests on the LAN or the firewall |
| Docs | `docs/track6-extensions`, #8 | This section, the plan's deviations, the README's sizes, the fresh clone with the extensions on | `make fresh-clone-test` of this branch, the judge and the escalation on: built with `--pull --no-cache`, about 18 GB of models downloaded, first `up` in 59 minutes, the worker ready ([evidence](evidence/fresh-clone-20261213T000558Z.log)). Then `make up-check OFFLINE=1` on the same project: passed ([evidence](evidence/up-check-offline-fresh-20261213T010930Z.log)). Both ran in the throwaway project `property-api-fresh`, so the main stack's database never saw migration 0016 before the merge | A report generated in the fresh clone |

A cost dashboard, the deck's last extension, stays out of scope.

### Fixes after the extensions

Side findings fixed since, each on its own branch, stacked on #8 in this order.

| Fix | Branch, PR | What changed | Proven by |
|---|---|---|---|
| Ollama's runner killed in long runs | `fix/ollama-prompt-cache`, #9 | `LLAMA_ARG_CACHE_RAM=0` on `ollama` and on the GPU host: the runner keeps no past prompts in RAM. llama.cpp's default, up to 8 GiB on top of the model, took gemma4's runner past the 16 GiB cap; such a call failed the whole run | A throwaway Ollama with the stack's cap: without the setting gemma4's runner grew 1.03 GiB each long prompt; set to 0, gemma4's held 8.45 GiB and the judge 11.49 GiB. Calls that alternate two prompts are slower, 137 s against 98 s ([evaluation.md](evaluation.md#the-runners-prompt-cache)) |
| The guardrail's deadline on another clock | `fix/guarded-clock`, #10 | `guarded()` compared the flow's deadlines, set on `job.clock`, with `time.monotonic()`. It now takes the flow's clock, through the matcher, the drafter and the judge. In production both were `time.monotonic`; a run given another clock had a violation read as refused (`guardrail_failed`) when no model was asked | Four tests with a clock far from `time.monotonic()`, failing before the fix: `tests/test_guardrails.py`, the flow's and the judge's |

## Branches

The stack is linear. Each branch reads against the one before it. The review
worktree must never run `docker compose`, because it would use the main stack's volumes.

    git worktree add --detach ../property-api-review <branch>
    cd ../property-api-review && codex review --base <previous branch>

| # | Branch | Previous | Commits |
|---|---|---|---|
| 1 | `docs/track6-plan` | `main` | 4 |
| 1b | `fix/bind-localhost` | `docs/track6-plan` | 4 |
| 1c | `fix/dev-web-offline` | `fix/bind-localhost` | 2 |
| 2 | `build/db-pgvector` | `fix/dev-web-offline` | 3 |
| 3 | `build/agents-project` | `build/db-pgvector` | 1 |
| 4 | `feat/local-inference` | `build/agents-project` | 4 |
| 5 | `feat/violation-records-api` | `feat/local-inference` | 2 |
| 6 | `feat/section-keys` | `feat/violation-records-api` | 1 |
| 7 | `test/golden-sets` | `feat/section-keys` | 1 |
| 8 | `feat/corpus-schema` | `test/golden-sets` | 1 |
| 9 | `feat/corpus-loader` | `feat/corpus-schema` | 5 |
| 10 | `feat/hybrid-retrieval` | `feat/corpus-loader` | 2 |
| 11 | `feat/deed-ocr` | `feat/hybrid-retrieval` | 2 |
| 12 | `feat/report-schema` | `feat/deed-ocr` | 2 |
| 13 | `feat/due-diligence-flow` | `feat/report-schema` | 2 |
| 14 | `feat/corrective-action-api` | `feat/due-diligence-flow` | 3 |
| 15 | `feat/bff-reviewer` | `feat/corrective-action-api` | 2 |
| 16 | `feat/web-corrective-actions` | `feat/bff-reviewer` | 1 |
| 17 | `feat/demo-seed` | `feat/web-corrective-actions` | 1 |
| 18 | `build/compose-up` | `feat/demo-seed` | 1 |
| 13b | `feat/matcher-eval` | `build/compose-up` | 1 |
| 19 | `docs/track6-handover` | `feat/matcher-eval` | this branch |

`feat/matcher-eval` belongs logically to PR13: the plan makes the model choice its first
step. It needs the production matcher, which PR13 adds, so it was written last, on top
of the stack, rather than restacking nine branches. It touches nothing from PR14 to
PR18.

## Deviations from the deck

The table in [plan.md](plan.md#deviations-from-the-deck), repeated here so this page
stands on its own.

| The deck says | We do | Why | Branch |
|---|---|---|---|
| `OLLAMA_CONTEXT_LENGTH=32768` | 16384, on server and client | A 32k KV cache costs memory and prompt time on a CPU laptop, and our prompts are about 2.5k tokens. `make offline-check` counts prompts Ollama refused as too long. | 4 |
| Path A (LiteLLM) or Path B (`openai/` with `/v1`) | CrewAI's native `ollama/` provider, built in one factory | In CrewAI 1.15.51 it is an OpenAI-compatible client on `/v1`, so the request is Path B's, with no LiteLLM and no `OPENAI_API_KEY`. | 4 |
| Self-hosted tracing | Tracing off; `corrective_action_run_steps` is the trace | Every model call, attempt and guardrail verdict is in our own database, with nothing to host. | 12, 13 |
| 30 hand-transcribed deed pages | Target 30, minimum 10 | Transcription is manual. The CER is always given with its page and character counts. | 11, 19 |
| A retrieval tool for the agents | The tool exists and is tested; by default the candidates go into the task text | Ollama tool calling has open bugs for these models, and each call is another CPU round trip. | 10, 13 |
| What the deed says about who is responsible | Deeds are OCR'd, stored, measured and linked to the BBL, but not used in the report | The responsible party needs its own golden set. | 11 |
| "The NYC code PDFs" | Housing Maintenance Code, and Admin Code Title 28, Chapters 1 to 3 | HPD violations cite the first and DOB NOW violations the second. Other codes are reported as not in the corpus. | 9 |
| Done when (Module 1): network disconnected | An `internal: true` network, then a scripted window with the network off; pulling the cable is a walk-through in [demo-script.md](demo-script.md) | Each level can be repeated. | 4, 18, 19 |
| `force_full_page_ocr=True` | The full-page OCR option of the pinned Docling 2.158, RapidOCR on onnxruntime | The option name follows the pinned release. | 11 |
| Golden set from real deeds before agent code | The retrieval set lands before any agent code; the OCR set before the OCR branch | Deeds are saved and transcribed by hand, in parallel with the code. | 7, 11 |
| `findings[{ violation_id, … }]` | Each finding names its violation by source and id (`violation_ref`) | A violation id is unique only within its source. | 12, 13 |
| `review_status: draft \| approved` | Kept; a whole report can also be rejected: it stays `draft` and its review records `rejected` | A rejected draft must not look like one still waiting. | 12, 14 |

## Additions beyond the plan, for you to confirm

Each branch description lists these in full. In short:

- **PR8, corpus tables:** surrogate keys, `page_count`, `as_of`, `embed_model`,
  `loaded_at`, the section's document and kind, chunk order; constraints on deed rows,
  URLs, the zero vector, page breaks and identifier shapes.
- **PR9, corpus loader:** extra modules (manifest, repin, walker, chunks, store, locks)
  and `make corpus-setup`. `setup.json` is incomplete whenever the pinned file is
  missing, even when an old file stays (see "Open decisions").
- **PR12, report tables:** a run can go from queued to failed; the reason
  `law_not_in_force`; stricter checks 1, 3, 5 and 6; the gate refuses a changed citation
  and a wrong page; an advisory lock on admission; TRUNCATE left to an operator.
- **PR13, flow:** a repealed declared section is `law_not_in_force`; the drafter sees a
  6000-character window of a long section; retries carry a fixed note; more failure and
  setup codes.
- **PR14, API:** migration 0014 (`rubric_version` on the worker status); the reviewer's
  identity in two headers trusted only with the internal token; contract details
  (`code_editions`, `notice`, texts for reasons and match methods); only the newest
  report can be reviewed.
- **PR15, BFF:** `app.ts` split from `server.ts`; empty variables count as unset; the
  API receives the account ID, never the email; `pnpm test` in CI.

## Side findings, reported and not fixed

These lie outside Track 6. Each needs its own change.

| Finding | Where it showed |
|---|---|
| `make test-data` fails before any Track 6 change, in `test_acris_codes_label_deed_and_mortgage_parties`: under SQLAlchemy 2.1 `Result.tuples()` returns the result itself | `build/db-pgvector` |
| With the database down, `GET /properties/{bbl}` answers 500, not 503: `get_property_profile` catches `SQLAlchemyError` only, and asyncpg raises `OSError` | `apps/api/app/services/property.py` |
| ECB writes a lot as "00019" in older rows and "0019" in newer ones. The API asks only for the five-digit form, so it finds the others through the BIN alone | `test/golden-sets` |
| `ingest_pluto --limit` records `source_as_of`, so a partial load reads as complete | `feat/demo-seed` ([demo-seed.md](demo-seed.md)) |
| `PropertyProfileView` (232 lines) and `PropertyReportView` (239) are over the 200-line limit; Track 6 added one line to each | `feat/web-corrective-actions` |
| The profile page logs a hydration error in development: its coverage caveat puts a `<p>` and a `<ul>` inside `Callout variant="caveat"`, which renders its children inside a `<p>`. The markup is invalid HTML and dates from Track 2 | `PropertyProfileView.tsx` and `packages/ui` `Callout`; seen while taking the screenshots |
| The Playwright test "profile panels say failed when the BFF is down" fails on `main`, on desktop and phone: `getByText(/could not load/i)` matches both the panel's status pill and its alert text, a strict-mode violation. The rest of `pnpm --filter @property/web test:e2e` passes | `apps/web/e2e/search.spec.ts`; seen while testing `feat/web-corrective-actions` |
| `.claude/hooks/refuse.sh` has its check commented out, so it blocks nothing | plan, finding 11 |
| Docling reads ten places of the Housing Maintenance Code out of order, mid-line | `feat/corpus-loader` ([corpus.md](corpus.md)) |
| Four golden queries expect sections the current code has repealed (vt-11, vt-17, vt-21, nv-06). HPD still cites them | `feat/hybrid-retrieval` ([evaluation.md](evaluation.md)) |
| `agents` and `corpus-load` connect as the database superuser. The append-only trigger stops mistakes, not a compromised worker. And `db` is on `default` too, so that 5432 can be published on loopback, and `default` has a route out: code running in `agents` or `corpus-load` (a parser bug hit by a crafted deed PDF, a compromised dependency) could have Postgres send data out with `COPY … TO PROGRAM`, past the airgap. The fix is a database role without superuser rights for both | plan, out of scope; the final security review |
| `api` is on both networks: a caller on `airgap` can make it fetch one chosen lot from Socrata (`?refresh=1`), a very narrow channel out | the final security review |
| Re-running `make reviewer` leaves the reviewer's open sessions valid until they expire (refresh tokens: 7 days). Rotating `AUTH_SECRET` ends every session | the final security review |
| The dev BFF falls back to the public default `AUTH_SECRET` when it is empty, so viewer tokens can be forged. No reviewer exists without a strong secret, and production refuses the default | the final security review |
| A pull whose digest does not match the pin leaves the model on the volume; preflight refuses it, but it is not deleted | the final security review |

## Open decisions

1. **The report model.** Run `make eval-matcher` and choose between
   `qwen3.5:9b-q4_K_M` and `gemma4:12b-it-qat`. [evaluation.md](evaluation.md) proposes
   a rule. The choice changes `models.json` and `.env.example`.
   *Decided 2026-12-12: `gemma4:12b-it-qat`. On the 22 cases it named a wrong section 3
   times against 6, and was right on all 12 whose candidates held the answer. It takes
   about a third longer per call and 16 GB for Ollama, so Ollama's cap went from 12 to
   16 GB and the README asks for 24 GB of memory
   ([evaluation.md](evaluation.md#matcher-accuracy-per-model)).*
2. **Regeneration.** A rejected report is generated again from scratch, with a new seed.
   If that gives the same text, the next step is a regeneration that reads the reject
   reasons.
   *Decided 2026-12-11: kept as it is. Two reports of the demo lot, generated with
   different seeds over the same eight violations, had the same corrective action in
   four of eight findings and the same evidence in all eight (a verbatim quote of the
   same section is expected to repeat). A regeneration that reads the reject reasons is
   a next step, outside this track.*
3. **The paraphrases in the golden set.** You review them before the recall numbers are
   final ([golden-protocols.md](golden-protocols.md)).
   *Decided 2026-12-11: all 18 reviewed and kept as they are. The set is unchanged.*
4. **`setup.json`.** The plan marks a document incomplete only when no old file exists.
   The code marks it incomplete whenever the pinned file is missing. Either way the
   corpus in the database stays in use.
   *Decided 2026-12-11: the code's rule stays, as [corpus.md](corpus.md) describes it.*
5. **The additions beyond the plan**, listed above: keep, change or drop.
   *Decided 2026-12-11: all kept.*

## Verification

The verification phase ran on 2026-12-11 and 12, in this order:

1. Pull the models and load the corpus. Done.
2. `make agents-bench`, `make eval-matcher`, the model choice. Done (decision 1).
3. `make eval-retrieval`: done. `make eval-ocr-synthetic`: done, on a synthetic test
   document. **Pending:** `make deeds-ocr` and `make eval-ocr` on real deeds, once they
   are saved and at least 10 pages transcribed.
4. `make agents-report BBL=1008370012`, `make fabrication-drill`, `make eval-reports` on
   the real stack. Done.
5. The curl transcript in `property-api-e2e`, Playwright, the screenshots. Done.
6. `make up-check` online and with `OFFLINE=1`, the second offline-drill window,
   `make fresh-clone-test`. Done.
7. The security review of branches 1b, 2, 4, 5, 14, 15 and 18. Done: one fix
   (`feat/bff-reviewer`), the rest in "Side findings".
8. As reviewer: generate and approve the demo building's report. Done.

Each result is in [evaluation.md](evaluation.md) and [evidence/](evidence/README.md).
