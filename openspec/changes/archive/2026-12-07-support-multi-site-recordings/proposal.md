# Proposal

## Why

Teams and SharePoint now split course class recordings across different sites and folder names (`Grabaciones` on personal OneDrive sites and `Recordings` on Teams channel SharePoint sites), often with uppercase course titles, reordered group tokens (`<TITLE> [IV.01.2026-III]` instead of Moodle's `IV.01.2026-III <TITLE>`), section tags (`[SEC:679865|...]`), and 3-month retention. Because `SharepointApiAdapter` stops at the first site matching `recordings_folder_name` (`"Grabaciones"`), receives only a flattened `course_name: str`, matches course names case-sensitively as a single contiguous string, and constructs `/:v:/r` URLs pointing exclusively to `sharepoint_personal_host`, recordings stored in `Recordings` folders on `sharepoint_host` sites are missed, cross-section recordings sharing a group label can leak in, or non-personal recordings are un-downloadable.

## What Changes

- Add `section_code: str = ""` and a read-only `title` property (stripping a leading `category` prefix when followed by whitespace, without changing `Course.name`) to `Course` in `domain/course.py`, and populate `section_code` in `MoodleAdapter.list_courses` from Moodle's trailing `-(\d+)$` `shortname` suffix.
- Pass `Course` (instead of a flattened `course_name: str`) through `RecordingGateway.fetch_recordings`, `CourseRepository.get_recordings`, and `IDATSync._consume_recordings` so SharePoint infrastructure never parses Moodle naming conventions.
- Match remote SharePoint recording folders case-insensitively against `{"grabaciones", "recordings", recordings_folder_name.lower()}` using the exact URL-unquoted final path segment of `ParentLink` (and `PurePosixPath(decoded_path).parent.name`).
- Update `SharepointApiAdapter` to search with `course.name`, collect **all** unique matching `SiteName`s from search results (preserving order), aggregate `RecordingContent` items across every matched site, and propagate `RemoteServiceError` and `CredentialsExpiredError` if any matched site fails.
- Match `course.title` and (when non-empty) `course.category` independently at non-alphanumeric word boundaries (`re.IGNORECASE`) in `SharepointApiAdapter`, and when `course.section_code` is non-empty and a recording title/path contains `SEC:?(\d+)` tags, require `course.section_code` to match while still allowing older recordings without `SEC` tags.
- Construct `<site_url>/_layouts/15/stream.aspx?id=<quote(server_relative_url)>` for non-`/personal/` recording paths while preserving `https://{sharepoint_personal_host}/:v:/r{quote(server_relative_url)}?csf=1&web=1` for `/personal/` paths.
- Extend `RecordingDownloader` and `bootstrap.create_sync_service` so `RecordingDownloader` accepts `sharepoint_host` alongside `sharepoint_personal_host` and `can_handle` matches both `/:v:` and `stream.aspx` URLs on either configured host.
- Increase `SharepointClient.search_for_recordings` `row_limit` from `15` to `50` so 3-month recording retention across multiple sites does not truncate search results.

### Non-Goals

- Adding a new `SyncConfig` field or UI setting for remote recording folder names (`SyncConfig.recordings_folder_name` remains `"Grabaciones"` for the single local target folder).
- Changing `Course.name` or local course directory names on disk (per ADR-0002).
- Modifying `GLOSSARY.md` or introducing SharePoint site/folder concepts into `domain/` or `application/`.
- Swallowing per-site `RemoteServiceError` failures to return partial recordings.

## Capabilities

### New Capabilities

<!-- None -->

### Modified Capabilities

- `course-synchronization`: Multi-site and multi-folder (`Grabaciones` / `Recordings`) recording discovery, case-insensitive course matching, `row_limit=50` search, `stream.aspx` URL generation for non-`/personal/` sites, and dual-host `RecordingDownloader.can_handle` routing.

## Impact

- **Applicable `agent-os` standards**: `backend/client-adapter-acl`, `backend/content-strategy-dispatch`, `global/layer-boundaries`, `testing/composition-and-seams`.
- **Code touched**: `src/idat_sync/domain/course.py`, `src/idat_sync/application/ports.py`, `src/idat_sync/application/course_repository.py`, `src/idat_sync/application/sync_service.py`, `src/idat_sync/infrastructure/moodle_adapter.py`, `src/idat_sync/infrastructure/sharepoint_client.py`, `src/idat_sync/infrastructure/sharepoint_adapter.py`, `src/idat_sync/infrastructure/downloaders.py`, `src/idat_sync/bootstrap.py`.
- **Tests touched**: `tests/test_course_repository.py`, `tests/test_moodle_adapter.py`, `tests/test_sharepoint_adapter.py`, `tests/test_sync_pipeline.py`.
