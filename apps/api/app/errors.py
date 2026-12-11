import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.schemas.errors import ErrorCode, ErrorDetail, ErrorResponse

logger = logging.getLogger(__name__)

_STATUS_BY_CODE: dict[ErrorCode, int] = {
    ErrorCode.DB_UNAVAILABLE: 503,
    ErrorCode.UPSTREAM_UNAVAILABLE: 502,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.DATA_NOT_LOADED: 503,
    ErrorCode.VALIDATION_FAILED: 422,
    ErrorCode.UNAUTHORIZED: 401,
    ErrorCode.CONFLICT: 409,
    ErrorCode.DRAFT_PENDING_REVIEW: 409,
    ErrorCode.NOTHING_TO_ANALYSE: 422,
    ErrorCode.INTERNAL: 500,
}


class AppError(Exception):
    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def status_for(code: ErrorCode) -> int:
    return _STATUS_BY_CODE[code]


async def _handle_app_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)  # noqa: S101
    status = status_for(exc.code)
    log = logger.error if status >= 500 else logger.info
    log("app_error", extra={"code": exc.code.value, "status": status})
    body = ErrorResponse(error=ErrorDetail(code=exc.code, message=exc.message))
    return JSONResponse(status_code=status, content=body.model_dump(mode="json"))


async def _handle_validation_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101
    logger.info("validation_failed", extra={"code": ErrorCode.VALIDATION_FAILED.value})
    fields = ", ".join(sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()}))
    body = ErrorResponse(
        error=ErrorDetail(code=ErrorCode.VALIDATION_FAILED, message=f"Invalid request: {fields}")
    )
    return JSONResponse(status_code=422, content=body.model_dump(mode="json"))


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _handle_app_error)
    app.add_exception_handler(RequestValidationError, _handle_validation_error)
