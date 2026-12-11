"""Stand-ins for the corpus tests: PDFs and manifests.

- ``pdf_bytes`` writes a small PDF: lines of Helvetica text on each page, and an
  optional information dictionary (the dates repin reads). PDFium reads its text back.
- ``manifest`` makes a Manifest for documents whose PDFs a test writes.
"""

import hashlib
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any

from pipelines.corpus.manifest import Manifest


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
