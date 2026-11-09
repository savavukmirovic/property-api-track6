"""operational tables: ingest_runs, dataset_freshness, bbl_fetches

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ingest_runs",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("dataset", sa.Text(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dry_run", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("rows_fetched", sa.Integer(), nullable=True),
        sa.Column("rows_upserted", sa.Integer(), nullable=True),
        sa.Column("rows_skipped", sa.Integer(), nullable=True),
        sa.Column("source_as_of", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_version", sa.Text(), nullable=True),
        sa.Column("watermark", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'failed')",
            name="ingest_runs_status_check",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ingest_runs_dataset_started_idx",
        "ingest_runs",
        ["dataset", "started_at"],
        postgresql_ops={"started_at": "DESC"},
    )

    op.create_table(
        "dataset_freshness",
        sa.Column("dataset", sa.Text(), nullable=False),
        sa.Column("rows_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("dataset"),
    )

    op.create_table(
        "bbl_fetches",
        sa.Column("bbl", sa.CHAR(length=10), nullable=False),
        sa.Column("fetch_key", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_as_of", sa.DateTime(timezone=True), nullable=True),
        sa.Column("row_count", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.CheckConstraint("bbl ~ '^[1-5][0-9]{9}$'", name="bbl_fetches_bbl_check"),
        sa.CheckConstraint(
            "status IN ('ok', 'unavailable', 'not_covered')",
            name="bbl_fetches_status_check",
        ),
        sa.PrimaryKeyConstraint("bbl", "fetch_key"),
    )
    op.create_index("bbl_fetches_fetch_key_idx", "bbl_fetches", ["fetch_key"])


def downgrade() -> None:
    op.drop_index("bbl_fetches_fetch_key_idx", table_name="bbl_fetches")
    op.drop_table("bbl_fetches")
    op.drop_table("dataset_freshness")
    op.drop_index("ingest_runs_dataset_started_idx", table_name="ingest_runs")
    op.drop_table("ingest_runs")
