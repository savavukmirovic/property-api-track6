"""corpus tables: documents, pages, code sections, code chunks

Track 6 cites the law a violation breaches from a local corpus: the Housing Maintenance
Code (Admin Code title 27, chapter 2) and Admin Code title 28, chapters 1 to 3. It also
keeps the text of the deeds it OCRs. The loaders in apps/agents write these tables.

- corpus_documents: one PDF, a code or a deed, unique by sha256. A code document carries
  what a citation shows (edition, as-of date, an https URL) and the embedding model of
  its chunks; a deed carries its ACRIS document ID, one row per ID, and its BBL.
  ``fingerprint`` names how the PDF was processed (conversion, OCR, section walker,
  chunker), so a loader can skip a document whose sha256, fingerprint and embedding
  model are already here. A loader writes a code document with its sections and chunks
  in one transaction, so a code row is complete once it exists; a deed is complete when
  it has ``page_count`` pages.
- corpus_pages: the text of each page and, for OCR'd pages, the OCR score. Kept, so that
  no page is ever OCR'd twice.
- code_sections: one section per row, keyed by its section key, which must match the
  corpus key pattern (apps/agents/tests/test_corpus_schema.py keeps the pattern equal to
  ``CORPUS_KEY_PATTERN`` in apps/agents/agents/sections.py). A section belongs to a code
  document, never to a deed. ``page_breaks`` holds the character offset in ``text`` (a
  Python str index) at which each later page starts.
- code_chunks: what retrieval searches, as the deck's code_chunks(section, page, content,
  embedding vector(1024)). Each chunk belongs to exactly one section, so it never crosses
  a section's boundary. The embedding has an HNSW index for cosine distance, and the zero
  vector, which that index leaves out, is refused. A generated English tsvector has a GIN
  index for full-text search.

Pages are 1-based positions in the PDF. Deleting a document deletes its pages, sections
and chunks. There are no foreign keys to the Track 1 tables: a deed's BBL is only checked
for shape.

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-11
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, TSVECTOR
from sqlalchemy.types import UserDefinedType

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The section keys the corpus can hold. Equal to agents.sections.CORPUS_KEY_PATTERN.
CORPUS_KEY_PATTERN = r"AC (?:27-2[0-9]{3}|28-[1-3][0-9]{2})(?:\.[0-9]+)*"
# The CHECK's text escapes every colon: SQLAlchemy would read "(?:AC" as a bind parameter
# named AC and write NULL into the pattern ("(?NULL"), an invalid regular expression that
# PostgreSQL would raise on every insert.
_SECTION_KEY_REGEX_IN_TEXT = f"^(?:{CORPUS_KEY_PATTERN})$".replace(":", "\\:")
# qwen3-embedding:0.6b at 1024 dimensions; pgvector's HNSW index takes at most 2000.
EMBEDDING_DIMENSIONS = 1024
TEXT_SEARCH_CONFIG = "english"


class _Vector(UserDefinedType[list[float]]):
    """pgvector's ``vector(n)``. Defined here because the API does not depend on pgvector."""

    cache_ok = True

    def __init__(self, dimensions: int) -> None:
        self.dimensions = dimensions

    def get_col_spec(self, **kw: Any) -> str:
        return f"vector({self.dimensions})"


def upgrade() -> None:
    op.create_table(
        "corpus_documents",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=False),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("edition", sa.Text(), nullable=True),
        sa.Column("as_of", sa.Date(), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("embed_model", sa.Text(), nullable=True),
        sa.Column("acris_document_id", sa.Text(), nullable=True),
        sa.Column("bbl", sa.CHAR(length=10), nullable=True),
        sa.Column(
            "loaded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("kind IN ('code', 'deed')", name="corpus_documents_kind_check"),
        sa.CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="corpus_documents_sha256_check"),
        sa.CheckConstraint("page_count >= 1", name="corpus_documents_page_count_check"),
        sa.CheckConstraint("fingerprint <> ''", name="corpus_documents_fingerprint_check"),
        # A host, then an optional path, query or fragment; no whitespace anywhere.
        sa.CheckConstraint(
            r"url IS NULL OR url ~ '^https://[^/?#\s]+([/?#]\S*)?$'",
            name="corpus_documents_url_check",
        ),
        sa.CheckConstraint(
            "acris_document_id IS NULL OR acris_document_id ~ '^(?:[0-9]{16}|FT_[0-9]{13})$'",
            name="corpus_documents_acris_document_id_check",
        ),
        sa.CheckConstraint(
            "bbl IS NULL OR bbl ~ '^[1-5][0-9]{9}$'", name="corpus_documents_bbl_check"
        ),
        # A code document is cited: edition, as-of date and URL are required, and so is the
        # model its chunks were embedded with. It has no ACRIS document or lot.
        sa.CheckConstraint(
            "kind <> 'code' OR ("
            "edition IS NOT NULL AND edition <> '' AND as_of IS NOT NULL"
            " AND url IS NOT NULL AND embed_model IS NOT NULL AND embed_model <> ''"
            " AND acris_document_id IS NULL AND bbl IS NULL)",
            name="corpus_documents_code_check",
        ),
        # A deed is linked to its lot by its ACRIS document ID. It has no edition, as-of
        # date or embedding model, and no section can belong to it (see code_sections).
        sa.CheckConstraint(
            "kind <> 'deed' OR ("
            "acris_document_id IS NOT NULL AND bbl IS NOT NULL"
            " AND edition IS NULL AND as_of IS NULL AND embed_model IS NULL)",
            name="corpus_documents_deed_check",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("sha256", name="corpus_documents_sha256_key"),
        sa.UniqueConstraint("acris_document_id", name="corpus_documents_acris_document_id_key"),
        # The target of code_sections' foreign key, which names the kind as well as the id.
        sa.UniqueConstraint("id", "kind", name="corpus_documents_id_kind_key"),
    )
    op.create_index("corpus_documents_bbl_idx", "corpus_documents", ["bbl"])

    op.create_table(
        "corpus_pages",
        sa.Column("document_id", sa.BigInteger(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("ocr_score", sa.Double(), nullable=True),
        sa.CheckConstraint("page >= 1", name="corpus_pages_page_check"),
        sa.CheckConstraint(
            "ocr_score IS NULL OR (ocr_score >= 0 AND ocr_score <= 1)",
            name="corpus_pages_ocr_score_check",
        ),
        sa.PrimaryKeyConstraint("document_id", "page"),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["corpus_documents.id"],
            name="corpus_pages_document_id_fkey",
            ondelete="CASCADE",
        ),
    )

    op.create_table(
        "code_sections",
        sa.Column("section_key", sa.Text(), nullable=False),
        sa.Column("document_id", sa.BigInteger(), nullable=False),
        # Always 'code': with document_id it must name a code document, never a deed.
        sa.Column("document_kind", sa.Text(), server_default=sa.text("'code'"), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("page_start", sa.Integer(), nullable=False),
        sa.Column("page_end", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("page_breaks", ARRAY(sa.Integer()), nullable=False),
        sa.CheckConstraint(
            f"section_key ~ '{_SECTION_KEY_REGEX_IN_TEXT}'", name="code_sections_section_key_check"
        ),
        sa.CheckConstraint("document_kind = 'code'", name="code_sections_document_kind_check"),
        sa.CheckConstraint("title <> ''", name="code_sections_title_check"),
        sa.CheckConstraint("text <> ''", name="code_sections_text_check"),
        sa.CheckConstraint(
            "page_start >= 1 AND page_end >= page_start", name="code_sections_pages_check"
        ),
        # One break for each page after the first, inside the text. The page of the
        # character at offset n (0-based, in characters) is page_start plus the number of
        # breaks at or before n, so the order of the breaks does not matter.
        sa.CheckConstraint(
            "cardinality(page_breaks) = page_end - page_start"
            " AND array_position(page_breaks, NULL) IS NULL"
            " AND 0 < ALL (page_breaks) AND char_length(text) > ALL (page_breaks)",
            name="code_sections_page_breaks_check",
        ),
        sa.PrimaryKeyConstraint("section_key"),
        sa.ForeignKeyConstraint(
            ["document_id", "document_kind"],
            ["corpus_documents.id", "corpus_documents.kind"],
            name="code_sections_document_id_fkey",
            ondelete="CASCADE",
        ),
    )
    op.create_index("code_sections_document_id_idx", "code_sections", ["document_id"])

    op.create_table(
        "code_chunks",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("section", sa.Text(), nullable=False),
        sa.Column("chunk_index", sa.Integer(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("embedding", _Vector(EMBEDDING_DIMENSIONS), nullable=False),
        sa.Column(
            "content_tsv",
            TSVECTOR(),
            sa.Computed(f"to_tsvector('{TEXT_SEARCH_CONFIG}'::regconfig, content)", persisted=True),
            nullable=False,
        ),
        sa.CheckConstraint("chunk_index >= 0", name="code_chunks_chunk_index_check"),
        sa.CheckConstraint("page >= 1", name="code_chunks_page_check"),
        sa.CheckConstraint("content <> ''", name="code_chunks_content_check"),
        # pgvector leaves zero vectors out of a cosine index: such a chunk would never be
        # found by meaning.
        sa.CheckConstraint("vector_norm(embedding) > 0", name="code_chunks_embedding_check"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("section", "chunk_index", name="code_chunks_section_chunk_index_key"),
        sa.ForeignKeyConstraint(
            ["section"],
            ["code_sections.section_key"],
            name="code_chunks_section_fkey",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "code_chunks_embedding_idx",
        "code_chunks",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.create_index(
        "code_chunks_content_tsv_idx", "code_chunks", ["content_tsv"], postgresql_using="gin"
    )


def downgrade() -> None:
    op.drop_index("code_chunks_content_tsv_idx", table_name="code_chunks")
    op.drop_index("code_chunks_embedding_idx", table_name="code_chunks")
    op.drop_table("code_chunks")
    op.drop_index("code_sections_document_id_idx", table_name="code_sections")
    op.drop_table("code_sections")
    op.drop_table("corpus_pages")
    op.drop_index("corpus_documents_bbl_idx", table_name="corpus_documents")
    op.drop_table("corpus_documents")
