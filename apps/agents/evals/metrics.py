"""Scores for the golden sets, as docs/track6/golden-protocols.md defines them.

Retrieval: a hit is an expected section or one of its descendants, so a ranked list that
returns AC 28-301.1.9 for an expected AC 28-301.1 scores, and one that returns AC 28-301
does not. Recall@k and MRR are reported overall and per query kind.

OCR: the character error rate of a page's OCR text against its blind transcription, with
two markers in the transcription. "[?]" is one illegible word: it matches any run of OCR
characters without a space, or nothing, at no cost. "[HW]" is a handwritten span: it
matches any run of OCR characters, or nothing, at no cost. When a marker matches nothing,
the space next to it is not an edit either. The alignment with the fewest edits is used;
among those, the one whose [HW] spans take the fewest OCR characters, which is the
"handwriting noise" the second figure adds.
"""

import re
import unicodedata
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Final

import numpy as np
import numpy.typing as npt

RECALL_AT: Final = (1, 5, 10)


def is_hit(expected: Collection[str], key: str) -> bool:
    """Whether ``key`` is an expected section or one of its descendants."""
    return any(key == wanted or key.startswith(f"{wanted}.") for wanted in expected)


def first_hit(expected: Collection[str], ranked: Sequence[str]) -> int | None:
    """The rank, from 1, of the first hit in ``ranked`` (best first), or None."""
    for rank, key in enumerate(ranked, start=1):
        if is_hit(expected, key):
            return rank
    return None


@dataclass(frozen=True, slots=True)
class RetrievalScore:
    queries: int
    recall: Mapping[int, float]  # k: the share of queries with a hit in the top k
    mrr: float


def score_ranks(ranks: Sequence[int | None], ks: Sequence[int] = RECALL_AT) -> RetrievalScore:
    """Recall@k and the mean reciprocal rank of first hits, None being no hit."""
    if not ranks:
        msg = "no queries to score"
        raise ValueError(msg)
    found = [rank for rank in ranks if rank is not None]
    recall = {k: sum(1 for rank in found if rank <= k) / len(ranks) for k in ks}
    return RetrievalScore(len(ranks), recall, sum(1 / rank for rank in found) / len(ranks))


def score_by_kind(results: Iterable[tuple[str, int | None]]) -> dict[str, RetrievalScore]:
    """Scores per query kind, then over every query under "all"."""
    by_kind: dict[str, list[int | None]] = {}
    for kind, rank in results:
        by_kind.setdefault(kind, []).append(rank)
    scores = {kind: score_ranks(ranks) for kind, ranks in sorted(by_kind.items())}
    scores["all"] = score_ranks([rank for ranks in by_kind.values() for rank in ranks])
    return scores


UNREADABLE: Final = "[?]"
HANDWRITING: Final = "[hw]"  # "[HW]" after casefolding
_MARKER = re.compile(r"\[\?\]|\[hw\]")


def normalise_ocr_text(text: str) -> str:
    """NFKC, casefolded, every run of whitespace one space, trimmed: both sides of a CER."""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


@dataclass(frozen=True, slots=True)
class CerCount:
    """One page's alignment, or the sum of several. A CER sums, never averages, pages."""

    edits: int
    reference_chars: int
    handwriting_chars: int  # OCR characters matched by [HW]
    unreadable_markers: int
    handwriting_markers: int
    pages: int = 1

    @property
    def cer(self) -> float:
        return self.edits / self.reference_chars

    @property
    def cer_with_handwriting_noise(self) -> float:
        return (self.edits + self.handwriting_chars) / self.reference_chars

    def __add__(self, other: "CerCount") -> "CerCount":
        return CerCount(
            self.edits + other.edits,
            self.reference_chars + other.reference_chars,
            self.handwriting_chars + other.handwriting_chars,
            self.unreadable_markers + other.unreadable_markers,
            self.handwriting_markers + other.handwriting_markers,
            self.pages + other.pages,
        )


def total(counts: Iterable[CerCount]) -> CerCount:
    """Every page's edits and reference characters summed."""
    pages = list(counts)
    if not pages:
        msg = "no pages to score"
        raise ValueError(msg)
    result = pages[0]
    for page in pages[1:]:
        result += page
    return result


# A transcription as the alignment reads it: one unit per character, one per marker. A
# marker carries the space next to it, which is free when the marker matches nothing.
@dataclass(frozen=True, slots=True)
class _Char:
    char: str


@dataclass(frozen=True, slots=True)
class _Marker:
    marker: str  # UNREADABLE or HANDWRITING
    space: str | None = None  # "after" or "before": where its free space is


def _units(reference: str) -> list[_Char | _Marker]:
    pieces: list[str] = []
    position = 0
    for found in _MARKER.finditer(reference):
        pieces.extend(reference[position : found.start()])
        pieces.append(found.group())
        position = found.end()
    pieces.extend(reference[position:])

    units: list[_Char | _Marker] = []
    index = 0
    while index < len(pieces):
        piece = pieces[index]
        following = pieces[index + 1] if index + 1 < len(pieces) else None
        after_that = pieces[index + 2] if index + 2 < len(pieces) else None
        if len(piece) > 1 and following == " ":
            units.append(_Marker(piece, space="after"))
            index += 2
        elif len(piece) > 1:
            units.append(_Marker(piece))
            index += 1
        elif piece == " " and following is not None and len(following) > 1 and after_that != " ":
            units.append(_Marker(following, space="before"))
            index += 2
        else:
            units.append(_Char(piece))
            index += 1
    return units


_Row = npt.NDArray[np.int64]


class _Aligner:
    """One OCR text, aligned against a transcription one unit at a time.

    A cell holds edits * big + handwriting characters, so that the smallest cell is the
    alignment with the fewest edits and, among those, the least handwriting noise. Each row
    is the cost of the transcription so far against every prefix of the OCR text.
    """

    def __init__(self, ocr: str) -> None:
        self.codes = np.array([ord(char) for char in ocr], dtype=np.int64)
        self.big = len(ocr) + 1
        self.offsets = np.arange(len(ocr) + 1, dtype=np.int64)
        # The words of the OCR text: a [?] may take OCR[k:j] only within one word.
        spaces = np.concatenate(([0], np.cumsum(self.codes == ord(" "))))
        self.words = spaces.astype(np.int64)

    def start(self) -> _Row:
        return self.offsets * self.big  # every OCR character so far inserted

    def _inserted(self, row: _Row) -> _Row:
        step = self.offsets * self.big
        result: _Row = np.minimum.accumulate(row - step) + step
        return result

    def char(self, row: _Row, char: str, free: _Row | None = None) -> _Row:
        consumed = row + self.big  # the character deleted
        matched = row[:-1] + self.big * (self.codes != ord(char))
        consumed[1:] = np.minimum(consumed[1:], matched)
        if free is not None:
            consumed = np.minimum(consumed, free)
        return self._inserted(consumed)

    def marker(self, row: _Row, marker: str) -> _Row:
        if marker == HANDWRITING:
            absorbed: _Row = np.minimum.accumulate(row - self.offsets) + self.offsets
            return absorbed
        # A [?] stays within a word. Costs in one row differ by less than big * size, so
        # lowering each later word by more than that keeps the running minimum from
        # reaching back across a space.
        far = self.big * (row.size + 1)
        lifted = row - self.words * far
        return self._inserted(np.minimum.accumulate(lifted) + self.words * far)

    def unit(self, row: _Row, unit: _Char | _Marker) -> _Row:
        if isinstance(unit, _Char):
            return self.char(row, unit.char)
        if unit.space == "after":
            return self.char(self.marker(row, unit.marker), " ", free=row)
        if unit.space == "before":
            return np.minimum(self.marker(self.char(row, " "), unit.marker), row)
        return self.marker(row, unit.marker)


def page_cer(ocr: str, transcription: str) -> CerCount:
    """The alignment of one page's OCR text with its transcription."""
    hypothesis = normalise_ocr_text(ocr)
    units = _units(normalise_ocr_text(transcription))
    reference_chars = sum(1 for unit in units if isinstance(unit, _Char))
    if reference_chars == 0:
        msg = "the transcription has no characters to score"
        raise ValueError(msg)
    aligner = _Aligner(hypothesis)
    row = aligner.start()
    for unit in units:
        row = aligner.unit(row, unit)
    edits, handwriting_chars = divmod(int(row[-1]), aligner.big)
    return CerCount(
        edits=edits,
        reference_chars=reference_chars,
        handwriting_chars=handwriting_chars,
        unreadable_markers=sum(
            1 for u in units if isinstance(u, _Marker) and u.marker == UNREADABLE
        ),
        handwriting_markers=sum(
            1 for u in units if isinstance(u, _Marker) and u.marker == HANDWRITING
        ),
    )
