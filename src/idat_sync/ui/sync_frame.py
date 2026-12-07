"""Pure-Python course selection and synchronization component controller."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from idat_sync.application.events import (
    CourseDiscoveryCompleted,
    CourseFileDiscovered,
    CourseRefreshCompleted,
    CourseRefreshStarted,
    CourseSyncCompleted,
    CourseSyncStarted,
    SyncEvent,
    TaskDownloadCompleted,
    TaskDownloadFailed,
    TaskDownloadProgress,
    TaskDownloadStarted,
)
from idat_sync.application.ports import (
    Credentials,
    CredentialsExpiredError,
    FileSystemError,
    IDATSyncError,
)
from idat_sync.bootstrap import create_sync_service
from idat_sync.config import is_android
from idat_sync.domain.course import Course, get_course_term, get_in_progress_course_ids
from idat_sync.ui.base import AppFrame
from idat_sync.ui.course_tree import CourseTree, RowStatus
from idat_sync.ui.error_format import format_ui_error_pair, format_unexpected_error
from idat_sync.ui.messages import UiText, ui_message

if TYPE_CHECKING:
    from collections.abc import Sequence

    from idat_sync.application.sync_service import IDATSync
    from idat_sync.config import SyncConfig
    from idat_sync.ui.app import MainApp
    from idat_sync.ui.messages import MessageCode, UiMessage

_logger = logging.getLogger(__name__)


class SyncFrame(AppFrame):  # pylint: disable=too-many-instance-attributes
    """Component controller for selecting courses and monitoring sync progress."""

    def __init__(
        self,
        app: MainApp,
        credentials: Credentials,
        config: SyncConfig,
        folder_path: str = "",
    ) -> None:
        """Initialize sync state and empty course tree."""
        super().__init__(app)
        self.credentials = credentials
        self.config = config
        self.idat_sync: IDATSync | None = None
        self.courses: list[Course] = []
        self.in_progress_ids: set[int] = set()
        self.selected_course_ids: set[int] = set()
        self.courses_loaded = False
        self.folder_path = folder_path
        self.status = "Loading courses..."
        self.status_msg: UiMessage | None = ui_message("loading_courses")
        self.error = ""
        self.error_msg: UiMessage | None = None
        self.auth_expired = False
        self.is_syncing = False
        self._checking_sync_folder = False
        self._scanning_local = False
        self._scan_generation = 0
        self._scan_task: asyncio.Task[Any] | None = None
        self._refresh_tasks: dict[int, asyncio.Task[Any]] = {}
        self._download_tasks: dict[str, asyncio.Task[Any]] = {}
        self._bulk_sync_course_ids: set[int] = set()
        self._cancel_requested = False
        self._sync_task: asyncio.Task[Any] | None = None
        self.course_tree = CourseTree()

    def _set_is_syncing(self, value: bool) -> None:  # noqa: FBT001
        self.is_syncing = value
        self._notify()

    def _set_status(
        self,
        text: str,
        code: MessageCode,
        *,
        params: dict[str, str | int] | None = None,
        cause: UiMessage | None = None,
    ) -> None:
        self.status = text
        self.status_msg = ui_message(code, params=params, cause=cause)

    def _set_error(self, error: UiText) -> None:
        self.error = error.text
        self.error_msg = error.msg

    @property
    def has_active_tasks(self) -> bool:
        """Return True when any sync, scan, refresh, or item download is active."""
        return bool(
            self.is_syncing
            or self._checking_sync_folder
            or self._scanning_local
            or self._refresh_tasks
            or self._download_tasks
        )

    @property
    def can_sync(self) -> bool:
        """Return True when idle and a target folder has been selected."""
        return not self.has_active_tasks and bool(self.folder_path.strip())

    def to_dict(self) -> dict[str, Any]:
        """Serialize sync view state for the WebView frontend."""
        return {
            "view": "sync",
            "folder_path": self.folder_path,
            "has_active_tasks": self.has_active_tasks,
            "scanning_local": self._scanning_local,
            "refreshing_course_ids": sorted(self._refresh_tasks),
            "bulk_sync_course_ids": sorted(self._bulk_sync_course_ids),
            "can_download": (
                not self._scanning_local and bool(self.folder_path.strip())
            ),
            "status": self.status,
            "status_msg": self.status_msg,
            "error": self.error,
            "error_msg": self.error_msg,
            "auth_expired": self.auth_expired,
            "courses_loaded": self.courses_loaded,
            "is_syncing": self.is_syncing,
            "can_sync": self.can_sync,
            "courses": self.course_tree.to_dict(),
            "activity": self.course_tree.activity_to_dict(),
        }

    def set_folder_path(self, path: str) -> None:
        """Set and persist the target local sync directory path."""
        changed = path != self.folder_path
        self.folder_path = path
        if self.app is not None:
            self.app.set_sync_folder(path)
        if changed:
            self._scan_generation += 1
            self.course_tree.reset_local_files()
            if self.idat_sync is not None and hasattr(
                self.idat_sync, "clear_cached_tasks"
            ):
                self.idat_sync.clear_cached_tasks()
            if self.courses_loaded and self.idat_sync is not None and path.strip():
                self._schedule_local_scan(self._scan_generation)
        self._notify()

    def _schedule_local_scan(self, generation: int) -> None:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            loop = getattr(self.app, "loop", None)
            if isinstance(loop, asyncio.AbstractEventLoop) and loop.is_running():
                asyncio.run_coroutine_threadsafe(
                    self._scan_local_courses(generation), loop
                )
        else:
            self._scan_task = asyncio.create_task(self._scan_local_courses(generation))

    def browse_folder(self) -> str:
        """Choose a sync directory via the host application's folder picker."""
        if self.has_active_tasks:
            return self.folder_path
        if chosen := self.app.pick_folder():
            self.set_folder_path(chosen)
            return chosen
        return self.folder_path

    def open_file(self, file_id: str) -> None:
        """Open a Synced/Completed file in the native OS default application."""
        path = self.course_tree.resolve_openable_file(file_id)
        if path is None:
            return
        try:
            if not path.is_file():
                raise FileNotFoundError(path)
            self.app.open_path(path)
        except OSError as exc:
            _logger.error("Failed to open file %s: %s", path, exc)  # noqa: TRY400
            self._set_error(
                UiText("Could not open file", ui_message("open_file_error"))
            )
            self._notify()

    def _refresh_selection(self) -> None:
        self.course_tree.refresh_selection(self.selected_course_ids)
        self._notify()

    def _populate_courses(self, courses: Sequence[Course]) -> None:
        self.in_progress_ids = get_in_progress_course_ids(courses)
        self.selected_course_ids = set(self.in_progress_ids)
        self.courses = self.course_tree.set_courses(
            courses, self.selected_course_ids, in_progress=self.in_progress_ids
        )
        self.courses_loaded = True
        self._set_error(UiText())
        self.auth_expired = False
        self._set_status(
            f"Loaded {len(self.courses)} courses.",
            "loaded_courses",
            params={"count": len(self.courses)},
        )
        self._notify()

    def select_in_progress(self) -> None:
        """Select only courses belonging to the active academic term."""
        self.selected_course_ids = set(self.in_progress_ids)
        self._refresh_selection()

    def select_all(self) -> None:
        """Select all loaded courses."""
        self.selected_course_ids = {c.id for c in self.courses}
        self._refresh_selection()

    def clear_selection(self) -> None:
        """Clear all selected courses."""
        self.selected_course_ids.clear()
        self._refresh_selection()

    def toggle_course(self, course_id: int) -> None:
        """Toggle selection state for ``course_id``."""
        if course_id in self.selected_course_ids:
            self.selected_course_ids.remove(course_id)
        else:
            self.selected_course_ids.add(course_id)
        self._refresh_selection()

    def toggle_term(self, term: str) -> None:
        """Tri-state toggle all courses belonging to parsed ``term``."""
        term_ids = {c.id for c in self.courses if get_course_term(c) == term}
        if not term_ids:
            return
        if term_ids.issubset(self.selected_course_ids):
            self.selected_course_ids -= term_ids
        else:
            self.selected_course_ids |= term_ids
        self._refresh_selection()

    def _tracked_tasks(self) -> list[asyncio.Task[Any]]:
        return [
            task
            for task in (
                self._sync_task,
                self._scan_task,
                *self._refresh_tasks.values(),
                *self._download_tasks.values(),
            )
            if task is not None and not task.done()
        ]

    def _abort_on_auth_expired(self, exc: CredentialsExpiredError) -> None:
        current = asyncio.current_task()
        for task in self._tracked_tasks():
            if task is not current:
                task.cancel()
        self._set_error_status(exc)

    async def refresh_course(self, course_id: int) -> None:
        """Fetch remote contents for a single course without downloading files."""
        if (
            not self.courses_loaded
            or self._scanning_local
            or course_id in self._refresh_tasks
            or course_id in self._bulk_sync_course_ids
            or not self.folder_path.strip()
        ):
            return
        course = next((c for c in self.courses if c.id == course_id), None)
        if course is None:
            return
        if not await self._check_desktop_sync_folder(self.folder_path):
            return
        if (
            course_id in self._refresh_tasks
            or course_id in self._bulk_sync_course_ids
        ):
            return
        task = asyncio.create_task(self._run_refresh_course(course))
        self._refresh_tasks[course_id] = task
        self._notify()
        try:
            await task
        finally:
            self._refresh_tasks.pop(course_id, None)
            self._sync_refresh_status()
            self._notify()

    def _sync_refresh_status(self) -> None:
        if self.is_syncing or self.error:
            return
        if self._refresh_tasks:
            first_id = next(iter(self._refresh_tasks))
            course = next((c for c in self.courses if c.id == first_id), None)
            if course is not None:
                self._set_status(
                    f"Fetching contents for {course.name}...",
                    "fetching_course",
                    params={"course": course.name},
                )
        elif self.status_msg and self.status_msg.get("code") == "fetching_course":
            self.status = ""
            self.status_msg = None

    async def _run_refresh_course(self, course: Course) -> None:
        try:
            idat_sync = await self._ensure_sync_service()
            async for event in idat_sync.fetch_course_contents(
                Path(self.folder_path), course
            ):
                match event:
                    case CourseRefreshStarted(course_dir=course_dir):
                        self.course_tree.start_refresh(course.id, course_dir)
                        if not self.is_syncing:
                            self._set_error(UiText())
                            self._set_status(
                                f"Fetching contents for {course.name}...",
                                "fetching_course",
                                params={"course": course.name},
                            )
                    case CourseFileDiscovered(path=path, state=state):
                        self.course_tree.add_refreshed_file(course.id, path, state)
                    case CourseRefreshCompleted(error=None):
                        self.course_tree.finish_refresh(course.id)
                    case CourseRefreshCompleted(error=err):
                        err_text = format_ui_error_pair(err)
                        self.course_tree.finish_refresh(course.id, error=err_text)
                        self._set_error(self._with_log_hint(err_text))
                self._notify()
        except CredentialsExpiredError as exc:
            self.course_tree.finish_refresh(
                course.id, error=format_ui_error_pair(exc)
            )
            self._abort_on_auth_expired(exc)
        except IDATSyncError as exc:
            err_text = format_ui_error_pair(exc)
            self.course_tree.finish_refresh(course.id, error=err_text)
            self._set_error(self._with_log_hint(err_text))
            self._notify()

    async def download_item(self, file_id: str) -> None:
        """Download a single cached item concurrently."""
        if (
            self._scanning_local
            or file_id in self._download_tasks
            or not self.folder_path.strip()
        ):
            return
        resolved = self.course_tree.resolve_downloadable_file(file_id)
        if resolved is None:
            return
        course_id, path = resolved
        if (
            course_id in self._bulk_sync_course_ids
            or course_id in self._refresh_tasks
        ):
            return
        if self.idat_sync is None or not self.idat_sync.has_cached_task(path):
            return
        task = asyncio.create_task(self._run_download_item(path))
        self._download_tasks[file_id] = task
        self._notify()
        try:
            await task
        finally:
            self._download_tasks.pop(file_id, None)
            self._notify()

    async def _run_download_item(self, path: Path) -> None:
        if self.idat_sync is None:
            return
        try:
            async for event in self.idat_sync.download_item(path):
                match event:
                    case TaskDownloadStarted(path=p):
                        self.course_tree.set_file_status(p, RowStatus.DOWNLOADING)
                        self._notify()
                    case TaskDownloadProgress():
                        self._on_download_progress(event)
                    case TaskDownloadCompleted(path=p):
                        self._on_download_completed(p)
                    case TaskDownloadFailed(path=p, error=err):
                        self._on_download_failed(p, err)
        except CredentialsExpiredError as exc:
            self.course_tree.set_file_status(
                path, RowStatus.FAILED, error=format_ui_error_pair(exc)
            )
            self._abort_on_auth_expired(exc)

    def cancel_sync(self) -> None:
        """Cancel the active sync task without closing ``self.idat_sync``."""
        task = self._sync_task
        if task is not None and not task.done():
            self._cancel_requested = True
            task.cancel()

    async def aclose(self) -> None:
        """Cancel active tasks and close the underlying IDATSync service."""
        current = asyncio.current_task()
        tasks = [t for t in self._tracked_tasks() if t is not current]
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        await super().aclose()
        service, self.idat_sync = self.idat_sync, None
        if service is not None:
            await service.aclose()

    async def do_logout(self) -> None:
        """Close sync resources and return to LoginFrame."""
        if self.has_active_tasks:
            return
        try:
            await self.aclose()
        finally:
            self.app.switch_to_login()

    async def _init_sync_service(self) -> IDATSync:
        if self.idat_sync is None:
            self.idat_sync = await create_sync_service(self.credentials, self.config)
        if self.idat_sync is None:
            raise IDATSyncError("Sync service failed to initialize")
        if not self.courses_loaded:
            courses = await self.idat_sync.list_courses()
            self._populate_courses(courses)
            await self._scan_local_courses(self._scan_generation)
        return self.idat_sync

    async def _scan_local_courses(self, generation: int) -> None:
        if (
            not self.folder_path.strip()
            or self.idat_sync is None
            or not self.courses_loaded
            or not hasattr(self.idat_sync, "scan_local_courses")
        ):
            return
        self._scanning_local = True
        self._notify()
        try:
            root = Path(self.folder_path)
            files_by_course = await self.idat_sync.scan_local_courses(
                root, self.courses
            )
            if generation != self._scan_generation or not isinstance(
                files_by_course, dict
            ):
                return
            self.course_tree.load_local_files(root, files_by_course)
        except IDATSyncError:
            pass
        finally:
            if generation == self._scan_generation:
                self._scanning_local = False
                self._notify()

    async def _ensure_sync_service(self) -> IDATSync:
        created = self.idat_sync is None
        try:
            return await self._init_sync_service()
        except IDATSyncError as exc:
            _logger.error("Sync setup failed: %s", exc)  # noqa: TRY400
            if created:
                await self.aclose()
            raise
        except BaseException:
            if created:
                await self.aclose()
            raise

    def _with_log_hint(self, error: UiText) -> UiText:
        msg = (
            ui_message(
                "with_log_hint",
                params={"log_file": self.config.log_file.name},
                cause=error.msg,
            )
            if error.msg is not None
            else None
        )
        return UiText(
            f"{error.text}. Check {self.config.log_file.name} for details.",
            msg,
        )

    def _set_error_status(self, exc: IDATSyncError) -> None:
        err = format_ui_error_pair(exc)
        self.auth_expired = isinstance(exc, CredentialsExpiredError)
        if self.auth_expired:
            self._set_error(err)
            self._set_status(
                "Credentials expired. Sign in again.", "credentials_expired_status"
            )
        else:
            self._set_error(self._with_log_hint(err))
            self._set_status(f"Sync error: {err.text}", "sync_error", cause=err.msg)
        self._notify()

    def _set_unexpected_error(self, exc: Exception) -> None:
        text = format_unexpected_error(exc)
        self.auth_expired = False
        self._set_error(UiText(text))
        self.status = f"Sync error: {text}"
        self.status_msg = None
        self._notify()

    async def load_idat_sync(self, credentials: Credentials) -> None:
        """Initialize the sync service and load the user's course list."""
        self.credentials = credentials
        self._set_error(UiText())
        self.auth_expired = False
        async with self._busy(self._set_is_syncing):
            try:
                await self._ensure_sync_service()
            except IDATSyncError as exc:
                await self.aclose()
                self.courses_loaded = False
                self._set_error_status(exc)
            except Exception as exc:
                _logger.exception("Unexpected course load error")
                await self.aclose()
                self.courses_loaded = False
                self._set_unexpected_error(exc)

    async def retry_load(self) -> None:
        """Retry startup initialization after a load error."""
        if self.courses_loaded or self.is_syncing:
            return
        await self.load_idat_sync(self.credentials)

    def _on_course_started(self, course: Course, course_dir: Path) -> None:
        self.course_tree.start_course(course.id, course_dir)
        self._set_status(
            f"Fetching contents for {course.name}...",
            "fetching_course",
            params={"course": course.name},
        )
        self._notify()

    def _on_file_discovered(self, event: CourseFileDiscovered) -> None:
        self.course_tree.add_file(
            event.course.id, event.path, event.state, queued=event.queued
        )
        self._notify()

    def _on_discovery_completed(self, course: Course) -> None:
        self.course_tree.finish_discovery(course.id)
        self._notify()

    def _on_download_started(self, path: Path) -> None:
        self.course_tree.set_file_status(path, RowStatus.DOWNLOADING)
        self._set_status(
            f"Downloading {path.name}...",
            "downloading_file",
            params={"file": path.name},
        )
        self._notify()

    def _on_download_progress(self, event: TaskDownloadProgress) -> None:
        payload = self.course_tree.set_file_progress(
            event.path, event.downloaded, event.total
        )
        if payload is not None and self.app is not None:
            self.app.push_progress(payload)

    def _restore_fetching_status(self) -> None:
        if (
            self.is_syncing
            and not self.course_tree.has_active_sync_downloads()
            and (name := self.course_tree.discovering_course_name())
        ):
            self._set_status(
                f"Fetching contents for {name}...",
                "fetching_course",
                params={"course": name},
            )

    def _on_download_completed(self, path: Path) -> None:
        self.course_tree.set_file_status(path, RowStatus.COMPLETED)
        self._restore_fetching_status()
        self._notify()

    def _on_download_failed(self, path: Path, error: IDATSyncError) -> None:
        self.course_tree.set_file_status(
            path,
            RowStatus.FAILED,
            error=format_ui_error_pair(error),
        )
        self._restore_fetching_status()
        self._notify()

    def _on_course_completed(self, course: Course, error: IDATSyncError | None) -> None:
        status = RowStatus.COMPLETED if error is None else RowStatus.FAILED
        self.course_tree.set_course_status(course.id, status)
        self._notify()

    def _handle_event(self, event: SyncEvent) -> None:
        match event:
            case CourseSyncStarted(course=course, course_dir=course_dir):
                self._on_course_started(course, course_dir)
            case CourseFileDiscovered():
                self._on_file_discovered(event)
            case CourseDiscoveryCompleted(course=course):
                self._on_discovery_completed(course)
            case TaskDownloadStarted(path=path):
                self._on_download_started(path)
            case TaskDownloadProgress():
                self._on_download_progress(event)
            case TaskDownloadCompleted(path=path):
                self._on_download_completed(path)
            case TaskDownloadFailed(path=path, error=error):
                self._on_download_failed(path, error)
            case CourseSyncCompleted(course=course, error=error):
                self._on_course_completed(course, error)

    def _resolve_targets(self, target_ids: set[int] | None) -> list[Course]:
        if target_ids is not None:
            return [c for c in self.courses if c.id in target_ids]
        if self.selected_course_ids:
            return [c for c in self.courses if c.id in self.selected_course_ids]
        if self.in_progress_ids:
            return [c for c in self.courses if c.id in self.in_progress_ids]
        return list(self.courses)

    def _prepare_sync_run(self, targets: Sequence[Course]) -> None:
        self._bulk_sync_course_ids = {c.id for c in targets}
        self._set_error(UiText())
        self.auth_expired = False
        self._set_status("Starting sync...", "starting_sync")
        self.course_tree.reset_for_sync([c.id for c in targets])

    async def _run_sync(
        self,
        path: str,
        target_ids: set[int] | None,
        targets: list[Course] | None,
    ) -> None:
        download_recordings = getattr(self.app, "download_recordings", True)
        idat_sync = await self._ensure_sync_service()
        if targets is None:
            targets = self._resolve_targets(target_ids)
            if not targets:
                return
            self._prepare_sync_run(targets)
            self._notify()

        first_error: IDATSyncError | None = None
        async for event in idat_sync.sync_courses(
            path, targets, download_recordings=download_recordings
        ):
            if (
                isinstance(event, CourseSyncCompleted)
                and event.error is not None
                and first_error is None
            ):
                first_error = event.error
            self._handle_event(event)
        if first_error is not None:
            failed_count = self.course_tree.activity_to_dict()["failed_count"]
            if failed_count > 0:
                noun = "file" if failed_count == 1 else "files"
                failed_err = UiText(
                    f"{failed_count} {noun} failed to download",
                    ui_message("files_failed", params={"count": failed_count}),
                )
                self._set_error(self._with_log_hint(failed_err))
            else:
                self._set_error(self._with_log_hint(format_ui_error_pair(first_error)))
            self._set_status(
                "Sync completed with errors.", "sync_completed_with_errors"
            )
        else:
            self._set_error(UiText())
            self._set_status("Sync done.", "sync_done")
        self._notify()

    async def _check_desktop_sync_folder(self, path: str) -> bool:
        if is_android():
            return True
        self._checking_sync_folder = True
        try:
            is_dir = await asyncio.to_thread(Path(path).is_dir)
        except OSError as exc:
            _logger.error("Sync folder check failed for %s: %s", path, exc)  # noqa: TRY400
            self._set_error_status(
                FileSystemError(f"Sync folder is inaccessible: '{path}'")
            )
            return False
        finally:
            self._checking_sync_folder = False
        if not is_dir:
            _logger.error("Sync folder does not exist: %s", path)
            self._set_error_status(
                FileSystemError(f"Sync folder does not exist: '{path}'")
            )
            return False
        return True

    async def _execute_sync(self, target_ids: set[int] | None) -> None:
        path = self.folder_path.strip()
        if not path or self.has_active_tasks:
            return
        if not await self._check_desktop_sync_folder(path) or self.has_active_tasks:
            return
        targets: list[Course] | None = None
        if self.courses_loaded:
            targets = self._resolve_targets(target_ids)
            if not targets:
                return
            self._prepare_sync_run(targets)
        else:
            self._set_error(UiText())
            self.auth_expired = False
            self._set_status("Loading courses...", "loading_courses")
        self._cancel_requested = False
        async with self._busy(self._set_is_syncing):
            self._sync_task = asyncio.current_task()
            try:
                await self._run_sync(path, target_ids, targets)
            except asyncio.CancelledError:
                if not self._cancel_requested:
                    raise
                self.course_tree.cancel_sync()
                self._set_status("Sync cancelled.", "sync_cancelled")
                self._notify()
            except IDATSyncError as exc:
                self._set_error_status(exc)
            except Exception as exc:
                _logger.exception("Unexpected sync error")
                self._set_unexpected_error(exc)
            finally:
                self._sync_task = None
                self._bulk_sync_course_ids.clear()
                self._cancel_requested = False

    async def do_sync(self) -> None:
        """Run synchronization for selected courses (falling back to active/all)."""
        await self._execute_sync(None)

    async def sync_course(self, course_id: int) -> None:
        """Run synchronization for a single ``course_id`` on demand."""
        await self._execute_sync({course_id})
