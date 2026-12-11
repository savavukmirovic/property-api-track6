"""corpus-verify: a corpus as the loader writes it passes, and each way a citation could
go wrong is caught.

The corpus is small_corpus, loaded by the loader with FakeTools. Each case then breaks
one thing (in the tables, the PDF or the manifest) and looks for the problem it names.
"""

from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, text

from agents.model_pins import load_pins
from agents.settings import Settings
from pipelines.corpus import store, verify
from pipelines.corpus.load_code import pinned_embed_model, run
from pipelines.corpus.manifest import Manifest
from pipelines.corpus.verify import Report, StoredSection, letters, placement_problems
from tests.corpus_files import (
    CH3_PAGES,
    MODEL,
    Converted,
    FakeTools,
    code_pdf,
    document_entry,
    manifest,
    pdf_bytes,
    small_corpus,
    unit,
    write_files,
)

EMBED_TAG = next(tag for tag, pin in load_pins().items() if pin.role == "embedding")


def load(engine: Engine, folder: Path, embed_model: str = MODEL) -> Manifest:
    """small_corpus in ``folder``, loaded."""
    pinned, documents = small_corpus(folder)
    tools = FakeTools(documents, embed_model=embed_model)
    with engine.connect() as connection:
        result = run(
            connection, pinned, tools, corpus_dir=folder, dry_run=False, say=lambda line: None
        )
    assert result.complete
    return pinned


@pytest.fixture
def corpus(loader_engine: Engine, tmp_path: Path) -> Manifest:
    return load(loader_engine, tmp_path)


def check(engine: Engine, pinned: Manifest, folder: Path, embed_model: str = MODEL) -> Report:
    with engine.connect() as connection:
        return verify.verify(connection, pinned, folder, embed_model)


def change(engine: Engine, sql: str, **parameters: object) -> None:
    with engine.begin() as connection:
        connection.execute(text(sql), parameters)


def test_the_corpus_the_loader_wrote_has_no_problem(
    corpus: Manifest, loader_engine: Engine, tmp_path: Path
) -> None:
    report = check(loader_engine, corpus, tmp_path)
    assert report.problems == []
    assert report.lines == [
        "hmc: 2 pages, 3 sections (1 repealed or reserved), 2 chunks",
        "ac28-ch3: 1 pages, 1 sections (0 repealed or reserved), 1 chunks",
    ]
    assert (report.documents, report.sections, report.chunks) == (2, 4, 3)


@pytest.mark.parametrize(
    ("sql", "problem"),
    [
        pytest.param(
            "UPDATE code_sections SET page_start = 2, page_end = 2 "
            "WHERE section_key = 'AC 27-2004'",
            "AC 27-2004: the heading is not on page 2 of the PDF",
            id="heading-on-another-page",
        ),
        pytest.param(
            "UPDATE code_sections SET page_breaks = ARRAY[strpos(text, 'a. The owner') - 1] "
            "WHERE section_key = 'AC 27-2005'",
            "AC 27-2005: the page break is not on page 2 of the PDF",
            id="page-break-too-early",
        ),
        pytest.param(
            "UPDATE code_sections "
            "SET page_breaks = ARRAY[strpos(text, 'shall be responsible') - 1] "
            "WHERE section_key = 'AC 27-2005'",
            "AC 27-2005: the text before a page break is not on page 1 of the PDF",
            id="page-break-too-late",
        ),
        pytest.param(
            "UPDATE code_sections SET text = text || ' and words the PDF lacks' "
            "WHERE section_key = 'AC 28-301.1'",
            "AC 28-301.1: the end is not on page 1 of the PDF",
            id="end-of-the-last-line",
        ),
        pytest.param(
            "UPDATE code_sections SET text = text || E'\\nc. A line the PDF does not have.' "
            "WHERE section_key = 'AC 28-301.1'",
            "AC 28-301.1: the end is not on page 1 of the PDF",
            id="text-the-pdf-does-not-have",
        ),
        pytest.param(
            "DELETE FROM code_sections WHERE section_key = 'AC 28-301.1'",
            "AC 28-301.1: not in the corpus",
            id="required-section-gone",
        ),
        pytest.param(
            "DELETE FROM code_sections WHERE section_key = 'AC 28-301.1'",
            "ac28-ch3: no sections",
            id="document-without-sections",
        ),
        pytest.param(
            "UPDATE code_chunks SET chunk_index = 1 WHERE section = 'AC 27-2004'",
            "AC 27-2004: chunks are not numbered 0 to 0",
            id="chunk-numbering",
        ),
        pytest.param(
            "UPDATE code_chunks SET page = 2 WHERE section = 'AC 27-2004'",
            "AC 27-2004: chunks on pages [2], outside the section",
            id="chunk-off-its-section",
        ),
        pytest.param(
            "DELETE FROM code_chunks WHERE section = 'AC 28-301.1'",
            "AC 28-301.1: in force, but has no chunks",
            id="in-force-without-chunks",
        ),
        pytest.param(
            "INSERT INTO code_chunks (section, chunk_index, page, content, embedding) "
            "VALUES ('AC 27-2018', 0, 2, 'Rodent and insect eradication.', "
            "CAST(:embedding AS vector))",
            "AC 27-2018: not in force, but has chunks",
            id="repealed-with-chunks",
        ),
        pytest.param(
            "INSERT INTO code_sections "
            "(section_key, document_id, title, page_start, page_end, text, page_breaks) "
            "SELECT 'AC 28-301.9', document_id, title, page_start, page_end, text, page_breaks "
            "FROM code_sections WHERE section_key = 'AC 27-2004'",
            "AC 28-301.9: in hmc, a document of another code",
            id="section-of-another-code",
        ),
        pytest.param(
            "UPDATE corpus_documents SET fingerprint = 'another loader' "
            "WHERE url = 'https://www.nyc.gov/assets/hmc.pdf'",
            "hmc: loaded by another loader or setup (make corpus-load)",
            id="fingerprint",
        ),
        pytest.param(
            "UPDATE corpus_documents SET fingerprint = 'superseded' "
            "WHERE url = 'https://www.nyc.gov/assets/hmc.pdf'",
            "hmc: superseded by another edition, which took its sections (make corpus-load)",
            id="superseded",
        ),
        pytest.param(
            "UPDATE corpus_documents SET as_of = '2020-01-01' "
            "WHERE url = 'https://www.nyc.gov/assets/hmc.pdf'",
            "hmc: its citation is not the manifest's (make corpus-load)",
            id="citation",
        ),
        pytest.param(
            "UPDATE corpus_documents SET url = 'https://www.nyc.gov/assets/moved/hmc.pdf' "
            "WHERE url = 'https://www.nyc.gov/assets/hmc.pdf'",
            "hmc: its citation is not the manifest's (make corpus-load)",
            id="citation-url",
        ),
        pytest.param(
            "UPDATE corpus_documents SET page_count = 3 "
            "WHERE url = 'https://www.nyc.gov/assets/hmc.pdf'",
            "hmc: 3 pages loaded, 2 pinned",
            id="page-count",
        ),
        pytest.param(
            "DELETE FROM corpus_documents WHERE url = 'https://www.nyc.gov/assets/ac28-ch3.pdf'",
            "ac28-ch3: not loaded (make corpus-load)",
            id="document-not-loaded",
        ),
        pytest.param(
            "INSERT INTO corpus_documents "
            "(kind, sha256, page_count, fingerprint, edition, as_of, url, embed_model) "
            "VALUES ('code', repeat('e', 64), 1, 'old', 'Old code', '2020-01-01', "
            "'https://www.nyc.gov/assets/old.pdf', 'old-model')",
            "code document eeeeeeeeeeee (https://www.nyc.gov/assets/old.pdf) is not pinned",
            id="document-not-pinned",
        ),
    ],
)
def test_a_broken_table_is_named(
    corpus: Manifest, loader_engine: Engine, tmp_path: Path, sql: str, problem: str
) -> None:
    parameters = {"embedding": store.vector_text(unit(9))} if ":embedding" in sql else {}
    change(loader_engine, sql, **parameters)
    problems = check(loader_engine, corpus, tmp_path).problems
    assert [found for found in problems if found.startswith(problem)], problems


def test_a_section_of_no_pinned_document_is_named(
    corpus: Manifest, loader_engine: Engine, tmp_path: Path
) -> None:
    with loader_engine.begin() as connection:
        connection.execute(
            text(
                "UPDATE corpus_documents SET sha256 = repeat('e', 64) "
                "WHERE url = 'https://www.nyc.gov/assets/ac28-ch3.pdf'"
            )
        )
    problems = check(loader_engine, corpus, tmp_path).problems
    assert problems == [
        "code document eeeeeeeeeeee (https://www.nyc.gov/assets/ac28-ch3.pdf) is not pinned",
        "ac28-ch3: not loaded (make corpus-load)",
        "AC 28-301.1: belongs to no pinned document",
    ]


def test_a_pdf_that_is_not_the_pinned_one_is_named(
    corpus: Manifest, loader_engine: Engine, tmp_path: Path
) -> None:
    (tmp_path / "hmc.pdf").write_bytes(b"%PDF-1.4 another edition")
    assert check(loader_engine, corpus, tmp_path).problems == [
        f"hmc: {tmp_path / 'hmc.pdf'} is not the pinned PDF (make corpus-setup)"
    ]


def test_without_its_pdf_a_document_is_still_checked_but_for_its_pages(
    corpus: Manifest, loader_engine: Engine, tmp_path: Path
) -> None:
    (tmp_path / "hmc.pdf").write_bytes(b"%PDF-1.4 another edition")
    change(loader_engine, "UPDATE code_chunks SET chunk_index = 1 WHERE section = 'AC 27-2004'")
    report = check(loader_engine, corpus, tmp_path)
    assert report.problems == [
        f"hmc: {tmp_path / 'hmc.pdf'} is not the pinned PDF (make corpus-setup)",
        "AC 27-2004: chunks are not numbered 0 to 0",
    ]
    assert report.lines[0] == "hmc: 2 pages, 3 sections (1 repealed or reserved), 2 chunks"
    assert (report.documents, report.sections, report.chunks) == (2, 4, 3)


def test_a_deed_is_no_code_document(
    corpus: Manifest, loader_engine: Engine, tmp_path: Path
) -> None:
    change(
        loader_engine,
        "INSERT INTO corpus_documents (kind, sha256, page_count, fingerprint, "
        "acris_document_id, bbl) VALUES ('deed', repeat('d', 64), 2, 'ocr', "
        "'2024060400557001', '1008370012')",
    )
    with loader_engine.connect() as connection:
        assert list(store.code_documents(connection)) == [d.sha256 for d in corpus.documents]
    assert check(loader_engine, corpus, tmp_path).problems == []


# A paragraph over three pages, little of it on the middle one, as Docling joins it.
THREE_PAGES = (
    ("\N{SECTION SIGN} 27-2004 Definitions.", "a. When used in this chapter, the following"),
    ("terms shall mean",),
    (
        "unless the context requires otherwise.",
        "\N{SECTION SIGN} 27-2005 Duties of owner.",
        "a. The owner shall keep the premises in good repair.",
    ),
)


def test_a_paragraph_over_three_pages_passes(loader_engine: Engine, tmp_path: Path) -> None:
    paragraph = (
        "a. When used in this chapter, the following terms shall mean unless the context "
        "requires otherwise."
    )
    hmc = (
        Converted(pages=3)
        .heading(THREE_PAGES[0][0], 1)
        .text(paragraph, 1, then={2: paragraph.index("terms"), 3: paragraph.index("unless")})
        .heading(THREE_PAGES[2][1], 3)
        .text(THREE_PAGES[2][2], 3)
        .document
    )
    hmc_pdf = pdf_bytes(THREE_PAGES)
    ch3_pdf, ch3 = code_pdf(CH3_PAGES)
    write_files(tmp_path, {"hmc.pdf": hmc_pdf, "ac28-ch3.pdf": ch3_pdf})
    pinned = manifest(
        document_entry("hmc", hmc_pdf, pages=3, key_prefix="AC 27-2"),
        document_entry("ac28-ch3", ch3_pdf, pages=1, key_prefix="AC 28-3"),
    )
    tools = FakeTools({"hmc.pdf": hmc, "ac28-ch3.pdf": ch3})
    with loader_engine.connect() as connection:
        assert run(
            connection, pinned, tools, corpus_dir=tmp_path, dry_run=False, say=lambda _: None
        ).complete
        [(start, end, breaks)] = connection.execute(
            text(
                "SELECT page_start, page_end, page_breaks FROM code_sections "
                "WHERE section_key = 'AC 27-2004'"
            )
        ).all()
    assert (start, end, len(breaks)) == (1, 3, 2)
    assert check(loader_engine, pinned, tmp_path).problems == []


def test_another_embedding_model_is_named(
    corpus: Manifest, loader_engine: Engine, tmp_path: Path
) -> None:
    other = "qwen3-embedding:0.6b@sha256:" + "1" * 64
    assert check(loader_engine, corpus, tmp_path, embed_model=other).problems == [
        f"hmc: embedded with {MODEL}, not {other}",
        f"ac28-ch3: embedded with {MODEL}, not {other}",
    ]


def test_a_page_count_pdfium_does_not_read_is_named(
    corpus: Manifest, loader_engine: Engine, tmp_path: Path
) -> None:
    data = corpus.model_dump()
    data["documents"][0]["pages"] = 3
    problems = check(loader_engine, Manifest.model_validate(data), tmp_path).problems
    assert problems == ["hmc: 2 pages loaded, 3 pinned", "hmc: PDFium reads 2 pages, not 3"]


def test_letters_keeps_only_what_both_readers_agree_on() -> None:
    pdfium_read = (
        "\N{SECTION SIGN} 27-2005  Duties\nof the \N{LATIN SMALL LIGATURE FI}re-owner"
        "\N{RIGHT SINGLE QUOTATION MARK}s"
    )
    assert letters(pdfium_read) == "\N{SECTION SIGN}272005dutiesofthefireowners"


def test_a_table_line_is_not_compared() -> None:
    body = "\N{SECTION SIGN} 27-2005 Duties of owner.\n| Class | Days |\n| C | 21 |"
    section = StoredSection(
        key="AC 27-2005",
        document_id=1,
        title="Duties of owner.",
        page_start=1,
        page_end=2,
        text=body,
        page_breaks=(body.index("| C"),),
    )
    pages = {1: letters("\N{SECTION SIGN} 27-2005 Duties of owner."), 2: ""}
    assert placement_problems(section, pages.__getitem__) == []
    pages[1] = ""
    assert placement_problems(section, pages.__getitem__) == [
        "AC 27-2005: the heading is not on page 1 of the PDF "
        "(looked for '\N{SECTION SIGN}272005dutiesofowner')",
        # The heading is also the text before the break.
        "AC 27-2005: the text before a page break is not on page 1 of the PDF "
        "(looked for '\N{SECTION SIGN}272005dutiesofowner')",
    ]


def test_a_short_line_is_compared_with_its_neighbours_on_its_page() -> None:
    """A probe of a few letters is found on too many pages: "20" is on most of them."""
    body = "\N{SECTION SIGN} 27-2005 Duties of owner.\nThe owner shall repair.\n20\nNext page."
    section = StoredSection(
        key="AC 27-2005",
        document_id=1,
        title="Duties of owner.",
        page_start=1,
        page_end=2,
        text=body,
        page_breaks=(body.index("Next page"),),
    )
    page_1 = letters("\N{SECTION SIGN} 27-2005 Duties of owner. The owner shall repair. 20")
    pages = {1: page_1, 2: letters("Next page.")}
    assert placement_problems(section, pages.__getitem__) == []
    pages[1] = letters("\N{SECTION SIGN} 27-2005 Duties of owner. 20")  # the line is elsewhere
    assert placement_problems(section, pages.__getitem__) == [
        "AC 27-2005: the text before a page break is not on page 1 of the PDF "
        "(looked for 'theownershallrepair20')"
    ]


def test_a_probe_does_not_take_in_a_table_line() -> None:
    """PDFium reads a table's cells in its own order: a short caption after a break, and a
    short last line after a table, are widened up to the table and not into it."""
    body = (
        "\N{SECTION SIGN} 28-112.2 Fees.\nIntro text on page one.\nTABLE 28-112.2\n"
        "| Permit | Fee |\n| Alteration | 100 |\nThe end of the fees."
    )
    section = StoredSection(
        key="AC 28-112.2",
        document_id=1,
        title="Fees.",
        page_start=1,
        page_end=2,
        text=body,
        page_breaks=(body.index("TABLE"),),
    )
    pages = {
        1: letters("\N{SECTION SIGN} 28-112.2 Fees. Intro text on page one."),
        2: letters("TABLE 28-112.2 Fee Permit 100 Alteration The end of the fees."),
    }
    assert placement_problems(section, pages.__getitem__) == []


def test_without_their_pdfs_keys_and_sections_are_still_checked(
    corpus: Manifest, loader_engine: Engine, tmp_path: Path
) -> None:
    (tmp_path / "hmc.pdf").write_bytes(b"%PDF-1.4 another edition")
    (tmp_path / "ac28-ch3.pdf").unlink()
    change(
        loader_engine,
        "INSERT INTO code_sections "
        "(section_key, document_id, title, page_start, page_end, text, page_breaks) "
        "SELECT 'AC 28-301.9', document_id, title, page_start, page_end, text, page_breaks "
        "FROM code_sections WHERE section_key = 'AC 27-2004'",
    )
    change(loader_engine, "DELETE FROM code_sections WHERE section_key = 'AC 28-301.1'")
    problems = check(loader_engine, corpus, tmp_path).problems
    assert "AC 28-301.9: in hmc, a document of another code" in problems, problems
    assert "ac28-ch3: no sections" in problems, problems


@pytest.fixture
def settings(
    loader_db: Settings, loader_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> Settings:
    """What main() reads: the loaders' database (``loader_engine`` empties its corpus
    tables before and after), and the pinned embedding model, whatever .env says."""
    chosen = loader_db.model_copy(update={"agents_embed_model": EMBED_TAG})
    monkeypatch.setattr(verify, "Settings", lambda: chosen)
    return chosen


def test_main_prints_each_document_each_problem_and_a_summary(
    settings: Settings,
    loader_engine: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    embed_model = pinned_embed_model(settings)
    assert embed_model is not None
    pinned = load(loader_engine, tmp_path, embed_model)
    monkeypatch.setattr(verify, "load_manifest", lambda: pinned)
    monkeypatch.setenv("CORPUS_DIR", str(tmp_path))
    assert verify.main() == 0
    assert capsys.readouterr().out.splitlines() == [
        "corpus-verify: hmc: 2 pages, 3 sections (1 repealed or reserved), 2 chunks",
        "corpus-verify: ac28-ch3: 1 pages, 1 sections (0 repealed or reserved), 1 chunks",
        "corpus-verify: 0 problems in 2 documents, 4 sections, 3 chunks",
    ]

    change(loader_engine, "DELETE FROM code_chunks WHERE section = 'AC 28-301.1'")
    assert verify.main() == 1
    out = capsys.readouterr().out.splitlines()
    assert out[-2:] == [
        "corpus-verify: problem: AC 28-301.1: in force, but has no chunks",
        "corpus-verify: 1 problems in 2 documents, 4 sections, 2 chunks",
    ]


def test_main_reads_one_snapshot_and_writes_nothing(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[tuple[str, str]] = []

    def snapshot(connection: Connection, *args: object) -> Report:
        isolation = connection.execute(text("SHOW transaction_isolation")).scalar_one()
        read_only = connection.execute(text("SHOW transaction_read_only")).scalar_one()
        seen.append((isolation, read_only))
        return Report()

    monkeypatch.setattr(verify, "verify", snapshot)
    monkeypatch.setenv("CORPUS_DIR", str(tmp_path))
    assert verify.main() == 0
    assert seen == [("repeatable read", "on")]


def test_main_needs_an_embedding_model_that_is_pinned(
    loader_db: Settings, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    chosen = loader_db.model_copy(update={"agents_embed_model": "nomic-embed-text:latest"})
    monkeypatch.setattr(verify, "Settings", lambda: chosen)
    assert verify.main() == 1
    assert capsys.readouterr().out.splitlines() == [
        "corpus-verify: nomic-embed-text:latest is not pinned as an embedding model"
    ]
