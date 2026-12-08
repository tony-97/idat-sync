"""Shared test helpers for constructing UI components with fake seams."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import AsyncMock, MagicMock

from idat_sync.application.auth_service import AuthService
from idat_sync.infrastructure.credential_store import JsonCredentialStore
from idat_sync.ui.app import AppOptions, MainApp

if TYPE_CHECKING:
    from idat_sync.config import SyncConfig
    from idat_sync.ui.platform import PlatformHost


def make_test_main_app(
    config: SyncConfig,
    *,
    auth: AuthService | None = None,
    window: object | None = None,
    platform: PlatformHost | None = None,
) -> MainApp:
    """Construct a :class:`MainApp` wired with in-memory fakes for tests."""
    resolved_auth = auth or AuthService(
        moodle_auth=MagicMock(),
        sharepoint_auth=MagicMock(),
        credential_store=JsonCredentialStore(credentials_file=config.session_file),
    )
    return MainApp(
        auth=resolved_auth,
        sync_service_factory=AsyncMock(),
        options=AppOptions(
            preferences_file=config.preferences_file,
            log_file_name=config.log_file.name,
        ),
        window=window,
        platform=platform,
    )
