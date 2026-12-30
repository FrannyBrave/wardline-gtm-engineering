"""Typed errors for the Salesforce connector."""


class SalesforceError(Exception):
    def __init__(self, message: str, *, status_code: int | None = None, ambiguous: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.ambiguous = ambiguous


class SalesforceConfigError(SalesforceError):
    """Credentials are missing, so Salesforce is never called."""


class SalesforceAuthError(SalesforceError):
    """Login failed."""


class SalesforceWritesDisabledError(SalesforceError):
    """A write was attempted while SALESFORCE_ALLOW_WRITES is false."""


class SalesforceNotFoundError(SalesforceError):
    """Record does not exist."""
