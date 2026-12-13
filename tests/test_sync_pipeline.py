"""Integration and unit tests for the sync pipeline, downloaders, and architecture."""
# pylint: disable=too-many-lines

import ast
import asyncio
import dataclasses
import inspect
import logging
import os
import platform
import shutil
import tempfile
import threading
import unittest
import urllib.error
from datetime import date
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch
from zoneinfo import ZoneInfo

from yt_dlp.utils import DownloadCancelled, DownloadError

from idat_sync.application import events as events_mod
from idat_sync.application import ports
from idat_sync.application import task_orchestrator as task_orchestrator_mod
from idat_sync.application.auth_service import AuthService
from idat_sync.application.course_repository import CourseRepository
from idat_sync.application.download_manager import DownloadManager
from idat_sync.application.events import (
    CourseDiscoveryCompleted,
    CourseFileDiscovered,
    CourseSyncCompleted,
    CourseSyncStarted,
    SyncEvent,
    TaskDownloadCompleted,
    TaskDownloadFailed,
    TaskDownloadProgress,
    TaskDownloadStarted,
)
from idat_sync.application.ports import (
    CourseGateway,
    CredentialsExpiredError,
    Downloader,
    DownloadTask,
    FileSystemError,
    FileSystemPort,
    IDATSyncError,
    RecordingGateway,
    RemoteServiceError,
    UrlContentStrategy,
)
from idat_sync.application.sync_service import IDATSync
from idat_sync.application.task_orchestrator import TaskChannel
from idat_sync.bootstrap import (
    configure_logging,
    create_auth_service,
    create_sync_service,
)
from idat_sync.config import SyncConfig
from idat_sync.domain import sync as domain_sync
from idat_sync.domain.content import (
    MoodleContent,
    RecordingContent,
    SharepointContent,
    StringContent,
)
from idat_sync.domain.course import (
    Assignment,
    Assignments,
    Course,
    CourseModule,
    CourseSection,
    ModuleContent,
)
from idat_sync.domain.path_utils import (
    WINDOWS_RESERVED,
    PathDisambiguator,
    safe_filename,
    safe_path_segment,
    safe_suffixed_segment,
)
from idat_sync.domain.sync import ContentSyncState, classify_content
from idat_sync.infrastructure.credential_store import JsonCredentialStore
from idat_sync.infrastructure.downloaders import (
    MoodleDownloader,
    RecordingDownloader,
    SharepointDownloader,
    StringDownloader,
)
from idat_sync.infrastructure.filesystem import (
    LocalFileSystemAdapter,
    windows_long_path,
)
from idat_sync.infrastructure.moodle_adapter import MoodleAdapter, MoodleTokenAdapter
from idat_sync.infrastructure.moodle_client import MoodleClient, MoodleTokenClient
from idat_sync.infrastructure.rate_limiter import AsyncRateLimiter
from idat_sync.infrastructure.sharepoint_adapter import SharepointApiAdapter
from idat_sync.infrastructure.sharepoint_auth import SharepointBrowserAuth
from idat_sync.infrastructure.sharepoint_client import SharepointClient
from idat_sync.ui.app import MainApp
from idat_sync.ui.login_frame import LoginFrame
from idat_sync.ui.sync_frame import SyncFrame
from tests.test_architecture import iter_module_imports, matches_prefix


def _collect_legacy_and_playwright_imports(
    src_root: Path,
) -> tuple[list[str], set[str]]:
    legacy_imports: list[str] = []
    playwright_importers: set[str] = set()
    for py_file in src_root.rglob("*.py"):
        rel_path = py_file.relative_to(src_root).as_posix()
        for lineno, name in iter_module_imports(py_file):
            if matches_prefix(
                name, ("idat_sync.utils", "idat_sync.infrastructure.auth")
            ):
                legacy_imports.append(f"{rel_path}:{lineno} imports {name}")
            if matches_prefix(name, ("playwright",)):
                playwright_importers.add(rel_path)
    return legacy_imports, playwright_importers


def _collect_downloader_imports(downloaders_path: Path) -> set[str]:
    tree = ast.parse(
        downloaders_path.read_text(encoding="utf-8"),
        filename=str(downloaders_path),
    )
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imports.add(node.module.split(".")[0])
            imports.update(alias.name for alias in node.names)
    return imports


def _collect_print_calls(src_root: Path) -> list[str]:
    calls: list[str] = []
    for py_file in src_root.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        calls.extend(
            f"{py_file.relative_to(src_root).as_posix()}:{node.lineno}"
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "print"
        )
    return calls


async def _consume_events(agen, events: list[SyncEvent]) -> None:
    async for event in agen:
        events.append(event)  # noqa: PERF401


class TestSyncPipeline(unittest.IsolatedAsyncioTestCase):  # pylint: disable=too-many-instance-attributes,too-many-public-methods
    """End-to-end and seam tests for synchronization, downloaders, and boundaries."""

    def setUp(self):
        """Initialize downloaders, filesystem adapter, manager, and orchestrator."""
        self.moodle_downloader = MoodleDownloader(client=MagicMock())
        self.string_downloader = StringDownloader()
        self.sharepoint_downloader = SharepointDownloader(client=MagicMock())
        self.recording_downloader = RecordingDownloader(
            cookies=[],
            sharepoint_host="idat628.sharepoint.com",
            sharepoint_personal_host="idat628-my.sharepoint.com",
            rate_limiter=AsyncRateLimiter(0.0),
        )

        self.groups = [
            [self.moodle_downloader],
            [self.string_downloader],
            [self.sharepoint_downloader, self.recording_downloader],
        ]
        self.downloaders = [d for g in self.groups for d in g]
        self.fs = LocalFileSystemAdapter()
        self.manager = DownloadManager(self.downloaders, file_system=self.fs)

    def test_create_download_task_maps_contents_without_filesystem_calls(self):  # pylint: disable=too-many-locals
        """Map Contents to DownloadTasks without touching FileSystemPort."""
        mock_fs = MagicMock(spec=FileSystemPort)
        manager = DownloadManager(self.downloaders, file_system=mock_fs)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            existing_file = tmp_path / "already_synced.pdf"
            missing_file = tmp_path / "new_file.pdf"
            empty_summary = tmp_path / "empty.html"
            valid_summary = tmp_path / "summary.html"

            contents = [
                MoodleContent(existing_file, 1900000000, "https://aulavirtual/1"),
                SharepointContent(missing_file, 1800000000, MagicMock()),
                StringContent(empty_summary, 0, ["   "]),
                StringContent(valid_summary, 0, ["<p>Hello</p>"]),
            ]

            tasks = [
                task
                for content in contents
                if (task := manager.create_download_task(content)) is not None
            ]

            task_paths = [Path(t.path) for t in tasks]
            assert task_paths == [existing_file, missing_file, valid_summary]
            assert empty_summary not in task_paths
            mock_fs.assert_not_called()
            assert not hasattr(DownloadManager, "should_download")
            assert not hasattr(DownloadManager, "diff_trees")
            assert not hasattr(DownloadManager, "prepare_download_tasks")
            assert not hasattr(tasks[0], "last_modified")

    async def test_task_orchestrator_runs_groups_and_writes_string_tasks(self):
        """Run channel workers and write StringContent to disk."""
        with tempfile.TemporaryDirectory() as tmpdir:
            target_html = Path(tmpdir) / "Semana 01" / "resumen.html"
            content = StringContent(target_html, 0, ["<h1>Week 1</h1>"])

            task = self.manager.create_download_task(content)
            assert task is not None
            channel = TaskChannel(self.groups)
            workers = [
                asyncio.create_task(coro)
                for coro in channel.create_workers(lambda t: t.download())
            ]
            channel.enqueue(task)
            channel.close()
            await asyncio.gather(*workers)

            assert target_html.exists()
            assert target_html.read_text(encoding="utf-8") == "<h1>Week 1</h1>"

    def test_recording_content_creates_recording_task(self):
        """Route RecordingContent to RecordingDownloader."""
        rec = RecordingContent(
            Path("Grabaciones/Semana 1/video.mp4"),
            1700000000,
            "https://idat628-my.sharepoint.com/:v:/r/personal/video.mp4",
        )
        task = self.manager.create_download_task(rec)
        assert task is not None
        assert task.downloader is self.recording_downloader
        assert task.content is rec

    async def test_recording_downloader_reports_cumulative_dash_progress(self):
        """Bridge yt-dlp DASH video+audio progress onto the caller's event loop."""
        ticks: list[tuple[int, int | None, int]] = []
        main_thread = threading.get_ident()

        def _on_progress(downloaded: int, total: int | None) -> None:
            ticks.append((downloaded, total, threading.get_ident()))

        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "Grabaciones" / "video.mp4"
            rec = RecordingContent(
                target,
                1700000000,
                "https://idat628-my.sharepoint.com/:v:/r/personal/video.mp4",
            )

            def _fake_ydl(opts):
                hook = opts["progress_hooks"][0]

                class _FakeYdl:
                    def __enter__(self):
                        return self

                    def __exit__(self, *_args):
                        return False

                    def download(self, _urls):
                        """Emit simulated video, audio, and indeterminate ticks."""
                        hook(
                            {
                                "status": "downloading",
                                "downloaded_bytes": 200,
                                "total_bytes_estimate": 400,
                            }
                        )
                        hook(
                            {
                                "status": "finished",
                                "downloaded_bytes": 400,
                                "total_bytes_estimate": 400,
                            }
                        )
                        hook(
                            {
                                "status": "downloading",
                                "downloaded_bytes": 50,
                                "total_bytes": 100,
                            }
                        )
                        hook(
                            {
                                "status": "finished",
                                "downloaded_bytes": 100,
                                "total_bytes": 100,
                            }
                        )
                        hook(
                            {
                                "status": "downloading",
                                "downloaded_bytes": 30,
                                "total_bytes": None,
                                "total_bytes_estimate": None,
                            }
                        )
                        Path(opts["outtmpl"]).write_bytes(b"video")

                return _FakeYdl()

            with patch(
                "idat_sync.infrastructure.downloaders.yt_dlp.YoutubeDL",
                side_effect=_fake_ydl,
            ):
                await self.recording_downloader.download(rec, on_progress=_on_progress)
            await asyncio.sleep(0)

        assert [(d, t) for d, t, _ in ticks] == [
            (200, 400),
            (400, 400),
            (450, 500),
            (500, 500),
            (530, None),
        ]
        assert all(tid == main_thread for _, _, tid in ticks)

    async def test_recording_downloader_uses_exact_target_file_path_even_without_suffix(  # pylint: disable=too-many-locals
        self,
    ):
        """Stage yt-dlp output in <name>.part/<name> and move atomically."""
        prefix = "\\\\?\\" if platform.system() == "Windows" else ""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            captured_opts: list[dict] = []
            downloaded_urls: list[list[str]] = []
            for rel_path in (
                Path("Grabaciones/Semana 1/video.mp4"),
                Path("Grabaciones/Semana 1/recording_no_ext"),
            ):
                captured_opts.clear()
                downloaded_urls.clear()
                target_path = tmp_path / rel_path
                rec = RecordingContent(
                    target_path,
                    1700000000,
                    "https://idat628-my.sharepoint.com/:v:/r/personal/video.mp4",
                )

                def _make_ydl(opts, target=target_path):
                    captured_opts.append(opts)

                    class _StubYdl:
                        def __enter__(self):
                            return self

                        def __exit__(self, *_args):
                            return False

                        def download(self, urls):
                            """Write staged video and fragment files."""
                            downloaded_urls.append(urls)
                            assert not target.exists()
                            staged = Path(opts["outtmpl"])
                            staged.write_bytes(b"video-bytes")
                            (staged.parent / "video.f137.mp4").write_bytes(b"frag")

                    return _StubYdl()

                with patch(
                    "idat_sync.infrastructure.downloaders.yt_dlp.YoutubeDL",
                    side_effect=_make_ydl,
                ):
                    await self.recording_downloader.download(rec)

                assert target_path.parent.is_dir()
                assert target_path.read_bytes() == b"video-bytes"
                part_dir = target_path.with_name(f"{target_path.name}.part")
                assert not part_dir.exists()
                ydl_opts = captured_opts[0]
                assert ydl_opts["updatetime"] is False
                assert ydl_opts["overwrites"] is True
                abs_staged = await asyncio.to_thread(
                    os.path.abspath, part_dir / target_path.name
                )
                assert ydl_opts["outtmpl"] == f"{prefix}{abs_staged}"
                assert downloaded_urls == [[rec.url]]

    async def test_recording_downloader_cleans_up_part_dir_on_failure(self):
        """Remove staged .part directory on error without corrupting target."""
        with tempfile.TemporaryDirectory() as tmpdir:
            target_path = Path(tmpdir) / "Semana 1" / "video.mp4"
            target_path.parent.mkdir(parents=True)
            target_path.write_bytes(b"existing-good-video")
            part_dir = target_path.with_name(f"{target_path.name}.part")
            rec = RecordingContent(
                target_path,
                1700000000,
                "https://idat628-my.sharepoint.com/:v:/r/personal/video.mp4",
            )

            for exc_to_raise, expected_exc in (
                (DownloadError("HTTP Error 500"), RemoteServiceError),
                (DownloadCancelled("cancelled"), DownloadCancelled),
                (OSError("disk full"), FileSystemError),
            ):

                def _failing_ydl(opts, err=exc_to_raise):
                    class _FailYdl:
                        def __enter__(self):
                            return self

                        def __exit__(self, *_args):
                            return False

                        def download(self, _urls):
                            """Write partial bytes and raise configured error."""
                            staged = Path(opts["outtmpl"])
                            staged.write_bytes(b"corrupt-partial")
                            raise err

                    return _FailYdl()

                with (
                    patch(
                        "idat_sync.infrastructure.downloaders.yt_dlp.YoutubeDL",
                        side_effect=_failing_ydl,
                    ),
                    self.assertRaises(expected_exc),
                ):
                    await self.recording_downloader.download(rec)

                assert not part_dir.exists()
                assert target_path.read_bytes() == b"existing-good-video"

    async def test_custom_downloader_extends_without_modifying_base_classes(self):
        """Allow registering a custom Downloader subclass without core changes."""
        downloaded: list[RecordingContent] = []

        class YoutubeRecordingDownloader(Downloader[RecordingContent]):
            """Custom downloader for YouTube recording URLs."""

            content_type = RecordingContent

            def can_handle(self, content: RecordingContent) -> bool:
                """Handle YouTube URLs."""
                return "youtube.com" in content.url

            async def download(
                self, content: RecordingContent, on_progress=None
            ) -> None:
                """Record downloaded content."""
                _ = on_progress
                downloaded.append(content)

        yt_downloader = YoutubeRecordingDownloader()
        manager = DownloadManager(
            [self.recording_downloader, yt_downloader], file_system=self.fs
        )

        yt_rec = RecordingContent(
            Path("Grabaciones/Semana 1/yt_video.mp4"),
            1700000000,
            "https://youtube.com/watch?v=123",
        )
        task = manager.create_download_task(yt_rec)
        assert task is not None
        assert task.downloader is yt_downloader

        channel = TaskChannel([[self.recording_downloader, yt_downloader]])
        channel.enqueue(task)
        channel.close()
        await asyncio.gather(*channel.create_workers(lambda t: t.download()))
        assert downloaded == [yt_rec]
        assert hasattr(ports, "ProgressCallback")

        seen_progress: list[tuple[int, int | None]] = []

        class ProgressAwareDownloader(Downloader[RecordingContent]):
            """Downloader accepting on_progress callback."""

            content_type = RecordingContent

            async def download(
                self,
                _content: RecordingContent,
                on_progress: ports.ProgressCallback | None = None,
            ) -> None:
                """Emit progress when provided."""
                if on_progress is not None:
                    on_progress(50, 100)

        p_task = DownloadTask(yt_rec, ProgressAwareDownloader())
        await p_task.download()
        assert not seen_progress
        await p_task.download(on_progress=lambda d, t: seen_progress.append((d, t)))
        assert seen_progress == [(50, 100)]

    def test_safe_filename_at_domain_path_utils_seam(self):
        """Sanitize accents, Windows reserved names, and length in safe_filename."""
        assert "CON" in WINDOWS_RESERVED
        assert "NUL" in WINDOWS_RESERVED

        sanitized = safe_filename("Lección 1: Diseño & Programación?*")
        assert sanitized == "Leccion 1 Diseno & Programacion"
        assert safe_filename("con") == "_con"
        assert safe_filename("NUL") == "_NUL"
        assert safe_filename("   ") == "untitled"
        assert safe_filename("very_long_file_name", max_len=9) == "very_long"
        assert safe_filename("CON.txt") == "_CON.txt"
        assert safe_filename("a" * 98 + "...b", max_len=100) == "a" * 98
        assert safe_filename("." * 105, max_len=100) == "untitled"

    def test_safe_path_segment_preserves_utf8_and_extensions(self):
        """Preserve UTF-8 characters and extensions in safe_path_segment."""
        assert (
            safe_path_segment("Lección 1: Diseño/Guía?.pdf")
            == "Lección 1 Diseño Guía.pdf"
        )
        assert safe_path_segment("CON.txt") == "_CON.txt"
        assert safe_path_segment("..") == "untitled"
        assert safe_path_segment("a\x00\x7fb") == "a b"
        assert safe_path_segment("a" * 110 + ".mp4", max_len=100) == "a" * 96 + ".mp4"

    def test_content_in_folder_rejects_traversal_and_anchored_paths(self):
        """Reject absolute, anchored, and '..' traversal paths in in_folder."""
        for unsafe_item in (Path("/etc/passwd"), Path("../secret.txt")):
            with self.assertRaisesRegex(ValueError, "Unsafe content path"):
                StringContent(unsafe_item, 0, ["x"]).in_folder("Course")
        with self.assertRaisesRegex(ValueError, "Unsafe content path"):
            StringContent(Path("../secret.txt"), 0, ["x"]).in_folder("")
        with self.assertRaisesRegex(ValueError, "Unsafe folder path"):
            StringContent(Path("file.pdf"), 0, ["x"]).in_folder("../outside")

        wrapped = StringContent(Path("file.pdf"), 0, ["x"]).in_folder(
            Path("/tmp/Course")  # noqa: S108
        )
        assert wrapped.path == Path("/tmp/Course/file.pdf")  # noqa: S108

    def test_local_filesystem_adapter_and_download_manager_seam(self):  # pylint: disable=too-many-locals,too-many-statements
        """Verify LocalFileSystemAdapter and DownloadManager is_pending behavior."""
        fs = LocalFileSystemAdapter()
        assert not hasattr(FileSystemPort, "exists")
        assert not hasattr(FileSystemPort, "get_mtime")
        assert not hasattr(fs, "exists")
        assert not hasattr(fs, "get_mtime")

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            test_sub = tmp_path / "nested" / "dir"
            fs.ensure_dir(test_sub)
            assert test_sub.is_dir()

            test_file = test_sub / "test.txt"
            test_file.write_text("content", encoding="utf-8")
            os.utime(test_file, (1234567890, 1234567890))
            part_file = test_sub / "test.txt.part"
            part_file.write_text("partial", encoding="utf-8")
            part_dir = test_sub / "video.mp4.part"
            part_dir.mkdir()
            staged_file = part_dir / "video.mp4"
            staged_file.write_text("staged", encoding="utf-8")

            mtimes = fs.scan_mtimes(tmp_path)
            assert mtimes.get(test_file) == 1234567890
            assert part_file not in mtimes
            assert staged_file not in mtimes
            assert not fs.scan_mtimes(tmp_path / "missing_dir")
            assert not fs.scan_mtimes(test_file)
            assert fs.read_bytes(test_file) == b"content"
            assert fs.read_bytes(tmp_path / "missing.txt") is None

            mgr = DownloadManager(self.downloaders, file_system=fs)
            assert not hasattr(DownloadManager, "is_pending")
            content = MoodleContent(test_file, 1234567890, "http://a")
            assert mgr.classify_content(content, mtimes) is ContentSyncState.SYNCED

            unchanged_html = tmp_path / "info.html"
            unchanged_html.write_text("<p>Same</p>", encoding="utf-8")
            changed_html = tmp_path / "resumen.html"
            changed_html.write_text("<p>Old</p>", encoding="utf-8")
            empty_html = tmp_path / "empty.html"
            empty_html.write_text("<p>Kept</p>", encoding="utf-8")

            html_mtimes = fs.scan_mtimes(tmp_path)
            assert (
                mgr.classify_content(
                    StringContent(unchanged_html, 0, ["  <p>Same</p>  "]), html_mtimes
                )
                is ContentSyncState.SYNCED
            )
            assert (
                mgr.classify_content(
                    StringContent(changed_html, 0, ["<p>New</p>"]), html_mtimes
                )
                is ContentSyncState.OUTDATED
            )
            assert (
                mgr.classify_content(StringContent(empty_html, 0, ["   "]), html_mtimes)
                is ContentSyncState.SYNCED
            )

    def test_local_filesystem_adapter_translates_os_errors(self):
        """Translate OSError in scan_mtimes and ensure_dir while keeping read_bytes."""
        fs = LocalFileSystemAdapter()
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            test_file = tmp_path / "test.txt"
            test_file.write_text("ok", encoding="utf-8")

            with (
                patch.object(Path, "mkdir", side_effect=PermissionError("no perms")),
                self.assertRaisesRegex(FileSystemError, "no perms") as dir_err,
            ):
                fs.ensure_dir(tmp_path / "blocked")
            assert isinstance(dir_err.exception.__cause__, OSError)
            assert dir_err.exception.operation == "access"

            with (
                patch.object(os, "scandir", side_effect=OSError("io failure")),
                self.assertRaisesRegex(FileSystemError, "io failure") as scan_err,
            ):
                fs.scan_mtimes(tmp_path)
            assert isinstance(scan_err.exception.__cause__, OSError)
            assert scan_err.exception.operation == "access"

            with patch.object(
                Path, "read_bytes", side_effect=PermissionError("locked")
            ):
                assert fs.read_bytes(test_file) is None

    async def test_idat_sync_orchestration_with_injected_collaborators(self):
        """Verify IDATSync orchestration events and directory creation."""
        mock_course_gw = MagicMock(spec=CourseGateway)
        mock_course_gw.get_course_sections = AsyncMock(return_value=[])
        mock_rec_gw = MagicMock(spec=RecordingGateway)
        mock_rec_gw.fetch_recordings = AsyncMock(return_value=[])
        mock_fs = MagicMock(spec=FileSystemPort)
        mock_fs.scan_mtimes.return_value = {}

        sync = IDATSync(
            course_repository=CourseRepository(mock_course_gw, mock_rec_gw, []),
            download_manager=DownloadManager([], mock_fs),
            downloader_groups=[],
            file_system=mock_fs,
            recordings_folder_name="Grabaciones",
        )
        assert not hasattr(sync, "get_course_remote_tree")
        assert not hasattr(sync, "check_course_sync")
        with self.assertRaisesRegex(TypeError, "task_orchestrator"):
            IDATSync(  # type: ignore[call-arg]  # pylint: disable=unexpected-keyword-arg,no-value-for-parameter
                course_repository=CourseRepository(mock_course_gw, mock_rec_gw, []),
                download_manager=DownloadManager([], mock_fs),
                task_orchestrator=[],
                file_system=mock_fs,
                recordings_folder_name="Grabaciones",
            )
        with self.assertRaisesRegex(TypeError, "publish"):
            IDATSync(  # type: ignore[call-arg]  # pylint: disable=unexpected-keyword-arg
                course_repository=CourseRepository(mock_course_gw, mock_rec_gw, []),
                download_manager=DownloadManager([], mock_fs),
                downloader_groups=[],
                file_system=mock_fs,
                recordings_folder_name="Grabaciones",
                publish=None,
            )

        course = Course(id=1, name="Algorithms")
        events = [event async for event in sync.sync_course(course, Path("target_dir"))]

        assert events == [
            CourseSyncStarted(course, Path("target_dir")),
            CourseDiscoveryCompleted(course, 0, 0),
            CourseSyncCompleted(course, None),
        ]
        mock_fs.ensure_dir.assert_any_call(Path("target_dir"))
        mock_fs.ensure_dir.assert_any_call(Path("target_dir") / "Grabaciones")

        # sync_courses & list_courses
        mock_course_gw.list_courses = AsyncMock(return_value=[course])
        assert await sync.list_courses() == [course]
        _ = [event async for event in sync.sync_courses(Path("root_folder"), [course])]
        mock_fs.ensure_dir.assert_any_call(Path("root_folder") / "Algorithms")

    def test_hexagonal_architecture_import_boundaries_ast(self):
        """Verify AST import boundaries, legacy cleanup, and zero print() calls."""
        disallowed_prefixes = (
            "idat_sync.config",
            "idat_sync.infrastructure",
            "idat_sync.ui",
            "requests",
            "office365",
            "yt_dlp",
            "playwright",
        )

        project_root = Path(__file__).resolve().parent.parent
        src_root = project_root / "src" / "idat_sync"
        target_dirs = [src_root / "domain", src_root / "application"]

        violations = [
            f"{py_file.name}:{lineno} imports {name}"
            for target_dir in target_dirs
            for py_file in target_dir.rglob("*.py")
            for lineno, name in iter_module_imports(py_file)
            if matches_prefix(name, disallowed_prefixes)
        ]

        assert not violations, (
            f"Found architectural layer violations in domain/application: {violations}"
        )

        assert not (src_root / "utils.py").exists(), (
            "src/idat_sync/utils.py should be deleted"
        )
        assert not (src_root / "infrastructure" / "auth.py").exists(), (
            "src/idat_sync/infrastructure/auth.py should be deleted"
        )

        legacy_imports, playwright_importers = _collect_legacy_and_playwright_imports(
            src_root
        )

        assert not legacy_imports, f"Found forbidden legacy imports: {legacy_imports}"
        assert playwright_importers == set(), (
            "Playwright imports must not appear anywhere in src/idat_sync/, "
            f"got: {sorted(playwright_importers)}"
        )

        downloader_imports = _collect_downloader_imports(
            src_root / "infrastructure" / "downloaders.py"
        )
        assert "requests" not in downloader_imports
        assert "time" not in downloader_imports
        assert "RQ_HEADER" not in downloader_imports
        assert "REQUEST_HEADER" not in downloader_imports

        moodle_client_imports = _collect_downloader_imports(
            src_root / "infrastructure" / "moodle_client.py"
        )
        assert "asyncio" not in moodle_client_imports
        assert "time" not in moodle_client_imports

        sp_client_imports = _collect_downloader_imports(
            src_root / "infrastructure" / "sharepoint_client.py"
        )
        assert "time" not in sp_client_imports

        print_calls = _collect_print_calls(src_root)
        assert not print_calls, (
            f"Found forbidden print() calls in src/idat_sync/: {print_calls}"
        )

    def test_download_manager_requires_filesystem_port(self):
        """Require file_system argument on DownloadManager."""
        with self.assertRaisesRegex(TypeError, "file_system"):
            DownloadManager(self.downloaders)  # type: ignore[call-arg]  # pylint: disable=no-value-for-parameter

    async def test_downloaders_delegate_to_clients_and_use_injected_personal_host(  # pylint: disable=too-many-locals,too-many-statements
        self,
    ):
        """Delegate downloads to injected clients and honor personal host."""
        mock_moodle = MagicMock(spec=MoodleClient)
        moodle_dl = MoodleDownloader(mock_moodle)
        with self.assertRaisesRegex(TypeError, "request_delay"):
            MoodleDownloader(mock_moodle, request_delay=0.75)  # type: ignore[call-arg]  # pylint: disable=unexpected-keyword-arg

        mock_sp = MagicMock(spec=SharepointClient)
        sp_dl = SharepointDownloader(mock_sp)
        with self.assertRaisesRegex(TypeError, "request_delay"):
            SharepointDownloader(mock_sp, request_delay=1.25)  # type: ignore[call-arg]  # pylint: disable=unexpected-keyword-arg

        rec_dl = RecordingDownloader(
            cookies=[],
            sharepoint_host="contoso.sharepoint.com",
            sharepoint_personal_host="contoso-my.sharepoint.com",
            rate_limiter=AsyncRateLimiter(0.0),
        )
        assert rec_dl.can_handle(
            RecordingContent(
                Path("v.mp4"),
                0,
                "https://contoso-my.sharepoint.com/:v:/r/personal/u/v.mp4",
            )
        )
        assert rec_dl.can_handle(
            RecordingContent(
                Path("v.mp4"),
                0,
                "https://CONTOSO-MY.SHAREPOINT.COM/:v:/r/personal/u/v.mp4",
            )
        )
        assert not rec_dl.can_handle(
            RecordingContent(
                Path("v.mp4"),
                0,
                "https://idat628-my.sharepoint.com/:v:/r/personal/u/v.mp4",
            )
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            moodle_cb = MagicMock()

            async def _write_moodle(_url, dest, on_progress=None):
                assert on_progress is moodle_cb
                dest.write(b"moodle-bytes")

            mock_moodle.download_file.side_effect = _write_moodle
            moodle_target = tmp / "nested" / "a.pdf"
            await moodle_dl.download(
                MoodleContent(moodle_target, 0, "https://moodle/a.pdf"),
                on_progress=moodle_cb,
            )
            assert moodle_target.read_bytes() == b"moodle-bytes"
            mock_moodle.download_file.assert_called_once()
            assert mock_moodle.download_file.call_args.args[0] == "https://moodle/a.pdf"
            assert mock_moodle.download_file.call_args.args[1].closed

            mock_file = MagicMock()
            sp_cb = MagicMock()

            async def _write_sp(_file, dest, on_progress=None):
                assert on_progress is sp_cb
                dest.write(b"sp-bytes")

            mock_sp.download_file.side_effect = _write_sp
            sp_target = tmp / "nested_sp" / "b.pdf"
            await sp_dl.download(
                SharepointContent(sp_target, 0, mock_file),
                on_progress=sp_cb,
            )
            assert sp_target.read_bytes() == b"sp-bytes"
            mock_sp.download_file.assert_called_once()
            assert mock_sp.download_file.call_args.args[0] is mock_file
            assert mock_sp.download_file.call_args.args[1].closed

    async def test_downloaders_use_atomic_part_files_and_clean_up_on_failure(self):
        """Write to .part files and unlink them if a download fails."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            moodle_target = tmp / "moodle" / "a.pdf"
            sp_target = tmp / "sp" / "b.pdf"
            observed_paths: list[str] = []

            async def ok_moodle(_url, fh, on_progress=None):
                del on_progress
                observed_paths.append(fh.name)
                assert fh.name.endswith(".part")
                assert not moodle_target.exists()
                fh.write(b"ok")

            async def failing_sp(_file, fh, on_progress=None):
                del on_progress
                observed_paths.append(fh.name)
                fh.write(b"partial")
                raise RemoteServiceError("network drop")

            mock_moodle = MagicMock(spec=MoodleClient)
            mock_moodle.download_file = AsyncMock(side_effect=ok_moodle)
            mock_sp = MagicMock(spec=SharepointClient)
            mock_sp.download_file = AsyncMock(side_effect=failing_sp)

            await MoodleDownloader(mock_moodle).download(
                MoodleContent(moodle_target, 0, "https://example.com/a.pdf")
            )
            assert moodle_target.read_bytes() == b"ok"
            assert not moodle_target.with_name("a.pdf.part").exists()

            with self.assertRaises(RemoteServiceError):
                await SharepointDownloader(mock_sp).download(
                    SharepointContent(sp_target, 0, MagicMock())
                )
            assert not sp_target.exists()
            assert not sp_target.with_name("b.pdf.part").exists()
            assert len(observed_paths) == 2

    async def test_idat_sync_uses_injected_recordings_folder_name(self):
        """Use configured recordings_folder_name when syncing a course."""

        class StubRecordingDownloader(Downloader[RecordingContent]):
            """No-op recording downloader."""

            content_type = RecordingContent

            async def download(
                self,
                _content: RecordingContent,
                on_progress: ports.ProgressCallback | None = None,
            ) -> None:
                """No-op download."""
                del on_progress

        mock_course_gw = MagicMock(spec=CourseGateway)
        mock_course_gw.get_course_sections = AsyncMock(return_value=[])
        mock_rec_gw = MagicMock(spec=RecordingGateway)
        mock_rec_gw.fetch_recordings = AsyncMock(
            return_value=[RecordingContent(Path("rec.mp4"), 1, "https://rec/1")]
        )
        mock_fs = MagicMock(spec=FileSystemPort)
        mock_fs.scan_mtimes.return_value = {}
        rec_dl = StubRecordingDownloader()

        sync = IDATSync(
            course_repository=CourseRepository(mock_course_gw, mock_rec_gw, []),
            download_manager=DownloadManager([rec_dl], mock_fs),
            downloader_groups=[[rec_dl]],
            file_system=mock_fs,
            recordings_folder_name="Videos",
        )

        course = Course(id=1, name="Algorithms")
        events = [event async for event in sync.sync_course(course, Path("target_dir"))]

        mock_fs.ensure_dir.assert_any_call(Path("target_dir") / "Videos")
        mock_rec_gw.fetch_recordings.assert_called_once_with(course)
        assert (
            CourseFileDiscovered(
                course, Path("target_dir") / "Videos" / "rec.mp4", ContentSyncState.NEW
            )
            in events
        )

    async def test_create_sync_service_wires_sync_config(self):  # noqa: PLR0915  # pylint: disable=too-many-locals,too-many-statements
        """Wire SyncConfig values through create_sync_service to adapters."""
        custom_config = SyncConfig(
            semester_start=date(2026, 3, 16),
            request_delay=1.5,
            moodle_base_url="https://lms.example.edu",
            sharepoint_host="contoso.sharepoint.com",
            sharepoint_personal_host="contoso-my.sharepoint.com",
            sharepoint_academic_site_url="https://contoso.sharepoint.com/sites/ACAD",
            recordings_folder_name="Videos",
            week_folder_prefix="Week",
            timezone="America/Bogota",
            recording_concurrent_fragments=8,
        )
        credentials = {
            "token": "tok123",
            "sharepoint_storage_state": {
                "cookies": [
                    {"name": "FedAuth", "value": "v", "domain": ".sharepoint.com"}
                ]
            },
        }

        mock_ctx = MagicMock()
        mock_ctx.with_cookies.return_value = mock_ctx
        mock_ctx.with_auto_retry.return_value = mock_ctx
        mock_personal_site = MagicMock()
        mock_personal_site.url = "https://contoso-my.sharepoint.com/personal/u"
        mock_ctx.web.current_user.get_personal_site.return_value.execute_query_async = (
            AsyncMock(return_value=mock_personal_site)
        )

        with (
            patch(
                "idat_sync.infrastructure.sharepoint_client.ClientContext",
                return_value=mock_ctx,
            ) as mock_ctx_cls,
            patch(
                "idat_sync.infrastructure.rate_limiter.asyncio.sleep",
                new_callable=AsyncMock,
            ) as mock_sleep,
        ):
            service = await create_sync_service(credentials, config=custom_config)  # type: ignore[arg-type]
            sp_adapter = service.course_repository.recording_gateway
            assert isinstance(sp_adapter, SharepointApiAdapter)
            sp_adapter.sp_client.get_client_from_url(
                "https://contoso.sharepoint.com/other"
            )

        called_urls = [call.args[0] for call in mock_ctx_cls.call_args_list]
        assert "https://contoso.sharepoint.com/sites/ACAD" in called_urls
        assert "https://contoso-my.sharepoint.com" in called_urls
        mock_sleep.assert_not_awaited()

        assert service.recordings_folder_name == "Videos"
        moodle_adapter = service.course_repository.course_gateway
        assert isinstance(moodle_adapter, MoodleAdapter)
        assert moodle_adapter.moodle_host == "lms.example.edu"
        assert moodle_adapter.client.base_url == "https://lms.example.edu"
        assert isinstance(moodle_adapter.client.rate_limiter, AsyncRateLimiter)
        assert moodle_adapter.client.rate_limiter.delay == 1.5
        assert not hasattr(moodle_adapter.client, "request_delay")

        sp_adapter = service.course_repository.recording_gateway
        assert isinstance(sp_adapter, SharepointApiAdapter)
        assert sp_adapter.semester_start == date(2026, 3, 16)
        assert sp_adapter.sharepoint_host == "contoso.sharepoint.com"
        assert sp_adapter.sharepoint_personal_host == "contoso-my.sharepoint.com"
        assert sp_adapter.recordings_folder_name == "Videos"
        assert sp_adapter.week_folder_prefix == "Week"
        assert sp_adapter.timezone == ZoneInfo("America/Bogota")
        assert not hasattr(sp_adapter, "request_delay")
        assert isinstance(sp_adapter.sp_client.rate_limiter, AsyncRateLimiter)
        assert sp_adapter.sp_client.rate_limiter.delay == 1.5
        assert (
            sp_adapter.sp_client.rate_limiter is not moodle_adapter.client.rate_limiter
        )
        assert not hasattr(sp_adapter.sp_client, "request_delay")

        downloaders = service.download_manager.strategies
        moodle_dl = next(d for d in downloaders if isinstance(d, MoodleDownloader))
        sp_dl = next(d for d in downloaders if isinstance(d, SharepointDownloader))
        rec_dl = next(d for d in downloaders if isinstance(d, RecordingDownloader))
        assert moodle_dl.moodle_client is moodle_adapter.client
        assert sp_dl.sharepoint_client is sp_adapter.sp_client
        assert not hasattr(moodle_dl, "request_delay")
        assert not hasattr(sp_dl, "request_delay")
        assert rec_dl.sharepoint_host == "contoso.sharepoint.com"
        assert rec_dl.sharepoint_personal_host == "contoso-my.sharepoint.com"
        assert rec_dl.rate_limiter is sp_adapter.sp_client.rate_limiter
        assert rec_dl.concurrent_fragments == 8

        with patch.object(
            sp_adapter.sp_client._transport,  # noqa: SLF001  # pylint: disable=protected-access
            "aclose",
            new_callable=AsyncMock,
        ) as mock_sp_transport_aclose:
            await service.aclose()
        assert moodle_adapter.client._client.is_closed  # noqa: SLF001  # pylint: disable=protected-access
        mock_sp_transport_aclose.assert_awaited_once_with()

    async def test_create_sync_service_closes_moodle_on_sharepoint_create_failure(
        self,
    ):
        """Close MoodleClient if SharepointClient.create() raises during bootstrap."""
        mock_moodle_client = MagicMock()
        mock_moodle_client.aclose = AsyncMock()
        with (
            patch("idat_sync.bootstrap.MoodleClient", return_value=mock_moodle_client),
            patch(
                "idat_sync.bootstrap.SharepointClient.create",
                new_callable=AsyncMock,
                side_effect=CredentialsExpiredError("expired"),
            ),
            self.assertRaises(CredentialsExpiredError),
        ):
            await create_sync_service(
                {"token": "tok123", "sharepoint_storage_state": {"cookies": []}},  # type: ignore[arg-type]
                config=SyncConfig(request_delay=0.0),
            )

        mock_moodle_client.aclose.assert_awaited_once_with()

    def test_create_auth_service_wires_sync_config_and_ui_avoids_infrastructure(self):
        """Wire SyncConfig into create_auth_service and keep UI off infrastructure."""
        with tempfile.TemporaryDirectory() as tmpdir:
            credentials_path = Path(tmpdir) / "credentials.json"
            custom_config = SyncConfig(
                session_file=credentials_path,
                moodle_base_url="https://lms.example.edu/",
                sharepoint_host="contoso.sharepoint.com",
                sharepoint_personal_host="contoso-my.sharepoint.com",
                email_domain="example.edu",
            )
            auth_service = create_auth_service(custom_config)

        assert isinstance(auth_service, AuthService)
        assert isinstance(auth_service.moodle_auth, MoodleTokenAdapter)
        assert isinstance(auth_service.moodle_auth.client, MoodleTokenClient)
        assert auth_service.moodle_auth.client.base_url == "https://lms.example.edu"
        assert isinstance(auth_service.sharepoint_auth, SharepointBrowserAuth)
        assert auth_service.sharepoint_auth.sharepoint_host == "contoso.sharepoint.com"
        assert (
            auth_service.sharepoint_auth.sharepoint_personal_host
            == "contoso-my.sharepoint.com"
        )
        assert auth_service.sharepoint_auth.email_domain == "example.edu"
        assert isinstance(auth_service.credential_store, JsonCredentialStore)
        assert auth_service.credential_store.credentials_file == credentials_path

        assert {"auth", "sync_service_factory", "options", "platform"}.issubset(
            inspect.signature(MainApp.__init__).parameters
        )
        assert {"sync_service_factory", "log_file_name"}.issubset(
            inspect.signature(SyncFrame.__init__).parameters
        )
        assert "auth" in inspect.signature(LoginFrame.__init__).parameters

        ui_root = Path(__file__).resolve().parent.parent / "src" / "idat_sync" / "ui"
        ui_violations = [
            f"{py_file.name}:{lineno} imports {name}"
            for py_file in ui_root.rglob("*.py")
            for lineno, name in iter_module_imports(py_file)
            if matches_prefix(name, ("idat_sync.infrastructure",))
        ]

        assert ui_violations == [], (
            f"Found forbidden infrastructure imports in ui/: {ui_violations}"
        )

    async def test_recording_downloader_maps_http_401_403_to_credentials_expired(  # pylint: disable=too-many-statements
        self,
    ):
        """Map yt-dlp HTTP 401/403 DownloadErrors to CredentialsExpiredError."""
        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "Semana 1" / "video.mp4"
            content = RecordingContent(
                target, 1700000000, "https://idat628-my.sharepoint.com/:v:/r/video.mp4"
            )
            dl = RecordingDownloader(
                [],
                "idat628.sharepoint.com",
                "idat628-my.sharepoint.com",
                AsyncRateLimiter(0.0),
            )
            with self.assertRaisesRegex(TypeError, "request_delay"):
                RecordingDownloader(  # pylint: disable=unexpected-keyword-arg,no-value-for-parameter
                    cookies=[],
                    sharepoint_host="idat628.sharepoint.com",
                    sharepoint_personal_host="idat628-my.sharepoint.com",
                    request_delay=1.0,  # type: ignore[call-arg]
                )

            def _writing_ydl(opts):
                ctx = MagicMock()
                ctx.__enter__.return_value.download.side_effect = lambda _u: Path(
                    opts["outtmpl"]
                ).write_bytes(b"ok")
                return ctx

            with patch(
                "idat_sync.infrastructure.downloaders.yt_dlp.YoutubeDL",
                side_effect=_writing_ydl,
            ):
                await dl.download(content)
            assert not dl.rate_limiter._next_allowed  # noqa: SLF001  # pylint: disable=protected-access

            paced_limiter = AsyncRateLimiter(15.0)
            paced_dl = RecordingDownloader(
                [], "idat628.sharepoint.com", "idat628-my.sharepoint.com", paced_limiter
            )
            with patch(
                "idat_sync.infrastructure.downloaders.yt_dlp.YoutubeDL",
                side_effect=_writing_ydl,
            ):
                await paced_dl.download(content)
            assert paced_limiter._next_allowed > 0.0  # noqa: SLF001  # pylint: disable=protected-access

            for msg in ("HTTP Error 401: Unauthorized", "HTTP Error 403: Forbidden"):
                with patch(
                    "idat_sync.infrastructure.downloaders.yt_dlp.YoutubeDL"
                ) as mock_ydl:
                    dl_mock = mock_ydl.return_value.__enter__.return_value
                    dl_mock.download.side_effect = DownloadError(msg)
                    with self.assertRaises(CredentialsExpiredError) as ctx:
                        await dl.download(content)
                    assert ctx.exception.service == "SharePoint"

            with patch(
                "idat_sync.infrastructure.downloaders.yt_dlp.YoutubeDL"
            ) as mock_ydl:
                dl_mock = mock_ydl.return_value.__enter__.return_value
                dl_mock.download.side_effect = DownloadError(
                    "HTTP Error 404: Not Found"
                )
                with self.assertRaisesRegex(
                    RemoteServiceError, "HTTP Error 404"
                ) as ctx:
                    await dl.download(content)
                assert not isinstance(ctx.exception, CredentialsExpiredError)
                assert isinstance(ctx.exception.__cause__, DownloadError)
                assert ctx.exception.service == "SharePoint"
                assert ctx.exception.status_code is None
                assert ctx.exception.is_network is False

            with (
                patch.object(Path, "mkdir", side_effect=PermissionError("no mkdir")),
                self.assertRaisesRegex(FileSystemError, "no mkdir") as ctx,
            ):
                await dl.download(content)
            assert isinstance(ctx.exception.__cause__, OSError)
            assert ctx.exception.operation == "access"

    async def test_recording_downloader_sets_structured_error_metadata(self):
        """Populate service, status_code, is_network, and write operation metadata."""
        with tempfile.TemporaryDirectory() as tmpdir:
            content = RecordingContent(
                Path(tmpdir) / "Semana 1" / "video.mp4",
                1700000000,
                "https://idat628-my.sharepoint.com/:v:/r/video.mp4",
            )
            dl = RecordingDownloader(
                [],
                "idat628.sharepoint.com",
                "idat628-my.sharepoint.com",
                AsyncRateLimiter(0.0),
            )
            http_cause = urllib.error.HTTPError(
                content.url, 502, "Bad Gateway", hdrs=None, fp=None
            )
            with patch(
                "idat_sync.infrastructure.downloaders.yt_dlp.YoutubeDL"
            ) as mock_ydl:
                dl_mock = mock_ydl.return_value.__enter__.return_value
                dl_mock.download.side_effect = DownloadError(
                    "HTTP Error 502", exc_info=(type(http_cause), http_cause, None)
                )
                with self.assertRaises(RemoteServiceError) as ctx:
                    await dl.download(content)
                assert ctx.exception.service == "SharePoint"
                assert ctx.exception.status_code == 502
                assert ctx.exception.is_network is False

            url_cause = urllib.error.URLError("offline")
            with patch(
                "idat_sync.infrastructure.downloaders.yt_dlp.YoutubeDL"
            ) as mock_ydl:
                dl_mock = mock_ydl.return_value.__enter__.return_value
                dl_mock.download.side_effect = DownloadError(
                    "Unable to download", exc_info=(type(url_cause), url_cause, None)
                )
                with self.assertRaises(RemoteServiceError) as ctx:
                    await dl.download(content)
                assert ctx.exception.service == "SharePoint"
                assert ctx.exception.status_code is None
                assert ctx.exception.is_network is True

            with patch(
                "idat_sync.infrastructure.downloaders.yt_dlp.YoutubeDL"
            ) as mock_ydl:
                dl_mock = mock_ydl.return_value.__enter__.return_value
                dl_mock.download.side_effect = OSError("disk full")
                with self.assertRaisesRegex(FileSystemError, "disk full") as fs_ctx:
                    await dl.download(content)
                assert fs_ctx.exception.operation == "write"

    async def test_task_orchestrator_channel_fifo_concurrency_errors_and_imports(  # pylint: disable=too-many-locals,too-many-statements
        self,
    ):
        """Verify TaskChannel FIFO, concurrency, idempotent close, and errors."""
        executed: list[str] = []
        g1_started = asyncio.Event()
        g2_started = asyncio.Event()

        class StubDownloader(Downloader[StringContent]):
            """Stub downloader recording execution and coordinating overlap."""

            content_type = StringContent

            def __init__(self, label: str, *, gate: bool = False):
                self.label = label
                self.gate = gate

            async def download(
                self,
                content: StringContent,
                on_progress: ports.ProgressCallback | None = None,
            ) -> None:
                del on_progress
                if content.path.name == "fail.txt":
                    raise CredentialsExpiredError("401 expired")
                if self.gate:
                    if self.label == "g1a":
                        g1_started.set()
                        await g2_started.wait()
                    elif self.label == "g2":
                        g2_started.set()
                        await g1_started.wait()
                executed.append(f"{self.label}:{content.path.name}")

        d1 = StubDownloader("g1a", gate=True)
        d2 = StubDownloader("g1b")
        d3 = StubDownloader("g2", gate=True)
        unregistered = StubDownloader("unknown")
        assert not hasattr(task_orchestrator_mod, "TaskOrchestrator")
        assert not hasattr(task_orchestrator_mod, "_default_run_task")

        channel = TaskChannel([[d1, d2], [d3]])
        with self.assertRaisesRegex(TypeError, "run_task"):
            channel.create_workers()  # type: ignore[call-arg]  # pylint: disable=no-value-for-parameter
        with self.assertRaisesRegex(ValueError, "Unregistered downloader"):
            channel.enqueue(
                DownloadTask(StringContent(Path("x.txt"), 0, ["x"]), unregistered)
            )

        workers = [
            asyncio.create_task(c)
            for c in channel.create_workers(lambda t: t.download())
        ]
        channel.enqueue(DownloadTask(StringContent(Path("a.txt"), 0, ["x"]), d1))
        channel.enqueue(DownloadTask(StringContent(Path("b.txt"), 0, ["x"]), d2))
        channel.enqueue(DownloadTask(StringContent(Path("c.txt"), 0, ["x"]), d3))
        channel.close()
        channel.close()  # idempotent
        await asyncio.gather(*workers)

        assert g1_started.is_set()
        assert g2_started.is_set()
        assert [x for x in executed if x.startswith("g1")] == [
            "g1a:a.txt",
            "g1b:b.txt",
        ]
        assert "g2:c.txt" in executed

        # Unhandled worker exception stops subsequent tasks in that group
        executed.clear()
        err_channel = TaskChannel([[d1, d2], [d3]])
        err_channel.enqueue(DownloadTask(StringContent(Path("fail.txt"), 0, ["x"]), d2))
        err_channel.enqueue(
            DownloadTask(StringContent(Path("after.txt"), 0, ["x"]), d2)
        )
        err_channel.close()
        with self.assertRaises(CredentialsExpiredError):
            await asyncio.gather(*err_channel.create_workers(lambda t: t.download()))
        assert "g1b:after.txt" not in executed

        orch_file = (
            Path(__file__).parent.parent
            / "src"
            / "idat_sync"
            / "application"
            / "task_orchestrator.py"
        )
        imported = [name for _, name in iter_module_imports(orch_file)]
        assert not any(
            matches_prefix(name, ("idat_sync.application.events", "threading"))
            for name in imported
        )

    async def test_idat_sync_courses_isolates_errors_and_aborts_on_auth_expired(  # pylint: disable=too-many-locals,too-many-statements
        self,
    ):
        """Isolate single-course failures and abort on CredentialsExpiredError."""
        c1 = Course(
            id=1,
            name="Course One",
            sections=[
                CourseSection(
                    id=1,
                    name="S1",
                    inline_contents=[StringContent(Path("c1.html"), 1, ["a"])],
                    modules=[],
                )
            ],
        )
        c2 = Course(
            id=2,
            name="Course Two",
            sections=[
                CourseSection(
                    id=2,
                    name="S2",
                    inline_contents=[StringContent(Path("c2.html"), 1, ["b"])],
                    modules=[],
                )
            ],
        )

        class StubFileSystem:
            """No-op FileSystemPort stub."""

            def ensure_dir(self, _path: Path) -> None:
                """No-op directory creation."""

            def scan_mtimes(self, _root: Path) -> dict[Path, int]:
                """Return empty mtime map."""
                return {}

        class StubStringDownloader(Downloader[StringContent]):
            """Stub StringDownloader recording target paths."""

            content_type = StringContent

            def __init__(self) -> None:
                self.downloaded: list[Path] = []

            async def download(
                self,
                content: StringContent,
                on_progress: ports.ProgressCallback | None = None,
            ) -> None:
                """Record downloaded path."""
                del on_progress
                self.downloaded.append(content.path)

        mock_course_gw = MagicMock(spec=CourseGateway)
        mock_course_gw.list_courses.return_value = [c1, c2]
        mock_course_gw.get_course_sections = AsyncMock(
            side_effect=lambda cid: c1.sections if cid == 1 else c2.sections
        )
        mock_rec_gw = MagicMock(spec=RecordingGateway)
        mock_rec_gw.fetch_recordings.side_effect = [
            RemoteServiceError("course 1 transient failure"),
            [],
        ]

        str_dl = StubStringDownloader()
        repo = CourseRepository(mock_course_gw, mock_rec_gw, [])
        dm = DownloadManager([str_dl], StubFileSystem())  # type: ignore[arg-type]
        sync = IDATSync(
            repo,
            dm,
            [[str_dl]],
            StubFileSystem(),  # type: ignore[arg-type]
            "Grabaciones",
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            with self.assertLogs("idat_sync", level="ERROR") as err_logs:
                events: list[SyncEvent] = [
                    event async for event in sync.sync_courses(tmpdir, [c1, c2])
                ]
            assert mock_rec_gw.fetch_recordings.call_count == 2
            assert str_dl.downloaded == [
                Path(tmpdir) / "Course One" / "S1" / "c1.html",
                Path(tmpdir) / "Course Two" / "S2" / "c2.html",
            ]
            assert any("course 1 transient failure" in m for m in err_logs.output)
            completed_courses = [
                (e.course.id, e.error)
                for e in events
                if isinstance(e, CourseSyncCompleted)
            ]
            assert completed_courses[0][0] == 1
            assert isinstance(completed_courses[0][1], RemoteServiceError)
            assert completed_courses[1] == (2, None)

            events.clear()
            str_dl.downloaded.clear()
            mock_rec_gw.fetch_recordings.reset_mock()
            mock_rec_gw.fetch_recordings.side_effect = [
                CredentialsExpiredError("token expired"),
                [],
            ]

            with self.assertRaises(CredentialsExpiredError):
                await _consume_events(sync.sync_courses(tmpdir, [c1, c2]), events)
            assert mock_rec_gw.fetch_recordings.call_count == 1
            aborted_courses = [e for e in events if isinstance(e, CourseSyncCompleted)]
            assert len(aborted_courses) == 1
            assert aborted_courses[0].course.id == 1
            assert isinstance(aborted_courses[0].error, CredentialsExpiredError)

    async def test_idat_sync_isolates_task_level_remote_and_filesystem_errors(self):
        """Isolate RemoteServiceError and FileSystemError while keeping bugs fatal."""

        class SelectiveFailingDownloader(Downloader[StringContent]):
            """Downloader raising configured errors per target filename."""

            content_type = StringContent

            def __init__(self) -> None:
                self.downloaded: list[Path] = []
                self.bugs_fatal = False

            async def download(
                self,
                content: StringContent,
                on_progress: ports.ProgressCallback | None = None,
            ) -> None:
                """Raise configured error or record success."""
                del on_progress
                if content.path.name == "remote_err.html":
                    raise RemoteServiceError("upstream 502")
                if content.path.name == "fs_err.html":
                    raise FileSystemError("disk full")
                if self.bugs_fatal and content.path.name == "bug.html":
                    raise RuntimeError("internal bug")
                self.downloaded.append(content.path)

        mock_fs = MagicMock(spec=FileSystemPort)
        mock_fs.scan_mtimes.return_value = {}
        mock_rec_gw = MagicMock(spec=RecordingGateway)
        mock_rec_gw.fetch_recordings = AsyncMock(return_value=[])
        dl = SelectiveFailingDownloader()
        course = Course(
            id=1,
            name="Resilient Course",
            sections=[
                CourseSection(
                    id=1,
                    name="S1",
                    inline_contents=[
                        StringContent(Path("remote_err.html"), 1, ["a"]),
                        StringContent(Path("fs_err.html"), 1, ["b"]),
                        StringContent(Path("ok.html"), 1, ["c"]),
                    ],
                )
            ],
        )
        bug_course = Course(
            id=2,
            name="Bug Course",
            sections=[
                CourseSection(
                    id=2,
                    name="S1",
                    inline_contents=[StringContent(Path("bug.html"), 1, ["x"])],
                )
            ],
        )
        mock_course_gw = MagicMock(spec=CourseGateway)
        mock_course_gw.get_course_sections = AsyncMock(
            side_effect=lambda cid: course.sections if cid == 1 else bug_course.sections
        )
        sync = IDATSync(
            CourseRepository(mock_course_gw, mock_rec_gw, []),
            DownloadManager([dl], mock_fs),
            [[dl]],
            mock_fs,
            "Grabaciones",
        )

        events = [e async for e in sync.sync_course(course, Path("out"))]
        assert dl.downloaded == [Path("out/S1/ok.html")]
        failed = {
            e.path.name: e.error for e in events if isinstance(e, TaskDownloadFailed)
        }
        assert set(failed) == {"remote_err.html", "fs_err.html"}
        assert isinstance(failed["remote_err.html"], RemoteServiceError)
        assert isinstance(failed["fs_err.html"], FileSystemError)
        assert isinstance(events[-1], CourseSyncCompleted)
        assert isinstance(events[-1].error, (RemoteServiceError, FileSystemError))

        dl.bugs_fatal = True
        with self.assertRaises(ExceptionGroup) as eg_ctx:
            _ = [e async for e in sync.sync_course(bug_course, Path("out2"))]
        assert [str(exc) for exc in eg_ctx.exception.exceptions] == ["internal bug"]

    async def test_idat_sync_cancels_sibling_group_tasks_on_credentials_expired(
        self,
    ):  # pylint: disable=too-many-locals,too-many-statements
        """Cancel sibling groups when a task raises CredentialsExpiredError."""
        sibling_started = asyncio.Event()
        discovery_started = asyncio.Event()

        class FailingDownloader(Downloader[StringContent]):
            """Stub downloader raising CredentialsExpiredError."""

            content_type = StringContent

            def can_handle(self, content: StringContent) -> bool:
                """Handle auth.html only."""
                return content.path.name == "auth.html"

            async def download(
                self,
                _content: StringContent,
                on_progress: ports.ProgressCallback | None = None,
            ) -> None:
                """Wait for sibling + discovery, then raise CredentialsExpiredError."""
                del on_progress
                await sibling_started.wait()
                await discovery_started.wait()
                raise CredentialsExpiredError("401 expired")

        class SiblingDownloader(Downloader[MoodleContent]):
            """Stub sibling downloader tracking cancellation."""

            content_type = MoodleContent

            def __init__(self) -> None:
                self.cancelled = False
                self.finished = False

            async def download(
                self,
                _content: MoodleContent,
                on_progress: ports.ProgressCallback | None = None,
            ) -> None:
                """Sleep until cancelled."""
                del on_progress
                sibling_started.set()
                try:
                    await asyncio.sleep(5)
                    self.finished = True
                except asyncio.CancelledError:
                    self.cancelled = True
                    raise

        mock_fs = MagicMock(spec=FileSystemPort)
        mock_fs.scan_mtimes.return_value = {}

        class StubMoodleStrategy(UrlContentStrategy):
            """Stub strategy resolving Moodle links without network I/O."""

            def can_handle(self, url: str) -> bool:
                """Accept moodle URLs."""
                return url.startswith("https://moodle/")

            async def list_url_content(
                self, url: str, filename: str, last_modified: int
            ) -> list[MoodleContent]:
                """Return a single MoodleContent item."""
                return [MoodleContent(Path(filename), last_modified, url)]

        c1 = Course(
            id=1,
            name="Sibling Cancel Course",
            sections=[
                CourseSection(
                    id=1,
                    name="S1",
                    inline_contents=[StringContent(Path("auth.html"), 1, ["a"])],
                    modules=[
                        CourseModule(
                            id=1,
                            name="M1",
                            contents=[
                                ModuleContent("sib.pdf", "https://moodle/sib.pdf", 1)
                            ],
                        )
                    ],
                )
            ],
        )
        discovery_cancelled = False

        async def _slow_recordings(_course: Course) -> list[RecordingContent]:
            nonlocal discovery_cancelled
            discovery_started.set()
            try:
                await asyncio.sleep(5)
            except asyncio.CancelledError:
                discovery_cancelled = True
                raise
            return []

        mock_course_gw = MagicMock(spec=CourseGateway)
        mock_course_gw.get_course_sections = AsyncMock(return_value=c1.sections)
        mock_rec_gw = MagicMock(spec=RecordingGateway)
        mock_rec_gw.fetch_recordings.side_effect = _slow_recordings

        failing_dl = FailingDownloader()
        sibling_dl = SiblingDownloader()
        repo = CourseRepository(mock_course_gw, mock_rec_gw, [StubMoodleStrategy()])

        dm = DownloadManager([failing_dl, sibling_dl], mock_fs)
        sync = IDATSync(repo, dm, [[failing_dl], [sibling_dl]], mock_fs, "Grabaciones")

        events: list[SyncEvent] = []

        with self.assertRaises(CredentialsExpiredError):
            await _consume_events(sync.sync_course(c1, Path("out")), events)

        assert sibling_dl.cancelled
        assert not sibling_dl.finished
        assert discovery_cancelled
        assert any(isinstance(e, TaskDownloadFailed) for e in events)
        assert isinstance(events[-1], CourseSyncCompleted)
        assert isinstance(events[-1].error, CredentialsExpiredError)

    async def test_idat_sync_cancels_active_worker_on_discovery_credentials_expired(
        self,
    ):
        """Cancel active download workers on discovery CredentialsExpiredError."""
        worker_started = asyncio.Event()
        worker_cancelled = False

        class SlowStringDownloader(Downloader[StringContent]):
            """Stub downloader that blocks until cancelled."""

            content_type = StringContent

            async def download(
                self,
                _content: StringContent,
                on_progress: ports.ProgressCallback | None = None,
            ) -> None:
                """Signal start and sleep until cancelled."""
                del on_progress
                nonlocal worker_cancelled
                worker_started.set()
                try:
                    await asyncio.sleep(5)
                except asyncio.CancelledError:
                    worker_cancelled = True
                    raise

        async def _failing_recordings(_course: Course) -> list[RecordingContent]:
            await worker_started.wait()
            raise CredentialsExpiredError("401 discovery expired")

        mock_course_gw = MagicMock(spec=CourseGateway)
        mock_course_gw.get_course_sections = AsyncMock(
            return_value=[
                CourseSection(
                    id=1,
                    name="S1",
                    inline_contents=[StringContent(Path("slow.html"), 1, ["a"])],
                )
            ]
        )
        mock_rec_gw = MagicMock(spec=RecordingGateway)
        mock_rec_gw.fetch_recordings.side_effect = _failing_recordings
        mock_fs = MagicMock(spec=FileSystemPort)
        mock_fs.scan_mtimes.return_value = {}

        dl = SlowStringDownloader()
        sync = IDATSync(
            CourseRepository(mock_course_gw, mock_rec_gw, []),
            DownloadManager([dl], mock_fs),
            [[dl]],
            mock_fs,
            "Grabaciones",
        )
        course = Course(
            id=1,
            name="Discovery Auth Fail",
        )
        events: list[SyncEvent] = []
        with self.assertRaisesRegex(CredentialsExpiredError, "401 discovery expired"):
            await _consume_events(sync.sync_course(course, Path("out")), events)

        assert worker_cancelled
        assert isinstance(events[-1], CourseSyncCompleted)
        assert isinstance(events[-1].error, CredentialsExpiredError)

    async def test_idat_sync_courses_isolates_pre_stream_error(self):
        """Isolate pre-stream IDATSyncError on course 1 and still sync course 2."""
        c1 = Course(id=1, name="Course One")
        c2 = Course(id=2, name="Course Two")
        mock_course_gw = MagicMock(spec=CourseGateway)
        mock_course_gw.get_course_sections = AsyncMock(
            side_effect=[
                RemoteServiceError("pre-stream 503"),
                [CourseSection(id=2, name="S2")],
            ]
        )
        mock_rec_gw = MagicMock(spec=RecordingGateway)
        mock_rec_gw.fetch_recordings = AsyncMock(return_value=[])
        mock_fs = MagicMock(spec=FileSystemPort)
        mock_fs.scan_mtimes.return_value = {}

        sync = IDATSync(
            CourseRepository(mock_course_gw, mock_rec_gw, []),
            DownloadManager([], mock_fs),
            [],
            mock_fs,
            "Grabaciones",
        )

        events = [event async for event in sync.sync_courses(Path("root"), [c1, c2])]
        completed = [
            (e.course.id, e.error) for e in events if isinstance(e, CourseSyncCompleted)
        ]
        assert completed[0][0] == 1
        assert isinstance(completed[0][1], RemoteServiceError)
        assert completed[1] == (2, None)

    async def test_idat_sync_list_courses_lazy_populate_and_filtering(self):  # pylint: disable=too-many-locals
        """Lazily populate sections and filter already-synced or empty artifacts."""
        c_lazy = Course(id=10, name="Lazy Course", category="IV.01.2026-III")

        sections_payload = [
            CourseSection(
                id=1,
                name="S1",
                inline_contents=[
                    StringContent(Path("empty.html"), 0, ["   "]),
                    StringContent(Path("synced.html"), 100, ["ok"]),
                    StringContent(Path("missing.html"), 100, ["new"]),
                ],
                modules=[],
            )
        ]

        mock_course_gw = MagicMock(spec=CourseGateway)
        mock_course_gw.list_courses.return_value = [c_lazy]
        mock_course_gw.get_course_sections = AsyncMock(return_value=sections_payload)
        mock_rec_gw = MagicMock(spec=RecordingGateway)
        mock_rec_gw.fetch_recordings.return_value = []

        fs = LocalFileSystemAdapter()
        str_dl = StringDownloader()
        repo = CourseRepository(mock_course_gw, mock_rec_gw, [])
        dm = DownloadManager([str_dl], fs)
        sync = IDATSync(repo, dm, [[str_dl]], fs, "Grabaciones")

        assert await sync.list_courses() == [c_lazy]

        with tempfile.TemporaryDirectory() as tmpdir:
            course_dir = Path(tmpdir) / "Lazy Course"
            synced_file = course_dir / "S1" / "synced.html"
            synced_file.parent.mkdir(parents=True, exist_ok=True)
            synced_file.write_text("ok", encoding="utf-8")
            os.utime(synced_file, (200, 200))

            events: list[SyncEvent] = [
                event async for event in sync.sync_course(c_lazy, course_dir)
            ]

            mock_course_gw.get_course_sections.assert_awaited_once_with(c_lazy.id)
            mock_course_gw.get_assignments.assert_not_called()
            missing_file = course_dir / "S1" / "missing.html"
            assert events[0] == CourseSyncStarted(c_lazy, course_dir)
            assert events[-1] == CourseSyncCompleted(c_lazy, None)
            assert (
                CourseFileDiscovered(
                    c_lazy, synced_file, ContentSyncState.SYNCED, queued=False
                )
                in events
            )
            assert (
                CourseFileDiscovered(c_lazy, missing_file, ContentSyncState.NEW)
                in events
            )
            assert CourseDiscoveryCompleted(c_lazy, 1, 1) in events
            assert TaskDownloadStarted(missing_file) in events
            assert TaskDownloadCompleted(missing_file) in events
            assert events.index(
                CourseFileDiscovered(c_lazy, missing_file, ContentSyncState.NEW)
            ) < events.index(TaskDownloadStarted(missing_file))
            assert all(
                not (
                    isinstance(e, CourseFileDiscovered) and e.path.name == "empty.html"
                )
                for e in events
            )
            with self.assertRaisesRegex(TypeError, "progress_listener"):
                sync.sync_course(c_lazy, course_dir, progress_listener=None)  # type: ignore[call-arg]  # pylint: disable=unexpected-keyword-arg

    def test_sync_events_contract_log_sync_event_and_ports_cleanup(self):  # pylint: disable=too-many-locals,too-many-statements
        """Verify SyncEvent immutability and log_sync_event log levels."""
        assert not hasattr(ports, "SyncProgressPort")
        assert hasattr(events_mod, "SyncEvent")
        assert not hasattr(events_mod, "CourseFilesDiscovered")
        assert not hasattr(events_mod, "EventPublisher")
        assert not hasattr(events_mod, "noop_publisher")

        course = Course(id=1, name="Algebra")
        started = events_mod.CourseSyncStarted(
            course=course,
            course_dir=Path("/tmp/Algebra"),  # noqa: S108
        )
        file_discovered = events_mod.CourseFileDiscovered(
            course=course,
            path=Path("/tmp/Algebra/b.pdf"),  # noqa: S108
            state=ContentSyncState.NEW,
        )
        discovery_done = events_mod.CourseDiscoveryCompleted(
            course=course,
            synced_count=1,
            pending_count=1,
        )
        t_start = events_mod.TaskDownloadStarted(path=Path("/tmp/Algebra/b.pdf"))  # noqa: S108
        t_prog = events_mod.TaskDownloadProgress(
            path=Path("/tmp/Algebra/b.pdf"),  # noqa: S108
            downloaded=512,
            total=1024,
        )
        t_done = events_mod.TaskDownloadCompleted(path=Path("/tmp/Algebra/b.pdf"))  # noqa: S108
        t_fail = events_mod.TaskDownloadFailed(
            path=Path("/tmp/Algebra/b.pdf"),  # noqa: S108
            error=FileSystemError("disk full"),
        )
        c_ok = events_mod.CourseSyncCompleted(course=course)
        c_err = events_mod.CourseSyncCompleted(
            course=course, error=RemoteServiceError("boom")
        )
        r_start = events_mod.CourseRefreshStarted(
            course=course,
            course_dir=Path("/tmp/Algebra"),  # noqa: S108
        )
        r_ok = events_mod.CourseRefreshCompleted(course=course)
        r_err = events_mod.CourseRefreshCompleted(
            course=course, error=RemoteServiceError("refresh boom")
        )
        assert isinstance(t_fail.error, IDATSyncError)
        assert isinstance(c_err.error, IDATSyncError)
        assert isinstance(r_err.error, IDATSyncError)

        for ev in (
            started,
            file_discovered,
            discovery_done,
            t_start,
            t_prog,
            t_done,
            t_fail,
            c_ok,
            c_err,
            r_start,
            r_ok,
            r_err,
        ):
            assert dataclasses.is_dataclass(ev)
            with self.assertRaises(dataclasses.FrozenInstanceError):
                setattr(ev, "course" if hasattr(ev, "course") else "path", None)

        with self.assertLogs("idat_sync", level="DEBUG") as cm:
            events_mod.log_sync_event(started)
            events_mod.log_sync_event(file_discovered)
            events_mod.log_sync_event(discovery_done)
            events_mod.log_sync_event(t_start)
            events_mod.log_sync_event(t_prog)
            events_mod.log_sync_event(t_done)
            events_mod.log_sync_event(c_ok)
            events_mod.log_sync_event(t_fail)
            events_mod.log_sync_event(c_err)
            events_mod.log_sync_event(r_start)
            events_mod.log_sync_event(r_ok)
            events_mod.log_sync_event(r_err)

        assert [r.levelname for r in cm.records] == [
            "INFO",
            "DEBUG",
            "INFO",
            "INFO",
            "INFO",
            "INFO",
            "ERROR",
            "ERROR",
            "INFO",
            "INFO",
            "ERROR",
        ]
        assert any("Course 'Algebra': 1 synced, 1 pending." in msg for msg in cm.output)
        assert any("Refreshing course 'Algebra'..." in msg for msg in cm.output)
        assert any("Refreshed course 'Algebra'." in msg for msg in cm.output)
        assert any(
            "Failed refreshing course 'Algebra': refresh boom" in msg
            for msg in cm.output
        )

    async def test_bootstrap_configure_logging_and_event_logging(self):
        """Configure logger handlers idempotently and avoid legacy publish attrs."""
        with tempfile.TemporaryDirectory() as tmpdir:
            log_file = Path(tmpdir) / "nested" / "logs" / "app.log"
            logger1 = configure_logging(log_file)
            logger2 = configure_logging(log_file)
            try:
                assert logger1 is logger2
                assert logger2.name == "idat_sync"
                assert logger2.level == logging.INFO
                assert not logger2.propagate
                assert len(logger2.handlers) == 2
                assert any(isinstance(h, logging.FileHandler) for h in logger2.handlers)
                assert any(
                    type(h) is logging.StreamHandler  # pylint: disable=unidiomatic-typecheck
                    for h in logger2.handlers
                )
            finally:
                for h in list(logger2.handlers):
                    h.close()
                    logger2.removeHandler(h)

        mock_ctx = MagicMock()
        mock_ctx.with_cookies.return_value = mock_ctx
        mock_ctx.with_auto_retry.return_value = mock_ctx
        mock_personal_site = MagicMock()
        mock_personal_site.url = "https://idat628-my.sharepoint.com/personal/u"
        mock_ctx.web.current_user.get_personal_site.return_value.execute_query_async = (
            AsyncMock(return_value=mock_personal_site)
        )

        credentials = {
            "token": "tok123",
            "sharepoint_storage_state": {
                "cookies": [
                    {"name": "FedAuth", "value": "v", "domain": ".sharepoint.com"}
                ]
            },
        }
        with (
            patch(
                "idat_sync.infrastructure.sharepoint_client.ClientContext",
                return_value=mock_ctx,
            ),
            patch(
                "idat_sync.infrastructure.rate_limiter.asyncio.sleep",
                new_callable=AsyncMock,
            ),
        ):
            service = await create_sync_service(
                credentials,  # type: ignore[arg-type]
                config=SyncConfig(request_delay=0.0),
            )

        assert not hasattr(service, "publish")
        assert not hasattr(service, "task_orchestrator")
        assert len(service.downloader_groups) == 3

    async def test_string_downloader_writes_atomically_and_cleans_up_on_error(
        self,
    ):
        """Write StringContent via .part file and unlink .part on replace error."""
        dl = StringDownloader()
        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "sub" / "note.html"
            part_path = target.with_name("note.html.part")

            progress_calls: list[tuple[int, int | None]] = []
            with patch.object(
                Path, "replace", autospec=True, wraps=Path.replace
            ) as mock_replace:
                await dl.download(
                    StringContent(target, 0, ["  <p>Hola</p>  "]),
                    on_progress=lambda d, t: progress_calls.append((d, t)),
                )

            mock_replace.assert_called_once_with(
                windows_long_path(part_path), windows_long_path(target)
            )
            assert target.read_text(encoding="utf-8") == "<p>Hola</p>"
            assert not part_path.exists()
            assert not progress_calls

            with (
                patch.object(Path, "replace", side_effect=OSError("disk error")),
                self.assertRaisesRegex(FileSystemError, "disk error") as err_ctx,
            ):
                await dl.download(StringContent(target, 0, ["<p>Corrupted</p>"]))
            assert isinstance(err_ctx.exception.__cause__, OSError)
            assert err_ctx.exception.operation == "write"

            assert target.read_text(encoding="utf-8") == "<p>Hola</p>"
            assert not part_path.exists()

    async def test_idat_sync_lazy_assignments_ordering_skip_and_once_reuse(self):  # pylint: disable=too-many-locals
        """Skip get_assignments when unused, fetch after sections, and reuse once."""
        call_order: list[str] = []
        mock_course_gw = MagicMock(spec=CourseGateway)

        async def _get_sections(course_id: int) -> list[CourseSection]:
            call_order.append(f"sections:{course_id}")
            if course_id == 1:
                return [
                    CourseSection(
                        id=10,
                        name="S1",
                        inline_contents=[
                            StringContent(Path("info.html"), 1, ["<p>1</p>"])
                        ],
                    )
                ]
            if course_id == 2:
                return [
                    CourseSection(
                        id=20,
                        name="S1",
                        modules=[
                            CourseModule(id=201, name="Tarea A", is_assignment=True)
                        ],
                    )
                ]
            return [
                CourseSection(
                    id=30,
                    name="S1",
                    modules=[CourseModule(id=301, name="Tarea B", is_assignment=True)],
                )
            ]

        async def _get_assignments() -> Assignments:
            call_order.append("assignments")
            return Assignments(
                [
                    Assignment(
                        id=501,
                        module_id=201,
                        course_id=2,
                        name="Tarea A",
                        inline_contents=[
                            StringContent(
                                Path("Tarea A-[501]-intro.html"), 1, ["<p>A</p>"]
                            )
                        ],
                    ),
                    Assignment(
                        id=502,
                        module_id=301,
                        course_id=3,
                        name="Tarea B",
                        inline_contents=[
                            StringContent(
                                Path("Tarea B-[502]-intro.html"), 1, ["<p>B</p>"]
                            )
                        ],
                    ),
                ]
            )

        mock_course_gw.get_course_sections = AsyncMock(side_effect=_get_sections)
        mock_course_gw.get_assignments = AsyncMock(side_effect=_get_assignments)
        mock_rec_gw = MagicMock(spec=RecordingGateway)
        mock_rec_gw.fetch_recordings = AsyncMock(return_value=[])

        fs = LocalFileSystemAdapter()
        str_dl = StringDownloader()
        sync = IDATSync(
            CourseRepository(mock_course_gw, mock_rec_gw, []),
            DownloadManager([str_dl], fs),
            [[str_dl]],
            fs,
            "Grabaciones",
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            # Syncing only a course without assignments never calls get_assignments
            c_no_assign = Course(id=1, name="NoAssign")
            _ = [e async for e in sync.sync_courses(tmpdir, [c_no_assign])]
            mock_course_gw.get_assignments.assert_not_awaited()

            call_order.clear()
            c1 = Course(id=1, name="C1")
            c2 = Course(id=2, name="C2")
            c3 = Course(id=3, name="C3")
            events = [e async for e in sync.sync_courses(tmpdir, [c1, c2, c3])]

        assert call_order == ["sections:1", "sections:2", "assignments", "sections:3"]
        mock_course_gw.get_assignments.assert_awaited_once()
        discovered_c3 = [
            e.path
            for e in events
            if isinstance(e, CourseFileDiscovered) and e.course.id == 3
        ]
        assert len(discovered_c3) == 1
        assert discovered_c3[0].name == "Tarea B-[502]-intro.html"

    async def test_idat_sync_isolates_assignment_remote_error_and_retries(self):
        """Isolate assignment RemoteServiceError per course and retry later."""
        mock_course_gw = MagicMock(spec=CourseGateway)

        async def _get_sections(course_id: int) -> list[CourseSection]:
            return [
                CourseSection(
                    id=course_id * 10,
                    name="S1",
                    inline_contents=[StringContent(Path("ok.html"), 1, ["<p>ok</p>"])],
                    modules=[
                        CourseModule(
                            id=course_id * 100, name="Tarea", is_assignment=True
                        )
                    ],
                )
            ]

        mock_course_gw.get_course_sections = AsyncMock(side_effect=_get_sections)
        mock_course_gw.get_assignments = AsyncMock(
            side_effect=[
                RemoteServiceError("assignment 502"),
                Assignments(
                    [
                        Assignment(
                            id=9,
                            module_id=200,
                            course_id=2,
                            name="Tarea",
                            inline_contents=[
                                StringContent(
                                    Path("Tarea-[9]-intro.html"), 1, ["<p>b</p>"]
                                )
                            ],
                        )
                    ]
                ),
            ]
        )
        mock_rec_gw = MagicMock(spec=RecordingGateway)
        mock_rec_gw.fetch_recordings = AsyncMock(return_value=[])

        fs = LocalFileSystemAdapter()
        str_dl = StringDownloader()
        sync = IDATSync(
            CourseRepository(mock_course_gw, mock_rec_gw, []),
            DownloadManager([str_dl], fs),
            [[str_dl]],
            fs,
            "Grabaciones",
        )

        with (
            tempfile.TemporaryDirectory() as tmpdir,
            self.assertLogs("idat_sync", level=logging.ERROR) as log_cm,
        ):
            events = [
                e
                async for e in sync.sync_courses(
                    tmpdir, [Course(id=1, name="C1"), Course(id=2, name="C2")]
                )
            ]
            assert (Path(tmpdir) / "C1" / "S1" / "ok.html").is_file()
            assert (
                Path(tmpdir) / "C2" / "S1" / "Tarea-[200]" / "Tarea-[9]-intro.html"
            ).is_file()

        assert any(
            "assignment 502" in msg or "Failed fetching assignments" in msg
            for msg in log_cm.output
        )
        assert mock_course_gw.get_assignments.await_count == 2
        completed = [e for e in events if isinstance(e, CourseSyncCompleted)]
        assert isinstance(completed[0].error, RemoteServiceError)
        assert completed[1].error is None

    async def test_idat_sync_aborts_immediately_on_assignments_auth_expired(self):
        """Abort remaining courses if get_assignments raises CredentialsExpiredError."""
        mock_course_gw = MagicMock(spec=CourseGateway)
        mock_course_gw.get_course_sections = AsyncMock(
            return_value=[
                CourseSection(
                    id=10,
                    name="S1",
                    modules=[CourseModule(id=100, name="Tarea", is_assignment=True)],
                )
            ]
        )
        mock_course_gw.get_assignments = AsyncMock(
            side_effect=CredentialsExpiredError("assignment 401")
        )
        mock_rec_gw = MagicMock(spec=RecordingGateway)
        mock_rec_gw.fetch_recordings = AsyncMock(return_value=[])
        fs = MagicMock(spec=FileSystemPort)
        fs.scan_mtimes.return_value = {}
        sync = IDATSync(
            CourseRepository(mock_course_gw, mock_rec_gw, []),
            DownloadManager([], fs),
            [],
            fs,
            "Grabaciones",
        )

        events: list[SyncEvent] = []
        with self.assertRaises(CredentialsExpiredError):
            await _consume_events(
                sync.sync_courses(
                    Path("root"), [Course(id=1, name="C1"), Course(id=2, name="C2")]
                ),
                events,
            )

        mock_course_gw.get_course_sections.assert_awaited_once_with(1)
        completed = [e for e in events if isinstance(e, CourseSyncCompleted)]
        assert len(completed) == 1
        assert isinstance(completed[0].error, CredentialsExpiredError)

    async def test_idat_sync_aclose_and_context_manager_run_all_closers_once(self):
        """Run all registered closers once and surface the first error."""
        mock_repo = MagicMock(spec=CourseRepository)
        fs = LocalFileSystemAdapter()
        dm = DownloadManager([], fs)

        closer_a = AsyncMock(side_effect=RuntimeError("closer_a failed"))
        closer_b = AsyncMock()
        sync = IDATSync(
            mock_repo, dm, [], fs, "Grabaciones", closers=[closer_a, closer_b]
        )

        with self.assertRaisesRegex(RuntimeError, "closer_a failed"):
            await sync.aclose()

        closer_a.assert_awaited_once_with()
        closer_b.assert_awaited_once_with()
        await sync.aclose()
        closer_a.assert_awaited_once_with()
        closer_b.assert_awaited_once_with()

        closer_c = AsyncMock()
        async with IDATSync(
            mock_repo, dm, [], fs, "Grabaciones", closers=[closer_c]
        ) as ctx_sync:
            assert isinstance(ctx_sync, IDATSync)
        closer_c.assert_awaited_once_with()

    async def test_idat_sync_streaming_overlap_disambiguation_and_fifo(  # pylint: disable=too-many-locals,too-many-statements
        self,
    ):
        """Overlap discovery with downloads, disambiguate paths, and keep FIFO order."""
        long_name = f"{'L' * 236}.pdf"
        release_recordings = asyncio.Event()

        class TrackingDownloader(Downloader[MoodleContent]):
            """Downloader tracking whether downloads finish before discovery ends."""

            content_type = MoodleContent

            def __init__(self) -> None:
                self.downloaded: list[Path] = []

            async def download(
                self,
                content: MoodleContent,
                on_progress: ports.ProgressCallback | None = None,
            ) -> None:
                del on_progress
                self.downloaded.append(content.path)
                release_recordings.set()

        class TrackingRecordingDownloader(Downloader[RecordingContent]):
            """Downloader tracking recording paths."""

            content_type = RecordingContent

            def __init__(self) -> None:
                self.downloaded: list[Path] = []

            async def download(
                self,
                content: RecordingContent,
                on_progress: ports.ProgressCallback | None = None,
            ) -> None:
                del on_progress
                self.downloaded.append(content.path)

        course = Course(
            id=1,
            name="Course",
            sections=[
                CourseSection(
                    id=10,
                    name="Sec",
                    modules=[
                        CourseModule(
                            id=1,
                            name="Mod",
                            contents=[
                                ModuleContent(
                                    "guia.pdf", "http://a/1", 10, filepath="/Parte 1/"
                                ),
                                ModuleContent(
                                    "guia.pdf", "http://a/2", 20, filepath="/parte 1/"
                                ),
                                ModuleContent(
                                    "guia.pdf", "http://a/3", 30, filepath="/Parte 1/"
                                ),
                            ],
                        ),
                        CourseModule(
                            id=3,
                            name="Mod",
                            contents=[
                                ModuleContent(long_name, "http://a/7", 70),
                                ModuleContent(long_name, "http://a/8", 80),
                            ],
                        ),
                        CourseModule(
                            id=4,
                            name="Mod",
                            contents=[
                                ModuleContent("1." + "x" * 238, "http://a/9", 85),
                                ModuleContent("1." + "x" * 238, "http://a/10", 86),
                            ],
                        ),
                        CourseModule(id=5, name="Tarea", is_assignment=True),
                    ],
                )
            ],
        )
        course_dir = Path("Course")
        call_order: list[str] = []

        async def _get_sections(_course_id: int) -> list[CourseSection]:
            call_order.append("sections")
            return course.sections

        async def _slow_assignments() -> Assignments:
            call_order.append("assignments")
            await release_recordings.wait()
            return Assignments(
                [
                    Assignment(
                        id=50,
                        module_id=5,
                        course_id=1,
                        name="Tarea",
                        contents=[
                            ModuleContent("enunciado.pdf", "http://a/assign", 88)
                        ],
                    )
                ]
            )

        async def _slow_recordings(_course: Course) -> list[RecordingContent]:
            await release_recordings.wait()
            return [
                RecordingContent(Path("Semana 1/video.mp4"), 90, "http://v/1"),
                RecordingContent(Path("Semana 1/video.mp4"), 95, "http://v/2"),
            ]

        mock_course_gw = MagicMock(spec=CourseGateway)
        mock_course_gw.get_course_sections = AsyncMock(side_effect=_get_sections)
        mock_course_gw.get_assignments = AsyncMock(side_effect=_slow_assignments)
        mock_recording_gw = MagicMock(spec=RecordingGateway)
        mock_recording_gw.fetch_recordings = AsyncMock(side_effect=_slow_recordings)
        mock_strategy = MagicMock(spec=UrlContentStrategy)
        mock_strategy.can_handle.return_value = True
        mock_strategy.list_url_content = AsyncMock(
            side_effect=lambda url, filename, ts: [
                MoodleContent(Path(filename), ts, url)
            ]
        )
        repo = CourseRepository(mock_course_gw, mock_recording_gw, [mock_strategy])
        mock_fs = MagicMock(spec=FileSystemPort)
        mock_fs.scan_mtimes.return_value = {}
        moodle_dl = TrackingDownloader()
        rec_dl = TrackingRecordingDownloader()
        sync = IDATSync(
            repo,
            DownloadManager([moodle_dl, rec_dl], mock_fs),
            [[moodle_dl], [rec_dl]],
            mock_fs,
            "Grabaciones",
        )

        events = [ev async for ev in sync.sync_course(course, course_dir)]

        assert call_order == ["sections", "assignments"]
        discovery_idx = events.index(CourseDiscoveryCompleted(course, 0, 10))
        assert any(isinstance(e, TaskDownloadCompleted) for e in events[:discovery_idx])
        discovered_paths = [
            e.path for e in events if isinstance(e, CourseFileDiscovered)
        ]
        assert len(discovered_paths) == 10
        assert len({p.as_posix().casefold() for p in discovered_paths}) == 10
        for p in discovered_paths:
            assert len(p.name) <= 240
            assert events.index(
                CourseFileDiscovered(course, p, ContentSyncState.NEW)
            ) < events.index(TaskDownloadStarted(p))
        assert Path("Course/Sec/Mod-[1]/Parte 1/guia.pdf") in discovered_paths
        assert Path("Course/Sec/Mod-[1]/parte 1/guia (2).pdf") in discovered_paths
        assert Path("Course/Sec/Mod-[1]/Parte 1/guia (3).pdf") in discovered_paths
        assert Path(f"Course/Sec/Mod-[3]/{'L' * 232} (2).pdf") in discovered_paths
        assert Path(f"Course/Sec/Mod-[4]/1.{'x' * 234} (2)") in discovered_paths
        assert Path("Course/Sec/Tarea-[5]/enunciado.pdf") in discovered_paths
        assert Path("Course/Grabaciones/Semana 1/video (2).mp4") in discovered_paths
        assert CourseDiscoveryCompleted(course, 0, 10) in events
        assert events[-1] == CourseSyncCompleted(course, None)

    async def test_idat_sync_throttles_progress_and_blocks_late_callbacks(self):  # pylint: disable=too-many-locals,too-many-statements
        """Throttle TaskDownloadProgress per task and ignore callbacks after finish."""
        mod = CourseModule(
            id=10,
            name="M1",
            contents=[
                ModuleContent("outdated.pdf", "https://a/1", 200),
                ModuleContent("new.pdf", "https://a/2", 200),
            ],
        )
        course = Course(
            id=7,
            name="Progress",
            sections=[CourseSection(id=1, name="S1", modules=[mod])],
        )
        captured_cbs: list[ports.ProgressCallback] = []
        clock = [10.00]

        class FakeProgressDownloader(Downloader[MoodleContent]):
            """Emit rapid ticks and save callback for post-completion invocation."""

            content_type = MoodleContent

            async def download(
                self,
                content: MoodleContent,
                on_progress: ports.ProgressCallback | None = None,
            ) -> None:
                assert on_progress is not None
                captured_cbs.append(on_progress)
                if content.path.name == "outdated.pdf":
                    for ts, done in (
                        (10.00, 100),
                        (10.05, 200),
                        (10.10, 300),
                        (10.16, 400),
                    ):
                        clock[0] = ts
                        on_progress(done, 1000)
                else:
                    clock[0] = 20.00
                    on_progress(50, None)
                    raise RemoteServiceError("boom")

        mock_strategy = MagicMock(spec=UrlContentStrategy)
        mock_strategy.can_handle.return_value = True
        mock_strategy.list_url_content = AsyncMock(
            side_effect=lambda url, fn, ts: [MoodleContent(Path(fn), ts, url)]
        )
        cancel_mod = CourseModule(
            id=11,
            name="M1",
            contents=[ModuleContent("slow.pdf", "https://a/3", 100)],
        )
        c_cancel = Course(
            id=8,
            name="CancelProgress",
            sections=[CourseSection(id=1, name="S1", modules=[cancel_mod])],
        )
        mock_course_gw = MagicMock(spec=CourseGateway)
        mock_course_gw.get_course_sections = AsyncMock(
            side_effect=lambda cid: course.sections if cid == 7 else c_cancel.sections
        )
        mock_rec_gw = MagicMock(spec=RecordingGateway)
        mock_rec_gw.fetch_recordings = AsyncMock(return_value=[])
        repo = CourseRepository(mock_course_gw, mock_rec_gw, [mock_strategy])

        outdated_path = Path("Course/S1/M1-[10]/outdated.pdf")
        new_path = Path("Course/S1/M1-[10]/new.pdf")
        mock_fs = MagicMock(spec=FileSystemPort)
        mock_fs.scan_mtimes.return_value = {outdated_path: 100}

        dl = FakeProgressDownloader()
        sync = IDATSync(
            repo,
            DownloadManager([dl], file_system=mock_fs),
            [[dl]],
            mock_fs,
            recordings_folder_name="Grabaciones",
            progress_interval=0.15,
        )

        with patch(
            "idat_sync.application.sync_service.time.monotonic",
            side_effect=lambda: clock[0],
        ):
            events = [ev async for ev in sync.sync_course(course, Path("Course"))]

        # Fire stale callbacks after sync finished
        clock[0] = 99.0
        for cb in captured_cbs:
            cb(999, 1000)

        assert (
            CourseFileDiscovered(course, outdated_path, ContentSyncState.OUTDATED)
            in events
        )
        assert CourseFileDiscovered(course, new_path, ContentSyncState.NEW) in events

        outdated_progress = [
            e
            for e in events
            if isinstance(e, TaskDownloadProgress) and e.path == outdated_path
        ]
        assert outdated_progress == [
            TaskDownloadProgress(outdated_path, 100, 1000),
            TaskDownloadProgress(outdated_path, 400, 1000),
        ]
        assert (
            events.index(TaskDownloadStarted(outdated_path))
            < events.index(outdated_progress[0])
            < events.index(outdated_progress[1])
            < events.index(TaskDownloadCompleted(outdated_path))
        )
        assert TaskDownloadProgress(new_path, 50, None) in events
        assert all(
            not (isinstance(e, TaskDownloadProgress) and e.downloaded == 999)
            for e in events
        )

        # Also verify stale callbacks after cancellation emit nothing
        cancel_started = asyncio.Event()
        cancel_cbs: list[ports.ProgressCallback] = []

        class HangingProgressDownloader(Downloader[MoodleContent]):
            """Hold download open until cancelled while saving callback."""

            content_type = MoodleContent

            async def download(
                self,
                content: MoodleContent,
                on_progress: ports.ProgressCallback | None = None,
            ) -> None:
                del content
                assert on_progress is not None
                cancel_cbs.append(on_progress)
                cancel_started.set()
                await asyncio.Future()

        hang_dl = HangingProgressDownloader()
        cancel_sync = IDATSync(
            repo,
            DownloadManager([hang_dl], file_system=mock_fs),
            [[hang_dl]],
            mock_fs,
            recordings_folder_name="Grabaciones",
            progress_interval=0.0,
        )

        async def consume_cancel() -> None:
            async for ev in cancel_sync.sync_course(c_cancel, Path("CancelCourse")):
                assert not isinstance(ev, TaskDownloadProgress)

        cancel_task = asyncio.create_task(consume_cancel())
        await asyncio.wait_for(cancel_started.wait(), timeout=2.0)
        cancel_task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await cancel_task
        assert len(cancel_cbs) == 1
        cancel_cbs[0](123, 1000)

    async def test_windows_long_paths_work_across_filesystem_and_downloaders(self):  # pylint: disable=too-many-locals,too-many-statements
        """Support >260 char Windows paths across filesystem and all downloaders."""
        tmpdir = tempfile.mkdtemp()
        try:
            tmp_path = Path(tmpdir)
            deep_dir = tmp_path / ("a" * 90) / ("b" * 90) / ("c" * 90)
            deep_string = deep_dir / "notes.txt"
            deep_moodle = deep_dir / "slides.pdf"
            deep_sp = deep_dir / "handout.docx"
            deep_rec = deep_dir / "lecture.mp4"
            abs_deep_string = await asyncio.to_thread(os.path.abspath, deep_string)
            assert len(abs_deep_string) > 260

            fs = LocalFileSystemAdapter()
            fs.ensure_dir(deep_dir)

            await StringDownloader().download(
                StringContent(deep_string, 0, ["hello long path"])
            )

            mock_moodle = MagicMock()

            async def write_moodle(_url: str, dest, on_progress=None) -> None:
                del on_progress
                dest.write(b"moodle-bytes")

            mock_moodle.download_file = AsyncMock(side_effect=write_moodle)
            await MoodleDownloader(mock_moodle).download(
                MoodleContent(deep_moodle, 10, "https://example.edu/slides.pdf")
            )

            mock_sp = MagicMock()

            async def write_sp(_file_obj, dest, on_progress=None) -> None:
                del on_progress
                dest.write(b"sp-bytes")

            mock_sp.download_file = AsyncMock(side_effect=write_sp)
            await SharepointDownloader(mock_sp).download(
                SharepointContent(deep_sp, 20, MagicMock())
            )

            mtimes = fs.scan_mtimes(tmp_path)
            assert deep_string in mtimes
            assert deep_moodle in mtimes
            assert deep_sp in mtimes
            for key in mtimes:
                assert not str(key).startswith("\\\\?\\")
            assert fs.read_bytes(deep_string) == b"hello long path"

            rec_dl = RecordingDownloader(
                [],
                "idat628.sharepoint.com",
                "idat628-my.sharepoint.com",
                AsyncRateLimiter(0.0),
            )
            captured_outtmpl: list[str] = []

            def _deep_ydl(opts):
                captured_outtmpl.append(opts["outtmpl"])
                ctx = MagicMock()
                ctx.__enter__.return_value.download.side_effect = lambda _u: Path(
                    opts["outtmpl"]
                ).write_bytes(b"rec")
                return ctx

            with patch(
                "idat_sync.infrastructure.downloaders.yt_dlp.YoutubeDL",
                side_effect=_deep_ydl,
            ):
                await rec_dl.download(
                    RecordingContent(
                        deep_rec,
                        30,
                        "https://idat628-my.sharepoint.com/:v:/r/video.mp4",
                    )
                )
            prefix = "\\\\?\\" if platform.system() == "Windows" else ""
            deep_part = deep_rec.with_name(f"{deep_rec.name}.part") / deep_rec.name
            abs_deep_part = await asyncio.to_thread(os.path.abspath, deep_part)
            assert captured_outtmpl == [f"{prefix}{abs_deep_part}"]
        finally:
            shutil.rmtree(windows_long_path(tmpdir), ignore_errors=True)

    async def test_recording_downloader_aborts_progress_hook_on_task_cancellation(self):
        """Signal yt-dlp DownloadCancelled in progress hook after task cancel."""
        started = threading.Event()
        release = threading.Event()
        captured_hooks: list = []

        def fake_download(_urls):
            started.set()
            release.wait(timeout=2.0)

        with tempfile.TemporaryDirectory() as tmpdir:
            rec = RecordingContent(
                Path(tmpdir) / "Semana 1" / "video.mp4",
                1700000000,
                "https://idat628-my.sharepoint.com/:v:/r/video.mp4",
            )
            dl = RecordingDownloader(
                [],
                "idat628.sharepoint.com",
                "idat628-my.sharepoint.com",
                AsyncRateLimiter(0.0),
            )

            def fake_ydl_factory(opts):
                captured_hooks.extend(opts.get("progress_hooks", []))
                ctx = MagicMock()
                ctx.__enter__.return_value.download.side_effect = fake_download
                return ctx

            progress_ticks: list[tuple[int, int | None]] = []

            with patch(
                "idat_sync.infrastructure.downloaders.yt_dlp.YoutubeDL",
                side_effect=fake_ydl_factory,
            ):
                task = asyncio.create_task(
                    dl.download(
                        rec,
                        on_progress=lambda d, t: progress_ticks.append((d, t)),
                    )
                )
                await asyncio.to_thread(started.wait, 2.0)

                assert len(captured_hooks) == 1
                captured_hooks[0]({"status": "downloading", "downloaded_bytes": 128})
                await asyncio.sleep(0)
                assert progress_ticks == [(128, None)]

                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task

                with self.assertRaises(DownloadCancelled):
                    captured_hooks[0](
                        {"status": "downloading", "downloaded_bytes": 256}
                    )
                await asyncio.sleep(0)
                assert progress_ticks == [(128, None)]
                release.set()

    def test_recording_downloader_rejects_invalid_and_positional_concurrent_fragments(
        self,
    ):
        """Require keyword-only integer concurrent_fragments >= 1."""
        with self.assertRaises(TypeError):
            RecordingDownloader(  # type: ignore[misc]  # pylint: disable=too-many-function-args
                [],
                "idat628.sharepoint.com",
                "idat628-my.sharepoint.com",
                AsyncRateLimiter(0.0),
                6,
            )
        for bad_count in [0, -2, True, 1.5]:
            with (
                self.subTest(bad_count=bad_count),
                self.assertRaises(ValueError),
            ):
                RecordingDownloader(
                    [],
                    "idat628.sharepoint.com",
                    "idat628-my.sharepoint.com",
                    AsyncRateLimiter(0.0),
                    concurrent_fragments=bad_count,  # type: ignore[arg-type]
                )

    async def test_recording_downloader_configures_concurrent_fragments_and_retries(
        self,
    ):
        """Configure yt-dlp fragment concurrency, retries, and DASH format opts."""
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            rec = RecordingContent(
                root / "lecture.mp4",
                1700000000,
                "https://idat628-my.sharepoint.com/:v:/r/video.mp4",
            )
            for count, expected in [(None, 4), (6, 6)]:
                kwargs: dict[str, object] = (
                    {} if count is None else {"concurrent_fragments": count}
                )
                dl = RecordingDownloader(
                    [],
                    "idat628.sharepoint.com",
                    "idat628-my.sharepoint.com",
                    AsyncRateLimiter(0.0),
                    **kwargs,  # type: ignore[arg-type]
                )
                captured_opts: dict[str, object] = {}
                with patch(
                    "idat_sync.infrastructure.downloaders.yt_dlp.YoutubeDL",
                    side_effect=self._make_fake_ydl(b"mp4-bytes", captured_opts),
                ):
                    await dl.download(rec)

                assert dl.concurrent_fragments == expected
                assert captured_opts["concurrent_fragment_downloads"] == expected
                assert captured_opts["retries"] == 5
                assert captured_opts["fragment_retries"] == 5
                assert captured_opts["skip_unavailable_fragments"] is True
                assert captured_opts["format"] == "bestvideo+bestaudio/bestvideo"
                assert captured_opts["format_sort"] == ["proto:dash"]
                assert captured_opts["updatetime"] is False
                assert captured_opts["overwrites"] is True
                assert "socket_timeout" not in captured_opts
                retry_sleeps = captured_opts["retry_sleep_functions"]
                assert callable(retry_sleeps["http"])
                assert callable(retry_sleeps["fragment"])

    async def test_recording_downloader_retry_sleep_backoff_and_cancellation(self):  # pylint: disable=too-many-locals
        """Wait 1, 2, 4, 8, 16, 16s on cancel_event and abort on cancellation."""
        wait_calls: list[float | None] = []
        real_event_cls = threading.Event

        class SpyEvent(real_event_cls):
            """Spy threading.Event recording wait timeouts."""

            def wait(self, timeout: float | None = None) -> bool:
                wait_calls.append(timeout)
                return self.is_set()

        started = threading.Event()
        release = threading.Event()
        captured_opts: dict[str, object] = {}

        def fake_download(_urls):
            started.set()
            release.wait(timeout=2.0)

        def fake_ydl_factory(opts):
            captured_opts.update(opts)
            ctx = MagicMock()
            ctx.__enter__.return_value.download.side_effect = fake_download
            return ctx

        with tempfile.TemporaryDirectory() as tmpdir:
            rec = RecordingContent(
                Path(tmpdir) / "Semana 1" / "video.mp4",
                1700000000,
                "https://idat628-my.sharepoint.com/:v:/r/video.mp4",
            )
            dl = RecordingDownloader(
                [],
                "idat628.sharepoint.com",
                "idat628-my.sharepoint.com",
                AsyncRateLimiter(0.0),
            )
            with (
                patch(
                    "idat_sync.infrastructure.downloaders.threading.Event",
                    SpyEvent,
                ),
                patch(
                    "idat_sync.infrastructure.downloaders.yt_dlp.YoutubeDL",
                    side_effect=fake_ydl_factory,
                ),
            ):
                task = asyncio.create_task(dl.download(rec))
                try:
                    await asyncio.to_thread(started.wait, 2.0)

                    retry_sleeps = captured_opts["retry_sleep_functions"]
                    assert isinstance(retry_sleeps, dict)
                    for key in ("http", "fragment"):
                        wait_calls.clear()
                        results = [retry_sleeps[key](n=n) for n in range(6)]
                        assert results == [0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
                        assert wait_calls == [1, 2, 4, 8, 16, 16]

                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task

                    for key in ("http", "fragment"):
                        with self.assertRaises(DownloadCancelled):
                            retry_sleeps[key](n=0)
                finally:
                    release.set()

    async def test_recording_downloader_retry_sleep_wakes_on_cancel(self):
        """Wake a blocked retry_sleep immediately and raise DownloadCancelled."""
        sleeping = threading.Event()
        raised: list[BaseException] = []

        def fake_ydl_factory(opts):
            def fake_download(_urls):
                sleeping.set()
                try:
                    opts["retry_sleep_functions"]["http"](n=4)
                except DownloadCancelled as exc:
                    raised.append(exc)
                    raise

            ctx = MagicMock()
            ctx.__enter__.return_value.download.side_effect = fake_download
            return ctx

        with tempfile.TemporaryDirectory() as tmpdir:
            rec = RecordingContent(
                Path(tmpdir) / "Semana 1" / "video.mp4",
                1700000000,
                "https://idat628-my.sharepoint.com/:v:/r/video.mp4",
            )
            dl = RecordingDownloader(
                [],
                "idat628.sharepoint.com",
                "idat628-my.sharepoint.com",
                AsyncRateLimiter(0.0),
            )
            with patch(
                "idat_sync.infrastructure.downloaders.yt_dlp.YoutubeDL",
                side_effect=fake_ydl_factory,
            ):
                task = asyncio.create_task(dl.download(rec))
                await asyncio.to_thread(sleeping.wait, 2.0)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await asyncio.wait_for(task, timeout=2.0)

        assert len(raised) == 1
        assert isinstance(raised[0], DownloadCancelled)

    def test_recording_downloader_can_handle_dual_hosts(self):
        """Match exact personal and site hosts for /:v: and /stream.aspx URLs."""
        dl = RecordingDownloader(
            [],
            sharepoint_host="contoso.sharepoint.com",
            sharepoint_personal_host="contoso-my.sharepoint.com",
            rate_limiter=AsyncRateLimiter(0.0),
        )
        assert dl.can_handle(
            RecordingContent(
                Path("rec1.mp4"),
                0,
                "https://contoso-my.sharepoint.com/:v:/r/personal/u/rec1.mp4",
            )
        )
        assert dl.can_handle(
            RecordingContent(
                Path("rec2.mp4"),
                0,
                "https://contoso.sharepoint.com/sites/Alg/_layouts/15/stream.aspx"
                "?id=%2Fsites%2FAlg%2Frec2.mp4",
            )
        )
        assert dl.can_handle(
            RecordingContent(
                Path("rec3.mp4"),
                0,
                "https://CONTOSO.SHAREPOINT.COM/sites/Alg/_layouts/15/STREAM.ASPX?id=1",
            )
        )
        for rejected in (
            "https://evil-contoso.sharepoint.com/sites/Alg/_layouts/15/stream.aspx?id=1",
            "https://evil-contoso-my.sharepoint.com/:v:/r/video.mp4",
            "https://contoso.sharepoint.com/sites/Alg/fake_stream.aspx?id=1",
            "https://other.sharepoint.com/sites/Alg/_layouts/15/stream.aspx?id=1",
            "https:///sites/Alg/_layouts/15/stream.aspx?id=1",
        ):
            assert not dl.can_handle(RecordingContent(Path("bad.mp4"), 0, rejected))

        with self.assertRaises(TypeError):
            RecordingDownloader(  # type: ignore[call-arg]  # pylint: disable=no-value-for-parameter
                [],
                sharepoint_personal_host="contoso-my.sharepoint.com",
                rate_limiter=AsyncRateLimiter(0.0),
            )

    def test_safe_path_segment_and_suffixed_segment_ignore_fake_long_extensions(self):
        """Treat >15 char or whitespace suffixes as part of stem, not extensions."""
        title = "Publishing, M. (2007. " + "x" * 100
        sanitized = safe_path_segment(title, max_len=100)
        assert len(sanitized) == 100
        assert sanitized.startswith("Publishing, M. (2007. ")

        spaced = "Report. v1 final " + "x" * 100
        assert len(safe_path_segment(spaced, max_len=100)) == 100
        assert safe_path_segment(spaced, max_len=100).startswith("Report. v1 final ")

        suffixed = safe_suffixed_segment("1", " (2)." + "x" * 98, max_len=100)
        assert len(suffixed) <= 100
        assert " (2)" in suffixed

    async def test_idat_sync_always_fetches_fresh_sections_and_removes_refresh(self):
        """Unconditionally fetch fresh sections and reject removed refresh keyword."""
        course = Course(
            id=1,
            name="Cached",
            sections=[CourseSection(id=10, name="Old")],
            assignments=[Assignment(id=99, module_id=1, course_id=1, name="Stale")],
        )
        fresh_sections = [CourseSection(id=20, name="Fresh")]
        mock_course_gw = MagicMock(spec=CourseGateway)
        mock_course_gw.get_course_sections = AsyncMock(return_value=fresh_sections)
        mock_rec_gw = MagicMock(spec=RecordingGateway)
        mock_rec_gw.fetch_recordings = AsyncMock(return_value=[])
        fs = MagicMock(spec=FileSystemPort)
        fs.scan_mtimes.return_value = {}
        sync = IDATSync(
            CourseRepository(mock_course_gw, mock_rec_gw, []),
            DownloadManager([], fs),
            [],
            fs,
            "Grabaciones",
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            _ = [e async for e in sync.sync_course(course, Path(tmpdir) / "Cached")]
            mock_course_gw.get_course_sections.assert_awaited_once_with(1)
            assert course.sections == fresh_sections
            assert not course.assignments

            with self.assertRaises(TypeError):
                _ = [
                    e
                    async for e in sync.sync_courses(  # type: ignore[call-arg]  # pylint: disable=unexpected-keyword-arg
                        tmpdir,
                        [course],
                        refresh=True,
                    )
                ]

    @staticmethod
    def _write_bytes_side_effect(payload: bytes):
        def _side_effect(_target, f, on_progress=None):
            del on_progress
            f.write(payload)

        return _side_effect

    @staticmethod
    def _make_fake_ydl(payload: bytes, captured_opts: dict[str, object] | None = None):
        def _make_ydl(opts):
            if captured_opts is not None:
                captured_opts.update(opts)
            mock_ydl = MagicMock()
            mock_ydl.__enter__.return_value = mock_ydl
            mock_ydl.download.side_effect = lambda _urls: Path(
                opts["outtmpl"]
            ).write_bytes(payload)
            return mock_ydl

        return _make_ydl

    async def test_atomic_downloaders_stamp_part_file_and_classify_synced(self):  # pylint: disable=too-many-locals
        """Stamp positive past/future last_modified on .part files before replace."""
        past_ts = 1_700_000_123
        future_ts = 2_100_000_456
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            moodle_target = root / "moodle.pdf"
            sp_target = root / "sp.docx"
            str_target = root / "note.html"

            mock_moodle = MagicMock(spec=MoodleClient)
            mock_moodle.download_file = AsyncMock(
                side_effect=self._write_bytes_side_effect(b"moodle-bytes")
            )
            mock_sp = MagicMock(spec=SharepointClient)
            mock_sp.download_file = AsyncMock(
                side_effect=self._write_bytes_side_effect(b"sp-bytes")
            )

            cases = [
                (
                    MoodleDownloader(mock_moodle),
                    MoodleContent(moodle_target, past_ts, "https://moodle/a.pdf"),
                    past_ts,
                    b"moodle-bytes",
                ),
                (
                    SharepointDownloader(mock_sp),
                    SharepointContent(sp_target, future_ts, MagicMock()),
                    future_ts,
                    b"sp-bytes",
                ),
                (
                    StringDownloader(),
                    StringContent(str_target, past_ts, "<p>hi</p>"),
                    past_ts,
                    b"<p>hi</p>",
                ),
            ]

            with patch(
                "idat_sync.infrastructure.downloaders.os.utime", wraps=os.utime
            ) as utime_spy:
                for downloader, content, expected_ts, expected_bytes in cases:
                    await downloader.download(content)
                    assert content.path.read_bytes() == expected_bytes
                    assert int(content.path.stat().st_mtime) == expected_ts

            assert utime_spy.call_count == 3
            for call, (_, _, expected_ts, _) in zip(
                utime_spy.call_args_list, cases, strict=True
            ):
                stamped_path, stamped_times = call.args
                assert str(stamped_path).endswith(".part")
                assert stamped_times == (expected_ts, expected_ts)

            mtimes = LocalFileSystemAdapter().scan_mtimes(root)
            for _, content, _, _ in cases:
                assert classify_content(content, mtimes) is ContentSyncState.SYNCED

    async def test_atomic_downloaders_skip_utime_for_non_positive_timestamps(self):
        """Skip os.utime when last_modified <= 0 across atomic downloaders."""
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            mock_moodle = MagicMock(spec=MoodleClient)
            mock_moodle.download_file = AsyncMock(
                side_effect=self._write_bytes_side_effect(b"m")
            )
            mock_sp = MagicMock(spec=SharepointClient)
            mock_sp.download_file = AsyncMock(
                side_effect=self._write_bytes_side_effect(b"s")
            )
            items = [
                (MoodleDownloader(mock_moodle), MoodleContent(root / "m.bin", 0, "u")),
                (
                    SharepointDownloader(mock_sp),
                    SharepointContent(root / "s.bin", -1, MagicMock()),
                ),
                (StringDownloader(), StringContent(root / "info.html", 0, "hi")),
            ]

            with patch("idat_sync.infrastructure.downloaders.os.utime") as utime_mock:
                for downloader, content in items:
                    await downloader.download(content)
                    assert content.path.exists()

            utime_mock.assert_not_called()

    async def test_atomic_downloaders_warn_and_keep_file_on_utime_error(self):
        """Log a warning and keep downloaded bytes if os.utime fails."""
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            mock_moodle = MagicMock(spec=MoodleClient)
            mock_moodle.download_file = AsyncMock(
                side_effect=self._write_bytes_side_effect(b"m-ok")
            )
            mock_sp = MagicMock(spec=SharepointClient)
            mock_sp.download_file = AsyncMock(
                side_effect=self._write_bytes_side_effect(b"s-ok")
            )
            cases = [
                (
                    MoodleDownloader(mock_moodle),
                    MoodleContent(root / "m.bin", 1_700_000_000, "u"),
                    b"m-ok",
                    OSError("FUSE utime unsupported"),
                ),
                (
                    SharepointDownloader(mock_sp),
                    SharepointContent(root / "s.bin", 1_700_000_000, MagicMock()),
                    b"s-ok",
                    OverflowError("timestamp out of range"),
                ),
                (
                    StringDownloader(),
                    StringContent(root / "str.html", 1_700_000_000, "ok"),
                    b"ok",
                    ValueError("invalid timestamp"),
                ),
            ]
            for downloader, content, expected_bytes, exc in cases:
                with (
                    patch(
                        "idat_sync.infrastructure.downloaders.os.utime",
                        side_effect=exc,
                    ),
                    self.assertLogs(
                        "idat_sync.infrastructure.downloaders", level="WARNING"
                    ) as logs,
                ):
                    await downloader.download(content)
                assert content.path.read_bytes() == expected_bytes
                assert logs.output

    async def test_recording_downloader_stamps_staged_file_and_keeps_updatetime_false(
        self,
    ):
        """Stamp RecordingContent.last_modified onto staged_target before replace."""
        remote_ts = 1_700_123_456
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            target = root / "lecture.mp4"
            rec = RecordingContent(
                target,
                remote_ts,
                "https://contoso.sharepoint.com/sites/Alg/_layouts/15/stream.aspx?id=1",
            )
            dl = RecordingDownloader(
                [],
                "contoso.sharepoint.com",
                "contoso-my.sharepoint.com",
                AsyncRateLimiter(0.0),
            )
            captured_opts: dict[str, object] = {}

            with (
                patch(
                    "idat_sync.infrastructure.downloaders.yt_dlp.YoutubeDL",
                    side_effect=self._make_fake_ydl(b"mp4-bytes", captured_opts),
                ),
                patch(
                    "idat_sync.infrastructure.downloaders.os.utime", wraps=os.utime
                ) as utime_spy,
            ):
                await dl.download(rec)

            assert captured_opts["updatetime"] is False
            assert "postprocessors" not in captured_opts
            assert target.read_bytes() == b"mp4-bytes"
            assert int(target.stat().st_mtime) == remote_ts
            utime_spy.assert_called_once()
            assert ".part" in str(utime_spy.call_args.args[0])
            assert utime_spy.call_args.args[1] == (remote_ts, remote_ts)
            mtimes = LocalFileSystemAdapter().scan_mtimes(root)
            assert classify_content(rec, mtimes) is ContentSyncState.SYNCED

    async def test_recording_downloader_skips_utime_and_warns_on_error(
        self,
    ):
        """Skip os.utime for <= 0 timestamps and warn without failing on utime error."""
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            dl = RecordingDownloader(
                [],
                "contoso.sharepoint.com",
                "contoso-my.sharepoint.com",
                AsyncRateLimiter(0.0),
            )

            zero_rec = RecordingContent(
                root / "zero.mp4",
                0,
                "https://contoso.sharepoint.com/sites/Alg/_layouts/15/stream.aspx?id=2",
            )
            with (
                patch(
                    "idat_sync.infrastructure.downloaders.yt_dlp.YoutubeDL",
                    side_effect=self._make_fake_ydl(b"rec-bytes"),
                ),
                patch("idat_sync.infrastructure.downloaders.os.utime") as utime_mock,
            ):
                await dl.download(zero_rec)
            utime_mock.assert_not_called()
            assert zero_rec.path.read_bytes() == b"rec-bytes"

            for idx, exc in enumerate(
                (
                    OSError("utime failed"),
                    OverflowError("too big"),
                    ValueError("bad ts"),
                )
            ):
                err_rec = RecordingContent(
                    root / f"err_{idx}.mp4",
                    1_700_000_500,
                    "https://contoso.sharepoint.com/sites/Alg/_layouts/15/stream.aspx?id=3",
                )
                with (
                    patch(
                        "idat_sync.infrastructure.downloaders.yt_dlp.YoutubeDL",
                        side_effect=self._make_fake_ydl(b"rec-bytes"),
                    ),
                    patch(
                        "idat_sync.infrastructure.downloaders.os.utime",
                        side_effect=exc,
                    ),
                    self.assertLogs(
                        "idat_sync.infrastructure.downloaders", level="WARNING"
                    ) as logs,
                ):
                    await dl.download(err_rec)
                assert err_rec.path.read_bytes() == b"rec-bytes"
                assert logs.output


class TestPathDisambiguator(unittest.TestCase):
    """Tests for streaming case-insensitive path disambiguation."""

    def test_collisions_truncation_and_no_content_import(self):
        """Disambiguate case-insensitive, long, and early-dot leaf collisions."""
        disambiguator = PathDisambiguator()
        assert disambiguator.disambiguate(
            Path("Course/Sec/Mod-[1]/Parte 1/guia.pdf")
        ) == Path("Course/Sec/Mod-[1]/Parte 1/guia.pdf")
        assert disambiguator.disambiguate(
            Path("Course/Sec/Mod-[1]/parte 1/guia.pdf")
        ) == Path("Course/Sec/Mod-[1]/parte 1/guia (2).pdf")
        assert disambiguator.disambiguate(
            Path("Course/Sec/Mod-[1]/Parte 1/guia.pdf")
        ) == Path("Course/Sec/Mod-[1]/Parte 1/guia (3).pdf")

        long_name = f"{'L' * 236}.pdf"
        assert disambiguator.disambiguate(Path(f"Course/Sec/{long_name}")) == Path(
            f"Course/Sec/{long_name}"
        )
        second_long = disambiguator.disambiguate(Path(f"Course/Sec/{long_name}"))
        assert second_long == Path(f"Course/Sec/{'L' * 232} (2).pdf")
        assert len(second_long.name) <= 240

        early_dot = Path("Course/Sec") / ("1." + "x" * 238)
        assert disambiguator.disambiguate(early_dot) == early_dot
        second_early_dot = disambiguator.disambiguate(early_dot)
        assert second_early_dot == Path("Course/Sec") / ("1." + "x" * 234 + " (2)")
        assert len(second_early_dot.name) <= 240

        path_utils_file = (
            Path(__file__).resolve().parent.parent
            / "src"
            / "idat_sync"
            / "domain"
            / "path_utils.py"
        )
        imported = [name for _, name in iter_module_imports(path_utils_file)]
        assert not any(
            matches_prefix(name, ("idat_sync.domain.content",)) for name in imported
        )


class TestContentPendingClassification(unittest.TestCase):
    """Tests for domain and DownloadManager pending-item classification."""

    def test_classify_content_pure_in_memory(self):
        """Classify missing, outdated, and synced Content items purely in memory."""
        p_missing = Path("semana1/missing.pdf")
        p_outdated = Path("semana1/outdated.pdf")
        p_synced_equal = Path("semana1/synced_equal.pdf")
        p_synced_newer = Path("semana1/synced_newer.pdf")
        p_zero_mtime = Path("semana1/zero.html")

        local_mtimes = {
            p_outdated: 100,
            p_synced_equal: 100,
            p_synced_newer: 200,
            p_zero_mtime: 50,
        }

        assert (
            classify_content(MoodleContent(p_missing, 100, "http://a/1"), local_mtimes)
            is ContentSyncState.NEW
        )
        assert (
            classify_content(MoodleContent(p_outdated, 150, "http://a/2"), local_mtimes)
            is ContentSyncState.OUTDATED
        )
        assert (
            classify_content(
                MoodleContent(p_synced_equal, 100, "http://a/3"), local_mtimes
            )
            is ContentSyncState.SYNCED
        )
        assert (
            classify_content(
                MoodleContent(p_synced_newer, 100, "http://a/4"), local_mtimes
            )
            is ContentSyncState.SYNCED
        )
        assert (
            classify_content(
                StringContent(p_zero_mtime, 0, ["<p>Hi</p>"]), local_mtimes
            )
            is ContentSyncState.SYNCED
        )
        assert ContentSyncState.SYNCED == "Synced"
        assert ContentSyncState.NEW == "New"
        assert ContentSyncState.OUTDATED == "Outdated"
        assert not hasattr(domain_sync, "is_content_pending")

    def test_download_manager_classify_content_delegates_to_filesystem_port(self):
        """Classify Content items including StringContent byte comparison."""
        mock_fs = MagicMock(spec=FileSystemPort)
        manager = DownloadManager([], file_system=mock_fs)
        assert not hasattr(DownloadManager, "is_pending")

        p_missing = Path("missing.pdf")
        p_outdated = Path("outdated.pdf")
        p_synced = Path("synced.pdf")
        p_same_html = Path("same.html")
        p_changed_html = Path("changed.html")
        p_unreadable_html = Path("unreadable.html")
        p_empty_html = Path("empty.html")

        local_mtimes = {
            p_outdated: 100,
            p_synced: 200,
            p_same_html: 50,
            p_changed_html: 50,
            p_unreadable_html: 50,
            p_empty_html: 50,
        }
        bytes_by_path: dict[Path, bytes | None] = {
            p_same_html: b"<p>Same</p>",
            p_changed_html: b"<p>Old</p>",
            p_unreadable_html: None,
        }
        mock_fs.read_bytes.side_effect = bytes_by_path.get

        assert (
            manager.classify_content(
                MoodleContent(p_missing, 100, "http://a/1"), local_mtimes
            )
            is ContentSyncState.NEW
        )
        assert (
            manager.classify_content(
                MoodleContent(p_outdated, 150, "http://a/2"), local_mtimes
            )
            is ContentSyncState.OUTDATED
        )
        assert (
            manager.classify_content(
                MoodleContent(p_synced, 150, "http://a/3"), local_mtimes
            )
            is ContentSyncState.SYNCED
        )
        assert (
            manager.classify_content(
                StringContent(p_same_html, 0, ["  <p>Same</p>  "]), local_mtimes
            )
            is ContentSyncState.SYNCED
        )
        assert (
            manager.classify_content(
                StringContent(p_changed_html, 0, ["<p>New</p>"]), local_mtimes
            )
            is ContentSyncState.OUTDATED
        )
        assert (
            manager.classify_content(
                StringContent(p_unreadable_html, 0, ["<p>New</p>"]), local_mtimes
            )
            is ContentSyncState.OUTDATED
        )
        assert (
            manager.classify_content(
                StringContent(p_empty_html, 0, ["   "]), local_mtimes
            )
            is ContentSyncState.SYNCED
        )
        mock_fs.scan_mtimes.assert_not_called()
        mock_fs.ensure_dir.assert_not_called()


class TestCourseAssignments(unittest.TestCase):
    """Tests for Assignment, Assignments, and Course assignment helpers."""

    def test_assignments_lookup_by_course_and_module(self):
        """Assignments indexes items by course ID and (course_id, module_id)."""
        assert not hasattr(Assignment, "cmid")
        field_names = {f.name for f in dataclasses.fields(Assignment)}
        assert field_names == {
            "id",
            "module_id",
            "course_id",
            "name",
            "inline_contents",
            "contents",
        }

        assignment_a = Assignment(id=10, module_id=101, course_id=1, name="Tarea 1")
        assignment_hidden = Assignment(
            id=11, module_id=999, course_id=1, name="Tarea Oculta"
        )
        assignment_other = Assignment(
            id=20, module_id=201, course_id=2, name="Otro Curso"
        )

        collection = Assignments([assignment_a, assignment_hidden, assignment_other])
        assert collection.for_course(1) == [assignment_a, assignment_hidden]
        assert not collection.for_course(999)
        assert collection.for_module(1, 101) is assignment_a
        assert collection.for_module(1, 102) is None
        assert collection.for_module(2, 101) is None

    def test_course_has_and_apply_assignments_idempotently(self):
        """Course.has_assignment_modules and apply_assignments match modules cleanly."""
        intro_a = StringContent(Path("Tarea 1-[10]-intro.html"), 100, ["<p>Intro</p>"])
        attach_a = ModuleContent("enunciado.pdf", "https://moodle/file.pdf", 200)
        assignment_a = Assignment(
            id=10,
            module_id=101,
            course_id=1,
            name="Tarea 1",
            inline_contents=[intro_a],
            contents=[attach_a],
        )
        assignment_unmatched = Assignment(
            id=11, module_id=999, course_id=1, name="Tarea Oculta"
        )
        collection = Assignments([assignment_a, assignment_unmatched])

        mod_matched = CourseModule(id=101, name="Tarea 1", is_assignment=True)
        mod_unmatched = CourseModule(id=102, name="Tarea 2", is_assignment=True)
        mod_regular = CourseModule(
            id=103,
            name="Apuntes",
            is_assignment=False,
            contents=[ModuleContent("notes.pdf", "https://moodle/notes.pdf", 50)],
        )

        assert not Course(
            id=2,
            name="Base",
            sections=[CourseSection(id=20, name="Unidad 1", modules=[mod_regular])],
        ).has_assignment_modules()

        course = Course(
            id=1,
            name="Algoritmos",
            sections=[
                CourseSection(
                    id=10,
                    name="Unidad 1",
                    modules=[mod_matched, mod_unmatched, mod_regular],
                )
            ],
        )
        assert course.has_assignment_modules()
        assert not course.assignments

        course.apply_assignments(collection)
        assert course.assignments == [assignment_a, assignment_unmatched]
        assert mod_matched.assignment is assignment_a
        assert mod_matched.inline_contents == [intro_a]
        assert mod_matched.contents == [attach_a]
        assert mod_unmatched.assignment is None
        assert not mod_unmatched.inline_contents
        assert not mod_unmatched.contents
        assert mod_regular.assignment is None
        assert [c.filename for c in mod_regular.contents] == ["notes.pdf"]

        # Idempotent re-application
        course.apply_assignments(collection)
        assert mod_matched.inline_contents == [intro_a]
        assert mod_matched.contents == [attach_a]

    def test_scan_local_courses_delegates_scan_mtimes_without_ensure_dir(self):
        """scan_local_courses scans each course dir without creating folders."""

        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                course = Course(id=7, name="Diseño: UI/UX")
                course_dir = root / safe_filename(course.name)
                file_a = course_dir / "S1" / "notes.pdf"
                file_a.parent.mkdir(parents=True)
                file_a.write_bytes(b"pdf")

                fs = MagicMock(spec=FileSystemPort)
                fs.scan_mtimes.return_value = {file_a: 123}
                sync = IDATSync(
                    course_repository=CourseRepository(
                        MagicMock(spec=CourseGateway),
                        MagicMock(spec=RecordingGateway),
                        [],
                    ),
                    download_manager=DownloadManager([], fs),
                    downloader_groups=[],
                    file_system=fs,
                    recordings_folder_name="Grabaciones",
                )
                result = await sync.scan_local_courses(root, [course])
                assert result == {7: [file_a]}
                fs.scan_mtimes.assert_called_once_with(course_dir)
                assert not fs.ensure_dir.call_count

        asyncio.run(run())

    def test_scan_local_courses_scans_multiple_courses_concurrently(self):
        """scan_local_courses fans out per-course scans across worker threads."""

        async def run():
            barrier = threading.Barrier(2, timeout=1.0)
            root = Path("sync_root")
            courses = [Course(id=1, name="Course A"), Course(id=2, name="Course B")]

            def fake_scan(course_dir: Path) -> dict[Path, int]:
                barrier.wait()
                return {course_dir / "a.pdf": 10}

            fs = MagicMock(spec=FileSystemPort)
            fs.scan_mtimes.side_effect = fake_scan
            sync = IDATSync(
                course_repository=CourseRepository(
                    MagicMock(spec=CourseGateway),
                    MagicMock(spec=RecordingGateway),
                    [],
                ),
                download_manager=DownloadManager([], fs),
                downloader_groups=[],
                file_system=fs,
                recordings_folder_name="Grabaciones",
            )
            result = await sync.scan_local_courses(root, courses)
            assert result == {
                1: [root / "Course A" / "a.pdf"],
                2: [root / "Course B" / "a.pdf"],
            }

        asyncio.run(run())

    def test_fetch_course_contents_emits_refresh_events_and_caches_tasks(  # pylint: disable=too-many-statements
        self,
    ):
        """fetch_course_contents discovers, logs events, and caches pending tasks."""

        class _FakeUrlStrategy(UrlContentStrategy):
            def can_handle(self, url: str) -> bool:
                return url.startswith("https://")

            async def list_url_content(
                self, url: str, filename: str, last_modified: int
            ):
                return [MoodleContent(Path(filename), last_modified, url)]

        class _FakeMoodleDownloader(Downloader[MoodleContent]):
            content_type = MoodleContent

            def __init__(self) -> None:
                self.downloaded: list[Path] = []

            def can_handle(self, content: object) -> bool:
                return isinstance(content, MoodleContent)

            async def download(self, content: MoodleContent, on_progress=None) -> None:
                _ = on_progress
                self.downloaded.append(content.path)

        async def run():  # pylint: disable=too-many-locals,too-many-statements
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                course = Course(id=1, name="Algebra")
                course_dir = root / "Algebra"
                sections = [
                    CourseSection(
                        id=10,
                        name="S1",
                        modules=[
                            CourseModule(
                                id=100,
                                name="Slides",
                                contents=[
                                    ModuleContent(
                                        "new.pdf", "https://moodle/new.pdf", 200
                                    ),
                                    ModuleContent(
                                        "old.pdf", "https://moodle/old.pdf", 100
                                    ),
                                ],
                            ),
                            CourseModule(id=101, name="Tarea 1", is_assignment=True),
                        ],
                    )
                ]
                assignments = Assignments(
                    [
                        Assignment(
                            id=50,
                            module_id=101,
                            course_id=1,
                            name="Tarea 1",
                            contents=[
                                ModuleContent("hw.pdf", "https://moodle/hw.pdf", 300)
                            ],
                        )
                    ]
                )
                new_path = course_dir / "S1" / "Slides-[100]" / "new.pdf"
                synced_path = course_dir / "S1" / "Slides-[100]" / "old.pdf"
                hw_path = course_dir / "S1" / "Tarea 1-[101]" / "hw.pdf"

                fs = MagicMock(spec=FileSystemPort)
                fs.scan_mtimes.return_value = {synced_path: 100}

                course_gw = MagicMock(spec=CourseGateway)
                course_gw.get_course_sections = AsyncMock(return_value=sections)
                course_gw.get_assignments = AsyncMock(return_value=assignments)
                rec_gw = MagicMock(spec=RecordingGateway)
                rec_gw.fetch_recordings = AsyncMock(return_value=[])

                dl = _FakeMoodleDownloader()
                sync = IDATSync(
                    course_repository=CourseRepository(
                        course_gw, rec_gw, [_FakeUrlStrategy()]
                    ),
                    download_manager=DownloadManager([dl], fs),
                    downloader_groups=[[dl]],
                    file_system=fs,
                    recordings_folder_name="Grabaciones",
                )

                with self.assertLogs("idat_sync", level="DEBUG") as logs:
                    events = [
                        ev async for ev in sync.fetch_course_contents(root, course)
                    ]

                assert events[0] == events_mod.CourseRefreshStarted(course, course_dir)
                assert any(
                    isinstance(e, events_mod.CourseFileDiscovered) for e in events
                )
                assert any(
                    e == events_mod.CourseDiscoveryCompleted(course, 1, 2)
                    for e in events
                )
                assert events[-1] == events_mod.CourseRefreshCompleted(course)
                assert any("Refreshing course" in line for line in logs.output)
                assert not fs.ensure_dir.call_count
                assert not dl.downloaded
                assert sync.has_cached_task(new_path) is True
                assert sync.has_cached_task(hw_path) is True
                assert sync.has_cached_task(synced_path) is False
                course_gw.get_course_sections.assert_awaited_once_with(1)
                course_gw.get_assignments.assert_awaited_once()
                sync.clear_cached_tasks()
                assert sync.has_cached_task(new_path) is False

                # CredentialsExpiredError inside discovery TaskGroup unwraps cleanly
                rec_gw.fetch_recordings = AsyncMock(
                    side_effect=CredentialsExpiredError("expired")
                )
                with self.assertRaises(CredentialsExpiredError):
                    _ = [ev async for ev in sync.fetch_course_contents(root, course)]

        asyncio.run(run())

    def test_download_item_serializes_group_and_parallelizes_across_groups(  # pylint: disable=too-many-statements
        self,
    ):
        """download_item ensures dir, logs, and respects group concurrency."""

        class _FakeUrlStrategy(UrlContentStrategy):
            def can_handle(self, url: str) -> bool:
                return url.startswith("https://")

            async def list_url_content(
                self, url: str, filename: str, last_modified: int
            ):
                return [MoodleContent(Path(filename), last_modified, url)]

        class _GatedDownloader(Downloader[MoodleContent]):
            content_type = MoodleContent

            def __init__(self, prefix: str) -> None:
                self.prefix = prefix
                self.active = 0
                self.max_active = 0
                self.started = asyncio.Event()
                self.release = asyncio.Event()

            def can_handle(self, content: object) -> bool:
                return isinstance(content, MoodleContent) and content.url.startswith(
                    self.prefix
                )

            async def download(self, content: MoodleContent, on_progress=None) -> None:
                _ = content
                self.active += 1
                self.max_active = max(self.max_active, self.active)
                self.started.set()
                try:
                    if on_progress:
                        on_progress(50, 100)
                    await self.release.wait()
                    if on_progress:
                        on_progress(100, 100)
                finally:
                    self.active -= 1

        async def run():  # pylint: disable=too-many-locals,too-many-statements
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                course = Course(id=1, name="Algebra")
                course_dir = root / "Algebra"
                sections = [
                    CourseSection(
                        id=10,
                        name="S1",
                        modules=[
                            CourseModule(
                                id=100,
                                name="Files",
                                contents=[
                                    ModuleContent(
                                        "a1.pdf", "https://group-a/1.pdf", 200
                                    ),
                                    ModuleContent(
                                        "a2.pdf", "https://group-a/2.pdf", 200
                                    ),
                                    ModuleContent(
                                        "b1.pdf", "https://group-b/1.pdf", 200
                                    ),
                                ],
                            )
                        ],
                    )
                ]
                p_a1 = course_dir / "S1" / "Files-[100]" / "a1.pdf"
                p_a2 = course_dir / "S1" / "Files-[100]" / "a2.pdf"
                p_b1 = course_dir / "S1" / "Files-[100]" / "b1.pdf"

                fs = MagicMock(spec=FileSystemPort)
                fs.scan_mtimes.return_value = {}
                course_gw = MagicMock(spec=CourseGateway)
                course_gw.get_course_sections = AsyncMock(return_value=sections)
                rec_gw = MagicMock(spec=RecordingGateway)
                rec_gw.fetch_recordings = AsyncMock(return_value=[])

                dl_a = _GatedDownloader("https://group-a/")
                dl_b = _GatedDownloader("https://group-b/")
                sync = IDATSync(
                    course_repository=CourseRepository(
                        course_gw, rec_gw, [_FakeUrlStrategy()]
                    ),
                    download_manager=DownloadManager([dl_a, dl_b], fs),
                    downloader_groups=[[dl_a], [dl_b]],
                    file_system=fs,
                    recordings_folder_name="Grabaciones",
                    progress_interval=0.0,
                )
                _ = [ev async for ev in sync.fetch_course_contents(root, course)]

                async def _collect(path: Path) -> list[SyncEvent]:
                    return [ev async for ev in sync.download_item(path)]

                with self.assertLogs("idat_sync", level="INFO") as logs:
                    t_a1 = asyncio.create_task(_collect(p_a1))
                    t_a2 = asyncio.create_task(_collect(p_a2))
                    t_b1 = asyncio.create_task(_collect(p_b1))
                    await asyncio.wait_for(dl_a.started.wait(), timeout=2.0)
                    await asyncio.wait_for(dl_b.started.wait(), timeout=2.0)
                    # Group A and B run concurrently; Group A never overlaps itself
                    assert dl_a.active == 1
                    assert dl_b.active == 1
                    dl_a.release.set()
                    dl_b.release.set()
                    ev_a1, ev_a2, ev_b1 = await asyncio.gather(t_a1, t_a2, t_b1)

                assert dl_a.max_active == 1
                assert ev_a1[0] == events_mod.TaskDownloadStarted(p_a1)
                assert any(
                    isinstance(e, events_mod.TaskDownloadProgress) for e in ev_a1
                )
                assert ev_a1[-1] == events_mod.TaskDownloadCompleted(p_a1)
                assert ev_a2[-1] == events_mod.TaskDownloadCompleted(p_a2)
                assert ev_b1[-1] == events_mod.TaskDownloadCompleted(p_b1)
                assert any("Downloading " in line for line in logs.output)
                fs.ensure_dir.assert_any_call(p_a1.parent)
                assert sync.has_cached_task(p_a1) is False
                assert sync.has_cached_task(p_a2) is False
                assert sync.has_cached_task(p_b1) is False

        asyncio.run(run())


class TestDownloadRecordingsToggle(unittest.TestCase):
    """Tests for download_recordings toggle in IDATSync."""

    @staticmethod
    def _build_fixture(  # pylint: disable=too-many-locals
        root: Path, *, recordings_error: Exception | None = None
    ):
        class _FakeUrlStrategy(UrlContentStrategy):
            def can_handle(self, url: str) -> bool:
                return url.startswith("https://")

            async def list_url_content(
                self, url: str, filename: str, last_modified: int
            ):
                return [MoodleContent(Path(filename), last_modified, url)]

        class _FakeDownloader(Downloader):
            def __init__(self, content_cls: type) -> None:
                self.content_type = content_cls
                self.downloaded: list[Path] = []

            def can_handle(self, content: object) -> bool:
                return isinstance(content, self.content_type)

            async def download(self, content, on_progress=None) -> None:
                _ = on_progress
                self.downloaded.append(content.path)

        course = Course(id=1, name="Algebra")
        course_dir = root / "Algebra"
        recordings_dir = course_dir / "Grabaciones"
        sections = [
            CourseSection(
                id=10,
                name="S1",
                modules=[
                    CourseModule(
                        id=100,
                        name="Slides",
                        contents=[
                            ModuleContent("notes.pdf", "https://moodle/notes.pdf", 200),
                            ModuleContent(
                                "syllabus.pdf", "https://moodle/syllabus.pdf", 100
                            ),
                        ],
                    )
                ],
            )
        ]
        paths = {
            "moodle_new": course_dir / "S1" / "Slides-[100]" / "notes.pdf",
            "moodle_synced": course_dir / "S1" / "Slides-[100]" / "syllabus.pdf",
            "rec_synced": recordings_dir / "class1.mp4",
            "rec_new": recordings_dir / "class2.mp4",
            "rec_outdated": recordings_dir / "class3.mp4",
        }
        recordings = [
            RecordingContent(Path("class1.mp4"), 100, "https://sp/1.mp4"),
            RecordingContent(Path("class2.mp4"), 200, "https://sp/2.mp4"),
            RecordingContent(Path("class3.mp4"), 300, "https://sp/3.mp4"),
        ]

        fs = MagicMock(spec=FileSystemPort)
        fs.scan_mtimes.return_value = {
            paths["moodle_synced"]: 100,
            paths["rec_synced"]: 100,
            paths["rec_outdated"]: 150,
        }
        course_gw = MagicMock(spec=CourseGateway)
        course_gw.get_course_sections = AsyncMock(return_value=sections)
        rec_gw = MagicMock(spec=RecordingGateway)
        rec_gw.fetch_recordings = (
            AsyncMock(side_effect=recordings_error)
            if recordings_error is not None
            else AsyncMock(return_value=recordings)
        )

        moodle_dl = _FakeDownloader(MoodleContent)
        rec_dl = _FakeDownloader(RecordingContent)
        sync = IDATSync(
            course_repository=CourseRepository(course_gw, rec_gw, [_FakeUrlStrategy()]),
            download_manager=DownloadManager([moodle_dl, rec_dl], fs),
            downloader_groups=[[moodle_dl], [rec_dl]],
            file_system=fs,
            recordings_folder_name="Grabaciones",
        )
        return sync, course, course_dir, recordings_dir, paths, fs, moodle_dl, rec_dl

    def test_sync_course_skips_recording_downloads_and_caches_for_manual_download(self):
        """sync_course(download_recordings=False) caches recordings for manual use."""

        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                sync, course, course_dir, rec_dir, paths, fs, moodle_dl, rec_dl = (
                    self._build_fixture(Path(tmp))
                )
                events = [
                    ev
                    async for ev in sync.sync_course(
                        course, course_dir, download_recordings=False
                    )
                ]
                fs.ensure_dir.assert_any_call(rec_dir)
                assert moodle_dl.downloaded == [paths["moodle_new"]]
                assert not rec_dl.downloaded

                discovered = {
                    e.path: e
                    for e in events
                    if isinstance(e, events_mod.CourseFileDiscovered)
                }
                assert discovered[
                    paths["moodle_new"]
                ] == events_mod.CourseFileDiscovered(
                    course, paths["moodle_new"], ContentSyncState.NEW, queued=True
                )
                assert discovered[
                    paths["moodle_synced"]
                ] == events_mod.CourseFileDiscovered(
                    course,
                    paths["moodle_synced"],
                    ContentSyncState.SYNCED,
                    queued=False,
                )
                assert discovered[
                    paths["rec_synced"]
                ] == events_mod.CourseFileDiscovered(
                    course, paths["rec_synced"], ContentSyncState.SYNCED, queued=False
                )
                assert discovered[paths["rec_new"]] == events_mod.CourseFileDiscovered(
                    course, paths["rec_new"], ContentSyncState.NEW, queued=False
                )
                assert discovered[
                    paths["rec_outdated"]
                ] == events_mod.CourseFileDiscovered(
                    course,
                    paths["rec_outdated"],
                    ContentSyncState.OUTDATED,
                    queued=False,
                )
                assert events_mod.CourseDiscoveryCompleted(course, 2, 3) in events
                assert sync.has_cached_task(paths["rec_new"]) is True
                assert sync.has_cached_task(paths["rec_outdated"]) is True

                dl_events = [ev async for ev in sync.download_item(paths["rec_new"])]
                assert dl_events[-1] == events_mod.TaskDownloadCompleted(
                    paths["rec_new"]
                )
                assert rec_dl.downloaded == [paths["rec_new"]]

        asyncio.run(run())

    def test_sync_courses_forwards_download_recordings_false(self):
        """sync_courses forwards download_recordings=False to per-course sync."""

        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                sync, course, _cdir, _rdir, paths, _fs, moodle_dl, rec_dl = (
                    self._build_fixture(root)
                )
                events = [
                    ev
                    async for ev in sync.sync_courses(
                        root, [course], download_recordings=False
                    )
                ]
                assert moodle_dl.downloaded == [paths["moodle_new"]]
                assert not rec_dl.downloaded
                assert any(
                    isinstance(e, events_mod.CourseFileDiscovered)
                    and e.path == paths["rec_new"]
                    and e.queued is False
                    for e in events
                )

        asyncio.run(run())

    def test_fetch_course_contents_emits_queued_false(self):
        """fetch_course_contents emits queued=False for every discovered item."""

        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                sync, course, *_ = self._build_fixture(root)
                events = [ev async for ev in sync.fetch_course_contents(root, course)]
                discovered = [
                    e for e in events if isinstance(e, events_mod.CourseFileDiscovered)
                ]
                assert discovered
                assert all(e.queued is False for e in discovered)

        asyncio.run(run())

    def test_recording_discovery_error_preserved_when_download_recordings_false(self):
        """RemoteServiceError on recording discovery propagates when skipped."""

        async def run():
            with tempfile.TemporaryDirectory() as tmp:
                sync, course, course_dir, _rdir, paths, _fs, moodle_dl, _rec_dl = (
                    self._build_fixture(
                        Path(tmp),
                        recordings_error=RemoteServiceError("SharePoint unavailable"),
                    )
                )
                events = [
                    ev
                    async for ev in sync.sync_course(
                        course, course_dir, download_recordings=False
                    )
                ]
                assert moodle_dl.downloaded == [paths["moodle_new"]]
                assert isinstance(events[-1], events_mod.CourseSyncCompleted)
                assert isinstance(events[-1].error, RemoteServiceError)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
