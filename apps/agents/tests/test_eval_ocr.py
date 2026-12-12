"""The OCR eval: CER per deed and overall by the protocol, only for a deed OCR'd from the
file its transcriptions belong to, pending under ten pages, and never a page's text in
its output. The pages and transcriptions here are made up by the tests."""

import hashlib
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from agents.settings import Settings
from evals import ocr as eval_ocr
from evals.metrics import page_cer, total
from evals.ocr import MIN_PAGES, json_lines, lines, score
from evals.ocr_manifest import DeedDocument, OcrManifest, PageFacts

DEMO = "2024060400557001"
CANARY = "FT_1760007111576"
SHA = hashlib.sha256(b"demo deed").hexdigest()
OCR_TEXT = {1: "THIS INDENTURE made the 4th day", 2: "Block 837 Lot l2", 3: "By: Jane Roe"}
TYPED = {1: "THIS INDENTURE made the 4th day", 2: "Block 837 Lot 12", 3: "By: [HW]"}


def deed(document_id: str = DEMO, sha256: str = SHA, pages: int = 3) -> DeedDocument:
    return DeedDocument(
        document_id=document_id,
        bbl="1008370012",
        sha256=sha256,
        pages=tuple(
            PageFacts(page=n, text_chars=0, images=1, ppi=200 + n) for n in range(1, pages + 1)
        ),
    )


def store(engine: Engine, document_id: str = DEMO, sha256: str = SHA) -> None:
    with engine.begin() as connection:
        row_id = connection.execute(
            text(
                "INSERT INTO corpus_documents (kind, sha256, page_count, fingerprint, "
                "acris_document_id, bbl) VALUES ('deed', :sha, 3, 'fp', :id, '1008370012') "
                "RETURNING id"
            ),
            {"sha": sha256, "id": document_id},
        ).scalar_one()
        for page, body in OCR_TEXT.items():
            connection.execute(
                text("INSERT INTO corpus_pages VALUES (:id, :page, :text, 0.9)"),
                {"id": row_id, "page": page, "text": body},
            )


def transcribe(folder: Path, document_id: str = DEMO, pages: dict[int, str] = TYPED) -> None:
    (folder / document_id).mkdir(parents=True, exist_ok=True)
    for page, body in pages.items():
        (folder / document_id / f"p{page:02d}.txt").write_text(body + "\n")


def scored(engine: Engine, manifest: OcrManifest, folder: Path) -> eval_ocr.Report:
    with engine.connect() as connection:
        return score(connection, manifest, folder)


def test_a_deed_is_scored_by_summing_its_pages(loader_engine: Engine, tmp_path: Path) -> None:
    store(loader_engine)
    transcribe(tmp_path)

    report = scored(loader_engine, OcrManifest(documents=(deed(),)), tmp_path)

    assert report.problems == []
    (found,) = report.deeds
    expected = total(page_cer(OCR_TEXT[n], TYPED[n]) for n in (1, 2, 3))
    assert found.count == expected
    assert (expected.pages, expected.edits, expected.handwriting_markers) == (3, 1, 1)
    assert expected.handwriting_chars == len("Jane Roe")
    assert found.lowest_ppi == 201
    assert report.overall() == expected


def test_only_the_transcribed_pages_count_and_a_deed_with_none_is_named(
    loader_engine: Engine, tmp_path: Path
) -> None:
    store(loader_engine)
    transcribe(tmp_path, pages={2: TYPED[2]})

    report = scored(
        loader_engine, OcrManifest(documents=(deed(), deed(CANARY, "a" * 64))), tmp_path
    )

    (found,) = report.deeds
    assert (found.count.pages, found.lowest_ppi) == (1, 202)
    assert report.untranscribed == [CANARY]


def test_a_deed_ocrd_from_another_file_is_not_scored(loader_engine: Engine, tmp_path: Path) -> None:
    store(loader_engine, sha256="b" * 64)
    transcribe(tmp_path)

    report = scored(loader_engine, OcrManifest(documents=(deed(),)), tmp_path)

    assert report.deeds == []
    assert report.problems == [
        f"{DEMO}: OCR'd from sha256 bbbbbbbbbbbb, the manifest pins {SHA[:12]}: its "
        "transcriptions belong to the pinned file"
    ]


def test_what_cannot_be_scored_is_named(loader_engine: Engine, tmp_path: Path) -> None:
    transcribe(tmp_path, CANARY)
    transcribe(tmp_path, pages={1: TYPED[1], 2: "[HW]"})
    (tmp_path / DEMO / "page4.txt").write_text("x")
    (tmp_path / DEMO / "p09.txt").write_text("x")
    store(loader_engine)

    report = scored(
        loader_engine, OcrManifest(documents=(deed(), deed(CANARY, "c" * 64))), tmp_path
    )

    assert report.problems == [
        f"{DEMO}/p09.txt: the PDF has 3 pages",
        f"{DEMO}/page4.txt: not a page file (p<NN>.txt)",
        f"{DEMO}/p02.txt: the transcription has no characters to score",
        f"{CANARY}: not OCR'd yet (make deeds-ocr)",
    ]
    assert [d.count.pages for d in report.deeds] == [1]


def test_the_output_has_numbers_and_never_text(loader_engine: Engine, tmp_path: Path) -> None:
    store(loader_engine)
    transcribe(tmp_path)
    report = scored(loader_engine, OcrManifest(documents=(deed(),)), tmp_path)

    printed = "\n".join(lines(report) + json_lines(report))

    for body in [*OCR_TEXT.values(), *TYPED.values()]:
        for word in body.split():
            if len(word) > 3 and not word.startswith("["):
                assert word not in printed
    assert f"overall: pages=3 reference_chars={report.deeds[0].count.reference_chars} " in printed
    assert f"(pending: fewer than {MIN_PAGES} pages)" in printed
    assert '"pending": true' in json_lines(report)[-1]


def test_nothing_to_score_is_no_error() -> None:
    report = eval_ocr.Report(untranscribed=[DEMO])

    assert lines(report) == [f"no page transcribed: {DEMO}", "overall: nothing to score yet"]
    assert json_lines(report) == []


def test_main_prints_and_exits_by_the_problems(
    loader_db: Settings,
    loader_engine: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    store(loader_engine)
    transcribe(tmp_path)
    monkeypatch.setattr(eval_ocr, "Settings", lambda: loader_db)
    monkeypatch.setattr(eval_ocr, "load_manifest", lambda: OcrManifest(documents=(deed(),)))
    monkeypatch.setenv("GOLDEN_OCR_DIR", str(tmp_path))

    assert eval_ocr.main([]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith(f"eval-ocr: {DEMO}: pages=3 ")
    assert out[-1].startswith('eval-json: {"cer": ')

    (tmp_path / DEMO / "p07.txt").write_text("x")
    assert eval_ocr.main([]) == 1
