"""JavaScript API bridge marshaling pywebview calls onto MainApp's asyncio loop."""

from __future__ import annotations

import concurrent.futures
import contextlib
from typing import TYPE_CHECKING, Any

from idat_sync.ui.base import AppFrame
from idat_sync.ui.login_frame import LoginFrame
from idat_sync.ui.sync_frame import SyncFrame

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine

    from idat_sync.ui.app import MainApp


class JsApi:
    """JavaScript bridge exposing MainApp and active frame actions to pywebview."""

    def __init__(self, app: MainApp, *, sync_timeout: float = 5.0) -> None:
        """Bind the bridge to ``app`` with a synchronous call timeout."""
        self._app = app
        self._sync_timeout = sync_timeout

    def _call_on_loop(self, func: Callable[..., Any], *args: Any) -> None:  # noqa: ANN401
        if self._app.is_closing:
            return
        if self._app.loop.is_running():
            with contextlib.suppress(RuntimeError):
                self._app.loop.call_soon_threadsafe(func, *args)
        elif not self._app.loop.is_closed():
            func(*args)

    def _call_sync_on_loop[T](
        self,
        func: Callable[..., T],
        *args: Any,  # noqa: ANN401
        default: T,
    ) -> T:
        if self._app.is_closing:
            return default
        if not self._app.loop.is_running():
            return default if self._app.loop.is_closed() else func(*args)
        future: concurrent.futures.Future[T] = concurrent.futures.Future()

        def _run() -> None:
            if future.set_running_or_notify_cancel():
                if self._app.is_closing:
                    future.set_result(default)
                    return
                try:
                    future.set_result(func(*args))
                except Exception as exc:
                    future.set_exception(exc)

        try:
            self._app.loop.call_soon_threadsafe(_run)
            return future.result(timeout=self._sync_timeout)
        except (
            TimeoutError,
            concurrent.futures.CancelledError,
            RuntimeError,
        ):
            future.cancel()
            return default

    def _dispatch_frame[F: AppFrame](
        self,
        frame_type: type[F],
        action: Callable[[F], Any],
    ) -> None:
        def _run() -> None:
            if self._app.is_closing:
                return
            frame = self._app.active_frame
            if isinstance(frame, frame_type):
                action(frame)

        self._call_on_loop(_run)

    def _dispatch_frame_async[F: AppFrame](
        self,
        frame_type: type[F],
        action: Callable[[F], Coroutine[Any, Any, Any]],
    ) -> None:
        def _run() -> None:
            if self._app.is_closing or not self._app.loop.is_running():
                return
            frame = self._app.active_frame
            if not isinstance(frame, frame_type):
                return
            coro = action(frame)
            try:
                self._app.loop.create_task(coro)
            except RuntimeError:
                coro.close()

        self._call_on_loop(_run)

    def get_state(self) -> dict[str, Any]:
        """Return the current serialized UI state snapshot."""
        return self._call_sync_on_loop(self._app.get_state, default={})

    def set_locale(self, locale: str) -> None:
        """Persist and apply a supported UI locale ('en' or 'es')."""
        self._call_on_loop(self._app.set_locale, locale)

    def set_theme(self, theme: str) -> None:
        """Persist and apply a supported UI theme ('light' or 'dark')."""
        self._call_on_loop(self._app.set_theme, theme)

    def set_download_recordings(self, enabled: bool) -> None:  # noqa: FBT001
        """Persist and apply whether Sync downloads RecordingContent items."""
        self._call_on_loop(self._app.set_download_recordings, enabled)

    def login(self, username: str, password: str) -> None:
        """Start an async login attempt on the active LoginFrame."""
        self._dispatch_frame_async(
            LoginFrame, lambda frame: frame.do_login(username, password)
        )

    def submit_mfa(self, code: str) -> None:
        """Resolve an open MFA prompt with the submitted code."""
        self._dispatch_frame(LoginFrame, lambda frame: frame.submit_mfa(code))

    def cancel_mfa(self) -> None:
        """Cancel an open MFA prompt."""
        self._dispatch_frame(LoginFrame, lambda frame: frame.cancel_mfa())

    def browse_folder(self) -> str:
        """Open a folder picker off-loop and apply the selection on app.loop."""

        def _snapshot() -> tuple[SyncFrame, bool, str] | None:
            frame = self._app.active_frame
            if not isinstance(frame, SyncFrame):
                return None
            return frame, frame.has_active_tasks, frame.folder_path

        snap = self._call_sync_on_loop(_snapshot, default=None)
        if snap is None:
            return ""
        frame, has_active_tasks, folder_path = snap
        if has_active_tasks:
            return folder_path
        chosen = self._app.pick_folder()

        def _apply() -> str:
            if self._app.is_closing or self._app.active_frame is not frame:
                return ""
            if chosen and not frame.has_active_tasks:
                frame.set_folder_path(chosen)
                return chosen
            return frame.folder_path

        return self._call_sync_on_loop(_apply, default="")

    def select_in_progress(self) -> None:
        """Select only in-progress courses on SyncFrame."""
        self._dispatch_frame(SyncFrame, lambda frame: frame.select_in_progress())

    def clear_selection(self) -> None:
        """Clear all selected courses on SyncFrame."""
        self._dispatch_frame(SyncFrame, lambda frame: frame.clear_selection())

    def toggle_course(self, course_id: int | str) -> None:
        """Toggle selection for ``course_id`` on SyncFrame."""
        cid = int(course_id)
        self._dispatch_frame(SyncFrame, lambda frame: frame.toggle_course(cid))

    def toggle_term(self, term: str) -> None:
        """Tri-state toggle all courses in ``term`` on SyncFrame."""
        self._dispatch_frame(SyncFrame, lambda frame: frame.toggle_term(term))

    def logout(self) -> None:
        """Close SyncFrame resources and return to LoginFrame."""
        self._dispatch_frame_async(SyncFrame, lambda frame: frame.do_logout())

    def sync(self) -> None:
        """Start course synchronization on SyncFrame."""
        self._dispatch_frame_async(SyncFrame, lambda frame: frame.do_sync())

    def sync_course(self, course_id: int | str) -> None:
        """Start single-course synchronization on SyncFrame."""
        cid = int(course_id)
        self._dispatch_frame_async(SyncFrame, lambda frame: frame.sync_course(cid))

    def refresh_course(self, course_id: int | str) -> None:
        """Start fetch-only refresh for a single course on SyncFrame."""
        cid = int(course_id)
        self._dispatch_frame_async(SyncFrame, lambda frame: frame.refresh_course(cid))

    def download_item(self, file_id: str) -> None:
        """Start downloading a single file on SyncFrame."""
        fid = str(file_id)
        self._dispatch_frame_async(SyncFrame, lambda frame: frame.download_item(fid))

    def cancel_sync(self) -> None:
        """Cancel the active synchronization task on SyncFrame."""
        self._dispatch_frame(SyncFrame, lambda frame: frame.cancel_sync())

    def retry_load(self) -> None:
        """Retry startup course loading on SyncFrame."""
        self._dispatch_frame_async(SyncFrame, lambda frame: frame.retry_load())

    def open_file(self, file_id: str) -> None:
        """Open a downloaded file in the native OS default application."""
        self._dispatch_frame(SyncFrame, lambda frame: frame.open_file(file_id))
