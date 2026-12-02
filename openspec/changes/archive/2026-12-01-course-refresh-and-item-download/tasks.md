# Tasks

## 1. Refresh Events & Local Course Scanning

- [x] 1.1 Add `CourseRefreshStarted` and `CourseRefreshCompleted` to `SyncEvent` and `log_sync_event` at the `idat_sync.application.events` seam (TDD: failing test first in `tests/test_sync_pipeline.py`), and verify with `python -m unittest tests/test_sync_pipeline.py`.
- [x] 1.2 Add `async def scan_local_courses(root_folder, courses)` to `IDATSync` delegating `FileSystemPort.scan_mtimes` via `asyncio.to_thread` without calling `ensure_dir` (TDD: failing test first in `tests/test_sync_pipeline.py`), and verify with `python -m unittest tests/test_sync_pipeline.py`.
- [x] 1.3 Add `_FileNode.on_disk`, `load_local_files`, and `reset_local_files` to `CourseTree` so local files appear as `Synced`, open via `resolve_openable_file`, leave courses `Idle`/collapsed, and stay excluded from `activity_to_dict()` (TDD: failing test first in `tests/test_i18n_ui.py`), and verify with `python -m unittest tests/test_i18n_ui.py`.
- [x] 1.4 Wire automatic local scanning in `SyncFrame` right after `_populate_courses` inside `load_idat_sync` and on `set_folder_path`/`browse_folder` (with `_scanning_local` guard, `_scan_generation` stale-scan drop, silent skip on missing/inaccessible folders, and `clear_cached_tasks` on folder switch), and verify with `python -m unittest tests/test_i18n_ui.py`.

## 2. Fetch-Only Per-Course Refresh

- [x] 2.1 Add `download: bool = True`, `_cached_tasks`, `has_cached_task`, `clear_cached_tasks`, and `fetch_course_contents(root_folder, course)` to `IDATSync` (no `ensure_dir`, no downloads, emits `CourseRefreshStarted`/`CourseFileDiscovered`/`CourseDiscoveryCompleted`/`CourseRefreshCompleted`, caches non-`SYNCED` `DownloadTask`s during both Refresh and Sync), and verify with `python -m unittest tests/test_sync_pipeline.py`.
- [x] 2.2 Add `start_refresh`, `add_refreshed_file`, and `finish_refresh` to `CourseTree` merging remote discoveries while preserving `on_disk` files, updating newer remote matches to `Outdated`, pruning unseen non-`on_disk` entries, and setting course status to `SYNCED`/`IDLE`/`FAILED` without entering `SYNCING` or polluting `ActivityPanel`, and verify with `python -m unittest tests/test_i18n_ui.py`.
- [x] 2.3 Add concurrent `SyncFrame.refresh_course(course_id)` and `_JsApi.refresh_course(course_id)` with desktop `_check_desktop_sync_folder`, per-course mutual exclusion, Bulk-Sync gating (`can_sync`/`has_active_tasks`), non-auth refresh error isolation (course `Failed` + global error with log hint), and `CredentialsExpiredError` global abort, and verify with `python -m unittest tests/test_i18n_ui.py`.

## 3. Concurrent Individual Content Item Downloads

- [x] 3.1 Add `IDATSync.download_item(path)` with per-`downloader_groups` `asyncio.Lock` serialization (shared with `_CourseStreamRun._run_single_task`), `ensure_dir(path.parent)`, throttled `TaskDownloadProgress`, and cache removal on completion, and verify with `python -m unittest tests/test_sync_pipeline.py`.
- [x] 3.2 Add `CourseTree.resolve_downloadable_file(file_id)` (`New`/`Outdated`/`Failed` only), `_activity_file_paths` tracking in `activity_to_dict()` (keeping unqueued refreshed files out of `queued`), course `Completed` transition when the last pending/failed file finishes without entering `Syncing`, and `cancel_sync()` isolation to `_activity_course_ids`, and verify with `python -m unittest tests/test_i18n_ui.py`.
- [x] 3.3 Add concurrent `SyncFrame.download_item(file_id)` and `_JsApi.download_item(file_id)` with per-file/per-course exclusion, `has_active_tasks` guarding `can_sync`/`browse_folder`/`do_logout`, per-row error isolation without setting `SyncFrame.error`, `CredentialsExpiredError` global abort, `aclose()` cancelling all active tasks, and `to_dict()` exposing `has_active_tasks`, `refreshing_course_ids`, `bulk_sync_course_ids`, and `can_download`, and verify with `python -m unittest tests/test_i18n_ui.py`.

## 4. SolidJS UI, i18n & Verification

- [x] 4.1 Add en/es i18n keys (`src/idat_sync/ui/messages.py`, `frontend/src/i18n/{en,es}.ts`), render the Refresh button beside per-course Sync and explicit Download buttons on `New`/`Outdated`/`Failed` rows in `CourseMain.tsx` (leaving `open_file` on `Synced`/`Completed` only), guard `Sidebar.tsx` folder/logout buttons on `has_active_tasks`, rebuild `src/idat_sync/ui/index.html`, and verify with `npm --prefix frontend run typecheck`, `npm --prefix frontend run build`, and `python -m unittest tests/test_i18n_ui.py`.
- [x] 4.2 Run the full test suite (`python -m unittest`), frontend typecheck (`npm --prefix frontend run typecheck`), and lint (`ruff check .`, `pylint src tests`) and verify all checks pass.
