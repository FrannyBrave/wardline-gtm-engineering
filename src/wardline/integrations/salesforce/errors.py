"""Typed errors for the Salesforce connector."""


RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class SalesforceError(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        ambiguous: bool = False,
        retryable: bool | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.ambiguous = ambiguous
        if retryable is None:
            retryable = status_code is None or status_code in RETRYABLE_STATUS_CODES
        self.retryable = retryable


class SalesforceConfigError(SalesforceError):
    """Credentials are missing, so Salesforce is never called."""

    def __init__(self, message: str, *, status_code: int | None = None, ambiguous: bool = False) -> None:
        super().__init__(message, status_code=status_code, ambiguous=ambiguous, retryable=False)


class SalesforceAuthError(SalesforceError):
    """Login failed."""

    def __init__(self, message: str, *, status_code: int | None = None, ambiguous: bool = False) -> None:
        super().__init__(message, status_code=status_code, ambiguous=ambiguous, retryable=False)


class SalesforceWritesDisabledError(SalesforceError):
    """A write was attempted while SALESFORCE_ALLOW_WRITES is false."""

    def __init__(self, message: str, *, status_code: int | None = None, ambiguous: bool = False) -> None:
        super().__init__(message, status_code=status_code, ambiguous=ambiguous, retryable=False)


class SalesforceNotFoundError(SalesforceError):
    """Record does not exist."""

    def __init__(self, message: str, *, status_code: int | None = None, ambiguous: bool = False) -> None:
        super().__init__(message, status_code=status_code, ambiguous=ambiguous, retryable=False)
