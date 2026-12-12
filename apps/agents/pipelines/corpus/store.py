"""The corpus tables as the code loader reads and writes them (Alembic 0012).

A code document goes in with its sections and chunks in one transaction
(``write_document``), so a code row in corpus_documents that has a loader's fingerprint
holds every section its walk found:

- the document row is inserted, or updated in place when its sha256 is there already;
- another edition of the same code that holds any of this walk's keys is marked
  superseded (its fingerprint), so that it never counts as loaded again: pinned again,
  it is loaded again, or named missing without its PDF;
- each section is upserted by key. A key that another edition held moves to this one,
  so the key a citation names stays;
- each section's chunks are replaced;
- the document's sections that this walk no longer finds are deleted, with their chunks;
- an older edition at the same URL is deleted, with the sections only it still had. One
  at another URL stays, with those sections, until ``prune`` deletes it.

Before anything is written, what is about to be written is checked against what the
tables cannot check, or check only later and without naming the section: every key is
of the document's own code, every page is in the document, a section has a title and
text and its page breaks fit both its pages and its text, each section in force has
chunks numbered from 0 on its own pages, and each embedding is a finite vector of the
right size with a direction.

``is_current`` says whether a document needs loading: not when its row has the pinned
sha256 and this loader's fingerprint and embedding model. A current document's citation
(URL, edition, as-of date) is brought up to date in place (``refresh_citation``).

``prune`` deletes the code documents whose sha256 the manifest no longer pins. The loader
calls it only once every document of the manifest is current, so the corpus never loses
a code while its new edition waits to be loaded.
"""

import math
import re
from array import array
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Final

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from agents.embed import EMBEDDING_DIMENSIONS
from agents.sections import CORPUS_KEY_PATTERN
from pipelines.corpus.manifest import Document, Manifest
from pipelines.corpus.walker import Section

_UPSERT_DOCUMENT: Final = text(
    """
    INSERT INTO corpus_documents
        (kind, sha256, page_count, fingerprint, edition, as_of, url, embed_model)
    VALUES
        ('code', :sha256, :page_count, :fingerprint, :edition, :as_of, :url, :embed_model)
    ON CONFLICT (sha256) DO UPDATE SET
        page_count = EXCLUDED.page_count,
        fingerprint = EXCLUDED.fingerprint,
        edition = EXCLUDED.edition,
        as_of = EXCLUDED.as_of,
        url = EXCLUDED.url,
        embed_model = EXCLUDED.embed_model,
        loaded_at = now()
    WHERE corpus_documents.kind = 'code'
    RETURNING id
    """
)
# Another edition that loses keys to this walk no longer holds what its walk found.
SUPERSEDED: Final = "superseded"
_SUPERSEDE_OTHER_EDITIONS: Final = text(
    """
    UPDATE corpus_documents SET fingerprint = :superseded
    WHERE kind = 'code' AND id <> :document_id
        AND id IN (SELECT document_id FROM code_sections WHERE section_key = ANY(:keys))
    """
)
_UPSERT_SECTION: Final = text(
    """
    INSERT INTO code_sections
        (section_key, document_id, title, page_start, page_end, text, page_breaks)
    VALUES
        (:section_key, :document_id, :title, :page_start, :page_end, :text, :page_breaks)
    ON CONFLICT (section_key) DO UPDATE SET
        document_id = EXCLUDED.document_id,
        title = EXCLUDED.title,
        page_start = EXCLUDED.page_start,
        page_end = EXCLUDED.page_end,
        text = EXCLUDED.text,
        page_breaks = EXCLUDED.page_breaks
    """
)
_DELETE_CHUNKS: Final = text("DELETE FROM code_chunks WHERE section = ANY(:keys)")
_INSERT_CHUNK: Final = text(
    """
    INSERT INTO code_chunks (section, chunk_index, page, content, embedding)
    VALUES (:section, :chunk_index, :page, :content, CAST(:embedding AS vector))
    """
)
_DELETE_STALE_SECTIONS: Final = text(
    "DELETE FROM code_sections WHERE document_id = :document_id AND section_key <> ALL(:keys)"
)
_DELETE_OLDER_EDITIONS: Final = text(
    "DELETE FROM corpus_documents WHERE kind = 'code' AND url = :url AND sha256 <> :sha256"
)
_SELECT_DOCUMENTS: Final = text(
    """
    SELECT id, sha256, page_count, fingerprint, embed_model, url, edition, as_of
    FROM corpus_documents WHERE kind = 'code' ORDER BY id
    """
)
_UPDATE_CITATION: Final = text(
    "UPDATE corpus_documents SET url = :url, edition = :edition, as_of = :as_of WHERE id = :id"
)
_PRUNE: Final = text(
    """
    DELETE FROM corpus_documents WHERE kind = 'code' AND sha256 <> ALL(:pinned)
    RETURNING sha256
    """
)

_KEY: Final = re.compile(CORPUS_KEY_PATTERN)


# A report's finding cites the section (migration 0013): the section, and its document,
# cannot be deleted while it does.
CITED_SECTION: Final = "corrective_action_findings_code_section_fkey"


def cites_section(error: IntegrityError) -> bool:
    """Whether the database refused because a report cites a section being deleted."""
    diag = getattr(error.orig, "diag", None)
    return getattr(diag, "constraint_name", None) == CITED_SECTION


class StoreError(ValueError):
    """What the loader is about to write would leave the corpus wrong."""


@dataclass(frozen=True, slots=True)
class CodeDocument:
    """A code document's row in corpus_documents."""

    id: int
    sha256: str
    page_count: int
    fingerprint: str
    embed_model: str
    url: str
    edition: str
    as_of: date


@dataclass(frozen=True, slots=True)
class StoredChunk:
    """A chunk with its embedding, as code_chunks holds it."""

    index: int
    page: int
    content: str
    embedding: Sequence[float]


def code_documents(connection: Connection) -> dict[str, CodeDocument]:
    """Every code document's row, by sha256."""
    rows = connection.execute(_SELECT_DOCUMENTS).mappings()
    return {row["sha256"]: CodeDocument(**row) for row in rows}


def is_current(row: CodeDocument | None, fingerprint: str, embed_model: str) -> bool:
    """Whether ``row`` was loaded the way this loader would load it now."""
    return row is not None and row.fingerprint == fingerprint and row.embed_model == embed_model


def refresh_citation(connection: Connection, row: CodeDocument, document: Document) -> bool:
    """Bring the row's URL, edition and as-of date to the manifest's. Whether it changed."""
    if (row.url, row.edition, row.as_of) == (document.url, document.edition, document.as_of):
        return False
    connection.execute(
        _UPDATE_CITATION,
        {"id": row.id, "url": document.url, "edition": document.edition, "as_of": document.as_of},
    )
    return True


def write_document(
    connection: Connection,
    document: Document,
    *,
    page_count: int,
    fingerprint: str,
    embed_model: str,
    sections: Sequence[Section],
    chunks: Mapping[str, Sequence[StoredChunk]],
) -> int:
    """Write ``document`` with ``sections`` and their ``chunks`` (by section key), in the
    caller's transaction. Returns the document's id."""
    check(document, page_count=page_count, sections=sections, chunks=chunks)
    document_id = connection.execute(
        _UPSERT_DOCUMENT,
        {
            "sha256": document.sha256,
            "page_count": page_count,
            "fingerprint": fingerprint,
            "edition": document.edition,
            "as_of": document.as_of,
            "url": document.url,
            "embed_model": embed_model,
        },
    ).scalar_one_or_none()
    if document_id is None:
        raise StoreError(f"{document.id}: sha256 {document.sha256[:12]} is stored as a deed")
    keys = [section.key for section in sections]
    connection.execute(
        _SUPERSEDE_OTHER_EDITIONS,
        {"superseded": SUPERSEDED, "document_id": document_id, "keys": keys},
    )
    connection.execute(
        _UPSERT_SECTION,
        [
            {
                "section_key": section.key,
                "document_id": document_id,
                "title": section.title,
                "page_start": section.page_start,
                "page_end": section.page_end,
                "text": section.text,
                "page_breaks": list(section.page_breaks),
            }
            for section in sections
        ],
    )
    connection.execute(_DELETE_CHUNKS, {"keys": keys})
    rows = [
        {
            "section": key,
            "chunk_index": chunk.index,
            "page": chunk.page,
            "content": chunk.content,
            "embedding": vector_text(chunk.embedding),
        }
        for key, section_chunks in chunks.items()
        for chunk in section_chunks
    ]
    if rows:
        connection.execute(_INSERT_CHUNK, rows)
    connection.execute(_DELETE_STALE_SECTIONS, {"document_id": document_id, "keys": keys})
    connection.execute(_DELETE_OLDER_EDITIONS, {"url": document.url, "sha256": document.sha256})
    return int(document_id)


def check(
    document: Document,
    *,
    page_count: int,
    sections: Sequence[Section],
    chunks: Mapping[str, Sequence[StoredChunk]],
) -> None:
    """Raise ``StoreError`` for what the tables would take but must not hold."""
    if not sections:
        raise StoreError(f"{document.id}: no sections")
    keys = [section.key for section in sections]
    if len(set(keys)) != len(keys):
        raise StoreError(f"{document.id}: a section key comes twice")
    unknown = set(chunks) - set(keys)
    if unknown:
        raise StoreError(f"{document.id}: chunks for no section: {', '.join(sorted(unknown))}")
    for section in sections:
        _check_section(document, section, page_count, chunks.get(section.key, ()))


def _check_section(
    document: Document, section: Section, page_count: int, chunks: Sequence[StoredChunk]
) -> None:
    key = section.key
    if not key.startswith(document.key_prefix) or _KEY.fullmatch(key) is None:
        raise StoreError(f"{document.id}: {key} is not a key of {document.key_prefix}")
    if not 1 <= section.page_start <= section.page_end <= page_count:
        raise StoreError(
            f"{key}: pages {section.page_start}-{section.page_end} of a {page_count}-page document"
        )
    if not section.title.strip() or not section.text.strip():
        raise StoreError(f"{key}: no title or no text")
    breaks = section.page_breaks
    if len(breaks) != section.page_end - section.page_start or not all(
        0 < offset < len(section.text) for offset in breaks
    ):
        raise StoreError(
            f"{key}: page breaks {list(breaks)} do not fit pages "
            f"{section.page_start}-{section.page_end} and {len(section.text)} characters"
        )
    if section.in_force and not chunks:
        raise StoreError(f"{key}: in force, but no chunks")
    if not section.in_force and chunks:
        raise StoreError(f"{key}: not in force, but chunks")
    if [chunk.index for chunk in chunks] != list(range(len(chunks))):
        raise StoreError(f"{key}: chunks are not numbered 0 to {len(chunks) - 1}")
    for chunk in chunks:
        if not section.page_start <= chunk.page <= section.page_end:
            raise StoreError(f"{key}: chunk {chunk.index} is on page {chunk.page}")
        if not chunk.content.strip():
            raise StoreError(f"{key}: chunk {chunk.index} is empty")
        _check_embedding(key, chunk)


def _check_embedding(key: str, chunk: StoredChunk) -> None:
    # As the table holds it: pgvector stores float32, where 1e39 is infinite and 1e-46 is 0.
    values = array("f", chunk.embedding)
    if len(values) != EMBEDDING_DIMENSIONS or not all(map(math.isfinite, values)):
        raise StoreError(f"{key}: chunk {chunk.index}: not {EMBEDDING_DIMENSIONS} finite numbers")
    if not any(values):
        raise StoreError(f"{key}: chunk {chunk.index}: the zero vector")


def vector_text(values: Sequence[float]) -> str:
    """``values`` in pgvector's text form, each number exactly as Python holds it."""
    return "[" + ",".join(repr(float(value)) for value in values) + "]"


def prune(connection: Connection, manifest: Manifest) -> list[str]:
    """Delete the code documents whose sha256 ``manifest`` does not pin. Their sha256s."""
    pinned = [document.sha256 for document in manifest.documents]
    return sorted(connection.execute(_PRUNE, {"pinned": pinned}).scalars())
