"""A code document goes in whole, a new edition replaces the old one by key (and marks
an old one at another URL superseded), and what the tables cannot check, or check only
without naming the section, is checked before anything is written.

These commit, so they run on the loaders' own database (``loader_engine``).
"""

import dataclasses
import math
from collections.abc import Sequence
from datetime import date
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import IntegrityError

from agents.embed import EMBEDDING_DIMENSIONS
from pipelines.corpus import store
from pipelines.corpus.manifest import Document
from pipelines.corpus.store import StoredChunk, StoreError
from pipelines.corpus.walker import Piece, Section
from tests.corpus_files import document_entry, manifest

MODEL = "qwen3-embedding:0.6b@sha256:" + "0" * 64


def unit(axis: int) -> list[float]:
    return [1.0 if i == axis else 0.0 for i in range(EMBEDDING_DIMENSIONS)]


def hmc(data: bytes = b"edition 1", url: str = "https://www.nyc.gov/hmc.pdf") -> Document:
    entry = document_entry("hmc", data, pages=10, key_prefix="AC 27-2", url=url)
    return manifest(entry).documents[0]


def section(key: str, *, pages: tuple[int, int] = (1, 1), in_force: bool = True) -> Section:
    first, last = pages
    lines = [f"\N{SECTION SIGN} {key[3:]} Title of {key}."]
    lines += [f"Text on page {page}." for page in range(first, last + 1)]
    body = "\n".join(lines)
    breaks = tuple(body.index(f"Text on page {page}.") for page in range(first + 1, last + 1))
    return Section(
        key=key,
        title=f"Title of {key}" if in_force else f"Title of {key} [Repealed]",
        text=body,
        page_start=first,
        page_end=last,
        page_breaks=breaks,
        pieces=tuple(Piece(line, first) for line in lines),
        in_force=in_force,
    )


def chunks_for(*sections: Section, per: int = 2) -> dict[str, list[StoredChunk]]:
    return {
        s.key: [StoredChunk(i, s.page_start, f"{s.key} chunk {i}", unit(i + 1)) for i in range(per)]
        for s in sections
        if s.in_force
    }


def write(connection: Connection, document: Document, *sections: Section, **kwargs: Any) -> int:
    options: dict[str, Any] = {
        "page_count": 10,
        "fingerprint": "fp-1",
        "embed_model": MODEL,
        "sections": sections,
        "chunks": chunks_for(*sections),
    }
    options.update(kwargs)
    return store.write_document(connection, document, **options)


def rows(engine: Engine, query: str) -> list[tuple[Any, ...]]:
    with engine.connect() as connection:
        return [tuple(row) for row in connection.execute(text(query))]


def test_a_document_goes_in_with_its_sections_and_chunks(loader_engine: Engine) -> None:
    with loader_engine.begin() as connection:
        document_id = write(
            connection, hmc(), section("AC 27-2004"), section("AC 27-2005", pages=(2, 3))
        )
    with loader_engine.connect() as connection:
        [row] = store.code_documents(connection).values()
    assert (row.id, row.sha256, row.page_count, row.fingerprint, row.embed_model) == (
        document_id,
        hmc().sha256,
        10,
        "fp-1",
        MODEL,
    )
    assert (row.url, row.edition, row.as_of) == (hmc().url, hmc().edition, date(2026, 4, 17))
    assert rows(
        loader_engine,
        "SELECT section_key, page_start, page_end, cardinality(page_breaks) "
        "FROM code_sections ORDER BY 1",
    ) == [
        ("AC 27-2004", 1, 1, 0),
        ("AC 27-2005", 2, 3, 1),
    ]
    assert rows(loader_engine, "SELECT section, chunk_index FROM code_chunks ORDER BY 1, 2") == [
        ("AC 27-2004", 0),
        ("AC 27-2004", 1),
        ("AC 27-2005", 0),
        ("AC 27-2005", 1),
    ]
    assert store.is_current(row, "fp-1", MODEL)
    assert not store.is_current(row, "fp-2", MODEL)
    assert not store.is_current(row, "fp-1", "other@sha256:" + "1" * 64)
    assert not store.is_current(None, "fp-1", MODEL)


def test_loading_the_same_pdf_again_replaces_its_rows_in_place(loader_engine: Engine) -> None:
    with loader_engine.begin() as connection:
        first = write(connection, hmc(), section("AC 27-2004"), section("AC 27-2005"))
    with loader_engine.begin() as connection:
        again = write(
            connection,
            hmc(),
            section("AC 27-2005", pages=(1, 2)),
            section("AC 27-2006"),
            fingerprint="fp-2",
            chunks={
                "AC 27-2005": [StoredChunk(0, 2, "replaced", unit(9))],
                "AC 27-2006": [StoredChunk(0, 1, "new", unit(8))],
            },
        )
    assert again == first
    assert rows(loader_engine, "SELECT section_key, page_end FROM code_sections ORDER BY 1") == [
        ("AC 27-2005", 2),
        ("AC 27-2006", 1),
    ]
    assert rows(loader_engine, "SELECT section, content FROM code_chunks ORDER BY 1") == [
        ("AC 27-2005", "replaced"),
        ("AC 27-2006", "new"),
    ]
    assert rows(loader_engine, "SELECT fingerprint FROM corpus_documents") == [("fp-2",)]


def test_a_new_edition_at_the_same_url_takes_the_keys_and_the_old_one_goes(
    loader_engine: Engine,
) -> None:
    old, new = hmc(b"edition 1"), hmc(b"edition 2")
    with loader_engine.begin() as connection:
        write(connection, old, section("AC 27-2004"), section("AC 27-2018"))
    with loader_engine.begin() as connection:
        new_id = write(connection, new, section("AC 27-2004"), section("AC 27-2019"))
    assert rows(loader_engine, "SELECT id, sha256 FROM corpus_documents") == [(new_id, new.sha256)]
    assert rows(loader_engine, "SELECT section_key, document_id FROM code_sections ORDER BY 1") == [
        ("AC 27-2004", new_id),
        ("AC 27-2019", new_id),
    ]
    assert rows(loader_engine, "SELECT DISTINCT section FROM code_chunks ORDER BY 1") == [
        ("AC 27-2004",),
        ("AC 27-2019",),
    ]


def test_an_edition_at_another_url_stays_until_it_is_pruned(loader_engine: Engine) -> None:
    old = hmc(b"edition 1", url="https://www.nyc.gov/old/hmc.pdf")
    new = hmc(b"edition 2")
    with loader_engine.begin() as connection:
        write(connection, old, section("AC 27-2004"), section("AC 27-2018"))
        write(connection, new, section("AC 27-2004"))
    assert len(rows(loader_engine, "SELECT id FROM corpus_documents")) == 2
    pinned = manifest(document_entry("hmc", b"edition 2", pages=10, key_prefix="AC 27-2"))
    with loader_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO corpus_documents (kind, sha256, page_count, fingerprint, "
                "acris_document_id, bbl) VALUES ('deed', :sha, 2, 'ocr', '2024060400557001', "
                "'1008370012')"
            ),
            {"sha": "d" * 64},
        )
        assert store.prune(connection, pinned) == [old.sha256]
    assert rows(loader_engine, "SELECT kind, sha256 FROM corpus_documents ORDER BY 1") == [
        ("code", new.sha256),
        ("deed", "d" * 64),
    ]
    assert rows(loader_engine, "SELECT section_key FROM code_sections") == [("AC 27-2004",)]


def test_an_edition_that_loses_keys_to_another_is_superseded(loader_engine: Engine) -> None:
    """A new edition at another URL takes the old one's keys. The old row must then never
    count as loaded: pinned again, it is loaded again (and takes them back)."""
    old = hmc(b"edition 1", url="https://www.nyc.gov/old/hmc.pdf")
    new = hmc(b"edition 2")
    ch3 = manifest(document_entry("ac28-ch3", b"ch3", pages=10, key_prefix="AC 28-3"))
    with loader_engine.begin() as connection:
        old_id = write(connection, old, section("AC 27-2004"), section("AC 27-2018"))
        write(connection, ch3.documents[0], section("AC 28-301.1"))
        new_id = write(connection, new, section("AC 27-2004"))
    with loader_engine.connect() as connection:
        found = store.code_documents(connection)
    assert {sha: row.fingerprint for sha, row in found.items()} == {
        old.sha256: store.SUPERSEDED,
        new.sha256: "fp-1",
        ch3.documents[0].sha256: "fp-1",  # another code: none of its keys moved
    }
    assert not store.is_current(found[old.sha256], "fp-1", MODEL)
    # What only the old edition has stays, until prune deletes it.
    assert rows(loader_engine, "SELECT section_key, document_id FROM code_sections ORDER BY 1") == [
        ("AC 27-2004", new_id),
        ("AC 27-2018", old_id),
        ("AC 28-301.1", old_id + 1),
    ]

    with loader_engine.begin() as connection:
        write(connection, old, section("AC 27-2004"), section("AC 27-2018"))
    with loader_engine.connect() as connection:
        found = store.code_documents(connection)
    assert (found[old.sha256].fingerprint, found[new.sha256].fingerprint) == (
        "fp-1",
        store.SUPERSEDED,
    )
    assert rows(
        loader_engine,
        "SELECT DISTINCT document_id FROM code_sections WHERE section_key LIKE 'AC 27-%'",
    ) == [(old_id,)]


def test_a_citation_is_brought_up_to_date_in_place(loader_engine: Engine) -> None:
    with loader_engine.begin() as connection:
        write(connection, hmc(), section("AC 27-2004"))
    moved = hmc(url="https://www.nyc.gov/new/hmc.pdf")
    with loader_engine.begin() as connection:
        [row] = store.code_documents(connection).values()
        assert not store.refresh_citation(connection, row, hmc())
        assert store.refresh_citation(connection, row, moved)
    assert rows(loader_engine, "SELECT url FROM corpus_documents") == [(moved.url,)]


def test_a_new_as_of_alone_is_brought_up_to_date(loader_engine: Engine) -> None:
    with loader_engine.begin() as connection:
        write(connection, hmc(), section("AC 27-2004"))
    later = hmc().model_copy(update={"as_of": date(2026, 5, 1)})
    with loader_engine.begin() as connection:
        [row] = store.code_documents(connection).values()
        assert store.refresh_citation(connection, row, later)
    assert rows(loader_engine, "SELECT url, as_of FROM corpus_documents") == [
        (later.url, date(2026, 5, 1))
    ]


def test_a_sha256_stored_as_a_deed_is_never_overwritten(loader_engine: Engine) -> None:
    document = hmc()
    with loader_engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO corpus_documents (kind, sha256, page_count, fingerprint, "
                "acris_document_id, bbl) VALUES ('deed', :sha, 2, 'ocr', '2024060400557001', "
                "'1008370012')"
            ),
            {"sha": document.sha256},
        )
    with pytest.raises(StoreError, match="stored as a deed"), loader_engine.begin() as connection:
        write(connection, document, section("AC 27-2004"))
    assert rows(loader_engine, "SELECT kind FROM corpus_documents") == [("deed",)]


def test_a_refusal_by_the_tables_leaves_nothing_behind(
    loader_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    whole = section("AC 27-2005", pages=(1, 3))
    broken = dataclasses.replace(whole, page_breaks=whole.page_breaks[:1])  # one break of two
    # store.check refuses this first (the next test); here the tables refuse it.
    monkeypatch.setattr(store, "check", lambda *args, **kwargs: None)
    with pytest.raises(IntegrityError), loader_engine.begin() as connection:
        write(connection, hmc(), section("AC 27-2004"), broken)
    assert rows(loader_engine, "SELECT count(*) FROM corpus_documents") == [(0,)]
    assert rows(loader_engine, "SELECT count(*) FROM code_chunks") == [(0,)]


def test_write_document_refuses_what_check_refuses(loader_engine: Engine) -> None:
    whole = section("AC 27-2005", pages=(1, 3))
    broken = dataclasses.replace(whole, page_breaks=whole.page_breaks[:1])
    refused = pytest.raises(StoreError, match="AC 27-2005: page breaks")
    with refused, loader_engine.begin() as connection:
        write(connection, hmc(), section("AC 27-2004"), broken)
    refused = pytest.raises(StoreError, match="not a key of AC 27-2")
    with refused, loader_engine.begin() as connection:
        write(connection, hmc(), section("AC 28-301.1"))
    assert rows(loader_engine, "SELECT count(*) FROM corpus_documents") == [(0,)]


def chunk(
    index: int = 0, page: int = 1, content: str = "c", embedding: Sequence[float] | None = None
) -> StoredChunk:
    return StoredChunk(index, page, content, unit(0) if embedding is None else embedding)


@pytest.mark.parametrize(
    ("sections", "chunks", "message"),
    [
        ((), {}, "no sections"),
        ((section("AC 27-2004"), section("AC 27-2004")), None, "comes twice"),
        ((section("AC 27-2004"),), {"AC 27-2005": [chunk()]}, "chunks for no section"),
        ((section("AC 28-301.1"),), None, "not a key of AC 27-2"),
        ((section("AC 27-2004", pages=(9, 11)),), None, "of a 10-page document"),
        ((dataclasses.replace(section("AC 27-2004"), title=" "),), None, "no title or no text"),
        ((dataclasses.replace(section("AC 27-2004"), text=" "),), None, "no title or no text"),
        (
            (dataclasses.replace(section("AC 27-2005", pages=(1, 3)), page_breaks=(30,)),),
            None,
            r"page breaks \[30\] do not fit pages 1-3",
        ),
        # A break at the start of the text, or at its end.
        (
            (dataclasses.replace(section("AC 27-2005", pages=(1, 2)), page_breaks=(0,)),),
            None,
            "fit",
        ),
        (
            (
                dataclasses.replace(
                    section("AC 27-2005", pages=(1, 2)),
                    page_breaks=(len(section("AC 27-2005", pages=(1, 2)).text),),
                ),
            ),
            None,
            "do not fit",
        ),
        ((section("AC 27-2004"),), {"AC 27-2004": []}, "in force, but no chunks"),
        ((section("AC 27-2018", in_force=False),), {"AC 27-2018": [chunk()]}, "not in force, but"),
        ((section("AC 27-2004"),), {"AC 27-2004": [chunk(1)]}, "not numbered 0 to 0"),
        ((section("AC 27-2004"),), {"AC 27-2004": [chunk(page=2)]}, "is on page 2"),
        ((section("AC 27-2004"),), {"AC 27-2004": [chunk(content=" ")]}, "is empty"),
        ((section("AC 27-2004"),), {"AC 27-2004": [chunk(embedding=[1.0] * 3)]}, "finite numbers"),
        (
            (section("AC 27-2004"),),
            {"AC 27-2004": [chunk(embedding=[math.nan] * EMBEDDING_DIMENSIONS)]},
            "finite numbers",
        ),
        (
            (section("AC 27-2004"),),
            {"AC 27-2004": [chunk(embedding=[0.0] * EMBEDDING_DIMENSIONS)]},
            "the zero vector",
        ),
        (
            (section("AC 27-2004"),),
            {"AC 27-2004": [chunk(embedding=[1e-46] * EMBEDDING_DIMENSIONS)]},
            "the zero vector",
        ),
        (
            (section("AC 27-2004"),),
            {"AC 27-2004": [chunk(embedding=[1e39] + [0.0] * (EMBEDDING_DIMENSIONS - 1))]},
            "finite numbers",
        ),
    ],
)
def test_what_the_tables_would_take_but_must_not_hold_is_refused(
    sections: tuple[Section, ...], chunks: dict[str, list[StoredChunk]] | None, message: str
) -> None:
    with pytest.raises(StoreError, match=message):
        store.check(
            hmc(),
            page_count=10,
            sections=sections,
            chunks=chunks_for(*sections) if chunks is None else chunks,
        )


def test_a_vector_is_written_as_python_holds_it(loader_engine: Engine) -> None:
    assert store.vector_text([0.1, 1e-05, -2.5]) == "[0.1,1e-05,-2.5]"
    values = [0.25] * EMBEDDING_DIMENSIONS
    with loader_engine.connect() as connection:
        read = connection.execute(
            text("SELECT CAST(:v AS vector)::text"), {"v": store.vector_text(values)}
        ).scalar_one()
    assert read == "[" + ",".join(["0.25"] * EMBEDDING_DIMENSIONS) + "]"
