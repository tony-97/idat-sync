# Proposal

## Why

Downloading class `RecordingContent` videos from SharePoint/Teams is slow and bandwidth-heavy when users only want to pull updated Moodle course materials. Users need a persistent toggle to skip automatic `RecordingContent` downloads during `Course` synchronization while still discovering recordings so individual ones can be downloaded manually on demand.

## What Changes

- Add an optional `download_recordings: bool = True` parameter to `IDATSync.sync_course` and `IDATSync.sync_courses` (`src/idat_sync/application/sync_service.py`) and a `queued: bool = True` field on `CourseFileDiscovered` (`src/idat_sync/application/events.py`).
- When `download_recordings=False`, still create `recordings_folder`, discover `RecordingContent` items, preserve SharePoint discovery error reporting, keep `SYNCED` recordings visible, cache pending `RecordingContent` `DownloadTask`s for manual download, and emit `CourseFileDiscovered(..., queued=False)` without enqueueing them to download workers.
- Update `CourseTree` (`src/idat_sync/ui/course_tree.py`) so `queued=False` items remain visible as `New`/`Outdated` in `CourseMain` (with their manual **Download** button and `Sidebar` pending badge) without inflating sync progress or appearing in `Activity.queued`, and tighten `set_file_status` so post-sync manual downloads do not mutate a finished course's status or percentage.
- Snapshot `MainApp.download_recordings` in `SyncFrame` (`src/idat_sync/ui/sync_frame.py`) for both bulk **Sync** and single-course **Sync course**, and forward `event.queued` to `CourseTree.add_file`.
- Extend `Preferences` (`src/idat_sync/ui/preferences.py`), `MainApp`, and `_JsApi` (`src/idat_sync/ui/app.py`) with strict-`bool` `download_recordings: bool = True` persistence in `preferences.json` (silently upgrading 3-key files and preserving the setting across logout).
- Add a localized (`en`/`es`), responsive top-bar **Recordings** / **Grabaciones** toggle button in the SolidJS UI (`frontend/` rebuilt into `src/idat_sync/ui/index.html`), disabled only while `is_syncing`.

## Non-Goals

- Per-course recording toggle overrides or per-file pre-sync selection checkboxes.
- Skipping SharePoint recording discovery or omitting `recordings_folder` creation when `download_recordings=False`.
- Allowing manual per-file **Download** clicks on a course while that course is actively inside `_bulk_sync_course_ids`.
- Changing **Refresh** (`fetch_course_contents`) or manual per-file **Download** (`download_item`) behavior for `RecordingContent`.
- Modifying `GLOSSARY.md` or adding new ADRs (changes align directly with ADR-0006 and ADR-0009).

## Capabilities

### New Capabilities

_(None)_

### Modified Capabilities

- `course-synchronization`: Support `download_recordings: bool = True` on `IDATSync.sync_course` and `sync_courses`, add `queued: bool = True` on `CourseFileDiscovered`, exclude unqueued discoveries from `CourseTree` sync progress and `Activity.queued`, and guard post-sync manual download completion in `CourseTree`.
- `ui-preferences`: Add `download_recordings: bool = True` to `Preferences` (`preferences.json` 4-key schema with strict `bool` validation and silent 3-key upgrade), expose it on `MainApp` and `_JsApi`, and render a localized responsive top-bar toggle in the SolidJS frontend.

## Impact

- **Python backend**: `src/idat_sync/application/events.py`, `src/idat_sync/application/sync_service.py`, `src/idat_sync/ui/preferences.py`, `src/idat_sync/ui/app.py`, `src/idat_sync/ui/course_tree.py`, `src/idat_sync/ui/sync_frame.py`.
- **Frontend**: `frontend/src/types.ts`, `frontend/src/bridge.ts`, `frontend/src/components/Icons.tsx`, `frontend/src/components/Sidebar.tsx`, `frontend/src/i18n/en.ts`, `frontend/src/i18n/es.ts`, and rebuilt `src/idat_sync/ui/index.html`.
- **Applicable standards** (`agent-os/standards/index.yml`): `global/layer-boundaries`, `frontend/i18n-messages`, `testing/composition-and-seams`.
