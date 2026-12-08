"""Main pywebview application coordinator and JS API bridge."""

from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import importlib
import importlib.resources
import mimetypes
import os
import subprocess
import sys
import threading
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from idat_sync.bootstrap import create_auth_service
from idat_sync.config import WEBVIEW_USER_AGENT, is_android
from idat_sync.ui.base import AppFrame
from idat_sync.ui.bridge import WebViewBridge
from idat_sync.ui.login_frame import LoginFrame
from idat_sync.ui.preferences import (
    LocaleSetting,
    Preferences,
    ThemeSetting,
    is_supported_locale,
    is_supported_theme,
    load_preferences,
    save_preferences,
)
from idat_sync.ui.sync_frame import SyncFrame

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine

    from idat_sync.config import SyncConfig


def _folder_dialog_type() -> Any:  # noqa: ANN401
    webview = importlib.import_module("webview")
    return webview.FileDialog.FOLDER


def _android_system_theme() -> str | None:
    if not is_android():
        return None
    theme: str | None = None
    try:
        jnius = importlib.import_module("jnius")
        activity = jnius.autoclass("org.kivy.android.PythonActivity").mActivity
        config_cls = jnius.autoclass("android.content.res.Configuration")
        night = (
            activity.getResources().getConfiguration().uiMode
            & config_cls.UI_MODE_NIGHT_MASK
        )
        if night == config_cls.UI_MODE_NIGHT_YES:
            theme = "dark"
        elif night == config_cls.UI_MODE_NIGHT_NO:
            theme = "light"
    except Exception:
        return None
    return theme


def _icon_resource_name() -> str | None:
    if is_android():
        return None
    return "icon.ico" if sys.platform == "win32" else "icon.png"


def _start_webview(webview: Any) -> None:  # noqa: ANN401
    start_kwargs: dict[str, Any] = {"user_agent": WEBVIEW_USER_AGENT}
    with contextlib.ExitStack() as stack:
        if icon_name := _icon_resource_name():
            resource = importlib.resources.files("idat_sync.ui").joinpath(icon_name)
            icon_path = stack.enter_context(importlib.resources.as_file(resource))
            if icon_path.is_file():
                start_kwargs["icon"] = str(icon_path)
        webview.start(**start_kwargs)


def load_ui_html(theme: ThemeSetting = "") -> str:
    """Load the bundled single-file SolidJS HTML UI asset."""
    html = (
        importlib.resources.files("idat_sync.ui")
        .joinpath("index.html")
        .read_text(encoding="utf-8")
    )
    # shortcut: read once at startup (no live switch until restart);
    # Android WebView ignores prefers-color-scheme under p4a's default theme.
    resolved_theme = theme if is_supported_theme(theme) else _android_system_theme()
    if resolved_theme:
        html = html.replace("<html", f'<html data-theme="{resolved_theme}"', 1)
    return html


class _JsApi:
    """JavaScript bridge exposing MainApp and active frame actions to pywebview."""

    def __init__(self, app: MainApp, *, sync_timeout: float = 5.0) -> None:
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


class MainApp:
    """Root application coordinator managing LoginFrame, SyncFrame, and WebView."""

    def __init__(self, config: SyncConfig, window: Any | None = None) -> None:  # noqa: ANN401
        """Initialize event loop, auth service, and initial frame."""
        self.loop = asyncio.new_event_loop()
        self.config = config
        self._preferences: Preferences = load_preferences(self.config.preferences_file)
        self.auth = create_auth_service(self.config)
        self._bridge = WebViewBridge(self.loop, self.get_state, window=window)
        self._frame: AppFrame | None = None
        self._closing = False
        if self.auth.is_authenticated():
            self.switch_to_sync()
        else:
            self.switch_to_login()

    @property
    def window(self) -> Any:  # noqa: ANN401
        """Return the attached WebView window, if any."""
        return self._bridge.window

    @window.setter
    def window(self, value: Any) -> None:  # noqa: ANN401
        """Attach or replace the WebView window on the push bridge."""
        self._bridge.window = value

    @property
    def locale(self) -> LocaleSetting:
        """Return the active persisted UI locale setting."""
        return self._preferences.locale

    @property
    def theme(self) -> ThemeSetting:
        """Return the active persisted UI theme setting."""
        return self._preferences.theme

    @property
    def sync_folder(self) -> str:
        """Return the active persisted sync folder path."""
        return self._preferences.sync_folder

    @property
    def download_recordings(self) -> bool:
        """Return whether automatic RecordingContent downloads are enabled."""
        return self._preferences.download_recordings

    @property
    def active_frame(self) -> AppFrame | None:
        """Return the currently active component controller."""
        return self._frame

    @property
    def is_closing(self) -> bool:
        """Return whether the application is shutting down."""
        return self._closing

    def get_state(self) -> dict[str, Any]:
        """Serialize the active component controller's state for the frontend."""
        state = self._frame.to_dict() if self._frame is not None else {}
        state["locale"] = self.locale
        state["theme"] = self.theme
        state["download_recordings"] = self.download_recordings
        return state

    def _update_preferences(
        self,
        *,
        sync_folder: str | None = None,
        theme: ThemeSetting | None = None,
        locale: LocaleSetting | None = None,
        download_recordings: bool | None = None,
    ) -> None:
        updated = self._preferences
        if sync_folder is not None:
            updated = replace(updated, sync_folder=sync_folder)
        if theme is not None:
            updated = replace(updated, theme=theme)
        if locale is not None:
            updated = replace(updated, locale=locale)
        if download_recordings is not None:
            updated = replace(updated, download_recordings=download_recordings)
        self._preferences = updated
        save_preferences(self.config.preferences_file, self._preferences)

    def set_locale(self, locale: str) -> None:
        """Persist and apply a supported UI locale, ignoring invalid values."""
        if not is_supported_locale(locale):
            return
        self._update_preferences(locale=locale)
        self.push_state()

    def set_theme(self, theme: str) -> None:
        """Persist and apply a supported UI theme, ignoring invalid values."""
        if not is_supported_theme(theme):
            return
        self._update_preferences(theme=theme)
        self.push_state()

    def set_download_recordings(self, enabled: bool) -> None:  # noqa: FBT001
        """Persist and apply the download_recordings preference, ignoring non-bools."""
        if not isinstance(enabled, bool):
            return
        self._update_preferences(download_recordings=enabled)
        self.push_state()

    def set_sync_folder(self, path: str) -> None:
        """Persist a non-empty sync folder path without pushing state."""
        if not isinstance(path, str):
            return
        cleaned = path.strip()
        if not cleaned:
            return
        self._update_preferences(sync_folder=cleaned)

    def push_state(self) -> None:
        """Push the current JSON state snapshot to any attached WebView window."""
        self._bridge.push_state()

    def push_progress(self, payload: dict[str, Any]) -> None:
        """Push a targeted per-file progress update to any attached WebView window."""
        self._bridge.push_progress(payload)

    def pick_folder(self) -> str:
        """Open a desktop folder dialog or return the Android Downloads fallback."""
        if (
            is_android()
            or self.window is None
            or not hasattr(self.window, "create_file_dialog")
        ):
            return str(
                Path(os.environ.get("EXTERNAL_STORAGE", "/storage/emulated/0"))
                / "Download"
                / "idat-sync"
            )
        initial_dir = str(Path.home())
        if self.sync_folder:
            try:
                if Path(self.sync_folder).is_dir():
                    initial_dir = self.sync_folder
            except OSError:
                pass
        selected = self.window.create_file_dialog(
            _folder_dialog_type(),
            directory=initial_dir,
        )
        if not selected:
            return ""
        return selected[0] if isinstance(selected, (list, tuple)) else str(selected)

    def open_path(self, path: Path) -> None:
        """Launch ``path`` in the native OS default application."""
        if is_android():
            try:
                jnius = importlib.import_module("jnius")
                activity = jnius.autoclass("org.kivy.android.PythonActivity").mActivity
                java_file = jnius.autoclass("java.io.File")(str(path))
                file_provider = jnius.autoclass("androidx.core.content.FileProvider")
                uri = file_provider.getUriForFile(
                    activity,
                    f"{activity.getPackageName()}.fileprovider",
                    java_file,
                )
                intent_cls = jnius.autoclass("android.content.Intent")
                intent = intent_cls(intent_cls.ACTION_VIEW)
                mime_type = mimetypes.guess_type(path.name)[0] or "*/*"
                intent.setDataAndType(uri, mime_type)
                intent.addFlags(intent_cls.FLAG_GRANT_READ_URI_PERMISSION)
                activity.startActivity(intent)
            except Exception as exc:
                raise OSError(str(exc)) from exc
            return
        if sys.platform == "win32":
            os.startfile(str(path))  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])  # noqa: S603, S607  # pylint: disable=consider-using-with
        else:
            subprocess.Popen(["xdg-open", str(path)])  # noqa: S603, S607  # pylint: disable=consider-using-with

    def switch_to_sync(self) -> None:
        """Switch the active view to SyncFrame when Credentials exist."""
        if credentials := self.auth.get_credentials():
            frame = SyncFrame(
                self,
                credentials=credentials,
                config=self.config,
                folder_path=self.sync_folder,
            )
            self._frame = frame
            self.push_state()
            if self.loop.is_running():
                asyncio.run_coroutine_threadsafe(
                    frame.load_idat_sync(credentials), self.loop
                )

    def switch_to_login(self) -> None:
        """Switch the active view to LoginFrame."""
        self._frame = LoginFrame(self, auth=self.auth)
        self.push_state()

    async def on_close(self, *, destroy_window: bool = True) -> None:
        """Close the active frame cleanly before destroying the WebView window."""
        if self._closing:
            return
        self._closing = True
        try:
            if self._frame is not None:
                await self._frame.aclose()
        finally:
            if destroy_window and self.window is not None:
                self.window.destroy()

    def _run_loop(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def _on_window_closing(self) -> None:
        self._bridge.close()
        if self.loop.is_running():
            future = asyncio.run_coroutine_threadsafe(
                self.on_close(destroy_window=False), self.loop
            )
            with contextlib.suppress(Exception):
                future.result(timeout=5)

    def _hook_window_events(self) -> None:
        events = getattr(self.window, "events", None)
        if events is not None and hasattr(events, "closing"):
            events.closing += self._on_window_closing
        loaded_event = getattr(events, "loaded", None)
        has_loaded = loaded_event is not None and hasattr(loaded_event, "__iadd__")
        self._bridge.start(defer_until_loaded=has_loaded)
        if loaded_event is not None and has_loaded:
            loaded_event += self._bridge.mark_loaded
            is_set = getattr(loaded_event, "is_set", None)
            if callable(is_set) and is_set() is True:
                self._bridge.mark_loaded()

    def run(self) -> None:
        """Start the background asyncio thread and run the pywebview GUI loop."""
        webview = importlib.import_module("webview")
        thread = threading.Thread(target=self._run_loop, daemon=True)
        thread.start()
        try:
            if self._bridge.window is None:
                self._bridge.window = webview.create_window(
                    "IDAT Sync",
                    html=load_ui_html(theme=self.theme),
                    js_api=_JsApi(self),
                    width=1100,
                    height=720,
                    min_size=(400, 500),
                )
            self._hook_window_events()
            if isinstance(self._frame, SyncFrame) and not self._frame.courses_loaded:
                asyncio.run_coroutine_threadsafe(
                    self._frame.load_idat_sync(self._frame.credentials), self.loop
                )
            _start_webview(webview)
        finally:
            self._bridge.close()
            self._on_window_closing()
            if self.loop.is_running():
                self.loop.call_soon_threadsafe(self.loop.stop)
            thread.join(timeout=5)
            if not self.loop.is_closed():
                self.loop.close()


__all__ = ["AppFrame", "MainApp", "load_ui_html"]
