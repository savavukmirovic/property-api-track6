"""The section walker: a converted code PDF, cut into its sections.

Docling turns a code PDF into items in reading order (headings, paragraphs, list items,
tables), each with the page or pages it came from. The walker reads the body items in
that order. A section starts at an item that opens with a section heading: a "§", then a
key, then the rest. The Housing Maintenance Code gives the title a line of its own
("§ 27-2005 Duties of owner."); Title 28 runs the text on after it ("§28-301.1 Owner's
responsibilities. All buildings ..."). Amendment marks before the "§" ("*", "‡") are
dropped. A section runs until the next section's heading.

Structural headings ("SUBCHAPTER 2: ...", "Article 3: Painting", "ARTICLE 302 ...",
"CHAPTER 3 ..."), the lines that continue them, and the notes about a chapter or an
article ("*Article 220 was added by Local Law 48 of 2025 ...") belong to no section and
are left out. They do not end a section: Docling sometimes reads the heading at the top
of a page after the page's text (HMC pages 71 and 154), and the section it would cut
off goes on below it. Text before the first section is left out too. A line that opens
with a key and then "was" or "were" ("* §28-320.6.1.1 was added by Local
Law 77 of 2023 ...") is a note, kept as text, never a heading.

Page furniture is left out as well. Docling keeps page headers and footers out of the
body, but leaves some of it in:
- running heads ("TITLE 27 - CHAPTER 2 NEW YORK CITY HOUSING MAINTENANCE CODE" on most
  HMC pages, "ADMINISTRATION" on a few Title 28 ones): an item whose text is a running
  head of the manifest, or a header or footer that Docling found on another page;
- page numbers: an item that is only the number of its own page (26 HMC pages);
- either of them joined to a paragraph that runs over a page break, as a part of its
  own, usually the paragraph's part on the next page (16 HMC running heads): the part
  is cut off, from a heading too, before its title is read.
A table's caption and footnotes are left out as items of their own: the table's
markdown holds them.

Each section keeps:
- ``key``: canonical, as agents/sections.py writes it ("AC 27-2005");
- ``title``: the heading's words after the key, up to the first full stop, without
  amendment marks. A heading that Docling cut in two ("... and removal" / "of health
  code violations ...") is joined again, and "[Repealed]" is kept. A Title 28 section
  with no title runs straight into its first sentence, which then serves as the title;
  past ``_TITLE_MAX`` characters it is cut at a word, with "…";
- ``text``: its items, one per line, as Docling extracted them. A list item gets back the
  number Docling moves out of its text ("1. ", "a. "), and a table is written as
  markdown, without the spaces Docling pads its columns with;
- ``page_start``, ``page_end`` and ``page_breaks``: for each page after the first, the
  character offset in ``text`` (a Python ``str`` index) where that page starts. Docling
  joins a paragraph that runs over a page break into one item and says where each
  page's part begins, so the break falls inside the item. A page with none of the
  section's text repeats the offset of the next one. A section starts on the page of
  its first text, not of a mark before its "§";
- ``pieces``: the same text cut at item and page boundaries, each with its page, for the
  chunker (chunks.py);
- ``in_force``: false for a repealed or reserved section, which keeps only its heading
  (and the note on its repeal, where the code prints one). It stays in the corpus, so
  that a violation citing it finds it, but gets no chunks, so that retrieval never
  offers it. Its title says so ("[Repealed]", "Reserved"; Title 28's "REPEALED." after
  the title becomes "[Repealed]" too), and ``in_force(title)`` reads it back from there.

A heading is only a section's when its key is of the document's own code (its
``key_prefix`` in the manifest). One for another key is kept as text and reported: a
paragraph that opens with a cross-reference reads like a heading. A key with two
headings in one document is an error: the PDF holds two versions of the section, or the
walker took a cross-reference for a heading. Either needs a person, so the document is
not loaded.
"""

import itertools
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Final

from docling_core.types.doc import (
    ContentLayer,
    DocItem,
    DocItemLabel,
    DoclingDocument,
    ListItem,
    TableItem,
    TextItem,
)

from agents.sections import CORPUS_KEY_PATTERN, normalise

# Bump when a change here, or in agents/sections.py's keys, changes what the walker
# produces from the same PDF. The loader then loads every document again: the version is
# part of its fingerprint (load_code.py).
WALKER_VERSION: Final = 1

_MARKS: Final = r"[\s*\N{DAGGER}\N{DOUBLE DAGGER}]*"
_HEADING: Final = re.compile(
    _MARKS + r"(?P<sign>\N{SECTION SIGN})\s*(?P<code_title>[0-9]{1,2})\s*"
    r"[-\N{HYPHEN}\N{NON-BREAKING HYPHEN}\N{FIGURE DASH}\N{EN DASH}\N{EM DASH}"
    r"\N{HORIZONTAL BAR}\N{MINUS SIGN}]"
    r"\s*(?P<number>[0-9]+(?:\.[0-9]+)*)"
    r"(?=[\s.*\N{DAGGER}\N{DOUBLE DAGGER}]|$)\.?"
)
_STRUCTURE: Final = re.compile(
    _MARKS + r"(?:(?:SUB)?CHAPTER|ARTICLE)\s+[0-9]+\b"
    r"|" + _MARKS + r"Article\s+[0-9]+\s*:"
)
_STRUCTURE_NOTE: Final = re.compile(
    _MARKS + r"(?:Chapter|Article|Subchapter)\s+(?:\N{SECTION SIGN}\s*)?[0-9][0-9-]*\s+was\s"
)
# A structural heading or a running head is a line, never a paragraph.
_LINE: Final = 160
_NOTE: Final = 400
_LINE_LABELS: Final = frozenset(
    {DocItemLabel.SECTION_HEADER, DocItemLabel.TITLE, DocItemLabel.TEXT}
)
_HEADING_LABELS: Final = frozenset({DocItemLabel.SECTION_HEADER, DocItemLabel.TITLE})
_FURNITURE_LABELS: Final = frozenset({DocItemLabel.PAGE_HEADER, DocItemLabel.PAGE_FOOTER})
_TITLE_MARKS: Final = " *\N{DAGGER}\N{DOUBLE DAGGER}"
_SENTENCE_END: Final = re.compile(r"\.(?=\s|$)")
_REPEALED: Final = re.compile(r"\[\s*repealed\s*\]", re.IGNORECASE)
# Title 28 marks a repeal after the title: "§28-103.22 Outreach ... requirements.
# REPEALED." ("Repealed provisions" does not count).
_REPEALED_AFTER: Final = re.compile(r"\[?\s*repealed\s*(?:\]|\.|$)", re.IGNORECASE)
# After a key, a note: "§28-320.6.1.1 was added by Local Law 77 of 2023".
_NOTE_AFTER_KEY: Final = re.compile(r"\s*(?:was|were)\s", re.IGNORECASE)
_RESERVED: Final = re.compile(r"\[?\s*reserved\s*\]?", re.IGNORECASE)
# The rest of a heading that Docling cut in two starts in lower case or with a number
# ("2029."), and is no longer than a title; a subdivision ("a. ", "1. ", "(b) ") is text.
_TITLE_REST: Final = re.compile(r"[a-z0-9]")
_SUBDIVISION: Final = re.compile(r"(?:[a-z]|[0-9]{1,2})\.\s|\(?[0-9a-z]{1,3}\)\s")
# The longest real title is 217 characters (AC 28-104.7.14).
_TITLE_MAX: Final = 240
_NO_MARKS: Final = str.maketrans("", "", "*\N{DAGGER}\N{DOUBLE DAGGER}")
# Docling pads a markdown table's columns to one width; the section keeps one space.
_PADDING: Final = re.compile(r" {2,}")
_RULE: Final = re.compile(r"-{3,}")
_EXCERPT: Final = 80
_CORPUS_KEY: Final = re.compile(CORPUS_KEY_PATTERN)


class WalkError(ValueError):
    """The document cannot be cut into sections without a person looking at it."""


@dataclass(frozen=True, slots=True)
class Piece:
    """A run of a section's text that lies on one page."""

    text: str
    page: int


@dataclass(frozen=True, slots=True)
class Section:
    key: str
    title: str
    text: str
    page_start: int
    page_end: int
    page_breaks: tuple[int, ...]
    pieces: tuple[Piece, ...]
    in_force: bool

    def page_at(self, offset: int) -> int:
        """The page of the character at ``offset`` in ``text``."""
        return self.page_start + sum(1 for b in self.page_breaks if b <= offset)


@dataclass(frozen=True, slots=True)
class Walk:
    sections: tuple[Section, ...]
    # Items in no section, as (page, start of the text): before the first section, and
    # the structural headings, their continuations and notes.
    unassigned: tuple[tuple[int, str], ...]
    # Running heads left out of the body: items, and parts of a paragraph.
    running_heads: int
    # Page numbers left out of the body: items, and parts of a paragraph.
    page_numbers: int
    # Headings for a key of another code, kept as text: (page, key).
    foreign_headings: tuple[tuple[int, str], ...]


def in_force(title: str) -> bool:
    """Whether a section with this title (as ``Section.title`` has it) is in force: not
    repealed, and not a reserved number."""
    return _REPEALED.search(title) is None and _RESERVED.fullmatch(title) is None


def comparable(text: str) -> str:
    """``text`` as running heads are compared: NFKC, plain hyphens, upper case, one space."""
    return " ".join(normalise(text).split())


def walk(document: DoclingDocument, *, key_prefix: str, running_heads: Iterable[str] = ()) -> Walk:
    """Every section of ``document`` whose key starts with ``key_prefix`` ("AC 27-2")."""
    if not key_prefix.startswith("AC "):
        raise ValueError(f"{key_prefix!r} is not the start of a corpus key")
    heads = frozenset({comparable(head) for head in running_heads} | _furniture(document))
    sections: list[Section] = []
    builders: list[_Builder] = []
    seen: dict[str, int] = {}
    current: _Builder | None = None
    after_structure = False
    dropped = numbers = 0
    unassigned: list[tuple[int, str]] = []
    foreign: list[tuple[int, str]] = []
    for item in _body(document):
        if item.label in _FURNITURE_LABELS or _is_running_head(item, heads):
            dropped += 1
            continue
        if _is_page_number(item):
            numbers += 1
            continue
        heading = _heading(item)
        if heading is not None and isinstance(item, TextItem):
            key, start, end = heading
            page = _first_page(item)
            if key.startswith(key_prefix) and _CORPUS_KEY.fullmatch(key):
                if key in seen:
                    raise WalkError(f"{key} has two headings, on pages {seen[key]} and {page}")
                seen[key] = page
                if current is not None:
                    sections.append(current.build())
                current = _Builder.open(key, item, start, end, page, heads)
                builders.append(current)
                after_structure = False
                continue
            foreign.append((page, key))
        if _is_structure(item) or (after_structure and _is_heading_line(item)):
            unassigned.append(_excerpt(item, document))
            after_structure = True
            continue
        if current is None:
            unassigned.append(_excerpt(item, document))
            continue
        after_structure = False
        current.add(item, document)
    if current is not None:
        sections.append(current.build())
    return Walk(
        sections=tuple(sections),
        unassigned=tuple(unassigned),
        running_heads=dropped + sum(builder.heads_cut for builder in builders),
        page_numbers=numbers + sum(builder.numbers_cut for builder in builders),
        foreign_headings=tuple(foreign),
    )


def _body(document: DoclingDocument) -> Iterator[DocItem]:
    """The body's items in reading order, but a table's caption and footnotes, which come
    after the table as items of their own: its markdown holds them (``_render``)."""
    in_tables = {
        ref.cref for table in document.tables for ref in (*table.captions, *table.footnotes)
    }
    for item, _level in document.iterate_items(included_content_layers={ContentLayer.BODY}):
        if isinstance(item, DocItem) and item.self_ref not in in_tables:
            yield item


def _furniture(document: DoclingDocument) -> set[str]:
    """The headers and footers Docling found, but not page numbers."""
    found = set()
    for item, _level in document.iterate_items(included_content_layers={ContentLayer.FURNITURE}):
        if isinstance(item, TextItem) and not item.text.strip().isdigit():
            found.add(comparable(item.text))
    found.discard("")
    return found


def _is_line(item: DocItem) -> bool:
    return (
        isinstance(item, TextItem)
        and not isinstance(item, ListItem)
        and item.label in _LINE_LABELS
        and len(item.text) <= _LINE
    )


def _is_running_head(item: DocItem, heads: frozenset[str]) -> bool:
    return isinstance(item, TextItem) and _is_line(item) and comparable(item.text) in heads


def _is_page_number(item: DocItem) -> bool:
    """A line that is only the number of its own page: furniture Docling left in the body."""
    return (
        isinstance(item, TextItem)
        and bool(item.prov)
        and _is_line(item)
        and item.text.strip() == str(_first_page(item))
    )


def _is_structure(item: DocItem) -> bool:
    if not isinstance(item, TextItem) or isinstance(item, ListItem):
        return False
    if _is_line(item) and _STRUCTURE.match(item.text):
        return True
    return len(item.text) <= _NOTE and _STRUCTURE_NOTE.match(item.text) is not None


def _is_heading_line(item: DocItem) -> bool:
    return _is_line(item) and item.label in _HEADING_LABELS


def _heading(item: DocItem) -> tuple[str, int, int] | None:
    """The key of the section heading ``item`` opens with, where its "§" is, and where
    the key ends."""
    if not isinstance(item, TextItem):
        return None
    match = _HEADING.match(item.text)
    if match is None or _NOTE_AFTER_KEY.match(item.text, match.end()):
        return None
    return f"AC {match['code_title']}-{match['number']}", match.start("sign"), match.end()


def _first_page(item: DocItem) -> int:
    return item.prov[0].page_no if item.prov else 0


def _render(item: DocItem, document: DoclingDocument) -> tuple[str, int] | None:
    """The item's text as the section keeps it, and the offset of the item's own text in
    it. ``None`` for an item with no text: a picture, a form."""
    if isinstance(item, TableItem):
        return _compact(item.export_to_markdown(document)), 0
    if isinstance(item, ListItem):
        marker = (item.marker or "").strip()
        if marker:
            return f"{marker} {item.text}", len(marker) + 1
        return item.text, 0
    if isinstance(item, TextItem):
        return item.text, 0
    return None


def _compact(markdown: str) -> str:
    """A markdown table without the padding that aligns its columns: one space between a
    bar and a cell, three dashes in the rule under the header."""
    lines = []
    for line in markdown.split("\n"):
        line = _PADDING.sub(" ", line)
        if line.strip() and not line.strip(" |-:"):
            line = _RULE.sub("---", line)
        lines.append(line)
    return "\n".join(lines)


def _excerpt(item: DocItem, document: DoclingDocument) -> tuple[int, str]:
    rendered = _render(item, document)
    return _first_page(item), " ".join((rendered[0] if rendered else "").split())[:_EXCERPT]


def _page_starts(item: DocItem, shift: int, length: int) -> list[tuple[int, int]]:
    """Where in the rendered item each of its pages begins: (offset, page)."""
    if not item.prov:
        return []
    starts = [(0, item.prov[0].page_no)]
    if isinstance(item, TableItem):
        return starts
    for prov in item.prov[1:]:
        offset = min(max(prov.charspan[0] + shift, 0), length)
        starts.append((offset, prov.page_no))
    return starts


def _split_title(rest: str) -> tuple[str, str, bool]:
    """A heading's words after its key: the title, what follows it, and whether a full
    stop ended the title (if not, Docling may have cut the heading in two)."""
    rest = rest.lstrip(_TITLE_MARKS)
    stop = _SENTENCE_END.search(rest)
    if stop is None:
        return rest.strip(), "", False
    return rest[: stop.start()].strip(), rest[stop.end() :].strip(), True


def _tidy(title: str) -> str:
    """A title without amendment marks, on one line, cut at a word past ``_TITLE_MAX``."""
    title = " ".join(title.translate(_NO_MARKS).split())
    if len(title) <= _TITLE_MAX:
        return title
    return title[:_TITLE_MAX].rsplit(" ", 1)[0] + "\N{HORIZONTAL ELLIPSIS}"


@dataclass
class _Builder:
    key: str
    title: str
    title_open: bool
    repealed: bool
    page_start: int
    page: int
    heads: frozenset[str]
    length: int = 0
    lines: list[str] = field(default_factory=list)
    breaks: list[int] = field(default_factory=list)
    pieces: list[Piece] = field(default_factory=list)
    heads_cut: int = 0
    numbers_cut: int = 0

    @classmethod
    def open(
        cls, key: str, item: TextItem, start: int, end: int, page: int, heads: frozenset[str]
    ) -> "_Builder":
        """A section, from the item that holds its heading. ``start`` is the "§", and
        the key ends at ``end``. ``heads`` are the running heads to leave out: they are
        cut before the title is read, so that a head joined to the heading is in neither."""
        builder = cls(
            key=key,
            title="",
            title_open=False,
            repealed=False,
            page_start=page,
            page=page,
            heads=heads,
        )
        length = len(item.text) - start
        # The key's own part comes first and is never furniture, so ``end`` still holds.
        heading, starts = builder._without_furniture(
            item.text[start:], _page_starts(item, -start, length)
        )
        title, after, closed = _split_title(heading[end - start :])
        builder.title = title
        builder.repealed = (
            _REPEALED.search(heading) is not None or _REPEALED_AFTER.match(after) is not None
        )
        builder.title_open = not closed and not builder.repealed
        builder._append(heading, starts)
        return builder

    def add(self, item: DocItem, document: DoclingDocument) -> None:
        rendered = _render(item, document)
        if rendered is None:
            return
        text, starts = self._without_furniture(
            rendered[0], _page_starts(item, rendered[1], len(rendered[0]))
        )
        if not text.strip():
            return
        if self.title_open:
            self.title_open = False
            if self._continues_title(item, text):
                rest, _after, _closed = _split_title(text)
                self.title = f"{self.title} {rest}"
        self._append(text, starts)

    @staticmethod
    def _continues_title(item: DocItem, text: str) -> bool:
        if isinstance(item, ListItem | TableItem) or not _TITLE_REST.match(text):
            return False
        if _SUBDIVISION.match(text):
            return False
        stop = _SENTENCE_END.search(text)
        return len(text[: stop.start()] if stop else text) <= _TITLE_MAX

    def _without_furniture(
        self, text: str, starts: list[tuple[int, int]]
    ) -> tuple[str, list[tuple[int, int]]]:
        """``text`` without its parts (one per provenance, at ``starts``) that are a
        running head or their page's number: Docling joins a head, usually the next
        page's, to a paragraph that runs over the page break."""
        if len(starts) < 2:
            return text, starts
        kept: list[tuple[str, int]] = []
        for (start, page), (end, _next) in itertools.pairwise([*starts, (len(text), 0)]):
            part = text[start:end]
            if part.strip() and comparable(part) in self.heads:
                self.heads_cut += 1
            elif part.strip() == str(page):
                self.numbers_cut += 1
            else:
                kept.append((part, page))
        if len(kept) == len(starts):
            return text, starts
        rest = ""
        found: list[tuple[int, int]] = []
        for part, page in kept:
            found.append((len(rest), page))
            rest += part
        rest = rest.rstrip()
        return rest, [(min(start, len(rest)), page) for start, page in found]

    def _append(self, text: str, starts: list[tuple[int, int]]) -> None:
        offset = self.length + (1 if self.lines else 0)
        bounds = [*starts, (len(text), 0)]
        for (start, page), (end, _next) in itertools.pairwise(bounds):
            piece = text[start:end]
            if not piece.strip():
                continue
            if page > self.page:
                if self.pieces:
                    self.breaks.extend([offset + start] * (page - self.page))
                else:
                    # Nothing of the section is on the earlier page (a mark before its
                    # "§" at most): it starts on this one.
                    self.page_start = page
                self.page = page
            self.pieces.append(Piece(piece.strip(), self.page))
        if not starts and text.strip():
            self.pieces.append(Piece(text.strip(), self.page))
        self.lines.append(text)
        self.length = offset + len(text)

    def build(self) -> Section:
        title = _tidy(self.title)
        # After the clip, so that a long title keeps it.
        if self.repealed and not _REPEALED.search(title):
            title = f"{title} [Repealed]".strip()
        title = title or "(untitled)"
        return Section(
            key=self.key,
            title=title,
            text="\n".join(self.lines),
            page_start=self.page_start,
            page_end=self.page,
            page_breaks=tuple(self.breaks),
            pieces=tuple(self.pieces),
            in_force=in_force(title),
        )
