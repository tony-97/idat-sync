# Design

## Context

See `proposal.md` for motivation. Under [ADR-0001](../../../docs/adr/0001-hexagonal-ports-and-adapters.md), SharePoint site/folder mechanics live exclusively in `infrastructure/` (`SharepointClient`, `SharepointApiAdapter`, `RecordingDownloader`) and are wired in `bootstrap.py`, while [ADR-0002](../../../docs/adr/0002-path-sanitization-compatibility.md) keeps local destination paths stable (`SyncConfig.recordings_folder_name = "Grabaciones"`). `GLOSSARY.md` remains unchanged.

## Goals / Non-Goals

**Goals:**
- Discover and aggregate class recordings across all unique matching SharePoint sites (`Grabaciones`, `Recordings`, or configured `recordings_folder_name`) into the course's single local `recordings_folder_name` directory.
- Generate `yt-dlp`-compatible `stream.aspx?id=...` URLs for non-`/personal/` SharePoint sites while preserving `/:v:/r` URLs on `sharepoint_personal_host` for `/personal/` OneDrive paths.
- Route both hosts and URL formats through `RecordingDownloader.can_handle`.
- Match recordings using structured `Course` metadata (`course.title`, `course.category`, and optional `course.section_code`) without parsing Moodle naming conventions inside SharePoint infrastructure, handling uppercase/mixed-case titles, reordered `[IV.01.2026-III]` group tags, cross-section `SEC` disambiguation, and 3-month recording volumes (`row_limit=50`).

**Non-Goals:**
- Adding a new `SyncConfig` field for remote folder names.
- Returning partial recordings when one matched site raises `RemoteServiceError`.
- Changing `Course.name` or local destination directory names (per [ADR-0002](../../../docs/adr/0002-path-sanitization-compatibility.md)), or changing `PathDisambiguator` (per [ADR-0006](../../../docs/adr/0006-streaming-sync-pipeline.md), it already handles any cross-site filename collisions in the same week).

## Decisions

1. **Remote folder matching set inside `SharepointApiAdapter`**
   - *Decision*: Match `{"grabaciones", "recordings", self.recordings_folder_name.lower()}` using the URL-unquoted final path segment of `urlparse(parent_link).path.rstrip("/")`—falling back to the URL-unquoted parent folder segment of `urlparse(cells.get("Path") or "").path` when `ParentLink` points to a library view such as `Forms/AllItems.aspx`—in `__find_recordings_sites`, and `PurePosixPath(decoded_path).parent.name.lower()` in `is_course_recording`.
   - *Alternative considered*: Adding `remote_recordings_folders` to `SyncConfig`. Rejected per YAGNI (`recordings_folder_name` stays local-first while still matching custom names like `"Videos"` remotely).

2. **All-sites aggregation with fail-fast error propagation**
   - *Decision*: Replace `__find_recordings_site -> str | None` with `__find_recordings_sites -> list[str]`, deduplicating case-insensitively on `site_name.rstrip("/").lower()` while preserving the first seen normalized URL in discovery order. `fetch_recordings` iterates over all matched sites; any `RemoteServiceError` or `CredentialsExpiredError` propagates immediately.
   - *Alternative considered*: Catching `RemoteServiceError` per site and returning partial recordings. Rejected because `IDATSync` would mark the course `Completed` despite missing recordings from the failed site.

3. **Domain-owned `Course.title` + `section_code`, typed `RecordingGateway`, and `row_limit=50`**
   - *Decision*: Keep `Course.name` untouched for local directory stability, add `section_code: str = ""` (populated by `MoodleAdapter.list_courses` from Moodle's trailing `-(\d+)$` `shortname` suffix) and a pure `@property def title(self) -> str` on `Course` (stripping a leading `self.category.strip()` followed by whitespace, case-insensitively), and pass `Course` across `RecordingGateway.fetch_recordings(course: Course)` and `CourseRepository.get_recordings(course: Course, ...)`. `SharepointApiAdapter.fetch_recordings(course)` queries `sp_client.search_for_recordings(course.name)` (keeping SharePoint KQL scoped to both title and category tokens) and matches rows and library paths via `_matches_course(course, text)`: `course.title` must match at non-alphanumeric boundaries (`re.IGNORECASE`, falling back to stripping SharePoint-illegal filename characters `[:"*<>?|\\]` when SharePoint omits punctuation such as `:` from filenames), `course.category.strip()` (when non-empty) must also match independently at non-alphanumeric boundaries (`re.IGNORECASE`), and when `course.section_code.strip()` is non-empty and `re.findall(r"(?<![0-9A-Za-zÀ-ÿ])SEC:?(\d+)", text, re.IGNORECASE)` finds one or more section tags, `course.section_code.strip()` must be among them (while recordings lacking any `SEC` tag remain accepted). Set `row_limit=50` in `SharepointClient.search_for_recordings`.
   - *Alternative considered*: Parsing Moodle's `IV.01.2026-III ` prefix inside `SharepointClient` or `SharepointApiAdapter` from a flattened `course_name: str`, or omitting `section_code`. Parsing Moodle naming inside SharePoint violates ACL boundaries (Primitive Obsession / Leaky Abstraction); omitting `section_code` leaks recordings from other sections sharing the same `IV.01.2026-III` category label (e.g., `SEC:679263` on shared `app_teams` OneDrive and `SEC:679964` on another campus site).

4. **Dual-format recording URL generation and `RecordingDownloader` host support**
   - *Decision*: In `_to_recording_content(file, site_url)`, keep `https://{self.sharepoint_personal_host}/:v:/r{quote(file.server_relative_url)}?csf=1&web=1` when `file.server_relative_url` starts with `/personal/` (case-insensitively); otherwise build `{site_url.rstrip('/')}/_layouts/15/stream.aspx?id={quote(file.server_relative_url, safe='')}` so slashes in the `id` query param are percent-encoded (`%2F`) to match SharePoint's `stream.aspx` format. Update `RecordingDownloader.__init__` to require `(cookies, sharepoint_host, sharepoint_personal_host, rate_limiter)` (matching `SharepointApiAdapter` and `SharepointBrowserAuth`, injected by `bootstrap.create_sync_service` from `config.sharepoint_host`), and update `RecordingDownloader.can_handle` to match exact `(urlparse(content.url).hostname or "").lower()` against `{self.sharepoint_host, self.sharepoint_personal_host}` and lowercased path containing `"/:v:"` or ending with `"/stream.aspx"`.
   - *Alternative considered*: Converting `/personal/` URLs to `stream.aspx` too, or making `sharepoint_host` optional (`= ""`) on `RecordingDownloader`. Keeping `/:v:/r` for `/personal/` minimizes churn on existing OneDrive behavior, while making `sharepoint_host` required stays consistent with other SharePoint adapters/auth and prevents forgetting to wire the site host.

## Risks / Trade-offs

- **Broad course names in SharePoint search (`row_limit=50`)** -> Existing `_matches_course_name` word-boundary check plus exact `ParentLink` final-segment check filters out unrelated search hits in memory with negligible cost.
- **Channel folder nesting deeper than `Recordings/<file>.mp4`** -> Existing `PurePosixPath(decoded_path).parent.name` matches files directly inside `Recordings` (as in Teams channel `General/Recordings/<file>.mp4`). If future courses nest recordings in subfolders under `Recordings`, that filter can be relaxed later.
