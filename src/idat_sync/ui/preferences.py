"""File-backed UI preferences helper."""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Literal, TypeGuard

if TYPE_CHECKING:
    from pathlib import Path

_LOGGER = logging.getLogger(__name__)
Locale = Literal["en", "es"]
LocaleSetting = Literal["en", "es", ""]
SUPPORTED_LOCALES: frozenset[Locale] = frozenset({"en", "es"})


def is_supported_locale(value: object) -> TypeGuard[Locale]:
    """Return True when ``value`` is a supported locale code ('en' or 'es')."""
    return isinstance(value, str) and value in SUPPORTED_LOCALES


def load_locale(path: Path) -> LocaleSetting:
    """Load persisted locale ('en' or 'es') from JSON, returning '' on any issue."""
    result: LocaleSetting = ""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        _LOGGER.warning("Could not read preferences from %s: %s", path, exc)
    else:
        if not isinstance(raw, dict):
            _LOGGER.warning("Ignoring non-object preferences in %s", path)
        elif is_supported_locale(locale := raw.get("locale")):
            result = locale
        else:
            _LOGGER.warning("Ignoring unsupported locale %r in %s", locale, path)
    return result


def save_locale(path: Path, locale: Locale) -> None:
    """Persist validated locale to JSON; log a warning on invalid value or I/O error."""
    if not is_supported_locale(locale):
        _LOGGER.warning("Ignoring unsupported locale %r", locale)
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"locale": locale}, ensure_ascii=True), encoding="utf-8"
        )
    except OSError as exc:
        _LOGGER.warning("Could not save preferences to %s: %s", path, exc)
