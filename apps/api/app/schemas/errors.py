from enum import StrEnum

from pydantic import BaseModel, Field


class ErrorCode(StrEnum):
    """Machine-readable error code. HTTP status: db_unavailable 503, upstream_unavailable 502,
    not_found 404, data_not_loaded 503, validation_failed 422, unauthorized 401, conflict
    409, draft_pending_review 409, nothing_to_analyse 422, internal 500."""

    DB_UNAVAILABLE = "db_unavailable"
    UPSTREAM_UNAVAILABLE = "upstream_unavailable"
    NOT_FOUND = "not_found"
    DATA_NOT_LOADED = "data_not_loaded"
    VALIDATION_FAILED = "validation_failed"
    UNAUTHORIZED = "unauthorized"
    CONFLICT = "conflict"
    DRAFT_PENDING_REVIEW = "draft_pending_review"
    NOTHING_TO_ANALYSE = "nothing_to_analyse"
    INTERNAL = "internal"


class ErrorDetail(BaseModel):
    code: ErrorCode = Field(description="Machine-readable error code.", examples=["not_found"])
    message: str = Field(
        description="Human-readable explanation, for logs and developers, not for display.",
        examples=["No property found for BBL 1015590018"],
    )


class ErrorResponse(BaseModel):
    error: ErrorDetail = Field(description="What went wrong.")
