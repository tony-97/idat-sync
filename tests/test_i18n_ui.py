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
from idat_sync.ui.error_format import (
    format_ui_error,
    format_ui_error_message,
    format_ui_error_pair,
    ui_message,
)
from idat_sync.ui.login_frame import LoginFrame
from idat_sync.ui.preferences import save_locale
from idat_sync.ui.sync_frame import SyncFrame

if TYPE_CHECKING:
    from idat_sync.application.ports import Credentials

_CREDS: Credentials = {
    "token": "tok",
    "sharepoint_storage_state": {"cookies": []},
}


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
                "locale": "es"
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
                "{}",
                '{"locale": ""}',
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

            for invalid in ("fr", "", None, 123, ["es"], {"locale": "es"}):
                app.set_locale(invalid)  # type: ignore[arg-type]

            assert not app.locale
            assert not cfg.preferences_file.exists()
            window.evaluate_js.assert_not_called()

    def test_save_locale_ignores_invalid_locale(self):
        """save_locale refuses to persist unsupported values directly."""
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "preferences.json"
            with self.assertLogs("idat_sync.ui.preferences", level="WARNING"):
                save_locale(path, "fr")  # type: ignore[arg-type]
            assert not path.exists()

    def test_write_oserror_logs_warning_and_updates_in_memory(self):
        """Log warning on write OSError and update locale in memory."""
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

            assert app.get_state()["locale"] == "es"
            assert app.active_frame is not None
            assert not app.active_frame.error
            window.evaluate_js.assert_called_once()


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

            async def clean_sync(_root, _courses, *, refresh=False):
                _ = refresh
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

            async def failing_sync(_root, _courses, *, refresh=False):
                _ = refresh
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

                async def slow_sync(_root, _courses, *, refresh=False):
                    _ = refresh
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

            async def done_sync(_root, _courses, *, refresh=False):
                _ = refresh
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


if __name__ == "__main__":
    unittest.main()
