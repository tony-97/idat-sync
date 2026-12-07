# Spec Delta

## ADDED Requirements

### Requirement: Optional RecordingContent auto-download toggle in IDATSync
`IDATSync.sync_course` and `IDATSync.sync_courses` SHALL accept keyword-only `download_recordings: bool = True`, and `CourseFileDiscovered` SHALL define `queued: bool = True`. When `download_recordings=False`, sync SHALL create `recordings_folder`, discover `RecordingContent` (preserving `RemoteServiceError` reporting), cache pending recording tasks, and emit `CourseFileDiscovered(..., queued=False)` without enqueueing them. Verified at `IDATSync` and `application.events`.

#### Scenario: Discovering and caching RecordingContent without downloading when disabled
- **WHEN** `IDATSync.sync_course(course, course_dir, download_recordings=False)` or `IDATSync.sync_courses(root, [course], download_recordings=False)` runs on a `Course` with pending Moodle `Content`, a `SYNCED` `RecordingContent`, and a `NEW` `RecordingContent`
- **THEN** `file_system.ensure_dir(recordings_folder)` is called, Moodle `Content` emits `CourseFileDiscovered(..., queued=True)` and downloads normally, the `SYNCED` `RecordingContent` emits `CourseFileDiscovered(..., ContentSyncState.SYNCED, queued=False)`, the `NEW` `RecordingContent` emits `CourseFileDiscovered(..., ContentSyncState.NEW, queued=False)` and is cached in `IDATSync` (`has_cached_task(path) is True`) without invoking `RecordingDownloader.download`, `CourseDiscoveryCompleted.pending_count` includes all non-synced items discovered, and a subsequent `IDATSync.download_item(recording_path)` downloads the cached recording

#### Scenario: Preserving SharePoint recording discovery errors when download_recordings is False
- **WHEN** `IDATSync.sync_course(course, course_dir, download_recordings=False)` runs and `course_repository.get_recordings` raises a non-auth `RemoteServiceError`
- **THEN** Moodle content still downloads to completion and `CourseSyncCompleted(course, error)` reports the `RemoteServiceError`

#### Scenario: Emitting queued=False during fetch_course_contents refresh
- **WHEN** `IDATSync.fetch_course_contents(root_folder, course)` discovers `SYNCED`, `NEW`, or `OUTDATED` items
- **THEN** every emitted `CourseFileDiscovered` event has `queued == False` and `RecordingContent` items remain discovered and cached regardless of the preference

### Requirement: Unqueued recording progress, Activity exclusion, and post-sync manual downloads
`SyncFrame` SHALL snapshot `MainApp.download_recordings` (default `True`) for `do_sync()` and `sync_course()` and forward `event.queued` to `CourseTree.add_file(..., queued=True)`. `CourseTree` SHALL show `queued=False` files without counting them in `node.progress.total` or `Activity.queued`, and SHALL increment `node.progress.done` on `COMPLETED` only when `node.status in _ACTIVE_COURSE_STATUSES`. Verified at `CourseTree` and `SyncFrame`.

#### Scenario: Excluding skipped recordings from Activity queued list and sync progress denominator
- **WHEN** `SyncFrame.do_sync()` or `SyncFrame.sync_course(course_id)` runs with `MainApp.download_recordings == False` on a course with 1 `NEW` Moodle file, 1 `SYNCED` recording, and 2 `NEW` recordings
- **THEN** `IDATSync.sync_courses` receives `download_recordings=False`, `CourseTree` inserts the 2 `NEW` recordings as `RowStatus.NEW` (downloadable via `resolve_downloadable_file`), `activity_to_dict()["queued"]` excludes those 2 recordings while `activity_to_dict()["skipped"]` includes the `SYNCED` recording, sync progress reaches `100%` when the Moodle file completes, and the course finishes as `RowStatus.COMPLETED` (`"100%"`)

#### Scenario: Completing a post-sync manual recording download without corrupting course status
- **WHEN** a course finishes syncing (`RowStatus.COMPLETED`, `"100%"`) with 1 unqueued `NEW` `RecordingContent`, and the user then runs `SyncFrame.download_item(recording_file_id)`
- **THEN** the recording transitions through `RowStatus.DOWNLOADING` to `RowStatus.COMPLETED` (`100%`), appears in `activity_to_dict()` under `downloading` and then `finished`, and the course remains `RowStatus.COMPLETED` (`"100%"`) without reverting to `RowStatus.SYNCING` or exceeding `100%`

#### Scenario: Snapshotting download_recordings per sync run in SyncFrame
- **WHEN** `MainApp.download_recordings` is `False` at the start of `SyncFrame.do_sync()` (or `SyncFrame.sync_course(course_id)`) and `MainApp.set_download_recordings(True)` is called mid-sync, or `SyncFrame.app` is `None`
- **THEN** the active sync run uses the snapshotted `False` value (or defaults to `True` when `app is None`), while the next sync run uses `True`
