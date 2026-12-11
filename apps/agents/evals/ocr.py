"""OCR on the golden set: the character error rate of deed pages against their blind
transcriptions, as docs/track6/golden-protocols.md defines it.

Run in the stack, after ``make deeds-ocr`` (``make eval-ocr``):

    python -m evals.ocr

It reads
- the OCR manifest (evals/golden/ocr-manifest.json): each deed's sha256 and pages;
- the transcriptions, read-only at ``GOLDEN_OCR_DIR``: data/golden/ocr/<document
  ID>/p<NN>.txt, NN being the page's place in the PDF from 01;
- each deed's OCR text, from corpus_pages.

A deed is scored only when its row has the manifest's sha256: a transcription belongs to
the file it was typed from, and a PDF saved again can renumber its pages. Each page's
CER comes from evals.metrics.page_cer; a deed's and the overall figure sum edits and
reference characters over pages, never average page CERs. With fewer than
``MIN_PAGES`` pages the figures are marked pending: the protocol reports no CER below
that.

Only numbers are printed: per deed its pages, reference characters, markers, CER, CER
with handwriting noise, and the lowest image resolution of its scored pages; the same
overall; then ``eval-json:`` lines. Never a page's text, OCR'd or typed.

It exits 1 when something stops a deed from being scored as the protocol says (a sha256
that differs, a page not OCR'd, a misnamed or empty transcription), 0 otherwise, also
before anything is transcribed.
"""

import argparse
import json
import os
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from sqlalchemy import Connection, create_engine, text

from agents.settings import Settings
from evals.metrics import CerCount, page_cer, total
from evals.ocr_manifest import DeedDocument, OcrManifest, load_manifest

GOLDEN_OCR_DIR: Final = Path("/var/lib/agents/golden-ocr")
MIN_PAGES: Final = 10
_PAGE_FILE: Final = re.compile(r"p([0-9]{2,})\.txt")

_DEED: Final = text(
    "SELECT id, sha256 FROM corpus_documents WHERE kind = 'deed' AND acris_document_id = :id"
)
_PAGES: Final = text(
    "SELECT page, text FROM corpus_pages WHERE document_id = :id AND page = ANY(:pages)"
)


def golden_volume() -> Path:
    """The transcriptions' folder: ``GOLDEN_OCR_DIR``, or the mount's."""
    return Path(os.environ.get("GOLDEN_OCR_DIR") or GOLDEN_OCR_DIR)


@dataclass(frozen=True, slots=True)
class DeedScore:
    document_id: str
    count: CerCount
    lowest_ppi: int | None  # of the scored pages' images; None: no image


@dataclass
class Report:
    deeds: list[DeedScore] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    untranscribed: list[str] = field(default_factory=list)  # deeds with no page typed

    def overall(self) -> CerCount | None:
        return total(deed.count for deed in self.deeds) if self.deeds else None


def transcriptions(folder: Path, deed: DeedDocument) -> tuple[dict[int, Path], list[str]]:
    """The deed's transcribed pages by number, and what is wrong in its folder."""
    pages: dict[int, Path] = {}
    problems: list[str] = []
    if not folder.is_dir():
        return pages, problems
    for path in sorted(folder.iterdir()):
        found = _PAGE_FILE.fullmatch(path.name)
        if found is None or not path.is_file():
            problems.append(f"{deed.document_id}/{path.name}: not a page file (p<NN>.txt)")
            continue
        page = int(found.group(1))
        if not 1 <= page <= len(deed.pages):
            problems.append(f"{deed.document_id}/{path.name}: the PDF has {len(deed.pages)} pages")
            continue
        pages[page] = path
    return pages, problems


def score(connection: Connection, manifest: OcrManifest, golden_dir: Path) -> Report:
    report = Report()
    for deed in manifest.documents:
        typed, problems = transcriptions(golden_dir / deed.document_id, deed)
        report.problems.extend(problems)
        if not typed:
            report.untranscribed.append(deed.document_id)
            continue
        row = connection.execute(_DEED, {"id": deed.document_id}).one_or_none()
        if row is None:
            report.problems.append(f"{deed.document_id}: not OCR'd yet (make deeds-ocr)")
            continue
        if row.sha256 != deed.sha256:
            report.problems.append(
                f"{deed.document_id}: OCR'd from sha256 {row.sha256[:12]}, the manifest pins "
                f"{deed.sha256[:12]}: its transcriptions belong to the pinned file"
            )
            continue
        ocr: dict[int, str] = {
            int(page): str(page_text)
            for page, page_text in connection.execute(
                _PAGES, {"id": row.id, "pages": sorted(typed)}
            )
        }
        counts: list[CerCount] = []
        for page, path in sorted(typed.items()):
            if page not in ocr:
                report.problems.append(f"{deed.document_id}: page {page} has no OCR row")
                continue
            try:
                counts.append(page_cer(ocr[page], path.read_text(encoding="utf-8")))
            except ValueError as error:
                report.problems.append(f"{deed.document_id}/{path.name}: {error}")
            except UnicodeDecodeError:
                report.problems.append(f"{deed.document_id}/{path.name}: not UTF-8 text")
        if counts:
            resolutions = [
                facts.ppi for facts in deed.pages if facts.page in typed and facts.ppi is not None
            ]
            report.deeds.append(
                DeedScore(deed.document_id, total(counts), min(resolutions, default=None))
            )
    return report


def _figures(count: CerCount) -> str:
    return (
        f"pages={count.pages} reference_chars={count.reference_chars} "
        f"unreadable_markers={count.unreadable_markers} "
        f"handwriting_markers={count.handwriting_markers} cer={count.cer:.4f} "
        f"cer_with_handwriting_noise={count.cer_with_handwriting_noise:.4f}"
    )


def _record(name: str, count: CerCount, **extra: object) -> dict[str, object]:
    return {
        "deed": name,
        "pages": count.pages,
        "reference_chars": count.reference_chars,
        "edits": count.edits,
        "handwriting_chars": count.handwriting_chars,
        "unreadable_markers": count.unreadable_markers,
        "handwriting_markers": count.handwriting_markers,
        "cer": round(count.cer, 6),
        "cer_with_handwriting_noise": round(count.cer_with_handwriting_noise, 6),
        **extra,
    }


def lines(report: Report) -> list[str]:
    """What the eval prints, without its prefix."""
    out = [f"problem: {problem}" for problem in report.problems]
    if report.untranscribed:
        out.append(f"no page transcribed: {', '.join(report.untranscribed)}")
    out += [
        f"{deed.document_id}: {_figures(deed.count)} lowest_ppi={deed.lowest_ppi}"
        for deed in report.deeds
    ]
    overall = report.overall()
    if overall is None:
        out.append("overall: nothing to score yet")
    else:
        pending = f" (pending: fewer than {MIN_PAGES} pages)" if overall.pages < MIN_PAGES else ""
        out.append(f"overall: {_figures(overall)}{pending}")
    return out


def json_lines(report: Report) -> list[str]:
    records = [
        _record(deed.document_id, deed.count, lowest_ppi=deed.lowest_ppi) for deed in report.deeds
    ]
    overall = report.overall()
    if overall is not None:
        records.append(_record("overall", overall, pending=overall.pages < MIN_PAGES))
    return [json.dumps(record, sort_keys=True) for record in records]


def main(argv: Sequence[str] | None = None) -> int:
    argparse.ArgumentParser(
        prog="python -m evals.ocr",
        description="CER of the deed OCR against the blind transcriptions (deeds OCR'd).",
    ).parse_args(argv)
    manifest = load_manifest()
    settings = Settings()
    engine = create_engine(settings.database_url, hide_parameters=True)
    try:
        with engine.connect().execution_options(
            isolation_level="REPEATABLE READ", postgresql_readonly=True
        ) as connection:
            report = score(connection, manifest, golden_volume())
    finally:
        engine.dispose()
    for line in lines(report):
        print(f"eval-ocr: {line}")
    for line in json_lines(report):
        print(f"eval-json: {line}")
    return 1 if report.problems else 0


if __name__ == "__main__":
    sys.exit(main())
