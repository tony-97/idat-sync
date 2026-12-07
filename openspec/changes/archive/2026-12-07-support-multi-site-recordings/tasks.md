# Tasks

## 1. SharepointClient search row limit

- [x] 1.1 Update `SharepointClient.search_for_recordings` (`src/idat_sync/infrastructure/sharepoint_client.py`) to query with `row_limit=50` and verify via `tests/test_sharepoint_adapter.py` that `search.query(course_name, row_limit=50)` is invoked.

## 2. SharepointApiAdapter multi-site and multi-folder recording discovery

- [x] 2.1 Match remote recording folders against `{"grabaciones", "recordings", self.recordings_folder_name.lower()}` using the URL-unquoted final path segment of `ParentLink` (stripping trailing slashes) with fallback to the URL-unquoted parent folder segment of `Path` (for `Forms/AllItems.aspx` rows), plus `PurePosixPath(decoded_path).parent.name.lower()` on library items, and make `_matches_course_name` case-insensitive (`re.IGNORECASE`), verified with failing-then-passing unit tests in `tests/test_sharepoint_adapter.py` (rejecting `OldRecordings`, matching `Recordings/` and `Forms/AllItems.aspx` + `Path`, and matching uppercase/lowercase course names).
- [x] 2.2 Replace single-site `__find_recordings_site` with multi-site `__find_recordings_sites` returning case-insensitively deduplicated unique `SiteName`s in discovery order, aggregate recordings across all matched sites, propagate `RemoteServiceError` and `CredentialsExpiredError` on any site failure, and emit `{site_url.rstrip('/')}/_layouts/15/stream.aspx?id={quote(file.server_relative_url, safe='')}` for non-`/personal/` paths while preserving `/:v:/r` on `sharepoint_personal_host` for `/personal/` paths; verify all cases at the `SharepointApiAdapter` seam in `tests/test_sharepoint_adapter.py`.

## 3. RecordingDownloader dual-host routing and bootstrap wiring

- [x] 3.1 Require `sharepoint_host: str` alongside `sharepoint_personal_host: str` on `RecordingDownloader` (`src/idat_sync/infrastructure/downloaders.py`) so `can_handle` checks exact parsed hostname in `{self.sharepoint_host, self.sharepoint_personal_host}` and path containing `"/:v:"` or ending with `"/stream.aspx"`, and wire `sharepoint_host=config.sharepoint_host` in `bootstrap.create_sync_service` (`src/idat_sync/bootstrap.py`); verify at the `RecordingDownloader` and `bootstrap.create_sync_service` seams in `tests/test_sync_pipeline.py` (including rejecting spoofed host prefixes and `fake_stream.aspx`).

## 4. Domain Course metadata and section-aware recording matching

- [x] 4.1 Add `section_code: str = ""` and `title` property to `Course` (`src/idat_sync/domain/course.py`) and extract `section_code` from trailing `-(\d+)$` of Moodle `shortname` in `MoodleAdapter.list_courses` (`src/idat_sync/infrastructure/moodle_adapter.py`), verified in `tests/test_moodle_adapter.py` and `tests/test_course_repository.py`.
- [x] 4.2 Update `RecordingGateway.fetch_recordings` (`src/idat_sync/application/ports.py`), `CourseRepository.get_recordings` (`src/idat_sync/application/course_repository.py`), and `IDATSync._consume_recordings` (`src/idat_sync/application/sync_service.py`) to pass `Course` instead of `course_name: str`, and update `SharepointApiAdapter.fetch_recordings` (`src/idat_sync/infrastructure/sharepoint_adapter.py`) to search by `course.name` and match `course.title`, optional `course.category` (in any order), and optional `course.section_code` against `SEC:?(\d+)` tags (while allowing untagged recordings), verified in `tests/test_course_repository.py`, `tests/test_sharepoint_adapter.py`, and `tests/test_sync_pipeline.py`.

## 5. Full verification

- [x] 5.1 Run the full test suite (`pytest`), typecheck, and lint across the repository and confirm all checks pass.

## Workflow follow-up

- Commit the implemented changes before running `/code-review`.
- Archive the change with `/openspec-archive-change` after review passes.
