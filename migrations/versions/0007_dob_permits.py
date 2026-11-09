"""dob_permits combined BIS and DOB NOW

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dob_permits",
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("permit_id", sa.Text(), nullable=False),
        sa.Column("bbl", sa.CHAR(length=10), nullable=True),
        sa.Column("bin", sa.CHAR(length=7), nullable=True),
        sa.Column("work_type", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("issued_date", sa.Date(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("raw", JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("source IN ('bis', 'dob_now')", name="dob_permits_source_check"),
        sa.CheckConstraint(
            "bbl IS NULL OR bbl ~ '^[1-5][0-9]{9}$'",
            name="dob_permits_bbl_check",
        ),
        sa.CheckConstraint(
            "bin IS NULL OR bin ~ '^[1-5][0-9]{6}$'",
            name="dob_permits_bin_check",
        ),
        sa.PrimaryKeyConstraint("source", "permit_id"),
    )
    op.create_index("dob_permits_bbl_idx", "dob_permits", ["bbl"])
    op.create_index("dob_permits_bin_idx", "dob_permits", ["bin"])


def downgrade() -> None:
    op.drop_index("dob_permits_bin_idx", table_name="dob_permits")
    op.drop_index("dob_permits_bbl_idx", table_name="dob_permits")
    op.drop_table("dob_permits")
