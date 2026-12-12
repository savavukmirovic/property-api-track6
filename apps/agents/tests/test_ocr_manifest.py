"""The OCR manifest: its schema, and a describer that reads a PDF's structure, never its
text. The PDFs here are written by the test; no deed is read."""

import hashlib
from pathlib import Path

import pytest
from pydantic import ValidationError

from evals.ocr_manifest import (
    MANIFEST,
    DeedDocument,
    OcrManifest,
    PageFacts,
    describe,
    dump_manifest,
    load_manifest,
    main,
)

SECRET = b"A LINE THE DESCRIBER NEVER PRINTS"
DOCUMENT_ID = "2024060400557001"
BBL = "1008370012"


def _stream(dictionary: bytes, data: bytes) -> bytes:
    return b"<< %s /Length %d >>\nstream\n%s\nendstream" % (dictionary, len(data), data)


def _image(width: int, height: int) -> bytes:
    gray = b"/Type /XObject /Subtype /Image /ColorSpace /DeviceGray /BitsPerComponent 8"
    return _stream(gray + b" /Width %d /Height %d" % (width, height), bytes(width * height))


def _pdf() -> bytes:
    """Three US Letter pages, each image drawn an inch square: text; an image of 100 by
    50 pixels, so 100 ppi across and 50 down; and two images, at 300 and 150 ppi."""
    page = b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources %s /Contents %d 0 R >>"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R 4 0 R 5 0 R] /Count 3 >>",
        page % (b"<< /Font << /F1 6 0 R >> >>", 7),
        page % (b"<< /XObject << /Im1 8 0 R >> >>", 9),
        page % (b"<< /XObject << /Im1 10 0 R /Im2 11 0 R >> >>", 12),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        _stream(b"", b"BT /F1 12 Tf 72 700 Td (%s) Tj ET" % SECRET),
        _image(100, 50),
        _stream(b"", b"q 72 0 0 72 100 100 cm /Im1 Do Q"),
        _image(300, 300),
        _image(150, 150),
        _stream(b"", b"q 72 0 0 72 100 100 cm /Im1 Do Q q 72 0 0 72 300 300 cm /Im2 Do Q"),
    ]
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return bytes(out)


@pytest.fixture
def deed(tmp_path: Path) -> Path:
    path = tmp_path / f"{DOCUMENT_ID}.pdf"
    path.write_bytes(_pdf())
    return path


def test_describe_counts_pages_text_and_image_resolution(deed: Path) -> None:
    document = describe(deed, BBL)
    assert document.document_id == DOCUMENT_ID
    assert document.bbl == BBL
    assert document.sha256 == hashlib.sha256(deed.read_bytes()).hexdigest()
    assert document.pages == (
        PageFacts(page=1, text_chars=len(SECRET), images=0, ppi=None),
        PageFacts(page=2, text_chars=0, images=1, ppi=50),
        PageFacts(page=3, text_chars=0, images=2, ppi=150),
    )
    assert document.has_text_layer


def test_the_command_records_the_deed_and_prints_no_text(
    deed: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    manifest = tmp_path / "ocr-manifest.json"
    manifest.write_text(dump_manifest(OcrManifest()))
    main(["--bbl", BBL, "--manifest", str(manifest), str(deed)])
    main(["--bbl", BBL, "--manifest", str(manifest), str(deed)])  # again: one entry
    printed = capsys.readouterr().out
    assert printed.splitlines()[0].startswith(
        f"{DOCUMENT_ID}: 3 pages, text layer on 1, ppi [50, 150], sha256 "
    )
    recorded = manifest.read_text()
    assert load_manifest(manifest).documents == (describe(deed, BBL),)
    for output in (printed, recorded):
        assert SECRET.decode() not in output
        assert "DESCRIBER" not in output


def test_a_file_not_named_by_its_document_id_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "deed.pdf"
    path.write_bytes(_pdf())
    with pytest.raises(ValidationError):
        describe(path, BBL)


def test_the_committed_manifest_loads_in_its_written_form() -> None:
    assert MANIFEST.read_text() == dump_manifest(load_manifest())


def _document(document_id: str, pages: int = 1) -> DeedDocument:
    return DeedDocument(
        document_id=document_id,
        bbl=BBL,
        sha256="0" * 64,
        pages=tuple(
            PageFacts(page=n, text_chars=0, images=1, ppi=200) for n in range(1, pages + 1)
        ),
    )


def test_with_document_adds_or_replaces_and_keeps_id_order() -> None:
    manifest = OcrManifest().with_document(_document("FT_1760007111576"))
    manifest = manifest.with_document(_document("2017033101027001"))
    manifest = manifest.with_document(_document("FT_1760007111576", pages=3))
    assert [(document.document_id, len(document.pages)) for document in manifest.documents] == [
        ("2017033101027001", 1),
        ("FT_1760007111576", 3),
    ]


@pytest.mark.parametrize(
    "document_id",
    ["deed", "202406040055700", "20240604005570012", "FT_176000711157", "ft_1760007111576"],
)
def test_a_document_id_is_as_acris_gives_it(document_id: str) -> None:
    with pytest.raises(ValidationError):
        _document(document_id)


def test_pages_are_numbered_from_one_in_order() -> None:
    page = PageFacts(page=2, text_chars=0, images=0)
    with pytest.raises(ValidationError, match="numbered"):
        DeedDocument(document_id=DOCUMENT_ID, bbl=BBL, sha256="0" * 64, pages=(page,))


def test_a_document_is_listed_once_in_id_order() -> None:
    first, second = _document("2017033101027001"), _document("2024060400557001")
    OcrManifest(documents=(first, second))
    for documents in ((second, first), (first, first)):
        with pytest.raises(ValidationError, match="once"):
            OcrManifest(documents=documents)


def test_the_manifest_version_is_one() -> None:
    with pytest.raises(ValidationError):
        OcrManifest.model_validate({"version": 2, "documents": []})
