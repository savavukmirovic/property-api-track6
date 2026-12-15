"""``deeds-ocr``: the deed PDFs saved in data/deeds, OCR'd page by page into the corpus
tables. Offline.

    python -m pipelines.corpus.ocr_deeds [--no-dry-run] [--strict]

A deed is saved by hand from ACRIS as data/deeds/<ACRIS document ID>.pdf (ACRIS forbids
automated download; docs/track6/golden-protocols.md). The folder reaches the container
read-only at ``DEEDS_DIR``. For each PDF there:

- its name must be an ACRIS document ID, or it is left out, and said so;
- its lot comes from Track 1's acris_legals: the one BBL ACRIS lists for the document.
  When ACRIS lists none here (the lot was never fetched) or several, the OCR manifest's
  BBL for it is taken (evals/golden/ocr-manifest.json, which ``evals.ocr_manifest``
  writes), if ACRIS does not contradict it. Otherwise the deed is not linked, and not
  OCR'd;
- it is skipped when its row has the file's sha256 and this module's fingerprint. A PDF
  saved again (another sha256) or a new fingerprint replaces the row's file facts and all
  its pages, in one transaction;
- otherwise Docling reads every page with full-page OCR: RapidOCR on onnxruntime, with
  the models its wheel ships (nothing is downloaded), and the layout model from the
  Docling artifacts. A page's text is its text items in reading order, page headers and
  footers and the text inside pictures included, one per line: what a transcription of
  the page holds. Tables are not structured (their cells stay text items in order), so
  no table markup enters the text. The page's OCR score is Docling's (NULL when it has
  none);
- with the OCR escalation on (``AGENTS_VISION_MODEL``, pinned in agents/models.json), a
  page RapidOCR scored below ``AGENTS_OCR_ESCALATE_BELOW``, or not at all, is read again
  by that local vision model, from the page rendered as an image (``page_image``,
  ``agents.llm.read_page_image``). Its reading replaces RapidOCR's only when RapidOCR read
  something and the two agree on at least half the characters (``agrees``): a model that
  describes the page, or reads another one, is not taken. Both readings of an escalated
  page are kept in corpus_page_readings, and corpus_pages.text_source says which one the
  page holds. A reading that fails or is refused leaves RapidOCR's text, and is counted.
  The model, its digest, the threshold, the prompt's version and the rendering are part
  of the fingerprint, so turning the escalation on, or changing it, OCRs the deeds again.

A deed's row and pages stay when its PDF is removed: OCR is batch work, and its result
is kept. Nothing here deletes a code document.

Nothing a deed holds is ever printed: per deed, its page count, OCR scores and time;
a table's refusal is named by its class, SQLSTATE and constraint only, because
PostgreSQL's DETAIL would quote the row. The escalation prints counts only.

Heavy work runs one job at a time (agents/locks.py). corpus-load runs this after the
code documents, under its lock, when given ``--deeds``; ``make deeds-ocr`` runs it alone.
A dry run, the default, OCRs and writes nothing. Exit codes are corpus-load's: 0 when
done, or when the setup is incomplete or the lock is taken, unless ``--strict``; 1 when
a deed fails. Its summary line:

    deeds-ocr: deeds=3 skipped=0 ocr=3 pages_ocr=11 unlinked=0 left_out=0

and, with the escalation on, one more:

    deeds-ocr: escalation glm-ocr:latest below 0.950: asked=2 vision=1 refused=1 failed=0
"""

import agents  # noqa: F401  # the guard first: Docling and onnxruntime read the environment

# isort: split

import argparse
import hashlib
import io
import json
import math
import os
import re
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from importlib import metadata, util
from pathlib import Path
from typing import Final, Protocol

import httpx
import pypdfium2 as pdfium
from docling.datamodel.base_models import ConversionStatus, InputFormat
from docling.datamodel.pipeline_options import OcrMode, PdfPipelineOptions, RapidOcrOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import ContentLayer, DoclingDocument, TextItem
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import DataError, IntegrityError

from agents import llm, ollama
from agents.locks import try_lock
from agents.model_pins import load_pins
from agents.prompts import OCR_VERSION, ocr_prompt
from agents.settings import Settings
from evals.metrics import page_cer
from evals.ocr_manifest import load_manifest as load_ocr_manifest
from pipelines.corpus.manifest import Manifest, artifacts_volume, load_manifest

DEEDS_DIR: Final = Path("/var/lib/agents/deeds")
# A change to how a page's text is read from Docling's document must bump it.
DEED_OCR_VERSION: Final = 1
# The libraries whose versions change what OCR reads from a page. They come from uv.lock,
# so a lock update that moves one OCRs every deed again.
LIBRARIES: Final = (
    "docling",
    "docling-core",
    "docling-ibm-models",
    "docling-parse",
    "onnxruntime",
    "opencv-python-headless",
    "pillow",
    "pypdfium2",
    "rapidocr",
    "torch",
    "torchvision",
    "transformers",
)
# The models the rapidocr wheel ships, in its models folder: PP-OCRv6 small, as Docling
# picks them for English, and the direction classifier.
RAPIDOCR_MODELS: Final = {
    "det": "PP-OCRv6_det_small.onnx",
    "rec": "PP-OCRv6_rec_small.onnx",
    "cls": "ch_ppocr_mobile_v2.0_cls_mobile.onnx",
}
ACRIS_ID: Final = re.compile(r"(?:[0-9]{16}|FT_[0-9]{13})")
LAYERS: Final = frozenset({ContentLayer.BODY, ContentLayer.FURNITURE})

_SELECT_DEEDS: Final = text(
    """
    SELECT acris_document_id, sha256, fingerprint, bbl
    FROM corpus_documents WHERE kind = 'deed'
    """
)
_LEGALS: Final = text(
    "SELECT DISTINCT bbl FROM acris_legals WHERE document_id = :document_id ORDER BY bbl"
)
_UPSERT_DEED: Final = text(
    """
    INSERT INTO corpus_documents (kind, sha256, page_count, fingerprint, acris_document_id, bbl)
    VALUES ('deed', :sha256, :page_count, :fingerprint, :acris_document_id, :bbl)
    ON CONFLICT (acris_document_id) DO UPDATE SET
        sha256 = EXCLUDED.sha256,
        page_count = EXCLUDED.page_count,
        fingerprint = EXCLUDED.fingerprint,
        bbl = EXCLUDED.bbl,
        loaded_at = now()
    WHERE corpus_documents.kind = 'deed'
    RETURNING id
    """
)
_DELETE_PAGES: Final = text("DELETE FROM corpus_pages WHERE document_id = :document_id")
_INSERT_PAGE: Final = text(
    """
    INSERT INTO corpus_pages (document_id, page, text, ocr_score, text_source)
    VALUES (:document_id, :page, :text, :ocr_score, :text_source)
    """
)
_INSERT_READING: Final = text(
    """
    INSERT INTO corpus_page_readings (document_id, page, engine, model, text, ocr_score)
    VALUES (:document_id, :page, :engine, :model, :text, :ocr_score)
    """
)
# The escalation's reading is taken only when RapidOCR's text, scored against it, has a
# CER of at most this: the two agree on at least half the characters.
MAX_DISAGREEMENT: Final = 0.5
# Temperature 0 leaves little to the seed; it is fixed all the same.
VISION_SEED: Final = 20_261_212
# One page on a CPU can take minutes.
VISION_TIMEOUT: Final = 900.0
_UPDATE_LOT: Final = text(
    "UPDATE corpus_documents SET bbl = :bbl WHERE kind = 'deed' AND acris_document_id = :id"
)


class DeedError(RuntimeError):
    """A deed could not be read into pages."""


def deeds_volume() -> Path:
    """The folder of the deed PDFs: ``DEEDS_DIR``, or the mount's."""
    return Path(os.environ.get("DEEDS_DIR") or DEEDS_DIR)


def rapidocr_models() -> dict[str, Path]:
    """The paths of the models the rapidocr wheel ships, without importing it."""
    spec = util.find_spec("rapidocr")
    if spec is None or spec.origin is None:
        raise DeedError("rapidocr is not installed")
    folder = Path(spec.origin).parent / "models"
    return {role: folder / name for role, name in RAPIDOCR_MODELS.items()}


def ocr_options() -> RapidOcrOptions:
    models = rapidocr_models()
    return RapidOcrOptions(
        mode=OcrMode.FULL_PAGE,
        backend="onnxruntime",
        lang=["en"],
        det_model_path=str(models["det"]),
        rec_model_path=str(models["rec"]),
        cls_model_path=str(models["cls"]),
    )


def pipeline_options(artifacts_dir: Path | None = None) -> PdfPipelineOptions:
    """Docling's options for a deed: every page OCR'd in full, no table structure, no
    remote service. The others are Docling's defaults, which move only with its
    version."""
    return PdfPipelineOptions(
        artifacts_path=artifacts_dir,
        do_ocr=True,
        do_table_structure=False,
        enable_remote_services=False,
        ocr_options=ocr_options(),
    )


def fingerprint(manifest: Manifest, escalation: "Escalation | None" = None) -> str:
    """What shapes a deed's pages, as one line of JSON: the libraries, the layout model,
    the OCR options that change what is read, how text is taken from Docling's document,
    and the escalation when it is on (with it off, the fingerprint is what it was before
    the escalation existed). Model paths are left out: the rapidocr version names the
    models."""
    options = pipeline_options()
    ocr = ocr_options()
    layout = manifest.artifacts.layout
    shaped: dict[str, object] = {"escalation": escalation.describe()} if escalation else {}
    return json.dumps(
        {
            **shaped,
            "libraries": {name: metadata.version(name) for name in LIBRARIES},
            "layout": f"{layout.repo}@{layout.revision}",
            "conversion": {
                "ocr": options.do_ocr,
                "tables": options.do_table_structure,
                "mode": ocr.mode.value,
                "backend": str(ocr.backend),
                "lang": list(ocr.lang),
                "model_size": ocr.model_size,
                "text_score": ocr.text_score,
                "scale": ocr.scale,
                "detect_orientation": ocr.detect_orientation,
                "models": sorted(RAPIDOCR_MODELS.values()),
            },
            "text": {"version": DEED_OCR_VERSION},
        },
        sort_keys=True,
        separators=(",", ":"),
    )


@dataclass(frozen=True, slots=True)
class OcrPage:
    page: int  # from 1, the page's place in the PDF
    text: str
    score: float | None  # Docling's OCR score, 0 to 1
    source: str = "rapidocr"  # or "vision": the escalation's reading


# A page's reading by the vision model. Raises DeedError when there is none.
PageReader = Callable[[Path, int], str]


@dataclass(frozen=True, slots=True)
class Escalation:
    """Pages RapidOCR scored below ``below``, or not at all, read again by ``model``."""

    model: str  # an Ollama tag
    digest: str  # its pinned digest, "sha256:..."
    below: float
    read: PageReader

    def describe(self) -> dict[str, object]:
        """What the escalation changes in a deed's pages, for the fingerprint."""
        return {
            "model": f"{self.model}@{self.digest}",
            "below": self.below,
            "prompt": OCR_VERSION,
            "render": {"dpi": RENDER_DPI, "max_side": MAX_IMAGE_SIDE},
            "seed": VISION_SEED,
            "max_disagreement": MAX_DISAGREEMENT,
        }

    @property
    def recorded(self) -> str:
        """The model as corpus_page_readings keeps it, as reports keep theirs."""
        return f"ollama/{self.model}@{self.digest}"

    def wanted(self, page: OcrPage) -> bool:
        return page.score is None or page.score < self.below


def agrees(vision: str, rapidocr: str) -> bool:
    """Whether the vision reading may replace RapidOCR's: RapidOCR read something, and
    its text scored against the vision reading has a CER of at most
    ``MAX_DISAGREEMENT``."""
    if not rapidocr.strip() or not vision.strip():
        return False
    return page_cer(rapidocr, vision).cer <= MAX_DISAGREEMENT


def page_text(document: DoclingDocument, page: int) -> str:
    """A page's text: its text items in reading order, one per line."""
    lines = [
        item.text.strip()
        for item, _ in document.iterate_items(
            page_no=page, included_content_layers=set(LAYERS), traverse_pictures=True
        )
        if isinstance(item, TextItem) and item.text.strip()
    ]
    return "\n".join(lines)


def ocr_score(value: float | None) -> float | None:
    """Docling's score as corpus_pages takes it: NULL for none or NaN, else 0 to 1."""
    if value is None or not math.isfinite(value):
        return None
    return min(1.0, max(0.0, float(value)))


# How a page reaches the vision model: rendered at RENDER_DPI, then scaled down so its
# longer side is at most MAX_IMAGE_SIDE pixels, in grey, as PNG.
RENDER_DPI: Final = 200
MAX_IMAGE_SIDE: Final = 1600


def page_image(path: Path, page: int) -> bytes:
    """Page ``page`` (from 1) of the PDF as a grey PNG, for the vision model."""
    try:
        document = pdfium.PdfDocument(path)
    except pdfium.PdfiumError as error:
        raise DeedError(f"not a PDF pdfium can open: {error}") from error
    try:
        image = document[page - 1].render(scale=RENDER_DPI / 72, grayscale=True).to_pil()
    finally:
        document.close()
    image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
    buffer = io.BytesIO()
    image.convert("L").save(buffer, "PNG")
    return buffer.getvalue()


def pdf_pages(path: Path) -> int:
    """The page count, from the PDF's structure."""
    try:
        document = pdfium.PdfDocument(path)
    except pdfium.PdfiumError as error:
        raise DeedError(f"not a PDF pdfium can open: {error}") from error
    try:
        return len(document)
    finally:
        document.close()


class DeedTools(Protocol):
    """What OCR needs besides the database. Tests pass their own."""

    def problems(self) -> list[str]:
        """What stops OCR now."""
        ...

    def ocr(self, path: Path) -> list[OcrPage]: ...


class LocalDeedTools:
    """Docling with RapidOCR, made when first needed."""

    def __init__(self, manifest: Manifest, artifacts_dir: Path) -> None:
        self._manifest = manifest
        self._artifacts_dir = artifacts_dir
        self._converter: DocumentConverter | None = None

    def problems(self) -> list[str]:
        layout = self._manifest.artifacts.layout
        found = []
        if missing := layout.missing_files(self._artifacts_dir):
            found.append(f"layout: not as pinned in {self._artifacts_dir}: {', '.join(missing)}")
        try:
            models = rapidocr_models()
        except DeedError as error:
            return [*found, str(error)]
        found.extend(
            f"RapidOCR: {path.name} is not in the rapidocr wheel"
            for path in models.values()
            if not path.is_file()
        )
        return found

    def ocr(self, path: Path) -> list[OcrPage]:
        if self._converter is None:
            options = pipeline_options(self._artifacts_dir)
            self._converter = DocumentConverter(
                format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
            )
            self._converter.initialize_pipeline(InputFormat.PDF)
        result = self._converter.convert(path, raises_on_error=False)
        if result.status is not ConversionStatus.SUCCESS:
            errors = "; ".join(error.error_message for error in result.errors)
            raise DeedError(f"Docling: {result.status.value}: {errors}"[:500])
        expected = pdf_pages(path)
        read = sorted(result.document.pages)
        if read != list(range(1, expected + 1)):
            raise DeedError(f"Docling read pages {read[:3]}..., the PDF has {expected}")
        scores = result.confidence.pages
        return [
            OcrPage(
                page,
                page_text(result.document, page),
                ocr_score(scores[page].ocr_score if page in scores else None),
            )
            for page in read
        ]


@dataclass
class DeedSummary:
    deeds: int = 0
    skipped: int = 0
    ocr: int = 0
    pages_ocr: int = 0
    unlinked: int = 0
    left_out: int = 0

    def line(self) -> str:
        counts = " ".join(f"{name}={value}" for name, value in vars(self).items())
        return f"deeds-ocr: {counts}"


@dataclass
class EscalationSummary:
    model: str
    below: float
    asked: int = 0  # pages scored below the threshold, or not scored
    vision: int = 0  # pages that now hold the vision reading
    refused: int = 0  # readings that did not agree with RapidOCR's
    failed: int = 0  # pages the model gave no reading of

    def line(self) -> str:
        return (
            f"deeds-ocr: escalation {self.model} below {self.below:.3f}: asked={self.asked} "
            f"vision={self.vision} refused={self.refused} failed={self.failed}"
        )


@dataclass
class DeedResult:
    summary: DeedSummary = field(default_factory=DeedSummary)
    escalation: EscalationSummary | None = None
    # What stops OCR, and the deeds that cannot be linked or are misnamed.
    incomplete: list[str] = field(default_factory=list)
    # Deeds that failed, with the reason.
    failures: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class _Deed:
    document_id: str
    path: Path
    sha256: str
    bbl: str


Say = Callable[[str], None]


def recorded_lots() -> dict[str, str]:
    """The OCR manifest's lot for each deed it lists."""
    return {entry.document_id: entry.bbl for entry in load_ocr_manifest().documents}


def lot(
    connection: Connection, document_id: str, recorded: Mapping[str, str]
) -> tuple[str | None, str]:
    """The deed's BBL, and where it came from or why there is none."""
    with connection.begin():
        legals = [row[0] for row in connection.execute(_LEGALS, {"document_id": document_id})]
    named = recorded.get(document_id)
    if len(legals) == 1:
        return legals[0], "ACRIS"
    if named is not None and (not legals or named in legals):
        return named, "the OCR manifest"
    if legals:
        return None, (
            f"ACRIS lists {len(legals)} lots for it; record its lot in the OCR manifest "
            "(python -m evals.ocr_manifest --bbl ...)"
        )
    return None, (
        "no lot: ACRIS legals for it are not in the database (open its lot in the app, "
        "online) and the OCR manifest does not list it"
    )


def refusal(error: IntegrityError | DataError) -> str:
    """A table's refusal, without the row it quotes."""
    original = error.orig
    diag = getattr(original, "diag", None)
    constraint = getattr(diag, "constraint_name", None) or "none"
    state = getattr(original, "sqlstate", None) or "unknown"
    return f"refused by the database: {type(original).__name__} (SQLSTATE {state}, {constraint})"


def run(
    connection: Connection,
    manifest: Manifest,
    tools: DeedTools,
    *,
    deeds_dir: Path,
    dry_run: bool,
    recorded: Mapping[str, str],
    say: Say = print,
    escalation: Escalation | None = None,
) -> DeedResult:
    """OCR what needs it. The caller holds the heavy-work lock."""
    result = DeedResult()
    if escalation is not None:
        result.escalation = EscalationSummary(escalation.model, escalation.below)
    if not deeds_dir.is_dir():
        say(f"deeds-ocr: no deeds folder at {deeds_dir} (make env creates data/deeds)")
        return result
    files = sorted(
        path for path in deeds_dir.iterdir() if path.is_file() and path.suffix.lower() == ".pdf"
    )
    result.summary.deeds = len(files)
    with connection.begin():
        stored = {row.acris_document_id: row for row in connection.execute(_SELECT_DEEDS)}
    current = fingerprint(manifest, escalation)
    todo: list[_Deed] = []
    for path in files:
        if not ACRIS_ID.fullmatch(path.stem):
            result.summary.left_out += 1
            result.incomplete.append(f"{path.name}: not named <ACRIS document ID>.pdf")
            say(f"deeds-ocr: {path.name}: left out: not named <ACRIS document ID>.pdf")
            continue
        document_id = path.stem
        bbl, source = lot(connection, document_id, recorded)
        if bbl is None:
            result.summary.unlinked += 1
            result.incomplete.append(f"{document_id}: {source}")
            say(f"deeds-ocr: {document_id}: not linked: {source}")
            continue
        sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
        row = stored.get(document_id)
        if row is not None and (row.sha256, row.fingerprint) == (sha256, current):
            result.summary.skipped += 1
            moved = ""
            if row.bbl != bbl:
                moved = f"; lot {row.bbl} -> {bbl} ({source})"
                if not dry_run:
                    with connection.begin():
                        connection.execute(_UPDATE_LOT, {"bbl": bbl, "id": document_id})
            say(f"deeds-ocr: {document_id}: OCR'd already{moved}")
            continue
        todo.append(_Deed(document_id, path, sha256, bbl))
    if todo:
        problems = tools.problems()
        if problems:
            result.incomplete.extend(problems)
            for problem in problems:
                say(f"deeds-ocr: not ready: {problem}")
            todo = []
    for deed in todo:
        try:
            _ocr(connection, tools, deed, current, result, dry_run, say, escalation)
        except DeedError as error:
            result.failures.append(f"{deed.document_id}: {error}")
            say(f"deeds-ocr: {deed.document_id}: not OCR'd: {error}")
        except (IntegrityError, DataError) as error:
            result.failures.append(f"{deed.document_id}: {refusal(error)}")
            say(f"deeds-ocr: {deed.document_id}: not written: {refusal(error)}")
    return result


def _ocr(
    connection: Connection,
    tools: DeedTools,
    deed: _Deed,
    current: str,
    result: DeedResult,
    dry_run: bool,
    say: Say,
    escalation: Escalation | None = None,
) -> None:
    started = time.monotonic()
    say(f"deeds-ocr: {deed.document_id}: OCR, lot {deed.bbl}")
    pages = tools.ocr(deed.path)
    if not pages or [page.page for page in pages] != list(range(1, len(pages) + 1)):
        raise DeedError("the pages read are not numbered from 1, in order")
    readings: list[OcrPage] = []
    if escalation is not None and result.escalation is not None:
        pages, readings = _escalate(deed, pages, escalation, result.escalation)
    result.summary.ocr += 1
    result.summary.pages_ocr += len(pages)
    scores = [page.score for page in pages if page.score is not None]
    scored = (
        f"OCR score mean {sum(scores) / len(scores):.3f}, lowest {min(scores):.3f}"
        if scores
        else "no OCR score"
    )
    empty = sum(1 for page in pages if not page.text)
    say(
        f"deeds-ocr: {deed.document_id}: {len(pages)} pages ({empty} without text), "
        f"{scored}, {time.monotonic() - started:.0f} s"
    )
    if dry_run:
        say(f"deeds-ocr: {deed.document_id}: dry run, nothing written")
        return
    with connection.begin():
        document_id = connection.execute(
            _UPSERT_DEED,
            {
                "sha256": deed.sha256,
                "page_count": len(pages),
                "fingerprint": current,
                "acris_document_id": deed.document_id,
                "bbl": deed.bbl,
            },
        ).scalar_one_or_none()
        if document_id is None:
            raise DeedError("its ACRIS document ID is held by a row that is not a deed")
        connection.execute(_DELETE_PAGES, {"document_id": document_id})
        connection.execute(
            _INSERT_PAGE,
            [
                {
                    "document_id": document_id,
                    "page": page.page,
                    "text": page.text,
                    "ocr_score": page.score,
                    "text_source": page.source,
                }
                for page in pages
            ],
        )
        if readings:
            connection.execute(
                _INSERT_READING,
                [
                    {
                        "document_id": document_id,
                        "page": reading.page,
                        "engine": reading.source,
                        "model": escalation.recorded
                        if reading.source == "vision" and escalation
                        else None,
                        "text": reading.text,
                        "ocr_score": reading.score,
                    }
                    for reading in readings
                ],
            )
    say(f"deeds-ocr: {deed.document_id}: written")


def _escalate(
    deed: _Deed, pages: list[OcrPage], escalation: Escalation, summary: EscalationSummary
) -> tuple[list[OcrPage], list[OcrPage]]:
    """The pages with the vision reading where it is taken, and both readings of each
    page it was taken for."""
    chosen: list[OcrPage] = []
    readings: list[OcrPage] = []
    for page in pages:
        if not escalation.wanted(page):
            chosen.append(page)
            continue
        summary.asked += 1
        try:
            reading = escalation.read(deed.path, page.page)
        except DeedError:
            summary.failed += 1
            chosen.append(page)
            continue
        if not agrees(reading, page.text):
            summary.refused += 1
            chosen.append(page)
            continue
        summary.vision += 1
        vision = OcrPage(page.page, reading.strip(), page.score, source="vision")
        chosen.append(vision)
        readings.extend((page, vision))
    return chosen, readings


class VisionReader:
    """Reads a page with the vision model on the stack's Ollama. Before its first page
    it unloads whatever else the server holds, so the two never share the memory."""

    def __init__(self, http: httpx.Client, model: str) -> None:
        self._http = http
        self._model = model
        self.used = False

    def __call__(self, path: Path, page: int) -> str:
        try:
            if not self.used:
                for loaded in ollama.loaded_models(self._http):
                    if loaded.name != self._model:
                        ollama.unload(self._http, loaded.name)
                self.used = True
            image = page_image(path, page)
            return llm.read_page_image(
                self._http, self._model, image, prompt=ocr_prompt(self._model), seed=VISION_SEED
            ).text
        except (llm.PageReadError, ollama.OllamaError) as error:
            # The class only: Ollama's message is safe, but a reading is never printed.
            raise DeedError(f"vision model: {type(error).__name__}") from error


def escalation_problems(http: httpx.Client, model: str) -> list[str]:
    """What stops the escalation with ``model``: not pinned as a chat or vision model, or
    not on the server's disk with its pinned digest."""
    pin = load_pins().get(model)
    if pin is None or pin.role == "embedding":
        return [f"vision model {model} is not pinned as a vision model in agents/models.json"]
    try:
        local = {found.name: found.digest for found in ollama.local_models(http)}
    except ollama.OllamaError as error:
        return [f"vision model: Ollama unreachable: {type(error).__name__}"]
    if local.get(model) != pin.hex:
        return [f"vision model {model} is not on the server's disk as pinned (make models-pull)"]
    return []


def report(result: DeedResult, *, dry_run: bool, say: Say = print) -> None:
    say(result.summary.line())
    if result.escalation is not None:
        say(result.escalation.line())
    if result.failures:
        say(f"deeds-ocr: failed: {'; '.join(result.failures)}")
    if result.incomplete:
        say(f"deeds-ocr: incomplete: {'; '.join(result.incomplete)}")
    if dry_run and result.summary.ocr:
        say("deeds-ocr: dry run: nothing written (--no-dry-run writes)")


def exit_code(result: DeedResult, *, strict: bool) -> int:
    if result.failures:
        return 1
    return 1 if strict and result.incomplete else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OCR the deed PDFs into the corpus tables")
    parser.add_argument(
        "--dry-run",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="OCR, but write nothing (default: true)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 when the setup is incomplete, a deed is not linked or misnamed, or "
        "another job holds the lock",
    )
    args = parser.parse_args(argv)
    settings = Settings()
    manifest = load_manifest()
    # Parameters stay out of error messages; a refusal is named by refusal() only.
    engine = create_engine(settings.database_url, hide_parameters=True)
    http = ollama.client(settings, timeout=VISION_TIMEOUT)
    model = settings.agents_vision_model
    reader = VisionReader(http, model) if model else None
    try:
        escalation = None
        if reader is not None:
            if problems := escalation_problems(http, model):
                print(f"deeds-ocr: not ready: {'; '.join(problems)}")
                return 1 if args.strict else 0
            escalation = Escalation(
                model,
                load_pins()[model].digest,
                settings.agents_ocr_escalate_below,
                reader,
            )
        with engine.connect() as connection, try_lock(connection) as taken:
            if not taken:
                print("deeds-ocr: deferred: worker busy (another job holds the lock)")
                return 1 if args.strict else 0
            result = run(
                connection,
                manifest,
                LocalDeedTools(manifest, artifacts_volume()),
                deeds_dir=deeds_volume(),
                dry_run=args.dry_run,
                recorded=recorded_lots(),
                escalation=escalation,
            )
    finally:
        if reader is not None and reader.used:
            try:
                ollama.unload(http, model)
            except ollama.OllamaError as error:
                print(f"deeds-ocr: the vision model stayed loaded: {type(error).__name__}")
        http.close()
        engine.dispose()
    report(result, dry_run=args.dry_run)
    return exit_code(result, strict=args.strict)


if __name__ == "__main__":
    sys.exit(main())
