"""OS, Android JNI, and native desktop host abstractions for the UI layer."""

from __future__ import annotations

import contextlib
import importlib
import locale
import logging
import mimetypes
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from idat_sync.config import is_android

if TYPE_CHECKING:
    from idat_sync.ui.preferences import Locale, Theme

_logger = logging.getLogger(__name__)


def _android_downloads_dir() -> str:
    return str(
        Path(os.environ.get("EXTERNAL_STORAGE", "/storage/emulated/0"))
        / "Download"
        / "idat-sync"
    )


def _normalize_locale(raw: str | None) -> Locale | None:
    if not raw:
        return None
    lower = raw.strip().lower()
    if not lower or lower in {"c", "posix"}:
        return None
    return "es" if lower.startswith("es") else "en"


class PlatformHost(Protocol):
    """Host capabilities for local filesystem checks, dialogs, theme, and icons."""

    def check_sync_folder(self, path: Path) -> bool:
        """Return whether ``path`` is an accessible sync directory."""

    def open_path(self, path: Path) -> None:
        """Open ``path`` in the native OS default application."""

    def pick_folder(self, window: Any, sync_folder: str) -> str:  # noqa: ANN401
        """Open a native folder picker or return the platform fallback."""

    def system_theme(self) -> Theme | None:
        """Return the OS-reported theme (``'dark'``/``'light'``) or ``None``."""

    def system_locale(self) -> Locale | None:
        """Return the OS-reported locale (``'en'``/``'es'``) or ``None``."""

    def icon_resource_name(self) -> str | None:
        """Return the packaged window icon resource name, or ``None``."""

    def apply_webview_background(self, window: Any, background_color: str) -> None:  # noqa: ANN401
        """Apply ``background_color`` to the native WebView before show."""


class NativePlatformHost:
    """Base native implementation of :class:`PlatformHost`."""

    def __new__(cls) -> NativePlatformHost:  # noqa: PYI034
        """Return the active platform subclass when instantiated directly."""
        if cls is NativePlatformHost:
            return create_platform_host()
        return super().__new__(cls)

    def check_sync_folder(self, path: Path) -> bool:
        """Return whether ``path`` is an accessible sync directory."""
        raise NotImplementedError

    def open_path(self, path: Path) -> None:
        """Verify ``path`` exists on disk and launch it via the platform opener."""
        if not path.is_file():
            raise FileNotFoundError(path)
        self._open_existing_path(path)

    def _open_existing_path(self, path: Path) -> None:
        """Launch an already-verified file path using the native OS mechanism."""
        raise NotImplementedError

    def pick_folder(self, window: Any, sync_folder: str) -> str:  # noqa: ANN401
        """Open a native folder picker or return the platform fallback."""
        raise NotImplementedError

    def system_theme(self) -> Theme | None:
        """Return the OS-reported theme (``'dark'``/``'light'``) or ``None``."""
        raise NotImplementedError

    def system_locale(self) -> Locale | None:
        """Return the OS-reported locale (``'en'``/``'es'``) or ``None``."""
        raise NotImplementedError

    def icon_resource_name(self) -> str | None:
        """Return the packaged window icon filename for the current platform."""
        raise NotImplementedError

    def apply_webview_background(self, window: Any, background_color: str) -> None:  # noqa: ANN401
        """Apply ``background_color`` to the native WebView before show."""
        raise NotImplementedError


class DesktopPlatformHost(NativePlatformHost):
    """Desktop (Windows, macOS, Linux) implementation of :class:`PlatformHost`."""

    def check_sync_folder(self, path: Path) -> bool:
        """Verify ``path`` is an existing, accessible directory."""
        try:
            is_dir = path.is_dir()
        except OSError as exc:
            _logger.error("Sync folder check failed for %s: %s", path, exc)  # noqa: TRY400
            return False
        if not is_dir:
            _logger.error("Sync folder does not exist: %s", path)
            return False
        return True

    def _open_existing_path(self, path: Path) -> None:
        if sys.platform == "win32":
            os.startfile(str(path))  # noqa: S606
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])  # noqa: S603, S607  # pylint: disable=consider-using-with
        else:
            subprocess.Popen(["xdg-open", str(path)])  # noqa: S603, S607  # pylint: disable=consider-using-with

    def pick_folder(self, window: Any, sync_folder: str) -> str:  # noqa: ANN401
        """Open a desktop folder dialog, or return ``''`` if no dialog exists."""
        if window is None or not hasattr(window, "create_file_dialog"):
            return ""
        initial_dir = str(Path.home())
        if sync_folder:
            try:
                if Path(sync_folder).is_dir():
                    initial_dir = sync_folder
            except OSError:
                pass
        webview = importlib.import_module("webview")
        selected = window.create_file_dialog(
            webview.FileDialog.FOLDER,
            directory=initial_dir,
        )
        if not selected:
            return ""
        return selected[0] if isinstance(selected, (list, tuple)) else str(selected)

    def system_theme(self) -> Theme | None:
        """Return ``None`` on desktop so WebView uses ``prefers-color-scheme``."""
        return None

    def system_locale(self) -> Locale | None:
        """Read the desktop OS locale normalized to ``'en'``/``'es'`` or ``None``."""
        raw: str | None = None
        try:
            raw = locale.getlocale()[0]
        except ValueError:
            raw = None
        if not raw:
            raw = os.environ.get("LC_ALL") or os.environ.get("LANG")
        return _normalize_locale(raw)

    def icon_resource_name(self) -> str | None:
        """Return ``icon.ico`` on Windows and ``icon.png`` on other desktops."""
        return "icon.ico" if sys.platform == "win32" else "icon.png"

    def apply_webview_background(self, window: Any, background_color: str) -> None:  # noqa: ANN401
        """No-op on desktop; pywebview applies ``window.background_color`` natively."""
        del window, background_color


class AndroidPlatformHost(NativePlatformHost):
    """Android JNI implementation of :class:`PlatformHost`."""

    def check_sync_folder(self, path: Path) -> bool:
        """Bypass local directory existence check on Android."""
        del path
        return True

    def _open_existing_path(self, path: Path) -> None:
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

    def pick_folder(self, window: Any, sync_folder: str) -> str:  # noqa: ANN401
        """Return the Android Downloads/idat-sync fallback folder."""
        del window, sync_folder
        return _android_downloads_dir()

    def system_theme(self) -> Theme | None:
        """Read Android night mode via JNI; return ``None`` on error."""
        theme: Theme | None = None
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

    def system_locale(self) -> Locale | None:
        """Read Android ``Locale.getDefault()`` normalized to ``'en'``/``'es'``."""
        try:
            jnius = importlib.import_module("jnius")
            locale_cls = jnius.autoclass("java.util.Locale")
            lang = str(locale_cls.getDefault().getLanguage() or "")
        except Exception:
            return None
        return _normalize_locale(lang)

    def icon_resource_name(self) -> str | None:
        """Return ``None`` on Android (window icon comes from APK metadata)."""
        return None

    def apply_webview_background(self, window: Any, background_color: str) -> None:  # noqa: ANN401
        """Apply ``background_color`` to Android's native WebView before show."""
        # pywebview's Android backend ignores window.background_color and attaches
        # a default-white WebView before loadDataWithBaseURL paints its first frame.
        webview = getattr(getattr(window, "native", None), "webview", None)
        if webview is None:
            return
        with contextlib.suppress(Exception):
            argb = (0xFF000000 | int(background_color.lstrip("#"), 16)) - 0x100000000
            webview.setBackgroundColor(argb)


def create_platform_host() -> NativePlatformHost:
    """Return the platform-specific :class:`NativePlatformHost` subclass."""
    return AndroidPlatformHost() if is_android() else DesktopPlatformHost()
