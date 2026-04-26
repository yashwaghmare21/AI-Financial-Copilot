"""
core/exceptions.py — Custom exception classes and FastAPI error handlers.

Register all handlers by calling  register_exception_handlers(app)  in main.py.
"""
from __future__ import annotations
from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from sqlalchemy.exc import IntegrityError, OperationalError
from core.logging import get_logger

log = get_logger(__name__)


# ── Custom domain exceptions ──────────────────────────────────────────────────

class AppError(Exception):
    """Base class for all application errors."""
    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    error_code: str = "INTERNAL_ERROR"

    def __init__(self, message: str, detail: str | None = None):
        self.message = message
        self.detail = detail
        super().__init__(message)


class NotFoundError(AppError):
    status_code = status.HTTP_404_NOT_FOUND
    error_code = "NOT_FOUND"


class AuthError(AppError):
    status_code = status.HTTP_401_UNAUTHORIZED
    error_code = "UNAUTHORIZED"


class ForbiddenError(AppError):
    status_code = status.HTTP_403_FORBIDDEN
    error_code = "FORBIDDEN"


class ConflictError(AppError):
    status_code = status.HTTP_409_CONFLICT
    error_code = "CONFLICT"


class ValidationError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    error_code = "VALIDATION_ERROR"


class ServiceUnavailableError(AppError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    error_code = "SERVICE_UNAVAILABLE"


# ── Error response builder ────────────────────────────────────────────────────

def _error_response(
    status_code: int,
    error_code: str,
    message: str,
    detail: str | None = None,
) -> JSONResponse:
    body = {"error": error_code, "message": message}
    if detail:
        body["detail"] = detail
    return JSONResponse(status_code=status_code, content=body)


# ── Handlers ──────────────────────────────────────────────────────────────────

async def _app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    log.warning("app_error", path=str(request.url), error=exc.error_code, message=exc.message)
    return _error_response(exc.status_code, exc.error_code, exc.message, exc.detail)


async def _validation_error_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    errors = [
        {"field": " → ".join(str(loc) for loc in e["loc"]), "message": e["msg"]}
        for e in exc.errors()
    ]
    log.info("validation_error", path=str(request.url), errors=errors)
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"error": "VALIDATION_ERROR", "message": "Request validation failed", "errors": errors},
    )


async def _integrity_error_handler(request: Request, exc: IntegrityError) -> JSONResponse:
    log.warning("db_integrity_error", path=str(request.url), exc=str(exc.orig))
    return _error_response(
        status.HTTP_409_CONFLICT,
        "CONFLICT",
        "A record with this data already exists.",
    )


async def _db_operational_error_handler(
    request: Request, exc: OperationalError
) -> JSONResponse:
    log.error("db_operational_error", path=str(request.url), exc=str(exc))
    return _error_response(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "DATABASE_UNAVAILABLE",
        "Database is temporarily unavailable. Please retry.",
    )


async def _unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    log.exception("unhandled_error", path=str(request.url), exc=str(exc))
    return _error_response(
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        "INTERNAL_ERROR",
        "An unexpected error occurred.",
    )


# ── Registration helper ───────────────────────────────────────────────────────

def register_exception_handlers(app: FastAPI) -> None:
    """Attach all exception handlers to the FastAPI instance."""
    app.add_exception_handler(AppError, _app_error_handler)                        # type: ignore
    app.add_exception_handler(RequestValidationError, _validation_error_handler)   # type: ignore
    app.add_exception_handler(IntegrityError, _integrity_error_handler)            # type: ignore
    app.add_exception_handler(OperationalError, _db_operational_error_handler)     # type: ignore
    app.add_exception_handler(Exception, _unhandled_error_handler)                 # type: ignore
