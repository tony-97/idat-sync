"""Tests for UI localization preferences and additive backend UiMessage payloads."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock, patch

from idat_sync.application.auth_service import AuthService
from idat_sync.application.events import (
    CourseDiscoveryCompleted,
    CourseFileDiscovered,
    CourseRefreshCompleted,
    CourseRefreshStarted,
    CourseSyncCompleted,
    CourseSyncStarted,
    TaskDownloadCompleted,
    TaskDownloadFailed,
    TaskDownloadStarted,
)
from idat_sync.application.exceptions import (
    AuthenticationError,
    CredentialsExpiredError,
    CredentialStoreError,
    FileSystemError,
    IDATSyncError,
    RemoteServiceError,
)
from idat_sync.application.sync_service import IDATSync
from idat_sync.config import SyncConfig
from idat_sync.domain.course import Course
from idat_sync.domain.sync import ContentSyncState
from idat_sync.ui import app as app_module
from idat_sync.ui.course_tree import CourseTree, RowStatus
from idat_sync.ui.error_format import (
    format_ui_error,
    format_ui_error_message,
    format_ui_error_pair,
    ui_message,
)
from idat_sync.ui.login_frame import LoginFrame
from idat_sync.ui.preferences import (
    SUPPORTED_THEMES,
    Preferences,
    is_supported_theme,
    load_preferences,
    save_preferences,
)
from idat_sync.ui.sync_frame import SyncFrame

if TYPE_CHECKING:
    from idat_sync.application.ports import Credentials

_CREDS: Credentials = {
    "token": "tok",
    "sharepoint_storage_state": {"cookies": []},
}


class TestPreferences(unittest.TestCase):
    """Test unified Preferences model, auto-creation, repair, and saving."""

    def test_defaults_and_supported_themes(self):
        """Preferences defaults to empty strings, download_recordings=True, and is frozen."""
        prefs = Preferences()
        assert not prefs.sync_folder
        assert not prefs.theme
        assert not prefs.locale
        assert prefs.download_recordings is True
        assert frozenset({"light", "dark"}) == SUPPORTED_THEMES
        assert is_supported_theme("light")
        assert is_supported_theme("dark")
        assert not is_supported_theme("")
        assert not is_supported_theme("neon")

    def test_save_preferences_writes_utf8_indented_and_strips_folder(self):
        """save_preferences trims sync_folder and writes UTF-8 indent=2 JSON."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "nested" / "preferences.json"
            save_preferences(
                path,
                Preferences(
                    sync_folder="  /Cursos/Educación  ",
                    theme="dark",
                    locale="es",
                    download_recordings=False,
                ),
            )
            raw_text = path.read_text(encoding="utf-8")
            assert "Educación" in raw_text
            assert json.loads(raw_text) == {
                "sync_folder": "/Cursos/Educación",
                "theme": "dark",
                "locale": "es",
                "download_recordings": False,
            }

    def test_save_preferences_rejects_invalid_values(self):
        """save_preferences warns and skips writing when any field is invalid."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "preferences.json"
            for bad in (
                Preferences(locale="fr"),  # type: ignore[arg-type]
                Preferences(theme="neon"),  # type: ignore[arg-type]
                Preferences(sync_folder=123),  # type: ignore[arg-type]
                Preferences(download_recordings=1),  # type: ignore[arg-type]
                Preferences(download_recordings=0),  # type: ignore[arg-type]
                Preferences(download_recordings="true"),  # type: ignore[arg-type]
            ):
                with self.assertLogs("idat_sync.ui.preferences", level="WARNING"):
                    save_preferences(path, bad)
                assert not path.exists()

    def test_save_preferences_logs_warning_on_oserror(self):
        """save_preferences logs a warning without raising on write OSError."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "preferences.json"
            with (
                patch.object(Path, "write_text", side_effect=OSError("disk full")),
                self.assertLogs("idat_sync.ui.preferences", level="WARNING"),
            ):
                save_preferences(path, Preferences(locale="en"))

    def test_load_preferences_auto_creates_when_missing(self):
        """Missing preferences.json logs warning, creates file, returns defaults."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "preferences.json"
            with self.assertLogs("idat_sync.ui.preferences", level="WARNING"):
                prefs = load_preferences(path)
            assert prefs == Preferences()
            assert json.loads(path.read_text(encoding="utf-8")) == {
                "sync_folder": "",
                "theme": "",
                "locale": "",
                "download_recordings": True,
            }

    def test_load_preferences_resets_corrupt_or_non_object(self):
        """Malformed JSON, unreadable file, or non-object resets to defaults."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "preferences.json"
            for bad_content in ("{not-json", "[]", '"str"', "123"):
                path.write_text(bad_content, encoding="utf-8")
                with self.assertLogs("idat_sync.ui.preferences", level="WARNING"):
                    prefs = load_preferences(path)
                assert prefs == Preferences()
                assert json.loads(path.read_text(encoding="utf-8")) == {
                    "sync_folder": "",
                    "theme": "",
                    "locale": "",
                    "download_recordings": True,
                }

            with (
                patch.object(Path, "read_text", side_effect=OSError("unreadable")),
                self.assertLogs("idat_sync.ui.preferences", level="WARNING"),
            ):
                prefs = load_preferences(path)
            assert prefs == Preferences()

    def test_load_preferences_repairs_partial_and_legacy_objects(self):
        """Valid fields stay; legacy 3-key upgrades silently; invalid values heal with warning."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "preferences.json"
            path.write_text(
                json.dumps({"sync_folder": "/Cursos", "theme": "dark", "locale": "es"}),
                encoding="utf-8",
            )
            with self.assertNoLogs("idat_sync.ui.preferences", level="WARNING"):
                prefs = load_preferences(path)
            assert prefs == Preferences(
                sync_folder="/Cursos", theme="dark", locale="es", download_recordings=True
            )
            assert json.loads(path.read_text(encoding="utf-8")) == {
                "sync_folder": "/Cursos",
                "theme": "dark",
                "locale": "es",
                "download_recordings": True,
            }

            path.write_text(
                json.dumps(
                    {
                        "locale": "es",
                        "theme": "neon",
                        "sync_folder": "  /Cursos/Educación  ",
                        "download_recordings": 0,
                        "extra": 1,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            with self.assertLogs("idat_sync.ui.preferences", level="WARNING"):
                repaired = load_preferences(path)
            assert repaired == Preferences(
                sync_folder="/Cursos/Educación",
                theme="",
                locale="es",
                download_recordings=True,
            )
            assert json.loads(path.read_text(encoding="utf-8")) == {
                "sync_folder": "/Cursos/Educación",
                "theme": "",
                "locale": "es",
                "download_recordings": True,
            }

            path.write_text(
                json.dumps({"download_recordings": "false"}),
                encoding="utf-8",
            )
            with self.assertLogs("idat_sync.ui.preferences", level="WARNING"):
                repaired_str = load_preferences(path)
            assert repaired_str.download_recordings is True

    def test_load_preferences_does_not_rewrite_already_normalized_file(self):
        """Already valid normalized 4-key JSON is not rewritten on load."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "preferences.json"
            save_preferences(
                path,
                Preferences(
                    sync_folder="/nonexistent/ok",
                    theme="light",
                    locale="en",
                    download_recordings=False,
                ),
            )
            with patch.object(Path, "write_text") as write_mock:
                prefs = load_preferences(path)
            assert prefs == Preferences(
                sync_folder="/nonexistent/ok",
                theme="light",
                locale="en",
                download_recordings=False,
            )
            write_mock.assert_not_called()


class TestLocalePreferences(unittest.TestCase):
    """Test file-backed locale persistence on MainApp, _JsApi, and preferences."""

    def _make_config(self, root: Path) -> SyncConfig:
        return SyncConfig(
            session_file=root / "session.json",
            preferences_file=root / "preferences.json",
            log_file=root / "log.err",
        )

    def _make_app(self, cfg: SyncConfig, window: Any = None) -> app_module.MainApp:
        app = app_module.MainApp(cfg, window=window)
        self.addCleanup(app.loop.close)
        return app

    def test_missing_preferences_file_logs_warning_and_defaults_to_empty(self):
        """Missing preferences.json logs a warning and resolves locale to ''."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = self._make_config(Path(tmpdir))
            with self.assertLogs("idat_sync.ui.preferences", level="WARNING"):
                app = self._make_app(cfg)
            assert not app.locale
            assert not app.get_state()["locale"]
            assert app.download_recordings is True
            assert app.get_state()["download_recordings"] is True

    def test_persist_and_reload_valid_locale(self):
        """Persist 'es' via _JsApi.set_locale and reload it in a new MainApp."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = self._make_config(Path(tmpdir))
            window = MagicMock()
            app = self._make_app(cfg, window=window)
            assert not app.get_state()["locale"]
            window.reset_mock()

            js_api = app_module._JsApi(app)  # noqa: SLF001  # pylint: disable=protected-access
            js_api.set_locale("es")

            assert app.get_state()["locale"] == "es"
            assert json.loads(cfg.preferences_file.read_text(encoding="utf-8")) == {
                "sync_folder": "",
                "theme": "",
                "locale": "es",
                "download_recordings": True,
            }
            window.evaluate_js.assert_called_once()

            reloaded = self._make_app(cfg)
            assert reloaded.locale == "es"
            assert reloaded.get_state()["locale"] == "es"

    def test_corrupt_or_unsupported_preferences_falls_back_to_empty(self):
        """Log a warning and return '' for malformed JSON or unsupported locale."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = self._make_config(Path(tmpdir))
            cfg.preferences_file.write_text("{not-json", encoding="utf-8")
            with self.assertLogs("idat_sync.ui.preferences", level="WARNING"):
                app_corrupt = self._make_app(cfg)
            assert not app_corrupt.get_state()["locale"]

            for bad_payload in (
                '{"locale": "fr"}',
                '{"locale": null}',
                '{"locale": 0}',
                '{"locale": false}',
                '{"locale": []}',
                "[]",
            ):
                cfg.preferences_file.write_text(bad_payload, encoding="utf-8")
                with self.assertLogs("idat_sync.ui.preferences", level="WARNING"):
                    app_unsupported = self._make_app(cfg)
                assert not app_unsupported.get_state()["locale"]

    def test_invalid_and_non_string_set_locale_is_ignored(self):
        """Ignore unsupported and non-string/unhashable values without raising."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = self._make_config(Path(tmpdir))
            window = MagicMock()
            app = self._make_app(cfg, window=window)
            window.reset_mock()

            with patch.object(Path, "write_text") as write_mock:
                for invalid in ("fr", "", None, 123, ["es"], {"locale": "es"}):
                    app.set_locale(invalid)  # type: ignore[arg-type]

            assert not app.locale
            write_mock.assert_not_called()
            window.evaluate_js.assert_not_called()

    def test_persist_and_reload_theme_and_sync_folder(self):
        """Persist theme via _JsApi.set_theme and sync_folder via set_sync_folder."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = self._make_config(Path(tmpdir))
            window = MagicMock()
            app = self._make_app(cfg, window=window)
            window.reset_mock()

            js_api = app_module._JsApi(app)  # noqa: SLF001  # pylint: disable=protected-access
            js_api.set_locale("es")
            js_api.set_theme("dark")
            js_api.set_download_recordings(False)
            app.set_sync_folder("  /path/Educación  ")

            assert app.get_state()["theme"] == "dark"
            assert app.get_state()["download_recordings"] is False
            assert app.sync_folder == "/path/Educación"
            assert json.loads(cfg.preferences_file.read_text(encoding="utf-8")) == {
                "sync_folder": "/path/Educación",
                "theme": "dark",
                "locale": "es",
                "download_recordings": False,
            }
            assert window.evaluate_js.call_count == 3  # set_locale + set_theme + set_download_recordings

            reloaded = self._make_app(cfg)
            assert reloaded.locale == "es"
            assert reloaded.theme == "dark"
            assert reloaded.sync_folder == "/path/Educación"
            assert reloaded.download_recordings is False
            assert reloaded.get_state()["theme"] == "dark"
            assert reloaded.get_state()["download_recordings"] is False

    def test_invalid_theme_and_sync_folder_are_ignored(self):
        """Ignore unsupported themes, blank/non-string sync_folder, and non-bool download_recordings."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = self._make_config(Path(tmpdir))
            window = MagicMock()
            app = self._make_app(cfg, window=window)
            window.reset_mock()

            with patch.object(Path, "write_text") as write_mock:
                for invalid_theme in ("sepia", "", None, 123, ["dark"]):
                    app.set_theme(invalid_theme)  # type: ignore[arg-type]
                for invalid_folder in ("", "   ", None, 123):
                    app.set_sync_folder(invalid_folder)  # type: ignore[arg-type]
                for invalid_rec in (0, 1, "false", None):
                    app.set_download_recordings(invalid_rec)  # type: ignore[arg-type]

            assert not app.theme
            assert not app.sync_folder
            assert app.download_recordings is True
            write_mock.assert_not_called()
            window.evaluate_js.assert_not_called()

    def test_write_oserror_logs_warning_and_updates_in_memory(self):
        """Log warning on write OSError and update locale/theme/download_recordings in memory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = self._make_config(Path(tmpdir))
            window = MagicMock()
            app = self._make_app(cfg, window=window)
            window.reset_mock()
            with (
                patch.object(Path, "write_text", side_effect=OSError("disk full")),
                self.assertLogs("idat_sync.ui.preferences", level="WARNING"),
            ):
                app.set_locale("es")
                app.set_theme("dark")
                app.set_download_recordings(False)

            assert app.get_state()["locale"] == "es"
            assert app.get_state()["theme"] == "dark"
            assert app.get_state()["download_recordings"] is False
            assert app.active_frame is not None
            assert not app.active_frame.error
            assert window.evaluate_js.call_count == 3

    def test_sync_folder_restored_across_restart_and_logout(self):
        """SyncFrame restores sync_folder across restart and do_logout()."""
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            cfg = self._make_config(root)
            cfg.session_file.write_text(json.dumps(_CREDS), encoding="utf-8")

            app = self._make_app(cfg, window=MagicMock())
            assert isinstance(app.active_frame, SyncFrame)
            app.set_locale("es")
            app.set_theme("dark")
            app.set_download_recordings(False)
            app.active_frame.set_folder_path(str(root / "Cursos"))
            assert app.sync_folder == str(root / "Cursos")

            # Restart MainApp with existing credentials
            restarted = self._make_app(cfg, window=MagicMock())
            assert isinstance(restarted.active_frame, SyncFrame)
            assert restarted.active_frame.folder_path == str(root / "Cursos")
            assert restarted.get_state()["folder_path"] == str(root / "Cursos")
            assert restarted.download_recordings is False

            # Logout must preserve sync_folder, theme, locale, and download_recordings
            asyncio.run(restarted.active_frame.do_logout())
            assert restarted.sync_folder == str(root / "Cursos")
            assert restarted.theme == "dark"
            assert restarted.locale == "es"
            assert restarted.download_recordings is False
            assert json.loads(cfg.preferences_file.read_text(encoding="utf-8")) == {
                "sync_folder": str(root / "Cursos"),
                "theme": "dark",
                "locale": "es",
                "download_recordings": False,
            }

            # Re-authenticate and switch back to SyncFrame
            cfg.session_file.write_text(json.dumps(_CREDS), encoding="utf-8")
            restarted.switch_to_sync()
            assert isinstance(restarted.active_frame, SyncFrame)
            assert restarted.active_frame.folder_path == str(root / "Cursos")


class TestUiErrorMessages(unittest.TestCase):
    """Test structured UiMessage formatting and LoginFrame error_msg."""

    def test_format_ui_error_message_and_pair_cover_all_variants(self):
        """Map every IDATSyncError variant to its expected English + UiMessage pair."""
        cases = [
            (AuthenticationError("mfa", reason="mfa"), ui_message("auth_mfa")),
            (AuthenticationError("to", reason="timeout"), ui_message("auth_timeout")),
            (
                AuthenticationError("sp", reason="sharepoint"),
                ui_message("auth_sharepoint"),
            ),
            (
                AuthenticationError("cred", reason="credentials"),
                ui_message("auth_credentials"),
            ),
            (
                CredentialsExpiredError("exp", service="Moodle"),
                ui_message("credentials_expired", params={"service": "Moodle"}),
            ),
            (CredentialsExpiredError("exp"), ui_message("credentials_expired")),
            (CredentialStoreError("cs"), ui_message("credential_store_error")),
            (FileSystemError("w", operation="write"), ui_message("fs_write_error")),
            (FileSystemError("r", operation="access"), ui_message("fs_read_error")),
            (
                RemoteServiceError("http", service="Moodle", status_code=500),
                ui_message(
                    "remote_http_error",
                    params={"status_code": 500, "service": "Moodle"},
                ),
            ),
            (
                RemoteServiceError("http", status_code=503),
                ui_message("remote_http_error", params={"status_code": 503}),
            ),
            (
                RemoteServiceError("net", service="SharePoint", is_network=True),
                ui_message("remote_network_error", params={"service": "SharePoint"}),
            ),
            (
                RemoteServiceError("net", is_network=True),
                ui_message("remote_network_error"),
            ),
            (
                RemoteServiceError("svc", service="Moodle"),
                ui_message("remote_service_error", params={"service": "Moodle"}),
            ),
            (RemoteServiceError("svc"), ui_message("remote_service_error")),
            (IDATSyncError("boom"), ui_message("unexpected_sync_error")),
        ]
        for exc, expected in cases:
            text, msg = format_ui_error_pair(exc)
            assert text == format_ui_error(exc)
            assert msg == expected
            assert format_ui_error_message(exc) == expected

    def test_login_frame_emits_error_msg_on_init_logout_failure(self):
        """LoginFrame.__init__ pairs English error with error_msg on logout failure."""
        app = MagicMock(spec=app_module.MainApp)
        auth = MagicMock(spec=AuthService)
        auth.logout.side_effect = CredentialStoreError("cannot clear")
        frame = LoginFrame(app, auth)
        state = frame.to_dict()
        assert state["error"] == "Could not update stored credentials"
        assert state["error_msg"] == {"code": "credential_store_error"}

    def test_login_frame_emits_error_msg_on_do_login_error(self):
        """LoginFrame.do_login pairs English error with structured error_msg."""
        app = MagicMock(spec=app_module.MainApp)
        auth = MagicMock(spec=AuthService)
        auth.login = AsyncMock(side_effect=AuthenticationError("to", reason="timeout"))
        frame = LoginFrame(app, auth)
        asyncio.run(frame.do_login("u", "p"))
        state = frame.to_dict()
        assert state["error"] == "Sign-in timed out — try again"
        assert state["error_msg"] == {"code": "auth_timeout"}


class TestSyncFrameMessages(unittest.TestCase):
    """Test additive status_msg and error_msg through public SyncFrame seams."""

    def _make_frame(self, tmpdir: str) -> tuple[SyncFrame, MagicMock]:
        app = MagicMock(spec=app_module.MainApp)
        cfg = SyncConfig(
            session_file=Path(tmpdir) / "session.json",
            preferences_file=Path(tmpdir) / "preferences.json",
            log_file=Path(tmpdir) / "log.err",
        )
        return SyncFrame(app, _CREDS, cfg), app

    def _make_service(
        self,
        courses: list[Course],
        sync_fn: Any = None,
    ) -> MagicMock:
        service = MagicMock(spec=IDATSync)
        service.list_courses = AsyncMock(return_value=courses)
        service.aclose = AsyncMock()
        if sync_fn is not None:
            service.sync_courses = sync_fn
        return service

    def test_initial_and_loaded_courses_emit_status_msg(self):
        """SyncFrame emits loading_courses initially and loaded_courses after load."""
        with tempfile.TemporaryDirectory() as tmpdir:
            frame, _ = self._make_frame(tmpdir)
            init_state = frame.to_dict()
            assert init_state["status"] == "Loading courses..."
            assert init_state["status_msg"] == {"code": "loading_courses"}

            service = self._make_service([Course(id=1, name="Course 1")])
            with patch(
                "idat_sync.ui.sync_frame.create_sync_service",
                new=AsyncMock(return_value=service),
            ):
                asyncio.run(frame.load_idat_sync(_CREDS))

            loaded = frame.to_dict()
            assert loaded["status"] == "Loaded 1 courses."
            assert loaded["status_msg"] == {
                "code": "loaded_courses",
                "params": {"count": 1},
            }

    def test_load_error_composes_with_log_hint_and_sync_error(self):
        """load_idat_sync composes recursive with_log_hint and sync_error messages."""
        with tempfile.TemporaryDirectory() as tmpdir:
            frame, _ = self._make_frame(tmpdir)
            err = RemoteServiceError("boom", service="Moodle", status_code=500)
            with patch(
                "idat_sync.ui.sync_frame.create_sync_service",
                new=AsyncMock(side_effect=err),
            ):
                asyncio.run(frame.load_idat_sync(_CREDS))

            state = frame.to_dict()
            expected_err = "Moodle error (HTTP 500). Check log.err for details."
            assert state["error"] == expected_err
            assert state["error_msg"] == {
                "code": "with_log_hint",
                "params": {"log_file": "log.err"},
                "cause": {
                    "code": "remote_http_error",
                    "params": {"status_code": 500, "service": "Moodle"},
                },
            }
            assert state["status"] == "Sync error: Moodle error (HTTP 500)"
            assert state["status_msg"] == {
                "code": "sync_error",
                "cause": {
                    "code": "remote_http_error",
                    "params": {"status_code": 500, "service": "Moodle"},
                },
            }

    def test_credentials_expired_emits_credentials_expired_status(self):
        """CredentialsExpiredError emits credentials_expired_status without log hint."""
        with tempfile.TemporaryDirectory() as tmpdir:
            frame, _ = self._make_frame(tmpdir)
            err = CredentialsExpiredError("expired", service="Moodle")
            with patch(
                "idat_sync.ui.sync_frame.create_sync_service",
                new=AsyncMock(side_effect=err),
            ):
                asyncio.run(frame.load_idat_sync(_CREDS))

            state = frame.to_dict()
            assert state["auth_expired"] is True
            assert state["error"] == "Moodle credentials expired — sign in again"
            assert state["error_msg"] == {
                "code": "credentials_expired",
                "params": {"service": "Moodle"},
            }
            assert state["status"] == "Credentials expired. Sign in again."
            assert state["status_msg"] == {"code": "credentials_expired_status"}

    def test_clean_sync_emits_lifecycle_status_msgs_and_sync_done(self):
        """do_sync emits starting_sync, fetching_course, downloading_file, sync_done."""
        with tempfile.TemporaryDirectory() as tmpdir:
            frame, app = self._make_frame(tmpdir)
            course = Course(id=1, name="Algorithms")
            target = Path(tmpdir) / "Algorithms" / "notes.pdf"

            observed_status_msgs: list[dict[str, Any] | None] = []
            app.push_state.side_effect = lambda: observed_status_msgs.append(
                frame.to_dict()["status_msg"]
            )

            async def clean_sync(_root, _courses, **_kwargs):
                yield CourseSyncStarted(course, Path(tmpdir) / course.name)
                yield CourseFileDiscovered(course, target, ContentSyncState.NEW)
                yield CourseDiscoveryCompleted(course, 0, 1)
                yield TaskDownloadStarted(target)
                yield TaskDownloadCompleted(target)
                yield CourseSyncCompleted(course=course, error=None)

            service = self._make_service([course], clean_sync)
            with patch(
                "idat_sync.ui.sync_frame.create_sync_service",
                new=AsyncMock(return_value=service),
            ):
                asyncio.run(frame.load_idat_sync(_CREDS))
                frame.set_folder_path(tmpdir)
                observed_status_msgs.clear()
                asyncio.run(frame.do_sync())

            assert {"code": "starting_sync"} in observed_status_msgs
            assert {
                "code": "fetching_course",
                "params": {"course": "Algorithms"},
            } in observed_status_msgs
            assert {
                "code": "downloading_file",
                "params": {"file": "notes.pdf"},
            } in observed_status_msgs

            state = frame.to_dict()
            assert state["status"] == "Sync done."
            assert state["status_msg"] == {"code": "sync_done"}

    def test_failed_download_emits_tree_activity_files_failed_and_completed_with_errors(
        self,
    ):
        """TaskDownloadFailed populates error_msg on tree, activity, and summary."""
        with tempfile.TemporaryDirectory() as tmpdir:
            frame, _ = self._make_frame(tmpdir)
            course = Course(id=1, name="Course 1")
            target = Path(tmpdir) / "file.pdf"
            dl_err = FileSystemError("disk full", operation="write")

            async def failing_sync(_root, _courses, **_kwargs):
                yield CourseSyncStarted(course, Path(tmpdir))
                yield CourseFileDiscovered(course, target, ContentSyncState.NEW)
                yield CourseDiscoveryCompleted(course, 0, 1)
                yield TaskDownloadStarted(target)
                yield TaskDownloadFailed(path=target, error=dl_err)
                yield CourseSyncCompleted(course=course, error=dl_err)

            service = self._make_service([course], failing_sync)
            with patch(
                "idat_sync.ui.sync_frame.create_sync_service",
                new=AsyncMock(return_value=service),
            ):
                asyncio.run(frame.load_idat_sync(_CREDS))
                frame.set_folder_path(tmpdir)
                asyncio.run(frame.do_sync())

            state = frame.to_dict()
            failed = state["activity"]["failed"]
            assert len(failed) == 1
            assert failed[0]["error"] == "Could not save file to disk"
            assert failed[0]["error_msg"] == {"code": "fs_write_error"}
            file_node = state["courses"][0]["children"][0]
            assert file_node["error"] == "Could not save file to disk"
            assert file_node["error_msg"] == {"code": "fs_write_error"}
            assert (
                state["error"]
                == "1 file failed to download. Check log.err for details."
            )
            assert state["error_msg"] == {
                "code": "with_log_hint",
                "params": {"log_file": "log.err"},
                "cause": {"code": "files_failed", "params": {"count": 1}},
            }
            assert state["status"] == "Sync completed with errors."
            assert state["status_msg"] == {"code": "sync_completed_with_errors"}

    def test_cancel_sync_emits_sync_cancelled_status_msg(self):
        """Calling cancel_sync during do_sync emits sync_cancelled."""

        async def exercise() -> None:
            with tempfile.TemporaryDirectory() as tmpdir:
                frame, _ = self._make_frame(tmpdir)
                course = Course(id=1, name="Course 1")
                started = asyncio.Event()

                async def slow_sync(_root, _courses, **_kwargs):
                    started.set()
                    await asyncio.Future()
                    yield  # pragma: no cover

                service = self._make_service([course], slow_sync)
                with patch(
                    "idat_sync.ui.sync_frame.create_sync_service",
                    new=AsyncMock(return_value=service),
                ):
                    await frame.load_idat_sync(_CREDS)
                    frame.set_folder_path(tmpdir)
                    task = asyncio.create_task(frame.do_sync())
                    await asyncio.wait_for(started.wait(), timeout=2.0)
                    frame.cancel_sync()
                    await task

                state = frame.to_dict()
                assert state["status"] == "Sync cancelled."
                assert state["status_msg"] == {"code": "sync_cancelled"}

        asyncio.run(exercise())

    def test_open_file_oserror_emits_open_file_error_msg(self):
        """open_file failure emits open_file_error error_msg alongside English error."""
        with tempfile.TemporaryDirectory() as tmpdir:
            frame, _ = self._make_frame(tmpdir)
            course = Course(id=1, name="Course 1")
            target = Path(tmpdir) / "missing.pdf"

            async def done_sync(_root, _courses, **_kwargs):
                yield CourseSyncStarted(course, Path(tmpdir))
                yield CourseFileDiscovered(course, target, ContentSyncState.NEW)
                yield CourseDiscoveryCompleted(course, 0, 1)
                yield TaskDownloadStarted(target)
                yield TaskDownloadCompleted(target)
                yield CourseSyncCompleted(course=course, error=None)

            service = self._make_service([course], done_sync)
            with patch(
                "idat_sync.ui.sync_frame.create_sync_service",
                new=AsyncMock(return_value=service),
            ):
                asyncio.run(frame.load_idat_sync(_CREDS))
                frame.set_folder_path(tmpdir)
                asyncio.run(frame.do_sync())

            file_id = frame.to_dict()["courses"][0]["children"][0]["id"]
            frame.open_file(file_id)

            state = frame.to_dict()
            assert state["error"] == "Could not open file"
            assert state["error_msg"] == {"code": "open_file_error"}

    def _make_tracked_sync_service(self) -> tuple[MagicMock, list[int]]:
        course = Course(id=1, name="Course 1")
        calls: list[int] = []

        async def track_sync(_root, _courses, **_kwargs):
            calls.append(1)
            yield CourseSyncCompleted(course=course, error=None)

        return self._make_service([course], track_sync), calls

    def test_desktop_sync_fails_fast_when_folder_missing(self):
        """Desktop do_sync and sync_course fail fast when sync_folder is missing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            cfg = SyncConfig(
                session_file=root / "session.json",
                preferences_file=root / "preferences.json",
                log_file=root / "log.err",
            )
            cfg.session_file.write_text(json.dumps(_CREDS), encoding="utf-8")
            app = app_module.MainApp(cfg, window=MagicMock())
            self.addCleanup(app.loop.close)

            missing = root / "deleted_cursos"
            service, sync_calls = self._make_tracked_sync_service()
            frame = SyncFrame(app, _CREDS, cfg)
            with patch(
                "idat_sync.ui.sync_frame.create_sync_service",
                new=AsyncMock(return_value=service),
            ):
                asyncio.run(frame.load_idat_sync(_CREDS))
                frame.set_folder_path(str(missing))
                rows_before = frame.to_dict()["courses"]

                with patch("idat_sync.ui.sync_frame.is_android", return_value=False):
                    asyncio.run(frame.do_sync())
                    assert not sync_calls
                    assert not missing.exists()
                    assert frame.to_dict()["courses"] == rows_before
                    assert (
                        frame.error
                        == "Could not access local folder. Check log.err for details."
                    )
                    assert frame.error_msg == {
                        "code": "with_log_hint",
                        "params": {"log_file": "log.err"},
                        "cause": {"code": "fs_read_error"},
                    }

                    asyncio.run(frame.sync_course(1))
                    assert not sync_calls
                    assert frame.folder_path == str(missing)
                    assert json.loads(
                        cfg.preferences_file.read_text(encoding="utf-8")
                    )["sync_folder"] == str(missing)

    def test_desktop_sync_fails_fast_on_is_dir_oserror(self):
        """Desktop pre-check catches OSError from Path.is_dir() and fails fast."""
        with tempfile.TemporaryDirectory() as tmpdir:
            frame, _ = self._make_frame(tmpdir)
            service, sync_calls = self._make_tracked_sync_service()
            with patch(
                "idat_sync.ui.sync_frame.create_sync_service",
                new=AsyncMock(return_value=service),
            ):
                asyncio.run(frame.load_idat_sync(_CREDS))
                frame.set_folder_path(tmpdir)
                with (
                    patch("idat_sync.ui.sync_frame.is_android", return_value=False),
                    patch.object(Path, "is_dir", side_effect=OSError("unmounted")),
                ):
                    asyncio.run(frame.do_sync())
            assert not sync_calls
            assert frame.error_msg == {
                "code": "with_log_hint",
                "params": {"log_file": "log.err"},
                "cause": {"code": "fs_read_error"},
            }

    def test_android_sync_skips_missing_folder_precheck(self):
        """Android skips desktop is_dir() pre-check and proceeds to sync_courses()."""
        with tempfile.TemporaryDirectory() as tmpdir:
            frame, _ = self._make_frame(tmpdir)
            service, sync_calls = self._make_tracked_sync_service()
            with patch(
                "idat_sync.ui.sync_frame.create_sync_service",
                new=AsyncMock(return_value=service),
            ):
                asyncio.run(frame.load_idat_sync(_CREDS))
                frame.set_folder_path(str(Path(tmpdir) / "Download" / "idat-sync"))
                with patch("idat_sync.ui.sync_frame.is_android", return_value=True):
                    asyncio.run(frame.do_sync())
            assert len(sync_calls) == 1
            assert not frame.error

    def test_desktop_sync_prevents_reentrant_calls_during_folder_check(self):
        """Concurrent do_sync calls during desktop is_dir() run sync_courses once."""

        async def exercise() -> None:
            with tempfile.TemporaryDirectory() as tmpdir:
                frame, _ = self._make_frame(tmpdir)
                service, sync_calls = self._make_tracked_sync_service()
                entered = asyncio.Event()
                release = asyncio.Event()
                loop = asyncio.get_running_loop()

                def slow_is_dir(_self: Path) -> bool:
                    loop.call_soon_threadsafe(entered.set)
                    fut = asyncio.run_coroutine_threadsafe(release.wait(), loop)
                    fut.result(timeout=2.0)
                    return True

                with patch(
                    "idat_sync.ui.sync_frame.create_sync_service",
                    new=AsyncMock(return_value=service),
                ):
                    await frame.load_idat_sync(_CREDS)
                    frame.set_folder_path(tmpdir)
                    with (
                        patch("idat_sync.ui.sync_frame.is_android", return_value=False),
                        patch.object(Path, "is_dir", slow_is_dir),
                    ):
                        first = asyncio.create_task(frame.do_sync())
                        await asyncio.wait_for(entered.wait(), timeout=2.0)
                        second = asyncio.create_task(frame.do_sync())
                        await asyncio.sleep(0)
                        release.set()
                        await asyncio.gather(first, second)

                assert len(sync_calls) == 1

        asyncio.run(exercise())

    def test_course_tree_load_and_reset_local_files(self):
        """load_local_files populates Synced openable rows without polluting activity."""
        from idat_sync.domain.course import Course
        from idat_sync.ui.course_tree import CourseTree, RowStatus

        tree = CourseTree()
        course = Course(id=5, name="Diseño: UI/UX")
        tree.set_courses([course], {5})

        with tempfile.TemporaryDirectory() as tmp:
            from idat_sync.domain.path_utils import safe_filename

            root = Path(tmp)
            course_dir = root / safe_filename(course.name)
            file_path = course_dir / "S1" / "syllabus.pdf"
            file_path.parent.mkdir(parents=True)
            file_path.write_bytes(b"pdf")

            tree.load_local_files(root, {5: [file_path]})
            rows = tree.to_dict()
            assert len(rows) == 1
            assert rows[0]["status"] == RowStatus.IDLE
            children = rows[0]["children"]
            assert len(children) == 1
            assert children[0]["name"] == "S1"
            file_row = children[0]["children"][0]
            assert file_row["status"] == RowStatus.SYNCED
            assert tree.resolve_openable_file(file_row["id"]) == file_path
            act = tree.activity_to_dict()
            assert act["total_pending"] == 0
            assert act["skipped"] == 0

            tree.reset_local_files()
            rows_after = tree.to_dict()
            assert rows_after[0]["children"] == []
            assert rows_after[0]["status"] == RowStatus.IDLE
            assert tree.resolve_openable_file(file_row["id"]) is None

    def test_sync_frame_local_scan_on_load_and_folder_switch(self):
        """SyncFrame scans local courses on load and folder change, dropping stale scans."""
        from idat_sync.domain.course import Course
        from idat_sync.ui.sync_frame import SyncFrame

        async def exercise():
            with tempfile.TemporaryDirectory() as tmp:
                root1 = Path(tmp) / "f1"
                root2 = Path(tmp) / "f2"
                root1.mkdir()
                root2.mkdir()
                course = Course(id=1, name="Algebra")
                f1_file = root1 / "Algebra" / "a.pdf"
                f2_file = root2 / "Algebra" / "b.pdf"

                gate = asyncio.Event()
                scan_calls: list[Path] = []
                cleared: list[bool] = []

                async def fake_scan(root: Path, _courses):
                    scan_calls.append(Path(root))
                    if Path(root) == root1:
                        await gate.wait()
                        return {1: [f1_file]}
                    return {1: [f2_file]}

                mock_sync = MagicMock()
                mock_sync.list_courses = AsyncMock(return_value=[course])
                mock_sync.scan_local_courses = fake_scan
                mock_sync.clear_cached_tasks = lambda: cleared.append(True)
                mock_sync.aclose = AsyncMock()

                frame = SyncFrame(
                    app=MagicMock(),
                    credentials=MagicMock(),
                    config=MagicMock(),
                    folder_path=str(root1),
                )
                with patch(
                    "idat_sync.ui.sync_frame.create_sync_service",
                    AsyncMock(return_value=mock_sync),
                ):
                    load_task = asyncio.create_task(frame.load_idat_sync(MagicMock()))
                    await asyncio.sleep(0)
                    # Switch folder while first scan is still in flight
                    frame.set_folder_path(str(root2))
                    await asyncio.sleep(0)
                    gate.set()
                    await load_task
                    await asyncio.sleep(0)

                assert cleared == [True]
                rows = frame.course_tree.to_dict()
                assert len(rows[0]["children"]) == 1
                assert rows[0]["children"][0]["name"] == "b.pdf"
                assert frame.error == ""
                await frame.aclose()

        asyncio.run(exercise())

    def test_course_tree_refresh_merges_and_prunes_without_polluting_activity(self):
        """start_refresh/add_refreshed_file/finish_refresh merge on_disk files and prune stale remote-only files."""
        from idat_sync.domain.course import Course
        from idat_sync.domain.sync import ContentSyncState
        from idat_sync.ui.course_tree import CourseTree, RowStatus

        tree = CourseTree()
        course = Course(id=1, name="Algebra")
        tree.set_courses([course], {1})
        course_dir = Path("/tmp/Algebra")
        on_disk_path = course_dir / "S1" / "local.pdf"
        stale_remote_path = course_dir / "S1" / "stale.pdf"
        new_remote_path = course_dir / "S1" / "new.pdf"

        # 1. Load local file
        tree.load_local_files(Path("/tmp"), {1: [on_disk_path]})

        # 2. First refresh discovers stale_remote_path as NEW
        tree.start_refresh(1, course_dir)
        assert tree.to_dict()[0]["status"] == RowStatus.FETCHING
        tree.add_refreshed_file(1, stale_remote_path, ContentSyncState.NEW)
        tree.finish_refresh(1)
        assert tree.to_dict()[0]["status"] == RowStatus.IDLE

        # 3. Second refresh: on_disk_path is OUTDATED, new_remote_path is NEW, stale_remote_path is gone
        tree.start_refresh(1, course_dir)
        tree.add_refreshed_file(1, on_disk_path, ContentSyncState.OUTDATED)
        tree.add_refreshed_file(1, new_remote_path, ContentSyncState.NEW)
        tree.finish_refresh(1)

        rows = tree.to_dict()
        assert rows[0]["status"] == RowStatus.IDLE
        files = {f["name"]: f for f in rows[0]["children"][0]["children"]}
        assert set(files.keys()) == {"local.pdf", "new.pdf"}
        assert files["local.pdf"]["status"] == RowStatus.OUTDATED
        assert files["new.pdf"]["status"] == RowStatus.NEW
        assert tree.activity_to_dict()["total_pending"] == 0

    def test_sync_frame_refresh_course_concurrent_and_mutually_exclusive(self):
        """SyncFrame.refresh_course runs concurrently across courses and gates can_sync."""
        from idat_sync.application.events import (
            CourseDiscoveryCompleted,
            CourseFileDiscovered,
            CourseRefreshCompleted,
            CourseRefreshStarted,
        )
        from idat_sync.domain.course import Course
        from idat_sync.domain.sync import ContentSyncState
        from idat_sync.ui.sync_frame import SyncFrame

        async def exercise():
            with tempfile.TemporaryDirectory() as tmp:
                c1 = Course(id=1, name="Algebra")
                c2 = Course(id=2, name="Calculo")
                gate = asyncio.Event()
                entered = asyncio.Event()
                fetch_calls: list[int] = []

                async def fake_fetch(root: Path, course: Course):
                    fetch_calls.append(course.id)
                    cdir = Path(root) / course.name
                    yield CourseRefreshStarted(course, cdir)
                    if course.id == 1:
                        entered.set()
                        await gate.wait()
                    yield CourseFileDiscovered(course, cdir / "a.pdf", ContentSyncState.NEW)
                    yield CourseDiscoveryCompleted(course, 0, 1)
                    yield CourseRefreshCompleted(course)

                mock_sync = MagicMock()
                mock_sync.list_courses = AsyncMock(return_value=[c1, c2])
                mock_sync.scan_local_courses = AsyncMock(return_value={1: [], 2: []})
                mock_sync.fetch_course_contents = fake_fetch
                mock_sync.aclose = AsyncMock()

                frame = SyncFrame(
                    app=MagicMock(),
                    credentials=MagicMock(),
                    config=MagicMock(),
                    folder_path=tmp,
                )
                with (
                    patch(
                        "idat_sync.ui.sync_frame.create_sync_service",
                        AsyncMock(return_value=mock_sync),
                    ),
                    patch("idat_sync.ui.sync_frame.is_android", return_value=False),
                ):
                    await frame.load_idat_sync(MagicMock())
                    t1 = asyncio.create_task(frame.refresh_course(1))
                    await asyncio.wait_for(entered.wait(), timeout=2.0)
                    assert frame.can_sync is False
                    assert frame.has_active_tasks is True
                    # Duplicate refresh on course 1 is ignored, course 2 runs concurrently
                    await frame.refresh_course(1)
                    await frame.refresh_course(2)
                    assert set(fetch_calls) == {1, 2}
                    gate.set()
                    await t1
                    assert frame.can_sync is True
                    assert frame.has_active_tasks is False
                await frame.aclose()

        asyncio.run(exercise())

    def test_course_tree_resolve_downloadable_file_and_activity_isolation(self):
        """resolve_downloadable_file, _activity_file_paths, and course Completed transition."""
        from idat_sync.application.events import TaskDownloadCompleted, TaskDownloadStarted
        from idat_sync.domain.course import Course
        from idat_sync.domain.sync import ContentSyncState
        from idat_sync.ui.course_tree import CourseTree, RowStatus

        tree = CourseTree()
        course = Course(id=1, name="Algebra")
        tree.set_courses([course], {1})
        cdir = Path("/tmp/Algebra")
        p1 = cdir / "S1" / "a.pdf"
        p2 = cdir / "S1" / "b.pdf"

        tree.start_refresh(1, cdir)
        tree.add_refreshed_file(1, p1, ContentSyncState.NEW)
        tree.add_refreshed_file(1, p2, ContentSyncState.NEW)
        tree.finish_refresh(1)

        files = {f["name"]: f for f in tree.to_dict()[0]["children"][0]["children"]}
        f1_id = files["a.pdf"]["id"]
        assert tree.resolve_downloadable_file(f1_id) == (1, p1)

        # Start individual download for p1; p2 should NOT appear in activity queued!
        tree.set_file_status(p1, RowStatus.DOWNLOADING)
        act = tree.activity_to_dict()
        assert len(act["downloading"]) == 1
        assert act["queued"] == []

        tree.set_file_status(p1, RowStatus.COMPLETED)
        assert tree.resolve_downloadable_file(f1_id) is None
        assert tree.to_dict()[0]["status"] == RowStatus.IDLE

        # Download p2 -> last pending file finishes -> course transitions to COMPLETED
        tree.set_file_status(p2, RowStatus.DOWNLOADING)
        tree.set_file_status(p2, RowStatus.COMPLETED)
        assert tree.to_dict()[0]["status"] == RowStatus.COMPLETED

    def test_sync_frame_download_item_concurrent_and_error_isolation(self):
        """SyncFrame.download_item runs concurrently, isolates row errors, and exposes state in to_dict()."""
        from idat_sync.application.events import (
            TaskDownloadCompleted,
            TaskDownloadFailed,
            TaskDownloadStarted,
        )
        from idat_sync.application.exceptions import RemoteServiceError
        from idat_sync.domain.course import Course
        from idat_sync.domain.sync import ContentSyncState
        from idat_sync.ui.sync_frame import SyncFrame

        async def exercise():
            with tempfile.TemporaryDirectory() as tmp:
                c1 = Course(id=1, name="Algebra")
                cdir = Path(tmp) / "Algebra"
                p1 = cdir / "S1" / "a.pdf"
                p2 = cdir / "S1" / "b.pdf"

                async def fake_dl(path: Path):
                    yield TaskDownloadStarted(path)
                    if path == p1:
                        yield TaskDownloadCompleted(path)
                    else:
                        yield TaskDownloadFailed(path, RemoteServiceError("502"))

                mock_sync = MagicMock()
                mock_sync.list_courses = AsyncMock(return_value=[c1])
                mock_sync.scan_local_courses = AsyncMock(return_value={1: []})
                mock_sync.has_cached_task = MagicMock(return_value=True)
                mock_sync.download_item = fake_dl
                mock_sync.aclose = AsyncMock()

                frame = SyncFrame(
                    app=MagicMock(),
                    credentials=MagicMock(),
                    config=MagicMock(),
                    folder_path=tmp,
                )
                with (
                    patch(
                        "idat_sync.ui.sync_frame.create_sync_service",
                        AsyncMock(return_value=mock_sync),
                    ),
                    patch("idat_sync.ui.sync_frame.is_android", return_value=False),
                ):
                    await frame.load_idat_sync(MagicMock())
                    frame.course_tree.start_refresh(1, cdir)
                    frame.course_tree.add_refreshed_file(1, p1, ContentSyncState.NEW)
                    frame.course_tree.add_refreshed_file(1, p2, ContentSyncState.NEW)
                    frame.course_tree.finish_refresh(1)
                    files = {
                        f["name"]: f["id"]
                        for f in frame.course_tree.to_dict()[0]["children"][0]["children"]
                    }
                    state = frame.to_dict()
                    assert state["can_download"] is True
                    assert state["has_active_tasks"] is False
                    assert state["refreshing_course_ids"] == []
                    assert state["bulk_sync_course_ids"] == []

                    await asyncio.gather(
                        frame.download_item(files["a.pdf"]),
                        frame.download_item(files["b.pdf"]),
                    )
                    assert frame.error == ""
                await frame.aclose()

        asyncio.run(exercise())

    def test_course_tree_reset_local_files_empty_refresh_and_on_disk_completion(self):
        """reset_local_files keeps IDLE courses out of SYNCING; empty refresh ends SYNCED."""
        from idat_sync.domain.course import Course
        from idat_sync.domain.sync import ContentSyncState
        from idat_sync.ui.course_tree import CourseTree, RowStatus

        tree = CourseTree()
        course = Course(id=1, name="Algebra")
        tree.set_courses([course], {1})
        cdir = Path("/tmp/Algebra")
        p1 = cdir / "a.pdf"
        p2 = cdir / "b.pdf"

        tree.reset_local_files()
        tree.start_refresh(1, cdir)
        tree.finish_refresh(1)
        assert tree.to_dict()[0]["status"] == RowStatus.SYNCED

        tree.start_refresh(1, cdir)
        tree.add_refreshed_file(1, p1, ContentSyncState.NEW)
        tree.add_refreshed_file(1, p2, ContentSyncState.NEW)
        tree.finish_refresh(1)
        assert tree.to_dict()[0]["status"] == RowStatus.IDLE

        tree.set_file_status(p1, RowStatus.DOWNLOADING)
        tree.set_file_status(p1, RowStatus.COMPLETED)
        assert tree.to_dict()[0]["status"] == RowStatus.IDLE
        # Subsequent refresh without p1 preserves p1 because on_disk=True
        tree.start_refresh(1, cdir)
        tree.add_refreshed_file(1, p2, ContentSyncState.NEW)
        tree.finish_refresh(1)
        names = {f["name"] for f in tree.to_dict()[0]["children"]}
        assert names == {"a.pdf", "b.pdf"}

    def test_sync_frame_concurrency_matrix_progress_and_error_formatting(self):
        """Bulk Sync on Course A allows Refresh/Download on Course B; progress uses push_progress."""
        from idat_sync.application.events import (
            CourseRefreshCompleted,
            CourseRefreshStarted,
            CourseSyncCompleted,
            CourseSyncStarted,
            TaskDownloadCompleted,
            TaskDownloadProgress,
            TaskDownloadStarted,
        )
        from idat_sync.application.ports import FileSystemError, RemoteServiceError
        from idat_sync.domain.course import Course
        from idat_sync.domain.sync import ContentSyncState
        from idat_sync.ui.sync_frame import SyncFrame

        async def exercise():
            with tempfile.TemporaryDirectory() as tmp:
                c1 = Course(id=1, name="Algebra", category="2026-I")
                c2 = Course(id=2, name="Calculo", category="2026-I")
                c2_dir = Path(tmp) / "Calculo"
                p2 = c2_dir / "notes.pdf"

                sync_entered = asyncio.Event()
                sync_release = asyncio.Event()
                refreshed: list[int] = []

                async def fake_sync_courses(_root, courses, **_kwargs):
                    for c in courses:
                        yield CourseSyncStarted(c, Path(tmp) / c.name)
                        sync_entered.set()
                        await sync_release.wait()
                        yield CourseSyncCompleted(c)

                async def fake_fetch(root: Path, course: Course):
                    refreshed.append(course.id)
                    cdir = Path(root) / course.name
                    yield CourseRefreshStarted(course, cdir)
                    if course.id == 2:
                        yield CourseRefreshCompleted(course, RemoteServiceError("boom"))
                    else:
                        yield CourseRefreshCompleted(course)

                async def fake_dl(path: Path):
                    yield TaskDownloadStarted(path)
                    yield TaskDownloadProgress(path, 50, 100)
                    yield TaskDownloadCompleted(path)

                mock_sync = MagicMock()
                mock_sync.list_courses = AsyncMock(return_value=[c1, c2])
                mock_sync.scan_local_courses = AsyncMock(
                    side_effect=FileSystemError("unreadable")
                )
                mock_sync.sync_courses = fake_sync_courses
                mock_sync.fetch_course_contents = fake_fetch
                mock_sync.has_cached_task = MagicMock(return_value=True)
                mock_sync.download_item = fake_dl
                mock_sync.aclose = AsyncMock()

                app = MagicMock()
                cfg = MagicMock()
                cfg.log_file = Path("idat_sync.log")
                frame = SyncFrame(
                    app=app, credentials=MagicMock(), config=cfg, folder_path=tmp
                )
                with (
                    patch(
                        "idat_sync.ui.sync_frame.create_sync_service",
                        AsyncMock(return_value=mock_sync),
                    ),
                    patch("idat_sync.ui.sync_frame.is_android", return_value=False),
                ):
                    await frame.load_idat_sync(MagicMock())
                    # FileSystemError during local scan is silently ignored
                    assert frame.error == ""
                    assert frame.in_progress_ids == {1, 2}

                    # Pre-populate Course B file to test download_item during Course A bulk sync
                    frame.course_tree.start_refresh(2, c2_dir)
                    frame.course_tree.add_refreshed_file(2, p2, ContentSyncState.NEW)
                    frame.course_tree.finish_refresh(2)
                    p2_id = frame.course_tree.to_dict()[1]["children"][0]["id"]

                    sync_task = asyncio.create_task(frame.sync_course(1))
                    await asyncio.wait_for(sync_entered.wait(), timeout=2.0)
                    assert frame.to_dict()["bulk_sync_course_ids"] == [1]

                    # Course A refresh blocked; Course B download & refresh allowed
                    await frame.refresh_course(1)
                    assert refreshed == []
                    await frame.download_item(p2_id)
                    app.push_progress.assert_called_once()
                    await frame.refresh_course(2)
                    assert refreshed == [2]
                    assert frame.error_msg is not None
                    assert frame.error_msg["code"] == "with_log_hint"

                    # do_logout is blocked while has_active_tasks is True
                    await frame.do_logout()
                    app.switch_to_login.assert_not_called()

                    sync_release.set()
                    await sync_task
                    assert frame.to_dict()["bulk_sync_course_ids"] == []
                await frame.aclose()

        asyncio.run(exercise())

    def test_sync_frame_credentials_expired_global_abort_and_aclose(self):
        """CredentialsExpiredError cancels sibling tasks and sets formatted error; aclose cancels all."""
        from idat_sync.application.events import CourseRefreshStarted
        from idat_sync.application.ports import CredentialsExpiredError
        from idat_sync.domain.course import Course
        from idat_sync.ui.sync_frame import SyncFrame

        async def exercise():
            with tempfile.TemporaryDirectory() as tmp:
                c1 = Course(id=1, name="Algebra")
                c2 = Course(id=2, name="Calculo")
                c1_entered = asyncio.Event()
                c1_cancelled = False

                async def fake_fetch(root: Path, course: Course):
                    nonlocal c1_cancelled
                    cdir = Path(root) / course.name
                    yield CourseRefreshStarted(course, cdir)
                    if course.id == 1:
                        c1_entered.set()
                        try:
                            await asyncio.Future()
                        except asyncio.CancelledError:
                            c1_cancelled = True
                            raise
                    raise CredentialsExpiredError("expired")

                mock_sync = MagicMock()
                mock_sync.list_courses = AsyncMock(return_value=[c1, c2])
                mock_sync.scan_local_courses = AsyncMock(return_value={1: [], 2: []})
                mock_sync.fetch_course_contents = fake_fetch
                mock_sync.aclose = AsyncMock()

                frame = SyncFrame(
                    app=MagicMock(),
                    credentials=MagicMock(),
                    config=MagicMock(),
                    folder_path=tmp,
                )
                with (
                    patch(
                        "idat_sync.ui.sync_frame.create_sync_service",
                        AsyncMock(return_value=mock_sync),
                    ),
                    patch("idat_sync.ui.sync_frame.is_android", return_value=False),
                ):
                    await frame.load_idat_sync(MagicMock())
                    t1 = asyncio.create_task(frame.refresh_course(1))
                    await asyncio.wait_for(c1_entered.wait(), timeout=2.0)
                    await frame.refresh_course(2)
                    with self.assertRaises(asyncio.CancelledError):
                        await t1
                    assert c1_cancelled is True
                    assert frame.auth_expired is True
                    assert frame.error_msg is not None
                    assert frame.error_msg["code"] == "credentials_expired"
                await frame.aclose()

        asyncio.run(exercise())

    def test_sync_frame_restores_fetching_status_after_downloads_drain_during_discovery(
        self,
    ):
        """Restore fetching_course status if downloads finish before discovery ends."""

        async def exercise():
            with tempfile.TemporaryDirectory() as tmp:
                c1 = Course(id=1, name="Interfaces 3")
                cdir = Path(tmp) / "Interfaces 3"
                p1 = cdir / "S1" / "t09.pdf"
                after_dl_status: dict[str, Any] = {}

                async def fake_sync_courses(_root, courses, **_kwargs):
                    c = courses[0]
                    yield CourseSyncStarted(c, cdir)
                    yield CourseFileDiscovered(c, p1, ContentSyncState.NEW)
                    yield TaskDownloadStarted(p1)
                    yield TaskDownloadCompleted(p1)
                    # Discovery still in flight after all known files finished
                    after_dl_status["status"] = frame.status
                    after_dl_status["status_msg"] = frame.status_msg
                    yield CourseDiscoveryCompleted(c, 0, 1)
                    yield CourseSyncCompleted(c)

                mock_sync = MagicMock()
                mock_sync.sync_courses = fake_sync_courses
                mock_sync.aclose = AsyncMock()

                frame = SyncFrame(
                    app=MagicMock(),
                    credentials=MagicMock(),
                    config=MagicMock(),
                    folder_path=tmp,
                )
                frame.idat_sync = mock_sync
                frame._populate_courses([c1])  # noqa: SLF001  # pylint: disable=protected-access
                with patch("idat_sync.ui.sync_frame.is_android", return_value=False):
                    await frame.sync_course(1)

                assert (
                    after_dl_status["status"] == "Fetching contents for Interfaces 3..."
                )
                assert after_dl_status["status_msg"] == {
                    "code": "fetching_course",
                    "params": {"course": "Interfaces 3"},
                }
                assert frame.status_msg == {"code": "sync_done"}
                await frame.aclose()

        asyncio.run(exercise())

    def test_sync_frame_refresh_course_emits_and_clears_fetching_status(self):
        """refresh_course sets fetching_course status and clears it when done."""

        async def exercise():
            with tempfile.TemporaryDirectory() as tmp:
                c1 = Course(id=1, name="Algebra")
                c2 = Course(id=2, name="Calculo")
                c1_started = asyncio.Event()
                c1_release = asyncio.Event()

                async def fake_fetch(root: Path, course: Course):
                    yield CourseRefreshStarted(course, Path(root) / course.name)
                    if course.id == 1:
                        c1_started.set()
                        await c1_release.wait()
                    yield CourseRefreshCompleted(course)

                mock_sync = MagicMock()
                mock_sync.list_courses = AsyncMock(return_value=[c1, c2])
                mock_sync.scan_local_courses = AsyncMock(return_value={1: [], 2: []})
                mock_sync.fetch_course_contents = fake_fetch
                mock_sync.aclose = AsyncMock()

                frame = SyncFrame(
                    app=MagicMock(),
                    credentials=MagicMock(),
                    config=MagicMock(),
                    folder_path=tmp,
                )
                with (
                    patch(
                        "idat_sync.ui.sync_frame.create_sync_service",
                        AsyncMock(return_value=mock_sync),
                    ),
                    patch("idat_sync.ui.sync_frame.is_android", return_value=False),
                ):
                    await frame.load_idat_sync(MagicMock())
                    t1 = asyncio.create_task(frame.refresh_course(1))
                    await asyncio.wait_for(c1_started.wait(), timeout=2.0)
                    assert frame.status == "Fetching contents for Algebra..."
                    assert frame.status_msg == {
                        "code": "fetching_course",
                        "params": {"course": "Algebra"},
                    }

                    # Course 2 finishes while course 1 is still refreshing
                    await frame.refresh_course(2)
                    assert frame.status == "Fetching contents for Algebra..."
                    assert frame.status_msg == {
                        "code": "fetching_course",
                        "params": {"course": "Algebra"},
                    }

                    c1_release.set()
                    await t1
                    assert frame.status == ""
                    assert frame.status_msg is None
                await frame.aclose()

        asyncio.run(exercise())


class TestCourseTreeDownloadRecordings(unittest.TestCase):
    """Test CourseTree unqueued recording handling and post-sync manual download completion."""

    def test_unqueued_recordings_excluded_from_progress_and_queued_and_safe_post_sync(
        self,
    ):
        """Unqueued New/Outdated files stay downloadable without inflating progress or Activity.queued."""
        tree = CourseTree()
        c1 = Course(id=1, name="Algebra")
        tree.set_courses([c1], {1})
        cdir = Path("/tmp/Algebra")
        tree.reset_for_sync([1])
        tree.start_course(1, cdir)

        moodle_new = cdir / "S1" / "notes.pdf"
        rec_synced = cdir / "Grabaciones" / "c1.mp4"
        rec_new = cdir / "Grabaciones" / "c2.mp4"
        rec_outdated = cdir / "Grabaciones" / "c3.mp4"

        tree.add_file(1, moodle_new, ContentSyncState.NEW, queued=True)
        tree.add_file(1, rec_synced, ContentSyncState.SYNCED, queued=False)
        tree.add_file(1, rec_new, ContentSyncState.NEW, queued=False)
        tree.add_file(1, rec_outdated, ContentSyncState.OUTDATED, queued=False)
        tree.finish_discovery(1)

        activity = tree.activity_to_dict()
        assert [item["name"] for item in activity["queued"]] == ["notes.pdf"]
        assert activity["skipped"] == 1

        # Moodle file completes -> course reaches 100% COMPLETED
        tree.set_file_status(moodle_new, RowStatus.DOWNLOADING)
        tree.set_file_status(moodle_new, RowStatus.COMPLETED)
        tree.set_course_status(1, RowStatus.COMPLETED)

        courses = tree.to_dict()
        assert courses[0]["status"] == RowStatus.COMPLETED
        assert courses[0]["progress"] == "100%"

        # Skipped recordings remain resolvable for manual download
        rec_new_id = "file:1:Grabaciones/c2.mp4"
        assert tree.resolve_downloadable_file(rec_new_id) == (1, rec_new)

        # Post-sync manual download transitions downloading -> finished without corrupting course
        tree.set_file_status(rec_new, RowStatus.DOWNLOADING)
        downloading_names = [i["name"] for i in tree.activity_to_dict()["downloading"]]
        assert downloading_names == ["c2.mp4"]

        tree.set_file_status(rec_new, RowStatus.COMPLETED)
        finished_names = [i["name"] for i in tree.activity_to_dict()["finished"]]
        assert "c2.mp4" in finished_names

        courses_after = tree.to_dict()
        assert courses_after[0]["status"] == RowStatus.COMPLETED
        assert courses_after[0]["progress"] == "100%"


class TestSyncFrameDownloadRecordings(unittest.TestCase):
    """Test SyncFrame snapshotting, event.queued forwarding, and post-sync recording downloads."""

    def test_sync_frame_snapshots_download_recordings_and_forwards_queued(self):
        """do_sync and sync_course snapshot app.download_recordings, forward queued, and support post-sync download_item."""

        async def exercise():
            with tempfile.TemporaryDirectory() as tmp:
                c1 = Course(id=1, name="Algebra")
                cdir = Path(tmp) / "Algebra"
                moodle_file = cdir / "S1" / "notes.pdf"
                rec_synced = cdir / "Grabaciones" / "c1.mp4"
                rec_new_1 = cdir / "Grabaciones" / "c2.mp4"
                rec_new_2 = cdir / "Grabaciones" / "c3.mp4"
                seen_flags: list[bool] = []
                mid_sync_toggled = False
                dl_started = asyncio.Event()
                dl_gate = asyncio.Event()

                async def fake_sync_courses(_root, courses, *, download_recordings=True):
                    seen_flags.append(download_recordings)
                    c = courses[0]
                    yield CourseSyncStarted(c, cdir)
                    yield CourseFileDiscovered(
                        c, moodle_file, ContentSyncState.NEW, queued=True
                    )
                    yield CourseFileDiscovered(
                        c, rec_synced, ContentSyncState.SYNCED, queued=False
                    )
                    yield CourseFileDiscovered(
                        c, rec_new_1, ContentSyncState.NEW, queued=False
                    )
                    yield CourseFileDiscovered(
                        c, rec_new_2, ContentSyncState.NEW, queued=False
                    )
                    yield CourseDiscoveryCompleted(c, 1, 3)
                    # Simulate mid-sync toggle by user
                    if not mid_sync_toggled:
                        app.download_recordings = True
                    yield TaskDownloadStarted(moodle_file)
                    yield TaskDownloadCompleted(moodle_file)
                    yield CourseSyncCompleted(c)

                async def fake_download_item(path: Path):
                    yield TaskDownloadStarted(path)
                    dl_started.set()
                    await dl_gate.wait()
                    yield TaskDownloadCompleted(path)

                mock_sync = MagicMock(spec=IDATSync)
                mock_sync.sync_courses = fake_sync_courses
                mock_sync.download_item = fake_download_item
                mock_sync.aclose = AsyncMock()

                app = MagicMock()
                app.download_recordings = False
                frame = SyncFrame(
                    app=app,
                    credentials=MagicMock(),
                    config=MagicMock(),
                    folder_path=tmp,
                )
                frame.idat_sync = mock_sync
                frame._populate_courses([c1])  # noqa: SLF001  # pylint: disable=protected-access

                with patch("idat_sync.ui.sync_frame.is_android", return_value=False):
                    await frame.do_sync()

                assert seen_flags == [False]
                activity = frame.course_tree.activity_to_dict()
                assert activity["queued"] == []
                assert activity["skipped"] == 1
                assert frame.course_tree.to_dict()[0]["status"] == RowStatus.COMPLETED
                assert frame.course_tree.to_dict()[0]["progress"] == "100%"

                # Post-sync manual download of skipped recording
                dl_task = asyncio.create_task(
                    frame.download_item("file:1:Grabaciones/c2.mp4")
                )
                await asyncio.wait_for(dl_started.wait(), timeout=2.0)
                downloading = frame.course_tree.activity_to_dict()["downloading"]
                assert [d["name"] for d in downloading] == ["c2.mp4"]
                dl_gate.set()
                await dl_task
                finished = frame.course_tree.activity_to_dict()["finished"]
                assert "c2.mp4" in [f["name"] for f in finished]
                assert frame.course_tree.to_dict()[0]["status"] == RowStatus.COMPLETED
                assert frame.course_tree.to_dict()[0]["progress"] == "100%"

                # Next sync_course picks up updated app.download_recordings (True)
                mid_sync_toggled = True
                with patch("idat_sync.ui.sync_frame.is_android", return_value=False):
                    await frame.sync_course(1)
                assert seen_flags == [False, True]

                # When app is None, defaults to True
                frame_no_app = SyncFrame(
                    app=None,
                    credentials=MagicMock(),
                    config=MagicMock(),
                    folder_path=tmp,
                )
                frame_no_app.idat_sync = mock_sync
                frame_no_app._populate_courses([c1])  # noqa: SLF001  # pylint: disable=protected-access
                with patch("idat_sync.ui.sync_frame.is_android", return_value=False):
                    await frame_no_app.sync_course(1)
                assert seen_flags == [False, True, True]

                await frame.aclose()
                await frame_no_app.aclose()

        asyncio.run(exercise())


if __name__ == "__main__":
    unittest.main()
