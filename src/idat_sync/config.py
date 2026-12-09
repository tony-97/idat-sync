"""Validated runtime configuration loading and normalization."""

import json
import math
import os
import re
from dataclasses import dataclass, fields
from datetime import date, datetime
from pathlib import Path, PurePath
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

WEBVIEW_USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 14; SM-A556E) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36"
)


def is_android() -> bool:
    """Return True when running inside the Android Python runtime."""
    return "ANDROID_ARGUMENT" in os.environ or "ANDROID_BOOTLOGO" in os.environ


def _normalize_url(value: str, field_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")  # noqa: TRY004
    parts = urlsplit(value.strip())
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError(f"{field_name} must be a valid http/https URL: {value!r}")
    return urlunsplit(
        parts._replace(path=parts.path.rstrip("/"), query="", fragment="")
    )


def _normalize_host(value: str, field_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")  # noqa: TRY004
    raw = value.strip()
    if not raw or "@" in raw:
        raise ValueError(f"{field_name} must be a bare hostname: {value!r}")
    parts = urlsplit(f"//{raw}")
    if parts.hostname != raw.lower() or parts.port is not None or parts.path:
        raise ValueError(
            f"{field_name} must be a bare hostname without scheme, port, or path: "
            f"{value!r}"
        )
    return parts.hostname


def _normalize_folder_name(value: str, field_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")  # noqa: TRY004
    cleaned = value.strip()
    if (
        not cleaned
        or cleaned in {".", ".."}
        or "/" in cleaned
        or "\\" in cleaned
        or PurePath(cleaned).name != cleaned
    ):
        raise ValueError(
            f"{field_name} must be a single-segment folder name: {value!r}"
        )
    return cleaned


def _normalize_path(value: str | Path, field_name: str) -> Path:
    if isinstance(value, Path):
        if not str(value):
            raise ValueError(f"{field_name} must not be empty")
        return value
    if isinstance(value, str):
        if not value.strip():
            raise ValueError(f"{field_name} must not be empty")
        return Path(value)
    raise ValueError(f"{field_name} must be a Path or non-empty string")


def _normalize_timezone(value: str, field_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string")  # noqa: TRY004
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty")
    try:
        ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError(
            f"{field_name} must be a valid IANA timezone: {value!r}"
        ) from exc
    return cleaned


def _normalize_positive_int(value: object, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{field_name} must be an integer >= 1: {value!r}")
    return value


@dataclass(frozen=True)
class SyncConfig:  # pylint: disable=too-many-instance-attributes
    """Validated runtime configuration for course synchronization."""

    semester_start: date = date(2025, 9, 22)
    request_delay: float = 30.0
    session_file: Path = Path("./session.json")
    preferences_file: Path = Path("./preferences.json")
    log_file: Path = Path("./log.err")
    moodle_base_url: str = "https://aulavirtual.idat.edu.pe"
    sharepoint_host: str = "idat628.sharepoint.com"
    sharepoint_personal_host: str = "idat628-my.sharepoint.com"
    sharepoint_academic_site_url: str = (
        "https://idat628.sharepoint.com/sites/MATERIALESTED-ACADEMICOIDAT"
    )
    email_domain: str = "idat.pe"
    recordings_folder_name: str = "Grabaciones"
    week_folder_prefix: str = "Semana"
    timezone: str = "America/Lima"
    recording_concurrent_fragments: int = 4

    def __post_init__(self) -> None:
        """Validate and normalize all configuration fields."""
        if not isinstance(self.semester_start, date) or isinstance(
            self.semester_start, datetime
        ):
            raise ValueError(  # noqa: TRY004
                f"semester_start must be a date: {self.semester_start!r}"
            )

        if (
            isinstance(self.request_delay, bool)
            or not isinstance(self.request_delay, (int, float))
            or math.isnan(self.request_delay)
            or math.isinf(self.request_delay)
            or self.request_delay < 0
        ):
            raise ValueError(
                f"request_delay must be a finite non-negative number: "
                f"{self.request_delay!r}"
            )
        object.__setattr__(self, "request_delay", float(self.request_delay))

        object.__setattr__(
            self, "session_file", _normalize_path(self.session_file, "session_file")
        )
        object.__setattr__(
            self,
            "preferences_file",
            _normalize_path(self.preferences_file, "preferences_file"),
        )
        object.__setattr__(self, "log_file", _normalize_path(self.log_file, "log_file"))
        object.__setattr__(
            self,
            "moodle_base_url",
            _normalize_url(self.moodle_base_url, "moodle_base_url"),
        )
        object.__setattr__(
            self,
            "sharepoint_academic_site_url",
            _normalize_url(
                self.sharepoint_academic_site_url, "sharepoint_academic_site_url"
            ),
        )
        object.__setattr__(
            self,
            "sharepoint_host",
            _normalize_host(self.sharepoint_host, "sharepoint_host"),
        )
        object.__setattr__(
            self,
            "sharepoint_personal_host",
            _normalize_host(self.sharepoint_personal_host, "sharepoint_personal_host"),
        )
        object.__setattr__(
            self, "email_domain", _normalize_host(self.email_domain, "email_domain")
        )
        object.__setattr__(
            self,
            "recordings_folder_name",
            _normalize_folder_name(
                self.recordings_folder_name, "recordings_folder_name"
            ),
        )
        object.__setattr__(
            self,
            "week_folder_prefix",
            _normalize_folder_name(self.week_folder_prefix, "week_folder_prefix"),
        )
        object.__setattr__(
            self, "timezone", _normalize_timezone(self.timezone, "timezone")
        )
        object.__setattr__(
            self,
            "recording_concurrent_fragments",
            _normalize_positive_int(
                self.recording_concurrent_fragments,
                "recording_concurrent_fragments",
            ),
        )


def _coerce_semester_start(value: object) -> date:
    if isinstance(value, str):
        cleaned = value.strip()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", cleaned):
            raise ValueError(f"semester_start must use YYYY-MM-DD format: {value!r}")
        return date.fromisoformat(cleaned)
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    raise ValueError(f"semester_start must be an ISO YYYY-MM-DD date string: {value!r}")


def _coerce_request_delay(value: object) -> float:
    if isinstance(value, bool):
        raise ValueError(  # noqa: TRY004
            f"request_delay must be numeric, not bool: {value!r}"
        )
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        return float(value.strip())
    raise ValueError(f"request_delay must be numeric: {value!r}")


def _coerce_int(value: object, field_name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(  # noqa: TRY004
            f"{field_name} must be an integer >= 1, not bool: {value!r}"
        )
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        cleaned = value.strip()
        if re.fullmatch(r"[+-]?\d+", cleaned):
            return int(cleaned)
    raise ValueError(f"{field_name} must be an integer >= 1: {value!r}")


def _coerce_field(name: str, value: object) -> object:
    if name == "semester_start":
        return _coerce_semester_start(value)
    if name == "request_delay":
        return _coerce_request_delay(value)
    if name == "recording_concurrent_fragments":
        return _coerce_int(value, name)
    return value


def load_config(root: str | Path = ".") -> SyncConfig:
    """Load SyncConfig: IDAT_SYNC_* env vars > JSON file > root defaults."""
    root_dir = _normalize_path(root, "root")
    if root_dir.exists() and not root_dir.is_dir():
        raise ValueError(f"root is not a directory: {root_dir}")

    raw_env_config = os.environ.get("IDAT_SYNC_CONFIG")
    env_config_path = (
        raw_env_config.strip() if raw_env_config and raw_env_config.strip() else None
    )
    target_path = (
        Path(env_config_path)
        if env_config_path is not None
        else root_dir / "config.json"
    )

    raw_json: dict[str, object] = {}
    if target_path.exists():
        if not target_path.is_file():
            raise ValueError(f"Config path is not a file: {target_path}")
        loaded = json.loads(target_path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError("Config JSON root must be a JSON object")
        raw_json = loaded
    elif env_config_path is not None:
        raise FileNotFoundError(f"Config file not found: {target_path}")

    valid_fields = {f.name for f in fields(SyncConfig)}
    unknown_keys = sorted(set(raw_json) - valid_fields)
    if unknown_keys:
        raise ValueError(f"Unknown configuration keys: {unknown_keys}")

    overrides: dict[str, object] = {
        "session_file": root_dir / "session.json",
        "preferences_file": root_dir / "preferences.json",
        "log_file": root_dir / "log.err",
    }
    for field_name in valid_fields:
        env_key = f"IDAT_SYNC_{field_name.upper()}"
        if env_key in os.environ:
            overrides[field_name] = _coerce_field(field_name, os.environ[env_key])
        elif field_name in raw_json:
            overrides[field_name] = _coerce_field(field_name, raw_json[field_name])

    return SyncConfig(**overrides)  # type: ignore[arg-type]
