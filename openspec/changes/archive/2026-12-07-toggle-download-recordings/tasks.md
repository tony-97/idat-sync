# Tasks

## 1. Sync Pipeline Toggle

- [x] 1.1 Write failing tests at the `IDATSync` and `application.events` seams (`tests/test_sync_pipeline.py`) covering `download_recordings=False` on `sync_course`/`sync_courses` (creating `recordings_folder`, emitting `CourseFileDiscovered(..., queued=False)` for `SYNCED` and `NEW`/`OUTDATED` `RecordingContent`, caching recording tasks without downloading, preserving `RemoteServiceError` on `CourseSyncCompleted`, running `download_item` afterward on a skipped recording, and emitting `queued=False` in `fetch_course_contents`), then implement `CourseFileDiscovered.queued: bool = True` in `src/idat_sync/application/events.py` and `download_recordings: bool = True` in `src/idat_sync/application/sync_service.py`; verify with `python -m unittest tests.test_sync_pipeline`.

## 2. UI Preferences and App Bridge

- [x] 2.1 Write failing tests at the `load_preferences`/`save_preferences` seam (`tests/test_i18n_ui.py`) covering `Preferences.download_recordings: bool = True`, strict `isinstance(..., bool)` rejection of `0`/`1`/`"true"`, silent upgrade of legacy 3-key files, and 4-key serialization (updating existing 3-key assertions), then implement the field and validation in `src/idat_sync/ui/preferences.py`; verify with `python -m unittest tests.test_i18n_ui`.
- [x] 2.2 Write failing tests at the `MainApp` and `_JsApi` seams (`tests/test_i18n_ui.py`) covering `MainApp.download_recordings`, `get_state()["download_recordings"]`, `set_download_recordings` (strict `bool` guard, persistence across restarts, write `OSError` resilience, and `_JsApi.set_download_recordings` loop dispatch), then implement them in `src/idat_sync/ui/app.py`; verify with `python -m unittest tests.test_i18n_ui`.

## 3. CourseTree and SyncFrame Coordination

- [x] 3.1 Write failing tests at the `CourseTree` seam (`tests/test_i18n_ui.py`) covering `add_file(..., queued=False)` excluding unqueued `New`/`Outdated` rows from `node.progress.total` and `activity_to_dict()["queued"]` (while keeping `SYNCED` in `skipped` and `resolve_downloadable_file` working) and completing a post-sync manual download without inflating `node.progress` or reverting `RowStatus.COMPLETED` to `RowStatus.SYNCING`, then implement the changes in `src/idat_sync/ui/course_tree.py`; verify with `python -m unittest tests.test_i18n_ui`.
- [x] 3.2 Write failing tests at the `SyncFrame` seam (`tests/test_i18n_ui.py`) covering snapshotting `MainApp.download_recordings` (defaulting to `True` when `app is None`) for both `do_sync()` and `sync_course()`, forwarding `event.queued` to `CourseTree.add_file`, post-sync `download_item` on a skipped recording, and logout retention of `download_recordings`, then implement the wiring in `src/idat_sync/ui/sync_frame.py`; verify with `python -m unittest tests.test_i18n_ui`.

## 4. SolidJS Top-Bar Toggle

- [x] 4.1 Update `frontend/src/types.ts`, `frontend/src/bridge.ts` (`download_recordings: true` default), `frontend/src/components/Icons.tsx` (`video` icon), `frontend/src/i18n/en.ts` and `frontend/src/i18n/es.ts` (`Recordings` / `Grabaciones` + tooltip), and `frontend/src/components/Sidebar.tsx` (responsive top-bar toggle button with `active`, `aria-pressed`, `max-sm:hidden` label, disabled only while `is_syncing`), rebuild `src/idat_sync/ui/index.html`, and verify with `npm run typecheck`, `npm run build` in `frontend/`, and `python -m unittest tests.test_i18n_ui`.

## 5. Final Verification

- [x] 5.1 Run the full test suite, typecheck, and lint (`python -m unittest`, `mypy src`, `ruff check .`, `pylint src tests`, and `npm run typecheck` + `npm run build` in `frontend/`) and verify all pass cleanly.
