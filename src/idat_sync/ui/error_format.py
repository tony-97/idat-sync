"""Pure-Python formatter translating IDATSyncError exceptions into UI errors."""

from __future__ import annotations

from idat_sync.application.exceptions import (
    AuthenticationError,
    AuthFailureReason,
    CredentialsExpiredError,
    CredentialStoreError,
    FileSystemError,
    IDATSyncError,
    RemoteServiceError,
)
from idat_sync.ui.messages import MessageCode, UiMessage, UiText, ui_message

_AUTH_ERRORS: dict[AuthFailureReason, tuple[str, MessageCode]] = {
    "mfa": ("Verification code is required", "auth_mfa"),
    "timeout": ("Sign-in timed out — try again", "auth_timeout"),
    "sharepoint": ("SharePoint sign-in failed — try again", "auth_sharepoint"),
    "credentials": (
        "Sign-in failed — check your username and password",
        "auth_credentials",
    ),
}


_FS_READ_ERROR_PAIR: tuple[str, UiMessage] = (
    "Could not access local folder",
    ui_message("fs_read_error"),
)
FS_READ_ERROR_TEXT = UiText(*_FS_READ_ERROR_PAIR)


def _classify_remote_error(exc: RemoteServiceError) -> tuple[str, UiMessage]:
    if exc.status_code is not None:
        summary = f"{exc.service or 'Server'} error (HTTP {exc.status_code})"
        params: dict[str, str | int] = {"status_code": exc.status_code}
        if exc.service:
            params["service"] = exc.service
        return summary, ui_message("remote_http_error", params=params)
    params = {"service": exc.service} if exc.service else {}
    if exc.is_network:
        summary = f"{exc.service or 'Network'} connection error"
        return summary, ui_message("remote_network_error", params=params)
    summary = f"{exc.service} error" if exc.service else "Remote service error"
    return summary, ui_message("remote_service_error", params=params)


def _format_error(exc: IDATSyncError) -> tuple[str, UiMessage]:
    if isinstance(exc, AuthenticationError):
        summary, code = _AUTH_ERRORS.get(exc.reason, _AUTH_ERRORS["credentials"])
        result = (summary, ui_message(code))
    elif isinstance(exc, CredentialsExpiredError):
        summary = (
            f"{exc.service} credentials expired — sign in again"
            if exc.service
            else "Credentials expired — sign in again"
        )
        params: dict[str, str | int] = {"service": exc.service} if exc.service else {}
        result = (summary, ui_message("credentials_expired", params=params))
    elif isinstance(exc, CredentialStoreError):
        result = (
            "Could not update stored credentials",
            ui_message("credential_store_error"),
        )
    elif isinstance(exc, FileSystemError):
        result = (
            ("Could not save file to disk", ui_message("fs_write_error"))
            if exc.operation == "write"
            else _FS_READ_ERROR_PAIR
        )
    elif isinstance(exc, RemoteServiceError):
        result = _classify_remote_error(exc)
    else:
        result = ("Unexpected sync error", ui_message("unexpected_sync_error"))
    return result


def format_ui_error_pair(exc: IDATSyncError) -> UiText:
    """Return ``UiText(english_summary, structured_message)`` for ``exc``."""
    return UiText(*_format_error(exc))


def format_ui_error(exc: IDATSyncError) -> str:
    """Return a concise, user-friendly English summary for ``exc``."""
    return _format_error(exc)[0]


def format_ui_error_message(exc: IDATSyncError) -> UiMessage:
    """Return a structured ``UiMessage`` payload for ``exc``."""
    return _format_error(exc)[1]


def format_unexpected_error(exc: BaseException) -> str:
    """Return a concise ``Type: message`` summary for an unexpected exception."""
    leaf: BaseException = exc
    while nested := getattr(leaf, "exceptions", ()):
        leaf = nested[0]
    return f"{type(leaf).__name__}: {leaf}" if str(leaf) else type(leaf).__name__


__all__ = [
    "FS_READ_ERROR_TEXT",
    "MessageCode",
    "UiMessage",
    "UiText",
    "format_ui_error",
    "format_ui_error_message",
    "format_ui_error_pair",
    "format_unexpected_error",
    "ui_message",
]
