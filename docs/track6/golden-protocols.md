# Golden-set protocols

Two component golden sets measure OCR and retrieval separately, as layer 2 of
the deck's evaluation suite asks. This file fixes how they are built and
scored, so a number means the same thing every time it is reported.

## OCR: hand-transcribed deed pages

### Documents

- Deeds are saved by hand from ACRIS, because its terms forbid automated
  download. Use Print, then Save as PDF, with no headers or footers and 100%
  scale. Save the file as `data/deeds/<document_id>.pdf`, where `data/` is the
  folder at the repository root. Code resolves `data/` from the repository
  root, never from an app's own folder.
- Each PDF's metadata goes into the OCR manifest,
  `apps/agents/evals/golden/ocr-manifest.json`, before anyone transcribes it:
  - page count;
  - whether it has a text layer;
  - image resolution in ppi;
  - sha256.

  `python -m evals.ocr_manifest` writes the entry from the PDF's structure: it
  counts characters and sizes images, and prints no text.

  A transcription belongs to that sha256. Saving the PDF again can change the
  page numbering, and then the transcription no longer applies.
- Nothing under `data/` is committed. `.gitignore` covers it, PDF and TIFF
  files anywhere, and a misplaced `data/deeds/` or `data/golden/` folder at
  any depth. `make lint` fails if any of them is tracked.
- AI development tools work from metadata only: page counts, ppi, hashes and
  scores. They never open deed images, OCR output or transcriptions. The
  safeguards below differ in how far they reach:
  - AGENTS.md states the rule. Claude Code, Cursor and Codex all read it,
    but it is an instruction: nothing enforces it.
  - Deny rules in `.claude/settings.json` cover `data/` at the repository
    root and any `data/deeds/` or `data/golden/` folder. They stop Claude
    Code's Read tool, and its Grep and Glob tools as a best effort. They
    load only when Claude Code starts at the repository root, and a `cd`
    during the session does not move them.
  - `.cursorignore` lists the same folders, and PDF and TIFF files
    anywhere. Cursor applies it to its editor agent, Tab and @-mentions as
    a best effort. Cursor's terminal and MCP tools do not honour it.
  - Nothing stops a shell command, in any tool, from reading `data/`.
  - The Postgres MCP server in `.cursor/mcp.json` reads the database that
    `LOCAL_DATABASE_URI` names. `.cursor/mcp.NOTES.md` asks you to leave it
    off, or point it at a database without deed text, once deed OCR is in
    the database.

### Transcribing

Write each page to `data/golden/ocr/<document_id>/p<NN>.txt`, where `NN` is the
page index in the PDF, starting at 01.

- Blind: type from the image. Do not look at OCR output or copy from the PDF.
- Verbatim: keep the original capitalisation, digits and punctuation. Errors
  in the original stay.
- Lines: one line on the page is one line in the file.
- Illegible words: write `[?]`.
- Handwriting, signatures, initials and stamps: do not transcribe them. Write
  one `[HW]` in place of each handwritten span. Typed text on the same line is
  transcribed as usual, for example `By: [HW] Title: President`.
- Page choice: mix clean typed pages, weak scans and forms.

The target is 30 pages. A CER is not reported on fewer than 10.

### Scoring

CER compares the OCR text of a page with its transcription, the reference.
Both are normalised the same way first:

1. Unicode NFKC.
2. Casefold.
3. Every run of whitespace, line breaks included, becomes one space, and the
   text is trimmed. Line breaks matter when transcribing, not when scoring.

The edit distance is counted in characters, with unit costs. The two markers
in the reference score like this:

- `[?]` is one illegible word. It matches any run of OCR characters without a
  space, or nothing, at no cost.
- `[HW]` is a handwritten span. It matches any run of OCR characters, or
  nothing, at no cost.
- When a marker matches nothing, the space next to it is not an edit either.

Reference characters are counted after normalisation, with each marker and
one space next to it removed. Two numbers come from the same alignment:

- **CER** is edits divided by reference characters. OCR output on handwriting
  is neither rewarded nor penalised. This is the number quoted.
- **CER with handwriting noise** also counts the OCR characters matched by
  `[HW]` as edits. It shows how much text OCR produces on signatures and
  stamps.

Every CER is reported with its pages, its reference characters and its number
of `[?]` and `[HW]` markers, per document and overall. The overall figure sums
edits and reference characters over all pages; it is not a mean of page CERs.

`make eval-ocr` computes both, from the OCR text that `make deeds-ocr` keeps in
the database ([evaluation.md](evaluation.md)). It prints numbers only.

## Retrieval: questions with known sections

### The set

`apps/agents/evals/golden/retrieval.jsonl` holds at least 50 questions. Each
lists the section keys that count as correct.

- About 20 are real violation texts whose record declares a section, with the
  section reference removed. The declared section is the expected answer. They
  come from the canary and from 5 to 10 further recorded BBLs.
- About 15 are number variants of a section key: `28-301.1`, `§28-301.1`,
  `AD. CODE SEC. 28-301.1`, and forms the parser does not normalise.
- About 15 are paraphrases, written from violation text rather than from the
  section, and reviewed by a person.

A question's expected keys are every section in the corpus that its violation's
record declares, in its text or in ECB's law texts. The recorded rows are
public Socrata rows, cut to the fields the agents read
(`apps/agents/evals/record.py`), so no respondent's name or address is kept.

The violation texts are picked by a rule, not by hand
(`violation_text_queries` in `apps/agents/evals/golden.py`), and a test checks
the file against it:

1. A recorded violation qualifies when its record declares a section in the
   corpus and its text, with the citation removed, has at least five words and
   gives nothing away: it names no section and does not write an expected
   section's number in any form.
2. A citation is removed only where it opens or closes the text. A text that
   names a section anywhere else does not qualify.
3. Qualifying violations are grouped by their expected keys. Every group of at
   least four gives one question, from its violation that comes first in
   sha256 order of `bbl/source/id`.

Paraphrases are written in plain US English, as a tenant, buyer or inspector
would describe the condition. Each comes from one recorded violation, keeps
only facts its text states, names no section or code, and shares fewer than
eight consecutive words with that text. No violation is the source of more
than one question.

### Guards

- A leakage test fails if a paraphrase or a violation-text question contains
  its expected section number. Once the corpus is loaded, it also fails if a
  question shares eight or more consecutive words with its target section.
- A test pins the sha256 of `retrieval.jsonl`, so changing the set is always a
  deliberate, reviewed commit.
- Before any tuning, every expected key is checked against `code_sections`. A
  missing key is excluded by a logged rule, and the set itself does not
  change.

### Scoring

- A hit is an expected section or one of its descendants.
- The report gives recall@1, recall@5, recall@10 and MRR, overall and per query
  type.
- Number variants are scored twice: with the exact-key stage on, and with it
  off.
