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

On the corpus loaded in PR9, every expected key exists. Three are repealed in the
current Housing Maintenance Code, so these four queries are not scored:

| Key | Queries |
|---|---|
| AC 27-2018 | vt-17 |
| AC 27-2046.1 | vt-11, vt-21, nv-06 |
| AC 27-2046.2 | vt-21 |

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

Pending: measured in the verification phase, on the loaded corpus.

| Run | Queries | R@1 | R@5 | R@10 | MRR |
|---|---|---|---|---|---|
| violation_text | | | | | |
| paraphrase | | | | | |
| number_variant | | | | | |
| number_variant, no exact step | | | | | |
| all | | | | | |

## Matcher: accuracy per model

This is bench part 2, the measurement the report model is chosen by (D6). Part 1, in
[local-inference.md](local-inference.md), measures speed and parse rate.

### Method

The cases are the golden set's 24 `violation_text` queries: real violations that declare
their section, with the citation removed, so the right answer is known. The retrieval
eval's rule leaves out the expected keys the corpus cannot return, and a case left with
none is not scored. With the PR9 corpus that leaves 21 cases (vt-11, vt-17 and vt-21
are out).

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

Estimated time: a 9B call takes one to two minutes on this laptop's CPU, so 21 cases and
two models take one to one and a half hours, and longer if the models retry. It runs under
`systemd-inhibit`, as the bench does, and nothing else should run at the same time.

As soon as a model has answered every case, the eval prints its `eval-json:` lines: one
per case (ID, outcome, candidate present or not, attempts, seconds) and one for the model.
So a later model that fails does not lose the earlier one's results. The table of every
model prints at the end. It never prints a violation's text.

### Results

Pending: measured in the verification phase, on the loaded corpus.

| Model | Cases | Candidate present | Right | Wrong | None | Refused | Accuracy | Accuracy when present | Seconds (median) |
|---|---|---|---|---|---|---|---|---|---|
| `qwen3.5:9b-q4_K_M` | | | | | | | | | |
| `gemma4:12b-it-qat` | | | | | | | | | |

Proposed rule, still to be decided: the model with the higher accuracy when present
becomes the default in `apps/agents/agents/models.json` and `.env.example`, and if the
two are within two cases of each other, the faster one wins.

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

### Results

Pending: the deeds are not saved yet. The table is filled once at least 10 pages are
transcribed.

| Deed | Pages | Reference characters | `[?]` | `[HW]` | Lowest ppi | CER | CER with handwriting noise |
|---|---|---|---|---|---|---|---|
| overall | | | | | | | |

## Throughput: bench part 1

What one chat call costs on this machine. [local-inference.md](local-inference.md#checks)
describes the method: the same made-up prompt of about 2,500 tokens for each model and
thread count, with the production options.

    make agents-bench ARGS="--models qwen3.5:4b-q4_K_M qwen3.5:9b-q4_K_M gemma4:12b-it-qat"

### Results

Pending: measured in the verification phase, from the `bench-json:` lines.

| Model | Threads | Seconds per call (median) | Prompt tokens/s | Output tokens/s | Parse rate |
|---|---|---|---|---|---|
| `qwen3.5:4b-q4_K_M` | Ollama's choice | | | | |
| `qwen3.5:9b-q4_K_M` | Ollama's choice | | | | |
| `gemma4:12b-it-qat` | Ollama's choice | | | | |

The rows for 6, 8 and 14 threads are added if a fixed count beats Ollama's own choice.

## Reports: time and citations

A report on the demo building (BBL 1008370012), generated by the worker with the chosen
model:

    make agents-report BBL=1008370012
    make fabrication-drill
    make eval-reports

### Results

Pending: measured in the verification phase.

| Measure | Value |
|---|---|
| Violations in, findings out, not analysed (by reason) | |
| Minutes for the report; minutes per violation that needed the model | |
| Model attempts per violation (median, maximum) | |
| `make fabrication-drill`: variants as expected | |
| `make eval-reports`: problems | |

## Memory: peak per service

The peak memory of each Track 6 service inside its container, against its `mem_limit`
([local-inference.md](local-inference.md#threads-and-memory)). Each peak is to be read
from the container's cgroup (`memory.peak`) after the step that loads the service most.

### Results

Pending. So far only the corpus load has a number: Docling peaked at about 3.7 GiB on
Title 28 Chapter 1 ([corpus.md](corpus.md)). The table repeats that step in the container.

| Service | Step | Peak | Limit |
|---|---|---|---|
| `ollama` | a report, chat and embedding models loaded | | 12 GB |
| `agents` | a report | | 2 GB |
| `corpus-load` | the first load | | 6 GB |
| `ollama-pull`, `agents-setup` | the first `up` | | 1 GB |

## Time per wave

When the code of each review wave was committed, from its first to its last commit. This
is the time between commits, not the working time. Writing started before the first
commit, and the verification phase is not included.

| Wave | Branches | Commits | First commit | Last commit |
|---|---|---|---|---|
| 1 | PR1 to PR7 | 22 | 2026-12-10 22:43 | 2026-12-11 03:47 |
| 2 | PR8 to PR13 | 14 | 2026-12-11 04:59 | 2026-12-11 12:30 |
| 3 | PR14 to PR18, and the matcher eval | 9 | 2026-12-11 12:49 | 2026-12-11 13:50 |

The verification phase and the reviews are added when they are done.
