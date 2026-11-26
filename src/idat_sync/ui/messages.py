"""Structured UI message primitives shared across UI controllers."""

from __future__ import annotations

from typing import Literal, NamedTuple, TypedDict

MessageCode = Literal[
    "auth_mfa",
    "auth_timeout",
    "auth_sharepoint",
    "auth_credentials",
    "credentials_expired",
    "credential_store_error",
    "fs_write_error",
    "fs_read_error",
    "remote_http_error",
    "remote_network_error",
    "remote_service_error",
    "unexpected_sync_error",
    "loading_courses",
    "loaded_courses",
    "credentials_expired_status",
    "fetching_course",
    "downloading_file",
    "starting_sync",
    "sync_completed_with_errors",
    "sync_done",
    "sync_cancelled",
    "open_file_error",
    "files_failed",
    "with_log_hint",
    "sync_error",
]


class _UiMessageRequired(TypedDict):
    code: MessageCode


class UiMessage(_UiMessageRequired, total=False):
    """Structured UI message payload translated by the frontend."""

    params: dict[str, str | int]
    cause: UiMessage


class UiText(NamedTuple):
    """Paired English fallback text and optional structured UiMessage."""

    text: str = ""
    msg: UiMessage | None = None


def ui_message(
    code: MessageCode,
    *,
    params: dict[str, str | int] | None = None,
    cause: UiMessage | None = None,
) -> UiMessage:
    """Build a compact structured UI message payload."""
    msg: UiMessage = {"code": code}
    if params:
        msg["params"] = params
    if cause is not None:
        msg["cause"] = cause
    return msg


__all__ = [
    "MessageCode",
    "UiMessage",
    "UiText",
    "ui_message",
]
