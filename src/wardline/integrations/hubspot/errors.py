"""Typed errors for the HubSpot connector."""


class HubSpotError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        correlation_id: str | None = None,
        ambiguous: bool = False,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.correlation_id = correlation_id
        self.ambiguous = ambiguous


class HubSpotConfigError(HubSpotError):
    """No token configured, so HubSpot is never called."""


class HubSpotAuthError(HubSpotError):
    """401: token missing, invalid, expired, or revoked."""


class HubSpotPermissionError(HubSpotError):
    """403: token is valid but lacks a required scope."""


class HubSpotNotFoundError(HubSpotError):
    """404: record does not exist."""


class HubSpotValidationError(HubSpotError):
    """400/409/422: HubSpot rejected the request."""


class HubSpotRateLimitError(HubSpotError):
    def __init__(self, message: str, *, retry_after: str | None = None, **kwargs) -> None:
        super().__init__(message, **kwargs)
        self.retry_after = retry_after


class HubSpotTimeoutError(HubSpotError):
    """HubSpot did not respond before the timeout."""


class HubSpotUnavailableError(HubSpotError):
    """5xx from HubSpot, or a network failure."""


class HubSpotWritesDisabledError(HubSpotError):
    """A write was attempted while HUBSPOT_ALLOW_WRITES is false."""
