# course-synchronization Specification

## Purpose

Synchronizes remote `Course` structures, inline HTML artifacts, external URLs, and class recordings into a local directory tree through inward-pointing hexagonal ports and adapters.

## Requirements

### Requirement: Strict inward package dependency boundary
The `src/idat_sync/domain/` and `src/idat_sync/application/` packages SHALL have zero imports from `idat_sync.config`, `idat_sync.infrastructure`, `idat_sync.ui`, `idat_sync.colab`, `requests`, `httpx`, `office365`, `yt_dlp`, `playwright`, `tkinter`, `async_tkinter_loop`, `webview`, or `jnius`. No module under `src/idat_sync/` SHALL import `requests`, `playwright`, `tkinter`, or `async_tkinter_loop`, or call `print(...)`; `src/idat_sync/bootstrap.py` MUST NOT import `idat_sync.ui` or `idat_sync.colab`; `src/idat_sync/ui/` MUST NOT import `idat_sync.infrastructure`, `idat_sync.bootstrap`, or `idat_sync.colab`; `src/idat_sync/colab/` MUST NOT import `idat_sync.infrastructure`, `idat_sync.bootstrap`, or `idat_sync.ui`; `webview` imports SHALL stay confined to `{"ui/app.py", "ui/platform.py", "infrastructure/sharepoint_auth.py"}`; `task_orchestrator.py` SHALL avoid `events` and `threading`; `application`, `domain`, `infrastructure`, and `colab` `__init__.py` files SHALL be docstring-only; removed legacy files MUST NOT exist; and `safe_filename`/`WINDOWS_RESERVED` SHALL reside in `domain/path_utils.py`. Verified at the AST architecture boundary (`tests/test_architecture.py`) and `domain.path_utils` seams.

#### Scenario: Inspecting domain and application imports
- **WHEN** all Python modules under `src/idat_sync/domain/` and `src/idat_sync/application/` are parsed for import statements
- **THEN** none of them import `idat_sync.config`, `idat_sync.infrastructure`, `idat_sync.ui`, `idat_sync.colab`, `requests`, `httpx`, `office365`, `yt_dlp`, `playwright`, `tkinter`, `async_tkinter_loop`, `webview`, or `jnius`, and `src/idat_sync/application/task_orchestrator.py` does not import `idat_sync.application.events` or `threading`

#### Scenario: Keeping layer package __init__.py files free of eager re-exports
- **WHEN** `src/idat_sync/application/__init__.py`, `src/idat_sync/domain/__init__.py`, `src/idat_sync/infrastructure/__init__.py`, and `src/idat_sync/colab/__init__.py` are parsed via AST
- **THEN** each contains only a module docstring and zero import statements (`ast.Import` or `ast.ImportFrom`)

#### Scenario: Sanitizing course filenames without importing infrastructure
- **WHEN** `safe_filename(s, replacement=" ", max_len=100)` in `src/idat_sync/domain/path_utils.py` is called with accents, forbidden characters, or Windows reserved names (`WINDOWS_RESERVED`)
- **THEN** it returns the normalized, safe ASCII filename of at most `max_len` characters

#### Scenario: Enforcing ui and playwright isolation and legacy auth/utils removal
- **WHEN** all Python modules under `src/idat_sync/` are parsed via AST for imports and calls and removed legacy paths are checked
- **THEN** `src/idat_sync/utils.py`, `src/idat_sync/infrastructure/auth.py`, `src/idat_sync/ui/dialogs.py`, `src/idat_sync/ui/icons.py`, and `src/idat_sync/ui/mfa_dialog.py` do not exist, no module imports `idat_sync.utils`, `idat_sync.infrastructure.auth`, `requests`, `playwright`, `tkinter`, or `async_tkinter_loop`, no module under `src/idat_sync/ui/` imports `idat_sync.infrastructure`, and zero modules under `src/idat_sync/` contain a `print(...)` call

#### Scenario: Enforcing peer driving adapter isolation and strict Composition Root
- **WHEN** `src/idat_sync/bootstrap.py`, `src/idat_sync/ui/`, and `src/idat_sync/colab/` are parsed via AST for imports
- **THEN** `bootstrap.py` imports neither `idat_sync.ui` nor `idat_sync.colab`, `ui/` imports neither `idat_sync.bootstrap` nor `idat_sync.colab`, `colab/` imports none of `idat_sync.infrastructure`, `idat_sync.bootstrap`, or `idat_sync.ui`, and `webview` imports remain confined to `ui/app.py`, `ui/platform.py`, and `infrastructure/sharepoint_auth.py`

### Requirement: Moodle adapter translates vendor curriculum into domain models
`ModuleContent` in `src/idat_sync/domain/course.py` SHALL define `filepath: str = "/"` alongside `filename`, `fileurl`, and `timemodified`. `MoodleAdapter.list_courses` SHALL populate `Course.section_code` from the trailing `-(\d+)$` numeric suffix of Moodle's `shortname` (or `""` when missing or non-matching) alongside `id`, `name`, and `category`. `MoodleAdapter` SHALL map Moodle sections and modules in `get_course_sections(course_id: int) -> list[CourseSection]` into `CourseSection` and `CourseModule` with `inline_contents: list[StringContent]`, `contents: list[ModuleContent]`, and `is_assignment: bool = True` for `modname == "assign"` modules (leaving `inline_contents=[]`, `contents=[]`, and `assignment=None`), and SHALL map `mod_assign_get_assignments` payloads in `get_assignments() -> Assignments` into `Assignment` items carrying `<assign_name>-[<assign_id>]-intro.html` `StringContent` in `inline_contents` and `introattachments` in `contents`, populating `ModuleContent.filepath` from `raw_content.get("filepath") or "/"` for both module `contents` and assignment `introattachments` while sanitizing generated `.html` filenames and resolved `MoodleContent` filenames with `safe_path_segment`. For non-`Bibliografía` sections, `MoodleAdapter` SHALL consolidate all `modname == "label"` modules with non-empty `description` into a single section-level `StringContent` named `info.html` rather than per-label `CourseModule` items; for sections whose normalized name is `"bibliografia"`, `MoodleAdapter` SHALL collect all non-empty `label` descriptions and `url` entries (`name` and `fileurl`) in module order into a single section-level `StringContent` named `bibliografia.html` without emitting `info.html` or `ModuleContent` items for those URLs. `domain/course.py` MUST NOT define `CourseSection.summary`, `CourseModule.modname`, `CourseModule.description`, or `Assignment.cmid`. Verified at the `MoodleAdapter` public seam.

#### Scenario: Extracting Course.section_code from Moodle shortname in list_courses
- **WHEN** `await MoodleAdapter.list_courses()` maps raw courses with `shortname="0281.5680.13802.12SEM-679865"` and `shortname="ALGO101"` (or missing `shortname`)
- **THEN** the first `Course` has `section_code == "679865"` and the second has `section_code == ""`

#### Scenario: Generating section summary inline content
- **WHEN** `MoodleAdapter` converts a raw section with `id`, `name`, and `summary` (and no non-empty labels or `Bibliografía` entries)
- **THEN** the resulting `CourseSection` has `inline_contents` set to `[StringContent(Path(safe_path_segment(f"{section_name}-[{section_id}]-resumen.html")), 0, [summary])]` (and when labels or `Bibliografía` entries are also present, `resumen.html` precedes `info.html` or `bibliografia.html`)

#### Scenario: Mapping label modules with non-empty and empty descriptions
- **WHEN** `MoodleAdapter` converts a non-`Bibliografía` section containing `modname == "label"` modules (with non-empty or empty `description`)
- **THEN** all non-empty `label` `description` strings are appended in module order into a single `StringContent(Path("info.html"), 0, ...)` on `CourseSection.inline_contents`, empty-description labels are ignored, no per-label `<module_name>.html` `CourseModule` items are emitted, and no `info.html` is emitted when a section has no non-empty `label` descriptions

#### Scenario: Dumping Bibliografía labels and URLs into bibliografia.html
- **WHEN** `MoodleAdapter` converts a section whose trimmed, lowercase, accent-stripped name equals `"bibliografia"` containing `modname == "label"` modules and `modname == "url"` modules (each with `name` and `contents[0]["fileurl"]`)
- **THEN** non-empty `label` `description` HTML and HTML-escaped `url` entries (`name` + `fileurl`) are collected in module order into a single `StringContent(Path("bibliografia.html"), 0, ...)` on `CourseSection.inline_contents`, no `info.html` is emitted, no `ModuleContent` items are emitted for those `url` modules (so `UrlContentStrategy` is never invoked for them), and any non-`label`/non-`url` modules in the section still map into `CourseSection.modules`

#### Scenario: Merging assignment intro and attachments by cmid
- **WHEN** `await MoodleAdapter.get_course_sections(course_id)` maps a raw module with `modname == "assign"` and `await MoodleAdapter.get_assignments()` maps raw `mod_assign_get_assignments` payloads (keyed by `cmid`)
- **THEN** `get_course_sections` returns a `CourseModule` with `is_assignment == True`, `assignment is None`, `inline_contents == []`, and `contents == []` without calling `fetch_assignments()`, and `get_assignments()` returns an `Assignments` collection containing each `Assignment(id=assign_id, module_id=cmid, course_id=cid, name=assign_name, inline_contents=[StringContent(Path(safe_suffixed_segment(assign_name, f"-[{assign_id}]-intro.html")), timemodified, [assign_intro])], contents=[...])` ready for `Course.apply_assignments`

#### Scenario: Preserving ModuleContent filepath from Moodle payloads
- **WHEN** `MoodleAdapter` maps a module `contents` item or `assign` `introattachments` item with `filepath: "/Parte 1/"` alongside an item omitting `filepath` or setting `filepath: ""`
- **THEN** the first `ModuleContent` has `filepath == "/Parte 1/"` and the second defaults to `filepath == "/"`

#### Scenario: Sanitizing unsafe resource and inline filenames while preserving accents
- **WHEN** `MoodleAdapter.list_url_content` or assignment mapping receives resource `"Guía: Tema 1/2?.pdf"`, `"CON.txt"`, or assignment `"Aviso: CON/1"`
- **THEN** the resulting `MoodleContent.path` values are `Path("Guía Tema 1 2.pdf")` and `Path("_CON.txt")`, and the assignment `StringContent.path` is sanitized with `safe_suffixed_segment` while preserving the `-[<assign_id>]-intro.html` suffix

### Requirement: SharePoint adapter projects recordings into weekly domain content
`SharepointApiAdapter` in `src/idat_sync/infrastructure/sharepoint_adapter.py` SHALL accept `(client: SharepointClient, semester_start: date, sharepoint_host: str, sharepoint_personal_host: str, recordings_folder_name: str, week_folder_prefix: str, timezone: str)` without `request_delay` or defaults, validating `timezone` via `zoneinfo.ZoneInfo` on construction, MUST NOT store `request_delay`, `properties_to_retrieve`, `client`, or `search_client`, MUST NOT define `_SharepointApiAdapter__get_name` or `_SharepointApiAdapter__get_last_modified` aliases, and MUST NOT import `time` or `ClientContext`. `can_handle(url)` SHALL match `{self.sharepoint_host, self.sharepoint_personal_host}` and treat `office365`'s `datetime.min` default on `time_last_modified` and `time_created` identically to missing timestamps (`fallback_last_modified` in `get_last_modified` and skipping in `fetch_recordings`). `async def fetch_recordings(self, course: Course) -> list[RecordingContent]` SHALL await `sp_client.search_for_recordings(course.name)`, match remote recording folders case-insensitively against `{"grabaciones", "recordings", self.recordings_folder_name.lower()}` using the URL-unquoted final path segment of `ParentLink` (stripping trailing slashes) or—as fallback when `ParentLink` does not match (for example `.../Forms/AllItems.aspx`)—the URL-unquoted parent folder segment of `Path`, and `PurePosixPath(decoded_path).parent.name.lower()` when filtering library items, collect **all** unique non-empty `SiteName` values preserving discovery order (deduplicating case-insensitively on `site_name.rstrip("/").lower()`), await `sp_client.fetch_document_library_items(site_url)` for every matched site (propagating `RemoteServiceError` and `CredentialsExpiredError` if any matched site fails rather than returning partial results), match `course` against `Title` and `urllib.parse.unquote(file.server_relative_url)` by requiring `course.title` and (when `course.category.strip()` is non-empty) `course.category.strip()` to each match case-insensitively (`re.IGNORECASE`) at non-alphanumeric boundaries (`re.search(rf"(?<![0-9A-Za-zÀ-ÿ]){re.escape(token)}(?![0-9A-Za-zÀ-ÿ])", text, re.IGNORECASE)`) in any order (falling back to matching the token with SharePoint-stripped filename characters `[:"*<>?|\\]` removed and whitespace collapsed when the exact token does not match, e.g. `EFSRT 2: PROYECTO` vs `EFSRT 2 PROYECTO`), and when `course.section_code.strip()` is non-empty and `re.findall(r"(?<![0-9A-Za-zÀ-ÿ])SEC:?(\d+)", text, re.IGNORECASE)` finds any section tags, requiring `course.section_code.strip()` to appear among them (while allowing recordings with no `SEC` tag), construct `https://{self.sharepoint_personal_host}/:v:/r{quote(file.server_relative_url)}?csf=1&web=1` when `file.server_relative_url` starts with `/personal/` (case-insensitively) and `{site_url.rstrip('/')}/_layouts/15/stream.aspx?id={quote(file.server_relative_url, safe='')}` for non-`/personal/` paths, and convert timezone-aware `file.time_created` timestamps to the configured `ZoneInfo` before taking `.date()` (while leaving naive `datetime` values unchanged). Verified at the `SharepointApiAdapter` (`src/idat_sync/infrastructure/sharepoint_adapter.py`) seam.

#### Scenario: Computing weekly folder and SharePoint stream URL per recording
- **WHEN** `await SharepointApiAdapter.fetch_recordings(course_name)` finds recording files across a personal OneDrive `"Grabaciones"` site (`https://idat628-my.sharepoint.com/personal/u` with `/personal/u/Documents/Algorithms/Grabaciones/rec1.mp4`) and a Teams SharePoint `"Recordings"` site (`https://idat628.sharepoint.com/sites/Alg` with `ParentLink` `https://idat628.sharepoint.com/sites/Alg/Documentos%20compartidos/General/Recordings/` and `/sites/Alg/Documentos compartidos/General/Recordings/rec2.mp4`), including duplicate search rows for the same site differing only by trailing slash or casing
- **THEN** it deduplicates matched sites case-insensitively preserving order, awaits `sp_client.fetch_document_library_items(site_url)` once per unique site, returns `RecordingContent(Path(safe_path_segment(f"{self.week_folder_prefix} {week}")) / safe_path_segment(name), last_mod, f"https://{self.sharepoint_personal_host}/:v:/r{quote(file.server_relative_url)}?csf=1&web=1")` for `/personal/` recordings inside `{"grabaciones", "recordings", self.recordings_folder_name.lower()}`, and returns `RecordingContent(..., f"https://idat628.sharepoint.com/sites/Alg/_layouts/15/stream.aspx?id={quote(file.server_relative_url, safe='')}")` for non-`/personal/` recordings

#### Scenario: Propagating RemoteServiceError when a subsequent recording site fails
- **WHEN** `await SharepointApiAdapter.fetch_recordings(course_name)` matches two unique sites and `fetch_document_library_items` succeeds on the first site but raises `RemoteServiceError` (or `CredentialsExpiredError`) on the second site
- **THEN** `fetch_recordings` propagates the exception without swallowing it or returning partial results from the first site

#### Scenario: Rejecting partial ParentLink suffix matches, matching trailing-slash ParentLink URLs, and falling back to Path parent folder
- **WHEN** SharePoint search returns a row with `ParentLink="https://idat628.sharepoint.com/sites/Course/OldRecordings"`, a row with `ParentLink="https://idat628.sharepoint.com/sites/Course/Recordings/"`, and a Teams library row with `ParentLink="https://idat628.sharepoint.com/sites/TeamsCourse/Documentos%20compartidos/Forms/AllItems.aspx"` and `Path="https://idat628.sharepoint.com/sites/TeamsCourse/Documentos%20compartidos/General/Recordings/session.mp4"`
- **THEN** `"OldRecordings"` is rejected while both `"Recordings/"` and the `Forms/AllItems.aspx` row (via `Path`'s `"Recordings"` parent folder segment) match

#### Scenario: Converting UTC-aware recording timestamps to configured timezone before computing week
- **WHEN** `SharepointApiAdapter(..., semester_start=date(2025, 9, 22), timezone="America/Lima")` processes a recording whose `time_created` is `datetime(2025, 9, 29, 3, 0, tzinfo=timezone.utc)` (`2025-09-28 22:00` in `America/Lima`) alongside a naive `datetime(2025, 9, 29, 14, 30)`
- **THEN** the UTC-aware Sunday evening recording resolves to `Semana 1` (`date(2025, 9, 28)`) while the naive recording resolves to `Semana 2` (`date(2025, 9, 29)`)

#### Scenario: Guarding datetime.min defaults on real office365 File and Folder entities
- **WHEN** `SharepointApiAdapter` reads a real `office365` `File` or `Folder` lacking `TimeLastModified` or `TimeCreated` (so the SDK property returns `datetime.min`)
- **THEN** `get_last_modified` returns `fallback_last_modified` (`0`) without calling `datetime.min.timestamp()` (`OSError` on Windows), and `fetch_recordings` skips the item rather than generating a negative week folder such as `Semana -105748`

#### Scenario: Matching reordered category tokens and filtering section codes without rejecting untagged legacy recordings
- **WHEN** `await SharepointApiAdapter.fetch_recordings(Course(id=46821, name="IV.01.2026-III DESARROLLO DE LOS COMPONENTES DEL NEGOCIO", category="IV.01.2026-III", section_code="679865"))` evaluates rows and files across a Teams site (`DESARROLLO DE LOS COMPONENTES DEL NEGOCIO [IV.01.2026-III] [SEC:679865|...]`), an untagged OneDrive recording (`IV.01.2026-III DESARROLLO DE LOS COMPONENTES DEL NEGOCIO [...].mp4`), a shared OneDrive file from another section (`... [IV.01.2026-III] [SEC679263COD...].mp4`), and a different group site (`... [IV.02.2026-III] [SEC:679866|...]`)
- **THEN** `search_for_recordings` is called with `course.name`, both the `SEC:679865` Teams recording and the untagged OneDrive recording match and are returned, while both the `SEC679263` cross-section recording and the `IV.02.2026-III` recording are rejected

#### Scenario: Preventing prefix course collisions when matching recordings
- **WHEN** `await SharepointApiAdapter.fetch_recordings(Course(id=1, name="Matemática I"))` evaluates SharePoint search rows or library items for `"Matemática II"` vs URL-encoded `"/personal/user/Documents/matem%C3%A1tica%20i/Grabaciones/video.mp4"` (or `"MATEMÁTICA I"` in `Title` and filename)
- **THEN** rows and files belonging to `"Matemática II"` are rejected while case-variant `"matemática i"` / `"MATEMÁTICA I"` recordings match and are returned, and `hasattr(SharepointApiAdapter, "_SharepointApiAdapter__get_name")` and `hasattr(SharepointApiAdapter, "_SharepointApiAdapter__get_last_modified")` are both `False`

#### Scenario: Skipping recordings missing creation timestamp without shifting subsequent weeks
- **WHEN** `await SharepointApiAdapter.fetch_recordings(course_name)` encounters a recording file with `time_created = None` or `server_relative_url = None` before a valid recording file
- **THEN** the incomplete file is excluded and the subsequent file's `week` is still computed from its own `time_created.date()`

#### Scenario: Customizing SharePoint hosts, recordings folder name, and week prefix
- **WHEN** `SharepointApiAdapter` is initialized with custom `sharepoint_host`, `sharepoint_personal_host`, `recordings_folder_name="Videos"`, `week_folder_prefix="Week"`, and `timezone="America/Lima"`
- **THEN** `can_handle` matches `(urlparse(url).hostname or "").lower() in {self.sharepoint_host, self.sharepoint_personal_host}` (and rejects other hosts), and `await fetch_recordings` matches parent folders named `"videos"` (as well as `"grabaciones"` and `"recordings"`) and returns `RecordingContent` paths under `Path(f"Week {week}")` with stream URLs on `sharepoint_personal_host` for `/personal/` paths

#### Scenario: Sanitizing unsafe SharePoint folder and file names without losing accents
- **WHEN** `SharepointApiAdapter` maps a recording, file, or subfolder named `"Sesión: 01/Parte?.mp4"` or `"CON"`
- **THEN** emitted `SharepointContent` and `RecordingContent` path segments become `"Sesión 01 Parte.mp4"` and `"_CON"`

### Requirement: CourseRepository orchestrates gateways and URL strategies
`CourseRepository` in `src/idat_sync/application/course_repository.py` SHALL accept `(course_gateway: CourseGateway, recording_gateway: RecordingGateway, url_strategies: Sequence[UrlContentStrategy])` and expose `async def list_courses(self) -> list[Course]`, `async def get_course_sections(self, course_id: int) -> list[CourseSection]`, `async def get_assignments(self) -> Assignments`, `async def list_url_content(self, content: ModuleContent) -> list[Content]`, `async def stream_course_content(self, course: Course, course_dir: Path | str = "") -> AsyncIterator[Content]`, `async def stream_course_assignments(self, course: Course, course_dir: Path | str = "") -> AsyncIterator[Content]`, and `async def get_recordings(self, course: Course, recordings_folder: str | Path = "") -> list[RecordingContent]`, and MUST NOT define `populate_course_sections` or `invalidate_cache`. `CourseRepository.list_url_content(content)` SHALL preserve non-root `ModuleContent.filepath` subfolders without modifying the `UrlContentStrategy.list_url_content(url, filename, last_modified)` signature by splitting `content.filepath` on `"/"`, raising `ValueError` on any `".."` traversal segment, ignoring empty and `"."` segments, sanitizing each remaining subfolder segment via `safe_path_segment`, and applying those relative subfolders via `Content.in_folder(...)`. When `await strategy.list_url_content(...)` raises `CredentialsExpiredError`, `list_url_content` SHALL propagate `CredentialsExpiredError` immediately; when `await strategy.list_url_content(...)` raises `RemoteServiceError`, `list_url_content` SHALL log a warning and return `[]` so remaining items in the course continue resolving. `stream_course_content(course, course_dir)` and `stream_course_assignments(course, course_dir)` SHALL be strictly disjoint: `stream_course_content` SHALL stream section `inline_contents` and non-assignment (`not module.is_assignment`) modules only, whereas `stream_course_assignments` SHALL stream assignment (`module.is_assignment`) modules only (never re-emitting section `inline_contents`). Both methods SHALL share the same planning and resolution rules: skip sections and modules with empty `name`, wrap section `inline_contents` in `safe_path_segment(section.name)` and `course_dir`, wrap module `inline_contents` and resolved `contents` in `<bounded_name>-[<module.id>]` (`<= 100` characters total, truncating the sanitized `module.name` prefix first so `-[<module.id>]` is never truncated), `safe_path_segment(section.name)`, and `course_dir`, build the pure inline and per-module resolution plan before spawning any tasks (so an unsafe inline path raises before any task is created), yield all `inline_contents` in section/module order first, spawn one concurrent `asyncio.Task` per named `CourseModule` with non-empty `contents` (resolving each module's `module.contents` sequentially in Moodle list order), iterate module completions via Python 3.12-compatible `for coro in asyncio.as_completed(tasks):`, and cancel and await all unfinished module tasks in `finally` on early consumer exit, cancellation, or `CredentialsExpiredError` with zero leaked tasks. Verified at the `CourseRepository` (`src/idat_sync/application/course_repository.py`) public seam.

#### Scenario: Composing course content hierarchy and ordering
- **WHEN** `CourseRepository.stream_course_content(course, course_dir)` iterates a `Course` with named sections, non-assignment modules (including unsafe characters such as `:` or `/` in `section.name` or `module.name`, a slow SharePoint module alongside a fast Moodle module, and `CourseModule(id=201, name="Carpeta", ...)` containing `"guia.pdf"` with `filepath="/Parte 1/"` and `filepath="/Parte 2/"` and root items with `filepath="/"`), and a populated `is_assignment=True` module
- **THEN** `stream_course_content` yields all section and non-assignment module `inline_contents` first in section/module order, yields the fast module's resolved `Content` items before the slow module finishes, skips the `is_assignment=True` module completely, preserves the original `module.contents` order within each module while invoking `strategy.list_url_content(url, filename, timemodified)` with the unchanged 3-argument signature, and composes paths via subfolder `.in_folder(...)`, `.in_folder("<safe_bounded_module_name>-[<module.id>]")`, `.in_folder(safe_path_segment(section.name))`, and `.in_folder(course_dir)`

#### Scenario: Streaming populated assignment modules disjointly via stream_course_assignments
- **WHEN** `CourseRepository.stream_course_assignments(course, course_dir)` iterates a `Course` containing section `inline_contents`, non-assignment modules, and populated `is_assignment=True` modules
- **THEN** it skips section `inline_contents` and non-assignment modules, yields assignment `inline_contents` and concurrently resolved assignment `contents` wrapped in `course_dir / safe_path_segment(section.name) / safe_suffixed_segment(module.name, f"-[{module.id}]")`, and preserves `ModuleContent.filepath` subfolders

#### Scenario: Cancelling unfinished module tasks on early exit or CredentialsExpiredError
- **WHEN** a caller breaks out of `async for item in repo.stream_course_content(course, course_dir):` (or `stream_course_assignments`) early, cancels the consuming task, encounters an unsafe inline path while planning, or a module task raises `CredentialsExpiredError`
- **THEN** all unfinished module resolution tasks are cancelled and awaited in `finally` (and zero tasks are spawned on a planning `ValueError`) with zero leaked pending tasks, subsequent `module.contents` in the failing module do not run, and `CredentialsExpiredError` propagates immediately

#### Scenario: Preserving module ID suffix when module name exceeds segment budget
- **WHEN** `CourseRepository.stream_course_content(course, course_dir)` processes two distinct `CourseModule` items (`id=1001`, `id=1002`) whose names exceed 100 characters and share an identical 95-character prefix
- **THEN** each module directory segment is truncated before appending its suffix so both segments have length `<= 100`, end with `-[1001]` and `-[1002]`, and remain distinct paths

#### Scenario: Rejecting traversal segments and sanitizing unsafe names in ModuleContent filepath
- **WHEN** `await CourseRepository.list_url_content(content)` receives `filepath="/Tema: 1/./CON/"` vs `filepath="/../outside/"`
- **THEN** `"/Tema: 1/./CON/"` resolves under `Path("Tema 1/_CON/<filename>")` and `"/../outside/"` raises `ValueError`

#### Scenario: Skipping broken URL links on RemoteServiceError while propagating CredentialsExpiredError
- **WHEN** `await CourseRepository.list_url_content(broken)` encounters `RemoteServiceError` vs `CredentialsExpiredError`
- **THEN** on `RemoteServiceError` it logs a warning and returns `[]`, whereas `CredentialsExpiredError` propagates immediately

#### Scenario: Wrapping recordings in target folder
- **WHEN** `await CourseRepository.get_recordings(course, recordings_folder)` is called
- **THEN** it awaits `recording_gateway.fetch_recordings(course)` and returns `[r.in_folder(recordings_folder) for r in recordings]`

#### Scenario: Delegating cache invalidation from CourseRepository to CourseGateway
- **WHEN** `await CourseRepository.get_course_sections(course_id)` and `await CourseRepository.get_assignments()` are called and legacy cache/population attributes are inspected
- **THEN** each delegates directly to `self.course_gateway`, and `hasattr(CourseRepository, "populate_course_sections")` and `hasattr(CourseRepository, "invalidate_cache")` are both `False`

### Requirement: Composition root wires production dependencies outside application
`async def create_sync_service(credentials: Credentials, config: SyncConfig) -> IDATSync` in `src/idat_sync/bootstrap.py` SHALL require an explicit `SyncConfig` without a `publish` parameter, construct `moodle_limiter = AsyncRateLimiter(config.request_delay)` and `sharepoint_limiter = AsyncRateLimiter(config.request_delay)`, construct `MoodleClient(..., rate_limiter=moodle_limiter)` and `MoodleAdapter`, await `await SharepointClient.create(..., rate_limiter=sharepoint_limiter)` (awaiting `moodle_client.aclose()` before re-raising if `SharepointClient.create(...)` fails), construct `SharepointApiAdapter`, `LocalFileSystemAdapter`, and `Downloader` groups with `config` values, wire `MoodleDownloader(moodle_client)` and `SharepointDownloader(sharepoint_raw_client)` directly to the low-level clients without `request_delay`, wire `RecordingDownloader(cookies, sharepoint_host=config.sharepoint_host, sharepoint_personal_host=config.sharepoint_personal_host, rate_limiter=sharepoint_limiter)` sharing the exact `sharepoint_limiter` instance with `SharepointClient`, and inject the composed collaborators, `downloader_groups=download_tasks_group`, `recordings_folder_name`, and `closers=[moodle_client.aclose, sharepoint_raw_client.aclose]` into `IDATSync` without `TaskOrchestrator`. `IDATSync.__init__` SHALL accept `(course_repository, download_manager, downloader_groups: Sequence[Sequence[Downloader]], file_system, recordings_folder_name, *, closers=(), progress_interval=0.15)` without instantiating clients or adapters from `Credentials` and MUST NOT accept `publish` or `task_orchestrator`; `IDATSync` SHALL expose `async def aclose(self) -> None` (invoking every closer once, ensuring remaining closers still execute if an earlier closer fails, and re-raising the first exception if any) and `__aenter__` / `__aexit__` delegating to `aclose()`. `configure_logging(log_file: Path) -> logging.Logger` in `src/idat_sync/bootstrap.py` SHALL configure `logging.getLogger("idat_sync")` at `logging.INFO` with `propagate = False`, closing and clearing existing handlers before attaching `logging.StreamHandler()` and `logging.FileHandler(log_file, mode="w", encoding="utf-8")`. Verified at `bootstrap.create_sync_service`, `bootstrap.configure_logging`, and `IDATSync` (`src/idat_sync/application/sync_service.py`) seams.

#### Scenario: Constructing IDATSync with injected collaborators
- **WHEN** `IDATSync(course_repository, download_manager, downloader_groups, file_system, recordings_folder_name="Videos")` is instantiated and `async for _ in sync.sync_course(course, course_dir):` runs
- **THEN** it stores the injected collaborators and `downloader_groups` without network or credential initialization in `__init__`, rejects `publish` or `task_orchestrator` keyword arguments with `TypeError`, and ensures and syncs recordings under `Path(course_dir) / "Videos"`

#### Scenario: Closing injected closers deterministically via IDATSync.aclose
- **WHEN** `IDATSync(..., closers=[closer_a, closer_b])` exits `async with` or awaits `await sync.aclose()`
- **THEN** each closer is awaited once (`closer_b` still runs if `closer_a` raises, re-raising the first failure) and repeated `aclose()` calls are safe no-ops

#### Scenario: Wiring SyncConfig through create_sync_service
- **WHEN** `configure_logging(log_file)` and `await create_sync_service(credentials, config=custom_config)` are called
- **THEN** `configure_logging` configures `logging.getLogger("idat_sync")` at `logging.INFO` (`propagate == False`) with one `StreamHandler` and one `FileHandler` targeting `log_file`, `await create_sync_service` forwards `custom_config` fields to `MoodleClient`, `MoodleAdapter`, `await SharepointClient.create(...)`, `SharepointApiAdapter` (without `request_delay`), `RecordingDownloader` (including `sharepoint_host=custom_config.sharepoint_host`), and `IDATSync` (passing `downloader_groups` directly), wires `moodle_adapter.client.rate_limiter` and `sp_adapter.sp_client.rate_limiter` as distinct `AsyncRateLimiter(custom_config.request_delay)` instances with `rec_dl.rate_limiter is sp_adapter.sp_client.rate_limiter`, wires `MoodleDownloader(moodle_client)` and `SharepointDownloader(sharepoint_raw_client)` with `moodle_dl.moodle_client is moodle_adapter.client` and `sp_dl.sharepoint_client is sp_adapter.sp_client`, and `await idat_sync.aclose()` closes both `moodle_client` and `sharepoint_raw_client`

#### Scenario: Cleaning up MoodleClient when SharepointClient.create fails in create_sync_service
- **WHEN** `await SharepointClient.create(...)` raises during `await create_sync_service(credentials, config=custom_config)`
- **THEN** `moodle_client.aclose()` is awaited before the exception propagates

### Requirement: Mandatory FileSystemPort delegation in DownloadManager
`application/ports.py` SHALL define `ProgressCallback = Callable[[int, int | None], None]` and update `Downloader.download(self, content: C, on_progress: ProgressCallback | None = None) -> None` and `DownloadTask.download(self, on_progress: ProgressCallback | None = None) -> None` (calling `self.downloader.download(self.content)` when `on_progress is None` and `self.downloader.download(self.content, on_progress=on_progress)` otherwise). `DownloadManager` SHALL require `FileSystemPort` as a non-nullable constructor dependency and delegate all local file reads to `FileSystemPort`. `FileSystemPort` and `LocalFileSystemAdapter` SHALL expose `scan_mtimes(root_dir)`, `ensure_dir(path)`, and `read_bytes(path) -> bytes | None` (returning `None` on `OSError`). `LocalFileSystemAdapter` in `src/idat_sync/infrastructure/filesystem.py` SHALL exclude temporary `*.part` files and any files inside `*.part` staging directories (`not any(part.endswith(".part") for part in rel.parts)`) in `scan_mtimes(root_dir)`, apply Windows extended-length `\\?\` path normalization internally at the OS boundary (returning `scan_mtimes` keys relative to the caller's `root_dir` without `\\?\`) so directories and files exceeding 259 characters on Windows are created, read, and scanned accurately, and translate `OSError` in `scan_mtimes` and `ensure_dir` into `FileSystemError(...) from exc`. `DownloadManager` SHALL expose `create_download_task(self, content: Content) -> DownloadTask | None` and `classify_content(self, content: Content, local_mtimes: Mapping[Path, int]) -> ContentSyncState` (replacing `is_pending`), delegating existence/mtime classification to `domain.sync.classify_content(content, local_mtimes)` and, for any `StringContent` classified as `ContentSyncState.SYNCED` with `last_modified == 0` and non-empty `content.rendered_bytes()`, returning `ContentSyncState.OUTDATED` when `self.file_system.read_bytes(content.path) != rendered` (without hashing). `DownloadManager` MUST NOT perform direct filesystem I/O (`os`, `stat`, `rglob`, `mkdir`) and MUST NOT define `is_pending`. Verified at the `DownloadManager`, `application.ports`, and `FileSystemPort` / `LocalFileSystemAdapter` public seams.

#### Scenario: Scanning local tree modification times
- **WHEN** `LocalFileSystemAdapter.scan_mtimes(root_dir)` runs on a directory containing completed files, `*.part` temporary files, files nested inside `<name>.part/` staging directories, or nested paths exceeding 259 characters on Windows
- **THEN** `LocalFileSystemAdapter.scan_mtimes` returns modification timestamps keyed under `root_dir` (including deep Windows paths) while omitting any file whose filename or any relative ancestor directory ends with `".part"`

#### Scenario: Translating OSError in scan_mtimes and ensure_dir to FileSystemError
- **WHEN** `LocalFileSystemAdapter.scan_mtimes(root_dir)` or `LocalFileSystemAdapter.ensure_dir(path)` encounters an `OSError` vs `read_bytes(path)` encountering an `OSError`
- **THEN** `scan_mtimes` and `ensure_dir` raise `FileSystemError(...) from exc`, while `read_bytes` returns `None`

#### Scenario: Determining whether a task needs download
- **WHEN** `DownloadManager.classify_content(content, local_mtimes)` and `DownloadManager.create_download_task(content)` evaluate missing, outdated, synced, and `StringContent(last_modified=0)` items (with matching, modified, or unreadable local bytes)
- **THEN** `classify_content` returns `ContentSyncState.NEW` for missing files, `ContentSyncState.OUTDATED` for newer remote mtimes and byte-mismatched or unreadable `StringContent(last_modified=0)` items, and `ContentSyncState.SYNCED` for unchanged items without calling `Path.rglob` or `Path.stat` directly, `hasattr(DownloadManager, "is_pending")` is `False`, and `create_download_task` maps each supported `Content` to a `DownloadTask` without querying `file_system`

#### Scenario: Enforcing minimal FileSystemPort and DownloadTask surface
- **WHEN** `FileSystemPort`, `LocalFileSystemAdapter`, `DownloadManager`, and `DownloadTask` are inspected and `await DownloadTask(content, downloader).download()` is called with and without `on_progress`
- **THEN** `FileSystemPort` and `LocalFileSystemAdapter` expose `scan_mtimes`, `ensure_dir`, and `read_bytes`, `DownloadManager` exposes `create_download_task` and `classify_content` without direct filesystem I/O, and `DownloadTask` exposes `path` and `download(on_progress=None)` calling `downloader.download(content)` when `on_progress is None` (preserving custom `Downloader` subclasses omitting `on_progress`) and forwarding `on_progress=callback` when provided

### Requirement: Sealed Anti-Corruption Layer on Moodle adapter
`MoodleAdapter` public methods SHALL return only `domain/` models (`Course`, `CourseSection`, `CourseModule`, `ModuleContent`, `Assignment`, `Assignments`, `Content`), and `MoodleAdapter` MUST NOT define or expose a `token` property (`hasattr(MoodleAdapter, "token") == False`). Any helper that retrieves or processes raw vendor structures (`dict`, raw JSON payloads) without converting to domain entities SHALL be private. Verified at the `MoodleAdapter` public seam.

#### Scenario: Inspecting MoodleAdapter public method return types
- **WHEN** all public methods and attributes of `MoodleAdapter` are invoked or inspected
- **THEN** none of them return raw vendor dictionaries or SDK objects, and `MoodleAdapter` does not expose `token`

### Requirement: Ubiquitous domain language for specialized content types
The domain model and `GLOSSARY.md` SHALL define canonical terms for in-memory text artifacts (`StringContent`) and remote class video recordings (`RecordingContent`) as distinct subtypes of `Content`. Verified at the domain vocabulary seam.

#### Scenario: Consulting GLOSSARY.md for specialized content terms
- **WHEN** `GLOSSARY.md` is inspected under `Synchronization & Files`
- **THEN** both `StringContent` and `RecordingContent` are documented with their domain responsibilities and forbidden synonyms

### Requirement: Immutable SyncConfig schema and standard-library validation
`SyncConfig` in `src/idat_sync/config.py` SHALL be a frozen dataclass with defaults (`semester_start=date(2025, 9, 22)`, `request_delay=30.0`, `session_file=Path("./session.json")`, `log_file=Path("./log.err")`, `moodle_base_url`, `sharepoint_host`, `sharepoint_personal_host`, `sharepoint_academic_site_url`, `email_domain="idat.pe"`, `recordings_folder_name="Grabaciones"`, `week_folder_prefix="Semana"`, `timezone="America/Lima"`) validated via `urllib.parse`, `PurePath`, and `zoneinfo.ZoneInfo` (raising `ValueError` for invalid or non-string timezones). `pyproject.toml` SHALL declare `"tzdata; sys_platform == 'win32'"` in project dependencies so `ZoneInfo("America/Lima")` resolves on Windows. Verified at `idat_sync.config` seam.

#### Scenario: Instantiating SyncConfig with defaults and URL normalization
- **WHEN** `SyncConfig(moodle_base_url="https://aulavirtual.idat.edu.pe/", sharepoint_academic_site_url="https://idat628.sharepoint.com/sites/MATERIALESTED-ACADEMICOIDAT/")` is instantiated
- **THEN** `urlsplit` and `urlunsplit` strip trailing slashes from the URL fields while preserving all default values (`semester_start == date(2025, 9, 22)`, `request_delay == 30.0`, `session_file == Path("./session.json")`, `log_file == Path("./log.err")`, `sharepoint_host == "idat628.sharepoint.com"`, `sharepoint_personal_host == "idat628-my.sharepoint.com"`, `email_domain == "idat.pe"`, `recordings_folder_name == "Grabaciones"`, `week_folder_prefix == "Semana"`, `timezone == "America/Lima"`)

#### Scenario: Rejecting malformed URLs, hostnames, folder names, or delays
- **WHEN** `SyncConfig` is constructed with a URL missing an `http`/`https` scheme or hostname, a host field (`sharepoint_host`, `sharepoint_personal_host`, `email_domain`) containing a scheme or path, a multi-segment or dot folder name (`recordings_folder_name`, `week_folder_prefix`) where `PurePath(val.strip()).name != val.strip()`, or a negative/non-finite/boolean `request_delay`
- **THEN** `SyncConfig.__post_init__` raises `ValueError`

#### Scenario: Rejecting invalid, blank, or non-string timezones
- **WHEN** `SyncConfig` is constructed with `timezone=""`, `timezone="Mars/Olympus"`, or a non-string `timezone`
- **THEN** `SyncConfig.__post_init__` catches `ZoneInfoNotFoundError` / `ValueError` and raises `ValueError`

### Requirement: Runtime configuration loading with environment and JSON precedence
`load_config(config_path: str | Path | None = None) -> SyncConfig` in `src/idat_sync/config.py` SHALL resolve settings with precedence `IDAT_SYNC_<UPPER_FIELD_NAME>` env vars > JSON keys from `config_path` or `IDAT_SYNC_CONFIG` (default `"./config.json"`) > `SyncConfig` defaults. Unknown JSON keys, boolean `request_delay`, or invalid `YYYY-MM-DD` dates SHALL raise `ValueError`. Verified at the `idat_sync.config.load_config` seam.

#### Scenario: Falling back to defaults when default config file is absent
- **WHEN** `load_config()` is called with no arguments, `IDAT_SYNC_CONFIG` is unset, and `./config.json` does not exist
- **THEN** it returns a `SyncConfig` instance populated with built-in defaults (plus any set `IDAT_SYNC_<UPPER_FIELD_NAME>` environment variables) without raising `FileNotFoundError`

#### Scenario: Raising FileNotFoundError when an explicit config file is missing
- **WHEN** `load_config(config_path)` or `IDAT_SYNC_CONFIG` specifies a path that does not exist on disk
- **THEN** `load_config` raises `FileNotFoundError`

#### Scenario: Applying precedence across defaults, JSON file, and environment variables
- **WHEN** `config.json` defines `{"semester_start": "2026-03-16", "request_delay": 5}` and the environment defines `IDAT_SYNC_REQUEST_DELAY="1.5"` and `IDAT_SYNC_RECORDINGS_FOLDER_NAME="Videos"`
- **THEN** `load_config` returns `SyncConfig` with `semester_start == date(2026, 3, 16)`, `request_delay == 1.5`, and `recordings_folder_name == "Videos"`

#### Scenario: Rejecting unknown JSON keys and invalid types in load_config
- **WHEN** `load_config` reads a JSON file with unknown keys, a non-object root, `request_delay: true`, or an invalid `semester_start` date string
- **THEN** `load_config` raises `ValueError`

### Requirement: Configurable tenant endpoints and throttling across clients, adapters, and downloaders
`src/idat_sync/infrastructure/rate_limiter.py` SHALL define `AsyncRateLimiter(delay: float)` with `self.delay = delay`, `self._lock = asyncio.Lock()`, `self._next_allowed = 0.0`, `async def __aenter__(self) -> Self` (returning `self` immediately when `self.delay <= 0`, otherwise acquiring `self._lock`, awaiting `asyncio.sleep(self._next_allowed - now)` when `now < self._next_allowed` via `time.monotonic()`, and releasing `self._lock` in `except BaseException:` if cancelled or failing during `__aenter__`), and `async def __aexit__(self, exc_type, exc_val, exc_tb) -> None` (returning immediately when `self.delay <= 0`, otherwise stamping `self._next_allowed = time.monotonic() + self.delay` when `exc_type is None` and always releasing `self._lock` in `finally`). `MoodleClient`, `MoodleTokenClient`, `MoodleAdapter`, `SharepointClient`, `RecordingDownloader`, and `SharepointBrowserAuth` SHALL require injected tenant URL/host parameters without hardcoded tenant defaults, and `MoodleClient`, `SharepointClient` (including `SharepointClient.create`), and `RecordingDownloader` SHALL require `rate_limiter: AsyncRateLimiter` (stored as `self.rate_limiter`) without hardcoded defaults and MUST NOT accept or store `request_delay`. `MoodleTokenClient`, `MoodleDownloader`, `SharepointDownloader`, and `SharepointApiAdapter` MUST NOT accept `request_delay` or `rate_limiter`. `src/idat_sync/infrastructure/moodle_client.py`, `src/idat_sync/infrastructure/sharepoint_client.py`, `src/idat_sync/infrastructure/sharepoint_adapter.py`, and `src/idat_sync/infrastructure/downloaders.py` MUST NOT import `requests` or `time`, `src/idat_sync/infrastructure/moodle_client.py` and `src/idat_sync/infrastructure/sharepoint_client.py` MUST NOT call `asyncio.sleep`, `REQUEST_HEADER` SHALL reside in `src/idat_sync/infrastructure/moodle_client.py`, and `src/idat_sync/utils.py` MUST NOT exist. Verified at `AsyncRateLimiter` (`src/idat_sync/infrastructure/rate_limiter.py`), client, adapter, downloader, and AST seams.

#### Scenario: Enforcing end-to-start cooldown intervals and lock release in AsyncRateLimiter
- **WHEN** `AsyncRateLimiter(30.0)` is entered sequentially, entered with `delay <= 0`, exited with an unhandled exception inside the `async with` block, or cancelled while sleeping in `__aenter__`
- **THEN** the first `async with limiter:` enters without awaiting `asyncio.sleep` and stamps `_next_allowed = now + 30.0` on normal exit, a subsequent `async with limiter:` entered `12.0` seconds after the first exited awaits `asyncio.sleep(18.0)` once (and skips `asyncio.sleep` when `elapsed >= 30.0` or `delay <= 0`), exiting with an exception leaves `_next_allowed` unchanged while releasing `_lock`, and cancelling `__aenter__` during `asyncio.sleep` releases `_lock` before `CancelledError` propagates

#### Scenario: Respecting injected Moodle and SharePoint hosts and request delays
- **WHEN** `MoodleClient`, `MoodleAdapter`, `await SharepointClient.create(...)`, and `RecordingDownloader` are constructed with custom `base_url`, `moodle_base_url`, `sharepoint_personal_host`, `sharepoint_host`, and `rate_limiter`
- **THEN** `MoodleClient`, `SharepointClient`, and `RecordingDownloader` store `self.rate_limiter` and reject `request_delay` with `TypeError` (`hasattr(..., "request_delay") == False`), `MoodleAdapter.can_handle` matches the hostname of `moodle_base_url`, `RecordingDownloader.can_handle` matches `/:v:` and `stream.aspx` URLs whose hostname is `sharepoint_host` or `sharepoint_personal_host`, and `MoodleClient.call_ws`, `MoodleClient.download_file`, `SharepointClient.create`, `SharepointClient.load_entity`, `SharepointClient.search_for_recordings`, `SharepointClient.download_file`, `SharepointClient.fetch_document_library_items`, `SharepointClient.fetch_folder_files`, `SharepointClient.fetch_subfolders`, and `RecordingDownloader.download` each enter `async with self.rate_limiter:` once per operation

#### Scenario: Inspecting infrastructure imports and utils cleanup
- **WHEN** all Python modules under `src/idat_sync/infrastructure/` and `src/idat_sync/utils.py` are inspected
- **THEN** `src/idat_sync/utils.py` does not exist, no `infrastructure/` module imports `idat_sync.utils` or `requests`, `moodle_client.py`, `sharepoint_client.py`, `sharepoint_adapter.py`, and `downloaders.py` do not import `time`, `moodle_client.py` does not import `asyncio`, `sharepoint_adapter.py` does not import `ClientContext`, and `REQUEST_HEADER` is defined in `src/idat_sync/infrastructure/moodle_client.py`

### Requirement: Unconditional target file path in RecordingDownloader
`RecordingDownloader(cookies: list[CookieData], sharepoint_host: str, sharepoint_personal_host: str, rate_limiter: AsyncRateLimiter)` in `src/idat_sync/infrastructure/downloaders.py` SHALL store `self.rate_limiter = rate_limiter`, match URLs in `can_handle(content: RecordingContent) -> bool` only when `(urlparse(content.url).hostname or "").lower() in {self.sharepoint_host, self.sharepoint_personal_host}` and the lowercased URL path contains `"/:v:"` or ends with `"/stream.aspx"`, and `async def download(self, content: RecordingContent, on_progress: ProgressCallback | None = None) -> None` SHALL enter `async with self.rate_limiter:` and unconditionally treat `content.path` as the target file path by creating `Path(content.path).parent` (using Windows `\\?\` extended-length normalization before `mkdir(parents=True, exist_ok=True)`), staging the download inside a sibling directory `part_dir = os_target.with_name(f"{os_target.name}.part")` at `staged_target = part_dir / os_target.name` (cleaning any pre-existing `part_dir` first, creating `part_dir`, passing `outtmpl` for `staged_target` with `"updatetime": False` and `"overwrites": True` in `ydl_opts`), passing a `progress_hook` checked against a per-download `threading.Event` that raises `yt_dlp.utils.DownloadCancelled` when set, bridging progress updates onto the caller's event loop via `loop.call_soon_threadsafe(...)` (only when `on_progress is not None` and `not cancel_event.is_set()`), tracking cumulative bytes across sequential video and audio DASH passes by accumulating finished pass byte counts into `completed_bytes` and reporting `(completed_bytes + downloaded_bytes, completed_bytes + total_bytes if total_bytes is not None else None)` where `total_bytes = status.get("total_bytes") or status.get("total_bytes_estimate")`, offloading `YoutubeDL(ydl_opts).download([content.url])` via `await asyncio.to_thread(...)`, atomically renaming `staged_target.replace(os_target)` only on success, always removing `part_dir` via `shutil.rmtree(part_dir, ignore_errors=True)` in `finally:` (on success, error, or cancellation), catching `asyncio.CancelledError` to set the `threading.Event` before re-raising, translating `401`/`403` `yt_dlp.utils.DownloadError` to `CredentialsExpiredError(str(exc), service="SharePoint") from exc`, translating non-auth `yt_dlp.utils.DownloadError` to `RemoteServiceError(str(exc), service="SharePoint", ...) from exc`, and translating `OSError` to `FileSystemError(...) from exc` (with `operation="write"` for staging/download/rename failures and default `operation="access"` for parent directory creation). `RecordingDownloader.download` MUST NOT branch on `Path(content.path).suffix`, MUST NOT append `"%(title)s %(id)s.%(ext)s"`, and `src/idat_sync/infrastructure/downloaders.py` MUST NOT import `time`. Verified at the `RecordingDownloader` (`src/idat_sync/infrastructure/downloaders.py`) public seam.

#### Scenario: Routing both personal /:v: and site stream.aspx recording URLs in RecordingDownloader.can_handle
- **WHEN** `RecordingDownloader(cookies, sharepoint_host="contoso.sharepoint.com", sharepoint_personal_host="contoso-my.sharepoint.com", rate_limiter=limiter)` evaluates `can_handle` for `/:v:/r/...` on `contoso-my.sharepoint.com`, `/_layouts/15/stream.aspx?id=...` on `contoso.sharepoint.com`, a spoofed prefix host `evil-contoso.sharepoint.com`, a non-stream path `/sites/Alg/fake_stream.aspx` on `contoso.sharepoint.com`, and an unrelated host `other.sharepoint.com`
- **THEN** `can_handle` returns `True` for the configured hosts with `/:v:` or `/stream.aspx` paths and `False` for `evil-contoso.sharepoint.com`, `fake_stream.aspx`, and `other.sharepoint.com`

#### Scenario: Downloading a recording with a file extension
- **WHEN** `await RecordingDownloader.download(content)` is called with `RecordingContent(Path("Grabaciones/Semana 1/video.mp4"), 1700000000, url)`
- **THEN** it enters `async with self.rate_limiter:`, creates `Grabaciones/Semana 1`, passes `ydl_opts` with `"updatetime": False`, `"overwrites": True`, and `"outtmpl"` targeting `<parent>/video.mp4.part/video.mp4` (with `\\?\` prefix on Windows) to `yt_dlp.YoutubeDL` inside `await asyncio.to_thread(...)`, atomically moves the staged file to `video.mp4`, and removes `video.mp4.part` in `finally:`

#### Scenario: Downloading a recording without a file extension in path
- **WHEN** `await RecordingDownloader.download(content)` is called with a `RecordingContent` whose `path` has no file suffix (`Path(content.path).suffix == ""`)
- **THEN** it creates `Path(content.path).parent` (not `Path(content.path)` as a directory), passes `ydl_opts` with `"updatetime": False`, `"overwrites": True`, and `"outtmpl"` targeting `<parent>/<name>.part/<name>` without appending `"%(title)s %(id)s.%(ext)s"`, atomically moves the staged file to `content.path`, and removes `<parent>/<name>.part` in `finally:`

#### Scenario: Cleaning up staged recording files on failure or cancellation without corrupting target
- **WHEN** `YoutubeDL.download(...)` raises `DownloadError`, `DownloadCancelled`, or `OSError` while a pre-existing `content.path` exists (or does not exist)
- **THEN** `part_dir` (`<parent>/<name>.part`) and any partial/intermediate files inside it are deleted in `finally:`, `content.path` is left untouched (neither created as a corrupted file nor overwritten), and the error is translated to `CredentialsExpiredError`, `RemoteServiceError`, or `FileSystemError` (or `DownloadCancelled` on cancellation)

#### Scenario: Reporting cumulative DASH video and audio byte progress onto the event loop
- **WHEN** `await RecordingDownloader.download(content, on_progress=cb)` runs and `yt_dlp`'s `progress_hook` receives downloading/finished dicts for a 400-byte video pass (`total_bytes_estimate=400`) followed by a 100-byte audio pass (`total_bytes=100`), plus an indeterminate pass where both `total_bytes` and `total_bytes_estimate` are `None`
- **THEN** `cb` is scheduled onto the caller's asyncio event loop via `loop.call_soon_threadsafe` with cumulative `(downloaded, total)` pairs `(200, 400)`, `(400, 400)`, `(450, 500)`, `(500, 500)` (never resetting downloaded bytes back to `0` on the audio pass), passes `total=None` when neither total nor estimate is present, and stops scheduling progress once `cancel_event` is set

#### Scenario: Aborting worker thread download on asyncio task cancellation
- **WHEN** an active `RecordingDownloader.download(content)` task is cancelled via `asyncio.CancelledError` while `yt_dlp` is downloading in `asyncio.to_thread(...)`
- **THEN** the per-download `threading.Event` is set immediately before `CancelledError` propagates, and invoking the registered `progress_hook` raises `yt_dlp.utils.DownloadCancelled`

#### Scenario: Translating DownloadError and OSError in RecordingDownloader
- **WHEN** `RecordingDownloader.download(content)` encounters a `401`/`403` `DownloadError`, a non-auth `DownloadError`, or an `OSError` (such as directory creation or write/rename failure)
- **THEN** it raises `CredentialsExpiredError(str(exc), service="SharePoint") from exc`, `RemoteServiceError(str(exc), service="SharePoint", ...) from exc`, or `FileSystemError(...) from exc` respectively

### Requirement: Client-owned file download streaming and SharePoint SDK query execution
`MoodleClient` SHALL reuse a single shared `httpx.AsyncClient` across `call_ws` and `download_file` and expose `async def aclose(self) -> None`, `__aenter__`, and `__aexit__` closing the shared client (`MoodleTokenClient` retains single-call `async with httpx.AsyncClient()`). `MoodleClient` and `SharepointClient` SHALL provide `async def download_file(..., dest: BinaryIO, on_progress: ProgressCallback | None = None) -> None` guarded by `async with self.rate_limiter:`:
- `MoodleClient.download_file` SHALL merge `wstoken` and `token` into existing query parameters, enter `async with self.rate_limiter:` around `async with self._client.stream(...)` so the HTTP stream exits before `self.rate_limiter.__aexit__` stamps `_next_allowed`, parse `Content-Length` as a positive integer when present and numeric (else `None`), accumulate written chunk lengths from `response.aiter_bytes(chunk_size=1024 * 16)` and invoke `on_progress(downloaded, total)` after each non-empty written chunk when `on_progress is not None`, strip `wstoken` and `token` query params on `httpx.HTTPStatusError` or `httpx.RequestError`, and raise `RemoteServiceError(f"HTTP {response.status_code} for url '{safe_url}'") from None` or `RemoteServiceError(f"Network error downloading '{safe_url}'") from None`.
- `SharepointClient.download_file` SHALL set `file.set_property("Id", file.unique_id, persist_changes=False)` and await `self._await_query(file.download_session_async(dest, chunk_size=16 * 1024, use_path=False, progress=...))`, adapting SDK `Progress` snapshots `(p.done, p.total)` to `on_progress(p.done, p.total)` when `on_progress is not None` (or `progress=None` when omitted) without leaking `office365` types outside `SharepointClient`.
- `MoodleDownloader.download`, `SharepointDownloader.download`, and `StringDownloader.download` SHALL accept optional `on_progress: ProgressCallback | None = None` (`MoodleDownloader` and `SharepointDownloader` forwarding `on_progress` to `download_file`), all three writing into a sibling `<filename>.part` temporary file using Windows `\\?\` extended-length path normalization at the OS boundary, atomically replacing `content.path` via `os.replace` on completion, unlinking the `.part` file (`missing_ok=True`) in `except BaseException:` if writing or `download_file` raises, and translating `OSError` into `FileSystemError(...) from exc` (`StringDownloader` writing UTF-8 encoded content).
- `SharepointClient.__init__` SHALL remain non-blocking (`self.search_client: ClientContext | None = None`), provide `cookies_for_host(self, host: str) -> dict[str, str]` filtering `FedAuth`, `rtFa`, and `SPOIDCRL` cookies strictly per target host by exact lowercase domain equality or proper leading-dot domain suffix (with exact-host precedence over leading-dot wildcard matches and never substring matching), instantiate a single `self._transport = HttpxTransport()` reused across all `get_client(site_url)` calls, expose `aclose` / `__aenter__` / `__aexit__`, resolve `personal_site` in `create(...)` closing on failure/cancellation, close unawaited coroutines in `_await_query` on pre-await errors, cache per-site `ContextWebInformation` form digests on `POST` while skipping `_api/contextInfo` on `GET`, return a fresh `self.get_client(self._academic_site_url)` on fallback in `get_client_from_url(url)`, redeem guest sharing URLs via `get_folder_by_guest_url_extended` / `get_file_by_guest_url_extended`, query `search_for_recordings(course_name)` with `row_limit=50`, execute async SDK queries directly, and `SharepointApiAdapter.list_url_content` SHALL remain `async def -> list[SharepointContent]` skipping empty entities. `moodle_client.py` MUST NOT import `asyncio` or `time`, and `sharepoint_client.py` MUST NOT import `time`. Verified at the `MoodleClient`, `SharepointClient`, `SharepointApiAdapter`, and `*Downloader` seams.

#### Scenario: Searching SharePoint recordings with row_limit=50
- **WHEN** `await SharepointClient.search_for_recordings(course_name)` executes a search query
- **THEN** it calls `self.search_client.search.query(course_name, row_limit=50).execute_query_async()` inside `self._await_query(...)`

#### Scenario: Streaming a Moodle file through MoodleClient
- **WHEN** `await MoodleClient.download_file(url, dest, on_progress=cb)` is called with a target URL (including query params), writable binary stream, `Content-Length: "13"` (or missing/non-numeric `Content-Length`), and chunks `(b"chunk1-", b"", b"chunk2")`
- **THEN** it merges `wstoken` and `token` into `url`'s query string, enters `async with self.rate_limiter:` around `self._client.stream("GET", ...)`, raises `CredentialsExpiredError("403 Forbidden: your session cookie is missing/expired.")` on HTTP `401` or `403`, raises token-redacted `RemoteServiceError(...) from None` on other `httpx.HTTPStatusError` or `httpx.RequestError`, writes non-empty chunks from `await response.aiter_bytes(chunk_size=1024 * 16)` into `dest`, invokes `cb(7, 13)` and `cb(13, 13)` (or `(7, None)` and `(13, None)` when `Content-Length` is missing/invalid), closes the HTTP stream upon exiting `async with self._client.stream(...)`, and then exits `async with self.rate_limiter:`

#### Scenario: Streaming a SharePoint file with 16 KB chunks and SDK progress callback
- **WHEN** `await SharepointClient.download_file(file, dest, on_progress=cb)` is called with `on_progress=cb` vs `on_progress=None`
- **THEN** it sets `Id` to `file.unique_id`, awaits `self._await_query(file.download_session_async(dest, chunk_size=16 * 1024, use_path=False, progress=...))`, translates SDK `Progress(done=..., total=...)` snapshots into `cb(done, total)` when `cb` is provided, and passes `progress=None` when omitted

#### Scenario: Reusing and closing shared httpx.AsyncClient in MoodleClient
- **WHEN** a `MoodleClient` instance executes multiple `call_ws` and `download_file` operations and then exits `async with client:` or awaits `await client.aclose()`
- **THEN** `httpx.AsyncClient` is instantiated once per `MoodleClient`, reused across all requests, and `aclose()` awaits `self._client.aclose()` while `MoodleTokenClient.request_token` retains its per-call `async with httpx.AsyncClient()`

#### Scenario: Delegating MoodleDownloader and SharepointDownloader file downloads to clients
- **WHEN** `await MoodleDownloader(moodle_client).download(moodle_content, on_progress=cb)` and `await SharepointDownloader(sharepoint_client).download(sp_content, on_progress=cb)` succeed vs when `download_file` or local `.part` filesystem operations fail (including targets > 259 characters on Windows)
- **THEN** each stores `self.moodle_client` or `self.sharepoint_client` without accepting `request_delay` or `rate_limiter`, forwards `on_progress=cb` to `download_file`, creates `Path(content.path).parent`, streams into `<filename>.part` (using Windows `\\?\` prefix at the OS boundary), atomically moves the `.part` file to `content.path` via `os.replace` on success, removes the `.part` file without leaving a partial `content.path` on failure, and translates `OSError` into `FileSystemError(...) from exc` (where `SharepointClient.download_file` awaits `self._await_query(file.download_session_async(dest, chunk_size=16 * 1024, use_path=False, progress=...))`)

#### Scenario: Writing StringContent atomically via .part files in StringDownloader
- **WHEN** `await StringDownloader().download(string_content, on_progress=cb)` succeeds vs when writing fails mid-operation with `OSError`
- **THEN** it accepts the optional `on_progress` argument, creates `Path(content.path).parent`, writes UTF-8 encoded content into `Path(content.path).with_name(f"{Path(content.path).name}.part")` via `_atomic_download`, atomically moves the `.part` file onto `content.path` via `os.replace` on success, and unlinks the `.part` file (`missing_ok=True`) and raises `FileSystemError(...) from exc` without corrupting an existing destination file on failure

#### Scenario: Isolating SharePoint cookies per target host with exact or leading-dot matching
- **WHEN** `SharepointClient` is created with cookies for `"intranet"`, `".sharepoint.com"`, `"evil.sharepoint.com.attacker.test"`, `"contoso.sharepoint.com"`, and `"contoso-my.sharepoint.com"` and `cookies_for_host(...)` or `get_client(site_url)` resolves cookies for each host
- **THEN** `cookies_for_host("intranet")` rejects `".sharepoint.com"` and `"evil.sharepoint.com.attacker.test"` while returning `intranet` exact matches, `"contoso.sharepoint.com"` never receives `"contoso-my.sharepoint.com"` cookies and rejects `"evil.sharepoint.com.attacker.test"`, exact host cookies take precedence over `".sharepoint.com"` suffix cookies regardless of input order, and `get_client(site_url)` supplies only cookies matching the parsed host of `site_url`

#### Scenario: Reusing and closing HttpxTransport in SharepointClient without onedrive_cookies
- **WHEN** `SharepointClient` is instantiated, `get_client` is called multiple times, and `async with client:` / `await client.aclose()` (or a failing/cancelled `await SharepointClient.create(...)`) runs
- **THEN** `HttpxTransport` is instantiated once per `SharepointClient` and passed to every `with_async_transport` call, and `await client.aclose()` / `__aexit__` (as well as a failing or cancelled `SharepointClient.create`, including when `rate_limiter.__aenter__` is cancelled before `get_personal_site` executes) awaits `self._transport.aclose()` and closes any unawaited query coroutine

#### Scenario: Creating a fresh ClientContext on fallback in SharepointClient.get_client_from_url
- **WHEN** `SharepointClient.get_client_from_url` is called twice with URLs lacking `/(sites|teams|s|personal)/` path segments
- **THEN** each call returns a distinct `ClientContext` targeting `academic_site_url.rstrip("/")` wired with the shared `self._transport`

#### Scenario: Delegating SharePoint guest URLs, direct links, and folder traversal to SharepointClient
- **WHEN** `await SharepointApiAdapter.list_url_content`, `await fetch_folder_contents`, and `await fetch_file_from_direct_link` resolve guest folder URLs (`^/:f:/`), guest file URLs (`^/:(\w+):/`) across `sharepoint_host` and `sharepoint_personal_host`, direct links with `uniqueid`/`sourcedoc`, and folder hierarchies
- **THEN** `SharepointApiAdapter` inspects `urlparse(url).path` without repeating the hostname check, awaits `sp_client.fetch_folder_by_guest_url`, `sp_client.fetch_file_by_guest_url`, and `sp_client.fetch_file_by_id(link, file_id)` (skipping the client call and returning `None` when neither `uniqueid` nor `sourcedoc` is present), and awaits `sp_client.fetch_folder_files(folder)` before `sp_client.fetch_subfolders(folder)`, while `SharepointClient.fetch_document_library_items` selects `["File/Name", "File/ServerRelativeUrl", "File/TimeCreated", "File/TimeLastModified"]` with `.expand(["File"])`, `SharepointClient.get_client` configures host-scoped `.with_cookies(...).with_auto_retry()` and `HttpxTransport()`, and `SharepointClient.get_client_from_url` matches `r"/(sites|teams|s|personal)/([^/]+)"` case-insensitively (mapping `/s/<name>` to `{base_url}/sites/<name}` and `/(sites|teams|personal)/<name>` to `{base_url}{path_match.group(0)}`)

#### Scenario: Skipping dead or expired SharePoint guest and direct links returning odata.null
- **WHEN** `await SharepointClient.load_entity(entity, ctx)` encounters `TypeError` because an `odata.null` guest URL response left `entity.resource_url` as `None`, or `await SharepointApiAdapter.list_url_content` receives a `Folder` or `File` where `not entity.name and not entity.server_relative_url`
- **THEN** `SharepointClient.load_entity` suppresses `TypeError` inside the coroutine passed to `_await_query` so `async with self.rate_limiter:` exits cleanly (`exc_type is None`) and stamps `_next_allowed` without any separate `asyncio.sleep` call (while translating `ClientRequestException` / `httpx.HTTPError` per `_await_query`), and `SharepointApiAdapter.list_url_content` returns `[]`

#### Scenario: Retrying SharePoint HTTP 429 and 503 with Retry-After backoff and re-raising on exhaustion
- **WHEN** `SharepointClient.get_client(site_url)` creates a `ClientContext` and `load_entity` executes a query
- **THEN** `get_client` chains host-scoped `.with_cookies(...).with_auto_retry()` and `ctx.pending_request().with_async_transport(self._transport)`, and `load_entity` awaits `ctx.execute_query_with_incremental_retry_async()` (`office365-rest-python-client` `v3.3.1` handles transient `429`/`503` retries and `Retry-After` headers natively)

### Requirement: ASCII compatibility and edge-case hardening in safe_filename
Per ADR-0002, `safe_filename(s, replacement=" ", max_len=100)` SHALL preserve ASCII NFKD normalization for top-level `Course` directories while checking `WINDOWS_RESERVED` against the stem before extensions and stripping trailing `[ .]+$` after `max_len` truncation. Verified at the `domain.path_utils` seam.

#### Scenario: Preserving ASCII course compatibility while fixing reserved stems and trailing dots
- **WHEN** `safe_filename` receives `"CON.txt"`, `"Lección 1: Diseño"`, or `"a" * 98 + "...b"` with `max_len=100`
- **THEN** it returns `"_CON.txt"`, `"Leccion 1 Diseno"`, and `"a" * 98` (with no trailing dot after truncation and length `<= 100`)

### Requirement: UTF-8 and extension-preserving segment sanitization in safe_path_segment
Per ADR-0002, `safe_path_segment(s, replacement=" ", max_len=100)` SHALL preserve UTF-8 accents and short file extensions (`1–15` characters after the last `.` with no whitespace) for `CourseSection`, `CourseModule`, and file names while stripping `<>:"/\|?*`, control characters `\x00-\x1F`/`\x7F`, `.`/`..`, post-truncation `[ .]+$`, and `WINDOWS_RESERVED` stems, and `safe_suffixed_segment(prefix, suffix, *, max_len=100)` SHALL truncate `prefix` directly within `max_len - len(suffix)` without letting `preserve_extension` truncate `suffix` or strip counters. Verified at the `domain.path_utils` seam.

#### Scenario: Preserving UTF-8 and extensions while making nested segments OS-safe
- **WHEN** `safe_path_segment` receives `"Lección 1: Diseño/Guía?.pdf"`, `"CON.txt"`, `".."`, or `"a" * 110 + ".mp4"` with `max_len=100`
- **THEN** it returns `"Lección 1 Diseño Guía.pdf"`, `"_CON.txt"`, `"untitled"`, and `"a" * 96 + ".mp4"` (length `<= 100`, UTF-8 and extension intact, no forbidden characters or trailing dots/spaces)

#### Scenario: Ignoring fake long or spaced extensions and preserving bounded suffixes
- **WHEN** `safe_path_segment` receives `"Publishing, M. (2007. " + "x" * 100` (`max_len=100`), or `safe_suffixed_segment("1", " (2)." + "x" * 98, max_len=100)` is called
- **THEN** `safe_path_segment` truncates to the 100-character prefix without chopping `"Publishing, M"` down to preserve a multi-word or `> 15`-character tail, and `safe_suffixed_segment` returns a segment of length `<= 100` without dropping `" (2)"`

### Requirement: Traversal-safe path containment in Content.in_folder
`Content.in_folder(folder)` in `src/idat_sync/domain/content.py` SHALL fail closed with `ValueError` whenever `self.path` is anchored/absolute (`is_absolute()` or non-empty `.anchor`) or contains `..` in `.parts`, or whenever `folder` contains `..` in `.parts`, ensuring relative paths MUST NOT escape `course_dir`. Verified at the `Content.in_folder` seam.

#### Scenario: Rejecting anchored paths and parent traversal segments
- **WHEN** `Content(Path("/etc/passwd"), 0).in_folder("Course")`, `Content(Path("../secret.txt"), 0).in_folder("")`, or `Content(Path("file.pdf"), 0).in_folder("../outside")` is called
- **THEN** each call raises `ValueError` instead of discarding `folder` or resolving above `course_dir`

#### Scenario: Allowing an absolute base course directory with safe relative content paths
- **WHEN** `Content(Path("file.pdf"), 0).in_folder(Path("/tmp/Course"))` is called
- **THEN** it returns a `Content` whose `path` equals `Path("/tmp/Course/file.pdf")`

### Requirement: Credentials expiration mapping in Moodle, SharePoint, and recording layers
`MoodleClient.call_ws`, `MoodleClient.download_file`, `SharepointClient.create` (and `SharepointClient.search_for_recordings` when `self.search_client is None`), `SharepointClient._await_query`, and `RecordingDownloader.download` SHALL map Moodle HTTP `401`/`403`, Moodle `errorcode == "invalidtoken"`, SharePoint `get_personal_site()` HTTP `401`/`403` or empty `personal_site.url`, uninitialized `self.search_client is None`, and recording HTTP `401`/`403` into `CredentialsExpiredError`, and SHALL translate all non-auth HTTP, WS, SDK, JSON, and `yt-dlp` failures (`MoodleClient.call_ws` Moodle `"exception"` dicts, `httpx.HTTPStatusError` without MDN URLs, `httpx.RequestError`, JSON `ValueError`; `MoodleClient.download_file` non-auth `httpx.HTTPStatusError`/`httpx.RequestError`; `SharepointClient._await_query` non-auth `ClientRequestException` and `httpx.HTTPError`; and `RecordingDownloader.download` non-auth `yt_dlp.utils.DownloadError`) into `RemoteServiceError`. Verified at the `MoodleClient`, `SharepointClient`, and `RecordingDownloader` seams.

#### Scenario: Mapping Moodle invalidtoken and HTTP 401 or 403 to CredentialsExpiredError
- **WHEN** `await MoodleClient.call_ws` receives `{"exception": "moodle_exception", "errorcode": "invalidtoken", ...}` or HTTP `401`/`403` vs `{"exception": "moodle_exception", "errorcode": "dmlreadexception", ...}`, HTTP `500`, `httpx.RequestError`, or invalid JSON, or `await MoodleClient.download_file` receives HTTP `401`/`403` vs `404`/`500` or `httpx.RequestError`
- **THEN** auth failures raise `CredentialsExpiredError` (which subclasses `IDATSyncError` and not `RuntimeError`), while non-auth Moodle WS, HTTP status, network, and JSON errors raise `RemoteServiceError` (stripping `httpx`'s MDN footer in `call_ws` and stripping `wstoken`/`token` params with `from None` in `download_file`)

#### Scenario: Mapping SharePoint and recording auth failures to CredentialsExpiredError
- **WHEN** `await SharepointClient.create(...)` observes empty `personal_site.url` or `ClientRequestException` with HTTP `401`/`403` from `get_personal_site().execute_query_async()`, `await client.search_for_recordings(...)` is called when `client.search_client is None`, `SharepointClient._await_query` catches non-auth `ClientRequestException` or `httpx.HTTPError`, or `await RecordingDownloader.download` fails with a `401`/`403` vs non-auth `DownloadError`
- **THEN** auth failures raise `CredentialsExpiredError` and non-auth SharePoint SDK/HTTP and `yt-dlp` errors raise `RemoteServiceError(...) from exc`

### Requirement: Per-item failure isolation and early credential abort in TaskOrchestrator
`src/idat_sync/application/task_orchestrator.py` SHALL define `TaskChannel(groups: Sequence[Sequence[Downloader]])` and SHALL NOT define `TaskOrchestrator` or `_default_run_task`, and SHALL NOT import `idat_sync.application.events` or `threading`. `TaskChannel` SHALL own one unbounded `asyncio.Queue[DownloadTask | None]` per group in `groups` and expose `enqueue(self, task: DownloadTask) -> None` (routing by `task.downloader` and raising `ValueError` for an unregistered downloader), `close(self) -> None` (idempotently pushing `None` sentinels into every group queue so workers drain remaining tasks and exit), and `create_workers(self, run_task: Callable[[DownloadTask], Awaitable[None]]) -> list[Coroutine[object, object, None]]` (requiring `run_task` as a mandatory parameter and returning one sequential FIFO worker coroutine per group awaiting `run_task(task)` until receiving `None`). Verified at the `TaskChannel` (`src/idat_sync/application/task_orchestrator.py`) seam.

#### Scenario: Continuing remaining tasks after a single-item download failure
- **WHEN** `channel = TaskChannel([[dl_a, dl_b], [dl_c]])` starts `create_workers(run_task)` concurrently with a producer calling `channel.enqueue(...)` for `dl_a`, `dl_b`, and `dl_c` followed by `channel.close()` (including repeated `channel.close()` calls), and `task_orchestrator` module attributes and `create_workers()` without `run_task` are inspected
- **THEN** `dl_a` and `dl_b` tasks execute sequentially in FIFO order inside the first group worker while `dl_c` executes concurrently in the second group worker, repeated `channel.close()` calls are safe no-ops, `hasattr(task_orchestrator_mod, "TaskOrchestrator")` and `hasattr(task_orchestrator_mod, "_default_run_task")` are `False`, and calling `channel.create_workers()` without `run_task` raises `TypeError`

#### Scenario: Aborting all remaining tasks on CredentialsExpiredError
- **WHEN** `channel.enqueue(task)` is called with a `Downloader` absent from `groups`, or `run_task` raises an unhandled exception (such as `CredentialsExpiredError`) inside a worker coroutine returned by `channel.create_workers(run_task)`
- **THEN** `enqueue` raises `ValueError` immediately, and an unhandled worker exception stops subsequent tasks in that group and propagates to the caller awaiting or gathering the workers

### Requirement: Per-course failure isolation and early credential abort in IDATSync
`IDATSync` in `src/idat_sync/application/sync_service.py` SHALL accept optional keyword-only `progress_interval: float = 0.15` (alongside existing constructor parameters and `closers`), expose `async def list_courses(self) -> list[Course]`, `async def sync_course(self, course: Course, course_dir: str | Path) -> AsyncIterator[SyncEvent]`, and `async def sync_courses(self, root_folder: str | Path, courses: Sequence[Course]) -> AsyncIterator[SyncEvent]` (without a `refresh` parameter), calling `log_sync_event(event)` before yielding each `SyncEvent`. `sync_course` SHALL emit `CourseSyncStarted(course, course_path)`, perform pre-stream setup unconditionally fetching fresh sections (`course.sections = await self.course_repository.get_course_sections(course.id)`, resetting `course.assignments = []`, calling `ensure_dir(course_path)`, `ensure_dir(recordings_folder)`, and `local_mtimes = self.file_system.scan_mtimes(course_path)`, catching `IDATSyncError` to emit `CourseSyncCompleted(course, exc)` and re-raise), then run discovery and group download workers concurrently inside `asyncio.TaskGroup`: running `course_repository.stream_course_content(course, course_path)`, `_consume_assignments()`, and `course_repository.get_recordings(course.name, recordings_folder)` concurrently. `_consume_assignments()` SHALL return immediately without calling the lazy assignments loader when `not course.has_assignment_modules()`; otherwise it SHALL await the loader (a per-call lazy wrapper around `self.course_repository.get_assignments` for standalone `sync_course`, or the shared per-run loader for `sync_courses`), call `course.apply_assignments(assignments)`, and stream `course_repository.stream_course_assignments(course, course_path)` into `_on_item`, isolating non-auth `RemoteServiceError` by logging it immediately at `logging.ERROR` and appending to `errors` while letting remaining discovery and active downloads complete (and propagating `CredentialsExpiredError` immediately). `sync_course` SHALL also isolate non-auth `RemoteServiceError` from `get_recordings` by logging it immediately at `logging.ERROR` and appending to `errors` while letting remaining discovery and active downloads complete, disambiguate every discovered item's `path` via `PathDisambiguator`, skip items where `download_manager.create_download_task(item)` is `None`, classify each item via `state = download_manager.classify_content(item, local_mtimes)`, emit `CourseFileDiscovered(course, item.path, state)` strictly before calling `channel.enqueue(task)` for non-`SYNCED` items, emit `CourseDiscoveryCompleted(course, synced_count, pending_count)` and call `channel.close()` once all three discovery sources finish, invoke each `task.download(on_progress=...)` with a per-task progress callback throttled via `time.monotonic()` to `self._progress_interval` seconds (always emitting the first progress callback immediately, and guarding with a `finished` flag set in `finally:` so late callbacks MUST NEVER enqueue `TaskDownloadProgress` after `TaskDownloadCompleted`, `TaskDownloadFailed`, or task cancellation), continue remaining tasks after per-task `(RemoteServiceError, FileSystemError)` (`TaskDownloadFailed`), cancel all discovery tasks and sibling group workers immediately on `CredentialsExpiredError` (unwrapping `CredentialsExpiredError` from `ExceptionGroup`, emitting `CourseSyncCompleted(course, exc)`, and re-raising), and finally yield `CourseSyncCompleted(course, errors[0] if errors else None)`. `sync_courses` SHALL remain sequential across `courses`, construct one per-run lazy once-loader around `self.course_repository.get_assignments` (which does not invoke `get_assignments` until first awaited, caches a successful `Assignments` result for subsequent courses in that run, and clears its cached task on exception so later courses can retry a transient failure), pass it into private `_sync_course`, compute each `Course` folder via `Path(root_folder) / safe_filename(course.name)`, abort remaining courses immediately on `CredentialsExpiredError`, and catch non-credential `IDATSyncError` per `Course` so later courses still sync. Verified at the `IDATSync` (`src/idat_sync/application/sync_service.py`) seam.

#### Scenario: Disambiguating case-insensitive and truncated leaf path collisions in get_course_remote_tree
- **WHEN** `[e async for e in IDATSync(...).sync_course(course, course_dir)]` receives streamed course and recording items containing three case-insensitively colliding paths (`"Course/Sec/Mod-[1]/Parte 1/guia.pdf"`, `"Course/Sec/Mod-[1]/parte 1/guia.pdf"`, `"Course/Sec/Mod-[1]/Parte 1/guia.pdf"`) or a second file whose 100-character name collides with an earlier file
- **THEN** `PathDisambiguator` keeps the first item's exact `path`, renames the second to `.../parte 1/guia (2).pdf` and the third to `.../Parte 1/guia (3).pdf` with every leaf segment `<= 100`, and emits distinct `CourseFileDiscovered` paths for all three

#### Scenario: Disambiguating long early-dot leaf path collisions without looping
- **WHEN** `[e async for e in IDATSync(...).sync_course(course, course_dir)]` receives two 100-character items named `"1." + "x" * 98` inside the same folder
- **THEN** the first item keeps its exact `path` and the second terminates immediately as a distinct path ending in `" (2)"` of length `<= 100`

#### Scenario: Overlapping discovery with downloads while guaranteeing FIFO event ordering
- **WHEN** `[e async for e in IDATSync(...).sync_course(course, course_dir)]` runs with a fast `StringContent` / `MoodleContent` stream, a slow SharePoint module, a slow assignment fetch, and `get_recordings`
- **THEN** `get_course_sections(course.id)` runs before `get_assignments()`, fast pending items begin downloading (`TaskDownloadStarted` / `TaskDownloadCompleted`) before `CourseDiscoveryCompleted` fires, and every `CourseFileDiscovered(course, path, state)` with `state != ContentSyncState.SYNCED` precedes `TaskDownloadStarted(path)` for that path

#### Scenario: Invalidating repository cache at the start of sync_courses
- **WHEN** `IDATSync.sync_courses(root_folder, [course_no_assign, course_a, course_b])` runs where `course_no_assign` has no `is_assignment` modules and `course_a` and `course_b` both have `is_assignment` modules
- **THEN** `sync_courses` does not call `invalidate_cache()`, `get_assignments()` is NOT called during `course_no_assign`, is awaited strictly after `get_course_sections(course_a.id)` during `course_a`, is reused without a second call during `course_b` without emitting duplicate assignment files, and if only `[course_no_assign]` is synced `get_assignments()` is never called at all

#### Scenario: Retrying transient assignment failure on subsequent courses while isolating RemoteServiceError
- **WHEN** `get_assignments()` raises a non-auth `RemoteServiceError` during `course_a` in `IDATSync.sync_courses(root_folder, [course_a, course_b])` and succeeds on `course_b`
- **THEN** during `course_a` the `RemoteServiceError` is logged at `logging.ERROR`, non-assignment content and recordings still discover and download to completion, `CourseSyncCompleted(course_a, exc)` reports the error, and during `course_b` `get_assignments()` is retried and succeeds so `course_b` completes with `CourseSyncCompleted(course_b, None)`

#### Scenario: Always fetching fresh sections without a refresh parameter
- **WHEN** `IDATSync.sync_course(course, course_dir)` runs on a `Course` with pre-existing `sections` and `assignments`, or `sync_courses` is called with `refresh=True`
- **THEN** `sync_course` unconditionally calls `get_course_sections(course.id)` to replace `course.sections` and resets `course.assignments`, and passing `refresh=True` to `sync_courses` raises `TypeError`

#### Scenario: Throttling TaskDownloadProgress per task and blocking late callbacks after finish
- **WHEN** a `DownloadTask` emits rapid `on_progress` updates during `IDATSync(..., progress_interval=0.15).sync_course(...)` at monotonic timestamps `t=10.00`, `10.05`, `10.10`, `10.16`, and a stale callback fires after `task.download(...)` has returned or been cancelled
- **THEN** the first update at `t=10.00` emits `TaskDownloadProgress` immediately, intermediate updates within `0.15s` (`10.05`, `10.10`) are suppressed, the update at `t=10.16` emits `TaskDownloadProgress`, every `TaskDownloadProgress(path, ...)` appears strictly between `TaskDownloadStarted(path)` and `TaskDownloadCompleted(path)`/`TaskDownloadFailed(path, ...)`, and any stale callback invoked after completion or cancellation emits nothing

#### Scenario: Isolating get_recordings RemoteServiceError mid-sync without aborting active downloads
- **WHEN** `course_repository.get_recordings` raises a non-auth `RemoteServiceError` during `IDATSync.sync_course` while `stream_course_content` items are being discovered and downloaded
- **THEN** the `RemoteServiceError` is logged immediately at `logging.ERROR`, remaining course content items still discover and download to completion, `CourseDiscoveryCompleted` is emitted, and `CourseSyncCompleted(course, exc)` reports the recorded error without cancelling active downloads

#### Scenario: Continuing remaining courses when one course fails
- **WHEN** `sync_course` raises a non-credential `IDATSyncError` (such as `RemoteServiceError` or `FileSystemError` during pre-stream setup) on the first `Course` while a second `Course` in `courses` succeeds
- **THEN** `[e async for e in IDATSync.sync_courses(root_folder, [course1, course2])]` yields `CourseSyncCompleted(course1, exc)`, still synchronizes the second `Course` and yields `CourseSyncCompleted(course2, None)`, and finishes without raising

#### Scenario: Aborting remaining courses on CredentialsExpiredError
- **WHEN** discovery (`stream_course_content`, `_consume_assignments`, `stream_course_assignments`, or `get_recordings`) or a `DownloadTask` raises `CredentialsExpiredError` inside `IDATSync.sync_course` or `IDATSync.sync_courses(root_folder, [course1, course2])`
- **THEN** sibling discovery tasks and group download workers are cancelled immediately, `TaskDownloadFailed(task.path, exc)` (if raised by a task) and `CourseSyncCompleted(course1, exc)` are logged and yielded, subsequent courses in `courses` MUST NOT run, and `CredentialsExpiredError` propagates immediately to the caller

### Requirement: Developer CLI extraction scripts and gitignored local test artifacts
`scripts/login_cli.py` and `scripts/moodle_json.py` SHALL reside under `scripts/` (without root copies), and `.gitignore` SHALL list `all_courses_contents.json` and `session*.json`. `scripts/login_cli.py` SHALL catch `IDATSyncError as exc` around `asyncio.run(auth_service.login(username, password, _get_mfa_code))`, print `f"Login failed: {exc}"` to `sys.stderr`, and return exit status `1`, otherwise saving `Credentials` to `config.session_file`. `scripts/moodle_json.py` SHALL define `async def main() -> int` invoked via `asyncio.run(main())`, loading `Credentials` from `JsonCredentialStore(config.session_file)` when present or prompting for `Username:` and `Password:` and awaiting `MoodleTokenAdapter(MoodleTokenClient(config.moodle_base_url)).fetch_token(username, password)` (catching `IDATSyncError as exc`, printing `f"Login failed: {exc}"` to `sys.stderr`, and returning `None` so `main()` exits with status `1`) before running `async with MoodleClient(token, base_url=config.moodle_base_url, rate_limiter=AsyncRateLimiter(config.request_delay)) as client:` to await `client.fetch_enrolled_courses()`, `client.fetch_assignments()`, and `client.fetch_course_contents(int(course["id"]))` and write `Path("./all_courses_contents.json")`. Verified at the `scripts/login_cli.py`, `scripts/moodle_json.py`, and `.gitignore` seams.

#### Scenario: Extracting courses, contents, and assignments to all_courses_contents.json
- **WHEN** `scripts/moodle_json.py` runs (reusing `Credentials` from `JsonCredentialStore(config.session_file)` when present, or prompting for `Username:` and `Password:` and awaiting `MoodleTokenAdapter.fetch_token(username, password)` when absent)
- **THEN** it obtains a token (or catches `IDATSyncError` and returns exit code `1` on rejected credentials or remote service error), enters `async with MoodleClient(token, base_url=config.moodle_base_url, rate_limiter=AsyncRateLimiter(config.request_delay)) as client:` (closing `client` on exit), awaits `fetch_enrolled_courses()`, `fetch_assignments()` (indexed by `int(course["id"])`), and `fetch_course_contents(int(course["id"]))`, and writes UTF-8 JSON (`indent=2, ensure_ascii=False`) with exact keys `{"course": course, "contents": ..., "assignments": ...}` per course directly to `Path("./all_courses_contents.json")` without dumping JSON to stdout

#### Scenario: Keeping extracted curriculum and Credentials files gitignored
- **WHEN** `.gitignore` and the repository layout are inspected or `scripts/login_cli.py` catches `IDATSyncError` from `auth_service.login(...)`
- **THEN** `.gitignore` contains `all_courses_contents.json` and `session*.json`, `scripts/login_cli.py` prints `f"Login failed: {exc}"` to `sys.stderr` and returns exit status `1`, and root `login_cli.py` and `moodle_json.py` do not exist

### Requirement: Conditional real-data offline fixture and live Credentials smoke testing
`tests/test_real_data.py` SHALL define `TestRealCourseContentsFixture` and `TestLiveCredentialsIntegration` guarded by `@unittest.skipUnless` on `./all_courses_contents.json` and `./session.json`, with zero hardcoded course IDs, teacher names, or share tokens, executing async repository, client, adapter, and downloader methods on `asyncio`. Verified at the `MoodleAdapter`, `SharepointApiAdapter`, `CourseRepository`, `domain.course`, `domain.sync`, `domain.path_utils`, `JsonCredentialStore`, and `MoodleDownloader` seams.

#### Scenario: Running offline fixture tests against all_courses_contents.json
- **WHEN** `TestRealCourseContentsFixture` runs with `./all_courses_contents.json` present (or skips via `@unittest.skipUnless(Path("./all_courses_contents.json").is_file(), "Requires ./all_courses_contents.json")` when absent)
- **THEN** it feeds `"course"`, `"contents"`, and `"assignments"` (defaulting missing `"assignments"` to `[]`) through `await CourseRepository.list_courses()`, `await CourseRepository.get_course_sections(course.id)`, `await CourseRepository.get_assignments()`, `course.apply_assignments(assignments)`, `CourseRepository.stream_course_content(course, course_dir)`, and `CourseRepository.stream_course_assignments(course, course_dir)`, verifies `get_in_progress_course_ids(courses)` is non-empty, verifies every emitted item is a domain `Content` (`StringContent`, `MoodleContent`, or `SharepointContent`) safely inside its `course_dir`, verifies `"modname": "assign"` modules with matching `"assignments"` emit `-[id]-intro.html` `StringContent` items and `introattachments` `ModuleContent` items, verifies both `sharepoint_host` and `sharepoint_personal_host` URLs route to `SharepointApiAdapter`, verifies `PathDisambiguator` yields unique case-insensitive paths, and verifies `classify_content(item, {}) is ContentSyncState.NEW` for every resolved item

#### Scenario: Running live Credentials smoke tests against session.json and all_courses_contents.json
- **WHEN** `TestLiveCredentialsIntegration` runs with both `./all_courses_contents.json` and `./session.json` present (or skips via `@unittest.skipUnless(Path("./all_courses_contents.json").is_file() and Path("./session.json").is_file(), "Requires ./all_courses_contents.json and ./session.json")` when absent or when `JsonCredentialStore(Path("./session.json")).load()` returns `None`)
- **THEN** it initializes `MoodleClient` and `await SharepointClient.create(...)` with `rate_limiter=AsyncRateLimiter(0.0)`, dynamically discovers the first matching URL from `./all_courses_contents.json` for each category (1 Moodle `/pluginfile.php/` URL, 1 `:b:` guest file URL on `sharepoint_host`, 1 `:f:` guest folder URL on `sharepoint_host`, 1 direct link with `uniqueid=`/`sourcedoc=` on `sharepoint_host`, and 1 `:b:` guest file URL on `sharepoint_personal_host`), downloads the Moodle file into a `tempfile.TemporaryDirectory()` via `await MoodleDownloader.download` verifying a non-empty file on disk, and resolves the 4 SharePoint URLs via `await SharepointApiAdapter.list_url_content` into non-empty `list[SharepointContent]` (failing immediately if `CredentialsExpiredError` is raised)

### Requirement: Academic term category and in-progress course detection
`Course` in `src/idat_sync/domain/course.py` SHALL define `category: str = ""`, `section_code: str = ""`, and a read-only `title` property returning `self.name.strip()` with any leading `self.category.strip()` followed by whitespace removed (case-insensitively, falling back to `self.name.strip()` if nothing remains), `get_course_term(course: Course) -> str` SHALL parse `r"(\d{4})-(I{1,3}|IV)([A-Z]?)$"` from `course.category.strip()` (falling back to the first whitespace token of `course.name`) and return the normalized term label `f"{year}-{roman}{suffix}"` (or `"Other"` when no valid term token matches), and `get_in_progress_course_ids(courses: Sequence[Course]) -> set[int]` SHALL rank parsed terms by `(int(year), roman_value, suffix)` where `I=1, II=2, III=3, IV=4` and `"" < "A" < "B"`, and return `id`s matching the maximum term (`set()` if none match). Verified at the `domain.course` (`src/idat_sync/domain/course.py`) seam.

#### Scenario: Ranking academic terms across categories and split sections
- **WHEN** `get_in_progress_course_ids` and `get_course_term` receive courses with categories `"I.01.2025-IIA"`, `"I.03.2025-IIA"`, `"II.01.2025-III"`, `"III.01.2026-I"`, `"III.01.2026-II"`, and `"IV.01.2026-III"`
- **THEN** `get_course_term` returns `"2025-IIA"` for both `"I.01.2025-IIA"` and `"I.03.2025-IIA"` and `"2026-III"` for `"IV.01.2026-III"`, and `get_in_progress_course_ids` returns the set of `id`s belonging to `"IV.01.2026-III"` (or both `"I.01.2025-IIA"` and `"I.03.2025-IIA"` when `"2025-IIA"` is the highest term)

#### Scenario: Deriving Course.title without stripping partial prefixes or mutating Course.name
- **WHEN** `Course` instances are constructed for `("IV.01.2026-III DESARROLLO DE LOS COMPONENTES DEL NEGOCIO", category="IV.01.2026-III")`, `("IV.01.2026-IIIA Algebra", category="IV.01.2026-III")`, `("IV.01.2026-III", category="IV.01.2026-III")`, and `("Matemática I", category="")`
- **THEN** `.title` returns `"DESARROLLO DE LOS COMPONENTES DEL NEGOCIO"`, `"IV.01.2026-IIIA Algebra"`, `"IV.01.2026-III"`, and `"Matemática I"` respectively while `.name` remains unchanged

#### Scenario: Falling back to course name prefix or returning empty set when no term matches
- **WHEN** `get_course_term` and `get_in_progress_course_ids` receive courses with empty `category` and `name="IV.01.2026-III PATRONES"`, or courses where neither `category` nor `name` contains a valid `<YEAR>-<ROMAN><SUFFIX>` token
- **THEN** `get_course_term` returns `"2026-III"` in the first case and `"Other"` in the second case, while `get_in_progress_course_ids` extracts `(2026, 3, "")` from the leading token of `name` in the first case and returns `set()` in the second case

### Requirement: Assignment and Assignments domain models and course application
`src/idat_sync/domain/course.py` SHALL define `Assignment(id, module_id, course_id, name, inline_contents, contents)` and read-only `Assignments` with `for_course(course_id)` and `for_module(course_id, module_id)`. `CourseModule` SHALL define `is_assignment: bool = False` and `assignment: Assignment | None = None`. `Course` SHALL define `assignments: list[Assignment]`, `has_assignment_modules() -> bool`, and `apply_assignments(assignments: Assignments) -> None`. Verified at `domain.course`.

#### Scenario: Querying Assignments by course and module
- **WHEN** `Assignments` is constructed with `Assignment` items across multiple courses and queried via `for_course(course_id)` and `for_module(course_id, module_id)`
- **THEN** `for_course(course_id)` returns all `Assignment` items matching `course_id` (or `[]` when absent), and `for_module(course_id, module_id)` returns the matching `Assignment` (or `None` when absent)

#### Scenario: Applying Assignments onto Course and matching CourseModule items
- **WHEN** `course.apply_assignments(assignments)` is called on a `Course` containing an `is_assignment=True` `CourseModule` with a matching `Assignment`, an `is_assignment=True` `CourseModule` with no matching `Assignment`, a non-assignment `CourseModule`, and an extra `Assignment` for `course.id` whose `module_id` is absent from `course.sections`
- **THEN** `course.assignments` is set to `assignments.for_course(course.id)` (including the unmatched assignment), the matched `is_assignment` module has `module.assignment`, `module.inline_contents`, and `module.contents` populated idempotently, the unmatched `is_assignment` module stays `assignment=None` with empty `inline_contents`/`contents`, and non-assignment modules remain untouched

### Requirement: Stateless course section and assignment gateway
`MoodleAdapter`, `CourseGateway`, and `CourseRepository` SHALL be stateless and define `list_courses() -> list[Course]`, `get_course_sections(course_id: int) -> list[CourseSection]`, and `get_assignments() -> Assignments`. `populate_course_sections`, `invalidate_cache`, `_assignments_cache`, `_get_assignments_by_course`, `get_courses_with_contents`, `get_courses`, and `get_all_courses_contents` MUST NOT exist. Verified at `MoodleAdapter` and `CourseRepository`.

#### Scenario: Listing courses with categories without fetching sections or assignments
- **WHEN** `await MoodleAdapter.list_courses()` or `await CourseRepository.list_courses()` is called
- **THEN** `MoodleClient.fetch_enrolled_courses()` is awaited once, `fetch_assignments` and `fetch_course_contents` are not called, and each returned `Course` has `id`, `name`, `category`, `sections == []`, and `assignments == []`

#### Scenario: Fetching sections and assignments independently on stateless MoodleAdapter
- **WHEN** `await MoodleAdapter.get_course_sections(course_id)` and `await MoodleAdapter.get_assignments()` are called twice sequentially and `MoodleAdapter`, `CourseGateway`, and `CourseRepository` attributes are inspected
- **THEN** each `get_course_sections(course_id)` awaits `MoodleClient.fetch_course_contents(course_id)` without calling `fetch_assignments()`, each `get_assignments()` awaits `MoodleClient.fetch_assignments()` directly with no adapter-level caching, and `populate_course_sections`, `invalidate_cache`, `_assignments_cache`, `_get_assignments_by_course`, `get_courses_with_contents`, `get_courses`, and `get_all_courses_contents` do not exist

### Requirement: Structured sync progress reporting and actionable file filtering
`src/idat_sync/application/events.py` SHALL define frozen dataclasses `CourseSyncStarted(course: Course, course_dir: Path)`, `CourseRefreshStarted(course: Course, course_dir: Path)`, `CourseFileDiscovered(course: Course, path: Path, state: ContentSyncState)`, `CourseDiscoveryCompleted(course: Course, synced_count: int, pending_count: int)`, `TaskDownloadStarted(path: Path)`, `TaskDownloadProgress(path: Path, downloaded: int, total: int | None = None)`, `TaskDownloadCompleted(path: Path)`, `TaskDownloadFailed(path: Path, error: IDATSyncError)`, `CourseSyncCompleted(course: Course, error: IDATSyncError | None = None)`, and `CourseRefreshCompleted(course: Course, error: IDATSyncError | None = None)`, type alias `SyncEvent`, and `log_sync_event(event: SyncEvent) -> None` logging `CourseFileDiscovered` at `logging.DEBUG`, remaining silent (no log record emitted) on `TaskDownloadProgress`, logging `CourseSyncStarted`, `CourseRefreshStarted`, `CourseDiscoveryCompleted` (`"Course '%s': %d synced, %d pending."`), `TaskDownloadStarted`, `TaskDownloadCompleted`, `CourseSyncCompleted(course, None)`, and `CourseRefreshCompleted(course, None)` at `logging.INFO`, and logging `TaskDownloadFailed`, `CourseSyncCompleted` with non-`None` `error`, and `CourseRefreshCompleted` with non-`None` `error` at `logging.ERROR` on `logging.getLogger("idat_sync")`. `IDATSync.sync_course` SHALL call `log_sync_event(event)` before yielding each `SyncEvent`, filter out non-downloadable items (such as empty `StringContent` items rejected by `StringDownloader.can_handle`) before emitting `CourseFileDiscovered` or counting them in `CourseDiscoveryCompleted`, and pass `errors[0] if errors else None` into `CourseSyncCompleted`. Verified at the `idat_sync.application.events` (`src/idat_sync/application/events.py`) and `IDATSync` (`src/idat_sync/application/sync_service.py`) seams.

#### Scenario: Filtering non-downloadable empty StringContent items from reported course files
- **WHEN** `[e async for e in IDATSync(...).sync_course(course, course_dir)]` runs on a course containing a synced file, a downloadable missing new file, an outdated file, and an empty `StringContent` summary rejected by `StringDownloader.can_handle`
- **THEN** the yielded events include `CourseSyncStarted(course, Path(course_dir))`, `CourseFileDiscovered(course, synced_file, ContentSyncState.SYNCED)`, `CourseFileDiscovered(course, missing_file, ContentSyncState.NEW)`, `CourseFileDiscovered(course, outdated_file, ContentSyncState.OUTDATED)` (excluding the empty `StringContent` path), `CourseDiscoveryCompleted(course, 1, 2)`, `TaskDownloadStarted`, any throttled `TaskDownloadProgress`, `TaskDownloadCompleted`, and `CourseSyncCompleted(course, None)`

#### Scenario: Reporting task failure and course error to SyncProgressPort
- **WHEN** a `DownloadTask` raises a non-credential `IDATSyncError` (such as `RemoteServiceError` or `FileSystemError`) during `IDATSync.sync_course`, or `log_sync_event` is invoked across all `SyncEvent` variants including `TaskDownloadProgress(path, 512, 1024)`
- **THEN** `TaskDownloadFailed(task.path, exc)` and `CourseSyncCompleted(course, exc)` are logged via `log_sync_event` at `logging.ERROR` and yielded from the async generator, remaining tasks still execute, `TaskDownloadProgress` emits zero log records, and `log_sync_event` logs `CourseFileDiscovered` at `logging.DEBUG` and `CourseSyncStarted`, `CourseRefreshStarted`, `CourseDiscoveryCompleted`, `TaskDownloadStarted`, `TaskDownloadCompleted`, `CourseSyncCompleted(course, None)`, and `CourseRefreshCompleted(course, None)` at `logging.INFO` on `logging.getLogger("idat_sync")`

#### Scenario: Logging refresh lifecycle events at INFO and ERROR levels
- **WHEN** `log_sync_event` is invoked with `CourseRefreshStarted(course, course_dir)`, `CourseRefreshCompleted(course, None)`, and `CourseRefreshCompleted(course, RemoteServiceError("timeout"))`
- **THEN** `CourseRefreshStarted` and `CourseRefreshCompleted(course, None)` log at `logging.INFO` and `CourseRefreshCompleted` with a non-`None` error logs at `logging.ERROR` on `logging.getLogger("idat_sync")`

### Requirement: Treeview course selection UI and ProgressInterceptor removal
`src/idat_sync/ui/app.py` MUST NOT define `ProgressInterceptor` and MUST NOT reassign `sys.stdout` or `sys.stderr`, and `idat_sync.main.main()` SHALL invoke `configure_logging(config.log_file)`. `MainApp` SHALL create desktop windows with default size `width=1100, height=720`, expose `push_progress(self, payload: dict[str, Any]) -> None` (calling `window.evaluate_js(f"window.__onFileProgress({json.dumps(payload)})")` when `window` is attached) alongside `push_state()`, and expose `_JsApi` methods `get_state`, `login`, `submit_mfa`, `cancel_mfa`, `browse_folder`, `select_in_progress`, `select_all`, `clear_selection`, `toggle_course`, `toggle_term`, `sync`, `sync_course`, `cancel_sync`, `retry_load`, and `logout`. `SyncFrame` in `src/idat_sync/ui/sync_frame.py` MUST NOT define `output_text`, `_TreeProgressListener`, `progress_queue`, `update_progress`, `exit`, or `_queue_error`, and MUST NOT call `loop.call_soon_threadsafe` or `asyncio.to_thread`. `SyncFrame` SHALL expose:
- `toggle_course(course_id: int)`, `toggle_term(term: str)` (tri-state: selects all courses in `term` if any are unselected, otherwise deselects all courses in `term`), `select_in_progress()`, `select_all()`, and `clear_selection()`,
- `do_sync()` synchronizing `selected_course_ids` (or falling back to `in_progress_ids` when `selected_course_ids` is empty, or all loaded courses when `in_progress_ids` is also empty) and `sync_course(course_id: int)` synchronizing a single course on demand (enabled whenever `not is_syncing` and `folder_path` is non-empty, even after prior sync completion), both single-job guarded via `_busy` and calling `idat_sync.sync_courses(path, targets)` without a `refresh` argument,
- `cancel_sync()` cancelling the active sync task cleanly via `asyncio.CancelledError` without closing `self.idat_sync`, reverting in-flight `Downloading` and queued `New`/`Outdated` rows back to their discovered `New`/`Outdated` state while preserving `Completed` and `Synced` rows, resetting `is_syncing` to `False`, and setting `self.status = "Sync cancelled."`,
- `retry_load()` re-running `load_idat_sync(self.credentials)` when startup loading failed (`not courses_loaded and not is_syncing`),
- `to_dict()` returning `view`, `folder_path`, `status`, `error`, `auth_expired`, `courses_loaded`, `is_syncing`, `can_sync`, `courses`, and `activity`.
On `TaskDownloadFailed(path, error)`, `SyncFrame` SHALL record `format_ui_error(error)` (without a per-row log-file hint) on the failed file row in `CourseTree`. When `sync_courses` completes with at least one `CourseSyncCompleted(..., error != None)`, `SyncFrame` SHALL set `self.status = "Sync completed with errors."` and set `self.error` to `f"{failed_count} {'file' if failed_count == 1 else 'files'} failed to download. Check {self.config.log_file.name} for details."` when `failed_count > 0` in `self.course_tree.activity_to_dict()`, or `f"{format_ui_error(first_error)}. Check {self.config.log_file.name} for details."` when `failed_count == 0`. `CourseTree` in `src/idat_sync/ui/course_tree.py` SHALL assign each course its parsed `term` (`get_course_term(course)`) and `in_progress` flag (ordering courses newest-term-first with in-progress courses first), assign each file node a stable unique `id` (`f"file:{course_id}:{rel.as_posix()}"`), represent file statuses via `RowStatus` (`IDLE`, `QUEUED`, `FETCHING`, `FETCHING_AND_SYNCING`, `SYNCING`, `SYNCED`, `NEW`, `OUTDATED`, `DOWNLOADING`, `COMPLETED`, `FAILED`), record `error: str` on failed files, compute smoothed `speed_bps` and `percent` (clamped to `0..99` while `DOWNLOADING` when `total > 0`, `None` when `total is None`, and `100` when `SYNCED` or `COMPLETED`) in pure Python via `set_file_progress(path, downloaded, total) -> dict[str, Any] | None`, revert in-flight/queued rows on `cancel_sync()`, and expose `activity_to_dict()` (reporting `total_pending`, `completed`, `skipped`, `failed_count`, `percent`, `downloading`, `queued`, `finished`, and `failed` lists). On `TaskDownloadProgress`, `SyncFrame` SHALL update `CourseTree.set_file_progress(...)` and call `self.app.push_progress(payload)` WITHOUT triggering a full `push_state()`. `frontend/` SHALL compile a Vite + SolidJS (`createStore` + `reconcile`) + Tailwind CSS + `vite-plugin-singlefile` bundle into `src/idat_sync/ui/index.html` per ADR-0008 implementing the responsive desktop (`>= 960px`) and mobile (`< 960px`) `CourseSync` UI with:
- native pywebview window chrome, offline system fonts, light/dark theme toggle, streamlined Login + 6-digit MFA, and empty-folder onboarding (ephemeral `folder_path`),
- a full-width top `.pathbar` (`grid-column: 1 / -1` on desktop `>= 960px`) that wraps into two compact rows on narrow screens (`< 640px`) and stays a single horizontal row on `>= 640px`, placing the `Courses` toggle button (with `selected/total` pill badge) on the left, `Local folder` path + `Change` in the center, and the `Activity` toggle button (with live count badge when active/pending/failed `> 0` and active state when open), theme toggle, and Sign out on the right,
- a toggleable Course Sidebar (`<nav class="courses">`) that starts open as a collapsible `280px` left column on desktop (`>= 960px`) and starts closed as a slide-over left drawer (`width: min(85vw, 300px)`) with a backdrop scrim on mobile (`< 960px`, auto-closing when a `Course` is selected and mutually exclusive with the mobile `ActivityPanel` bottom sheet),
- zero conditional `.selbar` and zero duplicate `.ctog` elements (`Sidebar.tsx` and `src/idat_sync/ui/index.html` MUST NOT render `.selbar` or `.ctog`), using a permanent fixed-height sidebar header (`.chd`) with `Courses by term`, `selected/total` pill badge, `Active term` · `Clear` (`disabled` when `0` courses are selected or while `is_syncing`), and a mobile `[x]` close button so checking or unchecking courses causes zero vertical layout shift,
- parsed-term sidebar grouping (newest expanded, older collapsed) with tri-state term & course checkboxes, recursive collapsible folders with automatic single-child `Parent › Child` collapsing, file extension badges, and filter chips (including conditional `Failed`),
- a toggleable `ActivityPanel` (`<aside class="act">`) that starts closed on launch, auto-opens once when `is_syncing` transitions `false -> true` on desktop (`>= 960px`) while respecting manual dismissal during that sync run, remains user-triggered on mobile (`< 960px`), can be toggled open or closed in all states (idle, syncing, completed, cancelled, error) via the `.pathbar` `Activity` button, clicking the `.syncbar` status area/chevron, or clicking `ActivityPanel`'s `[x]` close button (enabled on both desktop and mobile), and keeps `ActivityPanel` open on desktop (`>= 960px`) when jumping to a file (`onJumpToFile`) while closing the bottom sheet on mobile (`< 960px`),
- a full-width bottom `.syncbar` (`grid-column: 1 / -1` on desktop `>= 960px`) with single-line ellipsis truncation on `.sbt > b`, `white-space: nowrap` on `.sbt > span` (`N queued · M%`), a `Cancel` button while syncing (with no Pause/Resume control), errors surfaced in `.syncbar` / onboarding card (`Sign out` on `CredentialsExpiredError` and `Retry` on startup error) and `ActivityPanel` (`Failed` section + red pills), and clicking the `.syncbar` status area toggling `ActivityPanel` in all states.
Verified at the `MainApp` (`src/idat_sync/ui/app.py`), `idat_sync.main.main` (`src/idat_sync/main.py`), `CourseTree` (`src/idat_sync/ui/course_tree.py`), `SyncFrame` (`src/idat_sync/ui/sync_frame.py`), and `src/idat_sync/ui/index.html` seams.

#### Scenario: Ordering in-progress courses first and pre-selecting them on startup
- **WHEN** `await SyncFrame.load_idat_sync(credentials)` loads courses from `await idat_sync.list_courses()` across multiple terms (including split categories `"I.01.2025-IIA"` and `"I.03.2025-IIA"` plus `"IV.01.2026-III"`) and invokes `toggle_term("2025-IIA")` twice, `select_in_progress()`, and `clear_selection()`
- **THEN** `SyncFrame` delegates to `CourseTree` to order courses newest-term-first with `in_progress == True` and `checked == True` on the highest term (`"2026-III"`) and `term == "2025-IIA"` on both split courses, the first `toggle_term("2025-IIA")` selects all `"2025-IIA"` courses and the second deselects them, `can_sync` is `True` when `not is_syncing` and `folder_path` is non-empty, and `sync_course(course_id)` stays runnable whenever idle with `folder_path` set even after a prior sync completed

#### Scenario: Updating parent course and child file rows during sync
- **WHEN** `await SyncFrame.do_sync()` runs on target courses receiving `CourseSyncStarted`, `CourseFileDiscovered(..., ContentSyncState.SYNCED / NEW / OUTDATED)`, early `TaskDownloadStarted`/`TaskDownloadProgress(path, 500, 1000)`/`TaskDownloadProgress(path, 1000, 1000)`/`TaskDownloadCompleted` before `CourseDiscoveryCompleted`, indeterminate `TaskDownloadProgress(path2, 256, None)`, `CourseDiscoveryCompleted`, and `CourseSyncCompleted`
- **THEN** `hasattr(SyncFrame, "update_progress")` and `hasattr(SyncFrame, "exit")` are `False`, only target courses reset to `(RowStatus.QUEUED, "0%")` and are passed to `sync_courses(path, targets)` without a `refresh` keyword argument, `add_file` inserts nested folders and leaf file nodes with stable `id` (`New`/`Outdated`/`Synced`), each `TaskDownloadProgress` invokes `app.push_progress(payload)` without calling `app.push_state()` while clamping in-flight `percent` to `0..99` (`50`, `99` at `1000/1000`, `None` for indeterminate) and updating pure-Python `speed_bps` and `activity_to_dict()`, `finish_discovery` transitions the course to `(RowStatus.SYNCING, f"{int(done * 100 / total)}%")` (`"100%"` on an empty course), and `CourseSyncCompleted` marks `(RowStatus.COMPLETED, "100%")` or `(RowStatus.FAILED, current_progress)`

#### Scenario: Reporting completion error status in SyncFrame
- **WHEN** `await SyncFrame.do_sync()` finishes iterating `sync_courses` after `TaskDownloadFailed(path, FileSystemError("Failed to write 'C:\\a.pdf': disk full", operation="write"))` and `CourseSyncCompleted(course, error)` vs after a course-level `CourseSyncCompleted(course, RemoteServiceError("boom"))` with zero failed files vs when all had `error is None`, or when `load_idat_sync` fails on startup
- **THEN** `self.status` is `"Sync completed with errors."` when any course had an error and `"Sync done."` when all succeeded, failed file rows store `"Could not save file to disk"` (without raw paths or log-file hint) in `error` and appear in `activity["failed"]`, `self.error` is `f"1 file failed to download. Check {self.config.log_file.name} for details."` when 1 file failed (or `f"{n} files failed to download. Check {self.config.log_file.name} for details."` for multiple) and `f"Remote service error. Check {self.config.log_file.name} for details."` when zero files failed, and startup errors set the summarized `error` with log hint and `courses_loaded == False` so `retry_load()` retries initialization

#### Scenario: Clearing selected course sections on repeat Sync without recreating IDATSync
- **WHEN** `await SyncFrame.do_sync()` runs a second time on target courses while untargeted courses remain unselected
- **THEN** `IDATSync.sync_courses(path, target_courses)` is invoked with only the targeted courses (without a `refresh` argument), untargeted courses are untouched, and `create_sync_service` is not invoked again while `self.idat_sync` is already active

#### Scenario: Cancelling an active sync without closing IDATSync or losing completed files
- **WHEN** `SyncFrame.cancel_sync()` is triggered while `do_sync()` or `sync_course(course_id)` is downloading one file with another file still `New`/`Outdated` and one file already `Completed`
- **THEN** the active sync task is cancelled via `asyncio.CancelledError`, `self.idat_sync` remains non-`None` and unclosed for subsequent syncs, `is_syncing` resets to `False`, `status` becomes `"Sync cancelled."`, the completed file remains `RowStatus.COMPLETED` (`100%`), and the in-flight/queued files revert to their discovered `RowStatus.NEW` / `RowStatus.OUTDATED` state with `percent == 0`

#### Scenario: Bundling full-width sync bar, zero-shift sidebar header, and toggleable panels in index.html
- **WHEN** `src/idat_sync/ui/index.html` is built from `frontend/` and loaded via `load_ui_html()`
- **THEN** the self-contained HTML bundle contains zero `.selbar` or `.ctog` selectors/elements, spans `.pathbar` and `.syncbar` full-width (`grid-column: 1 / -1` on `>= 960px`) with single-line ellipsis on `.sbt > b` and `white-space: nowrap` on `.sbt > span`, wraps `.pathbar` on `< 640px`, provides fixed-height `.chd` selection controls (`Active term` and `Clear`) without conditional selection bars, and wires toggleable Course Sidebar and `ActivityPanel` controls across desktop (`>= 960px`) and mobile (`< 960px`) viewports in all sync states

### Requirement: Paginated enrolled-course retrieval in MoodleClient
`MoodleClient.fetch_enrolled_courses(self, classification: str = "all", limit: int = 100, offset: int = 0) -> list[dict]` SHALL page through `core_course_get_enrolled_courses_by_timeline_classification` from `offset` with page size `limit`, accumulating `courses` across advancing `nextoffset` values until `nextoffset` is absent, stops advancing, or a page is empty. Verified at `MoodleClient` (`src/idat_sync/infrastructure/moodle_client.py`).

#### Scenario: Returning single-page enrolled courses when nextoffset is absent
- **WHEN** `await MoodleClient.fetch_enrolled_courses()` receives `{"courses": [{"id": 101, "fullname": "Course 101"}]}` without `nextoffset`
- **THEN** `call_ws` is awaited once with `("core_course_get_enrolled_courses_by_timeline_classification", classification="all", limit=100, offset=0)` and returns `[{"id": 101, "fullname": "Course 101"}]`

#### Scenario: Fetching subsequent pages while nextoffset advances
- **WHEN** `await MoodleClient.fetch_enrolled_courses(classification="all", limit=2, offset=0)` receives `{"courses": [c1, c2], "nextoffset": 2}` on the first call, `{"courses": [c3], "nextoffset": 3}` on the second call, and `{"courses": [], "nextoffset": 3}` (or a payload omitting `nextoffset`) on the third call
- **THEN** `call_ws` is awaited across pages with advancing `offset` values (`0`, `2`, `3`) until an empty page or missing/non-advancing `nextoffset` stops pagination, returning `[c1, c2, c3]`

### Requirement: Pure per-item pending classification in domain.sync
`src/idat_sync/domain/sync.py` SHALL define `ContentSyncState(StrEnum)` with members `SYNCED = "Synced"`, `NEW = "New"`, and `OUTDATED = "Outdated"`, and `classify_content(content: Content, local_mtimes: Mapping[Path, int]) -> ContentSyncState` returning `ContentSyncState.NEW` purely in memory when `content.path not in local_mtimes`, `ContentSyncState.OUTDATED` when `content.last_modified > 0 and content.last_modified > local_mtimes[content.path]`, and `ContentSyncState.SYNCED` otherwise. `is_content_pending` MUST NOT exist in `domain/sync.py`. Verified at the `domain.sync` (`src/idat_sync/domain/sync.py`) seam.

#### Scenario: Classifying missing, outdated, and synced items purely in memory
- **WHEN** `classify_content(content, local_mtimes)` is called for a path absent from `local_mtimes`, a path with `content.last_modified > local_mtimes[path]` (`> 0`), and a path with `content.last_modified <= local_mtimes[path]` or `0`
- **THEN** it returns `ContentSyncState.NEW`, `ContentSyncState.OUTDATED`, and `ContentSyncState.SYNCED` respectively without performing disk I/O, and `hasattr(domain.sync, "is_content_pending")` is `False`

### Requirement: Streaming case-insensitive path disambiguation in PathDisambiguator
`PathDisambiguator` in `src/idat_sync/domain/path_utils.py` SHALL expose `disambiguate(path: Path) -> Path` keyed by `path.as_posix().casefold()` without importing `Content`. First occurrences SHALL stay unchanged; collisions SHALL rename the leaf via `split_extension` and `safe_suffixed_segment(stem, f" ({counter}){ext}")` from `counter = 2` (`<= 100` chars). Verified at `domain.path_utils`.

#### Scenario: Disambiguating case-insensitive and truncated leaf path collisions
- **WHEN** `PathDisambiguator().disambiguate(path)` receives `"Course/Sec/Mod-[1]/Parte 1/guia.pdf"`, `"Course/Sec/Mod-[1]/parte 1/guia.pdf"`, and `"Course/Sec/Mod-[1]/Parte 1/guia.pdf"`, or two 100-character filenames colliding in the same folder
- **THEN** the first keeps its exact `Path`, the second becomes `.../parte 1/guia (2).pdf`, the third becomes `.../Parte 1/guia (3).pdf`, and every leaf segment has length `<= 100`

#### Scenario: Disambiguating long early-dot leaf path collisions without looping
- **WHEN** `PathDisambiguator().disambiguate(path)` receives two 100-character paths whose leaf is `"1." + "x" * 98` in the same folder
- **THEN** the first keeps its exact `Path` and the second terminates immediately as a distinct path ending in `" (2)"` of length `<= 100`

### Requirement: User-friendly UI error summaries with raw error logging
`src/idat_sync/application/exceptions.py` (re-exported from `src/idat_sync/application/ports.py`, with zero third-party SDK imports) SHALL expose typed, optional keyword-only structured metadata attributes on `IDATSyncError` subclasses while keeping `str(exc)` as the full diagnostic message:
- `ServiceName = Literal["Moodle", "SharePoint"]`, `AuthFailureReason = Literal["credentials", "mfa", "timeout", "sharepoint"]`, and `FileSystemOperation = Literal["access", "write"]`.
- `AuthenticationError(message: str, *, reason: AuthFailureReason = "credentials")` storing `self.reason`.
- `CredentialsExpiredError(message: str, *, service: ServiceName | None = None)` storing `self.service`.
- `FileSystemError(message: str, *, operation: FileSystemOperation = "access")` storing `self.operation`.
- `RemoteServiceError(message: str, *, service: ServiceName | None = None, status_code: int | None = None, is_network: bool = False)` storing `self.service`, `self.status_code`, and `self.is_network`.
- `CredentialStoreError` and base `IDATSyncError` remain unchanged.

Infrastructure `raise` sites SHALL populate those domain/port facts without embedding English UI phrasing:
- `SharepointBrowserAuth` passes `reason="mfa"` on empty MFA code, `reason="timeout"` on `TimeoutError`, and `reason="sharepoint"` on generic browser authentication failures.
- `MoodleTokenClient` and `MoodleClient` pass `service="Moodle"` on all `CredentialsExpiredError` and `RemoteServiceError` raises, plus `status_code` on HTTP status errors and `is_network=True` on `httpx.RequestError`.
- `SharepointClient` passes `service="SharePoint"` on all `CredentialsExpiredError` and `RemoteServiceError` raises, plus `status_code` on `ClientRequestException` (when an integer HTTP status is present) / `httpx.HTTPStatusError`, and `is_network=True` on non-HTTP `httpx.HTTPError` and `TRANSIENT_TRANSPORT_EXCEPTIONS`.
- `downloaders.py` passes `operation="write"` on `_atomic_download` and recording write `OSError` (leaving directory creation and `LocalFileSystemAdapter` on default `operation="access"`), and `RecordingDownloader` passes `service="SharePoint"` on `CredentialsExpiredError` and `RemoteServiceError` plus `status_code=cause.code` on `urllib.error.HTTPError` and `is_network=True` on `urllib.error.URLError | TimeoutError`.

`src/idat_sync/ui/error_format.py` SHALL expose a pure-Python function `format_ui_error(exc: IDATSyncError) -> str` (importing only from standard library and `idat_sync.application.exceptions` / `idat_sync.application.ports`, with zero `idat_sync.infrastructure` imports) that maps every `IDATSyncError` subclass strictly from its exception class and structured attributes (NEVER inspecting `str(exc)` with regex or substring matching) to a concise English summary using `GLOSSARY.md` vocabulary (`Credentials`, never `Session`):
- `AuthenticationError`: `"Verification code is required"` for `reason == "mfa"`, `"Sign-in timed out — try again"` for `reason == "timeout"`, `"SharePoint sign-in failed — try again"` for `reason == "sharepoint"`, otherwise `"Sign-in failed — check your username and password"`.
- `CredentialsExpiredError`: `f"{exc.service} credentials expired — sign in again"` when `exc.service` is set, otherwise `"Credentials expired — sign in again"`.
- `CredentialStoreError`: `"Could not update stored credentials"`.
- `FileSystemError`: `"Could not save file to disk"` when `exc.operation == "write"`, otherwise `"Could not access local folder"`.
- `RemoteServiceError`: `f"{exc.service or 'Server'} error (HTTP {exc.status_code})"` when `exc.status_code is not None`; else `f"{exc.service or 'Network'} connection error"` when `exc.is_network` is `True`; else `f"{exc.service} error"` when `exc.service` is set; otherwise `"Remote service error"`.
- Base `IDATSyncError` fallback: `"Unexpected sync error"`.

All raw technical error strings SHALL continue to be logged in full to the configured log file without altering `domain/`, `application/events.py`, `application/sync_service.py`, `frontend/`, `src/idat_sync/ui/index.html`, or `log_sync_event`. Verified at the `idat_sync.application.exceptions`, `MoodleTokenClient`, `MoodleClient`, `SharepointClient`, `SharepointBrowserAuth`, `downloaders`, `idat_sync.ui.error_format`, `SyncFrame`, and `LoginFrame` seams.

#### Scenario: Summarizing RemoteServiceError from structured attributes without parsing raw text
- **WHEN** `format_ui_error` is called with `RemoteServiceError("SharePoint error: ('400', ...)", service="SharePoint", status_code=400)`, `RemoteServiceError("HTTP 500 ...", service="Moodle", status_code=500)`, `RemoteServiceError("HTTP 404 ...", status_code=404)`, `RemoteServiceError("SharePoint request failed", service="SharePoint", is_network=True)`, `RemoteServiceError("Network error", is_network=True)`, `RemoteServiceError("SharePoint error on file 500_lab.pdf", service="SharePoint")`, and `RemoteServiceError("ERROR: yt-dlp failure")`
- **THEN** it returns `"SharePoint error (HTTP 400)"`, `"Moodle error (HTTP 500)"`, `"Server error (HTTP 404)"`, `"SharePoint connection error"`, `"Network connection error"`, `"SharePoint error"` (ignoring `"500"` in the filename), and `"Remote service error"` respectively, containing no URLs or tuple syntax

#### Scenario: Summarizing AuthenticationError, CredentialsExpiredError, CredentialStoreError, FileSystemError, and base IDATSyncError from structured attributes
- **WHEN** `format_ui_error` is called with `AuthenticationError("MFA code is required", reason="mfa")`, `AuthenticationError("SharePoint sign-in timed out.", reason="timeout")`, `AuthenticationError("SharePoint browser authentication failed", reason="sharepoint")`, `AuthenticationError("Authentication failed: empty token or SharePoint storage state.")`, `CredentialsExpiredError("HTTP 403", service="SharePoint")`, `CredentialsExpiredError("HTTP 401", service="Moodle")`, `CredentialsExpiredError("401 Unauthorized")`, `CredentialStoreError("Could not create credentials file: [Errno 13]")`, `FileSystemError("Failed to write 'C:\\secret\\a.pdf'", operation="write")`, `FileSystemError("Could not scan 'C:\\courses\\write_notes'")`, and `IDATSyncError("internal detail")`
- **THEN** it returns `"Verification code is required"`, `"Sign-in timed out — try again"`, `"SharePoint sign-in failed — try again"`, `"Sign-in failed — check your username and password"`, `"SharePoint credentials expired — sign in again"`, `"Moodle credentials expired — sign in again"`, `"Credentials expired — sign in again"`, `"Could not update stored credentials"`, `"Could not save file to disk"`, `"Could not access local folder"` (ignoring `"write"` in the folder path), and `"Unexpected sync error"` respectively

#### Scenario: Populating structured metadata at infrastructure raise sites
- **WHEN** `MoodleTokenClient`, `MoodleClient`, `SharepointClient`, `SharepointBrowserAuth`, and `downloaders` translate transport, HTTP, auth, or disk failures into `IDATSyncError` subclasses
- **THEN** every raised exception preserves its diagnostic `str(exc)` message AND carries accurate `.reason`, `.service`, `.operation`, `.status_code`, and `.is_network` attributes

### Requirement: Native OS opening of downloaded course files from the UI
`CourseTree` in `src/idat_sync/ui/course_tree.py` SHALL expose `resolve_openable_file(self, file_id: str) -> Path | None`, returning the resolved local `Path` for `file_id` only when the matching file node has status `RowStatus.SYNCED` or `RowStatus.COMPLETED`, the course has a non-`None` `course_dir`, and the resolved path stays strictly contained within `course_dir` (returning `None` for unknown IDs, non-`Synced`/non-`Completed` statuses, or traversal paths escaping `course_dir`). `SyncFrame` in `src/idat_sync/ui/sync_frame.py` SHALL expose `open_file(self, file_id: str) -> None` (callable even while `self.is_syncing` is `True`), resolving `file_id` via `self.course_tree.resolve_openable_file(file_id)`, silently returning when `None`, verifying `path.is_file()` before delegating to `self.app.open_path(path)`, and on a missing file or `OSError` from `open_path` logging the full error and setting `self.error = "Could not open file"` and calling `self._notify()` without altering `self.status` or any row status. `MainApp` in `src/idat_sync/ui/app.py` SHALL expose `open_path(self, path: Path) -> None` and `_JsApi.open_file(self, file_id: str) -> None`, launching the native OS default application per platform:
- Windows (`sys.platform == "win32"`): `os.startfile(str(path))`
- macOS (`sys.platform == "darwin"`): `subprocess.Popen(["open", str(path)])`
- Linux (other non-Android POSIX): `subprocess.Popen(["xdg-open", str(path)])`
- Android (`is_android()`): `jnius` `androidx.core.content.FileProvider.getUriForFile(activity, f"{package_name}.fileprovider", java_file)` with `Intent(Intent.ACTION_VIEW)`, `setDataAndType(uri, mime_type)` (`mimetypes.guess_type(path.name)[0] or "*/*"`), `addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)`, and `activity.startActivity(intent)`.

`buildozer.spec` SHALL configure `androidx.core:core` and `FileProvider` manifest metadata (`<package>.fileprovider` + XML paths resource) matching the Android `open_path` authority. The compiled SolidJS bundle `src/idat_sync/ui/index.html` SHALL make `Synced` and `Completed` file rows in `CourseMain` and `Finished` rows in `ActivityPanel` clickable (even while `is_syncing` is `True`) to invoke `callApi("open_file", file.id)` without opening folders or rendering files inline. Verified at the `CourseTree`, `SyncFrame`, `MainApp`, `src/idat_sync/ui/index.html`, and `buildozer.spec` seams.

#### Scenario: Resolving openable files with status and containment checks in CourseTree
- **WHEN** `CourseTree.resolve_openable_file(file_id)` is called for a `Synced` file, a `Completed` file, a `New`/`Downloading`/`Failed` file, an unknown `file_id`, or a file whose `rel_path` attempts `..` traversal outside `course_dir`
- **THEN** it returns `course_dir / rel_path` for `Synced` and `Completed` files contained within `course_dir`, and returns `None` for all other cases

#### Scenario: Opening a downloaded file and handling missing or OS failure in SyncFrame
- **WHEN** `SyncFrame.open_file(file_id)` is called for an existing `Synced`/`Completed` file (including while `is_syncing` is `True`), for a `New` file, for a `Completed` file deleted from disk, and when `app.open_path(path)` raises `OSError`
- **THEN** it calls `app.open_path(path)` for the existing file, does nothing (no error, no `open_path` call) for the `New` file, and for the missing file or `OSError` logs the error at `logging.ERROR` and sets `self.error = "Could not open file"` while leaving `self.status` and file row statuses unchanged

#### Scenario: Dispatching native OS openers in MainApp.open_path across platforms
- **WHEN** `MainApp.open_path(path)` runs on Windows, macOS, Linux, and Android
- **THEN** it invokes `os.startfile(str(path))` on Windows, `subprocess.Popen(["open", str(path)])` on macOS, `subprocess.Popen(["xdg-open", str(path)])` on Linux, and `FileProvider.getUriForFile` + `Intent.ACTION_VIEW` with `FLAG_GRANT_READ_URI_PERMISSION` via `jnius` on Android

#### Scenario: Wiring clickable downloaded rows in the bundled SolidJS UI and Android FileProvider config
- **WHEN** `src/idat_sync/ui/index.html` and `buildozer.spec` are inspected
- **THEN** `index.html` wires `open_file` on `Synced`/`Completed` rows in `CourseMain` and `Finished` rows in `ActivityPanel`, and `buildozer.spec` declares `androidx.core:core` and `FileProvider` manifest metadata for `.fileprovider`

### Requirement: Non-interactive Colab setup and idempotent Drive post-processing
`colab.ipynb` cell 1 SHALL install `idat-sync[colab]` via `%pip install -U` (with `weasyprint` and `moviepy` declared in `pyproject.toml` `[project.optional-dependencies].colab`, omitting `ipywidgets` so Colab's pinned runtime is preserved), MUST NOT install `weasyprint` via `apt`, and SHALL pass `-y` to every `apt-get install` command. `idat_sync.colab.postprocess.postprocess_course_folder` SHALL run stale `.html`/video conversions in pass 1 and collect deduplicated Drive links in pass 2. Verified at `pyproject.toml`, `colab.ipynb`, `tests/test_architecture.py`, and `tests/test_colab.py`.

#### Scenario: Running Colab setup cell non-interactively with Python weasyprint
- **WHEN** `pyproject.toml` and cell 1 of `colab.ipynb` are inspected
- **THEN** `%pip install -U` installs `idat-sync[colab]`, `[project.optional-dependencies].colab` includes `weasyprint` and `moviepy` without `ipywidgets`, no `apt install weasyprint` command exists, and every `apt`/`apt-get install` command includes `-y` (`!apt-get install -y xattr`)

#### Scenario: Converting updated HTML and video files before collecting deduplicated Drive links
- **WHEN** `idat_sync.colab.postprocess.postprocess_course_folder` runs on a folder containing an `.html` file newer than its existing `.pdf` and a video file newer than its existing `.mp3`
- **THEN** pass 1 compares `os.path.getmtime(path) <= os.path.getmtime(out_path)` for both `.pdf` and `.mp3` and regenerates stale outputs, and pass 2 emits each `.pdf` share link once under `links` and each `.mp3` share link once under `recordings` while skipping `.html` and `video/*` source files

### Requirement: CI quality gate before desktop and Android release builds
`.github/workflows/build_and_deploy.yml` SHALL run a `check` job on `ubuntu-latest` (`python -m unittest`, `ruff check .`, `pylint src tests`) for `push` and `pull_request` to `main`, `v*` tags, and `workflow_dispatch`, and gate both `build` and `build-android` behind `needs: check` on tags and manual runs only. Verified at the `.github/workflows/build_and_deploy.yml` workflow seam.

#### Scenario: Gating release builds and validating pushes and pull requests to main
- **WHEN** `.github/workflows/build_and_deploy.yml` is parsed
- **THEN** `on` includes `push` (`branches: [main]`, `tags: ["v*"]`), `pull_request` (`branches: [main]`), and `workflow_dispatch`, the `check` job runs on `ubuntu-latest` executing `python -m unittest`, `ruff check .`, and `pylint src tests`, and both `build` and `build-android` declare `needs: check` with `if: github.ref_type == 'tag' || github.event_name == 'workflow_dispatch'`

### Requirement: Standard-library unittest suite without undeclared pytest dependency
All Python test modules under `tests/` SHALL have zero `pytest` imports and SHALL use `unittest.TestCase` exception assertions (`self.assertRaises` / `self.assertRaisesRegex`) so `python -m unittest` runs cleanly using only the dependencies declared in `pyproject.toml`. Verified at the `tests/` AST and `python -m unittest` seams.

#### Scenario: Running the full test suite with zero pytest imports
- **WHEN** all `tests/*.py` files are parsed via AST and `python -m unittest` runs
- **THEN** zero modules under `tests/` import `pytest`, and `python -m unittest` discovers and passes the full suite without `pytest` installed

### Requirement: Local course file scanning on startup and folder change
`IDATSync.scan_local_courses(root_folder, courses)` SHALL scan each `Path(root_folder) / safe_filename(course.name)` via `scan_mtimes` without creating directories. `SyncFrame` SHALL run it after `_populate_courses` and on `folder_path` changes, skipping missing folders silently. `CourseTree.load_local_files` SHALL insert local files as `Synced` (`on_disk=True`), keeping courses `Idle`, collapsed, and out of `ActivityPanel`. Verified at `IDATSync`, `CourseTree`, and `SyncFrame`.

#### Scenario: Populating local files immediately after loading enrolled courses
- **WHEN** `SyncFrame.load_idat_sync(credentials)` finishes `list_courses()` with `folder_path` pointing to a directory containing previously synced files under `safe_filename(course.name)`
- **THEN** `IDATSync.scan_local_courses` scans via `FileSystemPort.scan_mtimes` without calling `ensure_dir`, `CourseTree` populates those files with status `RowStatus.SYNCED` and `course_dir` set so `resolve_openable_file` returns their local `Path`, each course remains `RowStatus.IDLE` and `open == False`, and `activity_to_dict()` reports zero pending or skipped activity

#### Scenario: Reloading local files and clearing stale state when folder_path changes
- **WHEN** `folder_path` changes after courses are loaded from Folder A (with local files and cached `DownloadTask`s) to Folder B (with different local files or missing directories)
- **THEN** cached `DownloadTask`s are cleared, Folder A's tree entries are replaced with Folder B's local files (skipping silently if Folder B does not exist or cannot be scanned without setting `self.error`), and any stale scan result from a superseded folder change is discarded

#### Scenario: Guarding Sync and Refresh during startup and folder-switch local scans
- **WHEN** the initial local scan runs inside `load_idat_sync` or a rescan runs after changing `folder_path`
- **THEN** `can_sync` is `False` and bulk Sync, per-course Sync, Refresh, `browse_folder`, and `do_logout` remain disabled until the scan completes

### Requirement: Fetch-only per-course content refresh and task caching
`IDATSync.fetch_course_contents(root_folder, course)` SHALL fetch fresh sections, assignments, and recordings without calling `ensure_dir` or downloading any `Content`, classify items against `scan_mtimes`, cache non-`Synced` `DownloadTask`s by `Path` (also cached during `sync_courses`), and emit refresh and discovery events. `CourseTree` SHALL merge refresh results while keeping `on_disk` files and pruning unseen non-`on_disk` entries. Verified at `IDATSync` and `CourseTree`.

#### Scenario: Refreshing a single course without creating folders or downloading files
- **WHEN** `IDATSync.fetch_course_contents(root_folder, course)` runs on a course with `Synced`, `New`, and `Outdated` remote `Content`
- **THEN** `file_system.ensure_dir` is NOT called, no `DownloadTask.download` executes, `CourseRefreshStarted`, `CourseFileDiscovered`, `CourseDiscoveryCompleted`, and `CourseRefreshCompleted(course, None)` are logged and yielded in order, and non-`Synced` `DownloadTask`s are cached in `IDATSync` keyed by their disambiguated `Path`

#### Scenario: Merging remote refresh results with local on-disk files in CourseTree
- **WHEN** a course in `CourseTree` has a local-only file `notes.pdf` (`on_disk=True`), a local file `syllabus.pdf` (`on_disk=True`), and a stale remote-only `old.pdf` (`on_disk=False`, `New`), and Refresh discovers `syllabus.pdf` (`Outdated`) and `week2.pdf` (`New`)
- **THEN** `notes.pdf` stays visible as `Synced`, `syllabus.pdf` updates in place to `Outdated`, `week2.pdf` is added as `New`, and `old.pdf` is pruned when refresh finishes

#### Scenario: Updating course status and sidebar badge after Refresh completes
- **WHEN** Refresh completes for a course with zero `New`, `Outdated`, or `Failed` items vs. with remaining `New` or `Outdated` items vs. with a refresh error
- **THEN** the course transitions from `RowStatus.FETCHING` to `RowStatus.SYNCED` when zero pending/failed items remain, to `RowStatus.IDLE` when pending items remain, and to `RowStatus.FAILED` when Refresh fails (never entering `FETCHING_AND_SYNCING` or `SYNCING`)

### Requirement: Concurrent individual content item downloads
`IDATSync.download_item(path)` SHALL run the cached `DownloadTask` for `path`, serialize same-group tasks via per-`downloader_groups` `asyncio.Lock` while running different groups concurrently, ensure `path.parent` exists, and emit task download lifecycle events. `CourseTree.resolve_downloadable_file(file_id)` SHALL allow only `New`, `Outdated`, and `Failed` files and MUST reject `Synced`, `Completed`, or `Downloading` files. Verified at `IDATSync` and `CourseTree`.

#### Scenario: Downloading an individual New, Outdated, or Failed item using its cached DownloadTask
- **WHEN** `IDATSync.download_item(path)` runs for a cached `New`, `Outdated`, or `Failed` item discovered by Refresh or a prior cancelled/failed Sync
- **THEN** `file_system.ensure_dir(path.parent)` is called, the cached `DownloadTask` executes under its downloader group's lock, `TaskDownloadStarted`, throttled `TaskDownloadProgress`, and `TaskDownloadCompleted` are logged and yielded, and `CourseTree` updates the file to `RowStatus.COMPLETED` (`on_disk=True`, `100%`) without flipping an `Idle` course into `RowStatus.SYNCING`

#### Scenario: Rejecting individual download for Synced, Completed, Downloading, or uncached items
- **WHEN** `CourseTree.resolve_downloadable_file(file_id)` is called for a `Synced`, `Completed`, or `Downloading` file, or `IDATSync.download_item(path)` is called for a path with no cached task
- **THEN** `resolve_downloadable_file` returns `None` and no download runs

#### Scenario: Transitioning course status to Completed when its last pending item finishes
- **WHEN** a refreshed course in `RowStatus.IDLE` has two `New` items and both finish via individual `download_item` calls leaving zero `New`, `Outdated`, `Failed`, or `Downloading` items
- **THEN** after the first download the course remains `RowStatus.IDLE`, and after the second download completes the course transitions to `RowStatus.COMPLETED`

#### Scenario: Serializing concurrent item downloads within the same downloader group
- **WHEN** two `IDATSync.download_item` calls run concurrently for items in the same `downloader_groups` group alongside a third item in a different group
- **THEN** the two same-group downloads do not overlap in execution while the different-group download runs concurrently with them

### Requirement: Concurrent refresh and item download coordination in SyncFrame and UI
`SyncFrame` and `_JsApi` SHALL expose concurrent `refresh_course(course_id)` and `download_item(file_id)` with per-course/per-file mutual exclusion, disabling Sync during any refresh, item download, or local scan and guarding `browse_folder`/`do_logout` with `has_active_tasks`. `CourseMain` SHALL render a Refresh button beside per-course Sync and Download buttons on `New`/`Outdated`/`Failed` rows (en/es i18n). Verified at `SyncFrame`, `MainApp`, `messages.py`, and `index.html`.

#### Scenario: Enforcing concurrency matrix across bulk Sync, Refresh, and Download Item
- **WHEN** Refresh runs on Course A, or individual `download_item` runs on a file in Course A, vs. when Bulk Sync runs on Course A while Course B is idle
- **THEN** Refresh on Course B and `download_item` on another file run concurrently, duplicate Refresh on Course A or duplicate `download_item` on the same file is ignored, `can_sync`, `browse_folder`, and `do_logout` are disabled whenever any refresh, item download, or local scan is active, and during Bulk Sync on Course A, Refresh and `download_item` remain disabled for Course A but allowed for Course B

#### Scenario: Tracking individual downloads in ActivityPanel without polluting Up next or SyncBar
- **WHEN** a course is Refreshed (finding 5 `New` files) and the user clicks Download on 1 of those files without starting Bulk Sync
- **THEN** the other 4 unqueued `New` files MUST NOT appear in `activity_to_dict()["queued"]`, the actively downloading file appears in `downloading` (with `push_progress` updates) and moves to `finished` or `failed` on completion, `SyncBar` remains out of Bulk-Sync cancel mode, and `CourseMain` renders an explicit Download button on `New`, `Outdated`, and `Failed` rows (keeping `open_file` strictly on `Synced` and `Completed` rows)

#### Scenario: Validating desktop sync folder before Refresh
- **WHEN** `not is_android()` and `folder_path` points to a missing directory when `SyncFrame.refresh_course(course_id)` is called
- **THEN** `_check_desktop_sync_folder` fails fast with `fs_read_error` without calling `IDATSync.fetch_course_contents` or modifying existing course rows

### Requirement: Error handling and cancellation isolation for concurrent operations
`CredentialsExpiredError` in any concurrent refresh or item download SHALL cancel all active tasks and set `auth_expired = True`. Non-auth refresh errors SHALL mark that course `Failed` and set `SyncFrame.error` with log hint without cancelling siblings; non-auth item download errors SHALL set only the per-file error (retryable). `cancel_sync()` SHALL stay scoped to bulk sync; `aclose()` SHALL cancel all active tasks. Verified at `SyncFrame` and `CourseTree`.

#### Scenario: Isolating individual download and course refresh errors
- **WHEN** an individual `download_item` raises a non-auth `RemoteServiceError` or `FileSystemError` vs. when `refresh_course` raises a non-auth `RemoteServiceError` while another course refreshes concurrently
- **THEN** the failed item is marked `RowStatus.FAILED` with its formatted per-row error and appears in `activity["failed"]` (still downloadable for retry) without setting `SyncFrame.error`, whereas the failed course refresh marks that course `RowStatus.FAILED` and sets `SyncFrame.error` with the log hint without cancelling the sibling course refresh

#### Scenario: Aborting all concurrent operations on CredentialsExpiredError and aclose
- **WHEN** any concurrent `refresh_course` or `download_item` raises `CredentialsExpiredError`, or `SyncFrame.aclose()` is awaited while bulk sync, refreshes, and item downloads are active
- **THEN** all active sync, refresh, and individual download tasks are cancelled cleanly, and on `CredentialsExpiredError` `auth_expired` becomes `True` with the expired-credentials error state

#### Scenario: Scoping cancel_sync to Bulk Sync without reverting independent downloads
- **WHEN** `SyncFrame.cancel_sync()` is called during Bulk Sync on Course A while an individual `download_item` is running on Course B
- **THEN** only `_sync_task` is cancelled and only Course A's in-flight/queued rows revert, while Course B's independent download continues unaffected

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

### Requirement: Preserve remote modification timestamps on downloaded Content
`MoodleDownloader`, `SharepointDownloader`, `StringDownloader`, and `RecordingDownloader` SHALL stamp `(content.last_modified, content.last_modified)` as `(atime, mtime)` on the staged file before atomic `replace` whenever `content.last_modified > 0` (without clamping future values), skip timestamping when `<= 0`, keep `yt-dlp` `"updatetime": False`, and warn without failing on `OSError`/`OverflowError`/`ValueError`. Verified at the `*Downloader` seams (`tests/test_sync_pipeline.py`).

#### Scenario: Stamping positive remote last_modified across all four Content downloaders
- **WHEN** `MoodleDownloader.download`, `SharepointDownloader.download`, `StringDownloader.download`, and `RecordingDownloader.download` complete for `Content` items with positive `last_modified` timestamps (both past and future values, with `RecordingContent.last_modified` coming from SharePoint `time_last_modified`)
- **THEN** each downloader stamps `(content.last_modified, content.last_modified)` onto its staged `.part` file before atomically moving it onto `content.path`, `RecordingDownloader` keeps `"updatetime": False` in `ydl_opts`, `int(Path(content.path).stat().st_mtime)` equals `content.last_modified` without clamping future timestamps or altering OS birth time, and `classify_content` against `scan_mtimes` returns `ContentSyncState.SYNCED`

#### Scenario: Skipping os.utime when last_modified is zero or negative
- **WHEN** any `*Downloader.download` completes for a `Content` item with `content.last_modified == 0` (such as a section summary, `info.html`, `bibliografia.html`, or remote item without a timestamp) or `content.last_modified < 0`
- **THEN** `os.utime` is NOT called, no HTTP `Last-Modified` header fallback is attempted, and the saved file retains its local OS write time

#### Scenario: Keeping downloaded file and logging a warning when os.utime fails
- **WHEN** `os.utime` raises `OSError`, `OverflowError`, or `ValueError` while stamping a staged file for any `*Downloader`
- **THEN** a warning is logged, the staged file is still atomically replaced onto `content.path` with its downloaded bytes intact, and `download()` succeeds without raising `FileSystemError`

### Requirement: Configurable concurrent DASH fragment count in SyncConfig and bootstrap wiring
`SyncConfig` SHALL define `recording_concurrent_fragments: int = 4`, validated as an integer `>= 1` with no upper cap (raising `ValueError` on `bool`, floats, non-integer strings, or `<= 0`). `load_config` SHALL resolve `IDAT_SYNC_RECORDING_CONCURRENT_FRAGMENTS` > JSON > `4`, and `create_sync_service` SHALL pass `concurrent_fragments=config.recording_concurrent_fragments` to `RecordingDownloader`. Verified at `idat_sync.config` and `bootstrap.create_sync_service`.

#### Scenario: Resolving recording_concurrent_fragments across default, JSON, and environment precedence
- **WHEN** `SyncConfig()` is instantiated with defaults, or `load_config(root)` reads `{"recording_concurrent_fragments": 6}` from `config.json` with and without `IDAT_SYNC_RECORDING_CONCURRENT_FRAGMENTS="8"` (or whitespace-trimmed `" 6 "`) in the environment
- **THEN** `SyncConfig().recording_concurrent_fragments` equals `4`, the JSON-only run resolves `recording_concurrent_fragments == 6`, and the env-override run resolves `recording_concurrent_fragments == 8`

#### Scenario: Rejecting invalid recording_concurrent_fragments values in SyncConfig and load_config
- **WHEN** `SyncConfig` or `load_config` receives `recording_concurrent_fragments` set to `0`, `-1`, `True`, `False`, `2.5`, `"2.5"`, `""`, or `"abc"`
- **THEN** `SyncConfig.__post_init__` and `load_config` raise `ValueError`

#### Scenario: Forwarding recording_concurrent_fragments through create_sync_service
- **WHEN** `await create_sync_service(credentials, config=SyncConfig(recording_concurrent_fragments=8))` runs
- **THEN** the wired `RecordingDownloader` has `concurrent_fragments == 8`

### Requirement: Concurrent DASH fragment downloads in RecordingDownloader
`RecordingDownloader.__init__` SHALL accept keyword-only `concurrent_fragments: int = 4` (`int >= 1`, rejecting `bool` and `< 1` with `ValueError`). `_download_sync` SHALL set `"concurrent_fragment_downloads": self.concurrent_fragments` in `ydl_opts`, keep `"format": "bestvideo+bestaudio/bestvideo"` and `"format_sort": ["proto:dash"]` unchanged, and MUST NOT set `socket_timeout`. Verified at `RecordingDownloader`.

#### Scenario: Configuring yt-dlp concurrent fragments and preserving no-audio DASH format options
- **WHEN** `await RecordingDownloader(cookies, sharepoint_host, sharepoint_personal_host, rate_limiter, concurrent_fragments=6).download(recording)` runs (and when constructed with default `concurrent_fragments`)
- **THEN** `ydl_opts` contains `"format": "bestvideo+bestaudio/bestvideo"`, `"format_sort": ["proto:dash"]`, `"concurrent_fragment_downloads": 6` (or `4` by default), `"updatetime": False`, `"overwrites": True`, and omits `"socket_timeout"`

#### Scenario: Rejecting invalid concurrent_fragments on RecordingDownloader
- **WHEN** `RecordingDownloader` is constructed with `concurrent_fragments=0`, `concurrent_fragments=-2`, `concurrent_fragments=True`, or `concurrent_fragments=1.5`
- **THEN** `RecordingDownloader.__init__` raises `ValueError`

### Requirement: Cancel-aware fragment retries and backoff in RecordingDownloader
`RecordingDownloader._download_sync` SHALL set `"retries": 5`, `"fragment_retries": 5`, `"skip_unavailable_fragments": True`, and `"retry_sleep_functions"` for `"http"` and `"fragment"` using exponential backoff `min(2 ** n, 16)` via `cancel_event.wait(delay)` (raising `DownloadCancelled` when cancelled, returning `0.0` otherwise), and MUST NOT import `time`. Verified at `RecordingDownloader` and `tests/test_architecture.py`.

#### Scenario: Configuring yt-dlp retries, fragment_retries, and skip_unavailable_fragments
- **WHEN** `await RecordingDownloader(cookies, sharepoint_host, sharepoint_personal_host, rate_limiter).download(recording)` runs
- **THEN** `ydl_opts` contains `"retries": 5`, `"fragment_retries": 5`, `"skip_unavailable_fragments": True`, and `"retry_sleep_functions"` with callables for both `"http"` and `"fragment"`

#### Scenario: Applying exponential backoff and aborting immediately on cancellation during retry sleep
- **WHEN** the `"http"` or `"fragment"` callback in `ydl_opts["retry_sleep_functions"]` is invoked with `n=0, 1, 2, 3, 4, 5` while `cancel_event` is unset vs when `cancel_event` is set by task cancellation
- **THEN** when unset it waits on `cancel_event.wait(delay)` with exact delays `1`, `2`, `4`, `8`, `16`, `16` and returns `0.0`, and when `cancel_event` is set it wakes immediately and raises `yt_dlp.utils.DownloadCancelled` without returning `0.0`
