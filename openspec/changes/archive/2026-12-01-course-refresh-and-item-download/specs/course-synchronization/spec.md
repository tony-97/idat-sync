# Spec Delta

## MODIFIED Requirements

### Requirement: Structured sync progress reporting and actionable file filtering
`src/idat_sync/application/events.py` SHALL define frozen dataclasses `CourseSyncStarted(course: Course, course_dir: Path)`, `CourseRefreshStarted(course: Course, course_dir: Path)`, `CourseFileDiscovered(course: Course, path: Path, state: ContentSyncState)`, `CourseDiscoveryCompleted(course: Course, synced_count: int, pending_count: int)`, `TaskDownloadStarted(path: Path)`, `TaskDownloadProgress(path: Path, downloaded: int, total: int | None = None)`, `TaskDownloadCompleted(path: Path)`, `TaskDownloadFailed(path: Path, error: IDATSyncError)`, `CourseSyncCompleted(course: Course, error: IDATSyncError | None = None)`, and `CourseRefreshCompleted(course: Course, error: IDATSyncError | None = None)`, type alias `SyncEvent`, and `log_sync_event(event: SyncEvent) -> None` logging `CourseFileDiscovered` at `logging.DEBUG`, remaining silent (no log record emitted) on `TaskDownloadProgress`, logging `CourseSyncStarted`, `CourseRefreshStarted`, `CourseDiscoveryCompleted` (`"Course '%s': %d synced, %d pending."`), `TaskDownloadStarted`, `TaskDownloadCompleted`, `CourseSyncCompleted(course, None)`, and `CourseRefreshCompleted(course, None)` at `logging.INFO`, and logging `TaskDownloadFailed`, `CourseSyncCompleted` with non-`None` `error`, and `CourseRefreshCompleted` with non-`None` `error` at `logging.ERROR` on `logging.getLogger("idat_sync")`. `IDATSync.sync_course` SHALL call `log_sync_event(event)` before yielding each `SyncEvent`, filter out non-downloadable items (such as empty `StringContent` items rejected by `StringDownloader.can_handle`) before emitting `CourseFileDiscovered` or counting them in `CourseDiscoveryCompleted`, and pass `errors[0] if errors else None` into `CourseSyncCompleted`. Verified at the `idat_sync.application.events` (`src/idat_sync/application/events.py`) and `IDATSync` (`src/idat_sync/application/sync_service.py`) seams.

#### Scenario: Filtering non-downloadable empty StringContent items from reported course files
- **WHEN** `[e async for e in IDATSync(...).sync_course(course, course_dir)]` runs on a course containing a synced file, a downloadable missing new file, an outdated file, and an empty `StringContent` summary rejected by `StringDownloader.can_handle`
- **THEN** the yielded events include `CourseSyncStarted(course, Path(course_dir))`, `CourseFileDiscovered(course, synced_file, ContentSyncState.SYNCED)`, `CourseFileDiscovered(course, missing_file, ContentSyncState.NEW)`, `CourseFileDiscovered(course, outdated_file, ContentSyncState.OUTDATED)` (excluding the empty `StringContent` path), `CourseDiscoveryCompleted(course, 1, 2)`, `TaskDownloadStarted`, any throttled `TaskDownloadProgress`, `TaskDownloadCompleted`, and `CourseSyncCompleted(course, None)`

#### Scenario: Reporting task failure and course error to SyncProgressPort
- **WHEN** a `DownloadTask` raises a non-credential `IDATSyncError` (such as `RemoteServiceError` or `FileSystemError`) during `IDATSync.sync_course`, or `log_sync_event` is invoked across all `SyncEvent` variants including `TaskDownloadProgress(path, 512, 1024)`
- **THEN** `TaskDownloadFailed(task.path, exc)` and `CourseSyncCompleted(course, exc)` are logged via `log_sync_event` at `logging.ERROR` and yielded from the async generator, remaining tasks still execute, `TaskDownloadProgress` emits zero log records, and `log_sync_event` logs `CourseFileDiscovered` at `logging.DEBUG` and `CourseSyncStarted`, `CourseRefreshStarted`, `CourseDiscoveryCompleted`, `TaskDownloadStarted`, `TaskDownloadCompleted`, `CourseSyncCompleted(course, None)`, and `CourseRefreshCompleted(course, None)` at `logging.INFO` on `logging.getLogger("idat_sync")`

#### Scenario: Logging refresh lifecycle events at INFO and ERROR levels
- **WHEN** `log_sync_event` is invoked with `CourseRefreshStarted(course, course_dir)`, `CourseRefreshCompleted(course, None)`, and `CourseRefreshCompleted(course, RemoteServiceError("timeout"))`
- **THEN** `CourseRefreshStarted` and `CourseRefreshCompleted(course, None)` log at `logging.INFO` and `CourseRefreshCompleted` with a non-`None` error logs at `logging.ERROR` on `logging.getLogger("idat_sync")`

## ADDED Requirements

### Requirement: Local course file scanning on startup and folder change
`IDATSync.scan_local_courses(root_folder, courses)` SHALL scan each `Path(root_folder) / safe_filename(course.name)` via `scan_mtimes` without creating directories. `SyncFrame` SHALL run it after `_populate_courses` and on `folder_path` changes, skipping missing folders silently. `CourseTree.load_local_files` SHALL insert local files as `Synced` (`on_disk=True`), keeping courses `Idle`, collapsed, and out of `ActivityPanel`. Verified at `IDATSync`, `CourseTree`, and `SyncFrame`.

#### Scenario: Populating local files immediately after loading enrolled courses
- **WHEN** `SyncFrame.load_idat_sync(credentials)` finishes `list_courses()` with `folder_path` pointing to a directory containing previously synced files under `safe_filename(course.name)`
- **THEN** `IDATSync.scan_local_courses` scans via `FileSystemPort.scan_mtimes` without calling `ensure_dir`, `CourseTree` populates those files with status `RowStatus.SYNCED` and `course_dir` set so `resolve_openable_file` returns their local `Path`, each course remains `RowStatus.IDLE` and `open == False`, and `activity_to_dict()` reports zero pending or skipped activity

#### Scenario: Reloading local files and clearing stale state when folder_path changes
- **WHEN** `folder_path` changes after courses are loaded from Folder A (with local files and cached `DownloadTask`s) to Folder B (with different local files or missing directories)
- **THEN** cached `DownloadTask`s are cleared, Folder A's tree entries are replaced with Folder B's local files (skipping silently if Folder B does not exist or cannot be scanned without setting `self.error`), and any stale scan result from a superseded folder change is discarded

#### Scenario: Guarding Sync and Refresh during startup and folder-switch local scans
- **WHEN** the initial local scan runs inside `load_idat_sync` or a rescan runs after changing `folder_path`
- **THEN** `can_sync` is `False` and bulk Sync, per-course Sync, Refresh, `browse_folder`, and `do_logout` remain disabled until the scan completes

### Requirement: Fetch-only per-course content refresh and task caching
`IDATSync.fetch_course_contents(root_folder, course)` SHALL fetch fresh sections, assignments, and recordings without calling `ensure_dir` or downloading any `Content`, classify items against `scan_mtimes`, cache non-`Synced` `DownloadTask`s by `Path` (also cached during `sync_courses`), and emit refresh and discovery events. `CourseTree` SHALL merge refresh results while keeping `on_disk` files and pruning unseen non-`on_disk` entries. Verified at `IDATSync` and `CourseTree`.

#### Scenario: Refreshing a single course without creating folders or downloading files
- **WHEN** `IDATSync.fetch_course_contents(root_folder, course)` runs on a course with `Synced`, `New`, and `Outdated` remote `Content`
- **THEN** `file_system.ensure_dir` is NOT called, no `DownloadTask.download` executes, `CourseRefreshStarted`, `CourseFileDiscovered`, `CourseDiscoveryCompleted`, and `CourseRefreshCompleted(course, None)` are logged and yielded in order, and non-`Synced` `DownloadTask`s are cached in `IDATSync` keyed by their disambiguated `Path`

#### Scenario: Merging remote refresh results with local on-disk files in CourseTree
- **WHEN** a course in `CourseTree` has a local-only file `notes.pdf` (`on_disk=True`), a local file `syllabus.pdf` (`on_disk=True`), and a stale remote-only `old.pdf` (`on_disk=False`, `New`), and Refresh discovers `syllabus.pdf` (`Outdated`) and `week2.pdf` (`New`)
- **THEN** `notes.pdf` stays visible as `Synced`, `syllabus.pdf` updates in place to `Outdated`, `week2.pdf` is added as `New`, and `old.pdf` is pruned when refresh finishes

#### Scenario: Updating course status and sidebar badge after Refresh completes
- **WHEN** Refresh completes for a course with zero `New`, `Outdated`, or `Failed` items vs. with remaining `New` or `Outdated` items vs. with a refresh error
- **THEN** the course transitions from `RowStatus.FETCHING` to `RowStatus.SYNCED` when zero pending/failed items remain, to `RowStatus.IDLE` when pending items remain, and to `RowStatus.FAILED` when Refresh fails (never entering `FETCHING_AND_SYNCING` or `SYNCING`)

### Requirement: Concurrent individual content item downloads
`IDATSync.download_item(path)` SHALL run the cached `DownloadTask` for `path`, serialize same-group tasks via per-`downloader_groups` `asyncio.Lock` while running different groups concurrently, ensure `path.parent` exists, and emit task download lifecycle events. `CourseTree.resolve_downloadable_file(file_id)` SHALL allow only `New`, `Outdated`, and `Failed` files and MUST reject `Synced`, `Completed`, or `Downloading` files. Verified at `IDATSync` and `CourseTree`.

#### Scenario: Downloading an individual New, Outdated, or Failed item using its cached DownloadTask
- **WHEN** `IDATSync.download_item(path)` runs for a cached `New`, `Outdated`, or `Failed` item discovered by Refresh or a prior cancelled/failed Sync
- **THEN** `file_system.ensure_dir(path.parent)` is called, the cached `DownloadTask` executes under its downloader group's lock, `TaskDownloadStarted`, throttled `TaskDownloadProgress`, and `TaskDownloadCompleted` are logged and yielded, and `CourseTree` updates the file to `RowStatus.COMPLETED` (`on_disk=True`, `100%`) without flipping an `Idle` course into `RowStatus.SYNCING`

#### Scenario: Rejecting individual download for Synced, Completed, Downloading, or uncached items
- **WHEN** `CourseTree.resolve_downloadable_file(file_id)` is called for a `Synced`, `Completed`, or `Downloading` file, or `IDATSync.download_item(path)` is called for a path with no cached task
- **THEN** `resolve_downloadable_file` returns `None` and no download runs

#### Scenario: Transitioning course status to Completed when its last pending item finishes
- **WHEN** a refreshed course in `RowStatus.IDLE` has two `New` items and both finish via individual `download_item` calls leaving zero `New`, `Outdated`, `Failed`, or `Downloading` items
- **THEN** after the first download the course remains `RowStatus.IDLE`, and after the second download completes the course transitions to `RowStatus.COMPLETED`

#### Scenario: Serializing concurrent item downloads within the same downloader group
- **WHEN** two `IDATSync.download_item` calls run concurrently for items in the same `downloader_groups` group alongside a third item in a different group
- **THEN** the two same-group downloads do not overlap in execution while the different-group download runs concurrently with them

### Requirement: Concurrent refresh and item download coordination in SyncFrame and UI
`SyncFrame` and `_JsApi` SHALL expose concurrent `refresh_course(course_id)` and `download_item(file_id)` with per-course/per-file mutual exclusion, disabling Sync during any refresh, item download, or local scan and guarding `browse_folder`/`do_logout` with `has_active_tasks`. `CourseMain` SHALL render a Refresh button beside per-course Sync and Download buttons on `New`/`Outdated`/`Failed` rows (en/es i18n). Verified at `SyncFrame`, `MainApp`, `messages.py`, and `index.html`.

#### Scenario: Enforcing concurrency matrix across bulk Sync, Refresh, and Download Item
- **WHEN** Refresh runs on Course A, or individual `download_item` runs on a file in Course A, vs. when Bulk Sync runs on Course A while Course B is idle
- **THEN** Refresh on Course B and `download_item` on another file run concurrently, duplicate Refresh on Course A or duplicate `download_item` on the same file is ignored, `can_sync`, `browse_folder`, and `do_logout` are disabled whenever any refresh, item download, or local scan is active, and during Bulk Sync on Course A, Refresh and `download_item` remain disabled for Course A but allowed for Course B

#### Scenario: Tracking individual downloads in ActivityPanel without polluting Up next or SyncBar
- **WHEN** a course is Refreshed (finding 5 `New` files) and the user clicks Download on 1 of those files without starting Bulk Sync
- **THEN** the other 4 unqueued `New` files MUST NOT appear in `activity_to_dict()["queued"]`, the actively downloading file appears in `downloading` (with `push_progress` updates) and moves to `finished` or `failed` on completion, `SyncBar` remains out of Bulk-Sync cancel mode, and `CourseMain` renders an explicit Download button on `New`, `Outdated`, and `Failed` rows (keeping `open_file` strictly on `Synced` and `Completed` rows)

#### Scenario: Validating desktop sync folder before Refresh
- **WHEN** `not is_android()` and `folder_path` points to a missing directory when `SyncFrame.refresh_course(course_id)` is called
- **THEN** `_check_desktop_sync_folder` fails fast with `fs_read_error` without calling `IDATSync.fetch_course_contents` or modifying existing course rows

### Requirement: Error handling and cancellation isolation for concurrent operations
`CredentialsExpiredError` in any concurrent refresh or item download SHALL cancel all active tasks and set `auth_expired = True`. Non-auth refresh errors SHALL mark that course `Failed` and set `SyncFrame.error` with log hint without cancelling siblings; non-auth item download errors SHALL set only the per-file error (retryable). `cancel_sync()` SHALL stay scoped to bulk sync; `aclose()` SHALL cancel all active tasks. Verified at `SyncFrame` and `CourseTree`.

#### Scenario: Isolating individual download and course refresh errors
- **WHEN** an individual `download_item` raises a non-auth `RemoteServiceError` or `FileSystemError` vs. when `refresh_course` raises a non-auth `RemoteServiceError` while another course refreshes concurrently
- **THEN** the failed item is marked `RowStatus.FAILED` with its formatted per-row error and appears in `activity["failed"]` (still downloadable for retry) without setting `SyncFrame.error`, whereas the failed course refresh marks that course `RowStatus.FAILED` and sets `SyncFrame.error` with the log hint without cancelling the sibling course refresh

#### Scenario: Aborting all concurrent operations on CredentialsExpiredError and aclose
- **WHEN** any concurrent `refresh_course` or `download_item` raises `CredentialsExpiredError`, or `SyncFrame.aclose()` is awaited while bulk sync, refreshes, and item downloads are active
- **THEN** all active sync, refresh, and individual download tasks are cancelled cleanly, and on `CredentialsExpiredError` `auth_expired` becomes `True` with the expired-credentials error state

#### Scenario: Scoping cancel_sync to Bulk Sync without reverting independent downloads
- **WHEN** `SyncFrame.cancel_sync()` is called during Bulk Sync on Course A while an individual `download_item` is running on Course B
- **THEN** only `_sync_task` is cancelled and only Course A's in-flight/queued rows revert, while Course B's independent download continues unaffected
