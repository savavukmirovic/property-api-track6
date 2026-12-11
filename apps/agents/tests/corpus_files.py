"""Stand-ins for the corpus tests: PDFs, converted documents, a tokenizer and manifests.

- ``pdf_bytes`` writes a small PDF: lines of Helvetica text on each page, and an
  optional information dictionary (the dates repin reads). PDFium reads its text back.
- ``Converted`` builds a DoclingDocument item by item, as Docling would hand over a code
  PDF: headings, paragraphs and list items (one that runs over a page break has a
  provenance per page), list markers, tables with their captions and footnotes, and
  headers in the furniture layer.
- ``WordTokenizer`` counts words, so a test can choose where the chunker splits.
- ``manifest`` makes a Manifest for documents whose PDFs a test writes.
"""

import hashlib
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any, Self

from docling_core.transforms.chunker.tokenizer.base import BaseTokenizer
from docling_core.types.doc import (
    BoundingBox,
    ContentLayer,
    DocItemLabel,
    DoclingDocument,
    ProvenanceItem,
    Size,
    TableCell,
    TableData,
)

from pipelines.corpus.manifest import Manifest

BOX = BoundingBox(l=0, t=1, r=1, b=0)
PAGE = Size(width=612, height=792)


def _pdf_string(value: str) -> bytes:
    """A PDF literal string in WinAnsi, with every byte that needs it escaped."""
    out = bytearray(b"(")
    for byte in value.encode("cp1252"):
        if 32 <= byte < 127 and byte not in b"()\\":
            out.append(byte)
        else:
            out += b"\\%03o" % byte
    return bytes(out + b")")


def _content(lines: Sequence[str]) -> bytes:
    body = b"BT /F1 10 Tf 14 TL 40 760 Td "
    body += b" T* ".join(_pdf_string(line) + b" Tj" for line in lines)
    return body + b" ET"


def pdf_bytes(pages: Sequence[Sequence[str]], *, info: Mapping[str, str] | None = None) -> bytes:
    """A PDF with one page per item of ``pages``, each a list of lines of text."""
    objects: list[bytes] = [b"", b""]  # the catalog and the page tree, filled in below
    objects.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )
    font = len(objects)
    kids = []
    for lines in pages:
        stream = _content(lines)
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        content = len(objects)
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 %d 0 R >> >> /Contents %d 0 R >>" % (font, content)
        )
        kids.append(len(objects))
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
        b" ".join(b"%d 0 R" % kid for kid in kids),
        len(kids),
    )
    info_ref = b""
    if info:
        entries = b" ".join(b"/%s %s" % (k.encode(), _pdf_string(v)) for k, v in info.items())
        objects.append(b"<< " + entries + b" >>")
        info_ref = b" /Info %d 0 R" % len(objects)
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R%s >>\n" % (len(objects) + 1, info_ref)
    out += b"startxref\n%d\n%%%%EOF\n" % start
    return bytes(out)


def prov(page: int, start: int, end: int) -> ProvenanceItem:
    return ProvenanceItem(page_no=page, bbox=BOX, charspan=(start, end))


def provs(text: str, page: int, then: Mapping[int, int] | None) -> list[ProvenanceItem]:
    """The provenances of an item that starts on ``page``. ``then`` maps a later page to
    the offset in ``text`` where that page's part begins, as Docling records an item that
    runs over a page break."""
    later = sorted((then or {}).items())
    ends = [offset for _, offset in later] + [len(text)]
    found = [prov(page, 0, ends[0])]
    for (number, offset), end in zip(later, ends[1:], strict=True):
        found.append(prov(number, offset, end))
    return found


class Converted:
    """A DoclingDocument, built in reading order."""

    def __init__(self, pages: int = 3) -> None:
        self.document = DoclingDocument(name="code")
        for number in range(1, pages + 1):
            self.document.add_page(page_no=number, size=PAGE)

    def heading(self, text: str, page: int = 1) -> Self:
        self.document.add_heading(text=text, prov=prov(page, 0, len(text)))
        return self

    def text(self, text: str, page: int = 1, *, then: Mapping[int, int] | None = None) -> Self:
        """A paragraph that starts on ``page``; ``then`` as ``provs`` has it."""
        first, *rest = provs(text, page, then)
        item = self.document.add_text(label=DocItemLabel.TEXT, text=text, prov=first)
        item.prov.extend(rest)
        return self

    def label(self, label: DocItemLabel, text: str, page: int = 1) -> Self:
        self.document.add_text(label=label, text=text, prov=prov(page, 0, len(text)))
        return self

    def items(self, *texts: str, page: int = 1, markers: Sequence[str] = ()) -> Self:
        """A list, one item per text, with Docling's markers ("a.", "1.") if given."""
        group = self.document.add_list_group()
        for index, text in enumerate(texts):
            marker = markers[index] if index < len(markers) else None
            self.document.add_list_item(
                text=text,
                enumerated=marker is not None,
                marker=marker,
                parent=group,
                prov=prov(page, 0, len(text)),
            )
        return self

    def list_item(
        self, text: str, marker: str, page: int = 1, *, then: Mapping[int, int] | None = None
    ) -> Self:
        """A list of one item, which may run over a page break (``then``, as ``provs``)."""
        first, *rest = provs(text, page, then)
        item = self.document.add_list_item(
            text=text,
            enumerated=True,
            marker=marker,
            parent=self.document.add_list_group(),
            prov=first,
        )
        item.prov.extend(rest)
        return self

    def table(
        self,
        rows: Sequence[Sequence[str]],
        page: int = 1,
        *,
        caption: str | None = None,
        footnotes: Sequence[str] = (),
    ) -> Self:
        """A table. Its caption and footnotes are items of their own, children of the
        table, as Docling makes them ("TABLE 104.7.6.1", "a. Conversions to ...")."""
        cells = [
            TableCell(
                text=value,
                start_row_offset_idx=r,
                end_row_offset_idx=r + 1,
                start_col_offset_idx=c,
                end_col_offset_idx=c + 1,
                column_header=r == 0,
            )
            for r, row in enumerate(rows)
            for c, value in enumerate(row)
        ]
        data = TableData(num_rows=len(rows), num_cols=len(rows[0]), table_cells=cells)
        table = self.document.add_table(data=data, prov=prov(page, 0, 0))
        if caption is not None:
            item = self.document.add_text(
                label=DocItemLabel.CAPTION,
                text=caption,
                prov=prov(page, 0, len(caption)),
                parent=table,
            )
            table.captions.append(item.get_ref())
        for note in footnotes:
            item = self.document.add_text(
                label=DocItemLabel.FOOTNOTE, text=note, prov=prov(page, 0, len(note)), parent=table
            )
            table.footnotes.append(item.get_ref())
        return self

    def page_header(self, text: str, page: int) -> Self:
        self.document.add_text(
            label=DocItemLabel.PAGE_HEADER,
            text=text,
            prov=prov(page, 0, len(text)),
            content_layer=ContentLayer.FURNITURE,
        )
        return self


class WordTokenizer(BaseTokenizer):
    """Counts words: a chunk of ``max_tokens`` words is easy to write in a test."""

    max_tokens: int = 40

    def count_tokens(self, text: str) -> int:
        return len(text.split())

    def get_max_tokens(self) -> int:
        return self.max_tokens

    def get_tokenizer(self) -> Callable[[str], int]:
        return self.count_tokens


# Pins in the shape manifest.json has; no test downloads them.
ARTIFACTS: Mapping[str, Any] = {
    "layout": {
        "repo": "docling-project/docling-layout-heron",
        "revision": "a" * 40,
        "files": {"config.json": "1" * 64},
    },
    "tableformer": {
        "repo": "docling-project/docling-models",
        "revision": "b" * 40,
        "files": {"model_artifacts/tableformer/accurate/tm_config.json": "2" * 64},
    },
    "tokenizer": {
        "repo": "Qwen/Qwen3-Embedding-0.6B",
        "revision": "c" * 40,
        "files": {"tokenizer.json": "3" * 64},
    },
}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def document_entry(
    document_id: str,
    data: bytes,
    *,
    pages: int,
    key_prefix: str,
    url: str | None = None,
    as_of: date = date(2026, 4, 17),
    running_heads: Sequence[str] = (),
) -> dict[str, Any]:
    return {
        "id": document_id,
        "title": f"Test code {document_id}",
        "url": url or f"https://www.nyc.gov/assets/{document_id}.pdf",
        "sha256": sha256(data),
        "pages": pages,
        "as_of": as_of,
        "key_prefix": key_prefix,
        "running_heads": list(running_heads),
    }


def manifest(*documents: Mapping[str, Any], corpus_version: int = 1) -> Manifest:
    return Manifest.model_validate(
        {"corpus_version": corpus_version, "documents": documents, "artifacts": ARTIFACTS}
    )


def write_files(folder: Path, files: Mapping[str, bytes]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)
