"""acris codes, legals, master, parties

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "acris_codes",
        sa.Column("doc_type", sa.Text(), nullable=False),
        sa.Column("doc_type_description", sa.Text(), nullable=True),
        sa.Column("class_code_description", sa.Text(), nullable=True),
        sa.Column("party1_type", sa.Text(), nullable=True),
        sa.Column("party2_type", sa.Text(), nullable=True),
        sa.Column("party3_type", sa.Text(), nullable=True),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("doc_type"),
    )

    op.create_table(
        "acris_legals",
        sa.Column("document_id", sa.Text(), nullable=False),
        sa.Column("bbl", sa.CHAR(length=10), nullable=False),
        sa.Column("easement", sa.Text(), nullable=True),
        sa.Column("partial_lot", sa.Text(), nullable=True),
        sa.Column("property_type", sa.Text(), nullable=True),
        sa.Column("good_through_date", sa.Date(), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("bbl ~ '^[1-5][0-9]{9}$'", name="acris_legals_bbl_check"),
        sa.PrimaryKeyConstraint("document_id", "bbl"),
    )
    op.create_index("acris_legals_bbl_idx", "acris_legals", ["bbl"])

    op.create_table(
        "acris_master",
        sa.Column("document_id", sa.Text(), nullable=False),
        sa.Column("doc_type", sa.Text(), nullable=False),
        sa.Column("document_date", sa.Date(), nullable=True),
        sa.Column("document_amt", sa.Numeric(14, 2), nullable=True),
        sa.Column("percent_trans", sa.Numeric(5, 2), nullable=True),
        sa.Column("recorded_datetime", sa.DateTime(timezone=True), nullable=True),
        sa.Column("good_through_date", sa.Date(), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("document_id"),
    )

    op.create_table(
        "acris_parties",
        sa.Column("document_id", sa.Text(), nullable=False),
        sa.Column("row_hash", sa.LargeBinary(), nullable=False),
        sa.Column("party_type", sa.SmallInteger(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("address_1", sa.Text(), nullable=True),
        sa.Column("address_2", sa.Text(), nullable=True),
        sa.Column("city", sa.Text(), nullable=True),
        sa.Column("state", sa.Text(), nullable=True),
        sa.Column("zip", sa.Text(), nullable=True),
        sa.Column("country", sa.Text(), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("document_id", "row_hash"),
    )
    op.create_index("acris_parties_document_id_idx", "acris_parties", ["document_id"])


def downgrade() -> None:
    op.drop_index("acris_parties_document_id_idx", table_name="acris_parties")
    op.drop_table("acris_parties")
    op.drop_table("acris_master")
    op.drop_index("acris_legals_bbl_idx", table_name="acris_legals")
    op.drop_table("acris_legals")
    op.drop_table("acris_codes")
