"""Unified integration errors for external services."""

from app.core.exceptions import AppError


class IntegrationError(AppError):
    """Base error for external service failures."""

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


class IntegrationUnavailableError(IntegrationError):
    def __init__(self, message: str = "External service temporarily unavailable", details=None):
        super().__init__(
            message=message,
            status_code=503,
            details=details or {},
        )


class IntegrationInvalidResponseError(IntegrationError):
    def __init__(self, message: str = "External service returned invalid response", details=None):
        super().__init__(
            message=message,
            status_code=502,
            details=details or {},
        )
