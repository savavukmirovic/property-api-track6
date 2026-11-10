from enum import StrEnum

from pydantic import BaseModel


class ErrorCode(StrEnum):
    DB_UNAVAILABLE = "db_unavailable"
    UPSTREAM_UNAVAILABLE = "upstream_unavailable"
    NOT_FOUND = "not_found"
    DATA_NOT_LOADED = "data_not_loaded"
    VALIDATION_FAILED = "validation_failed"
    INTERNAL = "internal"


class ErrorDetail(BaseModel):
    code: ErrorCode
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail
