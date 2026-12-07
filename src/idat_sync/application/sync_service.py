"""Course synchronization application service."""

import asyncio
import contextlib
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Self

from idat_sync.application.course_repository import CourseRepository
from idat_sync.application.download_manager import DownloadManager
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
    log_sync_event,
)
from idat_sync.application.ports import (
    CredentialsExpiredError,
    Downloader,
    DownloadTask,
    FileSystemError,
    FileSystemPort,
    IDATSyncError,
    RemoteServiceError,
)
from idat_sync.application.task_orchestrator import TaskChannel
from idat_sync.domain.content import Content
from idat_sync.domain.course import Assignments, Course
from idat_sync.domain.path_utils import PathDisambiguator, safe_filename
from idat_sync.domain.sync import ContentSyncState

_logger = logging.getLogger("idat_sync")


def _emit(event: SyncEvent) -> SyncEvent:
    log_sync_event(event)
    return event


def _first_credentials_expired(exc: BaseException) -> CredentialsExpiredError | None:
    if isinstance(exc, CredentialsExpiredError):
        return exc
    if isinstance(exc, BaseExceptionGroup):
        for sub in exc.exceptions:
            if (found := _first_credentials_expired(sub)) is not None:
                return found
    return None


def _make_lazy_assignments_loader(
    get_assignments: Callable[[], Awaitable[Assignments]],
) -> Callable[[], Awaitable[Assignments]]:
    task: asyncio.Task[Assignments] | None = None

    async def _load() -> Assignments:
        nonlocal task
        if task is None:
            task = asyncio.create_task(get_assignments())
        try:
            return await task
        except BaseException:
            task = None
            raise

    return _load


class _CourseStreamRun:  # pylint: disable=too-few-public-methods,too-many-instance-attributes
    """Per-course streaming state shared between discovery tasks and group workers."""

    def __init__(  # noqa: PLR0913  # pylint: disable=too-many-arguments
        self,
        sync: "IDATSync",
        course: Course,
        course_path: Path,
        local_mtimes: Mapping[Path, int],
        errors: list[IDATSyncError],
        *,
        load_assignments: Callable[[], Awaitable[Assignments]],
        download: bool = True,
        download_recordings: bool = True,
    ) -> None:
        self._sync = sync
        self.course = course
        self.course_path = course_path
        self.recordings_folder = course_path / sync.recordings_folder_name
        self.local_mtimes = local_mtimes
        self.errors = errors
        self._load_assignments = load_assignments
        self.download = download
        self.download_recordings = download_recordings
        self.channel = TaskChannel(sync.downloader_groups)
        self.event_queue: asyncio.Queue[SyncEvent | None] = asyncio.Queue()
        self._disambiguator = PathDisambiguator()
        self._synced_count = 0
        self._pending_count = 0

    def _on_item(self, item: Content, *, enqueue: bool = True) -> None:
        new_path = self._disambiguator.disambiguate(item.path)
        if new_path != item.path:
            item = replace(item, path=new_path)
        task = self._sync.download_manager.create_download_task(item)
        if task is None:
            return
        state = self._sync.download_manager.classify_content(item, self.local_mtimes)
        should_enqueue = state is not ContentSyncState.SYNCED and enqueue
        self.event_queue.put_nowait(
            CourseFileDiscovered(self.course, item.path, state, queued=should_enqueue)
        )
        if state is not ContentSyncState.SYNCED:
            self._pending_count += 1
            self._sync.cache_task(item.path, task)
            if should_enqueue:
                self.channel.enqueue(task)
        else:
            self._synced_count += 1

    async def _consume_content(self) -> None:
        async for item in self._sync.course_repository.stream_course_content(
            self.course, self.course_path
        ):
            self._on_item(item, enqueue=self.download)

    async def _consume_assignments(self) -> None:
        if not self.course.has_assignment_modules():
            return
        try:
            assignments = await self._load_assignments()
        except RemoteServiceError as exc:
            _logger.exception("Failed fetching assignments for '%s'", self.course.name)
            self.errors.append(exc)
            return
        self.course.apply_assignments(assignments)
        async for item in self._sync.course_repository.stream_course_assignments(
            self.course, self.course_path
        ):
            self._on_item(item, enqueue=self.download)

    async def _consume_recordings(self) -> None:
        try:
            recordings = await self._sync.course_repository.get_recordings(
                self.course, self.recordings_folder
            )
        except RemoteServiceError as exc:
            _logger.exception("Failed fetching recordings for '%s'", self.course.name)
            self.errors.append(exc)
            return
        for recording in recordings:
            self._on_item(recording, enqueue=self.download and self.download_recordings)

    async def _discover(self) -> None:
        try:
            async with asyncio.TaskGroup() as discovery_tg:
                discovery_tg.create_task(self._consume_content())
                discovery_tg.create_task(self._consume_assignments())
                discovery_tg.create_task(self._consume_recordings())
            self.event_queue.put_nowait(
                CourseDiscoveryCompleted(
                    self.course, self._synced_count, self._pending_count
                )
            )
        finally:
            self.channel.close()

    async def _run_single_task(self, task: DownloadTask) -> None:
        await self._sync.run_download_task(task, self.event_queue, self.errors)

    async def run(self) -> None:
        """Execute discovery and all group workers concurrently until completion."""
        try:
            if self.download:
                async with asyncio.TaskGroup() as tg:
                    tg.create_task(self._discover())
                    for worker in self.channel.create_workers(self._run_single_task):
                        tg.create_task(worker)
            else:
                await self._discover()
        finally:
            self.event_queue.put_nowait(None)


class IDATSync:  # pylint: disable=too-many-instance-attributes
    """Application service coordinating streaming course discovery and downloads."""

    def __init__(  # noqa: PLR0913  # pylint: disable=too-many-arguments
        self,
        course_repository: CourseRepository,
        download_manager: DownloadManager,
        downloader_groups: Sequence[Sequence[Downloader]],
        file_system: FileSystemPort,
        recordings_folder_name: str,
        *,
        closers: Sequence[Callable[[], Awaitable[None]]] = (),
        progress_interval: float = 0.15,
    ) -> None:
        """Initialize the sync service with its repository, managers, and closers."""
        self.course_repository = course_repository
        self.download_manager = download_manager
        self.downloader_groups = downloader_groups
        self.file_system = file_system
        self.recordings_folder_name = recordings_folder_name
        self._closers = list(closers)
        self.progress_interval = progress_interval
        self._cached_tasks: dict[Path, DownloadTask] = {}
        self._group_locks: dict[Downloader, asyncio.Lock] = {}
        for group in downloader_groups:
            lock = asyncio.Lock()
            for dl in group:
                self._group_locks[dl] = lock

    def cache_task(self, path: Path, task: DownloadTask) -> None:
        """Store a pending ``DownloadTask`` keyed by its target ``path``."""
        self._cached_tasks[path] = task

    def _lock_for(self, downloader: Downloader) -> asyncio.Lock:
        lock = self._group_locks.get(downloader)
        if lock is None:
            lock = asyncio.Lock()
            self._group_locks[downloader] = lock
        return lock

    async def run_download_task(
        self,
        task: DownloadTask,
        event_queue: asyncio.Queue[SyncEvent | None],
        errors: list[IDATSyncError] | None = None,
    ) -> None:
        """Execute ``task`` under its group lock and emit lifecycle events."""
        event_queue.put_nowait(TaskDownloadStarted(task.path))
        finished = False
        last_emit: float | None = None
        interval = self.progress_interval

        def _on_progress(downloaded: int, total: int | None) -> None:
            nonlocal last_emit
            if finished:
                return
            now = time.monotonic()
            if last_emit is not None and now - last_emit < interval:
                return
            last_emit = now
            event_queue.put_nowait(TaskDownloadProgress(task.path, downloaded, total))

        try:
            async with self._lock_for(task.downloader):
                await task.download(on_progress=_on_progress)
            self._cached_tasks.pop(task.path, None)
        except CredentialsExpiredError as exc:
            finished = True
            event_queue.put_nowait(TaskDownloadFailed(task.path, exc))
            raise
        except (RemoteServiceError, FileSystemError) as exc:
            finished = True
            if errors is not None:
                errors.append(exc)
            event_queue.put_nowait(TaskDownloadFailed(task.path, exc))
        else:
            finished = True
            event_queue.put_nowait(TaskDownloadCompleted(task.path))
        finally:
            finished = True

    async def aclose(self) -> None:
        """Close all registered async resources, raising the first error if any."""
        closers, self._closers = self._closers, []
        first_error: BaseException | None = None
        for closer in closers:
            try:
                await closer()
            except BaseException as exc:
                if first_error is None:
                    first_error = exc
        if first_error is not None:
            raise first_error

    async def __aenter__(self) -> Self:
        """Enter the async context manager."""
        return self

    async def __aexit__(self, *args: object) -> None:
        """Exit the async context manager and close resources."""
        await self.aclose()

    async def list_courses(self) -> list[Course]:
        """Return all enrolled courses."""
        return await self.course_repository.list_courses()

    async def scan_local_courses(
        self, root_folder: str | Path, courses: Sequence[Course]
    ) -> dict[int, list[Path]]:
        """Scan local course directories for existing files without creating folders."""
        root = Path(root_folder)

        def _scan() -> dict[int, list[Path]]:
            return {
                course.id: sorted(
                    self.file_system.scan_mtimes(
                        root / safe_filename(course.name)
                    ).keys()
                )
                for course in courses
            }

        return await asyncio.to_thread(_scan)

    def has_cached_task(self, path: Path) -> bool:
        """Return True when a pending DownloadTask is cached for ``path``."""
        return path in self._cached_tasks

    def clear_cached_tasks(self) -> None:
        """Discard all cached pending DownloadTasks."""
        self._cached_tasks.clear()

    async def fetch_course_contents(
        self, root_folder: str | Path, course: Course
    ) -> AsyncIterator[SyncEvent]:
        """Fetch remote contents for ``course`` without downloading."""
        course_path = Path(root_folder) / safe_filename(course.name)
        yield _emit(CourseRefreshStarted(course, course_path))
        errors: list[IDATSyncError] = []
        loader = _make_lazy_assignments_loader(self.course_repository.get_assignments)
        try:
            course.sections = await self.course_repository.get_course_sections(
                course.id
            )
            course.assignments = []
            local_mtimes = await asyncio.to_thread(
                self.file_system.scan_mtimes, course_path
            )
            async for event in self._stream_course(
                course,
                course_path,
                local_mtimes,
                errors,
                loader,
                download=False,
            ):
                yield event
        except IDATSyncError as exc:
            yield _emit(CourseRefreshCompleted(course, exc))
            raise
        yield _emit(CourseRefreshCompleted(course, errors[0] if errors else None))

    async def download_item(self, path: Path) -> AsyncIterator[SyncEvent]:
        """Download a single cached item under its downloader group lock."""
        task = self._cached_tasks.get(path)
        if task is None:
            return
        self.file_system.ensure_dir(path.parent)
        queue: asyncio.Queue[SyncEvent | None] = asyncio.Queue()

        async def _run() -> None:
            try:
                await self.run_download_task(task, queue)
            finally:
                queue.put_nowait(None)

        runner = asyncio.create_task(_run())
        try:
            while (ev := await queue.get()) is not None:
                yield _emit(ev)
            await runner
        finally:
            if not runner.done():
                runner.cancel()
                with contextlib.suppress(BaseException):
                    await runner

    async def _stream_course(  # noqa: PLR0913  # pylint: disable=too-many-arguments
        self,
        course: Course,
        course_path: Path,
        local_mtimes: Mapping[Path, int],
        errors: list[IDATSyncError],
        load_assignments: Callable[[], Awaitable[Assignments]],
        *,
        download: bool = True,
        download_recordings: bool = True,
    ) -> AsyncIterator[SyncEvent]:
        run = _CourseStreamRun(
            self,
            course,
            course_path,
            local_mtimes,
            errors,
            load_assignments=load_assignments,
            download=download,
            download_recordings=download_recordings,
        )
        runner = asyncio.create_task(run.run())
        try:
            cred_error: CredentialsExpiredError | None = None
            try:
                while (event := await run.event_queue.get()) is not None:
                    yield _emit(event)
                await runner
            except* CredentialsExpiredError as eg:
                cred_error = _first_credentials_expired(eg)
            if cred_error is not None:
                raise cred_error
        finally:
            if not runner.done():
                runner.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await runner

    async def _sync_course(
        self,
        course: Course,
        course_dir: str | Path,
        *,
        load_assignments: Callable[[], Awaitable[Assignments]],
        download_recordings: bool = True,
    ) -> AsyncIterator[SyncEvent]:
        course_path = Path(course_dir)
        recordings_folder = course_path / self.recordings_folder_name
        yield _emit(CourseSyncStarted(course, course_path))
        errors: list[IDATSyncError] = []

        try:
            course.sections = await self.course_repository.get_course_sections(
                course.id
            )
            course.assignments = []
            self.file_system.ensure_dir(course_path)
            self.file_system.ensure_dir(recordings_folder)
            local_mtimes = self.file_system.scan_mtimes(course_path)

            async for event in self._stream_course(
                course,
                course_path,
                local_mtimes,
                errors,
                load_assignments,
                download_recordings=download_recordings,
            ):
                yield event
        except IDATSyncError as exc:
            yield _emit(CourseSyncCompleted(course, exc))
            raise

        yield _emit(CourseSyncCompleted(course, errors[0] if errors else None))

    async def sync_course(
        self,
        course: Course,
        course_dir: str | Path,
        *,
        download_recordings: bool = True,
    ) -> AsyncIterator[SyncEvent]:
        """Synchronize a single ``course`` into ``course_dir``, yielding SyncEvents."""
        loader = _make_lazy_assignments_loader(self.course_repository.get_assignments)
        async for event in self._sync_course(
            course,
            course_dir,
            load_assignments=loader,
            download_recordings=download_recordings,
        ):
            yield event

    async def sync_courses(
        self,
        root_folder: str | Path,
        courses: Sequence[Course],
        *,
        download_recordings: bool = True,
    ) -> AsyncIterator[SyncEvent]:
        """Synchronize all ``courses`` under ``root_folder``, yielding SyncEvents."""
        root_path = Path(root_folder)
        load_assignments = _make_lazy_assignments_loader(
            self.course_repository.get_assignments
        )
        for course in courses:
            course_dir = root_path / safe_filename(course.name)
            try:
                async for event in self._sync_course(
                    course,
                    course_dir,
                    load_assignments=load_assignments,
                    download_recordings=download_recordings,
                ):
                    yield event
            except CredentialsExpiredError:
                raise
            except IDATSyncError:  # Logged via CourseSyncCompleted
                pass


__all__ = ["IDATSync"]
