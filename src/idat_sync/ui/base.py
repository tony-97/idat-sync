"""Base pure-Python UI component controller with async task lifecycle support."""

from __future__ import annotations

import asyncio
import contextlib
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable
    from pathlib import Path


class SyncHost(Protocol):
    """Host contract required by :class:`SyncFrame`."""

    @property
    def loop(self) -> asyncio.AbstractEventLoop | None:
        """Event loop used to schedule background scans, if any."""

    @property
    def download_recordings(self) -> bool:
        """Whether synchronization includes recording downloads."""

    def push_state(self) -> None:
        """Push the current serialized UI state to any attached WebView."""

    def push_progress(self, payload: dict[str, Any]) -> None:
        """Push a targeted per-file progress payload to any attached WebView."""

    def pick_folder(self) -> str:
        """Open a folder picker or return the platform default directory."""

    def set_sync_folder(self, path: str) -> None:
        """Persist the selected local sync directory."""

    def open_path(self, path: Path) -> None:
        """Open ``path`` in the native OS default application."""

    def check_sync_folder(self, path: Path) -> bool:
        """Return whether ``path`` is an accessible sync directory."""

    def switch_to_login(self) -> None:
        """Transition the UI back to the login view."""


class AppFrame:
    """Base component controller tracking a single active async task."""

    def __init__(self, app: Any = None) -> None:  # noqa: ANN401
        """Initialize the frame with an optional host and no active async task."""
        self.app: Any = app
        self._active_task: asyncio.Task[Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize frame state for the frontend."""
        return {}

    def _notify(self) -> None:
        if self.app is not None:
            self.app.push_state()

    @contextlib.asynccontextmanager
    async def _busy(self, set_flag: Callable[[bool], None]) -> AsyncIterator[None]:
        """Mark the frame busy for the current task and reset safely on exit."""
        self._active_task = asyncio.current_task()
        set_flag(True)
        try:
            yield
        finally:
            self._active_task = None
            set_flag(False)

    async def aclose(self) -> None:
        """Cancel and await any active async task owned by this frame."""
        task, self._active_task = self._active_task, None
        current = asyncio.current_task()
        if task is not None and task is not current and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
