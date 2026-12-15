# Corrective-action reports: tables and checks

A report is a draft until a reviewer approves it. This page describes what is stored
and which rules hold it. Migration 0013 (`apps/api/migrations/versions/0013_corrective_action_tables.py`)
holds the rules in the database, so they bind the API, the worker and a terminal alike.
How a report is made, by the flow and the worker, is in [worker.md](worker.md).
How it is served, asked for and reviewed is in [review.md](review.md).

## Tables

| Table | What it holds | Written by |
|---|---|---|
| `corrective_action_runs` | The queue: `queued → running → succeeded \| failed`, with progress, heartbeat and seed | API (queue), worker (the rest), `make agents-report` |
| `agents_worker_status` | Each worker's state (`ready`, `busy`, `setup_incomplete` with a reason code) and heartbeat | worker |
| `corrective_action_reports` | One per succeeded run: model by digest, rubric version, seed, sources' as-of dates, corpus version | worker |
| `corrective_action_inputs` | The report's own snapshot of each violation it was given, and its outcome | worker |
| `corrective_action_findings` | One per input whose outcome is a finding, with its own copy of what it cites | worker |
| `corrective_action_run_steps` | The run's trace: model, prompt hash, raw output, verdict, reason. Never served | worker |
| `corrective_action_reviews`, `corrective_action_finding_reviews` | One review per report, with a decision on each of its findings | API |
| `corrective_action_finding_judgements` | The judge's advice on each finding: R1 to R4 codes, or not judged with a fixed reason ([worker.md](worker.md), step 5). Reviewer-only | worker |

There is no key to a Track 1 table. A violation's ID is unique only within its source,
and a refetch replaces Track 1's rows, so a report keeps its own snapshot. The queue's
trigger reads `bbl_fetches` but holds no key to it.

## Rules the database holds

- **The queue.** At most one queued or running run per lot, and at most 5 queued runs.
  A run is asked for only for a lot whose violations were fetched once (a violation key
  in `bbl_fetches` with a success). A run starts queued and moves forward only; a
  running run keeps its seed; an ended run never changes. A run succeeds only together
  with its report. A failure is a code (`worker_lost`), never free text.
- **The report.** Inputs = findings + not analysed: every input is one or the other, and
  every input whose outcome is a finding has one (a deferred check, at commit). A reason
  for leaving a violation out is one of `closed`, `cap`, `budget`, `law_not_in_corpus`,
  `law_not_in_force`, `no_match`, `no_text`, `guardrail_failed` or
  `source_never_fetched`, and its detail is a code, never model text.
- **A finding** cites a section stored in `code_sections` under exactly that key: no
  parent, no made-up key. It keeps its own copy of the title, text, edition, page, URL
  and as-of date. Its evidence is at least eight words found in that text. A declared
  section has confidence 1. While a finding cites a section, neither the section nor its
  document can be deleted ([corpus.md](corpus.md)).
- **A review** decides on every finding of its report, at once (a deferred check). A
  rejected finding names one or more of R1 to R4 ([rubric-v1.md](rubric-v1.md)), each
  once; an accepted one names none. A second review of the same report is refused.
- **The judge's advice** is one row per finding, of the same report. A judged finding
  names none or some of R1 to R4, each once; a finding not judged names none and gives
  one of `judge_unavailable`, `guardrail_failed` or `budget`. It is advice: it never
  changes a finding, and a review is never read from it.
- **Append-only.** Reports, inputs, findings, judgements, run steps and reviews refuse
  UPDATE and DELETE. The trigger guards against mistakes, not against a database superuser.

## The Layer-1 checks

`apps/agents/agents/checks.py` holds eight checks. The flow runs them as a guardrail on
each model answer, with retries. The report store runs them again on the whole report
before it writes (`gate`). Each refusal is a code, which the trace records:

| # | Check | Refusal |
|---|---|---|
| 1 | The section is stored under exactly its key, and is in force | `section_not_in_corpus`, `section_not_in_force` |
| 2 | The finding is for the violation being worked on, in the snapshot | `wrong_violation` |
| 3 | The matcher chose one of its candidates | `not_a_candidate` |
| 4 | The drafter's section is the one it was given | `wrong_section` |
| 5 | The evidence is eight words of the cited text, verbatim after NFKC, one kind of dash and quote, and collapsed whitespace. The section's own words are kept, and the page is where they start | `evidence_too_short`, `evidence_not_verbatim`, `wrong_page` |
| 6 | Every section the corrective action names is in the corpus, or the cited section names it | `unknown_reference` |
| 7 | No required field is empty | `empty_field` |
| 8 | The crew gave a structured answer | `no_structured_output` |

The gate also refuses a finding whose citation no longer matches the stored section
(`citation_changed`).
