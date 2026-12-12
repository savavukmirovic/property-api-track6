"""The corrective-action routes: the public answer, the reviewer's, asking for a report and
reviewing one (Track 6, D9 and D14).

The rows a worker would write are written here directly, committed, and removed after
each test (TRUNCATE: the report tables refuse DELETE). The app runs with no network.
"""

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.security import (
    AGENTS_TOKEN_HEADER,
    INTERNAL_TOKEN_HEADER,
    REVIEWER_NAME_HEADER,
    REVIEWER_SUB_HEADER,
)
from app.settings import Settings
from app.tools import export_report, review_stats
from tests.factories.upstream import offline_transport

UpstreamClient = Callable[..., AbstractAsyncContextManager[httpx.AsyncClient]]

BBL = "1008370012"
UNFETCHED_BBL = "1000010001"
TOKEN = "i" * 64
AGENTS_TOKEN = "a" * 64
SUB = "reviewer@example.com"
NAME = "Jos\N{LATIN SMALL LETTER E WITH ACUTE} Reviewer"
REVIEWER = {
    INTERNAL_TOKEN_HEADER: TOKEN,
    REVIEWER_SUB_HEADER: quote(SUB, safe=""),
    REVIEWER_NAME_HEADER: quote(NAME, safe=""),
}
MODEL = "ollama/qwen3.5:9b-q4_K_M@sha256:" + "a" * 64
RUBRIC = "rubric-v1+0123456789ab"
SECTION = "AC 27-2005"
SECTION_TEXT = (
    "The owner of a multiple dwelling shall keep the premises in good repair. The owner"
    " shall be responsible for compliance with the requirements of this code."
)
EVIDENCE = "The owner of a multiple dwelling shall keep the premises in good repair."
PUBLIC = f"/properties/{BBL}/corrective-actions"
REVIEW_VIEW = f"{PUBLIC}/review"
RUNS = f"{PUBLIC}/runs"

# What the public answer must never hold, at any depth.
PRIVATE_KEYS = {
    "reviewer_sub",
    "comment",
    "criteria",
    "section_text",
    "working",
    "run",
    "worker",
    "error",
    "seed",
    "judge",
    "concerns",
}
JUDGE_MODEL = "ollama/qwen3:14b-q4_K_M@sha256:" + "b" * 64
CORRECTIVE_TABLES = (
    "corrective_action_finding_judgements",
    "corrective_action_finding_reviews",
    "corrective_action_reviews",
    "corrective_action_findings",
    "corrective_action_inputs",
    "corrective_action_run_steps",
    "corrective_action_reports",
    "corrective_action_runs",
    "agents_worker_status",
    "code_chunks",
    "code_sections",
    "corpus_pages",
    "corpus_documents",
)


async def execute(session: AsyncSession, sql: str, **params: Any) -> Any:
    result = await session.execute(text(sql), params)
    return result.scalar() if result.returns_rows else None  # type: ignore[attr-defined]


@dataclass
class Lot:
    """A lot as the API's cache and the agents' tables hold it, written by the test."""

    session: AsyncSession
    bbl: str = BBL
    violations: dict[str, str | None] = field(default_factory=dict)

    async def fetched(self, bbl: str | None = None) -> None:
        await execute(
            self.session,
            """
            INSERT INTO bbl_fetches (bbl, fetch_key, status, last_attempt_at, last_success_at)
            VALUES (:bbl, 'hpd_violations', 'ok', now(), now())
            ON CONFLICT DO NOTHING
            """,
            bbl=bbl or self.bbl,
        )
        await self.session.commit()

    async def violation(self, violation_id: str, status: str | None) -> None:
        """An HPD violation of the lot, in the API's cache."""
        await execute(
            self.session,
            """
            INSERT INTO hpd_violations (violationid, bbl, violation_class, issued_date,
                                        status, description, raw, fetched_at)
            VALUES (:id, :bbl, 'C', '2026-01-05', :status, 'Repair the broken plaster.',
                    '{}'::jsonb, now())
            ON CONFLICT (bbl, violationid) DO UPDATE SET status = EXCLUDED.status
            """,
            id=violation_id,
            bbl=self.bbl,
            status=status,
        )
        await self.session.commit()
        self.violations[violation_id] = status

    async def section(self) -> None:
        document = await execute(
            self.session,
            """
            INSERT INTO corpus_documents
                (kind, sha256, page_count, fingerprint, edition, as_of, url, embed_model)
            VALUES ('code', :sha256, 3, 'f', '2024', '2024-01-01',
                    'https://example.gov/hmc.pdf', 'qwen3-embedding:0.6b')
            RETURNING id
            """,
            sha256="c" * 64,
        )
        await execute(
            self.session,
            """
            INSERT INTO code_sections
                (section_key, document_id, title, page_start, page_end, text, page_breaks)
            VALUES (:key, :document, 'Duties of owner', 2, 2, :text, '{}')
            """,
            key=SECTION,
            document=document,
            text=SECTION_TEXT,
        )
        await self.session.commit()

    async def report(
        self,
        findings: list[str],
        left_out: dict[str, str] | None = None,
        *,
        corpus_version: int = 1,
        rubric: str = RUBRIC,
    ) -> tuple[int, dict[str, int]]:
        """A succeeded run and its report, as the worker writes them: a finding on each of
        ``findings`` and each of ``left_out`` not analysed for its reason. Returns the
        report's ID and each finding's ID by violation."""
        run_id = await execute(
            self.session,
            "INSERT INTO corrective_action_runs (bbl, requested_by) VALUES (:bbl, 'cli')"
            " RETURNING id",
            bbl=self.bbl,
        )
        await execute(
            self.session,
            "UPDATE corrective_action_runs SET status = 'running', started_at = now(),"
            " heartbeat_at = now(), seed = 7 WHERE id = :id",
            id=run_id,
        )
        report_id = await execute(
            self.session,
            """
            INSERT INTO corrective_action_reports
                (run_id, bbl, model, rubric_version, seed, violations_as_of, corpus_version,
                 supersedes_report_id)
            VALUES (:run, :bbl, :model, :rubric, 7, CAST(:as_of AS jsonb), :corpus,
                    (SELECT max(id) FROM corrective_action_reports WHERE bbl = :bbl))
            RETURNING id
            """,
            run=run_id,
            bbl=self.bbl,
            model=MODEL,
            rubric=rubric,
            as_of=json.dumps({"hpd": "2026-12-10T10:00:00+00:00", "ecb": None}),
            corpus=corpus_version,
        )
        rows = [(v, "finding", None) for v in findings] + [
            (v, "not_analysed", reason) for v, reason in (left_out or {}).items()
        ]
        for violation_id, outcome, reason in rows:
            await execute(
                self.session,
                """
                INSERT INTO corrective_action_inputs
                    (report_id, source, violation_id, status, violation_class, issued_on,
                     description, outcome, reason)
                VALUES (:report, 'hpd', :id, :status, 'C', '2026-01-05',
                        'Repair the broken plaster.', :outcome, :reason)
                """,
                report=report_id,
                id=violation_id,
                status="closed" if reason == "closed" else "open",
                outcome=outcome,
                reason=reason,
            )
        ids: dict[str, int] = {}
        for violation_id in findings:
            ids[violation_id] = await execute(
                self.session,
                """
                INSERT INTO corrective_action_findings
                    (report_id, source, violation_id, code_section, section_title,
                     section_text, edition, page, evidence, source_url, source_as_of,
                     corrective_action, confidence, match_method)
                VALUES (:report, 'hpd', :id, :section, 'Duties of owner', :text, '2024', 2,
                        :evidence, 'https://example.gov/hmc.pdf', '2024-01-01',
                        'Repair the plaster.', 1, 'declared')
                RETURNING id
                """,
                report=report_id,
                id=violation_id,
                section=SECTION,
                text=SECTION_TEXT,
                evidence=EVIDENCE,
            )
        await execute(
            self.session,
            "UPDATE corrective_action_runs SET status = 'succeeded', finished_at = now()"
            " WHERE id = :id",
            id=run_id,
        )
        await self.session.commit()
        return int(report_id), ids

    async def judgement(
        self,
        report_id: int,
        finding_id: int,
        concerns: list[str],
        reason: str | None = None,
    ) -> None:
        """The judge's advice on a finding, as the worker writes it with the report."""
        await execute(
            self.session,
            """
            INSERT INTO corrective_action_finding_judgements
                (report_id, finding_id, outcome, concerns, reason, model, judge_version)
            VALUES (:report, :finding, :outcome, :concerns, :reason, :model, 'judge-v1+abc')
            """,
            report=report_id,
            finding=finding_id,
            outcome="judged" if reason is None else "not_judged",
            concerns=concerns,
            reason=reason,
            model=JUDGE_MODEL,
        )
        await self.session.commit()

    async def worker(
        self,
        state: str = "ready",
        *,
        reason: str | None = None,
        age_seconds: int = 0,
        corpus_version: int = 1,
        rubric: str | None = RUBRIC,
    ) -> None:
        await execute(
            self.session,
            """
            INSERT INTO agents_worker_status
                (worker, state, reason, heartbeat_at, model, corpus_version, rubric_version)
            VALUES ('agents-1', :state, :reason, now() - make_interval(secs => :age),
                    'qwen3.5:9b-q4_K_M', :corpus, :rubric)
            ON CONFLICT (worker) DO UPDATE SET
                state = EXCLUDED.state, reason = EXCLUDED.reason,
                heartbeat_at = EXCLUDED.heartbeat_at, corpus_version = EXCLUDED.corpus_version,
                rubric_version = EXCLUDED.rubric_version
            """,
            state=state,
            reason=reason,
            age=age_seconds,
            corpus=corpus_version,
            rubric=rubric,
        )
        await self.session.commit()


@pytest.fixture
async def lot(db_session: AsyncSession) -> AsyncIterator[Lot]:
    """The demo lot with H1 and H2 open and H3 closed, and the section its findings cite."""
    lot = Lot(db_session)
    await lot.fetched()
    for violation_id, status in (("H1", "open"), ("H2", "open"), ("H3", "closed")):
        await lot.violation(violation_id, status)
    await lot.section()
    try:
        yield lot
    finally:
        await db_session.rollback()
        await db_session.execute(text(f"TRUNCATE {', '.join(CORRECTIVE_TABLES)} CASCADE"))
        await db_session.execute(text("DELETE FROM hpd_violations"))
        await db_session.execute(text("DELETE FROM bbl_fetches"))
        await db_session.commit()


@pytest.fixture
def api(
    upstream_client: UpstreamClient,
) -> Callable[[], AbstractAsyncContextManager[httpx.AsyncClient]]:
    """The app with both service tokens configured and no network."""
    calls: list[str] = []

    def make() -> AbstractAsyncContextManager[httpx.AsyncClient]:
        return upstream_client(
            offline_transport(calls),
            internal_api_token=SecretStr(TOKEN),
            agents_api_token=SecretStr(AGENTS_TOKEN),
        )

    return make


Api = Callable[[], AbstractAsyncContextManager[httpx.AsyncClient]]


async def get(api: Api, path: str, headers: dict[str, str] | None = None) -> httpx.Response:
    async with api() as client:
        return await client.get(path, headers=headers or {})


async def post(
    api: Api, path: str, body: Any = None, headers: dict[str, str] | None = None
) -> httpx.Response:
    async with api() as client:
        return await client.post(path, json=body, headers=REVIEWER if headers is None else headers)


def keys(value: Any) -> Iterator[str]:
    """Every key at any depth of a JSON value."""
    if isinstance(value, dict):
        for key, inner in value.items():
            yield key
            yield from keys(inner)
    elif isinstance(value, list):
        for inner in value:
            yield from keys(inner)


def review_path(report_id: int, bbl: str = BBL) -> str:
    return f"/properties/{bbl}/corrective-actions/reports/{report_id}/review"


def decisions(ids: dict[str, int], rejected: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    return [
        {"finding_id": finding_id, "decision": "rejected", "criteria": ["R2"], "comment": "No"}
        if violation_id in rejected
        else {"finding_id": finding_id, "decision": "accepted"}
        for violation_id, finding_id in ids.items()
    ]


async def approve(api: Api, report_id: int, ids: dict[str, int], *rejected: str) -> None:
    body = {"decision": "approved", "comment": "Checked.", "findings": decisions(ids, rejected)}
    response = await post(api, review_path(report_id), body)
    assert response.status_code == 201, response.text


# The public answer


async def test_with_nothing_approved_the_public_answer_says_so_in_one_sentence(
    lot: Lot, api: Api
) -> None:
    await lot.report(["H1"], {"H2": "no_match", "H3": "closed"})  # a draft, unreviewed

    response = await get(api, PUBLIC)

    assert response.status_code == 200
    body = response.json()
    assert body["report"] is None
    assert body["notice"] == "No corrective-action report has been approved for this property."
    assert body["coverage"] == {
        "open_violations": 2,
        "approved": 0,
        "rejected_in_review": 0,
        "not_analysed": [],
    }
    assert body["disclosure"] is None
    assert body["freshness"] is None


async def test_a_lot_never_fetched_has_nothing_to_show(lot: Lot, api: Api) -> None:
    response = await get(api, f"/properties/{UNFETCHED_BBL}/corrective-actions")

    assert response.status_code == 200
    assert response.json()["coverage"]["open_violations"] == 0


async def test_the_public_answer_has_the_accepted_findings_only_and_nothing_private(
    lot: Lot, api: Api
) -> None:
    await lot.violation("H4", "open")
    report_id, ids = await lot.report(["H1", "H4"], {"H2": "no_match", "H3": "closed"})
    await lot.worker()
    await approve(api, report_id, ids, "H4")

    body = (await get(api, PUBLIC)).json()

    report = body["report"]
    assert [f["violation"]["id"] for f in report["findings"]] == ["H1"]
    assert report["review"] == {
        "decision": "approved",
        "reviewer_display_name": NAME,
        "decided_at": report["review"]["decided_at"],
    }
    assert body["coverage"] == {
        "open_violations": 3,
        "approved": 1,
        "rejected_in_review": 1,
        "not_analysed": [
            {"reason": "closed", "text": "Closed at the source.", "count": 1},
            {
                "reason": "no_match",
                "text": "No section of the code could be matched with confidence.",
                "count": 1,
            },
        ],
    }
    assert body["disclosure"]["model"] == MODEL
    assert body["disclosure"]["code_editions"] == ["2024"]
    assert body["freshness"] == {"verdict": "current", "reasons": []}
    assert report["findings"][0]["match_method_text"] == "The violation names this section."
    assert not set(keys(body)) & PRIVATE_KEYS
    assert SUB not in json.dumps(body)


async def test_a_newer_draft_leaves_the_published_report_as_it_was(lot: Lot, api: Api) -> None:
    first, ids = await lot.report(["H1"], {"H2": "no_match", "H3": "closed"})
    await approve(api, first, ids)
    await lot.report(["H1", "H2"], {"H3": "closed"})  # awaiting review

    body = (await get(api, PUBLIC)).json()

    assert body["report"]["id"] == first
    assert len(body["report"]["findings"]) == 1


async def test_a_rejected_newer_report_is_never_published(lot: Lot, api: Api) -> None:
    first, ids = await lot.report(["H1"], {"H2": "no_match", "H3": "closed"})
    await approve(api, first, ids)
    second, second_ids = await lot.report(["H1", "H2"], {"H3": "closed"})
    body = {"decision": "rejected", "findings": decisions(second_ids, ("H2",))}
    assert (await post(api, review_path(second), body)).status_code == 201

    assert (await get(api, PUBLIC)).json()["report"]["id"] == first


# Freshness


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("new_violation", "new_violations"),
        ("closed", "violations_closed"),
        ("corpus", "corpus_changed"),
        ("rubric", "rubric_changed"),
    ],
)
async def test_the_published_report_is_stale_when_the_lot_or_the_worker_moved_on(
    lot: Lot, api: Api, change: str, reason: str
) -> None:
    report_id, ids = await lot.report(["H1"], {"H2": "no_match", "H3": "closed"})
    await lot.worker()
    await approve(api, report_id, ids)
    if change == "new_violation":
        await lot.violation("H5", "open")
    elif change == "closed":
        await lot.violation("H1", "closed")
    elif change == "corpus":
        await lot.worker(corpus_version=2)
    else:
        await lot.worker(rubric="rubric-v1+ba9876543210")

    body = (await get(api, PUBLIC)).json()

    assert body["freshness"] == {"verdict": "stale", "reasons": [reason]}


async def test_a_closed_violation_that_opens_again_is_new(lot: Lot, api: Api) -> None:
    report_id, ids = await lot.report(["H1"], {"H2": "no_match", "H3": "closed"})
    await approve(api, report_id, ids)
    await lot.violation("H3", "open")

    body = (await get(api, PUBLIC)).json()

    assert body["freshness"]["reasons"] == ["new_violations"]


# The reviewer's answer


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {INTERNAL_TOKEN_HEADER: "x" * 64},
        {AGENTS_TOKEN_HEADER: AGENTS_TOKEN},
        {INTERNAL_TOKEN_HEADER: AGENTS_TOKEN},
    ],
)
async def test_the_reviewers_answer_needs_the_internal_token(
    lot: Lot, api: Api, headers: dict[str, str]
) -> None:
    response = await get(api, REVIEW_VIEW, headers)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


async def test_without_a_configured_token_the_reviewers_routes_refuse_everyone(
    lot: Lot, upstream_client: UpstreamClient
) -> None:
    async with upstream_client(offline_transport([])) as client:
        view = await client.get(REVIEW_VIEW, headers={INTERNAL_TOKEN_HEADER: ""})
        run = await client.post(RUNS, headers={**REVIEWER, INTERNAL_TOKEN_HEADER: ""})

    assert (view.status_code, run.status_code) == (401, 401)


async def test_the_reviewer_sees_the_draft_in_full_with_the_run_and_the_worker(
    lot: Lot, api: Api
) -> None:
    report_id, ids = await lot.report(["H1"], {"H2": "no_match", "H3": "closed"})
    await lot.worker("setup_incomplete", reason="corpus_incomplete")

    response = await get(api, REVIEW_VIEW, {INTERNAL_TOKEN_HEADER: TOKEN})

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["report"] is None
    working = body["working"]
    assert working["state"] == "awaiting_review"
    assert working["report"]["id"] == report_id
    assert working["report"]["review_status"] == "draft"
    assert working["report"]["review"] is None
    [finding] = working["report"]["findings"]
    assert finding["id"] == ids["H1"]
    assert finding["section_text"] == SECTION_TEXT
    assert finding["violation"]["description"] == "Repair the broken plaster."
    assert [item["reason"] for item in working["report"]["not_analysed"]] == ["no_match", "closed"]
    assert body["run"]["status"] == "succeeded"
    assert body["run"]["progress"] == {"done": 0, "total": None}
    assert body["worker"] == {
        "online": True,
        "state": "setup_incomplete",
        "reason": "corpus_incomplete",
        "heartbeat_at": body["worker"]["heartbeat_at"],
    }
    assert SUB not in response.text


async def test_the_reviewer_sees_the_judges_advice_beside_each_finding(lot: Lot, api: Api) -> None:
    await lot.violation("H4", "open")
    report_id, ids = await lot.report(["H1", "H4"], {"H3": "closed"})
    await lot.judgement(report_id, ids["H1"], ["R3", "R4"])
    await lot.judgement(report_id, ids["H4"], [], reason="budget")

    body = (await get(api, REVIEW_VIEW, {INTERNAL_TOKEN_HEADER: TOKEN})).json()

    judged = {f["violation"]["id"]: f["judge"] for f in body["working"]["report"]["findings"]}
    assert judged["H1"] == {
        "outcome": "judged",
        "concerns": ["R3", "R4"],
        "reason": None,
        "reason_text": None,
        "model": JUDGE_MODEL,
        "judge_version": "judge-v1+abc",
    }
    assert judged["H4"]["outcome"] == "not_judged"
    assert judged["H4"]["concerns"] == []
    assert judged["H4"]["reason_text"] == "The judge ran out of time before this finding."


async def test_without_a_judge_a_findings_advice_is_null(lot: Lot, api: Api) -> None:
    await lot.report(["H1"])

    body = (await get(api, REVIEW_VIEW, {INTERNAL_TOKEN_HEADER: TOKEN})).json()

    assert body["working"]["report"]["findings"][0]["judge"] is None


async def test_the_judges_advice_never_reaches_the_public_answer(lot: Lot, api: Api) -> None:
    report_id, ids = await lot.report(["H1"])
    await lot.judgement(report_id, ids["H1"], ["R2"])
    await lot.worker()
    await approve(api, report_id, ids)

    response = await get(api, PUBLIC)

    assert [f["violation"]["id"] for f in response.json()["report"]["findings"]] == ["H1"]
    assert not set(keys(response.json())) & PRIVATE_KEYS
    assert JUDGE_MODEL not in response.text


async def test_a_worker_that_stopped_beating_is_offline(lot: Lot, api: Api) -> None:
    await lot.worker(age_seconds=120)

    body = (await get(api, REVIEW_VIEW, {INTERNAL_TOKEN_HEADER: TOKEN})).json()

    assert body["worker"]["online"] is False
    assert body["working"] is None
    assert body["run"] is None


async def test_with_no_worker_ever_the_reviewer_is_told_so(lot: Lot, api: Api) -> None:
    body = (await get(api, REVIEW_VIEW, {INTERNAL_TOKEN_HEADER: TOKEN})).json()

    assert body["worker"] == {"online": False, "state": None, "reason": None, "heartbeat_at": None}


# Asking for a report


async def test_a_reviewer_queues_a_run_signed_with_their_subject(lot: Lot, api: Api) -> None:
    response = await post(api, RUNS)

    assert response.status_code == 202, response.text
    assert response.headers["cache-control"] == "no-store"
    run = response.json()
    assert run["status"] == "queued"
    assert run["progress"] == {"done": 0, "total": None}
    requested_by = await execute(
        lot.session,
        "SELECT requested_by FROM corrective_action_runs WHERE id = :id",
        id=run["id"],
    )
    assert requested_by == "reviewer:reviewer%40example.com"


async def test_a_new_run_supersedes_the_reviewed_report(lot: Lot, api: Api) -> None:
    report_id, ids = await lot.report(["H1"], {"H2": "no_match", "H3": "closed"})
    await approve(api, report_id, ids)

    run = (await post(api, RUNS)).json()

    supersedes = await execute(
        lot.session,
        "SELECT supersedes_report_id FROM corrective_action_runs WHERE id = :id",
        id=run["id"],
    )
    assert supersedes == report_id


@pytest.mark.parametrize(
    "headers",
    [
        {INTERNAL_TOKEN_HEADER: TOKEN},
        {**REVIEWER, REVIEWER_NAME_HEADER: "%20"},
        {**REVIEWER, REVIEWER_SUB_HEADER: "a%0Ab"},
        {**REVIEWER, REVIEWER_NAME_HEADER: "%FF"},
        {**REVIEWER, REVIEWER_NAME_HEADER: "n" * 101},
        {**REVIEWER, INTERNAL_TOKEN_HEADER: AGENTS_TOKEN},
        {
            AGENTS_TOKEN_HEADER: AGENTS_TOKEN,
            REVIEWER_SUB_HEADER: "a",
            REVIEWER_NAME_HEADER: "b",
        },
    ],
)
async def test_asking_for_a_report_needs_the_token_and_a_named_reviewer(
    lot: Lot, api: Api, headers: dict[str, str]
) -> None:
    response = await post(api, RUNS, headers=headers)

    assert response.status_code == 401
    assert await execute(lot.session, "SELECT count(*) FROM corrective_action_runs") == 0


async def test_a_second_run_while_one_is_active_is_a_conflict(lot: Lot, api: Api) -> None:
    assert (await post(api, RUNS)).status_code == 202

    response = await post(api, RUNS)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"


async def test_a_full_queue_is_a_conflict(lot: Lot, api: Api) -> None:
    for number in range(5):
        other = f"10000200{number:02d}"
        await lot.fetched(other)
        await execute(
            lot.session,
            "INSERT INTO corrective_action_runs (bbl, requested_by) VALUES (:bbl, 'cli')",
            bbl=other,
        )
    await lot.session.commit()

    response = await post(api, RUNS)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"
    assert "queue is full" in response.json()["error"]["message"]


async def test_while_a_draft_awaits_review_no_new_run_is_asked_for(lot: Lot, api: Api) -> None:
    await lot.report(["H1"], {"H2": "no_match", "H3": "closed"})

    response = await post(api, RUNS)

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "draft_pending_review"


async def test_a_lot_with_nothing_open_has_nothing_to_analyse(lot: Lot, api: Api) -> None:
    await lot.violation("H1", "closed")
    await lot.violation("H2", "closed")

    response = await post(api, RUNS)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "nothing_to_analyse"


async def test_a_lot_never_fetched_cannot_have_a_report(lot: Lot, api: Api) -> None:
    response = await post(api, f"/properties/{UNFETCHED_BBL}/corrective-actions/runs")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


# Reviewing


async def test_a_review_decides_on_every_finding_once_and_signs_with_the_name(
    lot: Lot, api: Api
) -> None:
    report_id, ids = await lot.report(["H1", "H2"], {"H3": "closed"})
    body = {
        "decision": "approved",
        "comment": "  Checked against the code.  ",
        "findings": decisions(ids, ("H2",)),
    }

    response = await post(api, review_path(report_id), body)

    assert response.status_code == 201, response.text
    review = response.json()
    assert review["decision"] == "approved"
    assert review["reviewer_display_name"] == NAME
    assert review["comment"] == "Checked against the code."
    assert [(f["decision"], f["criteria"]) for f in review["findings"]] == [
        ("accepted", []),
        ("rejected", ["R2"]),
    ]
    stored = await execute(
        lot.session,
        "SELECT reviewer_sub FROM corrective_action_reviews WHERE report_id = :id",
        id=report_id,
    )
    assert stored == SUB
    working = (await get(api, REVIEW_VIEW, {INTERNAL_TOKEN_HEADER: TOKEN})).json()["working"]
    assert working["state"] == "approved"
    assert working["report"]["review_status"] == "approved"


async def test_a_second_review_is_a_conflict(lot: Lot, api: Api) -> None:
    report_id, ids = await lot.report(["H1"], {"H2": "no_match", "H3": "closed"})
    await approve(api, report_id, ids)

    response = await post(
        api, review_path(report_id), {"decision": "rejected", "findings": decisions(ids, ("H1",))}
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"


async def test_only_the_newest_report_is_reviewed(lot: Lot, api: Api) -> None:
    first, ids = await lot.report(["H1"], {"H2": "no_match", "H3": "closed"})
    await lot.report(["H1"], {"H2": "no_match", "H3": "closed"})

    response = await post(
        api, review_path(first), {"decision": "approved", "findings": decisions(ids)}
    )

    assert response.status_code == 409
    assert "newer" in response.json()["error"]["message"]


async def test_another_lots_report_is_not_found(lot: Lot, api: Api) -> None:
    report_id, ids = await lot.report(["H1"], {"H2": "no_match", "H3": "closed"})

    response = await post(
        api,
        review_path(report_id, bbl="1015590019"),
        {"decision": "approved", "findings": decisions(ids)},
    )

    assert response.status_code == 404


@pytest.mark.parametrize(
    "findings",
    [
        "missing",
        "unknown",
        "twice",
        "rejected without criteria",
        "accepted with criteria",
        "a criterion twice",
        "an unknown criterion",
    ],
)
async def test_a_review_that_is_not_one_valid_decision_per_finding_is_refused(
    lot: Lot, api: Api, findings: str
) -> None:
    report_id, ids = await lot.report(["H1", "H2"], {"H3": "closed"})
    h1, h2 = ids["H1"], ids["H2"]
    accepted = {"decision": "accepted"}
    given = {
        "missing": [{"finding_id": h1, **accepted}],
        "unknown": [{"finding_id": h1, **accepted}, {"finding_id": h2 + 100, **accepted}],
        "twice": [{"finding_id": h1, **accepted}, {"finding_id": h1, **accepted}],
        "rejected without criteria": [
            {"finding_id": h1, **accepted},
            {"finding_id": h2, "decision": "rejected"},
        ],
        "accepted with criteria": [
            {"finding_id": h1, **accepted},
            {"finding_id": h2, "decision": "accepted", "criteria": ["R1"]},
        ],
        "a criterion twice": [
            {"finding_id": h1, **accepted},
            {"finding_id": h2, "decision": "rejected", "criteria": ["R1", "R1"]},
        ],
        "an unknown criterion": [
            {"finding_id": h1, **accepted},
            {"finding_id": h2, "decision": "rejected", "criteria": ["R5"]},
        ],
    }[findings]

    response = await post(api, review_path(report_id), {"decision": "approved", "findings": given})

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_failed"
    assert await execute(lot.session, "SELECT count(*) FROM corrective_action_reviews") == 0


async def test_a_rejected_report_says_why(lot: Lot, api: Api) -> None:
    report_id, ids = await lot.report(["H1"], {"H2": "no_match", "H3": "closed"})

    silent = await post(
        api, review_path(report_id), {"decision": "rejected", "findings": decisions(ids)}
    )
    with_comment = await post(
        api,
        review_path(report_id),
        {"decision": "rejected", "comment": "Wrong lot.", "findings": decisions(ids)},
    )

    assert silent.status_code == 422
    assert with_comment.status_code == 201
    working = (await get(api, REVIEW_VIEW, {INTERNAL_TOKEN_HEADER: TOKEN})).json()["working"]
    assert working["state"] == "rejected"
    assert working["report"]["review_status"] == "draft"


async def test_a_report_with_no_findings_is_reviewed_with_none(lot: Lot, api: Api) -> None:
    report_id, _ = await lot.report([], {"H1": "no_match", "H2": "law_not_in_corpus"})

    response = await post(api, review_path(report_id), {"decision": "approved", "findings": []})

    assert response.status_code == 201
    body = (await get(api, PUBLIC)).json()
    assert body["report"]["findings"] == []
    assert body["coverage"]["approved"] == 0


async def test_reviewing_needs_a_named_reviewer(lot: Lot, api: Api) -> None:
    report_id, ids = await lot.report(["H1"], {"H2": "no_match", "H3": "closed"})

    response = await post(
        api,
        review_path(report_id),
        {"decision": "approved", "findings": decisions(ids)},
        headers={INTERNAL_TOKEN_HEADER: TOKEN},
    )

    assert response.status_code == 401


# The operator's commands


async def test_review_stats_counts_decisions_by_criterion_and_generation(
    lot: Lot, api: Api
) -> None:
    first, ids = await lot.report(["H1", "H2"], {"H3": "closed"})
    await approve(api, first, ids, "H2")
    again, again_ids = await lot.report(["H1", "H2"], {"H3": "closed"})
    body = {
        "decision": "rejected",
        "findings": [
            {"finding_id": again_ids["H1"], "decision": "rejected", "criteria": ["R1", "R3"]},
            {"finding_id": again_ids["H2"], "decision": "accepted"},
        ],
    }
    assert (await post(api, review_path(again), body)).status_code == 201
    await lot.report(["H1"], {"H2": "no_match", "H3": "closed"})  # awaiting review

    stats = await review_stats.review_stats(lot.session)

    assert stats.reports == {
        "first": {"approved": 1},
        "again": {"rejected": 1, "awaiting_review": 1},
    }
    assert stats.findings == {
        "first": {"accepted": 1, "rejected": 1},
        "again": {"accepted": 1, "rejected": 1},
    }
    assert stats.criteria == {"first": {"R2": 1}, "again": {"R1": 1, "R3": 1}}
    assert stats.lines()[1] == (
        "review-stats: again drafts: 2 reports (approved 0, rejected 1, awaiting review 1); "
        "findings accepted 1, rejected 1; rejections by criterion R1 1, R2 0, R3 1, R4 0"
    )


async def test_export_report_prints_the_public_answer_only(
    lot: Lot,
    api: Api,
    migrated_test_db: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    report_id, ids = await lot.report(["H1", "H2"], {"H3": "closed"})
    await approve(api, report_id, ids, "H2")
    monkeypatch.setattr(export_report, "get_settings", lambda: migrated_test_db)

    code = await asyncio.to_thread(export_report.main, [BBL])

    exported = json.loads(capsys.readouterr().out)
    assert code == 0
    assert exported == (await get(api, PUBLIC)).json()
    assert not set(keys(exported)) & PRIVATE_KEYS


async def test_export_report_fails_when_nothing_is_approved(
    lot: Lot,
    migrated_test_db: Settings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    await lot.report(["H1"], {"H2": "no_match", "H3": "closed"})
    monkeypatch.setattr(export_report, "get_settings", lambda: migrated_test_db)

    code = await asyncio.to_thread(export_report.main, [BBL])

    assert code == 1
    assert capsys.readouterr().out == ""
