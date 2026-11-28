"""Application exceptions and unified error handling."""

from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    """Base application error with a client-safe code and HTTP status."""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 500,
        details: dict[str, Any] | None = None,
    ):
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}
        super().__init__(message)


class NotFoundError(AppError):
    def __init__(self, message: str = "Resource not found", details=None):
        super().__init__(
            code="NOT_FOUND", message=message, status_code=404, details=details or {}
        )


class ValidationError(AppError):
    def __init__(self, message: str = "Validation error", details=None):
        super().__init__(
            code="VALIDATION_ERROR", message=message, status_code=400, details=details or {}
        )


class IntegrationError(AppError):
    def __init__(self, message: str = "External service unavailable", details=None):
        super().__init__(
            code="INTEGRATION_ERROR",
            message=message,
            status_code=502,
            details=details or {},
        )


class IntegrationTimeoutError(IntegrationError):
    def __init__(self, message: str = "External service timeout", details=None):
        super().__init__(
            message=message,
            status_code=504,
            details=details or {},
        )


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    """Render an AppError as a unified JSON error response."""
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "details": exc.details,
            }
        },
    )
