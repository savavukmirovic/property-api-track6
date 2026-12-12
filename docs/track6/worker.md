# Corrective-action reports: the flow and the worker

A reviewer (later, PR14 to PR16) or a terminal asks for a report on a lot. The request
waits in a queue in the database. The worker in the `agents` service takes it, runs the
report flow on the local models and the code corpus, and writes the report, which stays
a draft until a reviewer decides on it. This page covers the flow, the worker and the
commands. The tables and the checks they rely on are in [reports.md](reports.md).

## The flow

`apps/agents/agents/flows/due_diligence.py` is a CrewAI `Flow` with synchronous steps.

1. **load.** The lot's violations come from `GET /properties/{bbl}/violation-records`,
   with the agents' token. That route reads only the API's cache, so it works offline.
   Each source's as-of date is kept on the report.
2. **route.** Each violation's fate is settled before any model runs
   (`agents/violations.py`):

   | The violation | Goes to | Model calls |
   |---|---|---|
   | Closed | `not_analysed: closed` | none |
   | Names a section that is stored and in force | **declared**: drafter only | drafter |
   | Names a section the corpus holds but has repealed | `not_analysed: law_not_in_force` | none |
   | Names only sections outside the corpus (1968 Building Code, MDL, RCNY) | `not_analysed: law_not_in_corpus`, the detail is the family | none |
   | Names no stored section and has text | **search**: hybrid search, matcher, drafter | matcher, drafter |
   | Names no section and has no text | `not_analysed: no_text` | none |
   | Past the first 8 that need a model, in priority order | `not_analysed: cap` | none |

   A DOB BIS violation that repeats an ECB violation in the same snapshot is dropped in
   favour of the ECB one. The priority is HPD class C, ECB with a balance, HPD class B,
   DOB NOW, DOB BIS, ECB without a balance, then HPD class A, I or unknown; newest first
   within each. A lot with nothing open fails the run as `nothing_to_analyse`.
3. **analyse.** Each violation runs within its own budget (8 min) and the report's
   (60 min). A violation reached after either has run out is `not_analysed: budget`.
   - The **matcher** (`agents/crews/matcher.py`) sees the violation's text and the
     search's top 5 sections, with a snippet of each. It answers one of those keys, or
     null (`no_match`).
   - The **drafter** (`agents/crews/drafter.py`) sees the violation and the section,
     or a window of a long section around the matched snippet. It answers only
     `evidence` (a verbatim quote) and `corrective_action`.

   The code fills in the rest: the violation's reference, the section key, the page
   (counted from where the quote starts), the URL, the as-of date and the confidence.
   A declared section has confidence 1. A matched one has its search score divided by
   the best score that the vector and text steps can give together, capped at 1.
4. **assemble.** The findings and the violations left out go into a `ReportDraft`,
   which holds the invariant: inputs = findings + not analysed.
5. **judge.** When `AGENTS_JUDGE_MODEL` is set (`qwen3:14b-q4_K_M` by default; empty
   turns it off), a second, larger model reads each finding against R1 to R4
   (`agents/crews/judge.py`) and answers the criteria it may fail, as codes only. The
   chat model is unloaded first and the judge after, since the two need not fit in
   memory together. The judge has its own budget (`AGENTS_JUDGE_BUDGET`, 20 min). It
   advises only: a finding it cannot judge is kept, with `not_judged` and a code
   (`judge_unavailable`, `guardrail_failed`, `budget`), and a failed judge call never
   fails the run. The advice goes to `corrective_action_finding_judgements` and to the
   reviewer, never to the public answer.
6. **write.** The Layer-1 gate runs again over the whole report, which is written
   together with the run's end and the judge's advice, in one transaction
   (`agents/report_store.py`).

The prompts are constants in `agents/prompts.py`, and they cite R1 to R4 of
[rubric-v1.md](rubric-v1.md). The report's `rubric_version` is the rubric's version and
a hash of the matcher's and the drafter's constants; the judge's prompt has its own
version (`judge-v1+…`), stored on each judgement. The candidates reach the matcher in the task's text, not
through a tool call.

### The guardrail loop

Each model step goes through `agents/crews/guardrails.py`:

- Each attempt builds a fresh crew, with an explicit Ollama embedder. Its seed is the
  run's seed plus 7919 per retry, so a retry is never the same call.
- The answer goes through its step's checks (`agents/checks.py`). The matcher gets
  check 3, structure and required fields. The drafter gets the structure, the required
  fields, the quote (check 5) and the references (check 6). The judge gets the
  structure: a list of R1 to R4, each once.
- A refused answer is asked for again, with a short note on what was wrong (the
  refusal's code in words, never the answer). After 3 refused attempts the violation
  is `not_analysed: guardrail_failed`.
- Prose instead of JSON (CrewAI's structured output fails) is refused as
  `no_structured_output`. It counts as an attempt and does not crash the run.
- A call that fails (Ollama down, a timeout) fails the run as `model_call_failed`,
  rather than calling the violation unanswerable.

Every attempt is one row of `corrective_action_run_steps`: the violation, the step and
attempt, the model by digest, the prompt's hash, the raw answer, the verdict and the
refusal, the duration and Ollama's `eval_count` and `eval_duration`. A refused answer
goes no further than that table, which no API route serves.

## The worker

`python -m agents.worker` is the `agents` service's command. Every 5 seconds it does
the following:

1. It fails each run whose heartbeat is more than 2 minutes old, as `worker_lost`. A
   worker killed mid-run is caught by the next one to start.
2. It checks that it can work offline:
   - the API token is set (`api_token_missing`);
   - the chat and embedding models are pulled with their pinned digests (the
     preflight's codes, or `model_not_pinned`);
   - every pinned code document is loaded as corpus-load would load it
     (`corpus_incomplete`).

   Until then its status is `setup_incomplete` with that code, and runs wait in the
   queue.
3. It takes the heavy-work lock that corpus-load and deeds-ocr take too. While either
   holds it, the status is `setup_incomplete: heavy_work_running`.
4. It claims the oldest queued run (`FOR UPDATE SKIP LOCKED`, so two workers never take
   the same run) and runs the flow. A second connection, which commits at once, beats
   every 15 seconds, counts progress after each violation and writes the trace.

A run that fails ends with a code:

| Code | Cause |
|---|---|
| `worker_lost` | No heartbeat for 2 minutes |
| `nothing_to_analyse` | No open violation |
| `lot_not_fetched` | The API has never fetched the lot's violations |
| `api_token_refused`, `api_unavailable`, `api_answer_invalid` | The API's answer |
| `model_not_pinned` | The chat model has no pinned digest |
| `model_call_failed` | An Ollama call failed |
| `flow_incomplete`, `internal_error` | A bug; the log names the exception's type |

The worker's log has run IDs, lots, counts, codes and durations, but never a
violation's or a model's text. `agents_worker_status` holds its state (`ready`, `busy`
or `setup_incomplete` with a code), its model and its corpus version, for the API to
show.

**Health.** The worker touches `/var/lib/agents/worker.alive` on each turn and each
heartbeat. `python -m agents.worker --health` exits 0 if that happened within the last
minute, and is the service's health check. A worker that is waiting for setup is still
healthy: it is alive and says why it cannot work.

**Settings** (environment, `agents/settings.py`):

| Variable | Default |
|---|---|
| `AGENTS_API_URL` | `http://api:8000`; a host on this machine or of the stack only |
| `AGENTS_API_TOKEN` | none, so the worker waits (`make env` writes one) |
| `AGENTS_MAX_VIOLATIONS` | 8 |
| `AGENTS_VIOLATION_BUDGET`, `AGENTS_REPORT_BUDGET` | 480 s, 3600 s |
| `AGENTS_LLM_TIMEOUT` | 300 s per model call |
| `AGENTS_JUDGE_MODEL` | `qwen3:14b-q4_K_M`; empty turns the judge off |
| `AGENTS_JUDGE_BUDGET` | 1200 s for the judge over one report |

The service has the database login and the agents' token, and nothing else: no
internal API token and no deeds. In the dev override it runs the code on this machine,
read only. It has no reload, so run `docker compose restart agents` after a change.

## Commands

All four run in the `agents` image, beside the worker, on a stack that is up.

| Command | What it does | Exit |
|---|---|---|
| `make agents-report BBL=1008370012` | Queues a run as `cli`, waits for the worker and prints its progress. It warns when no worker has beaten lately or setup is incomplete. `ARGS="--timeout 600"` | 0 succeeded, 1 failed or refused by the queue, 2 the wait ran out (the run goes on) |
| `make fabrication-drill` | A scripted chat model on loopback that makes things up, against the real corpus and the real search. Each variant runs on a made-up lot inside a transaction that is rolled back | 0 when every variant ends as expected |
| `make eval-reports` | Checks every stored report again, from one read-only snapshot | 0 when no problem is found |
| `make eval-judge` | Asks the judge about every finding a reviewer has decided on, and compares: agreement, precision and recall of its flags against the rejections, and whether it named one of the reviewer's criteria. Writes nothing. `ARGS="--model ... --limit N"` | 0 when it ran, 1 when the judge is missing or stopped |

**The fabrication drill's variants:**

- The matcher names a section that is not a candidate, then a valid one: refused, asked
  again, and only the valid one is written.
- The matcher makes up a section three times: `guardrail_failed`.
- The drafter cites a valid section but names a made-up one in its action: refused
  (`unknown_reference`).
- The drafter answers in prose three times: no crash, `guardrail_failed`.
- The drafter adds a violation field it does not have: refused as
  `no_structured_output`. The violation's reference is the code's, so a model cannot
  point a finding at another violation. `ReportDraft` and check 2 refuse one that
  does.
- The drafter paraphrases the evidence three times: `guardrail_failed`.

For each variant the drill checks the outcome, the refusals in the trace, and that the
made-up key (`AC 28-399.9`) appears only in the trace, never in the stored report. It
prints the variant names, what was expected and what happened, never any text.

**eval-reports** checks what the database cannot:

- the evidence is still eight verbatim words of the report's own copy of the section
  (check 5);
- every section the action names is known (check 6);
- the copy still matches the corpus, so the evidence lands on the page given. A section
  whose text has changed since then is counted, not flagged: the report keeps what it
  cited;
- each input is a finding or left out, once.

## Not done yet

- The real drill on the demo building, and `eval-reports` on its report, are done in
  the verification phase. The report model, `gemma4:12b-it-qat`, was chosen there by
  `make eval-matcher` (bench part 2; see
  [evaluation.md](evaluation.md#matcher-accuracy-per-model)).
- The API's routes for asking for a report and reviewing it are in
  [review.md](review.md); the BFF and the UI come in PR15 and PR16.
