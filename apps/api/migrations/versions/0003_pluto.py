"""pluto table

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-09
"""

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


class _Geometry(sa.types.UserDefinedType[Any]):
    cache_ok = True

    def __init__(self, spec: str) -> None:
        self.spec = spec

    def get_col_spec(self, **kw: Any) -> str:
        return f"geometry({self.spec})"


def upgrade() -> None:
    op.create_table(
        "pluto",
        sa.Column("bbl", sa.CHAR(length=10), nullable=False),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("zonedist1", sa.Text(), nullable=True),
        sa.Column("overlay1", sa.Text(), nullable=True),
        sa.Column("builtfar", sa.Float(), nullable=True),
        sa.Column("residfar", sa.Float(), nullable=True),
        sa.Column("commfar", sa.Float(), nullable=True),
        sa.Column("facilfar", sa.Float(), nullable=True),
        sa.Column("ownername", sa.Text(), nullable=True),
        sa.Column("condono", sa.Text(), nullable=True),
        sa.Column("version", sa.Text(), nullable=True),
        sa.Column("geom", _Geometry("Point, 4326"), nullable=True),
        sa.Column("raw", JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("bbl ~ '^[1-5][0-9]{9}$'", name="pluto_bbl_check"),
        sa.PrimaryKeyConstraint("bbl"),
    )
    op.create_index(
        "pluto_geom_idx",
        "pluto",
        ["geom"],
        postgresql_using="gist",
    )


def downgrade() -> None:
    op.drop_index("pluto_geom_idx", table_name="pluto", postgresql_using="gist")
    op.drop_table("pluto")
