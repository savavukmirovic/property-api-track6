"""OCR escalation: which local vision model, if any, reads a scanned page better than
RapidOCR, and below which OCR score it is worth asking.

Run in the stack (``make eval-ocr-vision``), Ollama up, the candidates pulled:

    python -m evals.ocr_vision [--models TAG ...]

It works on the synthetic test document only (evals/synthetic_ocr.py), never on a deed:
the document is written to a temporary folder, RapidOCR reads it through the deed OCR
path (``LocalDeedTools``), and each candidate reads every page image the way the
escalation would (``ocr_deeds.page_image``, ``llm.read_page_image``). Each reading is
scored against the exact transcription with ``evals.metrics.page_cer``, the CER
``make eval-ocr`` reports.

It prints numbers only, as the other evals do:

- per page: its resolution, RapidOCR's score and CER, and each model's CER and seconds;
- per engine: CER over all pages (edits summed, never page CERs averaged), seconds per
  page, and pages it gave no reading of;
- per threshold: the CER of the document when the pages RapidOCR scored below it are
  read by the model instead, and how many pages that is;
- the same as ``eval-json:`` lines.

A reading that fails (no text, cut at the limit, an error) counts as an empty page: every
reference character an edit. The candidates run one after the other, each unloaded
after, so two never share the memory.

This measures typed text through simulated scan damage; it says nothing about real ACRIS
deeds (docs/track6/evaluation.md keeps the two apart). Run it on real deeds' transcribed
pages before trusting a threshold there.
"""

import agents  # noqa: F401  # the guard first: Docling and onnxruntime read the environment

# isort: split

import argparse
import json
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

import httpx

from agents import llm, ollama
from agents.model_pins import load_pins
from agents.prompts import OCR_VERSION, ocr_prompt
from agents.settings import Settings
from evals.metrics import CerCount, page_cer, total
from evals.synthetic_ocr import DOCUMENT_ID, PAGES, generate
from pipelines.corpus.manifest import artifacts_volume, load_manifest
from pipelines.corpus.ocr_deeds import LocalDeedTools, OcrPage, page_image

SEED: Final = 20_261_212
RAPIDOCR: Final = "rapidocr"
# A page of the synthetic document can take minutes on a CPU.
READ_TIMEOUT: Final = 1200.0


@dataclass(frozen=True, slots=True)
class PageScore:
    count: CerCount
    seconds: float | None = None
    failed: bool = False


@dataclass
class Engine:
    name: str
    pages: dict[int, PageScore] = field(default_factory=dict)

    def overall(self) -> CerCount:
        return total(score.count for score in self.pages.values())

    def seconds_per_page(self) -> float | None:
        timed = [score.seconds for score in self.pages.values() if score.seconds is not None]
        return sum(timed) / len(timed) if timed else None

    def failures(self) -> int:
        return sum(score.failed for score in self.pages.values())


def transcription(page: int) -> str:
    return PAGES[page - 1].transcription


def rapidocr(pages: Sequence[OcrPage]) -> Engine:
    engine = Engine(RAPIDOCR)
    for page in pages:
        engine.pages[page.page] = PageScore(page_cer(page.text, transcription(page.page)))
    return engine


def read_with(http: httpx.Client, model: str, pdf: Path, count: int) -> Engine:
    """Every page of ``pdf`` read by ``model``."""
    engine = Engine(model)
    for page in range(1, count + 1):
        image = page_image(pdf, page)
        try:
            reading = llm.read_page_image(http, model, image, prompt=ocr_prompt(model), seed=SEED)
        except (llm.PageReadError, ollama.OllamaError) as error:
            print(f"eval-ocr-vision: {model}: page {page}: no reading: {type(error).__name__}")
            engine.pages[page] = PageScore(page_cer("", transcription(page)), failed=True)
            continue
        engine.pages[page] = PageScore(
            page_cer(reading.text, transcription(page)), seconds=reading.seconds
        )
        print(
            f"eval-ocr-vision: {model}: page {page}: CER "
            f"{engine.pages[page].count.cer:.3f}, {reading.seconds:.0f} s, "
            f"{reading.output_tokens} tokens",
            flush=True,
        )
    return engine


def thresholds(scores: dict[int, float | None]) -> list[float]:
    """Every cut that escalates a different set of pages: each distinct score, then one
    above them all (every page)."""
    known = sorted({score for score in scores.values() if score is not None})
    return [*known, 1.01] if known else [1.01]


def escalated(
    base: Engine, model: Engine, scores: dict[int, float | None], below: float
) -> tuple[CerCount, int]:
    """The document's CER when pages scored below ``below`` (or not scored) are read by
    ``model``, and how many pages that is."""
    counts = []
    moved = 0
    for page, score in base.pages.items():
        if scores.get(page) is None or (scores[page] or 0.0) < below:
            counts.append(model.pages[page].count)
            moved += 1
        else:
            counts.append(score.count)
    return total(counts), moved


def lines(
    base: Engine, models: Sequence[Engine], scores: dict[int, float | None], ppi: dict[int, int]
) -> list[str]:
    out = [f"eval-ocr-vision: document {DOCUMENT_ID} (synthetic), {len(base.pages)} pages"]
    head = "page  ppi  score  rapidocr" + "".join(f"  {m.name} (s)" for m in models)
    out.append(head)
    for page in sorted(base.pages):
        score = scores.get(page)
        cells = [
            f"{page:>4}",
            f"{ppi.get(page, 0):>4}",
            f"{score:.3f}" if score is not None else "  n/a",
            f"{base.pages[page].count.cer:>8.3f}",
        ]
        for model in models:
            got = model.pages[page]
            seconds = f"{got.seconds:.0f}" if got.seconds is not None else "failed"
            cells.append(f"  {got.count.cer:.3f} ({seconds})")
        out.append("  ".join(cells))
    for engine in [base, *models]:
        overall = engine.overall()
        per_page = engine.seconds_per_page()
        timing = f", {per_page:.0f} s per page" if per_page is not None else ""
        out.append(
            f"eval-ocr-vision: {engine.name}: CER {overall.cer:.3f} "
            f"({overall.edits} edits / {overall.reference_chars} characters){timing}, "
            f"{engine.failures()} pages without a reading"
        )
    for model in models:
        for below in thresholds(scores):
            count, moved = escalated(base, model, scores, below)
            out.append(
                f"eval-ocr-vision: {model.name} below {below:.3f}: {moved} pages escalated, "
                f"document CER {count.cer:.3f}"
            )
    return out


def json_lines(
    base: Engine, models: Sequence[Engine], scores: dict[int, float | None]
) -> list[str]:
    records: list[dict[str, object]] = []
    for engine in [base, *models]:
        overall = engine.overall()
        records.append(
            {
                "engine": engine.name,
                "cer": round(overall.cer, 6),
                "edits": overall.edits,
                "reference_chars": overall.reference_chars,
                "pages": overall.pages,
                "failed_pages": engine.failures(),
                "seconds_per_page": (
                    round(engine.seconds_per_page() or 0.0, 1) if engine is not base else None
                ),
                "prompt_version": OCR_VERSION if engine is not base else None,
            }
        )
    for model in models:
        for below in thresholds(scores):
            count, moved = escalated(base, model, scores, below)
            records.append(
                {
                    "engine": model.name,
                    "escalate_below": below,
                    "pages_escalated": moved,
                    "cer": round(count.cer, 6),
                }
            )
    return [f"eval-json: {json.dumps(record, sort_keys=True)}" for record in records]


def vision_pins() -> list[str]:
    return sorted(tag for tag, pin in load_pins().items() if pin.role == "vision")


def missing(http: httpx.Client, tags: Sequence[str]) -> list[str]:
    """The tags not on the server's disk with their pinned digest."""
    pins = load_pins()
    local = {model.name: model.digest for model in ollama.local_models(http)}
    found = []
    for tag in tags:
        pin = pins.get(tag)
        if pin is None:
            found.append(f"{tag}: not pinned in models.json")
        elif local.get(tag) != pin.hex:
            found.append(f"{tag}: not on the server's disk as pinned (make models-pull)")
    return found


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="CER of vision models on the synthetic page")
    parser.add_argument(
        "--models",
        nargs="+",
        default=None,
        help="Ollama tags to compare (default: every tag models.json pins as vision)",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    models: list[str] = args.models or vision_pins()
    if not models:
        print("eval-ocr-vision: no model to compare (pin one as vision, or pass --models)")
        return 1
    settings = Settings()
    manifest = load_manifest()
    tools = LocalDeedTools(manifest, artifacts_volume())
    if problems := tools.problems():
        print(f"eval-ocr-vision: not ready: {'; '.join(problems)}")
        return 1
    with ollama.client(settings, timeout=READ_TIMEOUT) as http:
        if problems := missing(http, models):
            print(f"eval-ocr-vision: not ready: {'; '.join(problems)}")
            return 1
        with tempfile.TemporaryDirectory() as folder:
            document = generate(Path(folder)).documents[0]
            pdf = Path(folder) / "deeds" / f"{DOCUMENT_ID}.pdf"
            pages = tools.ocr(pdf)
            scores = {page.page: page.score for page in pages}
            ppi = {page.page: page.ppi for page in document.pages if page.ppi is not None}
            base = rapidocr(pages)
            print(f"eval-ocr-vision: rapidocr: read {len(pages)} pages", flush=True)
            engines = []
            for model in models:
                for loaded in ollama.loaded_models(http):
                    ollama.unload(http, loaded.name)
                try:
                    engines.append(read_with(http, model, pdf, len(pages)))
                finally:
                    ollama.unload(http, model)
    for line in [*lines(base, engines, scores, ppi), *json_lines(base, engines, scores)]:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
