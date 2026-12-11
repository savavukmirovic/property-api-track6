import asyncio
import uuid
from collections.abc import Iterator
from typing import Any

import asyncpg
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Row, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.settings import Settings
from tests.conftest import TEST_DB, _admin_execute, make_settings

CORPUS_TABLES = {"corpus_documents", "corpus_pages", "code_sections", "code_chunks"}


async def test_core_tables_exist(db_session: AsyncSession) -> None:
    result = await db_session.execute(
        text(
            """
            SELECT table_name FROM information_schema.tables
            WHERE table_schema = 'public'
              AND table_name IN (
                'pluto', 'building_footprints', 'acris_codes', 'acris_legals',
                'acris_master', 'acris_parties', 'dob_violations', 'ecb_violations',
                'hpd_violations', 'dob_permits', 'bbl_fetches', 'dataset_freshness',
                'ingest_runs'
              )
            ORDER BY table_name
            """
        )
    )
    names = [row[0] for row in result]
    assert len(names) == 13


async def test_building_footprints_uses_upstream_mappluto_bbl_column(
    db_session: AsyncSession,
) -> None:
    result = await db_session.execute(
        text(
            """
            SELECT column_name FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'building_footprints'
            """
        )
    )
    columns = {row[0] for row in result}

    assert "mappluto_bbl" in columns
    assert "mpluto_bbl" not in columns


async def test_per_lot_tables_are_unique_per_lot_not_per_source_record(
    db_session: AsyncSession,
) -> None:
    """0010: (bbl, <source key>) is unique; the source-only primary keys are gone."""
    expected = {
        "dob_violations_lot_key": "(bbl, source, violation_id) NULLS NOT DISTINCT",
        "ecb_violations_lot_key": "(bbl, ecb_violation_number) NULLS NOT DISTINCT",
        "hpd_violations_lot_key": "(bbl, violationid) NULLS NOT DISTINCT",
        "dob_permits_lot_key": "(bbl, source, permit_id) NULLS NOT DISTINCT",
    }
    result = await db_session.execute(
        text(
            """
            SELECT indexname, indexdef FROM pg_indexes
            WHERE schemaname = 'public' AND indexname = ANY(:names)
            """
        ),
        {"names": list(expected)},
    )
    indexes = {row.indexname: row.indexdef for row in result}
    assert set(indexes) == set(expected)
    for name, columns in expected.items():
        assert indexes[name].startswith("CREATE UNIQUE INDEX")
        assert indexes[name].endswith(columns)

    old_pkeys = (
        await db_session.execute(
            text(
                """
                SELECT conname FROM pg_constraint
                WHERE contype = 'p' AND conrelid::regclass::text = ANY(:tables)
                """
            ),
            {"tables": ["dob_violations", "ecb_violations", "hpd_violations", "dob_permits"]},
        )
    ).scalars()
    assert list(old_pkeys) == []


async def test_corpus_tables_exist(db_session: AsyncSession) -> None:
    """0012: the four corpus tables."""
    tables = await db_session.execute(
        text(
            """
            SELECT table_name FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name = ANY(:names)
            """
        ),
        {"names": sorted(CORPUS_TABLES)},
    )
    assert set(tables.scalars()) == CORPUS_TABLES


async def test_pgvector_is_installed(db_session: AsyncSession) -> None:
    """0011."""
    vector = await db_session.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'"))
    assert vector.scalar_one_or_none() == 1


async def _column(db_session: AsyncSession, table: str, column: str) -> Row[Any]:
    """A column's type, NOT NULL, generated kind ('s' for stored) and expression."""
    result = await db_session.execute(
        text(
            """
            SELECT format_type(a.atttypid, a.atttypmod) AS type, a.attnotnull AS not_null,
                   a.attgenerated::text AS generated,
                   pg_get_expr(d.adbin, d.adrelid) AS expression
            FROM pg_attribute a
            LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
            WHERE a.attrelid = CAST(:table AS regclass) AND a.attname = :column
            """
        ),
        {"table": table, "column": column},
    )
    return result.one()


async def test_chunk_embeddings_are_1024_dimension_vectors(db_session: AsyncSession) -> None:
    embedding = await _column(db_session, "code_chunks", "embedding")
    assert (embedding.type, embedding.not_null) == ("vector(1024)", True)


async def test_chunk_content_has_a_stored_english_tsvector(db_session: AsyncSession) -> None:
    tsvector = await _column(db_session, "code_chunks", "content_tsv")
    assert (tsvector.type, tsvector.generated, tsvector.expression) == (
        "tsvector",
        "s",
        "to_tsvector('english'::regconfig, content)",
    )


# Every index on the corpus tables, and what it covers.
CORPUS_INDEXES = {
    "corpus_documents_pkey": "USING btree (id)",
    "corpus_documents_sha256_key": "USING btree (sha256)",
    "corpus_documents_acris_document_id_key": "USING btree (acris_document_id)",
    "corpus_documents_id_kind_key": "USING btree (id, kind)",
    "corpus_documents_bbl_idx": "USING btree (bbl)",
    "corpus_pages_pkey": "USING btree (document_id, page)",
    "code_sections_pkey": "USING btree (section_key)",
    "code_sections_document_id_idx": "USING btree (document_id)",
    "code_chunks_pkey": "USING btree (id)",
    "code_chunks_section_chunk_index_key": "USING btree (section, chunk_index)",
    "code_chunks_embedding_idx": "USING hnsw (embedding vector_cosine_ops)",
    "code_chunks_content_tsv_idx": "USING gin (content_tsv)",
}


async def _corpus_indexes(db_session: AsyncSession) -> dict[str, str]:
    result = await db_session.execute(
        text(
            """
            SELECT indexname, indexdef FROM pg_indexes
            WHERE schemaname = 'public' AND tablename = ANY(:tables)
            """
        ),
        {"tables": sorted(CORPUS_TABLES)},
    )
    return {row.indexname: row.indexdef for row in result}


async def test_the_corpus_tables_have_exactly_these_indexes(db_session: AsyncSession) -> None:
    assert set(await _corpus_indexes(db_session)) == set(CORPUS_INDEXES)


@pytest.mark.parametrize(("name", "covers"), sorted(CORPUS_INDEXES.items()))
async def test_each_corpus_index_covers_its_columns(
    db_session: AsyncSession, name: str, covers: str
) -> None:
    indexes = await _corpus_indexes(db_session)
    assert indexes.get(name, "").endswith(covers)


async def test_the_corpus_keys_are_unique_indexes(db_session: AsyncSession) -> None:
    unique = {
        name
        for name, definition in (await _corpus_indexes(db_session)).items()
        if definition.startswith("CREATE UNIQUE INDEX")
    }
    assert unique == {name for name in CORPUS_INDEXES if name.endswith(("_pkey", "_key"))}


async def test_corpus_foreign_keys_cascade_and_point_only_at_corpus_tables(
    db_session: AsyncSession,
) -> None:
    """Pages and sections go with their document, chunks with their section. A section
    names its document's kind, so it can only belong to a code document. No key points
    at a Track 1 table."""
    result = await db_session.execute(
        text(
            """
            SELECT conname, pg_get_constraintdef(oid) AS definition FROM pg_constraint
            WHERE contype = 'f' AND conrelid::regclass::text = ANY(:tables)
            """
        ),
        {"tables": sorted(CORPUS_TABLES)},
    )
    keys = {row.conname: row.definition for row in result}

    assert keys == {
        "corpus_pages_document_id_fkey": (
            "FOREIGN KEY (document_id) REFERENCES corpus_documents(id) ON DELETE CASCADE"
        ),
        "code_sections_document_id_fkey": (
            "FOREIGN KEY (document_id, document_kind) REFERENCES corpus_documents(id, kind)"
            " ON DELETE CASCADE"
        ),
        "code_chunks_section_fkey": (
            "FOREIGN KEY (section) REFERENCES code_sections(section_key) ON DELETE CASCADE"
        ),
    }


@pytest.fixture
def empty_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[Settings]:
    """An empty database of its own: a round trip must not touch the shared one."""
    base = make_settings()
    name = f"{TEST_DB}_{uuid.uuid4().hex[:8]}"
    asyncio.run(_admin_execute(base, f'CREATE DATABASE "{name}"'))
    monkeypatch.setenv("POSTGRES_DB", name)
    try:
        yield make_settings(postgres_db=name)
    finally:
        asyncio.run(_admin_execute(base, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


# What a migration can change, read from the catalog. Extension objects count: a downgrade
# that leaves pgvector behind shows up in "extensions" and "functions".
_SCHEMA_QUERIES = {
    "version": "SELECT version_num FROM alembic_version",
    "columns": """
        SELECT table_name, column_name, data_type, udt_name, is_nullable,
               coalesce(column_default, ''), is_generated, coalesce(generation_expression, '')
        FROM information_schema.columns WHERE table_schema = 'public'
    """,
    "constraints": """
        SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid) FROM pg_constraint
        WHERE connamespace = 'public'::regnamespace
    """,
    "indexes": "SELECT tablename, indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'",
    "triggers": """
        SELECT tgrelid::regclass::text, tgname, pg_get_triggerdef(oid) FROM pg_trigger
        WHERE NOT tgisinternal
    """,
    "functions": """
        SELECT proname, pg_get_function_identity_arguments(oid) FROM pg_proc
        WHERE pronamespace = 'public'::regnamespace
    """,
    "sequences": """
        SELECT sequence_name FROM information_schema.sequences WHERE sequence_schema = 'public'
    """,
    "extensions": "SELECT extname, extversion FROM pg_extension",
}


async def _schema(settings: Settings) -> dict[str, set[tuple[str, ...]]]:
    """The database's schema, as sets that compare equal when nothing changed."""
    conn = await asyncpg.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        user=settings.postgres_user,
        password=settings.postgres_password.get_secret_value(),
        database=settings.postgres_db,
    )
    try:
        return {
            name: {tuple(str(value) for value in row) for row in await conn.fetch(query)}
            for name, query in _SCHEMA_QUERIES.items()
        }
    finally:
        await conn.close()


@pytest.mark.parametrize("revision", ["0013", "0012", "0011", "0010"])
def test_downgrading_restores_the_schema_of_the_revision(empty_db: Settings, revision: str) -> None:
    config = Config("alembic.ini")
    command.upgrade(config, revision)
    before = asyncio.run(_schema(empty_db))

    command.upgrade(config, "head")
    command.downgrade(config, revision)

    assert asyncio.run(_schema(empty_db)) == before


def test_upgrading_after_a_downgrade_rebuilds_the_same_schema(empty_db: Settings) -> None:
    config = Config("alembic.ini")
    command.upgrade(config, "head")
    before = asyncio.run(_schema(empty_db))

    command.downgrade(config, "0010")
    command.upgrade(config, "head")

    assert asyncio.run(_schema(empty_db)) == before
