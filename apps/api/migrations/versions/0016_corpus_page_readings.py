"""corpus_page_readings: both readings of a deed page the OCR escalation read again

With the OCR escalation on (apps/agents/pipelines/corpus/ocr_deeds.py), a deed page that
RapidOCR scored low is read again by a local vision model. When the vision reading is
taken, the page keeps it as its text, and both readings are kept here: RapidOCR's
(``engine = 'rapidocr'``, no model) and the vision model's (``engine = 'vision'``, its
model as ``ollama/<tag>@sha256:<digest>``, the form corrective_action_reports.model
takes). ``corpus_pages.text_source`` says which one the page holds; every page OCR'd
before this migration, or not escalated, holds RapidOCR's.

A reading belongs to its page and goes when the page goes: a deed OCR'd again replaces
its pages, and with them their readings.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: str | None = "0015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "corpus_page_readings"
ENGINES = ("rapidocr", "vision")


def _engines(column: str) -> str:
    return f"{column} IN ({', '.join(repr(engine) for engine in ENGINES)})"


def upgrade() -> None:
    op.add_column(
        "corpus_pages",
        sa.Column("text_source", sa.Text(), server_default=sa.text("'rapidocr'"), nullable=False),
    )
    op.create_check_constraint(
        "corpus_pages_text_source_check", "corpus_pages", _engines("text_source")
    )
    op.create_table(
        TABLE,
        sa.Column("document_id", sa.BigInteger(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=False),
        sa.Column("engine", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("ocr_score", sa.Double(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(_engines("engine"), name=f"{TABLE}_engine_check"),
        # The vision reading names its model; RapidOCR's names none (the deed's
        # fingerprint holds its version).
        sa.CheckConstraint(
            "(engine = 'vision') = (model IS NOT NULL)", name=f"{TABLE}_model_check"
        ),
        # As 0013's: the colon is written [:], or SQLAlchemy reads ":..." as a parameter.
        sa.CheckConstraint(
            r"model IS NULL OR model ~ '^ollama/[^@\s]+@sha256[:][0-9a-f]{64}$'",
            name=f"{TABLE}_model_pattern_check",
        ),
        sa.CheckConstraint(
            "ocr_score IS NULL OR (ocr_score >= 0 AND ocr_score <= 1)",
            name=f"{TABLE}_ocr_score_check",
        ),
        sa.PrimaryKeyConstraint("document_id", "page", "engine"),
        sa.ForeignKeyConstraint(
            ["document_id", "page"],
            ["corpus_pages.document_id", "corpus_pages.page"],
            name=f"{TABLE}_page_fkey",
            ondelete="CASCADE",
        ),
    )


def downgrade() -> None:
    op.drop_table(TABLE)
    op.drop_constraint("corpus_pages_text_source_check", "corpus_pages", type_="check")
    op.drop_column("corpus_pages", "text_source")
