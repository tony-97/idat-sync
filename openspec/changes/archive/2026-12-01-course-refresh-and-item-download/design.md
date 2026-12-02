# Design

## Context

See `proposal.md` for motivation and scope. `IDATSync` (`src/idat_sync/application/sync_service.py`) currently couples remote discovery and download execution inside `_CourseStreamRun` (per [ADR-0006](../../../docs/adr/0006-streaming-sync-pipeline.md)), `CourseTree` (`src/idat_sync/ui/course_tree.py`) assumes every course interaction is a full sync that wipes children on `start_course`, and `SyncFrame` (`src/idat_sync/ui/sync_frame.py`) tracks a single `_sync_task` guarded by `is_syncing`. `FileSystemPort.scan_mtimes` (`src/idat_sync/infrastructure/filesystem.py`) already handles Windows extended-length paths, skips `.part` files, and returns `{}` when a course directory does not exist.

This design stays strictly inside the hexagonal layer boundaries of [ADR-0001](../../../docs/adr/0001-hexagonal-ports-and-adapters.md), path sanitization rules of [ADR-0002](../../../docs/adr/0002-path-sanitization-compatibility.md), single-file SolidJS UI architecture of [ADR-0008](../../../docs/adr/0008-vite-solidjs-single-file-ui.md), and frontend i18n/preferences model of [ADR-0009](../../../docs/adr/0009-frontend-i18n-and-preferences.md).

## Goals / Non-Goals

**Goals:**
- Reuse `FileSystemPort.scan_mtimes` and `_CourseStreamRun` discovery rather than duplicating Moodle/SharePoint traversal or filesystem scanning.
- Preserve `downloader_groups` per-group serialization when individual downloads run concurrently.
- Keep `CourseTree` pure-Python and deterministic when merging local on-disk files, remote refresh results, bulk syncs, and individual downloads.
- Maintain strict per-course and per-file mutual exclusion and clean cancellation on `CredentialsExpiredError` and `aclose()`.

**Non-Goals:**
- Changing `FileSystemPort`, `CourseRepository`, or any Moodle/SharePoint adapter/downloader interfaces.
- Persisting discovered `DownloadTask` caches across app restarts.
- Introducing new ADRs (all choices below are local, reversible extensions of existing patterns).

## Decisions

### 1. Discovery-only mode on `_CourseStreamRun` + `IDATSync` task cache and group locks

**Decision:** Parameterize `_CourseStreamRun` with `download: bool = True` and an optional `task_cache: dict[Path, DownloadTask]` (owned by `IDATSync` as `self._cached_tasks` and cleared via `clear_cached_tasks()`).
- When `download=False` (`fetch_course_contents`), `_CourseStreamRun` runs `_discover()` without spawning group workers and without calling `ensure_dir`; `_on_item` still disambiguates paths, classifies via `download_manager.classify_content`, caches non-`SYNCED` `DownloadTask`s in `self._cached_tasks[item.path]`, and emits `CourseFileDiscovered` / `CourseDiscoveryCompleted`.
- `sync_course` / `sync_courses` also populates `self._cached_tasks` for non-`SYNCED` items (removing a path on `TaskDownloadCompleted`) so cancelled or failed sync items can be downloaded individually without re-refreshing.
- `IDATSync` lazily maintains one `asyncio.Lock` per group index in `self.downloader_groups` (matching `TaskChannel`'s 1-worker-per-group concurrency). `download_item(path)` looks up `(task, group_index)`, acquires that group's lock, ensures `path.parent` via `self.file_system.ensure_dir`, runs `task.download(on_progress=...)` with the same throttled progress wrapper, and yields `TaskDownloadStarted` -> `TaskDownloadProgress` -> `TaskDownloadCompleted` / `TaskDownloadFailed`.
- `IDATSync.scan_local_courses(root_folder, courses)` is `async def` and delegates `self.file_system.scan_mtimes(Path(root_folder) / safe_filename(course.name))` via `asyncio.to_thread` (keeping `asyncio.to_thread` out of `SyncFrame` and never blocking the event loop).

**Alternatives considered:**
- *Separate discovery pipeline for Refresh*: rejected because it would duplicate `PathDisambiguator`, assignment loading, recording error isolation, and `DownloadManager` filtering.
- *Running `task.download()` without group locks*: rejected because rapid clicks on multiple SharePoint items would bypass per-host serialization and trigger rate-limit errors.

### 2. Dedicated `CourseRefreshStarted` and `CourseRefreshCompleted` `SyncEvent` variants

**Decision:** Add frozen `CourseRefreshStarted(course: Course, course_dir: Path)` and `CourseRefreshCompleted(course: Course, error: IDATSyncError | None = None)` to `src/idat_sync/application/events.py` and `SyncEvent`, logged at `INFO` (or `ERROR` when `error is not None`).

**Alternatives considered:**
- *Reusing `CourseSyncStarted` / `CourseSyncCompleted`*: rejected because logs would falsely report `"Syncing course..."` and `SyncFrame._handle_event` could not distinguish a destructive sync start from a non-destructive refresh merge.

### 3. Non-destructive merge model and separate individual activity tracking in `CourseTree`

**Decision:**
- Add `on_disk: bool = False` on `_FileNode` (`True` when loaded by `load_local_files`, classified `SYNCED`, or finished as `COMPLETED`), plus `downloadable: bool = False` (or cached-path lookup via `SyncFrame`) serialized to `FileNode.to_dict()`.
- Add `load_local_files(course_id, course_dir, paths)` and `reset_local_files()` to populate/replace local files as `RowStatus.SYNCED` (`on_disk=True`) while keeping courses `RowStatus.IDLE`, `open=False`, and excluded from `ActivityPanel`.
- Add `start_refresh(course_id, course_dir)`, `add_refreshed_file(course_id, path, state)`, and `finish_refresh(course_id, error=None)`:
  - `start_refresh` sets `course_dir`, tracks `_seen_refresh_paths[course_id] = set()`, and sets course status to `RowStatus.FETCHING` without clearing children.
  - `add_refreshed_file` updates an existing node in place (preserving `on_disk=True` if already on disk, e.g. `Synced -> Outdated`) or inserts a new node, and registers `path` in `_file_to_course` when non-`SYNCED` so individual downloads can update it.
  - `finish_refresh` prunes files in that course where `not file_node.on_disk` and `path not in seen_paths` (removing empty parent folders too), recomputes `node.progress`, and sets course status to `FAILED` (if error), `SYNCED` (if 0 `New`/`Outdated`/`Failed`/`Downloading`), or `IDLE` (if pending items remain).
- Track individually downloaded file paths in `_activity_file_paths: set[Path]` alongside `_activity_course_ids: set[int]`:
  - `activity_to_dict()` projects all non-`SYNCED` files from `_activity_course_ids` plus all files in `_activity_file_paths` (deduplicated). Thus refreshed-but-unqueued `New`/`Outdated` files never appear in `ActivityPanel`'s `queued` ("Up next") bucket.
  - `set_file_status` for an individual download updates file status and course `progress` counters without forcing an `IDLE` course into `RowStatus.SYNCING`, and transitions an `IDLE` course to `RowStatus.COMPLETED` when `done == total` and zero pending/failed/downloading files remain.
  - `cancel_sync()` only reverts courses in `_activity_course_ids`, leaving independent downloads in `_activity_file_paths` untouched.
- Add `resolve_downloadable_file(file_id) -> tuple[int, Path] | None` returning `(course_id, path)` only when status is in `{NEW, OUTDATED, FAILED}` and `course_dir` is set.

**Alternatives considered:**
- *Clearing children on Refresh and re-scanning disk afterwards*: rejected because it causes tree flicker during refresh and risks hiding local files if refresh fails mid-flight.

### 4. Concurrent task registry and busy gating in `SyncFrame` & `_JsApi`

**Decision:**
- `SyncFrame` tracks:
  - `_sync_task: asyncio.Task[Any] | None` + `_bulk_sync_course_ids: set[int]`
  - `_refresh_tasks: dict[int, asyncio.Task[Any]]`
  - `_download_tasks: dict[str, asyncio.Task[Any]]` (keyed by `file_id`)
  - `_scanning_local: bool` + `_scan_generation: int` + `_scan_task: asyncio.Task[Any] | None`
- `has_active_tasks` property: `self.is_syncing or bool(self._refresh_tasks) or bool(self._download_tasks) or self._scanning_local`.
- `can_sync` property: `not self.has_active_tasks and bool(self.folder_path.strip())`.
- `browse_folder()` and `do_logout()` guard on `self.has_active_tasks`.
- `refresh_course(course_id)` is allowed when `courses_loaded`, `folder_path` is non-empty, `not _scanning_local`, `course_id not in _refresh_tasks`, and `course_id not in _bulk_sync_course_ids`; validates `_check_desktop_sync_folder` on desktop first.
- `download_item(file_id)` resolves `(course_id, path)` via `course_tree.resolve_downloadable_file(file_id)`, verifies `idat_sync.has_cached_task(path)`, `file_id not in _download_tasks`, `course_id not in _bulk_sync_course_ids`, `course_id not in _refresh_tasks`, and `not _scanning_local`.
- On `CredentialsExpiredError` in any refresh or item download, `_abort_on_auth_expired(exc)` cancels `_sync_task`, all `_refresh_tasks`, and all `_download_tasks`, and sets `auth_expired = True` + expired error state.
- `aclose()` cancels all tracked tasks (`_sync_task`, `_scan_task`, `_refresh_tasks`, `_download_tasks`) before closing `self.idat_sync`.
- `to_dict()` adds `has_active_tasks`, `refreshing_course_ids` (sorted `list[int]`), and `bulk_sync_course_ids` (sorted `list[int]`); each serialized file row includes `can_download: bool` (true when status in `{New, Outdated, Failed}` and cached task exists, and file/course not blocked).
- `_JsApi` exposes `refresh_course(course_id)` and `download_item(file_id)` via `_schedule(...)`. When `browse_folder()` changes the folder while `courses_loaded` is `True`, `SyncFrame` schedules `_reload_local_files(generation)` on `self.app.loop` (when running) so `set_folder_path` remains non-blocking on the pywebview thread.

### 5. Frontend & i18n updates (`frontend/src/` -> `src/idat_sync/ui/index.html`)

**Decision:**
- `CourseMain.tsx`:
  - Add a secondary Refresh button (`callApi("refresh_course", course.id)`) next to `Sync course` with a spinner while `refreshing_course_ids` includes `course.id`, disabled when `!folder_path`, `_scanning_local`, `refreshing`, or `course.id` is in `bulk_sync_course_ids`.
  - Add an explicit Download icon button (`callApi("download_item", file.id)`) with `e.stopPropagation()` on `FileRow` when `file.can_download` is `true` (status `New`, `Outdated`, or `Failed` with cached task). Keep full-row click strictly for `open_file` on `Synced`/`Completed`.
- `Sidebar.tsx`: disable `Change` folder, `Sign out`, and selection controls on `has_active_tasks` (where appropriate: `browse_folder` and `logout` on `has_active_tasks`, selection checkboxes on `is_syncing`).
- `ui/messages.py` + `frontend/src/i18n/{en,es}.ts`: add localized messages/labels for Refresh action, refreshing state, and Download item tooltip/label.

## Modules Touched & Public Test Seams

| Module | Public Seam |
|---|---|
| `src/idat_sync/application/events.py` | `CourseRefreshStarted`, `CourseRefreshCompleted`, `SyncEvent`, `log_sync_event` |
| `src/idat_sync/application/sync_service.py` | `IDATSync.scan_local_courses`, `fetch_course_contents`, `download_item`, `has_cached_task`, `clear_cached_tasks` |
| `src/idat_sync/ui/course_tree.py` | `CourseTree.load_local_files`, `reset_local_files`, `start_refresh`, `add_refreshed_file`, `finish_refresh`, `resolve_downloadable_file`, `activity_to_dict` |
| `src/idat_sync/ui/sync_frame.py` | `SyncFrame.load_idat_sync`, `set_folder_path`, `browse_folder`, `refresh_course`, `download_item`, `cancel_sync`, `do_logout`, `aclose`, `to_dict` |
| `src/idat_sync/ui/app.py` | `MainApp._JsApi.refresh_course`, `MainApp._JsApi.download_item` |
| `src/idat_sync/ui/messages.py`, `frontend/src/` -> `src/idat_sync/ui/index.html` | `ui_message`, SolidJS bundle build (`npm run typecheck && npm run build`) |

## Risks / Trade-offs

- **Risk**: `Course.sections` / `Course.assignments` are mutated on `Course` during discovery; running Refresh and Sync on the same `course_id` would race. → **Mitigation**: Enforce per-course mutual exclusion (`course_id not in _refresh_tasks` and `course_id not in _bulk_sync_course_ids`) and disable Bulk Sync while any refresh is active.
- **Risk**: Rapid folder switches could apply an older local scan result after a newer folder was selected. → **Mitigation**: Increment `_scan_generation` on every `set_folder_path` call and ignore scan results whose generation no longer matches.
- **Risk**: Existing `tests/test_architecture.py` forbids `asyncio.to_thread` in `SyncFrame` or inner-layer imports. → **Mitigation**: Place `asyncio.to_thread` inside `IDATSync.scan_local_courses` (and verify with `python -m unittest tests/test_architecture.py`).
- **Risk**: Concurrent `download_item` while Bulk Sync runs on *another* course shares `downloader_groups` locks only if `sync_course` and `download_item` both respect per-group locks. → **Mitigation**: Have `_CourseStreamRun._run_single_task` also acquire the same per-group `asyncio.Lock` on `IDATSync` (trivial no-op when uncontended, and prevents same-group overlap between a Bulk Sync worker and an independent `download_item`).
