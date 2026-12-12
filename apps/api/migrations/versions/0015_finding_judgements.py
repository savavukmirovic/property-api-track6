"""corrective_action_finding_judgements: a second model's advice on each finding

After a report's findings are drafted, a second, larger local model (the judge) reads each
one against the rubric (docs/track6/rubric-v1.md) and names the criteria, R1 to R4, it
thinks the finding fails. It is advice for the reviewer: it never approves, never changes
a finding's text, and never writes a review. Its answer is codes only, never model text.

One row per finding at most, written with the report in one transaction, and never
changed afterwards. ``not_judged`` says why the judge gave no answer, in a code:

- ``judge_unavailable``: the judge model was not on disk, or its call failed;
- ``guardrail_failed``: no answer in the structure after every attempt;
- ``budget``: the report's time ran out before the judge reached the finding.

``judge_version`` names the judge's prompt (a hash), apart from the report's
``rubric_version``: a new judge prompt does not make an approved report stale.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY

revision: str = "0015"
down_revision: str | None = "0014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLE = "corrective_action_finding_judgements"
CRITERIA = ("R1", "R2", "R3", "R4")
NOT_JUDGED_REASONS = ("judge_unavailable", "guardrail_failed", "budget")


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


def upgrade() -> None:
    op.create_table(
        TABLE,
        sa.Column("report_id", sa.BigInteger(), nullable=False),
        sa.Column("finding_id", sa.BigInteger(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("concerns", ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("judge_version", sa.Text(), nullable=False),
        sa.Column(
            "judged_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(_in("outcome", ("judged", "not_judged")), name=f"{TABLE}_outcome_check"),
        # Concerns are criteria, each once; only a judged finding has any. A finding the
        # judge did not judge says why, in a code; a judged one has no reason.
        sa.CheckConstraint(
            "concerns <@ ARRAY[" + ", ".join(repr(c) for c in CRITERIA) + "]::text[]"
            " AND array_position(concerns, NULL) IS NULL"
            + "".join(f" AND cardinality(array_positions(concerns, {c!r})) <= 1" for c in CRITERIA)
            + " AND (outcome = 'judged' OR cardinality(concerns) = 0)",
            name=f"{TABLE}_concerns_check",
        ),
        # Written so that a null reason cannot pass as unknown: only a finding the judge
        # did not judge has a reason, and it is one of the codes.
        sa.CheckConstraint(
            "(outcome = 'not_judged') = (reason IS NOT NULL) AND (reason IS NULL OR "
            + _in("reason", NOT_JUDGED_REASONS)
            + ")",
            name=f"{TABLE}_reason_check",
        ),
        sa.CheckConstraint(
            r"model ~ '^ollama/[^@\s]+@sha256[:][0-9a-f]{64}$'", name=f"{TABLE}_model_check"
        ),
        sa.CheckConstraint("btrim(judge_version) <> ''", name=f"{TABLE}_judge_version_check"),
        sa.PrimaryKeyConstraint("finding_id"),
        sa.ForeignKeyConstraint(
            ["finding_id", "report_id"],
            ["corrective_action_findings.id", "corrective_action_findings.report_id"],
            name=f"{TABLE}_finding_fkey",
        ),
    )
    op.create_index(f"{TABLE}_report_id_idx", TABLE, ["report_id"])
    # The function migration 0013 made for every report table.
    op.execute(
        f"""
        CREATE TRIGGER {TABLE}_append_only BEFORE UPDATE OR DELETE ON {TABLE}
        FOR EACH ROW EXECUTE FUNCTION corrective_action_append_only()
        """
    )


def downgrade() -> None:
    op.execute(f"DROP TRIGGER {TABLE}_append_only ON {TABLE}")
    op.drop_table(TABLE)
