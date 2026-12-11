"""Errors for the approval broker. Every one maps to a fail-closed outcome."""


class ApprovalError(Exception):
    """Base class."""


class ProtocolError(ApprovalError):
    """Malformed frame, body, request or reply (strict parsing failed)."""


class BusyError(ApprovalError):
    """Pending-challenge cap reached ('ERR busy')."""


class StoreError(ApprovalError):
    """Illegal state transition or unknown challenge."""


class UnavailableError(ApprovalError):
    """Broker not available on this platform or transport failure."""


class AuthenticationError(ApprovalError):
    """Operator authentication (FIDO2 + password via the OS) failed."""


class MalformedApproval(ApprovalError):
    """Reply shape could not be classified; the caller must treat as BLOCKED."""
