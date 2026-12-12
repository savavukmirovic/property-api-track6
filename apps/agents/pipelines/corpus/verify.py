"""``make corpus-verify``: the loaded corpus, checked against the PDFs by another reader.

Docling read the code PDFs for the loader. This reads them again with PDFium
(pypdfium2), which shares no code with Docling's PDF parser, and checks what a citation
relies on:

- every document of the manifest is loaded and current: its sha256, the loader's
  fingerprint and embedding model, its citation (URL, edition, as-of date) and its page
  count, which the PDF in the corpus volume has too. No other code document is loaded;
- the sections the plan names (``REQUIRED_KEYS``) are there, each document has
  sections, and every section belongs to a pinned document of its own code (key
  prefix);
- each section is where it says it is: the start of its heading is on ``page_start``,
  the text on both sides of each page break is on the page before the break and on the
  page it starts, and the end of its last line is on ``page_end``. A line of a table is
  not compared, since Docling writes tables as markdown. A probe is the first (or last)
  ``WINDOW`` letters of a line; one with fewer than ``MIN_PROBE`` letters takes in the
  lines next to it on the same page, so that it tells its page from the others;
- each section in force has chunks numbered from 0, each on a page of its section, and a
  section that is not in force has none.

Text is compared as letters and digits only (and "\N{SECTION SIGN}"), case-folded, after
NFKC: the two readers differ in spaces, line ends, hyphenation, quotes and dashes, not
in letters.

It reads the corpus in one read-only snapshot, so a corpus-load that commits meanwhile
does not mix two states of it. It prints each problem and a summary line, and exits 1
if there is any problem.

What it cannot see: lines whose middle Docling read in the wrong order. Ten places in the
HMC (docs/track6/corpus.md lists them) have a right start and end, so they pass.
"""

import agents  # noqa: F401  # the guard first

# isort: split

import sys
import unicodedata
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

import pypdfium2 as pdfium
from sqlalchemy import Connection, create_engine, text

from agents.settings import Settings
from pipelines.corpus import store
from pipelines.corpus.load_code import fingerprint, pinned_embed_model
from pipelines.corpus.manifest import Document, Manifest, corpus_volume, is_pinned, load_manifest
from pipelines.corpus.walker import in_force

# The sections the plan's evidence names: one of each code the violations cite most.
REQUIRED_KEYS: Final = ("AC 27-2005", "AC 28-301.1")
# Letters and digits compared at each place, and the fewest a probe should have.
WINDOW: Final = 40
MIN_PROBE: Final = 20

_SECTIONS: Final = text(
    """
    SELECT section_key AS key, document_id, title, page_start, page_end, text, page_breaks
    FROM code_sections ORDER BY document_id, page_start, section_key
    """
)
_CHUNKS: Final = text(
    """
    SELECT section,
           array_agg(chunk_index ORDER BY chunk_index) AS indexes,
           array_agg(page ORDER BY chunk_index) AS pages
    FROM code_chunks GROUP BY section
    """
)


def letters(text: str) -> str:
    """``text`` as the two readers are compared: letters, digits and "§", case-folded."""
    folded = unicodedata.normalize("NFKC", text).casefold()
    return "".join(c for c in folded if c.isalnum() or c == "\N{SECTION SIGN}")


@dataclass(frozen=True, slots=True)
class StoredSection:
    key: str
    document_id: int
    title: str
    page_start: int
    page_end: int
    text: str
    page_breaks: tuple[int, ...]

    def page_at(self, offset: int) -> int:
        return self.page_start + sum(1 for b in self.page_breaks if b <= offset)


@dataclass(frozen=True, slots=True)
class Place:
    """A run of a section's text on one page, which that page must hold."""

    what: str  # "heading", "page break", "text before a page break", "end"
    start: int
    end: int
    page: int
    from_end: bool = False


def places(section: StoredSection) -> Iterator[Place]:
    """The heading, the text on both sides of each page break, and the end of the last
    line."""
    body = section.text
    breaks = sorted(set(section.page_breaks))

    def run_end(start: int) -> int:
        """Where the run that starts at ``start`` ends: a line end or the next break."""
        line_end = body.find("\n", start)
        ends = [b for b in breaks if b > start]
        candidates = [e for e in (line_end, ends[0] if ends else -1) if e != -1]
        return min(candidates, default=len(body))

    yield Place("heading", 0, run_end(0), section.page_start)
    for start in breaks:
        yield Place("page break", start, run_end(start), section.page_at(start))
        # The end of the run before it, on the page before. A break is never at 0.
        end = start - 1 if body[start - 1] == "\n" else start
        begin = max([body.rfind("\n", 0, end) + 1, *(b for b in breaks if b < end)])
        if begin < end:
            yield Place(
                "text before a page break", begin, end, section.page_at(start - 1), from_end=True
            )
    last_line = body.rfind("\n") + 1
    start = max([last_line, *(b for b in breaks if b >= last_line)])
    yield Place("end", start, len(body), section.page_end, from_end=True)


def _line_at(body: str, offset: int) -> str:
    return body[body.rfind("\n", 0, offset) + 1 :]


def _widened(body: str, place: Place, breaks: Sequence[int]) -> str:
    """The place's run, with the lines next to it until it has ``MIN_PROBE`` letters:
    the lines after it, or before it for a probe from the end. Never past a page break
    (the page's text ends there), and never into a table line."""
    start, end = place.start, place.end
    if place.from_end:
        floor = max([0, *(b for b in breaks if b <= start)])
        while len(letters(body[start:end])) < MIN_PROBE and start > floor:
            line_start = max(body.rfind("\n", 0, start - 1) + 1, floor)
            if body.startswith("|", line_start):
                break
            start = line_start
    else:
        ceiling = min([len(body), *(b for b in breaks if b > start)])
        while len(letters(body[start:end])) < MIN_PROBE and end < ceiling:
            if body.startswith("|", end + 1):
                break
            line_end = body.find("\n", end + 1)
            end = ceiling if line_end == -1 else min(line_end, ceiling)
    return body[start:end]


def placement_problems(section: StoredSection, page_text: Callable[[int], str]) -> list[str]:
    """Where ``section`` does not hold the PDF's text on the page it names."""
    problems = []
    for place in places(section):
        if _line_at(section.text, place.start).startswith("|"):
            continue  # a table, written as markdown
        found = letters(section.text[place.start : place.end])
        if not found:
            continue
        if len(found) < MIN_PROBE:
            found = letters(_widened(section.text, place, section.page_breaks))
        probe = found[-WINDOW:] if place.from_end else found[:WINDOW]
        if probe not in page_text(place.page):
            problems.append(
                f"{section.key}: the {place.what} is not on page {place.page} of the PDF "
                f"(looked for {probe!r})"
            )
    return problems


def chunk_problems(section: StoredSection, indexes: list[int], pages: list[int]) -> list[str]:
    if not in_force(section.title):
        return [f"{section.key}: not in force, but has chunks"] if indexes else []
    if not indexes:
        return [f"{section.key}: in force, but has no chunks"]
    problems = []
    if indexes != list(range(len(indexes))):
        problems.append(f"{section.key}: chunks are not numbered 0 to {len(indexes) - 1}")
    outside = sorted({p for p in pages if not section.page_start <= p <= section.page_end})
    if outside:
        problems.append(f"{section.key}: chunks on pages {outside}, outside the section")
    return problems


class PdfText:
    """The text of each page of a PDF as PDFium reads it, in ``letters``, read once."""

    def __init__(self, path: Path) -> None:
        self._pdf = pdfium.PdfDocument(path)
        self._pages: dict[int, str] = {}

    def __len__(self) -> int:
        return len(self._pdf)

    def page(self, number: int) -> str:
        """Page ``number``, counted from 1. Empty past the end."""
        if number not in self._pages:
            found = ""
            if 1 <= number <= len(self._pdf):
                page = self._pdf[number - 1]
                textpage = page.get_textpage()
                found = letters(textpage.get_text_range())
                textpage.close()
                page.close()
            self._pages[number] = found
        return self._pages[number]

    def close(self) -> None:
        self._pdf.close()


@dataclass
class Report:
    problems: list[str] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)
    documents: int = 0
    sections: int = 0
    chunks: int = 0


def verify(
    connection: Connection, manifest: Manifest, corpus_dir: Path, embed_model: str
) -> Report:
    report = Report()
    stored = store.code_documents(connection)
    pinned = {document.sha256 for document in manifest.documents}
    for sha256, unpinned in stored.items():
        if sha256 not in pinned:
            report.problems.append(f"code document {sha256[:12]} ({unpinned.url}) is not pinned")
    by_id: dict[int, Document] = {}
    for document in manifest.documents:
        row = stored.get(document.sha256)
        if row is None:
            report.problems.append(f"{document.id}: not loaded (make corpus-load)")
            continue
        by_id[row.id] = document
        report.problems.extend(_document_problems(manifest, document, row, embed_model))
    sections = [
        StoredSection(**{**row, "page_breaks": tuple(row["page_breaks"])})
        for row in connection.execute(_SECTIONS).mappings()
    ]
    chunks = {
        str(row.section): (list(row.indexes), list(row.pages))
        for row in connection.execute(_CHUNKS)
    }
    found = {section.key for section in sections}
    report.problems.extend(f"{key}: not in the corpus" for key in REQUIRED_KEYS if key not in found)
    for document_id, document in by_id.items():
        mine = [section for section in sections if section.document_id == document_id]
        report.documents += 1
        report.problems.extend(_section_problems(document, mine, chunks, corpus_dir, report))
    report.problems.extend(
        f"{section.key}: belongs to no pinned document"
        for section in sections
        if section.document_id not in by_id
    )
    return report


def _document_problems(
    manifest: Manifest, document: Document, row: store.CodeDocument, embed_model: str
) -> list[str]:
    problems = []
    if row.fingerprint == store.SUPERSEDED:
        problems.append(
            f"{document.id}: superseded by another edition, which took its sections "
            "(make corpus-load)"
        )
    elif row.fingerprint != fingerprint(manifest, document):
        problems.append(f"{document.id}: loaded by another loader or setup (make corpus-load)")
    if row.embed_model != embed_model:
        problems.append(f"{document.id}: embedded with {row.embed_model}, not {embed_model}")
    if (row.url, row.edition, row.as_of) != (document.url, document.edition, document.as_of):
        problems.append(f"{document.id}: its citation is not the manifest's (make corpus-load)")
    if row.page_count != document.pages:
        problems.append(f"{document.id}: {row.page_count} pages loaded, {document.pages} pinned")
    return problems


def _section_problems(
    document: Document,
    sections: list[StoredSection],
    chunks: Mapping[str, tuple[list[int], list[int]]],
    corpus_dir: Path,
    report: Report,
) -> list[str]:
    path = corpus_dir / document.file_name
    problems = [] if sections else [f"{document.id}: no sections"]
    # Without the pinned PDF, everything but the pages is checked still.
    pdf = PdfText(path) if is_pinned(path, document.sha256) else None
    if pdf is None:
        problems.append(f"{document.id}: {path} is not the pinned PDF (make corpus-setup)")
    elif len(pdf) != document.pages:
        problems.append(f"{document.id}: PDFium reads {len(pdf)} pages, not {document.pages}")
    counted = 0
    try:
        for section in sections:
            if not section.key.startswith(document.key_prefix):
                problems.append(f"{section.key}: in {document.id}, a document of another code")
            if pdf is not None:
                problems.extend(placement_problems(section, pdf.page))
            indexes, pages = chunks.get(section.key, ([], []))
            problems.extend(chunk_problems(section, indexes, pages))
            counted += len(indexes)
    finally:
        if pdf is not None:
            pdf.close()
    retired = sum(1 for section in sections if not in_force(section.title))
    report.sections += len(sections)
    report.chunks += counted
    report.lines.append(
        f"{document.id}: {document.pages} pages, {len(sections)} sections "
        f"({retired} repealed or reserved), {counted} chunks"
    )
    return problems


def main() -> int:
    manifest = load_manifest()
    settings = Settings()
    embed_model = pinned_embed_model(settings)
    if embed_model is None:
        print(f"corpus-verify: {settings.agents_embed_model} is not pinned as an embedding model")
        return 1
    engine = create_engine(settings.database_url)
    try:
        # One snapshot for every query, and no write.
        with engine.connect().execution_options(
            isolation_level="REPEATABLE READ", postgresql_readonly=True
        ) as connection:
            report = verify(connection, manifest, corpus_volume(), embed_model)
    finally:
        engine.dispose()
    for line in report.lines:
        print(f"corpus-verify: {line}")
    for problem in report.problems:
        print(f"corpus-verify: problem: {problem}")
    print(
        f"corpus-verify: {len(report.problems)} problems in {report.documents} documents, "
        f"{report.sections} sections, {report.chunks} chunks"
    )
    return 1 if report.problems else 0


if __name__ == "__main__":
    sys.exit(main())
