"""Corrective-action reports for a lot (Track 6, D9 and D14).

Authorisation, route by route:

- ``GET /properties/{bbl}/corrective-actions`` is public, as the property profile is:
  only what a reviewer approved, and nothing about reviewers, runs or the worker.
- The reviewer's routes take the BFF's ``X-Internal-Token``, which the BFF sends only for
  a signed-in reviewer; asking for a report and reviewing one also take the reviewer's
  identity headers, trusted only with that token. The agents' token opens none of them.

The reviewer's answers are never cached (``Cache-Control: no-store``).
"""

from typing import Annotated

from fastapi import APIRouter, Path, Response, status

from app.deps import SessionDep
from app.schemas.corrective_actions import (
    CorrectiveActionsPublic,
    CorrectiveActionsReviewer,
    Review,
    ReviewRequest,
    RunInfo,
)
from app.schemas.errors import ErrorResponse
from app.schemas.property import Bbl
from app.security import InternalCallerDep, ReviewerDep
from app.services.corrective_actions import get_public, get_reviewer, request_run, review_report

router = APIRouter(tags=["corrective-actions"])

BblPath = Annotated[Bbl, Path(description="10-digit BBL, e.g. 1008370012")]
NO_STORE = "no-store"

_UNAUTHORIZED = {
    "model": ErrorResponse,
    "description": "No valid X-Internal-Token, or none is configured (code unauthorized)",
}
_REVIEWER_UNAUTHORIZED = {
    "model": ErrorResponse,
    "description": "No valid X-Internal-Token, none is configured, or the reviewer's "
    "identity headers are missing (code unauthorized)",
}
_MALFORMED = {"model": ErrorResponse, "description": "Malformed BBL or body"}
_DB = {"model": ErrorResponse, "description": "Database unavailable"}


@router.get(
    "/properties/{bbl}/corrective-actions",
    response_model=CorrectiveActionsPublic,
    responses={422: _MALFORMED, 503: _DB},
    summary="The lot's approved corrective-action report, for anyone",
    description="The newest report a reviewer approved, with its accepted findings only; "
    "what it covers, how it was made, and whether it is still current. A newer draft "
    "changes nothing here until it is approved. Public: no reviewer, run or worker data.",
)
async def read_corrective_actions(bbl: BblPath, session: SessionDep) -> CorrectiveActionsPublic:
    return await get_public(session, bbl)


@router.get(
    "/properties/{bbl}/corrective-actions/review",
    response_model=CorrectiveActionsReviewer,
    responses={401: _UNAUTHORIZED, 422: _MALFORMED, 503: _DB},
    summary="The lot's corrective actions, for a reviewer",
    description="The public answer, and the newest report in any state with every "
    "finding and the text of each cited section, the newest run and the worker's state. "
    "BFF only (X-Internal-Token), for a signed-in reviewer.",
)
async def read_corrective_actions_for_review(
    _: InternalCallerDep, bbl: BblPath, session: SessionDep, response: Response
) -> CorrectiveActionsReviewer:
    response.headers["Cache-Control"] = NO_STORE
    return await get_reviewer(session, bbl)


@router.post(
    "/properties/{bbl}/corrective-actions/runs",
    response_model=RunInfo,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        401: _REVIEWER_UNAUTHORIZED,
        404: {"model": ErrorResponse, "description": "No violations were ever fetched"},
        409: {
            "model": ErrorResponse,
            "description": "A run is queued or running for the lot, or the queue is full "
            "(code conflict); the newest report awaits review (code draft_pending_review)",
        },
        422: {
            "model": ErrorResponse,
            "description": "No open violation is cached (code nothing_to_analyse), or a "
            "malformed BBL",
        },
        503: _DB,
    },
    summary="Ask for a new draft report on the lot",
    description="Queues a run, which the agents' worker takes. BFF only, for a signed-in "
    "reviewer, who is recorded as the requester.",
)
async def create_run(
    reviewer: ReviewerDep, bbl: BblPath, session: SessionDep, response: Response
) -> RunInfo:
    response.headers["Cache-Control"] = NO_STORE
    return await request_run(session, bbl, reviewer)


@router.post(
    "/properties/{bbl}/corrective-actions/reports/{report_id}/review",
    response_model=Review,
    status_code=status.HTTP_201_CREATED,
    responses={
        401: _REVIEWER_UNAUTHORIZED,
        404: {"model": ErrorResponse, "description": "No such report for the lot"},
        409: {
            "model": ErrorResponse,
            "description": "Reviewed already, or a newer report exists (code conflict)",
        },
        422: {
            "model": ErrorResponse,
            "description": "Not one decision per finding, a rejection without criteria, "
            "or a malformed request",
        },
        503: _DB,
    },
    summary="Approve or reject the newest report, deciding on every finding",
    description="One review per report, written at once and never changed. A rejected "
    "finding names the rubric criteria it fails (R1 to R4). The reviewer cannot edit the "
    "text: reject it and ask for a new draft. BFF only, for a signed-in reviewer, whose "
    "display name signs the review.",
)
async def create_review(
    reviewer: ReviewerDep,
    bbl: BblPath,
    report_id: Annotated[int, Path(ge=1, description="The report's ID")],
    body: ReviewRequest,
    session: SessionDep,
    response: Response,
) -> Review:
    response.headers["Cache-Control"] = NO_STORE
    return await review_report(session, bbl, report_id, reviewer, body)
