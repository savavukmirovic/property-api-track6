"""The OCR golden set's manifest: the deed PDFs whose pages are transcribed, each bound to
its sha256 (docs/track6/golden-protocols.md).

A deed saved by hand as data/deeds/<document_id>.pdf is described here before anyone
transcribes it: per page, the characters in its text layer, its images and their lowest
resolution, and the file's sha256. A transcription in data/golden/ocr/<document_id>/
belongs to that sha256. Saving the PDF again can renumber its pages, so the OCR
evaluation refuses a PDF whose sha256 no longer matches.

``describe`` reads a PDF's structure and never its text: pdfium counts the characters of
the text layer and sizes each image on its page. From apps/agents, with the PDFs of one
lot:

    uv run --locked python -m evals.ocr_manifest --bbl 1008370012 ../../data/deeds/<id>.pdf

It records them in the manifest and prints counts, resolutions and a hash prefix, nothing
of the document itself.
"""

import argparse
import hashlib
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Final, Literal, Self

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from pydantic import BaseModel, ConfigDict, Field, model_validator

MANIFEST: Final = Path(__file__).parent / "golden" / "ocr-manifest.json"


class PageFacts(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    page: int = Field(ge=1)  # the page's place in the PDF, from 1, as transcriptions are named
    text_chars: int = Field(ge=0)  # characters in the page's text layer
    images: int = Field(ge=0)
    ppi: int | None = Field(default=None, ge=0)  # the lowest resolution among its images


class DeedDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    document_id: str = Field(pattern=r"^(?:[0-9]{16}|FT_[0-9]{13})$")  # as ACRIS gives it
    bbl: str = Field(pattern=r"^[1-5][0-9]{9}$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    pages: tuple[PageFacts, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _numbered(self) -> Self:
        if [page.page for page in self.pages] != list(range(1, len(self.pages) + 1)):
            msg = "pages are numbered from 1, in order"
            raise ValueError(msg)
        return self

    @property
    def has_text_layer(self) -> bool:
        return any(page.text_chars for page in self.pages)


class OcrManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: Literal[1] = 1
    documents: tuple[DeedDocument, ...] = ()

    @model_validator(mode="after")
    def _once_each(self) -> Self:
        ids = [document.document_id for document in self.documents]
        if ids != sorted(set(ids)):
            msg = "each document is listed once, in document ID order"
            raise ValueError(msg)
        return self

    def with_document(self, document: DeedDocument) -> "OcrManifest":
        """This manifest with ``document`` added, or put in place of its earlier entry."""
        kept = [entry for entry in self.documents if entry.document_id != document.document_id]
        ordered = sorted([*kept, document], key=lambda entry: entry.document_id)
        return OcrManifest(documents=tuple(ordered))


def load_manifest(path: Path = MANIFEST) -> OcrManifest:
    return OcrManifest.model_validate_json(path.read_text())


def dump_manifest(manifest: OcrManifest) -> str:
    return manifest.model_dump_json(indent=2) + "\n"


def _page_facts(page: Any, number: int) -> PageFacts:
    textpage = page.get_textpage()
    try:
        chars = int(textpage.count_chars())
    finally:
        textpage.close()
    resolutions = []
    for image in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]):
        metadata = image.get_metadata()
        resolutions.append(min(float(metadata.horizontal_dpi), float(metadata.vertical_dpi)))
    return PageFacts(
        page=number,
        text_chars=chars,
        images=len(resolutions),
        ppi=round(min(resolutions)) if resolutions else None,
    )


def describe(pdf: Path, bbl: str) -> DeedDocument:
    """A deed PDF's entry, named by its file: data/deeds/<document_id>.pdf."""
    data = pdf.read_bytes()
    document = pdfium.PdfDocument(data)
    try:
        pages = []
        for index in range(len(document)):
            page = document[index]
            try:
                pages.append(_page_facts(page, index + 1))
            finally:
                page.close()
    finally:
        document.close()
    return DeedDocument(
        document_id=pdf.stem,
        bbl=bbl,
        sha256=hashlib.sha256(data).hexdigest(),
        pages=tuple(pages),
    )


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Record deed PDFs in the OCR manifest, from their structure only."
    )
    parser.add_argument("--bbl", required=True, help="the lot the deeds belong to")
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("pdfs", nargs="+", type=Path, help="data/deeds/<document_id>.pdf")
    args = parser.parse_args(argv)
    manifest = load_manifest(args.manifest)
    for pdf in args.pdfs:
        document = describe(pdf, args.bbl)
        manifest = manifest.with_document(document)
        resolutions = sorted({page.ppi for page in document.pages if page.ppi is not None})
        print(
            f"{document.document_id}: {len(document.pages)} pages, "
            f"text layer on {sum(1 for page in document.pages if page.text_chars)}, "
            f"ppi {resolutions or 'none'}, sha256 {document.sha256[:12]}"
        )
    args.manifest.write_text(dump_manifest(manifest))


if __name__ == "__main__":
    main()
