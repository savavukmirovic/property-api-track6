"""The corpus tables (Alembic 0011 and 0012), as the loaders and retrieval rely on them.

The tests that use the database work inside a transaction on the session's throwaway
database and roll it back; they expect the corpus tables to start empty. The section key
CHECK must hold the pattern of ``CORPUS_KEY_PATTERN``: the two are compared as text, and
key by key over every section the recorded violations cite.
"""

import re
from collections.abc import Iterator
from datetime import date
from typing import Any, Final

import psycopg
import pytest
from sqlalchemy import Connection, TextClause, create_engine, text
from sqlalchemy.exc import DataError, DBAPIError, IntegrityError

from agents.embed import EMBEDDING_DIMENSIONS
from agents.sections import CORPUS_KEY_PATTERN, IN_CORPUS, Family, family, find_sections, is_key
from agents.settings import Settings
from evals.golden import load_retrieval, recorded_violations

CORPUS_TABLES: Final = (
    "corpus_documents",
    "corpus_pages",
    "corpus_page_readings",
    "code_sections",
    "code_chunks",
)

INSERT_DOCUMENT: Final = text(
    """
    INSERT INTO corpus_documents
        (kind, sha256, page_count, fingerprint, edition, as_of, url, embed_model,
         acris_document_id, bbl)
    VALUES
        (:kind, :sha256, :page_count, :fingerprint, :edition, :as_of, :url, :embed_model,
         :acris_document_id, :bbl)
    RETURNING id
    """
)
INSERT_PAGE: Final = text(
    """
    INSERT INTO corpus_pages (document_id, page, text, ocr_score)
    VALUES (:document_id, :page, :text, :ocr_score)
    """
)
INSERT_SECTION: Final = text(
    """
    INSERT INTO code_sections
        (section_key, document_id, title, page_start, page_end, text, page_breaks)
    VALUES
        (:section_key, :document_id, :title, :page_start, :page_end, :text, :page_breaks)
    """
)
INSERT_CHUNK: Final = text(
    """
    INSERT INTO code_chunks (section, chunk_index, page, content, embedding)
    VALUES (:section, :chunk_index, :page, :content, CAST(:embedding AS vector))
    """
)

SECTION_TEXT: Final = (
    "\N{SECTION SIGN} 27-2005 Duties of owner. a. The owner of a multiple dwelling shall keep "
    "the premises in good repair. b. The owner shall be responsible for compliance."
)
# Where page 8 starts in SECTION_TEXT: at "b."
PAGE_8_AT: Final = SECTION_TEXT.index("b. The owner")

# Keys on either side of the pattern's edges, beside the ones the violations cite.
EDGE_KEYS: Final = (
    "AC 27-2000",
    "AC 27-2999",
    "AC 27-1999",
    "AC 27-3000",
    "AC 27-20055",
    "AC 27-205",
    "AC 27-2046.9",
    "AC 28-100",
    "AC 28-399",
    "AC 28-099",
    "AC 28-400",
    "AC 28-105.10",
    "AC 28-0301.1",
    "AC 28-3011",
    "AC 28-30111",
    "AC 28-30",
    "AC 28-301.1.2.3",
    "AC 28-301.1.",
    "AC 28-301..1",
    "AC 28-301.a",
    "AC 28-301.1a",
    "AC 28-301,1",
    "AC 28-301.1(a)",
    "AC 27-2005, 2007",
    "AC 28-301.1|AC 27-2005",
    "XAC 28-301.1",
    "AC 28-301.1X",
    "ac 28-301.1",
    "AC28-301.1",
    "AC  28-301.1",
    "AC 27 2005",
    " AC 28-301.1",
    "AC 28-301.1 ",
    "AC 28-301.1\n",
    "AC 28\N{EN DASH}301.1",
    "AC 27\N{EN DASH}2005",
    "AC\N{NO-BREAK SPACE}28-301.1",
    "AC 28-301.1\N{NO-BREAK SPACE}",
    "BC 28-301.1",
    "28-301.1",
    "\N{SECTION SIGN} 28-301.1",
    "AC",
    "",
)


def cited_keys() -> set[str]:
    """Every key the recorded violations cite, in the corpus or not, and every expected key."""
    cited = {
        ref.key
        for violation in recorded_violations()
        for cited_text in (violation.text, *violation.law_texts)
        for ref in find_sections(cited_text)
    }
    return cited | {key for query in load_retrieval() for key in query.expected}


CANDIDATE_KEYS: Final = sorted(cited_keys() | set(EDGE_KEYS))


def vector(axis: int | None, dimensions: int = EMBEDDING_DIMENSIONS) -> str:
    """A unit vector along one axis (the zero vector for None), in pgvector's text form."""
    return "[" + ",".join("1" if i == axis else "0" for i in range(dimensions)) + "]"


def code_document(**changes: Any) -> dict[str, Any]:
    return {
        "kind": "code",
        "sha256": "c" * 64,
        "page_count": 211,
        "fingerprint": "docling 2.158.0, sections v1, chunks 512",
        "edition": "Housing Maintenance Code, as amended through 2025",
        "as_of": date(2025, 12, 31),
        "url": "https://example.org/hmc.pdf",
        "embed_model": "qwen3-embedding:0.6b@sha256:" + "0" * 64,
        "acris_document_id": None,
        "bbl": None,
        **changes,
    }


def deed(**changes: Any) -> dict[str, Any]:
    return {
        "kind": "deed",
        "sha256": "d" * 64,
        "page_count": 4,
        "fingerprint": "rapidocr full page, en",
        "edition": None,
        "as_of": None,
        "url": None,
        "embed_model": None,
        "acris_document_id": "2024060400557001",
        "bbl": "1008370012",
        **changes,
    }


def page(document_id: int, **changes: Any) -> dict[str, Any]:
    return {"document_id": document_id, "page": 1, "text": "", "ocr_score": None, **changes}


def section(document_id: int, **changes: Any) -> dict[str, Any]:
    return {
        "section_key": "AC 27-2005",
        "document_id": document_id,
        "title": "Duties of owner.",
        "page_start": 7,
        "page_end": 8,
        "text": SECTION_TEXT,
        "page_breaks": [PAGE_8_AT],
        **changes,
    }


def chunk(**changes: Any) -> dict[str, Any]:
    return {
        "section": "AC 27-2005",
        "chunk_index": 0,
        "page": 7,
        "content": SECTION_TEXT,
        "embedding": vector(0),
        **changes,
    }


def constraint_of(error: DBAPIError) -> str | None:
    assert isinstance(error.orig, psycopg.Error)
    return error.orig.diag.constraint_name


def count_rows(connection: Connection, table: str) -> int:
    assert table in CORPUS_TABLES
    query = text(f"SELECT count(*) FROM {table}")  # noqa: S608 - one of CORPUS_TABLES
    return int(connection.execute(query).scalar_one())


def refusal(connection: Connection, statement: TextClause, params: dict[str, Any]) -> str | None:
    """The constraint that refuses the statement; the transaction goes on."""
    with pytest.raises(IntegrityError) as refused, connection.begin_nested():
        connection.execute(statement, params)
    return constraint_of(refused.value)


@pytest.fixture
def connection(migrated_db: Settings) -> Iterator[Connection]:
    """A connection to the session's database whose work is rolled back afterwards."""
    engine = create_engine(migrated_db.database_url)
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            rows = {table: count_rows(connection, table) for table in CORPUS_TABLES}
            assert not any(rows.values()), f"another test left corpus rows behind: {rows}"
            yield connection
        finally:
            transaction.rollback()
    engine.dispose()


@pytest.fixture
def document_id(connection: Connection) -> int:
    """A stored code document."""
    return int(connection.execute(INSERT_DOCUMENT, code_document()).scalar_one())


@pytest.fixture
def deed_id(connection: Connection) -> int:
    """A stored deed."""
    return int(connection.execute(INSERT_DOCUMENT, deed()).scalar_one())


@pytest.fixture
def section_key(connection: Connection, document_id: int) -> str:
    """A stored section, AC 27-2005 on pages 7 and 8."""
    connection.execute(INSERT_SECTION, section(document_id))
    return "AC 27-2005"


# The section key CHECK and CORPUS_KEY_PATTERN


def test_the_section_key_check_holds_the_corpus_key_pattern(connection: Connection) -> None:
    definition = connection.execute(
        text(
            """
            SELECT pg_get_constraintdef(oid) FROM pg_constraint
            WHERE conname = 'code_sections_section_key_check'
            """
        )
    ).scalar_one()
    found = re.fullmatch(r"CHECK \(\(section_key ~ '(?P<regex>.*)'::text\)\)", definition)

    assert found is not None, definition
    assert found["regex"] == f"^(?:{CORPUS_KEY_PATTERN})$"


def test_the_candidate_keys_reach_both_sides_of_the_pattern() -> None:
    """Keys of both families in the corpus, of every family outside it, and non-keys."""
    inside = [key for key in CANDIDATE_KEYS if re.fullmatch(CORPUS_KEY_PATTERN, key)]
    outside = [key for key in CANDIDATE_KEYS if not re.fullmatch(CORPUS_KEY_PATTERN, key)]

    assert len(inside) >= 40
    assert {family(key) for key in inside} == IN_CORPUS
    assert {family(key) for key in outside if is_key(key)} == set(Family) - IN_CORPUS
    assert len([key for key in outside if not is_key(key)]) >= 20


def test_the_database_accepts_exactly_the_section_keys_python_accepts(
    connection: Connection, document_id: int
) -> None:
    accepted = set()
    for key in CANDIDATE_KEYS:
        try:
            with connection.begin_nested():
                connection.execute(INSERT_SECTION, section(document_id, section_key=key))
        except IntegrityError as error:
            assert constraint_of(error) == "code_sections_section_key_check", key
        else:
            accepted.add(key)

    assert accepted == {key for key in CANDIDATE_KEYS if re.fullmatch(CORPUS_KEY_PATTERN, key)}


# Documents


@pytest.mark.parametrize(
    "document",
    [
        code_document(),
        code_document(page_count=1),
        code_document(url="https://example.org:8443/codes/hmc.pdf?edition=2025#page=7"),
        deed(),
        deed(acris_document_id="FT_1760007111576"),
        deed(url="https://example.org/deeds/2024060400557001"),
    ],
)
def test_code_documents_and_deeds_are_stored(
    connection: Connection, document: dict[str, Any]
) -> None:
    connection.execute(INSERT_DOCUMENT, document)


@pytest.mark.parametrize(
    "changes",
    [
        {"edition": None},
        {"edition": ""},
        {"as_of": None},
        {"url": None},
        {"embed_model": None},
        {"embed_model": ""},
        {"acris_document_id": "2024060400557001"},
        {"bbl": "1008370012"},
    ],
)
def test_a_code_document_carries_its_citation_and_embedding_model(
    connection: Connection, changes: dict[str, Any]
) -> None:
    assert refusal(connection, INSERT_DOCUMENT, code_document(**changes)) == (
        "corpus_documents_code_check"
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"acris_document_id": None},
        {"bbl": None},
        {"edition": "2024"},
        {"as_of": date(2024, 6, 4)},
        {"embed_model": "qwen3-embedding:0.6b"},
    ],
)
def test_a_deed_is_tied_to_its_lot_and_never_embedded(
    connection: Connection, changes: dict[str, Any]
) -> None:
    assert refusal(connection, INSERT_DOCUMENT, deed(**changes)) == "corpus_documents_deed_check"


@pytest.mark.parametrize(
    ("document", "constraint"),
    [
        (code_document(kind="rule"), "corpus_documents_kind_check"),
        (code_document(sha256="C" * 64), "corpus_documents_sha256_check"),
        (code_document(sha256="c" * 63), "corpus_documents_sha256_check"),
        (code_document(sha256="c" * 65), "corpus_documents_sha256_check"),
        (code_document(page_count=0), "corpus_documents_page_count_check"),
        (code_document(fingerprint=""), "corpus_documents_fingerprint_check"),
        (code_document(url="http://example.org/hmc.pdf"), "corpus_documents_url_check"),
        (code_document(url="javascript:alert('https://x')"), "corpus_documents_url_check"),
        (code_document(url=" https://example.org/hmc.pdf"), "corpus_documents_url_check"),
        (code_document(url="HTTPS://example.org/hmc.pdf"), "corpus_documents_url_check"),
        (code_document(url="https://"), "corpus_documents_url_check"),
        (code_document(url="https:///hmc.pdf"), "corpus_documents_url_check"),
        (code_document(url="https://exa mple.org/hmc.pdf"), "corpus_documents_url_check"),
        (code_document(url="https://example.org/hmc.pdf\n"), "corpus_documents_url_check"),
        (deed(acris_document_id="202406040055700"), "corpus_documents_acris_document_id_check"),
        (deed(acris_document_id="20240604005570012"), "corpus_documents_acris_document_id_check"),
        (deed(acris_document_id="FT_176000711157"), "corpus_documents_acris_document_id_check"),
        (deed(acris_document_id="FT_17600071115761"), "corpus_documents_acris_document_id_check"),
        (deed(acris_document_id="ft_1760007111576"), "corpus_documents_acris_document_id_check"),
        (deed(bbl="0008370012"), "corpus_documents_bbl_check"),
        (deed(bbl="100837001"), "corpus_documents_bbl_check"),
    ],
)
def test_document_fields_keep_their_shape(
    connection: Connection, document: dict[str, Any], constraint: str
) -> None:
    assert refusal(connection, INSERT_DOCUMENT, document) == constraint


def test_a_pdf_is_stored_once(connection: Connection, document_id: int) -> None:
    assert refusal(connection, INSERT_DOCUMENT, code_document()) == "corpus_documents_sha256_key"


def test_an_acris_document_is_stored_once(connection: Connection, deed_id: int) -> None:
    assert refusal(connection, INSERT_DOCUMENT, deed(sha256="e" * 64)) == (
        "corpus_documents_acris_document_id_key"
    )


# Pages


@pytest.mark.parametrize("score", [None, 0.0, 0.97, 1.0])
def test_a_page_is_stored_with_or_without_a_score(
    connection: Connection, deed_id: int, score: float | None
) -> None:
    connection.execute(INSERT_PAGE, page(deed_id, ocr_score=score))


def test_a_page_is_stored_once(connection: Connection, deed_id: int) -> None:
    connection.execute(INSERT_PAGE, page(deed_id))

    assert refusal(connection, INSERT_PAGE, page(deed_id, ocr_score=0.5)) == "corpus_pages_pkey"


@pytest.mark.parametrize(
    ("changes", "constraint"),
    [
        ({"page": 0}, "corpus_pages_page_check"),
        ({"ocr_score": 1.5}, "corpus_pages_ocr_score_check"),
        ({"ocr_score": -0.1}, "corpus_pages_ocr_score_check"),
        ({"ocr_score": float("nan")}, "corpus_pages_ocr_score_check"),
        ({"document_id": 0}, "corpus_pages_document_id_fkey"),
    ],
)
def test_page_fields_keep_their_shape(
    connection: Connection, deed_id: int, changes: dict[str, Any], constraint: str
) -> None:
    assert refusal(connection, INSERT_PAGE, {**page(deed_id), **changes}) == constraint


# The OCR escalation's readings (migration 0016)

VISION_MODEL: Final = "ollama/glm-ocr:latest@sha256:" + "a" * 64
INSERT_READING: Final = text(
    """
    INSERT INTO corpus_page_readings (document_id, page, engine, model, text, ocr_score)
    VALUES (:document_id, :page, :engine, :model, :text, :ocr_score)
    """
)


def reading(document_id: int, **changes: Any) -> dict[str, Any]:
    return {
        "document_id": document_id,
        "page": 1,
        "engine": "vision",
        "model": VISION_MODEL,
        "text": "read again",
        "ocr_score": 0.9,
        **changes,
    }


def test_a_page_holds_rapidocrs_text_unless_it_says_otherwise(
    connection: Connection, deed_id: int
) -> None:
    connection.execute(INSERT_PAGE, page(deed_id))
    source = connection.execute(text("SELECT text_source FROM corpus_pages")).scalar_one()
    assert source == "rapidocr"
    assert (
        refusal(
            connection,
            text("UPDATE corpus_pages SET text_source = 'tesseract' WHERE document_id = :id"),
            {"id": deed_id},
        )
        == "corpus_pages_text_source_check"
    )


def test_both_readings_of_a_page_are_kept_and_go_with_the_page(
    connection: Connection, deed_id: int
) -> None:
    connection.execute(INSERT_PAGE, page(deed_id))
    connection.execute(INSERT_READING, reading(deed_id))
    connection.execute(INSERT_READING, reading(deed_id, engine="rapidocr", model=None))
    assert refusal(connection, INSERT_READING, reading(deed_id)) == "corpus_page_readings_pkey"

    connection.execute(text("DELETE FROM corpus_pages WHERE document_id = :id"), {"id": deed_id})

    assert count_rows(connection, "corpus_page_readings") == 0


@pytest.mark.parametrize(
    ("changes", "constraint"),
    [
        ({"engine": "tesseract"}, "corpus_page_readings_engine_check"),
        ({"model": None}, "corpus_page_readings_model_check"),
        ({"engine": "rapidocr"}, "corpus_page_readings_model_check"),
        ({"model": "glm-ocr:latest"}, "corpus_page_readings_model_pattern_check"),
        ({"ocr_score": 1.5}, "corpus_page_readings_ocr_score_check"),
        ({"page": 2}, "corpus_page_readings_page_fkey"),
    ],
)
def test_reading_fields_keep_their_shape(
    connection: Connection, deed_id: int, changes: dict[str, Any], constraint: str
) -> None:
    connection.execute(INSERT_PAGE, page(deed_id))
    assert refusal(connection, INSERT_READING, {**reading(deed_id), **changes}) == constraint


# Sections


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"page_start": 1, "page_end": 1, "page_breaks": []},
        {"page_end": 7, "page_breaks": []},
        {"page_end": 9, "page_breaks": [10, 20]},
        {"page_end": 9, "page_breaks": [PAGE_8_AT, PAGE_8_AT]},
    ],
)
def test_sections_on_one_page_or_several_are_stored(
    connection: Connection, document_id: int, changes: dict[str, Any]
) -> None:
    connection.execute(INSERT_SECTION, section(document_id, **changes))


@pytest.mark.parametrize(
    ("changes", "constraint"),
    [
        ({"title": ""}, "code_sections_title_check"),
        ({"text": "", "page_end": 7, "page_breaks": []}, "code_sections_text_check"),
        ({"page_start": 0, "page_end": 0, "page_breaks": []}, "code_sections_pages_check"),
        ({"page_breaks": []}, "code_sections_page_breaks_check"),
        ({"page_breaks": [PAGE_8_AT, PAGE_8_AT + 1]}, "code_sections_page_breaks_check"),
        ({"page_breaks": [0]}, "code_sections_page_breaks_check"),
        ({"page_breaks": [len(SECTION_TEXT)]}, "code_sections_page_breaks_check"),
        ({"page_breaks": [None]}, "code_sections_page_breaks_check"),
        ({"document_id": 0}, "code_sections_document_id_fkey"),
    ],
)
def test_section_fields_keep_their_shape(
    connection: Connection, document_id: int, changes: dict[str, Any], constraint: str
) -> None:
    assert refusal(connection, INSERT_SECTION, {**section(document_id), **changes}) == constraint


def test_a_section_cannot_end_before_it_starts(connection: Connection, document_id: int) -> None:
    backwards = section(document_id, page_start=8, page_end=7, page_breaks=[])

    assert refusal(connection, INSERT_SECTION, backwards) in {
        "code_sections_pages_check",
        "code_sections_page_breaks_check",
    }


def test_a_section_key_is_stored_once(connection: Connection, section_key: str) -> None:
    document = int(connection.execute(INSERT_DOCUMENT, code_document(sha256="b" * 64)).scalar_one())

    assert refusal(connection, INSERT_SECTION, section(document)) == "code_sections_pkey"


def test_a_section_cannot_belong_to_a_deed(connection: Connection, deed_id: int) -> None:
    assert refusal(connection, INSERT_SECTION, section(deed_id)) == (
        "code_sections_document_id_fkey"
    )


def test_a_section_cannot_say_its_document_is_a_deed(connection: Connection, deed_id: int) -> None:
    statement = text(
        """
        INSERT INTO code_sections
            (section_key, document_id, document_kind, title, page_start, page_end, text,
             page_breaks)
        VALUES
            (:section_key, :document_id, 'deed', :title, :page_start, :page_end, :text,
             :page_breaks)
        """
    )

    assert refusal(connection, statement, section(deed_id)) == "code_sections_document_kind_check"


# Chunks


@pytest.mark.parametrize("changes", [{}, {"page": 1}, {"chunk_index": 1, "page": 8}])
def test_chunks_are_stored(
    connection: Connection, section_key: str, changes: dict[str, Any]
) -> None:
    connection.execute(INSERT_CHUNK, chunk(**changes))


def test_a_chunk_needs_a_stored_section(connection: Connection, section_key: str) -> None:
    assert refusal(connection, INSERT_CHUNK, chunk(section="AC 27-2006")) == (
        "code_chunks_section_fkey"
    )


def test_a_chunk_number_is_used_once_in_a_section(connection: Connection, section_key: str) -> None:
    connection.execute(INSERT_CHUNK, chunk())

    assert refusal(connection, INSERT_CHUNK, chunk(embedding=vector(1))) == (
        "code_chunks_section_chunk_index_key"
    )


@pytest.mark.parametrize(
    ("changes", "constraint"),
    [
        ({"chunk_index": -1}, "code_chunks_chunk_index_check"),
        ({"page": 0}, "code_chunks_page_check"),
        ({"content": ""}, "code_chunks_content_check"),
        ({"embedding": vector(None)}, "code_chunks_embedding_check"),
    ],
)
def test_chunk_fields_keep_their_shape(
    connection: Connection, section_key: str, changes: dict[str, Any], constraint: str
) -> None:
    assert refusal(connection, INSERT_CHUNK, chunk(**changes)) == constraint


def test_the_embedding_column_has_the_embedding_model_s_size(connection: Connection) -> None:
    column_type = connection.execute(
        text(
            """
            SELECT format_type(atttypid, atttypmod) FROM pg_attribute
            WHERE attrelid = 'code_chunks'::regclass AND attname = 'embedding'
            """
        )
    ).scalar_one()

    assert column_type == f"vector({EMBEDDING_DIMENSIONS})"


@pytest.mark.parametrize("dimensions", [EMBEDDING_DIMENSIONS - 1, EMBEDDING_DIMENSIONS + 1])
def test_an_embedding_of_another_size_is_refused(
    connection: Connection, section_key: str, dimensions: int
) -> None:
    expected = f"expected {EMBEDDING_DIMENSIONS} dimensions, not {dimensions}"
    with pytest.raises(DataError, match=expected), connection.begin_nested():
        connection.execute(INSERT_CHUNK, chunk(embedding=vector(0, dimensions)))


def test_deleting_a_document_deletes_its_pages_sections_and_chunks(
    connection: Connection, document_id: int, section_key: str
) -> None:
    connection.execute(INSERT_PAGE, page(document_id, page=7))
    connection.execute(INSERT_CHUNK, chunk())

    connection.execute(text("DELETE FROM corpus_documents WHERE id = :id"), {"id": document_id})

    left = connection.execute(
        text(
            """
            SELECT (SELECT count(*) FROM corpus_pages WHERE document_id = :id),
                   (SELECT count(*) FROM code_sections WHERE document_id = :id),
                   (SELECT count(*) FROM code_chunks WHERE section = :key)
            """
        ),
        {"id": document_id, "key": section_key},
    ).one()
    assert tuple(left) == (0, 0, 0)


# Search


def test_chunks_are_found_by_english_words(connection: Connection, section_key: str) -> None:
    connection.execute(INSERT_CHUNK, chunk())

    found = connection.execute(
        text(
            """
            SELECT chunk_index FROM code_chunks
            WHERE section = :key
              AND content_tsv @@ plainto_tsquery('english', 'owners repairing premises')
            """
        ),
        {"key": section_key},
    ).scalars()

    assert list(found) == [0]


def test_the_nearest_chunk_by_cosine_distance_comes_first(
    connection: Connection, section_key: str
) -> None:
    connection.execute(INSERT_CHUNK, chunk(chunk_index=0, embedding=vector(0)))
    connection.execute(INSERT_CHUNK, chunk(chunk_index=1, embedding=vector(1)))

    nearest = connection.execute(
        text(
            """
            SELECT chunk_index FROM code_chunks
            WHERE section = :key
            ORDER BY embedding <=> CAST(:query AS vector)
            LIMIT 1
            """
        ),
        {"key": section_key, "query": vector(1)},
    ).scalar_one()

    assert nearest == 1


def test_the_hnsw_index_serves_cosine_search(connection: Connection) -> None:
    connection.execute(text("SET LOCAL enable_seqscan = off"))

    plan = connection.execute(
        text(
            """
            EXPLAIN SELECT id FROM code_chunks
            ORDER BY embedding <=> CAST(:query AS vector) LIMIT 40
            """
        ),
        {"query": vector(0)},
    ).scalars()

    assert "code_chunks_embedding_idx" in "\n".join(plan)


def test_the_gin_index_serves_full_text_search(connection: Connection) -> None:
    connection.execute(text("SET LOCAL enable_seqscan = off"))

    plan = connection.execute(
        text(
            """
            EXPLAIN SELECT id FROM code_chunks
            WHERE content_tsv @@ plainto_tsquery('english', 'owner')
            """
        )
    ).scalars()

    assert "code_chunks_content_tsv_idx" in "\n".join(plan)
