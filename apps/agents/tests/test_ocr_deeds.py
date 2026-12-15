"""Deed OCR: a deed goes in with every page, a second run OCRs nothing, a PDF saved again
replaces its pages, its lot comes from ACRIS or the OCR manifest, and nothing a deed
holds is printed, not even in a table's refusal.

The tests that write commit, so they run on the loaders' own database
(``loader_engine``), with acris_legals rows of their own, deleted after. The PDFs are a
few bytes each: the stand-in tools never read them. One test, marked ``models``, OCRs a
scanned page the test draws.
"""

import hashlib
import json
import math
import os
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path

import pytest
from docling_core.types.doc import ContentLayer, DocItemLabel, DoclingDocument
from sqlalchemy import Engine, text

from agents import local_only
from agents.locks import try_lock
from agents.prompts import OCR_VERSION
from agents.settings import Settings
from pipelines.corpus import ocr_deeds
from pipelines.corpus.manifest import load_manifest
from pipelines.corpus.ocr_deeds import DeedError, OcrPage, ocr_score, page_text, run
from tests.corpus_files import PAGE, prov

DEMO = "2024060400557001"
CANARY = "FT_1760007111576"
LOT = "1008370012"
OTHER_LOT = "1015590019"
MANIFEST = load_manifest()


class FakeDeedTools:
    """Pages per file name; records what it OCR'd."""

    def __init__(self, pages: Mapping[str, Sequence[OcrPage]], problems: Sequence[str] = ()):
        self.pages = dict(pages)
        self._problems = list(problems)
        self.calls: list[str] = []

    def problems(self) -> list[str]:
        return list(self._problems)

    def ocr(self, path: Path) -> list[OcrPage]:
        self.calls.append(path.name)
        return list(self.pages[path.name])


def pages(*texts: str, score: float | None = 0.9) -> list[OcrPage]:
    return [OcrPage(n, body, score) for n, body in enumerate(texts, start=1)]


@pytest.fixture
def legals(loader_engine: Engine) -> Iterator[Engine]:
    """acris_legals empty before and after."""

    def empty() -> None:
        with loader_engine.begin() as connection:
            connection.execute(text("DELETE FROM acris_legals"))

    empty()
    yield loader_engine
    empty()


def add_legal(engine: Engine, document_id: str, *bbls: str) -> None:
    with engine.begin() as connection:
        for bbl in bbls:
            connection.execute(
                text(
                    "INSERT INTO acris_legals (document_id, bbl, fetched_at) "
                    "VALUES (:id, :bbl, now())"
                ),
                {"id": document_id, "bbl": bbl},
            )


def save(folder: Path, name: str, data: bytes = b"%PDF-1.7 a deed") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(data)
    return path


def ocr(
    engine: Engine,
    folder: Path,
    tools: FakeDeedTools,
    *,
    dry_run: bool = False,
    recorded: Mapping[str, str] | None = None,
    escalation: ocr_deeds.Escalation | None = None,
) -> tuple[ocr_deeds.DeedResult, list[str]]:
    said: list[str] = []
    with engine.connect() as connection:
        result = run(
            connection,
            MANIFEST,
            tools,
            deeds_dir=folder,
            dry_run=dry_run,
            recorded=recorded or {},
            say=said.append,
            escalation=escalation,
        )
    return result, said


def rows(engine: Engine, query: str) -> list[tuple[object, ...]]:
    with engine.connect() as connection:
        return [tuple(row) for row in connection.execute(text(query))]


DEED_ROW = (
    "SELECT kind, acris_document_id, bbl, page_count, sha256, fingerprint, edition, url, "
    "embed_model FROM corpus_documents"
)
PAGE_ROWS = "SELECT document_id, page, text, ocr_score FROM corpus_pages ORDER BY page"


@pytest.mark.usefixtures("legals")
def test_a_deed_goes_in_with_every_page_and_a_second_run_ocrs_nothing(
    loader_engine: Engine, tmp_path: Path
) -> None:
    add_legal(loader_engine, DEMO, LOT)
    path = save(tmp_path, f"{DEMO}.pdf")
    tools = FakeDeedTools(
        {path.name: [OcrPage(1, "line one\nline two", 0.97), OcrPage(2, "", None)]}
    )

    result, said = ocr(loader_engine, tmp_path, tools)

    assert (result.summary.deeds, result.summary.ocr, result.summary.pages_ocr) == (1, 1, 2)
    assert result.failures == result.incomplete == []
    sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    assert rows(loader_engine, DEED_ROW) == [
        ("deed", DEMO, LOT, 2, sha256, ocr_deeds.fingerprint(MANIFEST), None, None, None)
    ]
    ((document_id,),) = rows(loader_engine, "SELECT id FROM corpus_documents")
    assert rows(loader_engine, PAGE_ROWS) == [
        (document_id, 1, "line one\nline two", 0.97),
        (document_id, 2, "", None),
    ]
    assert said[1] == (
        f"deeds-ocr: {DEMO}: 2 pages (1 without text), OCR score mean 0.970, lowest 0.970, 0 s"
    )

    again, said = ocr(loader_engine, tmp_path, tools)

    assert (again.summary.skipped, again.summary.ocr, again.summary.pages_ocr) == (1, 0, 0)
    assert tools.calls == [path.name]
    assert said == [f"deeds-ocr: {DEMO}: OCR'd already"]


@pytest.mark.usefixtures("legals")
def test_a_dry_run_ocrs_and_writes_nothing(loader_engine: Engine, tmp_path: Path) -> None:
    add_legal(loader_engine, DEMO, LOT)
    path = save(tmp_path, f"{DEMO}.pdf")

    result, said = ocr(
        loader_engine, tmp_path, FakeDeedTools({path.name: pages("a")}), dry_run=True
    )

    assert result.summary.pages_ocr == 1
    assert said[-1] == f"deeds-ocr: {DEMO}: dry run, nothing written"
    assert rows(loader_engine, "SELECT count(*) FROM corpus_documents") == [(0,)]


@pytest.mark.usefixtures("legals")
def test_a_pdf_saved_again_replaces_the_row_and_all_its_pages(
    loader_engine: Engine, tmp_path: Path
) -> None:
    add_legal(loader_engine, DEMO, LOT)
    path = save(tmp_path, f"{DEMO}.pdf")
    ocr(loader_engine, tmp_path, FakeDeedTools({path.name: pages("a", "b", "c")}))
    ((first_id,),) = rows(loader_engine, "SELECT id FROM corpus_documents")

    save(tmp_path, f"{DEMO}.pdf", b"%PDF-1.7 the same deed, saved again")
    result, _ = ocr(loader_engine, tmp_path, FakeDeedTools({path.name: pages("new")}))

    assert result.summary.ocr == 1
    assert rows(loader_engine, "SELECT id, page_count, sha256 FROM corpus_documents") == [
        (first_id, 1, hashlib.sha256(path.read_bytes()).hexdigest())
    ]
    assert rows(loader_engine, "SELECT page, text FROM corpus_pages") == [(1, "new")]


@pytest.mark.usefixtures("legals")
def test_a_new_fingerprint_ocrs_again(
    loader_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_legal(loader_engine, DEMO, LOT)
    path = save(tmp_path, f"{DEMO}.pdf")
    tools = FakeDeedTools({path.name: pages("a")})
    ocr(loader_engine, tmp_path, tools)
    monkeypatch.setattr(ocr_deeds, "DEED_OCR_VERSION", ocr_deeds.DEED_OCR_VERSION + 1)

    result, _ = ocr(loader_engine, tmp_path, tools)

    assert result.summary.ocr == 1
    assert tools.calls == [path.name, path.name]


@pytest.mark.parametrize(
    ("acris", "recorded", "expected"),
    [
        ([LOT], None, LOT),
        ([LOT], OTHER_LOT, LOT),  # ACRIS has the last word
        ([], LOT, LOT),  # its lot never fetched here
        ([LOT, OTHER_LOT], OTHER_LOT, OTHER_LOT),
        ([LOT, OTHER_LOT], "1010540054", None),
        ([LOT, OTHER_LOT], None, None),
        ([], None, None),
    ],
)
@pytest.mark.usefixtures("legals")
def test_a_deeds_lot_comes_from_acris_or_the_ocr_manifest(
    loader_engine: Engine,
    tmp_path: Path,
    acris: list[str],
    recorded: str | None,
    expected: str | None,
) -> None:
    add_legal(loader_engine, DEMO, *acris)
    path = save(tmp_path, f"{DEMO}.pdf")

    result, said = ocr(
        loader_engine,
        tmp_path,
        FakeDeedTools({path.name: pages("a")}),
        recorded={DEMO: recorded} if recorded else {},
    )

    if expected is None:
        assert result.summary.unlinked == 1
        assert said[0].startswith(f"deeds-ocr: {DEMO}: not linked: ")
        assert rows(loader_engine, "SELECT count(*) FROM corpus_documents") == [(0,)]
    else:
        assert rows(loader_engine, "SELECT bbl FROM corpus_documents") == [(expected,)]


@pytest.mark.usefixtures("legals")
def test_a_lot_that_moves_is_updated_without_ocr(loader_engine: Engine, tmp_path: Path) -> None:
    path = save(tmp_path, f"{DEMO}.pdf")
    tools = FakeDeedTools({path.name: pages("a")})
    ocr(loader_engine, tmp_path, tools, recorded={DEMO: OTHER_LOT})
    add_legal(loader_engine, DEMO, LOT)

    result, said = ocr(loader_engine, tmp_path, tools)

    assert result.summary.skipped == 1
    assert said == [f"deeds-ocr: {DEMO}: OCR'd already; lot {OTHER_LOT} -> {LOT} (ACRIS)"]
    assert rows(loader_engine, "SELECT bbl FROM corpus_documents") == [(LOT,)]
    assert tools.calls == [path.name]


@pytest.mark.usefixtures("legals")
def test_a_misnamed_pdf_is_left_out_and_other_files_are_ignored(
    loader_engine: Engine, tmp_path: Path
) -> None:
    save(tmp_path, "deed from acris.pdf")
    save(tmp_path, "notes.txt")
    (tmp_path / "sub.pdf").mkdir()

    result, said = ocr(loader_engine, tmp_path, FakeDeedTools({}))

    assert (result.summary.deeds, result.summary.left_out) == (1, 1)
    assert said == ["deeds-ocr: deed from acris.pdf: left out: not named <ACRIS document ID>.pdf"]
    assert ocr_deeds.exit_code(result, strict=False) == 0
    assert ocr_deeds.exit_code(result, strict=True) == 1


@pytest.mark.usefixtures("legals")
def test_no_deeds_folder_is_said_and_is_no_error(loader_engine: Engine, tmp_path: Path) -> None:
    result, said = ocr(loader_engine, tmp_path / "absent", FakeDeedTools({}))

    assert said == [
        f"deeds-ocr: no deeds folder at {tmp_path / 'absent'} (make env creates data/deeds)"
    ]
    assert ocr_deeds.exit_code(result, strict=True) == 0


@pytest.mark.usefixtures("legals")
def test_tools_that_are_not_ready_stop_every_ocr(loader_engine: Engine, tmp_path: Path) -> None:
    add_legal(loader_engine, DEMO, LOT)
    path = save(tmp_path, f"{DEMO}.pdf")
    tools = FakeDeedTools({path.name: pages("a")}, problems=["layout: not as pinned"])

    result, said = ocr(loader_engine, tmp_path, tools)

    assert result.incomplete == ["layout: not as pinned"]
    assert said == ["deeds-ocr: not ready: layout: not as pinned"]
    assert tools.calls == []


@pytest.mark.usefixtures("legals")
def test_a_refusal_by_a_table_names_no_value_and_the_others_go_on(
    loader_engine: Engine, tmp_path: Path
) -> None:
    data = b"%PDF-1.7 one file saved under two names"
    for document_id in (DEMO, CANARY):
        add_legal(loader_engine, document_id, LOT)
        save(tmp_path, f"{document_id}.pdf", data)
    tools = FakeDeedTools({f"{CANARY}.pdf": pages("a"), f"{DEMO}.pdf": pages("b")})

    result, said = ocr(loader_engine, tmp_path, tools)  # in name order: DEMO first

    (failure,) = result.failures
    assert failure == (
        f"{CANARY}: refused by the database: UniqueViolation (SQLSTATE 23505, "
        "corpus_documents_sha256_key)"
    )
    assert hashlib.sha256(data).hexdigest()[:12] not in "\n".join(said)
    assert rows(loader_engine, "SELECT acris_document_id FROM corpus_documents") == [(DEMO,)]
    assert ocr_deeds.exit_code(result, strict=False) == 1


@pytest.mark.usefixtures("legals")
def test_pages_out_of_order_fail_only_their_deed(loader_engine: Engine, tmp_path: Path) -> None:
    for document_id in (DEMO, CANARY):
        add_legal(loader_engine, document_id, LOT)
        save(tmp_path, f"{document_id}.pdf", document_id.encode())
    tools = FakeDeedTools({f"{CANARY}.pdf": [OcrPage(2, "b", 0.9)], f"{DEMO}.pdf": pages("a")})

    result, _ = ocr(loader_engine, tmp_path, tools)

    assert result.failures == [f"{CANARY}: the pages read are not numbered from 1, in order"]
    assert rows(loader_engine, "SELECT acris_document_id FROM corpus_documents") == [(DEMO,)]


def test_a_page_reads_every_text_item_with_headers_and_text_in_pictures() -> None:
    document = DoclingDocument(name="deed")
    for number in (1, 2):
        document.add_page(page_no=number, size=PAGE)
    document.add_text(
        label=DocItemLabel.PAGE_HEADER,
        text="RECORDING AND ENDORSEMENT",
        prov=prov(1, 0, 25),
        content_layer=ContentLayer.FURNITURE,
    )
    document.add_text(label=DocItemLabel.TEXT, text="THIS INDENTURE ", prov=prov(1, 0, 15))
    picture = document.add_picture(prov=prov(1, 0, 0))
    document.add_text(label=DocItemLabel.TEXT, text="SEAL", prov=prov(1, 0, 4), parent=picture)
    document.add_text(label=DocItemLabel.TEXT, text="   ", prov=prov(1, 0, 3))
    document.add_text(label=DocItemLabel.TEXT, text="page two", prov=prov(2, 0, 8))

    assert page_text(document, 1) == "RECORDING AND ENDORSEMENT\nTHIS INDENTURE\nSEAL"
    assert page_text(document, 2) == "page two"


@pytest.mark.parametrize(
    ("score", "stored"),
    [(None, None), (math.nan, None), (math.inf, None), (0.5, 0.5), (1.2, 1.0), (-0.1, 0.0)],
)
def test_an_ocr_score_is_stored_as_the_table_takes_it(
    score: float | None, stored: float | None
) -> None:
    assert ocr_score(score) == stored


def test_the_fingerprint_names_what_shapes_the_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    before = ocr_deeds.fingerprint(MANIFEST)
    assert '"mode":"full_page"' in before
    assert '"tables":false' in before
    assert '"rapidocr":' in before
    assert str(Path.home()) not in before  # no machine path
    monkeypatch.setattr(ocr_deeds, "DEED_OCR_VERSION", ocr_deeds.DEED_OCR_VERSION + 1)
    assert ocr_deeds.fingerprint(MANIFEST) != before


def test_ocr_uses_the_models_of_the_rapidocr_wheel() -> None:
    options = ocr_deeds.ocr_options()
    for path in (options.det_model_path, options.rec_model_path, options.cls_model_path):
        assert path is not None
        assert Path(path).is_file()
        assert Path(path).parent.name == "models"


def test_local_tools_name_missing_layout_artifacts(tmp_path: Path) -> None:
    problems = ocr_deeds.LocalDeedTools(MANIFEST, tmp_path).problems()

    assert len(problems) == 1
    assert problems[0].startswith(f"layout: not as pinned in {tmp_path}: ")


def test_a_file_that_is_no_pdf_is_a_deed_error(tmp_path: Path) -> None:
    with pytest.raises(DeedError, match="not a PDF"):
        ocr_deeds.pdf_pages(save(tmp_path, f"{DEMO}.pdf", b"not a pdf"))


@pytest.fixture
def main_env(
    loader_db: Settings,
    legals: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> FakeDeedTools:
    """main() on the loaders' database, with a deed of the demo lot in ``tmp_path``, the
    OCR escalation off (on by default; its main() test sets it)."""
    add_legal(legals, DEMO, LOT)
    save(tmp_path, f"{DEMO}.pdf")
    tools = FakeDeedTools({f"{DEMO}.pdf": pages("a", "b")})
    no_escalation = loader_db.model_copy(update={"agents_vision_model": ""})
    monkeypatch.setattr(ocr_deeds, "Settings", lambda: no_escalation)
    monkeypatch.setattr(ocr_deeds, "LocalDeedTools", lambda manifest, folder: tools)
    monkeypatch.setattr(ocr_deeds, "recorded_lots", dict)
    monkeypatch.setenv("DEEDS_DIR", str(tmp_path))
    return tools


@pytest.mark.usefixtures("main_env")
def test_main_writes_only_when_asked_and_then_skips(
    loader_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    assert ocr_deeds.main([]) == 0
    assert capsys.readouterr().out.splitlines()[-2:] == [
        "deeds-ocr: deeds=1 skipped=0 ocr=1 pages_ocr=2 unlinked=0 left_out=0",
        "deeds-ocr: dry run: nothing written (--no-dry-run writes)",
    ]
    assert rows(loader_engine, "SELECT count(*) FROM corpus_documents") == [(0,)]

    assert ocr_deeds.main(["--no-dry-run", "--strict"]) == 0
    assert ocr_deeds.main(["--no-dry-run", "--strict"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        "deeds-ocr: deeds=1 skipped=1 ocr=0 pages_ocr=0 unlinked=0 left_out=0"
    )


@pytest.mark.usefixtures("main_env")
def test_main_with_the_escalation_on_reads_nothing_until_its_model_is_there(
    loader_db: Settings,
    loader_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # The default: the chat model reads low-scored pages again. Without Ollama no deed is
    # OCR'd, so none is recorded with a fingerprint whose escalation never ran.
    escalating = loader_db.model_copy(
        update={
            "agents_vision_model": Settings.model_fields["agents_vision_model"].default,
            "agents_ollama_url": "http://127.0.0.1:9",
        }
    )
    assert escalating.agents_vision_model
    monkeypatch.setattr(ocr_deeds, "Settings", lambda: escalating)
    assert ocr_deeds.main(["--no-dry-run"]) == 0
    assert ocr_deeds.main(["--no-dry-run", "--strict"]) == 1
    assert (
        capsys.readouterr().out.splitlines()
        == ["deeds-ocr: not ready: vision model: Ollama unreachable: OllamaError"] * 2
    )
    assert rows(loader_engine, "SELECT count(*) FROM corpus_documents") == [(0,)]


@pytest.mark.usefixtures("main_env")
def test_main_defers_to_a_job_that_holds_the_lock(
    loader_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    with loader_engine.connect() as worker, try_lock(worker) as taken:
        assert taken
        assert ocr_deeds.main(["--no-dry-run"]) == 0
        assert ocr_deeds.main(["--no-dry-run", "--strict"]) == 1
    assert (
        capsys.readouterr().out.splitlines()
        == ["deeds-ocr: deferred: worker busy (another job holds the lock)"] * 2
    )


@pytest.mark.models
def test_a_scanned_page_is_read_offline(tmp_path: Path, capfd: pytest.CaptureFixture[str]) -> None:
    folder = os.environ.get("DOCLING_ARTIFACTS_PATH")
    if not folder:
        pytest.skip("DOCLING_ARTIFACTS_PATH names no artifacts folder")
    from PIL import Image, ImageDraw, ImageFont

    lines = ["THIS INDENTURE made the 4th day of June 2024", "Block 837 Lot 12"]
    image = Image.new("L", (1700, 2200), 255)
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=40)
    for number, line in enumerate(lines):
        draw.text((150, 200 + 80 * number), line, fill=0, font=font)
    pdf = tmp_path / f"{DEMO}.pdf"
    image.convert("RGB").save(pdf, resolution=200)

    (page,) = ocr_deeds.LocalDeedTools(MANIFEST, Path(folder)).ocr(pdf)

    assert page.page == 1
    assert " ".join(page.text.split()) == " ".join(lines)
    assert page.score is not None and page.score > 0.9
    assert local_only.MARKER not in capfd.readouterr().err


# The OCR escalation: a vision model reads again the pages RapidOCR scored low.

VISION = "glm-ocr:latest"
RAPID = "THIS INDENTURE made the 14th day of March 2019 between the parties"
READ = "THIS INDENTURE, made the 14th day of March, 2019, between the parties"
READINGS = (
    "SELECT page, engine, model, text, ocr_score FROM corpus_page_readings ORDER BY page, engine"
)


class FakeReader:
    """The vision model's reading per page; a page it has none of raises DeedError."""

    def __init__(self, readings: Mapping[int, str]) -> None:
        self.readings = dict(readings)
        self.calls: list[int] = []

    def __call__(self, path: Path, page: int) -> str:
        self.calls.append(page)
        if page not in self.readings:
            raise DeedError("vision model: OllamaError")
        return self.readings[page]


def escalation(reader: FakeReader, below: float = 0.95) -> ocr_deeds.Escalation:
    return ocr_deeds.Escalation(VISION, "sha256:" + "a" * 64, below, reader)


@pytest.mark.usefixtures("legals")
def test_a_page_scored_low_holds_the_vision_reading_and_both_are_kept(
    loader_engine: Engine, tmp_path: Path
) -> None:
    add_legal(loader_engine, DEMO, LOT)
    path = save(tmp_path, f"{DEMO}.pdf")
    tools = FakeDeedTools({path.name: [OcrPage(1, RAPID, 0.97), OcrPage(2, RAPID, 0.90)]})
    reader = FakeReader({1: "never asked", 2: f"  {READ}\n"})
    on = escalation(reader)

    result, said = ocr(loader_engine, tmp_path, tools, escalation=on)

    assert reader.calls == [2]
    assert result.escalation == ocr_deeds.EscalationSummary(VISION, 0.95, 1, 1, 0, 0)
    assert rows(
        loader_engine, "SELECT page, text, text_source FROM corpus_pages ORDER BY page"
    ) == [
        (1, RAPID, "rapidocr"),
        (2, READ, "vision"),
    ]
    assert rows(loader_engine, READINGS) == [
        (2, "rapidocr", None, RAPID, 0.90),
        (2, "vision", f"ollama/{VISION}@sha256:{'a' * 64}", READ, 0.90),
    ]
    assert rows(loader_engine, "SELECT fingerprint FROM corpus_documents") == [
        (ocr_deeds.fingerprint(MANIFEST, on),)
    ]
    ocr_deeds.report(result, dry_run=False, say=said.append)
    assert said[-1] == (
        f"deeds-ocr: escalation {VISION} below 0.950: asked=1 vision=1 refused=0 failed=0"
    )
    assert not any(READ in line or RAPID in line for line in said)

    again, _ = ocr(loader_engine, tmp_path, tools, escalation=on)

    assert again.summary.pages_ocr == 0
    assert reader.calls == [2]


@pytest.mark.usefixtures("legals")
def test_a_reading_that_disagrees_fails_or_has_nothing_to_agree_with_leaves_rapidocrs(
    loader_engine: Engine, tmp_path: Path
) -> None:
    add_legal(loader_engine, DEMO, LOT)
    path = save(tmp_path, f"{DEMO}.pdf")
    tools = FakeDeedTools(
        {path.name: [OcrPage(1, RAPID, 0.5), OcrPage(2, RAPID, 0.5), OcrPage(3, "", None)]}
    )
    reader = FakeReader({1: "The image shows a scanned legal document with a seal.", 3: READ})

    result, _ = ocr(loader_engine, tmp_path, tools, escalation=escalation(reader))

    assert reader.calls == [1, 2, 3]
    assert result.escalation == ocr_deeds.EscalationSummary(VISION, 0.95, 3, 0, 2, 1)
    assert result.failures == []
    assert rows(
        loader_engine, "SELECT page, text, text_source FROM corpus_pages ORDER BY page"
    ) == [
        (1, RAPID, "rapidocr"),
        (2, RAPID, "rapidocr"),
        (3, "", "rapidocr"),
    ]
    assert rows(loader_engine, READINGS) == []


def test_the_escalation_changes_the_fingerprint_only_when_it_is_on() -> None:
    off = ocr_deeds.fingerprint(MANIFEST)
    assert "escalation" not in off
    on = ocr_deeds.fingerprint(MANIFEST, escalation(FakeReader({})))
    assert on != off
    described = json.loads(on)["escalation"]
    assert described["model"] == f"{VISION}@sha256:{'a' * 64}"
    assert described["below"] == 0.95
    assert described["prompt"] == OCR_VERSION
    assert ocr_deeds.fingerprint(MANIFEST, escalation(FakeReader({}), below=0.9)) != on


@pytest.mark.parametrize(
    ("vision", "rapidocr", "taken"),
    [
        (READ, RAPID, True),
        (READ, "", False),
        ("", RAPID, False),
        ("A photo of a page.", RAPID, False),
    ],
)
def test_a_reading_is_taken_only_when_it_agrees_with_rapidocr(
    vision: str, rapidocr: str, taken: bool
) -> None:
    assert ocr_deeds.agrees(vision, rapidocr) is taken
