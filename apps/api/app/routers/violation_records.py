from typing import Annotated

from fastapi import APIRouter, Path

from app.deps import SessionDep
from app.schemas.errors import ErrorResponse
from app.schemas.property import Bbl
from app.schemas.violation_records import ViolationRecords
from app.security import AgentsCallerDep
from app.services.violation_records import get_violation_records

router = APIRouter(tags=["agents"])


@router.get(
    "/properties/{bbl}/violation-records",
    response_model=ViolationRecords,
    responses={
        401: {
            "model": ErrorResponse,
            "description": "No valid X-Agents-Token (code unauthorized), or none is configured",
        },
        404: {"model": ErrorResponse, "description": "No violation source was ever fetched"},
        422: {"model": ErrorResponse, "description": "Malformed BBL"},
        503: {"model": ErrorResponse, "description": "Database unavailable"},
    },
    summary="A lot's cached violation records, for the Track 6 agents",
    description="Reads only what the API has cached for the lot, in one consistent "
    "snapshot, and never calls a source, so it answers offline. Each source says how old "
    "its records are and whether they are stale. Only the agents' token opens it.",
)
async def read_violation_records(
    _: AgentsCallerDep,
    bbl: Annotated[Bbl, Path(description="10-digit BBL, e.g. 1015590019")],
    session: SessionDep,
) -> ViolationRecords:
    return await get_violation_records(session, bbl)
