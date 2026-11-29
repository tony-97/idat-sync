# Proposal

## Why

`MoodleAdapter.populate_course_sections` currently calls `mod_assign_get_assignments` *before* `core_course_get_contents` and caches the raw payload inside `self._assignments_cache`. Because `MoodleClient` serializes every request through a lock-based `AsyncRateLimiter`, every sync stalls startup behind an extra cooldown before sections, inline HTML, or SharePoint content can stream, fetches assignments even when no selected `Course` has any `Assignment` modules, and leaks mutable cache state (`invalidate_cache`) across the gateway boundary.

## What Changes

- **Domain (`src/idat_sync/domain/course.py`)**: Add `Assignment` (`id`, `module_id`, `course_id`, `name`, `inline_contents`, `contents`) and read-only `Assignments` lookup collection (`for_course`, `for_module`). Add `is_assignment: bool = False` and `assignment: Assignment | None = None` to `CourseModule`, and `assignments: list[Assignment]`, `has_assignment_modules() -> bool`, plus `apply_assignments(assignments: Assignments) -> None` to `Course`.
- **BREAKING — Stateless Gateway & Adapter (`ports.py`, `moodle_adapter.py`)**: Remove `MoodleAdapter._assignments_cache`, `_get_assignments_by_course`, `invalidate_cache()`, and `populate_course_sections()` from `CourseGateway` and `MoodleAdapter`. Expose pure `get_course_sections(course_id: int) -> list[CourseSection]` (flagging `modname == "assign"` modules with `is_assignment=True`) and `get_assignments() -> Assignments` (keeping `<name>-[<id>]-intro.html` and `ModuleContent` mapping inside `MoodleAdapter`).
- **BREAKING — Disjoint Repository Streams (`course_repository.py`)**: Replace `populate_course_sections` and `invalidate_cache` with `get_course_sections(course_id)` and `get_assignments()`. Make `stream_course_content(course, course_dir)` stream section inline contents and non-assignment modules only, and add `stream_course_assignments(course, course_dir)` for assignment modules only.
- **BREAKING — Lazy Assignment Sync & Fresh Sections (`sync_service.py`, `sync_frame.py`)**: Remove `refresh` from `IDATSync.sync_courses` (and drop `refresh=True` in `SyncFrame`). Have `sync_course(course, course_dir)` always fetch fresh `get_course_sections(course.id)` first, then run a third concurrent `_consume_assignments()` task in `_CourseStreamRun._discover()` backed by a per-run lazy once-loader (retrying after transient `RemoteServiceError`, isolating `RemoteServiceError` into `errors`, aborting on `CredentialsExpiredError`, and skipping the endpoint completely when a `Course` has no assignment modules).

## Non-Goals

- Displaying `Assignment` deadlines, grades, or submission status in the UI (fields can be added to `Assignment` later).
- Running `get_recordings` concurrently with `get_course_sections` (SharePoint intentionally starts after sections are fetched).
- Changing local disk folder layout or `<name>-[<id>]-intro.html` filename formatting.
- Modifying `MoodleClient` transport, rate-limiting, or `DownloadManager`.

## Capabilities

### New Capabilities

### Modified Capabilities
- `course-synchronization`: Add `Assignment` / `Assignments` domain models, make `CourseGateway` / `MoodleAdapter` stateless, split `CourseRepository` content and assignment streams, always fetch fresh sections in `IDATSync.sync_course`, remove `refresh` from `sync_courses` and `SyncFrame`, and lazily load assignments concurrently during discovery.

## Impact

- **Modules touched**: `src/idat_sync/domain/course.py`, `src/idat_sync/application/ports.py`, `src/idat_sync/infrastructure/moodle_adapter.py`, `src/idat_sync/application/course_repository.py`, `src/idat_sync/application/sync_service.py`, `src/idat_sync/ui/sync_frame.py`, and their seam tests.
- **Applicable `agent-os` standards**: `backend/client-adapter-acl`, `backend/content-strategy-dispatch`, `global/layer-boundaries`, `testing/composition-and-seams`.
- **Docs updated**: `GLOSSARY.md`, `docs/adr/0001-hexagonal-ports-and-adapters.md`, `docs/adr/0010-stateless-gateway-and-lazy-assignments.md`, `agent-os/standards/backend/client-adapter-acl.md`.
