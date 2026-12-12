"""agents_worker_status.rubric_version: the rubric the worker generates with now

A report names the rubric version it was written under (the rubric document's version
and a hash of the prompts). The API tells a reader that an approved report is stale when
the worker now runs another rubric, and for that it needs the worker's current one,
next to its model and corpus version. Null until the worker says.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: str | None = "0013"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A nullable column with no default: no table rewrite, and the table holds one row
    # per worker.
    op.add_column("agents_worker_status", sa.Column("rubric_version", sa.Text(), nullable=True))
    op.create_check_constraint(
        "agents_worker_status_rubric_version_check",
        "agents_worker_status",
        "rubric_version IS NULL OR rubric_version <> ''",
    )


def downgrade() -> None:
    op.drop_constraint(
        "agents_worker_status_rubric_version_check", "agents_worker_status", type_="check"
    )
    op.drop_column("agents_worker_status", "rubric_version")
