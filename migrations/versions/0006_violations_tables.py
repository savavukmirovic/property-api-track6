"""dob, ecb, hpd violations

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-09
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dob_violations",
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("violation_id", sa.Text(), nullable=False),
        sa.Column("bbl", sa.CHAR(length=10), nullable=True),
        sa.Column("bin", sa.CHAR(length=7), nullable=True),
        sa.Column("issued_date", sa.Date(), nullable=True),
        sa.Column("status_raw", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("violation_type", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("raw", JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("source IN ('bis', 'dob_now')", name="dob_violations_source_check"),
        sa.CheckConstraint(
            "bbl IS NULL OR bbl ~ '^[1-5][0-9]{9}$'",
            name="dob_violations_bbl_check",
        ),
        sa.CheckConstraint(
            "bin IS NULL OR bin ~ '^[1-5][0-9]{6}$'",
            name="dob_violations_bin_check",
        ),
        sa.CheckConstraint(
            "status IS NULL OR status IN ('open', 'closed')",
            name="dob_violations_status_check",
        ),
        sa.PrimaryKeyConstraint("source", "violation_id"),
    )
    op.create_index("dob_violations_bbl_idx", "dob_violations", ["bbl"])
    op.create_index("dob_violations_bin_idx", "dob_violations", ["bin"])

    op.create_table(
        "ecb_violations",
        sa.Column("ecb_violation_number", sa.Text(), nullable=False),
        sa.Column("bbl", sa.CHAR(length=10), nullable=True),
        sa.Column("bin", sa.CHAR(length=7), nullable=True),
        sa.Column("issued_date", sa.Date(), nullable=True),
        sa.Column("status_raw", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("penalty_imposed", sa.Numeric(14, 2), nullable=True),
        sa.Column("balance_due", sa.Numeric(14, 2), nullable=True),
        sa.Column("raw", JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "bbl IS NULL OR bbl ~ '^[1-5][0-9]{9}$'",
            name="ecb_violations_bbl_check",
        ),
        sa.CheckConstraint(
            "bin IS NULL OR bin ~ '^[1-5][0-9]{6}$'",
            name="ecb_violations_bin_check",
        ),
        sa.CheckConstraint(
            "status IS NULL OR status IN ('open', 'closed')",
            name="ecb_violations_status_check",
        ),
        sa.PrimaryKeyConstraint("ecb_violation_number"),
    )
    op.create_index("ecb_violations_bbl_idx", "ecb_violations", ["bbl"])
    op.create_index("ecb_violations_bin_idx", "ecb_violations", ["bin"])

    op.create_table(
        "hpd_violations",
        sa.Column("violationid", sa.Text(), nullable=False),
        sa.Column("bbl", sa.CHAR(length=10), nullable=True),
        sa.Column("bin", sa.CHAR(length=7), nullable=True),
        sa.Column("violation_class", sa.Text(), nullable=True),
        sa.Column("issued_date", sa.Date(), nullable=True),
        sa.Column("status_raw", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("raw", JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "bbl IS NULL OR bbl ~ '^[1-5][0-9]{9}$'",
            name="hpd_violations_bbl_check",
        ),
        sa.CheckConstraint(
            "bin IS NULL OR bin ~ '^[1-5][0-9]{6}$'",
            name="hpd_violations_bin_check",
        ),
        sa.CheckConstraint(
            "violation_class IS NULL OR violation_class IN ('A', 'B', 'C', 'I')",
            name="hpd_violations_violation_class_check",
        ),
        sa.CheckConstraint(
            "status IS NULL OR status IN ('open', 'closed')",
            name="hpd_violations_status_check",
        ),
        sa.PrimaryKeyConstraint("violationid"),
    )
    op.create_index("hpd_violations_bbl_idx", "hpd_violations", ["bbl"])
    op.create_index("hpd_violations_bin_idx", "hpd_violations", ["bin"])


def downgrade() -> None:
    op.drop_index("hpd_violations_bin_idx", table_name="hpd_violations")
    op.drop_index("hpd_violations_bbl_idx", table_name="hpd_violations")
    op.drop_table("hpd_violations")
    op.drop_index("ecb_violations_bin_idx", table_name="ecb_violations")
    op.drop_index("ecb_violations_bbl_idx", table_name="ecb_violations")
    op.drop_table("ecb_violations")
    op.drop_index("dob_violations_bin_idx", table_name="dob_violations")
    op.drop_index("dob_violations_bbl_idx", table_name="dob_violations")
    op.drop_table("dob_violations")
