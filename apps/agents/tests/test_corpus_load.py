"""corpus-load: what needs loading goes in whole, what is loaded is skipped, what is
missing is named, and none of it stops ``docker compose up``.

``FakeTools`` stands in for Docling, the tokenizer and Ollama. The database is the
loaders' own (``loader_engine``), because the loader commits.
"""

import json
from collections.abc import Iterator, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import pytest
from docling.datamodel.base_models import ConversionStatus, InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling_core.types.doc import DoclingDocument
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError

from agents import checks, ollama, report_store
from agents.locks import try_lock
from agents.model_pins import load_pins
from agents.settings import ModelSettings, Settings
from pipelines.corpus import chunks, load_code, ocr_deeds, store, walker
from pipelines.corpus.load_code import LoadError, LocalTools, Result, fingerprint, run
from pipelines.corpus.manifest import SETUP_FILE, Manifest, Readiness, SetupStatus
from tests.corpus_files import (
    ARTIFACTS,
    HMC_PAGES,
    MODEL,
    PAGE,
    Converted,
    FakeTools,
    code_pdf,
    document_entry,
    manifest,
    small_corpus,
    write_files,
)
from tests.fake_ollama import FakeOllama
from tests.report_rows import draft, fetched, finding, violation

EMBED_TAG = next(tag for tag, pin in load_pins().items() if pin.role == "embedding")
LLM_TAG = next(tag for tag, pin in load_pins().items() if pin.role == "llm")
# The HMC of small_corpus, amended: a new paragraph b on page 2, and § 27-2018 gone.
AMENDED_HMC = (HMC_PAGES[0], ("b. The owner shall comply with this code.",))
# A third code, which a later manifest drops.
CH1_PAGES = (
    (
        "\N{SECTION SIGN} 28-101.1 Title.",
        "These regulations shall be known as the administrative provisions.",
    ),
)
NOT_SERVED = "https://www.nyc.gov/assets/hmc.pdf: HTTP 404"
NEVER_RAN = (
    "agents-setup has not run, or its setup.json is unreadable (it downloads the PDFs, online)"
)
DEED = (
    "INSERT INTO corpus_documents (kind, sha256, page_count, fingerprint, acris_document_id, "
    "bbl) VALUES ('deed', :sha256, 2, 'ocr', '2024060400557001', '1008370012')"
)


@pytest.fixture
def connection(loader_engine: Engine) -> Iterator[Connection]:
    with loader_engine.connect() as connection:
        yield connection


def load(
    connection: Connection,
    corpus_dir: Path,
    pinned: Manifest,
    tools: FakeTools,
    *,
    dry_run: bool = False,
    only: Sequence[str] = (),
) -> tuple[Result, list[str]]:
    said: list[str] = []
    result = run(
        connection,
        pinned,
        tools,
        corpus_dir=corpus_dir,
        dry_run=dry_run,
        only=only,
        say=said.append,
    )
    return result, said


def rows(connection: Connection, query: str, **parameters: object) -> list[tuple[Any, ...]]:
    with connection.begin():
        return [tuple(row) for row in connection.execute(text(query), parameters)]


def scalars(connection: Connection, query: str, **parameters: object) -> list[Any]:
    return [row[0] for row in rows(connection, query, **parameters)]


def test_a_dry_run_converts_walks_and_chunks_but_writes_nothing(
    connection: Connection, tmp_path: Path
) -> None:
    pinned, documents = small_corpus(tmp_path)
    tools = FakeTools(documents)
    result, said = load(connection, tmp_path, pinned, tools, dry_run=True)
    assert result.summary.line() == (
        "corpus-load: documents=2 missing=0 skipped=0 converted=2 sections=4 chunks=3 "
        "embedded=0 pruned=0"
    )
    assert (result.failures, result.incomplete, result.complete) == ([], [], False)
    assert tools.asked == [False]  # a dry run does not need the embedding model
    assert tools.batches == []
    assert "corpus-load: hmc: dry run, nothing embedded or written" in said
    assert scalars(connection, "SELECT count(*) FROM corpus_documents") == [0]


def test_a_load_writes_each_document_whole_and_the_next_one_skips_it(
    connection: Connection, tmp_path: Path
) -> None:
    pinned, documents = small_corpus(tmp_path)
    tools = FakeTools(documents)
    result, said = load(connection, tmp_path, pinned, tools)
    assert result.summary.line() == (
        "corpus-load: documents=2 missing=0 skipped=0 converted=2 sections=4 chunks=3 "
        "embedded=3 pruned=0"
    )
    assert (result.failures, result.incomplete, result.complete) == ([], [], True)
    assert tools.asked == [True]
    assert tools.batches == [2, 1]  # one /api/embed call per document here
    assert said[-1] == "corpus-load: ac28-ch3: written"
    assert rows(
        connection,
        "SELECT sha256, page_count, fingerprint, embed_model, url, edition, as_of "
        "FROM corpus_documents ORDER BY id",
    ) == [
        (d.sha256, d.pages, fingerprint(pinned, d), MODEL, d.url, d.edition, d.as_of)
        for d in pinned.documents
    ]
    assert rows(
        connection, "SELECT section_key, page_start, page_end FROM code_sections ORDER BY 1"
    ) == [("AC 27-2004", 1, 1), ("AC 27-2005", 1, 2), ("AC 27-2018", 2, 2), ("AC 28-301.1", 1, 1)]
    # The repealed section keeps its heading, and has no chunk to be found by.
    assert rows(connection, "SELECT section, chunk_index, page FROM code_chunks ORDER BY 1") == [
        ("AC 27-2004", 0, 1),
        ("AC 27-2005", 0, 1),
        ("AC 28-301.1", 0, 1),
    ]

    again = FakeTools(documents)
    result, said = load(connection, tmp_path, pinned, again)
    assert result.summary.line() == (
        "corpus-load: documents=2 missing=0 skipped=2 converted=0 sections=0 chunks=0 "
        "embedded=0 pruned=0"
    )
    assert result.complete
    # Nothing to load: neither Docling nor Ollama is asked for anything.
    assert (again.asked, again.converted, again.batches) == ([], [], [])
    assert said == ["corpus-load: hmc: loaded already", "corpus-load: ac28-ch3: loaded already"]


def test_a_section_over_a_page_break_keeps_where_its_second_page_starts(
    connection: Connection, tmp_path: Path
) -> None:
    pinned, documents = small_corpus(tmp_path)
    load(connection, tmp_path, pinned, FakeTools(documents))
    [(body, breaks)] = rows(
        connection, "SELECT text, page_breaks FROM code_sections WHERE section_key = 'AC 27-2005'"
    )
    assert body.startswith("\N{SECTION SIGN} 27-2005 Duties of owner.")
    assert len(breaks) == 1
    assert body[breaks[0] :].startswith("b. The owner shall be responsible")


def test_a_loaded_document_does_not_need_its_pdf(connection: Connection, tmp_path: Path) -> None:
    pinned, documents = small_corpus(tmp_path)
    load(connection, tmp_path, pinned, FakeTools(documents))
    (tmp_path / "hmc.pdf").unlink()
    result, _ = load(connection, tmp_path, pinned, FakeTools(documents))
    assert (result.summary.skipped, result.summary.missing, result.incomplete) == (2, 0, [])
    assert result.complete


def test_a_new_embedding_model_or_fingerprint_loads_everything_again(
    connection: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pinned, documents = small_corpus(tmp_path)
    load(connection, tmp_path, pinned, FakeTools(documents))

    other = "qwen3-embedding:0.6b@sha256:" + "1" * 64
    tools = FakeTools(documents, embed_model=other)
    result, _ = load(connection, tmp_path, pinned, tools)
    assert (result.summary.converted, result.summary.skipped, result.complete) == (2, 0, True)
    assert scalars(connection, "SELECT embed_model FROM corpus_documents") == [other, other]

    for module, name, version in [
        (walker, "WALKER_VERSION", walker.WALKER_VERSION),
        (chunks, "CHUNKS_VERSION", chunks.CHUNKS_VERSION),
    ]:
        monkeypatch.setattr(load_code, name, version + 1)
        tools = FakeTools(documents, embed_model=other)
        result, _ = load(connection, tmp_path, pinned, tools)
        assert tools.converted == ["hmc.pdf", "ac28-ch3.pdf"], module.__name__
        assert scalars(connection, "SELECT fingerprint FROM corpus_documents ORDER BY id") == [
            fingerprint(pinned, document) for document in pinned.documents
        ]
        # Loaded again in place: the same rows, their chunks replaced.
        assert scalars(connection, "SELECT count(*) FROM corpus_documents") == [2]
        assert scalars(connection, "SELECT count(*) FROM code_chunks") == [3]


def test_the_fingerprint_names_what_shapes_the_rows(tmp_path: Path) -> None:
    pinned, _ = small_corpus(tmp_path)
    hmc, ch3 = pinned.documents
    found = json.loads(fingerprint(pinned, hmc))
    assert found["libraries"].keys() == set(load_code.LIBRARIES)
    assert found["artifacts"] == {
        "layout": f"docling-project/docling-layout-heron@{'a' * 40}",
        "tableformer": f"docling-project/docling-models@{'b' * 40}",
        "tokenizer": f"Qwen/Qwen3-Embedding-0.6B@{'c' * 40}",
    }
    assert found["conversion"] == {
        "ocr": False,
        "tables": {"do_cell_matching": True, "mode": "accurate"},
    }
    assert found["walker"] == {
        "version": walker.WALKER_VERSION,
        "key_prefix": "AC 27-2",
        "running_heads": [],
    }
    assert found["chunks"] == {"version": chunks.CHUNKS_VERSION, "max_tokens": 512}
    assert fingerprint(pinned, hmc) != fingerprint(pinned, ch3)
    headed = hmc.model_copy(update={"running_heads": ("HOUSING MAINTENANCE CODE",)})
    assert fingerprint(pinned, headed) != fingerprint(pinned, hmc)


def test_the_fingerprint_follows_the_options_docling_converts_with(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pinned, _ = small_corpus(tmp_path)
    hmc = pinned.documents[0]
    before = fingerprint(pinned, hmc)
    # The machine's folders are not in it.
    assert load_code.pipeline_options(tmp_path).artifacts_path == tmp_path
    original = load_code.pipeline_options

    def with_ocr(artifacts_dir: Path | None = None) -> PdfPipelineOptions:
        options = original(artifacts_dir)
        options.do_ocr = True
        return options

    monkeypatch.setattr(load_code, "pipeline_options", with_ocr)
    assert json.loads(fingerprint(pinned, hmc))["conversion"]["ocr"] is True
    assert fingerprint(pinned, hmc) != before


class Converter:
    """Docling's DocumentConverter, for LocalTools: it records the options it is made
    with, and converts every PDF to ``document``, or fails with ``errors``."""

    made: ClassVar[list[PdfPipelineOptions]] = []
    document: ClassVar[DoclingDocument] = DoclingDocument(name="converted")
    errors: ClassVar[list[str]] = []

    def __init__(self, format_options: dict[InputFormat, Any]) -> None:
        Converter.made.append(format_options[InputFormat.PDF].pipeline_options)

    def initialize_pipeline(self, kind: InputFormat) -> None:
        assert kind is InputFormat.PDF

    def convert(self, path: Path, *, raises_on_error: bool) -> Any:
        assert not raises_on_error
        if self.errors:
            failed = [SimpleNamespace(error_message=error) for error in self.errors]
            return SimpleNamespace(status=ConversionStatus.FAILURE, errors=failed, document=None)
        return SimpleNamespace(status=ConversionStatus.SUCCESS, errors=[], document=self.document)


def test_local_tools_converts_with_the_options_the_fingerprint_names(
    model_settings: ModelSettings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pinned, _ = small_corpus(tmp_path)
    monkeypatch.setattr(Converter, "made", [])
    monkeypatch.setattr(load_code, "DocumentConverter", Converter)
    with LocalTools(model_settings, pinned, tmp_path / "artifacts", MODEL) as tools:
        assert tools.convert(tmp_path / "hmc.pdf") is Converter.document
        tools.convert(tmp_path / "ac28-ch3.pdf")  # the same converter
        monkeypatch.setattr(Converter, "errors", ["page 2: no text", "page 3: no text"])
        with pytest.raises(LoadError, match="Docling: failure: page 2: no text; page 3"):
            tools.convert(tmp_path / "hmc.pdf")
    [options] = Converter.made
    assert options.artifacts_path == tmp_path / "artifacts"
    assert (options.do_ocr, options.enable_remote_services) == (False, False)
    conversion = json.loads(fingerprint(pinned, pinned.documents[0]))["conversion"]
    assert options.table_structure_options.model_dump(mode="json") == conversion["tables"]


def test_local_tools_asks_only_about_what_the_work_needs(
    fake: FakeOllama, model_settings: ModelSettings, tmp_path: Path
) -> None:
    """The artifacts always; Ollama only about the embedding model, and only to embed."""
    pinned, _ = small_corpus(tmp_path / "corpus")
    tag = model_settings.agents_embed_model
    with LocalTools(model_settings, pinned, tmp_path / "artifacts", MODEL) as tools:
        missing = tools.problems(embedding=False)
        assert [problem.split(":")[0] for problem in missing] == list(ARTIFACTS)
        assert fake.requests == []
        assert tools.problems(embedding=True) == [
            *missing,
            f"model_missing: {tag} is not pulled (make models-pull, online)",
        ]
        fake.pull_pinned(tag)  # not the chat model
        assert tools.problems(embedding=True) == missing


def test_local_tools_embeds_with_the_stack_s_ollama(
    fake: FakeOllama,
    model_settings: ModelSettings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    timeouts: list[float] = []
    real_client = ollama.client

    def recording(settings: ModelSettings, *, timeout: float) -> Any:
        timeouts.append(timeout)
        return real_client(settings, timeout=timeout)

    monkeypatch.setattr(ollama, "client", recording)
    pinned, _ = small_corpus(tmp_path)
    with LocalTools(model_settings, pinned, tmp_path, MODEL) as tools:
        vectors = tools.embed(["one", "two"])
    assert [len(vector) for vector in vectors] == [1024, 1024]
    assert timeouts == [load_code.EMBED_TIMEOUT]
    [call] = fake.calls("/api/embed")
    assert call.body == {
        "model": model_settings.agents_embed_model,
        "input": ["one", "two"],
        "truncate": False,
        "options": {"num_ctx": 2048},
    }


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        pytest.param(None, NEVER_RAN, id="never-ran"),
        pytest.param((1, Readiness(ready=False, detail=NOT_SERVED)), NOT_SERVED, id="not-served"),
        pytest.param(
            (1, Readiness(ready=True, detail="present")),
            "not in the corpus volume as pinned: run agents-setup again (make corpus-setup)",
            id="gone-since",
        ),
        pytest.param(
            (7, Readiness(ready=False, detail=NOT_SERVED)),
            "agents-setup last ran for corpus version 7, this is 1: run it again, online "
            "(make corpus-setup)",
            id="other-version",
        ),
    ],
)
def test_a_missing_pdf_is_named_with_the_reason_agents_setup_left(
    connection: Connection, tmp_path: Path, status: tuple[int, Readiness] | None, reason: str
) -> None:
    pinned, documents = small_corpus(tmp_path)
    (tmp_path / "hmc.pdf").unlink()
    if status is not None:
        version, readiness = status
        setup = SetupStatus(
            corpus_version=version,
            complete=False,
            checked_at=datetime(2026, 12, 11, tzinfo=UTC),
            documents={"hmc": readiness},
            artifacts={},
        )
        (tmp_path / SETUP_FILE).write_text(setup.model_dump_json())
    tools = FakeTools(documents)
    result, said = load(connection, tmp_path, pinned, tools)
    assert result.incomplete == [f"hmc: {reason}"]
    assert f"corpus-load: hmc: missing: {reason}" in said
    assert (result.summary.missing, tools.converted, result.failures) == (1, ["ac28-ch3.pdf"], [])
    assert not result.complete


@pytest.mark.parametrize(
    ("written", "reason"),
    [
        pytest.param("{not json", NEVER_RAN, id="unreadable"),
        pytest.param(
            json.dumps(
                {
                    "corpus_version": 1,
                    "complete": False,
                    "checked_at": "2026-12-11T00:00:00Z",
                    "documents": {"hmc": {"ready": False, "detail": "\x1b[31mred\x1b[0m\nnext"}},
                    "artifacts": {},
                }
            ),
            "?[31mred?[0m next",
            id="not-plain",
        ),
    ],
)
def test_what_setup_json_says_is_read_with_care(
    connection: Connection, tmp_path: Path, written: str, reason: str
) -> None:
    """corpus-load prints it: no terminal escape of a file it did not write goes out."""
    pinned, documents = small_corpus(tmp_path)
    (tmp_path / "hmc.pdf").unlink()
    (tmp_path / SETUP_FILE).write_text(written)
    result, _ = load(connection, tmp_path, pinned, FakeTools(documents))
    assert result.incomplete == [f"hmc: {reason}"]


def test_a_setup_that_is_not_ready_converts_nothing(connection: Connection, tmp_path: Path) -> None:
    pinned, documents = small_corpus(tmp_path)
    problem = "model_missing: qwen3-embedding:0.6b is not pulled"
    tools = FakeTools(documents, ollama_problems=[problem])
    result, said = load(connection, tmp_path, pinned, tools)
    assert (tools.asked, tools.converted) == ([True], [])
    assert result.incomplete == [problem]
    assert f"corpus-load: not ready: {problem}" in said
    assert scalars(connection, "SELECT count(*) FROM corpus_documents") == [0]


def test_a_dry_run_needs_the_artifacts_but_not_ollama(
    connection: Connection, tmp_path: Path
) -> None:
    pinned, documents = small_corpus(tmp_path)
    tools = FakeTools(documents, ollama_problems=["model_missing: not pulled"])
    result, _ = load(connection, tmp_path, pinned, tools, dry_run=True)
    assert (tools.asked, tools.converted, result.incomplete) == (
        [False],
        ["hmc.pdf", "ac28-ch3.pdf"],
        [],
    )
    tools = FakeTools(documents, missing_artifacts=["layout: not as pinned"])
    result, _ = load(connection, tmp_path, pinned, tools, dry_run=True)
    assert (tools.converted, result.incomplete) == ([], ["layout: not as pinned"])


def test_a_store_error_fails_only_its_document(connection: Connection, tmp_path: Path) -> None:
    pinned, documents = small_corpus(tmp_path)
    hmc = pinned.documents[0]
    with connection.begin():
        connection.execute(text(DEED), {"sha256": hmc.sha256})
    result, _ = load(connection, tmp_path, pinned, FakeTools(documents))
    assert result.failures == [f"hmc: hmc: sha256 {hmc.sha256[:12]} is stored as a deed"]
    assert scalars(connection, "SELECT section_key FROM code_sections") == ["AC 28-301.1"]


@pytest.mark.parametrize("error", [IntegrityError, DataError])
def test_a_database_refusal_fails_only_its_document(
    connection: Connection,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    error: type[DBAPIError],
) -> None:
    pinned, documents = small_corpus(tmp_path)
    written = store.write_document

    def refuse_the_hmc(connection: Connection, document: Any, **kwargs: Any) -> None:
        if document.id == "hmc":
            raise error("INSERT INTO code_sections ...", {}, Exception("refused"))
        written(connection, document, **kwargs)

    monkeypatch.setattr(store, "write_document", refuse_the_hmc)
    result, _ = load(connection, tmp_path, pinned, FakeTools(documents))
    assert [failure.split(":")[0] for failure in result.failures] == ["hmc"]
    assert scalars(connection, "SELECT section_key FROM code_sections") == ["AC 28-301.1"]


def test_a_dry_run_refuses_what_a_write_would_refuse(
    connection: Connection, tmp_path: Path
) -> None:
    pinned, documents = small_corpus(tmp_path)
    documents["ac28-ch3.pdf"] = (
        Converted(pages=1)
        .heading("§28-301.1 Owner's responsibilities.", 1)
        .text("All buildings shall be maintained in a safe condition.", 2)
        .document
    )
    result, _ = load(connection, tmp_path, pinned, FakeTools(documents), dry_run=True)
    assert result.failures == ["ac28-ch3: AC 28-301.1: pages 1-2 of a 1-page document"]


def test_a_document_that_fails_stops_only_itself(connection: Connection, tmp_path: Path) -> None:
    pinned, documents = small_corpus(tmp_path)
    documents["hmc.pdf"] = (
        Converted(pages=2)
        .heading("\N{SECTION SIGN} 27-2005 Duties of owner.", 1)
        .heading("\N{SECTION SIGN} 27-2005 Duties of owner.", 2)
        .document
    )
    result, said = load(connection, tmp_path, pinned, FakeTools(documents))
    assert result.failures == ["hmc: AC 27-2005 has two headings, on pages 1 and 2"]
    assert "corpus-load: hmc: not loaded: AC 27-2005 has two headings, on pages 1 and 2" in said
    assert (result.summary.converted, result.summary.sections) == (2, 1)
    assert scalars(connection, "SELECT section_key FROM code_sections") == ["AC 28-301.1"]
    assert not result.complete


def test_a_page_count_that_is_not_the_pinned_one_fails_the_document(
    connection: Connection, tmp_path: Path
) -> None:
    pinned, documents = small_corpus(tmp_path)
    documents["ac28-ch3.pdf"].add_page(page_no=2, size=PAGE)
    result, _ = load(connection, tmp_path, pinned, FakeTools(documents))
    assert result.failures == ["ac28-ch3: Docling read 2 pages, the manifest pins 1"]
    assert scalars(connection, "SELECT count(*) FROM corpus_documents") == [1]


def test_an_embedding_that_fails_writes_nothing_of_the_document(
    connection: Connection, tmp_path: Path
) -> None:
    pinned, documents = small_corpus(tmp_path)
    result, _ = load(connection, tmp_path, pinned, FakeTools(documents, embedding_fails=True))
    assert result.failures == ["hmc: /api/embed: HTTP 500", "ac28-ch3: /api/embed: HTTP 500"]
    assert scalars(connection, "SELECT count(*) FROM corpus_documents") == [0]


def test_embeddings_are_asked_for_in_batches(
    connection: Connection, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(load_code, "EMBED_BATCH", 1)
    pinned, documents = small_corpus(tmp_path)
    tools = FakeTools(documents)
    load(connection, tmp_path, pinned, tools)
    assert tools.batches == [1, 1, 1]


def test_only_loads_the_documents_it_names(connection: Connection, tmp_path: Path) -> None:
    pinned, documents = small_corpus(tmp_path)
    tools = FakeTools(documents)
    result, _ = load(connection, tmp_path, pinned, tools, only=["ac28-ch3"])
    assert tools.converted == ["ac28-ch3.pdf"]
    assert result.summary.documents == 1
    assert not result.complete  # the HMC is not loaded yet


def three_codes(folder: Path) -> tuple[Manifest, Manifest, dict[str, DoclingDocument]]:
    """small_corpus with chapter 1 as well, pinned by a manifest of all three; and the
    manifest of the two that a later version keeps."""
    two, documents = small_corpus(folder)
    ch1_pdf, ch1_document = code_pdf(CH1_PAGES)
    write_files(folder, {"ac28-ch1.pdf": ch1_pdf})
    documents["ac28-ch1.pdf"] = ch1_document
    ch1 = document_entry("ac28-ch1", ch1_pdf, pages=1, key_prefix="AC 28-1")
    return manifest(*(d.model_dump() for d in two.documents), ch1), two, documents


def test_a_dry_run_deletes_nothing(connection: Connection, tmp_path: Path) -> None:
    three, two, documents = three_codes(tmp_path)
    assert load(connection, tmp_path, three, FakeTools(documents))[0].complete
    result, _ = load(connection, tmp_path, two, FakeTools(documents), dry_run=True)
    assert (result.summary.pruned, result.complete) == (0, False)
    assert scalars(connection, "SELECT count(*) FROM corpus_documents") == [3]


@pytest.mark.parametrize("dropped", [True, False], ids=["manifest-drops-ch1", "unchanged"])
def test_only_prunes_by_the_whole_manifest(
    connection: Connection, tmp_path: Path, dropped: bool
) -> None:
    three, two, documents = three_codes(tmp_path)
    assert load(connection, tmp_path, three, FakeTools(documents))[0].complete
    pinned = two if dropped else three
    result, _ = load(connection, tmp_path, pinned, FakeTools(documents), only=["ac28-ch3"])
    assert (result.complete, result.summary.pruned) == (True, 1 if dropped else 0)
    assert sorted(scalars(connection, "SELECT sha256 FROM corpus_documents")) == sorted(
        document.sha256 for document in pinned.documents
    )


def test_a_reverted_edition_at_another_url_is_never_taken_for_loaded(
    connection: Connection, tmp_path: Path
) -> None:
    """Version 2 pins a new HMC at another URL, which takes the old one's keys, and a new
    chapter not downloaded yet, so nothing is pruned. Version 3 goes back to version 1,
    on a volume that holds the new HMC's file. The old HMC's row lost its keys: it must
    not count as loaded, or the next prune would delete the new one, and the keys too."""
    v1 = tmp_path / "v1"
    first, documents = small_corpus(v1)
    assert load(connection, v1, first, FakeTools(documents))[0].complete

    v2 = tmp_path / "v2"
    new_pdf, new_document = code_pdf(AMENDED_HMC)
    ch1_pdf, _ = code_pdf(CH1_PAGES)
    ch3 = first.documents[1]
    write_files(v2, {"hmc.pdf": new_pdf, "ac28-ch3.pdf": (v1 / "ac28-ch3.pdf").read_bytes()})
    second = manifest(
        document_entry(
            "hmc", new_pdf, pages=2, key_prefix="AC 27-2", url="https://www.nyc.gov/2026/hmc.pdf"
        ),
        ch3.model_dump(),
        document_entry("ac28-ch1", ch1_pdf, pages=1, key_prefix="AC 28-1"),
        corpus_version=2,
    )
    tools = FakeTools({"hmc.pdf": new_document, "ac28-ch3.pdf": documents["ac28-ch3.pdf"]})
    result, _ = load(connection, v2, second, tools)
    assert (result.summary.converted, result.summary.missing, result.summary.pruned) == (1, 1, 0)
    assert scalars(connection, "SELECT fingerprint FROM corpus_documents ORDER BY id")[0] == (
        store.SUPERSEDED
    )

    keys = scalars(connection, "SELECT section_key FROM code_sections ORDER BY 1")
    result, said = load(connection, v2, first, FakeTools(documents))  # hmc.pdf is the new one
    assert "corpus-load: hmc: loaded already" not in said
    assert any(line.startswith("corpus-load: hmc: missing: ") for line in said)
    assert (result.complete, result.summary.pruned) == (False, 0)
    assert scalars(connection, "SELECT section_key FROM code_sections ORDER BY 1") == keys

    # With the old file back, it is loaded again, and the new edition goes.
    result, said = load(connection, v1, first, FakeTools(documents))
    assert (result.summary.converted, result.complete, result.summary.pruned) == (1, True, 1)
    assert scalars(connection, "SELECT section_key FROM code_sections ORDER BY 1") == [
        "AC 27-2004",
        "AC 27-2005",
        "AC 27-2018",
        "AC 28-301.1",
    ]


def test_a_dropped_document_goes_only_once_everything_pinned_is_loaded(
    connection: Connection, tmp_path: Path
) -> None:
    # Version 1 pins three codes.
    v1 = tmp_path / "v1"
    first, documents = small_corpus(v1)
    ch1_pdf, ch1_document = code_pdf(CH1_PAGES)
    write_files(v1, {"ac28-ch1.pdf": ch1_pdf})
    documents["ac28-ch1.pdf"] = ch1_document
    ch1 = document_entry("ac28-ch1", ch1_pdf, pages=1, key_prefix="AC 28-1")
    three = manifest(*(document.model_dump() for document in first.documents), ch1)
    result, _ = load(connection, v1, three, FakeTools(documents))
    assert result.complete

    # Version 2 amends the HMC and drops chapter 1. Until agents-setup has downloaded the
    # new HMC, the old one stays, and so does chapter 1.
    v2 = tmp_path / "v2"
    second, amended = small_corpus(v2, hmc_pages=AMENDED_HMC, corpus_version=2)
    result, _ = load(connection, v1, second, FakeTools(amended))
    assert (result.summary.missing, result.summary.pruned, result.complete) == (1, 0, False)
    assert scalars(connection, "SELECT section_key FROM code_sections ORDER BY 1") == [
        "AC 27-2004",
        "AC 27-2005",
        "AC 27-2018",
        "AC 28-101.1",
        "AC 28-301.1",
    ]

    # With the new HMC downloaded, it replaces the old one (the same URL), and chapter 1
    # goes.
    result, said = load(connection, v2, second, FakeTools(amended))
    assert result.summary.line() == (
        "corpus-load: documents=2 missing=0 skipped=1 converted=1 sections=2 chunks=2 "
        "embedded=2 pruned=1"
    )
    assert result.complete
    assert f"corpus-load: deleted the code document {ch1['sha256'][:12]}: not pinned" in said
    assert sorted(scalars(connection, "SELECT sha256 FROM corpus_documents")) == sorted(
        document.sha256 for document in second.documents
    )
    assert scalars(connection, "SELECT section_key FROM code_sections ORDER BY 1") == [
        "AC 27-2004",
        "AC 27-2005",
        "AC 28-301.1",
    ]
    [(body,)] = rows(connection, "SELECT text FROM code_sections WHERE section_key = 'AC 27-2005'")
    assert body.endswith("b. The owner shall comply with this code.")


def cite(connection: Connection, key: str) -> None:
    """A report whose one finding cites ``key``, committed."""
    with connection.begin():
        fetched(connection)
        report_store.enqueue(connection, "1008370012")
        run = report_store.claim(connection)
        assert run is not None
        section = checks.read_sections(connection, [key])[key]
        words = " ".join(section.text.split()[-8:])
        one = violation("1")
        found = finding(connection, one.ref, key, evidence=words, action="Comply.")
        report_store.write_report(connection, draft(run, [one], [found]))


def test_a_cited_section_keeps_its_document_from_the_prune(
    connection: Connection, tmp_path: Path
) -> None:
    three, two, documents = three_codes(tmp_path)
    assert load(connection, tmp_path, three, FakeTools(documents))[0].complete
    cite(connection, "AC 28-101.1")

    result, said = load(connection, tmp_path, two, FakeTools(documents))

    assert result.failures == [f"prune: {load_code.CITED}"]
    assert f"corpus-load: nothing pruned: {load_code.CITED}" in said
    assert result.summary.pruned == 0
    assert scalars(connection, "SELECT count(*) FROM corpus_documents") == [3]


def test_an_edition_that_drops_a_cited_section_is_not_loaded(
    connection: Connection, tmp_path: Path
) -> None:
    v1 = tmp_path / "v1"
    first, documents = small_corpus(v1)
    assert load(connection, v1, first, FakeTools(documents))[0].complete
    cite(connection, "AC 27-2005")
    before = rows(connection, "SELECT section_key, document_id, text FROM code_sections ORDER BY 1")

    # The new HMC, at the same URL, has no section 27-2005.
    v2 = tmp_path / "v2"
    second, amended = small_corpus(v2, hmc_pages=(HMC_PAGES[0][:2],), corpus_version=2)
    result, said = load(connection, v2, second, FakeTools(amended))

    assert result.failures == [f"hmc: {load_code.CITED}"]
    assert f"corpus-load: hmc: not loaded: {load_code.CITED}" in said
    assert not result.complete
    assert rows(
        connection, "SELECT section_key, document_id, text FROM code_sections ORDER BY 1"
    ) == (before)


def test_a_loaded_document_takes_the_citation_the_manifest_gives_it(
    connection: Connection, tmp_path: Path
) -> None:
    pinned, documents = small_corpus(tmp_path)
    load(connection, tmp_path, pinned, FakeTools(documents))
    data = pinned.model_dump()
    data["documents"][0].update(
        url="https://www.nyc.gov/assets/moved/hmc.pdf", as_of=date(2026, 5, 1)
    )
    moved = Manifest.model_validate(data)
    query = "SELECT url, edition, as_of FROM corpus_documents WHERE sha256 = :sha256"
    hmc = moved.documents[0]

    _, said = load(connection, tmp_path, moved, FakeTools(documents), dry_run=True)
    assert said[0] == "corpus-load: hmc: loaded already"
    old = pinned.documents[0]
    assert rows(connection, query, sha256=hmc.sha256) == [(old.url, old.edition, old.as_of)]

    result, said = load(connection, tmp_path, moved, FakeTools(documents))
    assert (result.summary.skipped, result.summary.converted) == (2, 0)
    assert said[:2] == [
        "corpus-load: hmc: loaded already; citation updated",
        "corpus-load: ac28-ch3: loaded already",
    ]
    assert rows(connection, query, sha256=hmc.sha256) == [(hmc.url, hmc.edition, hmc.as_of)]


@pytest.fixture
def settings(
    loader_db: Settings, loader_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> Settings:
    """What main() reads: the loaders' database, with its corpus tables empty before and
    after (``loader_engine``), and the pinned embedding model, whatever .env says."""
    chosen = loader_db.model_copy(update={"agents_embed_model": EMBED_TAG})
    monkeypatch.setattr(load_code, "Settings", lambda: chosen)
    return chosen


@pytest.fixture
def local(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> dict[str, DoclingDocument]:
    """main() on small_corpus in ``tmp_path``, with FakeTools for LocalTools."""
    pinned, documents = small_corpus(tmp_path)

    def local_tools(
        given: ModelSettings, manifest: Manifest, artifacts_dir: Path, embed_model: str
    ) -> FakeTools:
        assert (given, manifest) == (settings, pinned)
        return FakeTools(documents, embed_model=embed_model)

    monkeypatch.setattr(load_code, "load_manifest", lambda: pinned)
    monkeypatch.setattr(load_code, "LocalTools", local_tools)
    monkeypatch.setenv("CORPUS_DIR", str(tmp_path))
    return documents


def test_main_writes_only_when_asked_and_then_skips_what_it_wrote(
    local: dict[str, DoclingDocument], loader_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    assert load_code.main([]) == 0
    assert capsys.readouterr().out.splitlines()[-2:] == [
        "corpus-load: documents=2 missing=0 skipped=0 converted=2 sections=4 chunks=3 "
        "embedded=0 pruned=0",
        "corpus-load: dry run: nothing embedded or written (--no-dry-run writes)",
    ]
    with loader_engine.connect() as connection:
        assert scalars(connection, "SELECT count(*) FROM corpus_documents") == [0]

    assert load_code.main(["--no-dry-run", "--strict"]) == 0
    assert capsys.readouterr().out.splitlines()[-2:] == [
        "corpus-load: documents=2 missing=0 skipped=0 converted=2 sections=4 chunks=3 "
        "embedded=3 pruned=0",
        "corpus-load: ready (corpus version 1)",
    ]
    with loader_engine.connect() as connection:
        assert scalars(connection, "SELECT DISTINCT embed_model FROM corpus_documents") == [
            f"{EMBED_TAG}@{load_pins()[EMBED_TAG].digest}"
        ]

    assert load_code.main(["--no-dry-run", "--strict"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "corpus-load: hmc: loaded already",
        "corpus-load: ac28-ch3: loaded already",
        "corpus-load: documents=2 missing=0 skipped=2 converted=0 sections=0 chunks=0 "
        "embedded=0 pruned=0",
        "corpus-load: ready (corpus version 1)",
    ]


def test_main_with_only_says_what_is_left(
    local: dict[str, DoclingDocument], capsys: pytest.CaptureFixture[str]
) -> None:
    assert load_code.main(["--no-dry-run", "--strict", "--only", "ac28-ch3"]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == (
        "corpus-load: done; other documents of the manifest are not loaded yet"
    )


def test_main_exits_0_on_an_incomplete_setup_unless_strict(
    local: dict[str, DoclingDocument], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "hmc.pdf").unlink()
    assert load_code.main(["--no-dry-run"]) == 0
    assert load_code.main(["--no-dry-run", "--strict"]) == 1
    incomplete = f"corpus-load: setup incomplete: hmc: {NEVER_RAN}"
    assert capsys.readouterr().out.splitlines().count(incomplete) == 2


def test_main_exits_1_when_a_document_fails(
    local: dict[str, DoclingDocument], capsys: pytest.CaptureFixture[str]
) -> None:
    local["ac28-ch3.pdf"].add_page(page_no=2, size=PAGE)
    assert load_code.main(["--no-dry-run"]) == 1
    assert capsys.readouterr().out.splitlines()[-1] == (
        "corpus-load: failed: ac28-ch3: Docling read 2 pages, the manifest pins 1"
    )


def test_main_defers_to_a_job_that_holds_the_lock(
    settings: Settings, loader_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    with loader_engine.connect() as worker, try_lock(worker) as taken:
        assert taken
        assert load_code.main(["--no-dry-run"]) == 0
        assert load_code.main(["--no-dry-run", "--strict"]) == 1
    assert (
        capsys.readouterr().out.splitlines()
        == ["corpus-load: deferred: worker busy (another job holds the lock)"] * 2
    )


@pytest.mark.parametrize("tag", ["nomic-embed-text:latest", LLM_TAG])
def test_main_needs_an_embedding_model_that_is_pinned(
    loader_db: Settings,
    tag: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    chosen = loader_db.model_copy(update={"agents_embed_model": tag})
    monkeypatch.setattr(load_code, "Settings", lambda: chosen)
    assert load_code.main(["--no-dry-run"]) == 0
    assert load_code.main(["--no-dry-run", "--strict"]) == 1
    expected = (
        f"corpus-load: setup incomplete: {tag} is not pinned as an embedding model in "
        "agents/models.json"
    )
    assert capsys.readouterr().out.splitlines() == [expected, expected]


class OnePageDeeds:
    """Stands in for LocalDeedTools: every deed is one page."""

    def problems(self) -> list[str]:
        return []

    def ocr(self, path: Path) -> list[ocr_deeds.OcrPage]:
        return [ocr_deeds.OcrPage(1, "text", 0.9)]


def test_main_with_deeds_ocrs_them_after_the_codes_under_the_same_lock(
    local: dict[str, DoclingDocument],
    loader_engine: Engine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    deeds = tmp_path / "deeds"
    deeds.mkdir()
    (deeds / "2024060400557001.pdf").write_bytes(b"%PDF-1.7 a deed")
    monkeypatch.setenv("DEEDS_DIR", str(deeds))
    monkeypatch.setattr(ocr_deeds, "recorded_lots", lambda: {"2024060400557001": "1008370012"})
    monkeypatch.setattr(ocr_deeds, "LocalDeedTools", lambda manifest, folder: OnePageDeeds())

    assert load_code.main(["--no-dry-run", "--strict", "--deeds"]) == 0

    out = capsys.readouterr().out.splitlines()
    codes = out.index("corpus-load: ready (corpus version 1)")
    assert out[codes - 1].startswith("corpus-load: documents=2 ")
    assert out[codes + 1 :] == [
        "deeds-ocr: 2024060400557001: OCR, lot 1008370012",
        "deeds-ocr: 2024060400557001: 1 pages (0 without text), OCR score mean 0.900, "
        "lowest 0.900, 0 s",
        "deeds-ocr: 2024060400557001: written",
        "deeds-ocr: deeds=1 skipped=0 ocr=1 pages_ocr=1 unlinked=0 left_out=0",
    ]
    with loader_engine.connect() as connection:
        assert scalars(connection, "SELECT kind FROM corpus_documents ORDER BY kind") == [
            "code",
            "code",
            "deed",
        ]


def test_main_with_deeds_fails_when_a_deed_does_and_is_strict_about_unlinked_ones(
    local: dict[str, DoclingDocument],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    deeds = tmp_path / "deeds"
    deeds.mkdir()
    (deeds / "2024060400557001.pdf").write_bytes(b"%PDF-1.7 a deed")
    monkeypatch.setenv("DEEDS_DIR", str(deeds))
    monkeypatch.setattr(ocr_deeds, "recorded_lots", dict)  # no lot anywhere

    assert load_code.main(["--no-dry-run", "--deeds"]) == 0
    assert load_code.main(["--no-dry-run", "--deeds", "--strict"]) == 1
    assert (
        capsys.readouterr()
        .out.splitlines()[-1]
        .startswith("deeds-ocr: incomplete: 2024060400557001: no lot: ")
    )


def test_deeds_come_after_every_code_document(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stopped:
        load_code.main(["--deeds", "--only", "hmc"])
    assert stopped.value.code == 2
    assert "--deeds loads every code document first" in capsys.readouterr().err
