# Proposal

## Why

After loading enrolled `Course` rows, users currently see empty courses until they run a full synchronization, even when files already exist in the selected local folder. They also have no way to check what new or outdated `Content` exists in a single `Course` without immediately downloading everything, nor any way to download one specific `Content` item on demand.

## What Changes

- **Local course file scan**: Scan `root_folder / safe_filename(course.name)` via `FileSystemPort.scan_mtimes` (without creating directories) automatically right after `list_courses()` completes and whenever `folder_path` changes, populating `CourseTree` with existing local files as `Synced` so they are immediately browseable and openable via `open_file`.
- **Per-course Refresh (fetch-only)**: Add `IDATSync.fetch_course_contents(root_folder, course)`, `CourseRefreshStarted` / `CourseRefreshCompleted` `SyncEvent` variants, `SyncFrame.refresh_course(course_id)`, `_JsApi.refresh_course(course_id)`, and a Refresh button next to the per-course Sync button in `CourseMain`. Refresh fetches remote sections, assignments, and recordings without creating folders or downloading files, merges results into `CourseTree` while keeping local `on_disk` files visible and pruning stale remote-only `New` entries, and caches discovered `DownloadTask`s keyed by `Path`.
- **Individual item download**: Add `IDATSync.download_item(path)`, `SyncFrame.download_item(file_id)`, `_JsApi.download_item(file_id)`, and a Download button on `New`, `Outdated`, and `Failed` file rows in `CourseMain`. Individual downloads execute the cached `DownloadTask` concurrently across items while serializing within each `downloader_groups` group via per-group locks, report progress/completion/failure in `CourseTree` and `ActivityPanel` (without placing unqueued refreshed files into `Up next`), and transition a course to `Completed` once its last pending/failed file finishes.
- **Concurrency & busy gating**: Allow concurrent refreshes across courses and concurrent item downloads across files (including on courses outside an active bulk sync), while enforcing per-course and per-file mutual exclusion, disabling bulk/per-course Sync while any refresh, individual download, or local scan is active, gating `browse_folder` and `do_logout` behind `has_active_tasks`, cancelling all active tasks on `CredentialsExpiredError` or `aclose()`, and adding en/es i18n strings.

## Non-Goals

- Re-downloading already `Synced` or `Completed` files.
- Per-file or per-course cancel buttons (`Cancel` remains scoped to bulk/course sync; `aclose()` still cancels all in-flight tasks on exit).
- Upgrading an in-flight course refresh into a bulk sync.
- Making `Outdated` files openable via `open_file` (remains `Synced`/`Completed` only).
- Persistent caching of `DownloadTask`s across restarts or long-lived assignment caching across separate refreshes.

## Capabilities

### New Capabilities

_(None — all requirements extend `course-synchronization`.)_

### Modified Capabilities

- `course-synchronization`: Adds `CourseRefreshStarted` / `CourseRefreshCompleted` to `SyncEvent`, local course file scanning on startup and folder change, concurrent fetch-only per-course refresh, and concurrent individual `Content` item downloads.

## Impact

- **Application**: `src/idat_sync/application/events.py`, `src/idat_sync/application/sync_service.py`
- **UI Controllers & Bridge**: `src/idat_sync/ui/course_tree.py`, `src/idat_sync/ui/sync_frame.py`, `src/idat_sync/ui/app.py`, `src/idat_sync/ui/messages.py`
- **Frontend**: `frontend/src/` (components, bridge, types, en/es i18n) rebuilt into `src/idat_sync/ui/index.html`
- **Applicable `agent-os/standards/`**: `global/layer-boundaries`, `backend/content-strategy-dispatch`, `frontend/i18n-messages`, `testing/composition-and-seams`
