# The code corpus

Track 6 cites the law a violation breaches from a corpus of NYC code PDFs, kept in
Postgres with pgvector. This page covers what is in the corpus, how it gets loaded, how
to check it, and how to move to a new edition. Module 2 of the deck starts here. The deed
PDFs are OCR'd into the same tables ([Deeds](#deeds-make-deeds-ocr)). The search over the
corpus and both measurements are in [evaluation.md](evaluation.md).

## What is in it

| id | Code | Key prefix | Pages | Sections | Chunks |
|---|---|---|---|---|---|
| `hmc` | Housing Maintenance Code (Admin Code Title 27, Chapter 2) | `AC 27-2` | 211 | 211 | 369 |
| `ac28-ch1` | Admin Code Title 28, Chapter 1: Administration | `AC 28-1` | 82 | 413 | 465 |
| `ac28-ch2` | Admin Code Title 28, Chapter 2: Enforcement | `AC 28-2` | 33 | 207 | 216 |
| `ac28-ch3` | Admin Code Title 28, Chapter 3: Maintenance of Buildings | `AC 28-3` | 49 | 285 | 301 |

Each PDF is pinned in
[`apps/agents/pipelines/corpus/manifest.json`](../../apps/agents/pipelines/corpus/manifest.json):
its URL, sha256, page count, and `as_of`, the date the PDF gives as its last change. The
PDFs themselves are never committed (`make lint` refuses a tracked PDF). The manifest
also pins the Docling layout and table models and the embedding model's tokenizer, each
a Hugging Face repository at a fixed commit, with the sha256 of every file.

Eleven sections are not in force: seven repealed ones in the Housing Maintenance Code,
and in Title 28 two repealed ones ("REPEALED." after the title: `AC 28-103.22`,
`AC 28-315.7.1`) and two reserved numbers. Each keeps only its heading, and in Title 28
the note on its repeal. They stay in `code_sections`, so that a violation that cites one
finds it, with "[Repealed]" or "Reserved" in the title, but they get no chunks, so
retrieval never offers them.

## What runs where

| Service | What it does | Network | Kind |
|---|---|---|---|
| `agents-setup` | Downloads what the manifest pins into the `corpus-files` and `docling-artifacts` volumes, and checks every sha256. If it is all there, it does not touch the network. | `egress` | init |
| `corpus-load` | Converts each PDF with Docling, cuts it into sections and chunks, embeds the chunks with Ollama and writes them to the corpus tables. Then it OCRs the deed PDFs in `./data/deeds`. A document already loaded is skipped. Reads both volumes and the deeds folder read-only; gets the database login and no other secret. | `airgap` | init |

The order is `agents-setup`, `migrate` and `ollama` (healthy) → `corpus-load` →
`agents`. `api`, `bff` and `web` depend on none of them.

The first `docker compose up` downloads about 400 MB of models and the four PDFs, then
loads the corpus: about 8 minutes of conversion on a 16-core CPU laptop, with Docling
peaking at about 3.7 GiB of memory on Title 28 Chapter 1 (`CORPUS_MEM_LIMIT`, default
`6g`), then the embeddings. Every later `up` takes seconds here and needs no network.

Without the network, or with a model missing, neither service stops `up`. `agents-setup`
exits 0 with `agents-setup: setup incomplete: …` in its log and the same in `setup.json`
in the corpus volume; `corpus-load` says which document is missing and why. The `make`
targets below are strict: they fail instead.

## Commands

| Command | What it does |
|---|---|
| `make corpus-setup` | Download the pinned PDFs and artifacts (online). Fails if any is missing. |
| `make corpus-load` | Load what is not loaded yet. Fails if the setup is incomplete or another job holds the lock. `ARGS="--only hmc"` loads one document. |
| `make corpus-verify` | Check the loaded corpus against the PDFs, with the stack up. |
| `make corpus-repin` | Accept a new edition of the PDFs into the manifest (online, on this machine). |
| `make corpus-search Q="..."` | Search the loaded corpus by section number, meaning and words, with the stack up ([evaluation.md](evaluation.md)). |
| `make eval-retrieval` | Recall@k and MRR of that search on the golden set, with the stack up ([evaluation.md](evaluation.md)). |
| `make deeds-ocr` | OCR the deed PDFs in `data/deeds` that are not OCR'd yet, with the stack up. Fails if a deed fails, is not linked to a lot or is misnamed. |
| `make eval-ocr` | CER of the deed OCR against the transcriptions in `data/golden/ocr`, with the stack up ([evaluation.md](evaluation.md)). Prints numbers only. |
| `make eval-ocr-synthetic` | The same OCR path and scoring on a synthetic test document (not a deed), in a throwaway database, with the stack up ([evaluation.md](evaluation.md#a-synthetic-test-document)). |

A dry run converts, walks and chunks without embedding or writing anything:
`docker compose run --rm corpus-load python -m pipelines.corpus.load_code`.

A second `make corpus-load` loads nothing, and its summary says so:

    corpus-load: documents=4 missing=0 skipped=4 converted=0 sections=0 chunks=0 embedded=0 pruned=0

A document is skipped when its row in `corpus_documents` has the pinned sha256, the
loader's fingerprint and the embedding model with its digest, whether or not its PDF is
still in the volume. The fingerprint names:

- the installed versions of Docling and of the libraries it and the chunker run on
  (`docling`, `docling-core`, `docling-ibm-models`, `docling-parse`, `semchunk`,
  `tokenizers`, `torch`, `torchvision`, `transformers`), which `uv.lock` pins;
- the pinned artifacts (repository and commit);
- the conversion options the loader sets: no OCR, and the table options;
- the walker's version and the document's rules (key prefix, running heads);
- the chunker's version and the chunk size.

Change any of them, and the next run loads the document again. Code changes do not show
by themselves: a change to the walker (or to the keys of `agents/sections.py`) or to the
chunker (or to what `agents/embed.py` sends for a document) must bump `WALKER_VERSION`
or `CHUNKS_VERSION`.

Loading the corpus, OCR'ing deeds and generating a report each take the CPU for minutes,
so they run one at a time, under one Postgres advisory lock
([`agents/locks.py`](../../apps/agents/agents/locks.py)). When the lock is taken,
`corpus-load` prints `deferred: worker busy` and exits.

## From PDF to chunks

1. **Conversion.** Docling reads each PDF with its layout and table models and no OCR:
   the code PDFs have a text layer.
2. **Sections.**
   [`walker.py`](../../apps/agents/pipelines/corpus/walker.py) reads Docling's items in
   reading order. A section starts at a heading ("§ 27-2005 Duties of owner.") whose key
   is of the document's own code, and runs to the next one. Structural headings
   ("Article 3: Painting"), notes about them and text before the first section belong to
   no section. Running heads and page numbers are left out, also where Docling joined
   one to a paragraph that runs over a page break. A table is kept as compact markdown,
   with its caption and footnotes. A key with two headings stops the document: that
   needs a person.
3. **Pages.** Each section keeps `page_start`, `page_end`, and in `page_breaks` the
   character offset where each later page starts, so the page of any quote in it can be
   computed. A section starts on the page of its first text.
4. **Chunks.** [`chunks.py`](../../apps/agents/pipelines/corpus/chunks.py) gives each
   section to Docling's HybridChunker as a document of its own, so a chunk never crosses
   a section's boundary. Each chunk starts with the section's key and title and has at
   most 512 tokens of Qwen3-Embedding-0.6B's own tokenizer.
5. **Embeddings and storage.** `qwen3-embedding:0.6b` embeds each chunk into 1024
   dimensions. A document goes in with all its sections and chunks in one transaction
   ([`store.py`](../../apps/agents/pipelines/corpus/store.py)).

Some sections are long: `AC 27-2115` is 54,000 characters, `AC 27-2004` (definitions)
35,000, `AC 27-2153` 33,000 and `AC 28-101.5` 30,000. A chunk stays small, but code
that quotes a whole section to a model needs a window around the chunk instead.

A title is the heading's words up to the first full stop. Some Title 28 sections have no
title and run straight into their first sentence, which then serves as one; past 240
characters it is cut at a word, with "…" (`AC 28-217.1.3` to `.5`).

## Checking it: `make corpus-verify`

[`verify.py`](../../apps/agents/pipelines/corpus/verify.py) reads the PDFs again with
PDFium, which shares no code with Docling's PDF parser, and checks:

- every pinned document is loaded and current, with the manifest's page count and
  citation, and has sections; no other code document is loaded;
- `AC 27-2005` and `AC 28-301.1` are in the corpus;
- the start of each heading is on the section's `page_start`, the text on both sides of
  each page break is on the page before it and on the page it starts, and the end of the
  section is on `page_end`. A probe is 40 letters at most; a line with fewer than 20
  takes in its neighbours on the same page, so that it tells its page from the others;
- each section in force has chunks numbered from 0, on its own pages, and the others have
  none.

It reads the corpus in one read-only snapshot. Without the pinned PDF in the volume it
says so and checks everything but the pages.

On the current PDFs every one of the 1,116 sections passes. The controls show that it
looks at the pages:

| Change to the real corpus | Places that fail |
|---|---|
| every page one later | headings 1,116 of 1,116; after a break 263 of 277; before a break 249 of 267; ends 1,067 of 1,112 |
| every page one earlier | headings 1,116 of 1,116; after a break 255 of 277; before a break 261 of 267; ends 1,053 of 1,112 |
| one break moved 5 characters later, or earlier | 257 of 282, 255 of 282 |
| one break moved to the next line, or the previous one | 182 of 207, 192 of 208 |

The places that still pass are probes whose words recur on the next or the previous
page: repeated phrases and notes, and the fee table's caption on every page of
`AC 28-112.2`.

What it cannot see: Docling reads ten places of the Housing Maintenance Code in the wrong
order, in the middle of a line: `AC 27-2004` (page 5), `AC 27-2009` (17), `AC 27-2055`
(72), `AC 27-2056.4` (79), `AC 27-2061` (102), `AC 27-2062` (103), `AC 27-2077` (115),
`AC 27-2110` (156) and `AC 27-2153` (203 and 204). A check of every whole line against
PDFium's page found them, and nothing in Title 28. The heading, the breaks and the end of
each section are right, so they pass; a quote from those lines may not match the PDF.

## A new edition: `make corpus-repin`

When the city amends a code, it replaces the PDF at the same URL. Nothing notices on its
own: `agents-setup` asks a URL only when the volume lacks the pinned file (a new volume,
or a manifest that pins another edition), so a machine that has the corpus keeps using
it. On a new volume (another machine, or after `docker compose down -v`), a URL that now
serves another file leaves that document missing, and `setup.json` says why: `… now
serves another file …: a new edition? make corpus-repin accepts it` (or "not a PDF" for
an error page). A 403 or a 404 leaves it missing too. A file that was there already (an
older pin) stays, unused: the document is incomplete whenever the pinned file is
missing, and the edition already in the corpus tables stays in use.

`make corpus-repin` is the check, and how to move to the new edition:

1. `make corpus-repin` downloads every PDF again. For each it prints `unchanged`, or
   writes the new sha256, page count and `as_of` into the manifest; a URL that answers
   from another one (a redirect) is named. When any document changed, `corpus_version`
   goes up by one; a report records the version its citations came from. A URL that
   does not serve a PDF stops it with nothing written: fix what it names (the network,
   the server, or the URL in `manifest.json`), and run it again.
2. `docker compose build agents-setup corpus-load`: the images carry the manifest.
3. `make corpus-setup`, `make corpus-load`, `make corpus-verify`. A new edition can add,
   move or drop sections and change its running heads, which corpus-verify shows. Then
   `make eval-retrieval`: the golden set's numbers on the new edition, and the expected
   keys it no longer holds in force.
4. Read the diff of `manifest.json`, and commit it.

The new edition replaces the old one in one transaction: each section keeps its key and
its chunks are replaced. At the same URL, the old edition and the sections only it had go
in that transaction too. An old edition at another URL is marked superseded instead: it
never counts as loaded again (pinned again, it is loaded again), and the sections only it
still has stay searchable until it is deleted. Until the new edition is loaded, the old
one stays in use. A document the manifest no longer pins is deleted only once every
document it pins is loaded.

A section a corrective-action report cites is never deleted, nor is its document
(migration 0013: the finding's key on `code_sections` restricts). A report keeps its own
copy of what it cites, so a new edition may change the section's text; but an edition at
the same URL that drops a cited section is not loaded, and a prune that would delete one
deletes nothing. corpus-load names it, without quoting the row:

    corpus-load: hmc: not loaded: a corrective-action report cites a section this would delete; the stored edition stays (docs/track6/corpus.md)
    corpus-load: nothing pruned: a corrective-action report cites a section this would delete; the stored edition stays (docs/track6/corpus.md)

Reports are append-only, so such an edition waits for a decision this repo does not take
for you: keep the old edition, or remove the reports that cite it by hand, as an
operator, in a database you own.

## Deeds: `make deeds-ocr`

A deed is saved by hand from ACRIS as `data/deeds/<ACRIS document ID>.pdf`, as
[golden-protocols.md](golden-protocols.md) describes: ACRIS forbids automated download.
`make env` creates the folder as your user. `corpus-load` reads it read-only after the
code documents, under the same lock, and `make deeds-ocr` runs the same step alone
(`pipelines/corpus/ocr_deeds.py`).

- **Which file.** Each PDF in the folder whose name is an ACRIS document ID. Any other
  PDF is left out and named.
- **Which lot.** The one BBL that Track 1's `acris_legals` lists for the document. When
  ACRIS lists none here (its lot was never fetched) or several, the BBL that the OCR
  manifest records for the deed is used, unless ACRIS contradicts it. Otherwise the deed
  is not linked and not OCR'd: open its lot in the app online, or record it with
  `python -m evals.ocr_manifest --bbl ...`.
- **How it is read.** Docling OCRs every page in full with RapidOCR on onnxruntime. Its
  models come from the rapidocr wheel, so nothing is downloaded, and the layout model
  comes from the Docling artifacts. A page's text is its text items in reading order,
  page headers and the text inside pictures included, one per line. That is what a
  transcription of the page holds. Tables are not structured, so no table markup enters
  the text. Each page keeps its OCR score.
- **Pages read again (the OCR escalation).** With `AGENTS_VISION_MODEL` set to a model
  pinned in `agents/models.json` (by default the chat model, `gemma4:12b-it-qat`; empty
  turns it off), each page RapidOCR scored below
  `AGENTS_OCR_ESCALATE_BELOW`, or not at all, is rendered as an image (200 dpi, at most
  1600 px on its longer side, grey) and read by that local vision model. The call goes
  through `agents.llm.read_page_image`, Ollama's native chat on the stack's server, with
  temperature 0 and a fixed seed. Its reading replaces RapidOCR's only when RapidOCR
  read something and the two agree on at least half the characters (a CER of at most
  0.5 between them). A model that describes the page instead of reading it, or reads
  another one, is not taken. A reading that fails or is refused leaves RapidOCR's text.
  For each page the reading replaced, both readings are kept in `corpus_page_readings`;
  `corpus_pages.text_source` says which one the page holds. Which model and which
  threshold are measured on the synthetic document with `make eval-ocr-vision`
  ([evaluation.md](evaluation.md#ocr-escalation-vision-models-against-rapidocr)).
- **What is skipped.** A deed whose row has the file's sha256 and the current
  fingerprint (library versions, layout model, OCR options, and the escalation's model,
  digest, threshold and prompt version when it is on) is skipped, so a second run
  prints `pages_ocr=0`. Turning the escalation on, or changing it, OCRs every deed again
  once; with it off, the fingerprint is the one deeds had before it existed. A PDF saved again, or a new fingerprint, replaces the row's file
  facts and all its pages in one transaction.
- **What stays.** A deed's row and pages stay when its PDF is removed from the folder.
  Nothing here deletes a code document.
- **What is printed.** Per deed: its lot, its page count, the pages without text, the
  mean and lowest OCR score, and the time it took. Never a word of the deed. A table's
  refusal is named only by its class, SQLSTATE and constraint, because PostgreSQL would
  quote the row.

The summary line, and with the escalation on a second one, counts only:

    deeds-ocr: deeds=3 skipped=0 ocr=3 pages_ocr=11 unlinked=0 left_out=0
    deeds-ocr: escalation gemma4:12b-it-qat below 0.950: asked=2 vision=1 refused=1 failed=0

`make deeds-ocr` and `make eval-ocr` mount the OCR manifest from the working tree over
the image's copy, so a deed recorded after the image was built is known. The
`corpus-load` service under `docker compose up` reads the image's copy. Rebuild the
image (`make up`) after recording a deed whose lot ACRIS cannot give.
