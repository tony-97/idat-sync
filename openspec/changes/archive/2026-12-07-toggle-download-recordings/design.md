# Design

## Context

See `proposal.md` for motivation and scope. The streaming per-course sync pipeline is governed by `docs/adr/0006-streaming-sync-pipeline.md`, and frontend-owned `en`/`es` i18n plus file-backed `preferences.json` persistence are governed by `docs/adr/0009-frontend-i18n-and-preferences-persistence.md`. No new ADR is needed because this change extends both patterns directly without introducing a hard-to-reverse architectural trade-off.

Currently, `IDATSync._CourseStreamRun` runs `_consume_content()`, `_consume_assignments()`, and `_consume_recordings()` concurrently inside `asyncio.TaskGroup`, unconditionally enqueueing every non-`SYNCED` item when `download=True`. In the UI layer, `CourseTree.add_file` counts every non-`SYNCED` file into `node.progress.total` and `Activity.queued`, and `CourseTree.set_file_status(..., RowStatus.COMPLETED)` increments `node.progress.done` whenever `node.status is not RowStatus.IDLE`.

## Goals / Non-Goals

**Goals:**
- Allow `IDATSync.sync_course` and `IDATSync.sync_courses` to discover and cache `RecordingContent` without enqueueing downloads when `download_recordings=False`.
- Keep `SyncBar` progress and `Activity.queued` accurate for the files actually enqueued in a sync run while leaving skipped `RecordingContent` rows actionable in `CourseMain` and counted in `Sidebar`'s pending badge.
- Persist `download_recordings` cleanly in `preferences.json` with silent migration from existing 3-key files and expose it through a responsive, localized top-bar toggle.

**Non-Goals:**
- Bypassing `_bulk_sync_course_ids` to permit mid-sync manual clicks on skipped recordings inside an actively syncing course.
- Altering `TaskChannel`, `Downloader`, or SharePoint/Moodle adapters.

## Decisions

### 1. Discover and cache `RecordingContent` with `CourseFileDiscovered.queued` instead of skipping `_consume_recordings()`
- **Choice**: Keep `_consume_recordings()` and `ensure_dir(recordings_folder)` running when `download_recordings=False`. Pass `enqueue=self.download and self.download_recordings` from `_consume_recordings()` into `_on_item()`, emit `CourseFileDiscovered(course, item.path, state, queued=should_enqueue)` (where `should_enqueue` is `True` only when `state is not ContentSyncState.SYNCED and enqueue`), cache the `DownloadTask` regardless of `enqueue`, and enqueue to `self.channel` only when `should_enqueue` is `True`. `fetch_course_contents` (`download=False`) naturally emits `queued=False` for all discovered items. Keep `CourseDiscoveryCompleted.pending_count` counting all non-synced items discovered (consistent between sync and refresh), and preserve `RemoteServiceError` recording on `CourseSyncCompleted` if SharePoint listing fails.
- **Alternative considered**: Skipping `_consume_recordings()` entirely when `download_recordings=False`. Rejected because users still want recordings listed in `CourseMain` right after sync so they can manually click **Download** on specific sessions without running a separate **Refresh**.

### 2. Track per-file `queued` state in `CourseTree` and tighten `set_file_status` completion guard
- **Choice**: Store `queued: bool = True` on `_FileNode` (passed via `CourseTree.add_file(..., queued: bool = True)`). When `state is not ContentSyncState.SYNCED and not queued`, still insert the file into `node.file_paths` and `_file_to_course` (so `resolve_downloadable_file` and `download_item` work), but do NOT increment `node.progress.total` and exclude `not f.queued` rows from `activity_to_dict()` while their status is `NEW`/`OUTDATED`. Already-`SYNCED` recordings remain visible and counted in `Activity.skipped`.
- **Post-sync manual download fix**: Change `CourseTree.set_file_status(..., RowStatus.COMPLETED)` from `node.status is not RowStatus.IDLE` to `node.status in _ACTIVE_COURSE_STATUSES`. Previously, clicking **Download** on a skipped recording after a course finished (`RowStatus.COMPLETED`) would increment `node.progress.done` past `node.progress.total` and flip the course row back to `RowStatus.SYNCING`. Once started manually, `path` is added to `_activity_file_paths`, so `activity_to_dict()` tracks it in `downloading` -> `finished`/`failed` without corrupting the finished course row.
- **Alternative considered**: Adding a separate `RowStatus.SKIPPED` status. Rejected because skipped recordings are genuinely `New`/`Outdated` remote items eligible for manual `download_item` and the `Needs update` filter.

### 3. Own `download_recordings` in `Preferences` / `MainApp` and snapshot in `SyncFrame`
- **Choice**: Add `download_recordings: bool = True` to frozen `Preferences` (`preferences.py`), validated strictly with `isinstance(value, bool)` (rejecting `int` subclasses like `0`/`1` and strings like `"false"`). Missing keys heal silently to `True` and trigger a 4-key save; invalid values log a warning and heal to `True`. `MainApp` exposes `self.download_recordings`, merges `"download_recordings"` into `get_state()`, and exposes `set_download_recordings(enabled: bool)` (bridged via `_JsApi.set_download_recordings` on the app loop). `SyncFrame._run_sync` snapshots `self.app.download_recordings` (defaulting to `True` when `self.app is None`) once at sync start and passes `download_recordings=...` into `idat_sync.sync_courses(...)`.
- **Alternative considered**: Storing the toggle on `SyncFrame` only or blocking `MainApp.set_download_recordings` during `is_syncing`. Rejected because preferences are owned centrally by `MainApp` (per ADR-0009), and snapshotting per sync run guarantees consistent mid-run behavior while keeping `MainApp` setters uniform with `set_locale`/`set_theme`.

### 4. Responsive top-bar toggle in `Sidebar.tsx`
- **Choice**: Place a `Button` with a `video` icon (`Icons.tsx`) and localized label (`"Recordings"` / `"Grabaciones"` + tooltip in `en.ts`/`es.ts`) in the top bar right-hand control group (`Sidebar.tsx`), styled with `active={appState.download_recordings}` and `aria-pressed={appState.download_recordings}`. Hide the text label on `max-sm` (`<span class="max-sm:hidden">`) so narrow mobile screens stay single-line while preserving the icon, active state, and tooltip. Disable the button only while `appState.is_syncing` (matching course selection checkboxes, since toggling does not interfere with `refresh_course` or manual `download_item`).
- **Alternative considered**: Placing the toggle inside `SyncBar.tsx`. Rejected because `SyncBar` swaps its layout completely during syncing and error states and is tighter on mobile.

### 5. Modules Touched & Confirmed Public Test Seams
- **Modules touched**:
  - `src/idat_sync/application/events.py`
  - `src/idat_sync/application/sync_service.py`
  - `src/idat_sync/ui/preferences.py`
  - `src/idat_sync/ui/app.py`
  - `src/idat_sync/ui/course_tree.py`
  - `src/idat_sync/ui/sync_frame.py`
  - `frontend/src/types.ts`, `frontend/src/bridge.ts`, `frontend/src/components/Icons.tsx`, `frontend/src/components/Sidebar.tsx`, `frontend/src/i18n/en.ts`, `frontend/src/i18n/es.ts`, rebuilt `src/idat_sync/ui/index.html`
- **Confirmed public test seams**:
  - `IDATSync` (`src/idat_sync/application/sync_service.py`) and `application.events` (`src/idat_sync/application/events.py`)
  - `load_preferences` / `save_preferences` (`src/idat_sync/ui/preferences.py`)
  - `MainApp` & `_JsApi` (`src/idat_sync/ui/app.py`)
  - `CourseTree` (`src/idat_sync/ui/course_tree.py`)
  - `SyncFrame` (`src/idat_sync/ui/sync_frame.py`)
  - Frontend build verification (`npm run typecheck` and `npm run build` in `frontend/`)

## Risks / Trade-offs

- **SharePoint latency still paid during sync when toggle is OFF** -> Accepted trade-off so recordings remain immediately discoverable and manually downloadable without an extra **Refresh** step; SharePoint metadata listing is orders of magnitude faster than video downloads.
- **Per-file Download stays disabled while a course is in `_bulk_sync_course_ids`** -> Keeps `cancel_sync()` and mid-sync progress tracking simple; because syncing without recordings finishes quickly, skipped recordings become clickable immediately afterward.
- **Existing tests asserting exact 3-key `preferences.json` dicts** -> Existing `tests/test_i18n_ui.py` expectations for the 3-key `preferences.json` schema will be updated alongside new 4-key and silent-upgrade tests.

## Migration Plan

Existing 3-key `preferences.json` files (`sync_folder`, `theme`, `locale`) are silently upgraded on startup by `load_preferences` to include `"download_recordings": true`, preserving current default behavior for existing users with zero manual intervention.
