# Track 6 evaluation

What Track 6 measures, how to run each measurement, and the numbers. Each section
names the commands and the module that defines the method. A number is filled in once
it has been measured on this stack; until then the section says it is pending.

## Retrieval: recall@k and MRR

### Method

The search (`apps/agents/agents/retrieval.py`) runs three steps and fuses them by
section:

| Step | What it finds |
|---|---|
| exact | The corpus keys the key parser (`agents/sections.py`) reads in the query, each with its descendants. "28-301.1", "§28-301.1" and "AD. CODE SEC. 28-301.1" all name AC 28-301.1. |
| vector | The 40 chunks nearest the query's embedding (cosine, HNSW). The query carries Qwen3-Embedding's instruction prefix; chunks carry none. |
| text | The 40 chunks with the best `ts_rank_cd` for any of the query's words: an OR of its lexemes, in the `english` configuration. |

Each step ranks sections by their best chunk. Reciprocal rank fusion (k = 60) adds
`weight / (60 + rank)` per step, with the exact step weighted 2. A section the query
names therefore scores as much as one that both other steps rank first. Only sections in
force are found: those with chunks. A section that only a superseded edition still holds
stays searchable until that edition is pruned ([corpus.md](corpus.md)).

The search refuses to run unless the corpus was embedded by the pinned embedding model
(`agents/models.json`). A query embedded by another model would be compared with vectors
from a different space.

### The golden set and what is scored

The set is `apps/agents/evals/golden/retrieval.jsonl`, with 58 queries (see
[golden-protocols.md](golden-protocols.md)):

| Kind | Queries | What it tests |
|---|---|---|
| `violation_text` | 24 | A real violation's text, its citation removed. |
| `paraphrase` | 18 | The same violations, reworded. |
| `number_variant` | 16 | One section number, in the forms violations and people write. |

A hit is an expected section or one of its descendants (`evals/metrics.py`). For each
kind, recall@1, @5 and @10 and the MRR are computed over the top 10.

Before scoring, every expected key is looked up in `code_sections`. The set is never
edited. Instead, one rule leaves out what the corpus cannot return, and the eval prints
each case:

- **missing**: neither the key nor a descendant is in `code_sections`;
- **not in force**: it is there, but neither it nor a descendant has chunks (a repealed
  section).

A query keeps the expected keys that remain. A query with none left is not scored, and
the eval names it.

On the corpus of the verification run, every expected key exists. Two are repealed in
the current Housing Maintenance Code, so these three queries are not scored:

| Key | Queries |
|---|---|
| AC 27-2046.1 | vt-11, vt-21, nv-06 |
| AC 27-2046.2 | vt-21 |

(An earlier count, on the PR9 corpus, also left out AC 27-2018 and vt-17. That section
has chunks in the corpus loaded now, so vt-17 is scored.)

HPD violations still cite these sections. The due-diligence flow (PR13) must treat a
declared section that is not in force as a case of its own, not as a match.

Each number variant runs a second time with the exact step left out (`exact=False`).
That run shows what the vector and text steps find from a number alone. The eval also
counts the variants whose form the key parser does not read: for those, the exact step
adds nothing. In the current set there are seven:

- "27 2005";
- "28 - 302.1";
- "AC28-117.1";
- "HMC section 2029";
- "Title 27, section 2031";
- "Section 309.4 of Title 28";
- "28.207.2.2".

### Running it

With the stack up and the corpus loaded:

    make eval-retrieval
    make corpus-search Q="AD. CODE SEC. 28-301.1"

`eval-retrieval` prints a table per kind, then `eval-json:` lines. Each line is one JSON
object: one per excluded key, one per query (ID, kind, rank, rank without the exact
step, parsed or not) and one per kind. The output names query IDs and never prints a
query's text.

`corpus-search` prints the top sections, each with:

- its title and pages;
- the steps that found it, with its rank in each;
- its best passage.

### Results

Measured 2026-12-12 on the loaded corpus (corpus version 1, 1,116 sections).

| Run | Queries | R@1 | R@5 | R@10 | MRR |
|---|---|---|---|---|---|
| violation_text | 22 | 0.182 | 0.545 | 0.591 | 0.328 |
| paraphrase | 18 | 0.222 | 0.389 | 0.444 | 0.275 |
| number_variant | 15 | 0.533 | 0.600 | 0.600 | 0.567 |
| number_variant, no exact step | 15 | 0.000 | 0.067 | 0.133 | 0.042 |
| all | 55 | 0.291 | 0.509 | 0.545 | 0.376 |

What the numbers say:

- **This is the weak link of Track 6.** For a violation's own text the right section is in
  the top five about half the time (R@5 0.545). The matcher sees only those five, so in the
  matcher eval 10 of 22 cases could not be right whatever the model did.
- **Numbers.** Every form the key parser reads is found at rank 1: the 8 parsed variants
  of 15 make R@1 0.533. The other 7 (listed above) are found by the vector and text steps
  almost never (R@10 0.133 without the exact step). A number is found by the parser or
  not at all.
- **Paraphrases** are found less often than the violation texts they reword.
- What would raise them, not done: more parser forms (the seven above), a reranker over
  the top 40, or the section titles in the text step. The seven forms are in the test
  set, so teaching the parser exactly those would tune on the test; new variants would
  be needed to measure it honestly.

## Matcher: accuracy per model

This is bench part 2, the measurement the report model is chosen by (D6). Part 1, in
[local-inference.md](local-inference.md), measures speed and parse rate.

### Method

The cases are the golden set's 24 `violation_text` queries: real violations that declare
their section, with the citation removed, so the right answer is known. The retrieval
eval's rule leaves out the expected keys the corpus cannot return, and a case left with
none is not scored. On the corpus of the verification run that leaves 22 cases (vt-11
and vt-21 are out).

Each case is searched once, as the flow searches: `Retriever.search` on the matcher's
violation text, top `matcher.CANDIDATES`. Every model then answers on the same
candidates. The matcher is the production one (`agents.crews.matcher.match`), with the
same prompt, guardrails and retries, and a fixed seed. Each answer is one of:

- **right**: an expected key or one of its descendants;
- **wrong**: another candidate;
- **none**: the model said that no candidate fits;
- **refused**: every attempt was refused (no structured answer, or not a candidate);
- **failed**: a call to the model failed: Ollama answered with an error, or its runner
  died. The case counts against the model and the eval goes on.

A case whose candidates hold no expected key cannot be right. Accuracy is therefore
given twice: over all cases, and over the cases whose candidates hold an expected key.
The first number includes the search's misses; the second is the matcher's alone.

Seconds are per case, with every attempt included. Each model is unloaded before the
next one is loaded, and the load average is recorded before and after each model.

### Running it

With the stack up, the corpus loaded, the candidate models pulled and the worker idle:

    make eval-matcher ARGS="--models qwen3.5:9b-q4_K_M gemma4:12b-it-qat"

It took 35 minutes for `qwen3.5:9b-q4_K_M` and 45 for `gemma4:12b-it-qat` on this
laptop's CPU, at Ollama's own thread count. Ollama needs `OLLAMA_MEM_LIMIT=16g` for
gemma4 (see the results). It runs under
`systemd-inhibit`, as the bench does, and nothing else should run at the same time.

As soon as a model has answered every case, the eval prints its `eval-json:` lines: one
per case (ID, outcome, candidate present or not, attempts, seconds) and one for the model.
So a later model that fails does not lose the earlier one's results. The table of every
model prints at the end. It never prints a violation's text.

### Results

Measured 2026-12-11 on 22 cases, both models on the same candidates, one fixed seed.

| Model | Cases | Candidate present | Right | Wrong | None | Refused | Failed | Accuracy | Accuracy when present | Seconds (median, max) |
|---|---|---|---|---|---|---|---|---|---|---|
| `qwen3.5:9b-q4_K_M` | 22 | 12 | 11 | 6 | 5 | 0 | 0 | 0.50 | 0.92 | 92, 104 |
| `gemma4:12b-it-qat` | 22 | 12 | 12 | 3 | 7 | 0 | 0 | 0.55 | 1.00 | 122, 173 |

- Both models answered every case on the first attempt: no refusal, no retry.
- In 10 cases the search did not put an expected section among the five candidates, so
  no model could be right. There the honest answer is "none": gemma4 gave it 7 times,
  qwen3.5:9b 5 times. The search, not the model, bounds the accuracy (see the retrieval
  results).
- The two models agree on 19 cases. gemma4 is right where qwen3.5:9b named another
  candidate (vt-03), and answered "none" where qwen3.5:9b named a wrong section (vt-02,
  vt-14).
- 22 cases are few: the difference is three cases.

Memory: the first run, with Ollama capped at 12 GB, lost gemma4 on its sixth case. Its
runner reached 12.5 GB and the kernel killed it (cgroup OOM). The run above had Ollama at
16 GB. qwen3.5:9b finished both runs under 12 GB.

**Decision (2026-12-12): `gemma4:12b-it-qat` writes the reports.** A wrong section
becomes a finding the reviewer has to reject, and gemma4 named one half as often. The
cost is a third more time per call and 16 GB for Ollama, so `OLLAMA_MEM_LIMIT` defaults
to 16g and the README asks for 24 GB of memory. On a machine with 16 GB, run
`qwen3.5:9b-q4_K_M` with Ollama at 12 GB (`.env.example`).

The rule proposed before the run (higher accuracy when present; within two cases, the
faster model) would have picked qwen3.5:9b: the models are one case apart there. The
choice weighed wrong answers instead, which the rule did not count.

## Hierarchical delegation against the Flow

Whether a CrewAI manager that delegates to the matcher and the drafter does the work
better, or cheaper, than the production Flow, where code routes the violation from one
to the other. A measurement only: the hierarchical crew lives in `apps/agents/evals/`,
and a test fails if a flow, a crew or the worker imports its factory.

### Method

`make eval-hierarchical ARGS="--limit N"` (`apps/agents/evals/hierarchical.py`) runs
both on the matcher eval's golden cases, each searched once and given the same
candidates, on the chat model with one seed:

- **Flow:** the production matcher, then the production drafter on the section it chose,
  each with its guardrail and retries, as the worker runs them;
- **Hierarchical:** `llm.experimental_hierarchical_crew`, one task "match, then draft"
  with a structured answer; a manager (`gemma4:12b-it-qat`, at most 8 turns) delegates to
  the matcher and drafter agents as production builds them. Its answer is held to the
  same Layer-1 checks (structured, a candidate, in the corpus, the evidence verbatim,
  every section named known). No retry: a refusal is the outcome.

Per approach: the section accuracy, the findings that pass the checks, the model calls
per case (CrewAI's LLM call events, manager and coworkers alike), seconds per case, and
each refusal or error by its code or class.

### Results

Measured 2026-12-12 on the tested machine, CPU only, the first 10 cases, not the 20 of
the plan: on a CPU the 10 took 2 h 17 min
([evidence](evidence/eval-hierarchical-20261212T213028Z.log)). Both ran with a limit of
900 s a model call instead of production's 300 s: in a first run with 300 s
([evidence](evidence/eval-hierarchical-20261212T211754Z.log)) the manager's second call
timed out on the first case, so the comparison would have measured only that.

| | Flow (production) | Hierarchical |
|---|---|---|
| Section right | 4 / 10 | 3 / 10 |
| Findings passing the checks | 3 of 5 drafted | 3 of 3 drafted |
| Model calls per case | 2.0 | 3.5 |
| Median seconds per case | 155 | 656 |
| Runs that failed on an Ollama error | 1 (vt-05) | 3 (vt-01, vt-05, vt-09) |
| Other outcomes | `none` 4, `evidence_not_verbatim` 2 | `none` 4 |

- **The Ollama errors are memory, not the approach's logic.** Each was gemma4's runner
  killed by the `ollama` container's 16 GB cap (`oom_kill 4` in its cgroup, the runner
  `signal: killed`, then a 500 `unexpected EOF`). Each new long prompt added to the
  runner's prompt cache until it passed the cap; the cache is now off
  ([the runner's prompt cache](#the-runners-prompt-cache)). The
  hierarchical crew's prompts are longer (the manager's carries the coworkers and the
  delegation tools), which fits three kills against one, but this run does not prove it.
- **On the 7 cases both finished** (vt-02, 03, 04, 06, 07, 08, 10), the section was right
  for the same 3 (vt-03, vt-07, vt-08) and both answered "none applies" on the same 4
  (an honest answer where the search did not put the expected section among the
  candidates, as in 10 of the matcher eval's 22 cases). The hierarchical crew wrote a
  finding that passed the checks on all 3; the Flow on 2. On vt-07 the Flow's drafter
  quoted the section inexactly three times, while the delegated drafter quoted it
  exactly. On these 7 the median was 664 s a case against 129 s.
- **The decision: production stays on the Flow.** On these cases the hierarchical crew is
  no more accurate. It takes four to five times as long and more model calls, and it hit
  the memory cap more often. In the Flow, code decides what runs, in what order and when
  to stop, so each step has its guardrail, its retries, its recorded run step and its
  share of the budget. In the crew the manager decides, so those can only be applied to
  the whole answer. One case of better quoting (vt-07) does not outweigh that. A drafter
  that quotes better is a change to the drafter, and the Flow can take it.
- **What it does not show:** 10 cases, one seed, one model, so a difference of one case is
  noise. The Flow retries a refused step and the hierarchical crew does not, which favors
  the Flow on refusals, though here it lost two findings to them and the crew none. The
  accuracy is over the first 10 cases only; the matcher's over all 22 is in its
  [results](#matcher-accuracy-per-model). It does not test another
  manager model, nor a GPU, where the time difference would shrink but not the calls.

## OCR: character error rate on deeds

### Method

`make deeds-ocr` OCRs each deed saved in `data/deeds` ([corpus.md](corpus.md#deeds-make-deeds-ocr)):
- Docling full-page OCR, with RapidOCR on onnxruntime and PP-OCRv6 small;
- every page rendered at 216 dpi (Docling's scale of 3);
- one OCR text and score per page, kept in `corpus_pages`.

`make eval-ocr` (`apps/agents/evals/ocr.py`) compares each transcribed page with its
OCR text, as [golden-protocols.md](golden-protocols.md) defines it:
- NFKC, case folded, whitespace collapsed;
- `[?]` and `[HW]` match at no cost;
- CER sums edits and reference characters over pages; it is never a mean of page CERs.

A deed is scored only when its row has the sha256 the OCR manifest pins: a transcription
belongs to the file it was typed from. Below 10 pages, the figures are marked pending.

The eval prints numbers only:
- per deed and overall: pages, reference characters, `[?]` and `[HW]` markers, CER and
  CER with handwriting noise;
- per deed, the lowest image resolution of its scored pages, from the OCR manifest;
- the same as `eval-json:` lines.

It never prints a page's text.

### Running it

With the stack up, the deeds saved and recorded in the OCR manifest, and pages
transcribed:

    make deeds-ocr
    make eval-ocr

### A synthetic test document

`make eval-ocr-synthetic` (`scripts/ocr-synthetic.sh`) runs the same path, the same
commands and the same scoring, on a document of invented, deed-like text that
`apps/agents/evals/synthetic_ocr.py` writes. It is not a deed: every page carries the
banner "SYNTHETIC TEST DOCUMENT - NOT A RECORDED INSTRUMENT", and no party, lot or
number in it is real. It runs in a throwaway database and touches neither `data/` nor
the committed OCR manifest.

- 10 image-only pages with no text layer: a cover page, deed clauses, a metes-and-bounds
  description, a rent roll, a signature page, an acknowledgment, a transfer form and an
  affidavit.
- Typed in one sans-serif font, then rotated (0.2° to 1.4°), blurred, speckled and
  JPEG-compressed, at 300, 200 or 150 ppi.
- Seven scribbles where signatures and initials go, marked `[HW]` in the transcription
  as the protocol asks. The transcription is exact by construction: it is the text
  that was typed.

Measured 2026-12-12 on the tested machine
([evidence](evidence/ocr-synthetic-20261212T104926Z.log)):

| Document | Pages | Reference characters | `[?]` | `[HW]` | Lowest ppi | CER | CER with handwriting noise |
|---|---|---|---|---|---|---|---|
| synthetic, `FT_0000000000001` | 10 | 7,541 | 0 | 7 | 150 | 0.033 | 0.034 |

- **Batched and persisted.** The first run read 10 pages in 30 s (OCR score mean 0.981,
  lowest 0.946). The second run reported `skipped=1 ocr=0 pages_ocr=0`: nothing was read
  again.
- **What it shows:** Docling's full-page OCR, the page text and score kept in
  `corpus_pages`, the skip by sha256 and fingerprint, and `make eval-ocr`'s scoring all
  work end to end; 248 edits over 7,541 characters.
- **What it does not show:** how OCR reads a real ACRIS deed. Real scans carry several
  typefaces, typewriter text, stamps, handwriting over print and worse skew. Expect
  real deeds to score worse than this document.

### Results on real deeds

The table is filled from `make eval-ocr` once at least 10 pages of real deeds are
transcribed.

| Deed | Pages | Reference characters | `[?]` | `[HW]` | Lowest ppi | CER | CER with handwriting noise |
|---|---|---|---|---|---|---|---|
| overall | | | | | | | |

## OCR escalation: vision models against RapidOCR

Which local vision model, if any, reads a page better than RapidOCR, and below which OCR
score the escalation ([corpus.md](corpus.md)) should ask it.

### Method

`make eval-ocr-vision ARGS="--models TAG ..."` (`apps/agents/evals/ocr_vision.py`) writes
the synthetic test document [above](#a-synthetic-test-document), reads it with RapidOCR
through the deed OCR path, then has each candidate read every page image exactly as the
escalation would: 200 dpi, at most 1600 px, grey, through `agents.llm.read_page_image`,
temperature 0 and a fixed seed. Each reading is scored against the exact transcription
with the CER `make eval-ocr` reports, edits summed over pages. For each distinct OCR
score it then gives the document's CER when every page RapidOCR scored below it is read
by the model instead. The candidates run one at a time, each unloaded after. It never
reads a deed.

The candidates, pinned in `agents/models.json`:

- `gemma4:12b-it-qat`, the chat model, already on disk;
- `glm-ocr:latest` (2.7 GB), a model made for OCR;
- `qwen3-vl:4b-instruct` (3.3 GB), a small general vision model.

The rule set before the run: take the model with the lowest CER, and only if it reads
the pages below the threshold better than RapidOCR; if none does, the escalation stays
off.

### Results

Measured 2026-12-12 on the tested machine, CPU only, 16 threads
([evidence](evidence/eval-ocr-vision-20261212T193051Z.log)); 93 minutes for the three
candidates.

| Engine | CER over 10 pages | Edits / 7,541 characters | Seconds per page | Pages without a reading |
|---|---|---|---|---|
| RapidOCR (baseline) | 0.033 | 248 | 3 | 0 |
| `glm-ocr:latest` | 0.063 | 472 | 185 | 0 |
| `qwen3-vl:4b-instruct` | 0.001 | 6 | 216 | 0 |
| **`gemma4:12b-it-qat`** | **0.001** | **5** | **150** | 0 |

Per page, RapidOCR's score against its CER and the two best models:

| Page | ppi | OCR score | RapidOCR | `qwen3-vl:4b` | `gemma4:12b` |
|---|---|---|---|---|---|
| 7 | 300 | 0.946 | 0.015 | 0.000 | 0.000 |
| 10 | 300 | 0.966 | 0.003 | 0.000 | 0.000 |
| 9 | 150 | 0.983 | 0.071 | 0.000 | 0.000 |
| 5 | 150 | 0.984 | 0.027 | 0.001 | 0.000 |
| 6 | 150 | 0.987 | 0.213 | 0.007 | 0.009 |
| 1 | 300 | 0.988 | 0.038 | 0.001 | 0.000 |
| 8 | 200 | 0.988 | 0.010 | 0.000 | 0.000 |
| 4 | 200 | 0.989 | 0.010 | 0.000 | 0.000 |
| 2 | 300 | 0.990 | 0.001 | 0.000 | 0.000 |
| 3 | 200 | 0.991 | 0.004 | 0.000 | 0.000 |

The document's CER with `gemma4:12b-it-qat` reading the pages scored below a threshold:

| Threshold | Pages read again | Document CER | Model time on a CPU |
|---|---|---|---|
| off | 0 | 0.033 | 0 |
| **0.95** (default) | 1 | 0.032 | about 2 min |
| 0.985 | 4 | 0.023 | about 9 min |
| 0.988 | 6 | 0.006 | about 15 min |
| 0.99 | 8 | 0.001 | about 20 min |
| every page | 10 | 0.001 | about 25 min |

- **The model: `gemma4:12b-it-qat`.** It has the lowest CER, it is the fastest of the
  three, and as the chat model it costs no download. It reads every page below every
  threshold at least as well as RapidOCR, so by the rule the escalation is on by default
  (`AGENTS_VISION_MODEL=gemma4:12b-it-qat`). `qwen3-vl:4b-instruct` reads almost as
  well, and is the choice where the chat model is not a vision model.
- **`glm-ocr` reads worse than RapidOCR** (0.063 against 0.033), and worse on 8 of 10
  pages. It is pinned only so the comparison can be run again.
- **The threshold: 0.95.** On this document RapidOCR's score hardly finds the pages it
  misread: its worst page by far, page 6 (CER 0.213), scored 0.987, above four
  cleaner pages. Below 0.95 only page 7 is read again, and the CER barely moves. Most
  of the gain needs 0.988 or more, which here means reading more than half the pages
  again, at about 2.5 minutes a page on a CPU, every time a deed is OCR'd. 0.95 keeps
  the escalation to the pages RapidOCR itself doubts; real scans are expected to score
  lower than this clean document, so it will read more of their pages.
  `AGENTS_OCR_ESCALATE_BELOW=0.99` buys the lower CER here where the time is
  acceptable, on a GPU host for one ([local-inference.md](local-inference.md)).
- **End to end, with the default.** `make eval-ocr-synthetic` with the escalation on
  ([evidence](evidence/ocr-synthetic-20261212T210614Z.log)): `asked=1 vision=1
  refused=0 failed=0`, the document's CER 0.032 (242 edits), the figure above; the deed
  took 171 s instead of 30 s. The second run read nothing again (`pages_ocr=0`,
  `asked=0`).
- **The agreement check** ([corpus.md](corpus.md)) is not part of this measurement,
  which scores each reading against the transcription, not the two against each other.
  With both readings of every page within a CER of 0.22 of the transcription, none
  should come near its limit of 0.5; the escalation's own summary line counts the
  readings it refused.
- **What it does not show:** how the models read real ACRIS deeds, whose typewriter
  text, stamps and handwriting this typed document does not have, or whether a lower
  score marks a worse page there. Run the same command on transcribed deed pages before
  changing the threshold for them. A vision model can also produce fluent text that is
  not on the page; the agreement check and keeping both readings in
  `corpus_page_readings` are the guard against that, not this measurement.

## Throughput: bench part 1

What one chat call costs on this machine. [local-inference.md](local-inference.md#checks)
describes the method: the same made-up prompt of about 2,500 tokens for each model and
thread count, with the production options.

    make agents-bench ARGS="--models qwen3.5:4b-q4_K_M qwen3.5:9b-q4_K_M gemma4:12b-it-qat"

### Results

Measured 2026-12-11 on an Intel Core Ultra 7 265H (16 cores: 6 performance, 8
efficient, 2 low-power), 30 GB, on mains power, nothing else running. Three calls per
row after a warm-up; prompts of 2,336 to 2,364 tokens. "Answer valid" counts answers
that name one of the prompt's candidates, or none.

| Model | Threads | Seconds per call (median) | Prompt tokens/s | Output tokens/s | Parsed | Answer valid |
|---|---|---|---|---|---|---|
| `qwen3.5:4b-q4_K_M` | Ollama's choice | 92.1 | 26.0 | 8.4 | 3/3 | 0/3 |
| | 6 | 49.6 | 48.6 | 12.3 | 3/3 | 0/3 |
| | 8 | 50.6 | 47.5 | 12.1 | 3/3 | 0/3 |
| | 14 | 36.5 | 66.8 | 12.3 | 3/3 | 0/3 |
| `qwen3.5:9b-q4_K_M` | Ollama's choice | 166.2 | 14.3 | 5.1 | 3/3 | 3/3 |
| | 6 | 86.7 | 27.7 | 7.0 | 3/3 | 3/3 |
| | 8 | 89.9 | 26.7 | 7.1 | 3/3 | 3/3 |
| | 14 | 65.6 | 36.9 | 6.9 | 3/3 | 3/3 |
| `gemma4:12b-it-qat` | Ollama's choice | 222.8 | 10.9 | 3.0 | 3/3 | 0/3 |
| | 6 | 119.1 | 20.6 | 4.7 | 3/3 | 1/3 |
| | 8 | 121.3 | 20.2 | 4.3 | 3/3 | 2/3 |
| | 14 | 114.0 | 21.5 | 4.3 | 3/3 | 3/3 |

- **Threads.** 14 threads is the fastest for every model: two to three times Ollama's
  own choice, mostly in prompt processing. The stack still runs at Ollama's choice,
  because the worker's calls go through `/v1/chat/completions`, which takes no
  `num_thread`, and Ollama has no server-wide setting for it. Two ways to change that,
  neither done: a derived model whose Modelfile sets `PARAMETER num_thread 14` (a new tag
  and digest to pin), or llama.cpp's `LLAMA_ARG_THREADS` on the `ollama` service (not
  verified for Ollama's runner).
- **The 4b model** parsed every time, but named a section that was not a candidate in
  every call. The guardrails refuse such an answer, so it is a development model only.
- On this one prompt gemma4's answers were less often valid than in the matcher eval,
  where it never needed a retry.

## Judge: agreement with the reviewers

The judge ([worker.md](worker.md), step 5) is a second model, `qwen3:14b-q4_K_M`, that
advises the reviewer on each finding with rubric codes (R1 to R4). `make eval-judge`
(`apps/agents/evals/judge.py`) measures that advice against the decisions reviewers
have already stored:

    make eval-judge                     # every reviewed finding
    make eval-judge ARGS="--limit 2"    # a quick check

### Method

- It reads every reviewed finding, its stored text and the snapshot of its violation,
  in one read-only transaction, and closes it before the first model call.
- It asks the judge about each finding with the production prompt, model settings and
  guardrail (`agents/crews/judge.py`), with one fixed seed. The chat model is unloaded
  first and the judge after, as in a run.
- A finding is **flagged** when the judge names any criterion, and **rejected** when the
  reviewer did. The eval reports:
  - agreement (both flag, or neither);
  - precision and recall of the judge's flags for the reviewer's rejections;
  - how often a finding both reject shares a criterion.
- It prints IDs and codes only, never finding or violation text.

### Results

Measured 2026-12-12 on the tested machine (16 CPUs, no GPU), over the 24 findings
reviewed in reports 1, 2 and 15 ([evidence](evidence/eval-judge-20261212T182042Z.log)):

| Measure | Value |
|---|---|
| Findings answered by the judge | 24 of 24 (none `not_judged`) |
| Both flag / judge only / reviewer only / neither | 3 / 12 / 1 / 8 |
| Agreement | 0.458 (11 of 24) |
| Precision of a flag for a rejection | 0.200 (3 of 15) |
| Recall of the rejections | 0.750 (3 of 4) |
| Same criterion, when both reject | 2 of 3 |
| Time | 18 min 38 s for 24 findings, about 47 s each, model load included |

What the numbers say:

- **The judge flags far more than the reviewer rejects:** 15 of 24 findings against 4.
  Most of its flags name R2 (11) or R3 (11); R4 5 times, R1 once. R2's mechanical part
  (eight words, verbatim) is already enforced by code, so the judge's R2 flags are about
  whether the quote supports the finding. The reviewer did not see it that way.
- **"No concerns" is the useful signal.** Of the 9 findings it raised nothing about, the
  reviewer accepted 8. Of the 15 it flagged, the reviewer accepted 12.
- **It caught 3 of the 4 rejections**, 2 of them on the reviewer's own criterion.

The web shows the advice as one line per finding, and says it is advice. It never
changes a finding, and the reviewer decides alone. At this precision, a flag means
"look again", not "reject".

These numbers have limits:

- n is 24, with 4 rejections, all decided by one reviewer;
- the reviews were stored before the judge existed;
- tuning the judge's prompt against these same 24 findings would fit it to them. A new
  prompt (`JUDGE_VERSION`) needs new reviews to be measured.

## Reports: time and citations

A report on the demo building (BBL 1008370012), generated by the worker with the chosen
model:

    make agents-report BBL=1008370012
    make fabrication-drill
    make eval-reports

### Results

Report 15, generated 2026-12-12 from the UI with `gemma4:12b-it-qat` at Ollama's own
thread count, and approved by the reviewer.

| Measure | Value |
|---|---|
| Violations in, findings out, not analysed (by reason) | 307 in, 144 of them open; 8 findings; 299 not analysed: closed 163, cap 86, no text 27, law not in corpus 19, law not in force 4 |
| Minutes for the report; minutes per violation that needed the model | 16.0; 2.0 (8 violations, each one drafter call) |
| Seconds per drafter call (median, maximum) | 125, 153 |
| Model attempts per violation (median, maximum) | 1, 1: no refusal |
| Review | 6 findings accepted, 2 rejected (R4) |
| `make fabrication-drill`: variants as expected | 6 of 6 |
| `make eval-reports`: problems | 0, over the three reports stored (24 findings) |

All eight findings are HPD violations that declare their section (`declared`). The cap
of eight is filled by class C and B HPD violations before any violation that needs the
matcher, so this report did not exercise it; the matcher eval above measures it.

The report is in [evidence/report-1008370012.json](evidence/report-1008370012.json).

### With the judge

Report 22, generated 2026-12-12 with `make agents-report BBL=1008370012`, the judge on
(`qwen3:14b-q4_K_M`), on the same machine
([evidence](evidence/agents-report-judge-20261212T183955Z.log)). It waits for the
reviewer.

| Measure | Value |
|---|---|
| Violations in, findings out, not analysed | as report 15: 8 findings, 299 not analysed |
| Minutes for the report | 34.6, against 16.0 for report 15 without the judge |
| Seconds per drafter call (median, maximum) | 100, 148 |
| Seconds per judge call (median, range) | 170, 95 to 181; each answer 10 to 21 tokens |
| Judge advice | 8 of 8 judged: 4 with no concerns, 3 flag R2 and R3, 1 flags R2, R3 and R4 |
| `make eval-reports`: problems | 0, over the four reports stored (32 findings) |

- **The judge doubles the time of a report on this CPU:** about 19.5 of the 34.6
  minutes. Its answers are a few tokens, so the time goes to reading the prompt.
- **In the eval, the same judge took 47 s per finding.** The cause of the gap is not
  established. One candidate is memory: the eval started on a freshly started Ollama,
  while in the run the judge loaded right after the drafter, under the same 16 GB cap.
- **To keep reports fast on a CPU, turn the judge off** with `AGENTS_JUDGE_MODEL=` in
  `.env`.

## Shared GPU host, simulated on a CPU

The project had no GPU, so the shared GPU host ([local-inference.md](local-inference.md#a-shared-gpu-host))
was run with both sides on one machine:

- **The host:** project `property-api-gpuhost` (`deploy/gpu-host/compose.yaml` and
  `compose.cpu.yaml`), on the CPU, reading the stack's models read-only. Its gateway
  listened on the Docker bridge address (172.17.0.1) instead of a LAN address. The
  token was random, for this run only.
- **The stack:** `compose.remote-ollama.yaml` on top, its `ollama` the proxy.

Run 2026-12-12 ([evidence](evidence/gpu-host-cpu-20261212T235755Z.log)); after it the
stack went back to its own Ollama, and only the host project's volume was deleted.

| Check | Result |
|---|---|
| No token, or a wrong one, on `/api/version` and `/v1/chat/completions` | 401 |
| The token, `/api/version` | 200 |
| The token, `/api/pull`, `/api/delete`, `/api/create` | 403 |
| A client trusting another CA | refused (curl exit 60) |
| The stack's proxy trusting another CA | 502, `x509: certificate signed by unknown authority` |
| `python -m agents.preflight` through the proxy | ready, both digests as pinned |
| `make agents-smoke` (M1) through the proxy | ok in 72 s; the host's Ollama served it and holds both models |
| `make offline-check` | passed: no guard refusal, the airgap has no route out |
| The proxy's own route out | reaches 1.1.1.1:443, as documented |

- **A hole this run found and closed.** In the first version of the gateway's Caddyfile
  the token check came first as written. Caddy, though, runs a site's directives in its
  own order, where `handle` comes before `respond`. The inference paths, in a `handle`
  block, were served without the token: `/api/version` answered 200 with none. Only the
  other paths were refused, 401 instead of 403. The checks now sit in one `route`,
  which runs as written. A test holds that order, and the table above is the result.
  The earlier test compared positions in the file's text, so it passed while the hole
  was open.
- **A second fix.** With `OLLAMA_REMOTE_CA` naming a file that did not exist, Docker
  mounted an empty directory in its place and the proxy exited with a TLS error. The
  overlay now mounts the CA with `create_host_path: false`, so `up` stops and names
  the missing file.
- **What it does not show:** a GPU (`gpus: all` never ran), two stacks sharing the host
  at once, a real LAN between them, or the time a GPU would save. The proxy's route out
  is the documented risk: the "no route out" claim then rests on the LAN or this
  machine's firewall.

## The runner's prompt cache

Why gemma4's runner was killed in long runs, and the setting that stops it:
`LLAMA_ARG_CACHE_RAM=0` on `ollama` ([compose.yaml](../../compose.yaml)) and on the GPU
host.

### Method

The kernel log of 2026-12-12 holds the four kills of `make eval-hierarchical`. Each time
the cgroup was the `ollama` container's and the process `llama-server`, Ollama's runner,
with 15.0 to 15.8 GiB of anonymous memory. Ollama 0.40.21 starts the runner with no
`--cache-ram`, so llama.cpp's default holds: up to 8192 MiB of past prompts kept in RAM,
on top of the model.

A throwaway Ollama measured it: the stack's image, environment and 16 GiB cap, the
stack's models mounted read-only, the embedder loaded first. A script sent distinct
prompts of synthetic text (about 5,500 tokens of seeded common words; no deed, no row of
the database) and read after each the runner's anonymous memory (`RssAnon`), which the
kernel cannot take back, and the cgroup's `oom_kill`. In its second mode it alternates two
system prompts of about 1,200 words, as the matcher and the drafter alternate, and times
each call. CPU only, 16 CPUs. The script is not in the repository; its log is
([evidence](evidence/oom-cache-20261213T185633Z.log)).

### Results

| Model | `LLAMA_ARG_CACHE_RAM` | Runner after the first prompt | After the last | Prompts |
|---|---|---|---|---|
| gemma4:12b-it-qat | unset (8192 MiB) | 8.64 GiB | 13.76 GiB, 1.03 GiB more each prompt | 6 |
| gemma4:12b-it-qat | 2048 | 8.64 GiB | 9.68 GiB from the second on | 5 |
| qwen3:14b-q4_K_M (the judge) | 2048 | 11.49 GiB | 13.18 GiB from the third on | 5 |
| qwen3:14b-q4_K_M | 0 | 11.49 GiB | 11.49 GiB | 3 |
| gemma4:12b-it-qat, timed | 0 | 8.45 GiB | 8.45 GiB | 6 |

The embedder's runner holds 2.40 GiB while it is loaded. No run was killed: in the
unset run the embedder had been unloaded (its 30 minutes of keep-alive) by the fourth
prompt. With it loaded, the sixth prompt's 13.76 GiB makes 16.16 GiB, over the cap.

- **The cause** is the cache: without the setting the runner grows by each new long
  prompt, up to 8 GiB more, and the cap is 16 GiB. The measured run stopped at six
  prompts, before a kill; the kills of 2026-12-12 are at the size this growth reaches.
- **2048 MiB is not enough for the judge.** qwen3:14b's runner and the embedder hold
  15.58 GiB, 0.4 GiB under the cap; the plan asked for 1.5 GiB. 1024 MiB was not
  measured: by the size of one entry (0.84 GiB) it makes about 14.7 GiB, still under that
  margin.
- **0 is chosen.** The runner keeps its size: gemma4 8.45 GiB and qwen3:14b 11.49 GiB,
  13.9 GiB with the embedder, 2.1 GiB under the cap. `memory.peak` reached 16.00 GiB in
  that run: the page cache of the model files, which the kernel takes back; `oom_kill`
  stayed 0.
- **The cost.** Alternating two prompts, calls 3 to 6 took 97 to 99 s with 2048 MiB and
  137 to 138 s with 0: the cache let each call skip its system prompt. In a report the
  matcher and the drafter alternate for each searched violation. A report's time with
  the cache off is not measured: no new report for the demo building can be generated
  while report 22 awaits review.

## Memory: peak per service

The peak memory of each Track 6 service inside its container, against its `mem_limit`
([local-inference.md](local-inference.md#threads-and-memory)). Each peak is to be read
from the container's cgroup (`memory.peak`) after the step that loads the service most.

### Results

Read from each container's cgroup right after report 15, the containers having started
just before it. `memory.peak` counts the page cache, which the kernel takes back under
pressure: Ollama's cgroup fills to its cap with the cached model files. So the table
also gives `anon`, the memory that cannot be taken back.

| Service | Step | Peak (`memory.peak`) | Of it, not reclaimable (`anon`) | Limit |
|---|---|---|---|---|
| `ollama` | report 15, gemma4 and the embedder loaded | 16 GiB (the cap) | 12.9 GiB | 16 GB |
| `agents` | report 15 | 721 MiB | 513 MiB | 2 GB |
| `corpus-load` | the first load | not measured in the container | | 6 GB |
| `ollama-pull`, `agents-setup` | the first `up` | not measured | | 1 GB |

- The 12.9 GiB of `anon` includes the runner's prompt cache, since turned off: alone,
  gemma4's runner holds 8.5 GiB ([the runner's prompt cache](#the-runners-prompt-cache)).
  With 12 GB it was killed (see the matcher results).
- The corpus load's peak is the one measured outside the container: Docling at about
  3.7 GiB on Title 28 Chapter 1 ([corpus.md](corpus.md)). The corpus is loaded already,
  so a container measurement would need a fresh load; the fresh-clone test runs one.

## Time per wave

When the code of each review wave was committed, from its first to its last commit. This
is the time between commits, not the working time. Writing started before the first
commit, and the verification phase is not included.

| Wave | Branches | Commits | First commit | Last commit |
|---|---|---|---|---|
| 1 | PR1 to PR7 | 22 | 2026-12-10 22:43 | 2026-12-11 03:47 |
| 2 | PR8 to PR13 | 14 | 2026-12-11 04:59 | 2026-12-11 12:30 |
| 3 | PR14 to PR18, and the matcher eval | 9 | 2026-12-11 12:49 | 2026-12-11 13:50 |
| Verification | fixes it found, on the branches they belong to, and the results | 9 | 2026-12-11 20:28 | 2026-12-12 02:27 |

The verification row counts its fixes and the results commit; it spans the model pulls,
the bench and the evals, three reports, two drill windows, the fresh clone and the e2e
runs. The reviews are added when they are done.
