"""File-backed UI preferences helper."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, TypeGuard

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

_LOGGER = logging.getLogger(__name__)
Locale = Literal["en", "es"]
LocaleSetting = Literal["en", "es", ""]
SUPPORTED_LOCALES: frozenset[Locale] = frozenset({"en", "es"})

Theme = Literal["light", "dark"]
ThemeSetting = Literal["light", "dark", ""]
SUPPORTED_THEMES: frozenset[Theme] = frozenset({"light", "dark"})

_PREFERENCE_KEYS = frozenset({"sync_folder", "theme", "locale", "download_recordings"})


@dataclass(frozen=True)
class Preferences:
    """Persisted UI preferences (empty string means unset / auto-detect)."""

    sync_folder: str = ""
    theme: ThemeSetting = ""
    locale: LocaleSetting = ""
    download_recordings: bool = True


def is_supported_locale(value: object) -> TypeGuard[Locale]:
    """Return True when ``value`` is a supported locale code ('en' or 'es')."""
    return isinstance(value, str) and value in SUPPORTED_LOCALES


def is_supported_theme(value: object) -> TypeGuard[Theme]:
    """Return True when ``value`` is a supported theme ('light' or 'dark')."""
    return isinstance(value, str) and value in SUPPORTED_THEMES


def _to_dict(prefs: Preferences) -> dict[str, str | bool]:
    return {
        "sync_folder": prefs.sync_folder.strip(),
        "theme": prefs.theme,
        "locale": prefs.locale,
        "download_recordings": prefs.download_recordings,
    }


def _is_valid_preferences(prefs: Preferences) -> bool:
    return (
        isinstance(prefs.sync_folder, str)
        and isinstance(prefs.theme, str)
        and (not prefs.theme or is_supported_theme(prefs.theme))
        and isinstance(prefs.locale, str)
        and (not prefs.locale or is_supported_locale(prefs.locale))
        and isinstance(prefs.download_recordings, bool)
    )


def _normalize_choice[T: str](
    raw: dict[Any, Any],
    key: str,
    is_valid: Callable[[object], TypeGuard[T]],
    path: Path,
) -> T | Literal[""]:
    value = raw.get(key)
    if isinstance(value, str) and not value:
        return ""
    if is_valid(value):
        return value
    if key in raw:
        _LOGGER.warning("Ignoring unsupported %s %r in %s", key, value, path)
    return ""


def _normalize_object(raw: dict[Any, Any], path: Path) -> Preferences:
    raw_folder = raw.get("sync_folder")
    if isinstance(raw_folder, str):
        sync_folder = raw_folder.strip()
    else:
        if "sync_folder" in raw:
            _LOGGER.warning("Ignoring invalid sync_folder %r in %s", raw_folder, path)
        sync_folder = ""

    theme: ThemeSetting = _normalize_choice(raw, "theme", is_supported_theme, path)
    locale: LocaleSetting = _normalize_choice(raw, "locale", is_supported_locale, path)

    raw_recordings = raw.get("download_recordings")
    if isinstance(raw_recordings, bool):
        download_recordings = raw_recordings
    else:
        if "download_recordings" in raw:
            _LOGGER.warning(
                "Ignoring invalid download_recordings %r in %s", raw_recordings, path
            )
        download_recordings = True

    extra_keys = set(raw) - _PREFERENCE_KEYS
    if extra_keys:
        _LOGGER.warning(
            "Dropping unknown preference keys %s in %s", sorted(extra_keys), path
        )

    return Preferences(
        sync_folder=sync_folder,
        theme=theme,
        locale=locale,
        download_recordings=download_recordings,
    )


def load_preferences(path: Path) -> Preferences:
    """Load preferences from JSON, auto-creating or repairing invalid files."""
    raw: Any = None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        _LOGGER.warning("Could not read preferences from %s: %s", path, exc)
    else:
        if isinstance(raw, dict):
            prefs = _normalize_object(raw, path)
            if raw != _to_dict(prefs) or not isinstance(
                raw.get("download_recordings"), bool
            ):
                save_preferences(path, prefs)
            return prefs
        _LOGGER.warning("Resetting non-object preferences in %s", path)

    defaults = Preferences()
    save_preferences(path, defaults)
    return defaults


def save_preferences(path: Path, prefs: Preferences) -> None:
    """Persist validated preferences to UTF-8 JSON; warn without raising on error."""
    if not _is_valid_preferences(prefs):
        _LOGGER.warning("Ignoring invalid preferences %r", prefs)
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(_to_dict(prefs), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError as exc:
        _LOGGER.warning("Could not save preferences to %s: %s", path, exc)
