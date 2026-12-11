"""corrective action tables: the run queue, worker status, reports, reviews, run steps

Track 6 writes a draft corrective-action report per lot; a reviewer approves or rejects
it. The API queues a run and writes reviews; the agents worker runs the queue and writes
reports (apps/agents). The rules live here, so that they hold for both, and for a
terminal.

- corrective_action_runs: the queue. queued -> running -> succeeded | failed; a running
  run has a heartbeat and a progress count, and gets its seed when it starts. One active
  (queued or running) run per lot; at most ``QUEUE_LIMIT`` queued runs; a run only for a
  lot whose violations were fetched once (bbl_fetches). A terminal run never changes.
- agents_worker_status: one row per worker: its heartbeat, state and why setup is
  incomplete, as a code.
- corrective_action_reports: one per succeeded run, in the same transaction as the run's
  end. It names its model by digest, its rubric version, seed and corpus version.
- corrective_action_inputs: the report's own snapshot of the violations it was given,
  one row per violation (a violation ID is unique only within its source). Each is a
  finding or not analysed, with a reason from a fixed list and a detail that is a code,
  never model text: inputs = findings + not analysed.
- corrective_action_findings: one per input whose outcome is a finding. It keeps its own
  copy of what it cites (section title and text, edition, page, URL, as-of date): the
  corpus can move on. Its section must be in code_sections when it is written, and a
  cited section, or its document, cannot be deleted while a finding cites it. Its
  evidence is at least eight words of the cited text.
- corrective_action_run_steps: the trace of a run, append-only, never served by the API:
  per violation and step, the model, prompt hash, raw output, verdict and reason.
- corrective_action_reviews and corrective_action_finding_reviews: one review per
  report, written at once with a decision on every finding of the report. A rejected
  finding names one or more of the rubric's criteria R1 to R4.

Reports, inputs, findings, reviews and run steps are append-only: a trigger refuses
UPDATE and DELETE. It guards against mistakes, not against a database superuser; TRUNCATE
is left to an operator. There are no foreign keys to the Track 1 tables; the queue's
trigger reads bbl_fetches.

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-11
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

revision: str = "0013"
down_revision: str | None = "0012"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Written out in corrective_action_runs_admit(); tests compare them.
QUEUE_LIMIT = 5
SOURCES = ("dob_bis", "dob_now", "ecb", "hpd")
# The bbl_fetches keys of the violation sources (app.services.violation_records.FETCH_KEYS).
VIOLATION_FETCH_KEYS = (
    "dob_violations",
    "dob_safety_violations",
    "ecb_violations",
    "hpd_violations",
)
NOT_ANALYSED_REASONS = (
    "closed",
    "cap",
    "budget",
    "law_not_in_corpus",
    "law_not_in_force",
    "no_match",
    "no_text",
    "guardrail_failed",
    "source_never_fetched",
)
CRITERIA = ("R1", "R2", "R3", "R4")
# The advisory lock key for admitting runs, one at a time (agents/locks.py uses others).
ADMISSION_LOCK = 6_020_260_013

APPEND_ONLY_TABLES = (
    "corrective_action_reports",
    "corrective_action_inputs",
    "corrective_action_findings",
    "corrective_action_run_steps",
    "corrective_action_reviews",
    "corrective_action_finding_reviews",
)
_CODE = r"'^[a-z][a-z0-9_]*$'"  # a reason, error or step code: never free text


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


def upgrade() -> None:
    op.create_table(
        "corrective_action_runs",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("bbl", sa.CHAR(length=10), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'queued'"), nullable=False),
        sa.Column("requested_by", sa.Text(), nullable=False),
        sa.Column(
            "requested_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("progress_done", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("progress_total", sa.Integer(), nullable=True),
        sa.Column("seed", sa.BigInteger(), nullable=True),
        sa.Column("supersedes_report_id", sa.BigInteger(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.CheckConstraint("bbl ~ '^[1-5][0-9]{9}$'", name="corrective_action_runs_bbl_check"),
        sa.CheckConstraint(
            _in("status", ("queued", "running", "succeeded", "failed")),
            name="corrective_action_runs_status_check",
        ),
        sa.CheckConstraint(
            r"requested_by = 'cli' OR requested_by ~ '^reviewer:[^\s]+$'",
            name="corrective_action_runs_requested_by_check",
        ),
        sa.CheckConstraint(
            "progress_done >= 0 AND (progress_total IS NULL OR "
            "(progress_total >= 0 AND progress_done <= progress_total))",
            name="corrective_action_runs_progress_check",
        ),
        sa.CheckConstraint(
            f"error IS NULL OR error ~ {_CODE}", name="corrective_action_runs_error_check"
        ),
        # A run starts with a seed and a heartbeat, ends with a time; it fails with an
        # error code and succeeds without one. A queued run can fail without starting.
        sa.CheckConstraint(
            "(status <> 'queued' OR (started_at IS NULL AND seed IS NULL)) AND"
            " (status NOT IN ('running', 'succeeded') OR (started_at IS NOT NULL"
            " AND heartbeat_at IS NOT NULL AND seed IS NOT NULL))",
            name="corrective_action_runs_started_check",
        ),
        sa.CheckConstraint(
            "(status IN ('succeeded', 'failed')) = (finished_at IS NOT NULL)",
            name="corrective_action_runs_finished_check",
        ),
        sa.CheckConstraint(
            "(status = 'failed') = (error IS NOT NULL)", name="corrective_action_runs_failed_check"
        ),
        sa.PrimaryKeyConstraint("id"),
        # The target of the report's key, which names the lot too.
        sa.UniqueConstraint("id", "bbl", name="corrective_action_runs_id_bbl_key"),
    )
    op.create_index(
        "corrective_action_runs_one_active_idx",
        "corrective_action_runs",
        ["bbl"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )
    op.create_index(
        "corrective_action_runs_queue_idx",
        "corrective_action_runs",
        ["requested_at", "id"],
        postgresql_where=sa.text("status = 'queued'"),
    )

    op.create_table(
        "agents_worker_status",
        sa.Column("worker", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("corpus_version", sa.Integer(), nullable=True),
        sa.CheckConstraint("worker <> ''", name="agents_worker_status_worker_check"),
        sa.CheckConstraint(
            _in("state", ("ready", "busy", "setup_incomplete")),
            name="agents_worker_status_state_check",
        ),
        sa.CheckConstraint(
            f"(state = 'setup_incomplete') = (reason IS NOT NULL) AND "
            f"(reason IS NULL OR reason ~ {_CODE})",
            name="agents_worker_status_reason_check",
        ),
        sa.PrimaryKeyConstraint("worker"),
    )

    op.create_table(
        "corrective_action_reports",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("bbl", sa.CHAR(length=10), nullable=False),
        sa.Column(
            "generated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("rubric_version", sa.Text(), nullable=False),
        sa.Column("seed", sa.BigInteger(), nullable=False),
        sa.Column("violations_as_of", JSONB(), nullable=False),
        sa.Column("corpus_version", sa.Integer(), nullable=False),
        sa.Column("supersedes_report_id", sa.BigInteger(), nullable=True),
        sa.CheckConstraint(
            r"model ~ '^ollama/[^@\s]+@sha256[:][0-9a-f]{64}$'",
            name="corrective_action_reports_model_check",
        ),
        sa.CheckConstraint(
            "rubric_version <> ''", name="corrective_action_reports_rubric_version_check"
        ),
        sa.CheckConstraint(
            "jsonb_typeof(violations_as_of) = 'object'",
            name="corrective_action_reports_violations_as_of_check",
        ),
        sa.CheckConstraint(
            "corpus_version >= 1", name="corrective_action_reports_corpus_version_check"
        ),
        sa.CheckConstraint(
            "supersedes_report_id IS NULL OR supersedes_report_id < id",
            name="corrective_action_reports_supersedes_check",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", name="corrective_action_reports_run_id_key"),
        sa.ForeignKeyConstraint(
            ["run_id", "bbl"],
            ["corrective_action_runs.id", "corrective_action_runs.bbl"],
            name="corrective_action_reports_run_fkey",
        ),
        sa.ForeignKeyConstraint(
            ["supersedes_report_id"],
            ["corrective_action_reports.id"],
            name="corrective_action_reports_supersedes_report_id_fkey",
        ),
    )
    op.create_index("corrective_action_reports_bbl_idx", "corrective_action_reports", ["bbl", "id"])
    op.create_foreign_key(
        "corrective_action_runs_supersedes_report_id_fkey",
        "corrective_action_runs",
        "corrective_action_reports",
        ["supersedes_report_id"],
        ["id"],
    )

    op.create_table(
        "corrective_action_inputs",
        sa.Column("report_id", sa.BigInteger(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("violation_id", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=True),
        sa.Column("violation_class", sa.Text(), nullable=True),
        sa.Column("violation_type", sa.Text(), nullable=True),
        sa.Column("issued_on", sa.Date(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("law_texts", ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("balance_due", sa.Numeric(14, 2), nullable=True),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.CheckConstraint(_in("source", SOURCES), name="corrective_action_inputs_source_check"),
        sa.CheckConstraint(
            "violation_id <> ''", name="corrective_action_inputs_violation_id_check"
        ),
        sa.CheckConstraint(
            "status IS NULL OR " + _in("status", ("open", "closed")),
            name="corrective_action_inputs_status_check",
        ),
        sa.CheckConstraint(
            "violation_class IS NULL OR " + _in("violation_class", ("A", "B", "C", "I")),
            name="corrective_action_inputs_violation_class_check",
        ),
        sa.CheckConstraint(
            "array_position(law_texts, NULL) IS NULL",
            name="corrective_action_inputs_law_texts_check",
        ),
        sa.CheckConstraint(
            _in("outcome", ("finding", "not_analysed")),
            name="corrective_action_inputs_outcome_check",
        ),
        # Not analysed: a reason from the list, and maybe a detail code. A finding: neither.
        sa.CheckConstraint(
            "(outcome = 'not_analysed') = (reason IS NOT NULL) AND "
            "(reason IS NULL OR " + _in("reason", NOT_ANALYSED_REASONS) + ") AND "
            f"(detail IS NULL OR (reason IS NOT NULL AND detail ~ {_CODE}))",
            name="corrective_action_inputs_reason_check",
        ),
        sa.PrimaryKeyConstraint("report_id", "source", "violation_id"),
        # The target of a finding's key: a finding names its input and its outcome.
        sa.UniqueConstraint(
            "report_id",
            "source",
            "violation_id",
            "outcome",
            name="corrective_action_inputs_outcome_key",
        ),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["corrective_action_reports.id"],
            name="corrective_action_inputs_report_id_fkey",
        ),
    )

    op.create_table(
        "corrective_action_findings",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("report_id", sa.BigInteger(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("violation_id", sa.Text(), nullable=False),
        sa.Column("outcome", sa.Text(), server_default=sa.text("'finding'"), nullable=False),
        sa.Column("code_section", sa.Text(), nullable=False),
        sa.Column("section_title", sa.Text(), nullable=False),
        sa.Column("section_text", sa.Text(), nullable=False),
        sa.Column("edition", sa.Text(), nullable=False),
        sa.Column("page", sa.Integer(), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("source_as_of", sa.Date(), nullable=False),
        sa.Column("corrective_action", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Double(), nullable=False),
        sa.Column("match_method", sa.Text(), nullable=False),
        sa.CheckConstraint("outcome = 'finding'", name="corrective_action_findings_outcome_check"),
        sa.CheckConstraint(
            "btrim(section_title) <> '' AND btrim(section_text) <> '' AND btrim(edition) <> ''"
            " AND btrim(corrective_action) <> ''",
            name="corrective_action_findings_required_check",
        ),
        sa.CheckConstraint("page >= 1", name="corrective_action_findings_page_check"),
        # At least eight words, and those words in the cited text (whitespace collapsed).
        sa.CheckConstraint(
            r"cardinality(regexp_split_to_array(btrim(evidence), '\s+')) >= 8 AND "
            r"strpos(regexp_replace(section_text, '\s+', ' ', 'g'),"
            r" regexp_replace(btrim(evidence), '\s+', ' ', 'g')) > 0",
            name="corrective_action_findings_evidence_check",
        ),
        sa.CheckConstraint(
            r"source_url ~ '^https[:]//[^/?#\s]+([/?#]\S*)?$'",
            name="corrective_action_findings_source_url_check",
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1",
            name="corrective_action_findings_confidence_check",
        ),
        sa.CheckConstraint(
            _in("match_method", ("declared", "agent"))
            + " AND (match_method = 'agent' OR confidence = 1)",
            name="corrective_action_findings_match_method_check",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "report_id", "source", "violation_id", name="corrective_action_findings_input_key"
        ),
        # The target of a finding review's key, which names the report too.
        sa.UniqueConstraint("id", "report_id", name="corrective_action_findings_id_report_id_key"),
        sa.ForeignKeyConstraint(
            ["report_id", "source", "violation_id", "outcome"],
            [
                "corrective_action_inputs.report_id",
                "corrective_action_inputs.source",
                "corrective_action_inputs.violation_id",
                "corrective_action_inputs.outcome",
            ],
            name="corrective_action_findings_input_fkey",
        ),
        # Restrict: a cited section, and the document it belongs to, stay.
        sa.ForeignKeyConstraint(
            ["code_section"],
            ["code_sections.section_key"],
            name="corrective_action_findings_code_section_fkey",
            ondelete="RESTRICT",
        ),
    )
    op.create_index(
        "corrective_action_findings_code_section_idx",
        "corrective_action_findings",
        ["code_section"],
    )

    op.create_table(
        "corrective_action_run_steps",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("run_id", sa.BigInteger(), nullable=False),
        sa.Column("source", sa.Text(), nullable=True),
        sa.Column("violation_id", sa.Text(), nullable=True),
        sa.Column("step", sa.Text(), nullable=False),
        sa.Column("attempt", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("model", sa.Text(), nullable=True),
        sa.Column("prompt_hash", sa.Text(), nullable=True),
        sa.Column("raw_output", sa.Text(), nullable=True),
        sa.Column("verdict", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("eval_count", sa.Integer(), nullable=True),
        sa.Column("eval_duration_ns", sa.BigInteger(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "(source IS NULL) = (violation_id IS NULL) AND "
            "(source IS NULL OR " + _in("source", SOURCES) + ")",
            name="corrective_action_run_steps_violation_check",
        ),
        sa.CheckConstraint(f"step ~ {_CODE}", name="corrective_action_run_steps_step_check"),
        sa.CheckConstraint("attempt >= 1", name="corrective_action_run_steps_attempt_check"),
        sa.CheckConstraint(
            "prompt_hash IS NULL OR prompt_hash ~ '^[0-9a-f]{64}$'",
            name="corrective_action_run_steps_prompt_hash_check",
        ),
        sa.CheckConstraint(
            _in("verdict", ("accepted", "rejected", "error", "info")),
            name="corrective_action_run_steps_verdict_check",
        ),
        sa.CheckConstraint(
            "(duration_ms IS NULL OR duration_ms >= 0) AND (eval_count IS NULL OR eval_count >= 0)"
            " AND (eval_duration_ns IS NULL OR eval_duration_ns >= 0)",
            name="corrective_action_run_steps_counts_check",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["corrective_action_runs.id"],
            name="corrective_action_run_steps_run_id_fkey",
        ),
    )
    op.create_index(
        "corrective_action_run_steps_run_id_idx", "corrective_action_run_steps", ["run_id", "id"]
    )

    op.create_table(
        "corrective_action_reviews",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("report_id", sa.BigInteger(), nullable=False),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("reviewer_sub", sa.Text(), nullable=False),
        sa.Column("reviewer_display_name", sa.Text(), nullable=False),
        sa.Column(
            "decided_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.CheckConstraint(
            _in("decision", ("approved", "rejected")),
            name="corrective_action_reviews_decision_check",
        ),
        sa.CheckConstraint(
            "btrim(reviewer_sub) <> '' AND btrim(reviewer_display_name) <> ''",
            name="corrective_action_reviews_reviewer_check",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("report_id", name="corrective_action_reviews_report_id_key"),
        sa.UniqueConstraint("id", "report_id", name="corrective_action_reviews_id_report_id_key"),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["corrective_action_reports.id"],
            name="corrective_action_reviews_report_id_fkey",
        ),
    )

    op.create_table(
        "corrective_action_finding_reviews",
        sa.Column("review_id", sa.BigInteger(), nullable=False),
        sa.Column("report_id", sa.BigInteger(), nullable=False),
        sa.Column("finding_id", sa.BigInteger(), nullable=False),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("criteria", ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.CheckConstraint(
            _in("decision", ("accepted", "rejected")),
            name="corrective_action_finding_reviews_decision_check",
        ),
        # A rejection names one or more criteria, each once; an acceptance names none.
        sa.CheckConstraint(
            "criteria <@ ARRAY[" + ", ".join(repr(c) for c in CRITERIA) + "]::text[]"
            " AND array_position(criteria, NULL) IS NULL"
            + "".join(f" AND cardinality(array_positions(criteria, {c!r})) <= 1" for c in CRITERIA)
            + " AND (decision = 'rejected') = (cardinality(criteria) > 0)",
            name="corrective_action_finding_reviews_criteria_check",
        ),
        sa.PrimaryKeyConstraint("review_id", "finding_id"),
        sa.UniqueConstraint("finding_id", name="corrective_action_finding_reviews_finding_id_key"),
        sa.ForeignKeyConstraint(
            ["review_id", "report_id"],
            ["corrective_action_reviews.id", "corrective_action_reviews.report_id"],
            name="corrective_action_finding_reviews_review_fkey",
        ),
        sa.ForeignKeyConstraint(
            ["finding_id", "report_id"],
            ["corrective_action_findings.id", "corrective_action_findings.report_id"],
            name="corrective_action_finding_reviews_finding_fkey",
        ),
    )

    _create_functions()


def _create_functions() -> None:
    # Admission: one at a time, so that two requests cannot both pass the limit.
    op.execute(
        """
        CREATE FUNCTION corrective_action_runs_admit() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            PERFORM pg_advisory_xact_lock(6020260013);
            IF NEW.status <> 'queued' THEN
                RAISE EXCEPTION 'a run is queued first'
                    USING ERRCODE = 'check_violation',
                          CONSTRAINT = 'corrective_action_runs_queued_first';
            END IF;
            IF NOT EXISTS (
                SELECT 1 FROM bbl_fetches
                WHERE bbl = NEW.bbl AND fetch_key IN (
                    'dob_violations', 'dob_safety_violations', 'ecb_violations', 'hpd_violations'
                ) AND last_success_at IS NOT NULL
            ) THEN
                RAISE EXCEPTION 'no violations were ever fetched for this lot'
                    USING ERRCODE = 'check_violation',
                          CONSTRAINT = 'corrective_action_runs_lot_fetched';
            END IF;
            IF (SELECT count(*) FROM corrective_action_runs WHERE status = 'queued')
                    >= 5 THEN
                RAISE EXCEPTION 'the queue holds 5 runs already'
                    USING ERRCODE = 'check_violation',
                          CONSTRAINT = 'corrective_action_runs_queue_limit';
            END IF;
            RETURN NEW;
        END
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER corrective_action_runs_admit BEFORE INSERT ON corrective_action_runs
        FOR EACH ROW EXECUTE FUNCTION corrective_action_runs_admit()
        """
    )
    # A run moves forward only, and what it was asked never changes.
    op.execute(
        """
        CREATE FUNCTION corrective_action_runs_transition() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF (NEW.id, NEW.bbl, NEW.requested_by, NEW.requested_at)
                    IS DISTINCT FROM (OLD.id, OLD.bbl, OLD.requested_by, OLD.requested_at)
               OR OLD.status IN ('succeeded', 'failed')
               OR NOT (
                   (OLD.status = NEW.status)
                   OR (OLD.status = 'queued' AND NEW.status IN ('running', 'failed'))
                   OR (OLD.status = 'running' AND NEW.status IN ('succeeded', 'failed'))
               )
               OR (OLD.status = 'running' AND NEW.seed IS DISTINCT FROM OLD.seed)
            THEN
                RAISE EXCEPTION 'run %: % -> % is not allowed', OLD.id, OLD.status, NEW.status
                    USING ERRCODE = 'check_violation',
                          CONSTRAINT = 'corrective_action_runs_transition';
            END IF;
            RETURN NEW;
        END
        $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER corrective_action_runs_transition BEFORE UPDATE ON corrective_action_runs
        FOR EACH ROW EXECUTE FUNCTION corrective_action_runs_transition()
        """
    )
    op.execute(
        """
        CREATE FUNCTION corrective_action_append_only() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only: % refused', TG_TABLE_NAME, TG_OP
                USING ERRCODE = 'restrict_violation',
                      CONSTRAINT = TG_TABLE_NAME || '_append_only';
        END
        $$
        """
    )
    for table in APPEND_ONLY_TABLES:
        op.execute(
            f"""
            CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION corrective_action_append_only()
            """
        )
    # At commit: a report has inputs, a finding for each input whose outcome is one, and
    # its run succeeded with it; a succeeded run has its report.
    op.execute(
        """
        CREATE FUNCTION corrective_action_reports_complete() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM corrective_action_inputs WHERE report_id = NEW.id) THEN
                RAISE EXCEPTION 'report %: no inputs', NEW.id
                    USING ERRCODE = 'check_violation',
                          CONSTRAINT = 'corrective_action_reports_complete';
            END IF;
            IF EXISTS (
                SELECT 1 FROM corrective_action_inputs AS i
                WHERE i.report_id = NEW.id AND i.outcome = 'finding' AND NOT EXISTS (
                    SELECT 1 FROM corrective_action_findings AS f
                    WHERE (f.report_id, f.source, f.violation_id)
                        = (i.report_id, i.source, i.violation_id)
                )
            ) THEN
                RAISE EXCEPTION 'report %: an input whose outcome is a finding has none', NEW.id
                    USING ERRCODE = 'check_violation',
                          CONSTRAINT = 'corrective_action_reports_complete';
            END IF;
            IF (SELECT status FROM corrective_action_runs WHERE id = NEW.run_id)
                    IS DISTINCT FROM 'succeeded' THEN
                RAISE EXCEPTION 'report %: its run did not succeed with it', NEW.id
                    USING ERRCODE = 'check_violation',
                          CONSTRAINT = 'corrective_action_reports_complete';
            END IF;
            RETURN NULL;
        END
        $$
        """
    )
    op.execute(
        """
        CREATE CONSTRAINT TRIGGER corrective_action_reports_complete
        AFTER INSERT ON corrective_action_reports DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION corrective_action_reports_complete()
        """
    )
    op.execute(
        """
        CREATE FUNCTION corrective_action_runs_reported() RETURNS trigger
        LANGUAGE plpgsql AS $$
        DECLARE
            current text;
        BEGIN
            -- The run as it is at commit: a heartbeat earlier in the transaction saw it
            -- running.
            SELECT status INTO current FROM corrective_action_runs WHERE id = NEW.id;
            IF current = 'succeeded' AND NOT EXISTS (
                SELECT 1 FROM corrective_action_reports WHERE run_id = NEW.id
            ) THEN
                RAISE EXCEPTION 'run %: succeeded without a report', NEW.id
                    USING ERRCODE = 'check_violation',
                          CONSTRAINT = 'corrective_action_runs_reported';
            END IF;
            IF current <> 'succeeded' AND EXISTS (
                SELECT 1 FROM corrective_action_reports WHERE run_id = NEW.id
            ) THEN
                RAISE EXCEPTION 'run %: has a report but did not succeed', NEW.id
                    USING ERRCODE = 'check_violation',
                          CONSTRAINT = 'corrective_action_runs_reported';
            END IF;
            RETURN NULL;
        END
        $$
        """
    )
    op.execute(
        """
        CREATE CONSTRAINT TRIGGER corrective_action_runs_reported
        AFTER UPDATE ON corrective_action_runs DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION corrective_action_runs_reported()
        """
    )
    # At commit: a review decides on every finding of its report.
    op.execute(
        """
        CREATE FUNCTION corrective_action_reviews_complete() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM corrective_action_findings AS f
                WHERE f.report_id = NEW.report_id AND NOT EXISTS (
                    SELECT 1 FROM corrective_action_finding_reviews AS r
                    WHERE r.review_id = NEW.id AND r.finding_id = f.id
                )
            ) THEN
                RAISE EXCEPTION 'review %: a finding of report % has no decision',
                        NEW.id, NEW.report_id
                    USING ERRCODE = 'check_violation',
                          CONSTRAINT = 'corrective_action_reviews_complete';
            END IF;
            RETURN NULL;
        END
        $$
        """
    )
    op.execute(
        """
        CREATE CONSTRAINT TRIGGER corrective_action_reviews_complete
        AFTER INSERT ON corrective_action_reviews DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION corrective_action_reviews_complete()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER corrective_action_reviews_complete ON corrective_action_reviews")
    op.execute("DROP TRIGGER corrective_action_runs_reported ON corrective_action_runs")
    op.execute("DROP TRIGGER corrective_action_reports_complete ON corrective_action_reports")
    for table in APPEND_ONLY_TABLES:
        op.execute(f"DROP TRIGGER {table}_append_only ON {table}")
    op.execute("DROP TRIGGER corrective_action_runs_transition ON corrective_action_runs")
    op.execute("DROP TRIGGER corrective_action_runs_admit ON corrective_action_runs")
    for function in (
        "corrective_action_reviews_complete",
        "corrective_action_runs_reported",
        "corrective_action_reports_complete",
        "corrective_action_append_only",
        "corrective_action_runs_transition",
        "corrective_action_runs_admit",
    ):
        op.execute(f"DROP FUNCTION {function}()")
    op.drop_table("corrective_action_finding_reviews")
    op.drop_table("corrective_action_reviews")
    op.drop_index(
        "corrective_action_run_steps_run_id_idx", table_name="corrective_action_run_steps"
    )
    op.drop_table("corrective_action_run_steps")
    op.drop_index(
        "corrective_action_findings_code_section_idx", table_name="corrective_action_findings"
    )
    op.drop_table("corrective_action_findings")
    op.drop_table("corrective_action_inputs")
    op.drop_constraint(
        "corrective_action_runs_supersedes_report_id_fkey", "corrective_action_runs", "foreignkey"
    )
    op.drop_index("corrective_action_reports_bbl_idx", table_name="corrective_action_reports")
    op.drop_table("corrective_action_reports")
    op.drop_table("agents_worker_status")
    op.drop_index("corrective_action_runs_queue_idx", table_name="corrective_action_runs")
    op.drop_index("corrective_action_runs_one_active_idx", table_name="corrective_action_runs")
    op.drop_table("corrective_action_runs")
