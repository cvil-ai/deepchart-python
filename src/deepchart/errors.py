"""Typed exception hierarchy for the DeepChart Python SDK."""
from __future__ import annotations


class DeepChartError(Exception):
    """Base error raised by DeepChart API calls."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "deepchart_error",
        status_code: int | None = None,
        billed_images: int = 0,
    ):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.billed_images = billed_images


class AuthenticationError(DeepChartError):
    """Raised on HTTP 401 (invalid or revoked API key)."""


class InputError(DeepChartError):
    """Raised on HTTP 400/413/415 (invalid image, unsupported format, or blocked URL)."""


class RateLimitError(DeepChartError):
    """Raised on HTTP 429 when keyless or free-tier quota is reached."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "rate_limit_exceeded",
        retry_after_seconds: int | None = None,
        signup_url: str | None = None,
        auth_md_url: str | None = None,
    ):
        super().__init__(message, code=code, status_code=429, billed_images=0)
        self.retry_after_seconds = retry_after_seconds
        self.signup_url = signup_url
        self.auth_md_url = auth_md_url


class ChartNotFoundError(DeepChartError):
    """Raised when raise_on_no_chart=True and no chart was detected (always billed_images=0)."""

    def __init__(self, message: str = "No extractable chart was detected in this image."):
        super().__init__(message, code="no_chart_detected", status_code=200, billed_images=0)
