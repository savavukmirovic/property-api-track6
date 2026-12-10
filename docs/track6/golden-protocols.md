# Golden-set protocols

Two component golden sets measure OCR and retrieval separately, as layer 2 of
the deck's evaluation suite asks. This file fixes how they are built and
scored, so a number means the same thing every time it is reported.

## OCR: hand-transcribed deed pages

### Documents

- Deeds are saved by hand from ACRIS, because its terms forbid automated
  download. Use Print, then Save as PDF, with no headers or footers and 100%
  scale. Save the file as `data/deeds/<document_id>.pdf`.
- Each PDF's metadata goes into the OCR manifest before anyone transcribes it:
  - page count;
  - whether it has a text layer;
  - image resolution in ppi;
  - sha256.

  A transcription belongs to that sha256. Saving the PDF again can change the
  page numbering, and then the transcription no longer applies.
- Nothing under `data/` is committed. `make lint` fails if a PDF, a TIFF or
  anything under `data/` is tracked.
- AI development tools work from metadata only: page counts, ppi, hashes and
  scores. They never open deed images, OCR output or transcriptions.

### Transcribing

Write each page to `data/golden/ocr/<document_id>/p<NN>.txt`, where `NN` is the
page index in the PDF, starting at 01.

- Blind: type from the image. Do not look at OCR output or copy from the PDF.
- Verbatim: keep the original capitalisation, digits and punctuation. Errors
  in the original stay.
- Lines: one line on the page is one line in the file.
- Illegible words: write `[?]`.
- Handwriting, signatures and stamps: do not transcribe them. Write `[HW]` on
  that line instead.
- Page choice: mix clean typed pages, weak scans and forms.

The target is 30 pages. A CER is not reported on fewer than 10.

### Scoring

CER is the character edit distance divided by the length of the reference.
Both texts are normalised the same way first:

1. Unicode NFKC.
2. Each run of whitespace inside a line becomes one space, and lines are
   trimmed.
3. Casefold.

Then:

- `[HW]` lines are aligned to the OCR lines and removed from both sides. CER
  is reported both with and without those lines.
- `[?]` matches any single OCR token at that position, at no cost.
- Every CER is reported with its number of pages and reference characters, per
  document and overall.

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

- A hit is the expected section or one of its descendants.
- The report gives recall@1, recall@5, recall@10 and MRR, overall and per query
  type.
- Number variants are scored twice: with the exact-key stage on, and with it
  off.
