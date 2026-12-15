# Track 6: agentic layer (V2, local)

This is the implementation plan for Track 6 of the NYC Property Due Diligence
Copilot. It turns the Track 6 deck into branches, contracts and checks for this
repository. Each Track 6 branch description points back to it.

## What Track 6 adds

V1 reports what the city already knows about a lot. Track 6 adds the reading a
person does by hand. For each open violation of a BBL, it finds the NYC code
section the violation breaches in a local corpus of code PDFs. It then drafts the
corrective action with a citation: section, page, source and as-of date.

- The report is a draft until a reviewer approves it, and the decision is
  recorded. That is the design, not a temporary safeguard.
- Everything runs with the network disconnected once the models and the corpus
  are on disk.
- Accuracy is stated as numbers. OCR is scored as the character error rate
  (CER) against hand-transcribed deed pages. Retrieval is scored as recall@k on
  a golden question set.

## What the deck assumes, and what is missing here

The deck says Track 6 inherits "a running platform with Postgres and pgvector
... and somewhere to run Ollama". Tracks 3 to 5 have not delivered that in this
repository, so this track builds the missing pieces.

| Assumed | Here today | Added by |
|---|---|---|
| Postgres with pgvector | `postgis/postgis:17-3.5` on Debian bullseye, which PGDG has archived, so pgvector cannot be installed | `build/db-pgvector`: `pgvector/pgvector:0.8.7-pg17-trixie` with PostGIS from PGDG, dump and restore into a new volume |
| Somewhere to run Ollama | nothing | `feat/local-inference`: `ollama` and `ollama-pull` services |
| Someone allowed to approve | one BFF user without roles; no auth on the API | `feat/corrective-action-api`, `feat/bff-reviewer` |
| Violations readable offline | `GET /properties/{bbl}` calls Socrata once its 1-day TTL expires | `feat/violation-records-api`: a cache-only read |

## How it works

```text
reviewer clicks "Generate draft"             web -> BFF -> API
  API queues a run                           corrective_action_runs
  the agents worker claims it                FOR UPDATE SKIP LOCKED
  GET /properties/{bbl}/violation-records    cache only, X-Agents-Token
  select: open or unknown status, priority order, at most 8 that need the model
  route each violation:
    declared section in the corpus     -> deterministic match
    declared section not in the corpus -> not_analysed (law_not_in_corpus)
    no declared section                -> hybrid retrieval, top 5 -> matcher crew
  drafter crew writes evidence and corrective action for the matched section
  Layer-1 checks: guardrail with retry, then a gate before writing
  one transaction: report, input snapshot, findings, not_analysed, run done
reviewer accepts or rejects each finding     recorded append-only
viewers and the print page see approved findings only
```

## Decisions

### Packaging

- `apps/agents` is its own uv project, with its own lock, Dockerfile and image.
  One lock cannot hold both projects: `crewai==1.15.51` requires
  `pydantic<2.13` and the API requires `pydantic>=2.14.3`. The agents talk to
  the API over HTTP and to the database through the shared schema.
- All migrations stay in `apps/api`, as one Alembic history. Agents tests
  migrate a throwaway database with
  `uv run --directory apps/api alembic upgrade head`.

### Inference

- Ollama 0.40.21, reached through CrewAI's native `ollama/<tag>` provider and
  created in one factory, `agents/llm.py`. In CrewAI 1.15.51 that provider is
  an OpenAI-compatible client on Ollama's `/v1`, so it sends what the deck's
  Path B (`openai/<tag>` with `/v1`) would. [local-inference.md](local-inference.md)
  lists the settings and why.
- The context is 16384 tokens, set on the server (`OLLAMA_CONTEXT_LENGTH`) and
  in the client (`context_window_size`). On CPU the server default is 4096,
  too small for our prompts.
- Embeddings use `qwen3-embedding:0.6b` at 1024 dimensions. The HNSW index caps
  `vector` at 2000.
- The chat model is chosen by matcher accuracy in `feat/due-diligence-flow`.
  The candidates are `qwen3.5:9b-q4_K_M` (the default) and `gemma4:12b-it-qat`.
  Development uses `qwen3.5:4b-q4_K_M`. Thinking is off, the temperature is
  0.1, and each run has its own seed.
- Ollama serves one request at a time (`OLLAMA_NUM_PARALLEL=1`) and keeps at
  most two models resident: chat and embedding. The heavy services have memory
  limits.
- A CPU laptop is the tested platform. `compose.gpu.yaml` exists for a GPU
  host but is untested.

### Local only

- `ollama`, `corpus-load` and `agents` run on an `internal: true` network
  called `airgap`. The two downloaders, `ollama-pull` and `agents-setup`, run
  on an `egress` network with no database or API on it, and get no
  credentials.
- `agents/local_only.py` installs a `sys.addaudithook` guard before `crewai`
  is imported. Any connection outside the allowed hosts raises.
- Telemetry, tracing and version checks are switched off through the
  environment. Settings refuse `OPENAI_API_KEY` and model tags ending in
  `-cloud`.
- `make offline-check` reads the Track 6 logs for the guard's refusals and for
  Ollama refusing a prompt longer than the context (a 400: Ollama does not cut
  prompts for the pinned models), and checks both networks. A negative control
  proves the check can fail.

### Corpus and retrieval

- The corpus is the Housing Maintenance Code (Admin Code Title 27, Chapter 2)
  and Admin Code Title 28, Chapters 1 to 3: 375 born-digital pages. A script
  downloads them from a manifest of URLs and sha256 hashes. The PDFs are never
  committed.
- Code PDFs go through Docling with `do_ocr=False`, then a section walker.
  HybridChunker splits each section with the embedding model's tokenizer at
  512 tokens, and a chunk never crosses a section boundary.
- Deeds are downloaded by hand, because the ACRIS terms forbid automated
  download. They are OCR'd once with RapidOCR on onnxruntime, full page, and
  stored per page with a score. Each deed is linked to its BBL by
  `acris_document_id`. A re-run skips by sha256 and pipeline fingerprint.
- Retrieval combines three lists: an exact section key or its descendants,
  HNSW top 40, and full-text top 40. They are merged with reciprocal rank
  fusion (k = 60, exact matches weighted twice) and grouped by section.

### Report and review

- The model writes two things only: `SectionMatch{code_section | null}` and
  `ActionDraft{evidence, corrective_action}`. Code adds everything else: the
  violation reference, the section key handed to the drafter, page, URL,
  dates and confidence.
- The eight Layer-1 checks (below) run twice: as a CrewAI guardrail with retry,
  and as a gate before anything is written. Database constraints are the last
  line of defence:
  - foreign keys to `code_sections` and to the input snapshot;
  - CHECK constraints;
  - a trigger that refuses UPDATE and DELETE on reports, reviews and run
    steps.
- A rejected model output never reaches the report. `not_analysed.detail` uses
  a fixed vocabulary. Raw outputs and guardrail reasons go to the append-only
  `corrective_action_run_steps` table, which no route exposes. That table is
  our trace.
- The API returns two views:
  - The public view serves anonymous users, viewers and the print page. It
    carries approved findings only, with coverage and an AI disclosure.
  - The reviewer view adds the working draft, the violation behind each
    finding, the cited section text, the run and the worker state.
- A review is one atomic submission per report. Each finding is accepted or
  rejected, and a rejection names one or more rubric criteria (see
  [rubric-v1.md](rubric-v1.md)). Reviewers do not edit generated text.
- Reviewer identity rests on four pieces:
  - a BFF role checked on the server;
  - a scrypt password hash;
  - a strong `AUTH_SECRET`;
  - an internal token between BFF and API.

  The agents get a separate token that opens the violation-records route
  only.

### Running it

- `docker compose up` starts everything, Track 6 included, with no profiles.
  The API, BFF and web never depend on a Track 6 service.
- The init services are `demo-seed`, `ollama-pull`, `agents-setup` and
  `corpus-load`. They skip work already done. When offline they exit 0 and
  leave a "setup incomplete" marker, which the UI explains.
- The first `up` takes 30 to 90 minutes on a CPU laptop: images, about 7 GB of
  models, and the corpus. On a fresh clone it takes 45 to 120 minutes. Later
  starts work offline.
- On a fresh clone, `make env` writes the secrets and `demo-seed` loads Track 1
  data for the demo buildings only.
- The reviewer starts a draft from the property page. A queue in the database
  and one worker process it, with one active run per BBL and at most five
  queued.

## Evaluation

| Layer | What | Where |
|---|---|---|
| 1, deterministic | the eight checks below, as guardrails and as a gate | `apps/agents/agents/checks.py` |
| 2, components | OCR CER on hand-transcribed deed pages; retrieval recall@1/5/10 and MRR on at least 50 questions | [golden-protocols.md](golden-protocols.md) |
| 3, human | accept or reject per finding against the rubric; the approval record measures the rubric | [rubric-v1.md](rubric-v1.md) |

Layer-1 checks. Each has a test that fails when the check is broken.

1. `code_section` exists exactly in `code_sections`. There is no parent
   fallback.
2. Code assigns `violation_ref`. It is the violation being processed, and it
   exists in the input snapshot.
3. The matcher's `code_section` is one of the candidates given to that crew.
4. The drafter's section key is the one the router or the matcher produced.
5. `evidence` is a normalised verbatim substring of the cited section, at
   least eight words long. Code computes the page from where the quote sits.
6. Every section reference inside `corrective_action` canonicalises to an
   existing key, or appears verbatim in the cited section.
7. No required field is empty.
8. `result.pydantic` is not `None`.

## Branches

The branches are local and stacked, each small enough to review on its own.
They are reviewed in three waves: 1 to 7, 8 to 13, and 14 to 19. Every branch
passes `make lint` and `make test`. GitHub CI has not run on any of them,
because they are not pushed.

| # | Branch | Delivers |
|---|---|---|
| 1 | `docs/track6-plan` | this plan, the rubric, the golden-set protocols, the rule file, the guard against committing deeds |
| 1b | `fix/bind-localhost` | every port published on 127.0.0.1 by default; `PUBLISH_ADDRESS` can open the web app and the BFF to a LAN |
| 1c | `fix/dev-web-offline` | dev web container that starts offline and on a fresh clone |
| 2 | `build/db-pgvector` | pgvector image, volume migration runbook, parity checks |
| 3 | `build/agents-project` | `apps/agents` skeleton, egress guard, lint and tests wired in |
| 4 | `feat/local-inference` | Ollama services, LLM factory, smoke crew, throughput bench (Module 1) |
| 5 | `feat/violation-records-api` | cache-only violations route, `make env` |
| 6 | `feat/section-keys` | canonical section keys and the code-family classifier |
| 7 | `test/golden-sets` | retrieval golden set, OCR manifest schema, metrics (Module 4, layer 2) |
| 8 | `feat/corpus-schema` | migrations 0011 and 0012 |
| 9 | `feat/corpus-loader` | download, Docling, chunking, embedding, loading (Module 2) |
| 10 | `feat/hybrid-retrieval` | hybrid search, retrieval evaluation (Module 2) |
| 11 | `feat/deed-ocr` | batch OCR of deeds, CER evaluation (Module 2) |
| 12 | `feat/report-schema` | migration 0013, report models, the eight checks |
| 13 | `feat/due-diligence-flow` | model choice, Flow, crews, worker, fabrication drill (Modules 3 and 4) |
| 14 | `feat/corrective-action-api` | public and reviewer views, review, run queue |
| 15 | `feat/bff-reviewer` | reviewer role and routes |
| 16 | `feat/web-corrective-actions` | property-page panel, print view, every state |
| 17 | `feat/demo-seed` | Track 1 slice loads for fresh clones |
| 18 | `build/compose-up` | `make up-check`, fresh-clone test, offline drill |
| 19 | `docs/track6-handover` | evaluation numbers, evidence, handover |

## Definition of done

| Deck check | How this repository proves it | Branch |
|---|---|---|
| It runs with the network disconnected | `make offline-check`, an airgapped stack, `make offline-drill` with the host network off, then the cable pulled | 4, 13, 18, 19 |
| OCR is batched and persisted | a second `make deeds-ocr` reports `pages_ocr=0`; a second `make corpus-load` reports `converted=0 embedded=0` | 9, 11 |
| Retrieval works on numbers and meaning | a section number and a paraphrase find the same section; recall per query type | 10 |
| Every finding cites a real section | `make fabrication-drill`, the eight checks, foreign keys | 12, 13 |
| You can state the accuracy as numbers | CER, recall@k and MRR, matcher accuracy, tokens per second | 4, 7, 10, 11, 13 |
| A human approves before anything ships | public view without drafts (tests per field, end-to-end, Playwright); append-only review | 14 to 16 |
| You could do this again alone | the handover names the six steps, each tied to an artefact in this repository | 19 |

## Deviations from the deck

| The deck says | We do | Why | Branch |
|---|---|---|---|
| `OLLAMA_CONTEXT_LENGTH=32768` | 16384, on server and client | A 32k KV cache costs memory and prompt time on a CPU laptop, and our prompts are about 2.5k tokens. Both ends are set, and `make offline-check` counts prompts Ollama refused as too long. | 4 |
| Path A (LiteLLM) or Path B (`openai/` with `/v1`) | CrewAI's native `ollama/` provider, built in one factory | In CrewAI 1.15.51 it is an OpenAI-compatible client on `/v1`, so the request is Path B's, with no LiteLLM and no `OPENAI_API_KEY`. The factory checks every model, agent and crew it builds. | 4 |
| Self-hosted tracing (extension) | Tracing off; `corrective_action_run_steps` is the trace | It records every model call, attempt and guardrail verdict in our own database, with nothing to host. | 12, 13 |
| 30 hand-transcribed deed pages | Target 30, minimum 10 | Transcription is manual and slow. The CER is always reported with its page and character counts. | 11, 19 |
| A retrieval tool that returns text plus section and page | The tool exists and is tested, but by default the candidates go into the task text | Ollama tool calling has open bugs for these models, and each tool call is another CPU round trip. | 10, 13 |
| What the deed says about who is responsible | Deeds are OCR'd, persisted, measured and linked to the BBL by `acris_document_id`, but not used in the report | Extracting the responsible party needs its own golden set. It is the next step. | 11 |
| "The NYC code PDFs" | Housing Maintenance Code, and Admin Code Title 28, Chapters 1 to 3; not the Building Code (Chapter 33 included) or the MDL | HPD violations cite the first and DOB NOW violations the second. Citations of the 1968 Building Code, the current Building Code or the MDL are reported as not in the corpus. | 9 |
| Done when (Module 1): network disconnected | First an `internal: true` network, then a scripted window with the host network off, then the cable pulled | Each level can be repeated. The cable pull is the final proof. | 4, 18, 19 |
| `force_full_page_ocr=True` | The full-page OCR option of the pinned Docling 2.158, with RapidOCR on onnxruntime | The option name follows the pinned Docling release. | 11 |
| LLM-as-judge (extension) | A second, larger model (`qwen3:14b-q4_K_M`) gives each finding advisory R1–R4 codes, shown to the reviewer only. It never approves, edits or blocks a report | The reviewer stays the gate. Against the reviewers it agreed on 11 of 24 findings, with precision 0.20 on rejections: advice, not a verdict. | `feat/llm-judge` |
| Vision escalation for OCR (extension) | Pages RapidOCR scored below 0.95 are read again by the chat model, which is also a vision model. The reading is taken only if the two agree, and both readings are kept | On the synthetic document `gemma4:12b-it-qat` read best of three candidates (CER 0.001 against RapidOCR's 0.033) and needs no download. Real deeds are not measured. | `feat/ocr-vision-escalation` |
| Hierarchical delegation (extension) | Measured against the Flow in `make eval-hierarchical`; production stays on the Flow | No more accurate on 10 cases, four to five times slower, and the manager, not code, would decide what runs past the guardrails. | `test/hierarchical-eval` |
| A shared GPU host (extension) | `deploy/gpu-host` and `compose.remote-ollama.yaml`: a token, TLS from the host's own CA, the inference API only | Run on a CPU with both sides on one machine; untested on a GPU. | `build/shared-gpu-host` |
| Build the golden set from real deeds before writing agent code | The retrieval golden set lands before any agent code. The OCR set lands before the OCR branch. | Deeds are downloaded and transcribed by hand, in parallel with the code. | 7, 11 |
| `findings[{ violation_id, … }]`, and Layer 1 checks that every `violation_id` exists in the input | Each finding names its violation by source and id (`violation_ref`) | A violation id is unique only within its source (DOB BIS, DOB NOW, ECB, HPD). Layer-1 check 2 checks the pair against the input snapshot. | 12, 13 |
| `review_status: draft \| approved` | Kept. A reviewer can also reject a whole report: it stays `draft`, its review records `rejected`, and nothing from it is published | A rejected draft must not look like one still waiting for review, and its reject reasons feed `make review-stats`. | 12, 14 |

## Manual steps

These cannot be automated, and they are what a fresh clone lacks.

- Save the deeds from ACRIS by hand. [golden-protocols.md](golden-protocols.md)
  says how.
- Transcribe the OCR ground truth.
- Review the retrieval golden set.
- Create the reviewer account with `make reviewer`, and approve the first
  report.

## Out of scope

- A cost dashboard. The deck's other extensions, LLM-as-judge, vision escalation
  for OCR, hierarchical delegation and a shared GPU host, were added after the core
  (see "Deviations from the deck", and [handover.md](handover.md#extensions)).
- The responsible party from deeds.
- The 1968 Building Code, Building Code Chapter 33 and the Multiple Dwelling
  Law in the corpus.
- A separate database role for the agents. The worker connects as the database
  owner, so the append-only trigger guards against mistakes, not against a
  compromised worker.
- Cancelling a running draft, and more than one worker.
- Editing generated text during review, and regeneration that reads the reject
  reasons.
- V1 search without network (NYC Geosearch is external).
