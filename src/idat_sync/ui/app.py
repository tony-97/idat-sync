"""Main pywebview application coordinator and JS API bridge."""

from __future__ import annotations

import asyncio
import contextlib
import html as html_lib
import importlib
import importlib.resources
import json
import sys
import threading
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from idat_sync.config import WEBVIEW_USER_AGENT
from idat_sync.ui.base import AppFrame
from idat_sync.ui.bridge import WebViewBridge
from idat_sync.ui.js_api import JsApi
from idat_sync.ui.login_frame import LoginFrame
from idat_sync.ui.platform import NativePlatformHost, PlatformHost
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
    from collections.abc import Awaitable, Callable, Mapping
    from pathlib import Path

    from idat_sync.application.auth_service import AuthService
    from idat_sync.application.ports import Credentials
    from idat_sync.application.sync_service import IDATSync
    from idat_sync.ui.preferences import Locale, Theme

type SyncServiceFactory = Callable[[Credentials], Awaitable[IDATSync]]


@dataclass(frozen=True)
class AppOptions:
    """UI-level configuration options for :class:`MainApp`."""

    preferences_file: Path
    log_file_name: str = "log.err"


@dataclass(frozen=True)
class _AppDeps:
    sync_service_factory: SyncServiceFactory
    options: AppOptions
    platform: PlatformHost


_WINDOW_WIDTH = 1100
_WINDOW_HEIGHT = 720


def _centered_window_kwargs(webview: Any) -> dict[str, int]:  # noqa: ANN401
    """Compute centered size and position inside the primary working area.

    Works around a pywebview WinForms bug where ``StartPosition = CenterScreen``
    is set after ``self.Handle`` is created, leaving the window top-left.
    """
    if sys.platform != "win32":
        return {"width": _WINDOW_WIDTH, "height": _WINDOW_HEIGHT}
    screens = getattr(webview, "screens", None)
    if not isinstance(screens, (list, tuple)) or not screens:
        return {"width": _WINDOW_WIDTH, "height": _WINDOW_HEIGHT}
    screen = next((s for s in screens if (s.x, s.y) == (0, 0)), screens[0])
    frame = getattr(screen, "frame", None)
    if frame is not None and all(
        hasattr(frame, attr) for attr in ("X", "Y", "Width", "Height")
    ):
        area_x, area_y, area_w, area_h = frame.X, frame.Y, frame.Width, frame.Height
    else:
        area_x, area_y, area_w, area_h = screen.x, screen.y, screen.width, screen.height
    width = min(_WINDOW_WIDTH, area_w)
    height = min(_WINDOW_HEIGHT, area_h)
    return {
        "width": width,
        "height": height,
        "x": area_x + (area_w - width) // 2,
        "y": area_y + (area_h - height) // 2,
    }


def _start_webview(webview: Any, platform: PlatformHost) -> None:  # noqa: ANN401
    start_kwargs: dict[str, Any] = {"user_agent": WEBVIEW_USER_AGENT}
    with contextlib.ExitStack() as stack:
        if icon_name := platform.icon_resource_name():
            resource = importlib.resources.files("idat_sync.ui").joinpath(icon_name)
            icon_path = stack.enter_context(importlib.resources.as_file(resource))
            if icon_path.is_file():
                start_kwargs["icon"] = str(icon_path)
        webview.start(**start_kwargs)


_FOLDER_PLACEHOLDER = "__IDAT_FOLDER_PATH__"
_DARK_SURFACE = "#15181d"
_LIGHT_SURFACE = "#ffffff"


def _safe_json_for_script(payload: Mapping[str, Any]) -> str:
    raw_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return (
        raw_json.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _match_startup_view(state: Mapping[str, Any]) -> str | None:
    if state.get("error"):
        return None
    view = state.get("view")
    matched: str | None = None
    if (
        view == "login"
        and not state.get("mfa_open")
        and not state.get("is_login")
        and not state.get("username")
    ):
        matched = "login"
    elif (
        view == "sync"
        and not state.get("courses_loaded")
        and not state.get("is_syncing")
    ):
        if not state.get("folder_path"):
            matched = "onboarding"
        elif not state.get("courses"):
            matched = "workspace"
    return matched


def _resolve_startup_prefs(
    initial_state: Mapping[str, Any], host: PlatformHost
) -> tuple[Theme | None, Locale]:
    raw_theme = initial_state.get("theme")
    if is_supported_theme(raw_theme):
        resolved_theme: Theme | None = raw_theme
    else:
        sys_theme = host.system_theme()
        resolved_theme = sys_theme if is_supported_theme(sys_theme) else None
    raw_locale = initial_state.get("locale")
    if is_supported_locale(raw_locale):
        return resolved_theme, raw_locale
    sys_locale = host.system_locale()
    return resolved_theme, sys_locale if is_supported_locale(sys_locale) else "en"


def _render_ui_html(
    initial_state: Mapping[str, Any],
    resolved_theme: Theme | None,
    resolved_locale: Locale,
) -> str:
    ui_files = importlib.resources.files("idat_sync.ui")
    html = ui_files.joinpath("index.html").read_text(encoding="utf-8")

    html_attrs = f'lang="{resolved_locale}"'
    if resolved_theme is not None:
        html_attrs = f'data-theme="{resolved_theme}" {html_attrs}'
    html = html.replace('<html lang="en"', f"<html {html_attrs}", 1)

    state_payload = {**initial_state, "locale": resolved_locale}
    html = html.replace(
        "<!--INITIAL_STATE-->",
        f"<script>window.__INITIAL_STATE__={_safe_json_for_script(state_payload)};"
        "</script>",
        1,
    )

    fragment = ""
    fragment_name = _match_startup_view(initial_state)
    if fragment_name is not None:
        fragment = ui_files.joinpath(
            "prerender", f"{fragment_name}-{resolved_locale}.html"
        ).read_text(encoding="utf-8")
        if fragment_name == "workspace":
            fragment = fragment.replace(
                _FOLDER_PLACEHOLDER,
                html_lib.escape(str(initial_state["folder_path"]), quote=True),
            )
    return html.replace("<!--APP_HTML-->", fragment, 1)


def load_ui_html(
    initial_state: Mapping[str, Any],
    *,
    platform: PlatformHost | None = None,
) -> str:
    """Load the bundled SolidJS HTML with theme, locale, state, and fragment."""
    # shortcut: read once at startup (no live switch until restart);
    # Android WebView ignores prefers-color-scheme under p4a's default theme.
    host = platform or NativePlatformHost()
    resolved_theme, resolved_locale = _resolve_startup_prefs(initial_state, host)
    return _render_ui_html(initial_state, resolved_theme, resolved_locale)


class MainApp:  # pylint: disable=too-many-public-methods
    """Root application coordinator managing LoginFrame, SyncFrame, and WebView."""

    def __init__(
        self,
        auth: AuthService,
        sync_service_factory: SyncServiceFactory,
        options: AppOptions,
        window: Any | None = None,  # noqa: ANN401
        platform: PlatformHost | None = None,
    ) -> None:
        """Initialize event loop, injected services, and initial frame."""
        self.loop = asyncio.new_event_loop()
        self.auth = auth
        self._deps = _AppDeps(
            sync_service_factory=sync_service_factory,
            options=options,
            platform=platform or NativePlatformHost(),
        )
        self._preferences: Preferences = load_preferences(options.preferences_file)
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
        save_preferences(self._deps.options.preferences_file, self._preferences)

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
        return self._deps.platform.pick_folder(self.window, self.sync_folder)

    def open_path(self, path: Path) -> None:
        """Launch ``path`` in the native OS default application."""
        self._deps.platform.open_path(path)

    def check_sync_folder(self, path: Path) -> bool:
        """Return whether ``path`` is an accessible sync directory."""
        return self._deps.platform.check_sync_folder(path)

    def switch_to_sync(self) -> None:
        """Switch the active view to SyncFrame when Credentials exist."""
        if credentials := self.auth.get_credentials():
            frame = SyncFrame(
                self,
                credentials=credentials,
                sync_service_factory=self._deps.sync_service_factory,
                folder_path=self.sync_folder,
                log_file_name=self._deps.options.log_file_name,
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

    def _hook_window_events(self, background_color: str) -> None:
        events = getattr(self.window, "events", None)
        if events is not None and hasattr(events, "closing"):
            events.closing += self._on_window_closing
        before_show = getattr(events, "before_show", None)
        if before_show is not None and hasattr(before_show, "__iadd__"):
            before_show += lambda: self._deps.platform.apply_webview_background(
                self.window, background_color
            )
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
            initial_state = self.get_state()
            resolved_theme, resolved_locale = _resolve_startup_prefs(
                initial_state, self._deps.platform
            )
            bg_color = _DARK_SURFACE if resolved_theme == "dark" else _LIGHT_SURFACE
            if self._bridge.window is None:
                self._bridge.window = webview.create_window(
                    "IDAT Sync",
                    html=_render_ui_html(
                        initial_state, resolved_theme, resolved_locale
                    ),
                    js_api=JsApi(self),
                    background_color=bg_color,
                    min_size=(400, 500),
                    **_centered_window_kwargs(webview),
                )
            self._hook_window_events(bg_color)
            if isinstance(self._frame, SyncFrame) and not self._frame.courses_loaded:
                asyncio.run_coroutine_threadsafe(
                    self._frame.load_idat_sync(self._frame.credentials), self.loop
                )
            _start_webview(webview, self._deps.platform)
        finally:
            self._bridge.close()
            self._on_window_closing()
            if self.loop.is_running():
                self.loop.call_soon_threadsafe(self.loop.stop)
            thread.join(timeout=5)
            if not self.loop.is_closed():
                self.loop.close()


__all__ = ["AppFrame", "AppOptions", "MainApp", "SyncServiceFactory", "load_ui_html"]
