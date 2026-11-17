"""Standardized error handling for API endpoints."""

from __future__ import annotations

import logging
from typing import Any
from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse

log = logging.getLogger("quizforge.errors")


class APIError(Exception):
    """Base exception for API errors with structured response."""
    
    def __init__(
        self,
        message: str,
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
        code: str = "internal_error",
        details: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.details = details or {}


class ValidationError(APIError):
    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message, status.HTTP_400_BAD_REQUEST, "validation_error", details)


class AuthenticationError(APIError):
    def __init__(self, message: str = "Authentication required"):
        super().__init__(message, status.HTTP_401_UNAUTHORIZED, "authentication_required")


class AuthorizationError(APIError):
    def __init__(self, message: str = "Insufficient permissions"):
        super().__init__(message, status.HTTP_403_FORBIDDEN, "authorization_failed")


class NotFoundError(APIError):
    def __init__(self, message: str = "Resource not found"):
        super().__init__(message, status.HTTP_404_NOT_FOUND, "not_found")


class RateLimitError(APIError):
    def __init__(self, message: str = "Too many requests", retry_after: int = 60):
        super().__init__(
            message, 
            status.HTTP_429_TOO_MANY_REQUESTS, 
            "rate_limited",
            {"retry_after": retry_after}
        )


class ServiceUnavailableError(APIError):
    def __init__(self, message: str = "Service temporarily unavailable"):
        super().__init__(message, status.HTTP_503_SERVICE_UNAVAILABLE, "service_unavailable")


def handle_api_error(request: Request, exc: APIError) -> JSONResponse:
    """Convert APIError to JSONResponse."""
    log.warning(
        "API error: %s (code=%s, status=%d, path=%s)",
        exc.message,
        exc.code,
        exc.status_code,
        request.url.path,
    )
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "message": exc.message,
                "code": exc.code,
                **exc.details,
            }
        },
    )


def handle_generic_exception(request: Request, exc: Exception) -> JSONResponse:
    """Handle unexpected exceptions."""
    log.exception("Unhandled exception on %s", request.url.path)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "error": {
                "message": "An unexpected error occurred",
                "code": "internal_error",
            }
        },
    )


def raise_validation_error(message: str, details: dict[str, Any] | None = None) -> None:
    """Helper to raise validation error."""
    raise ValidationError(message, details)


def raise_not_found(message: str = "Resource not found") -> None:
    """Helper to raise not found error."""
    raise NotFoundError(message)


def raise_unauthorized(message: str = "Authentication required") -> None:
    """Helper to raise unauthorized error."""
    raise AuthenticationError(message)


def raise_forbidden(message: str = "Insufficient permissions") -> None:
    """Helper to raise forbidden error."""
    raise AuthorizationError(message)