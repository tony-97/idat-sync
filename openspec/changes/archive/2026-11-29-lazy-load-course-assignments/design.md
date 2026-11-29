# Design

## Context

See `proposal.md` for motivation and `specs/course-synchronization/spec.md` for normative behavior. Architectural foundations live in:
- `docs/adr/0001-hexagonal-ports-and-adapters.md` (inward dependency boundaries and ACL ownership)
- `docs/adr/0006-streaming-sync-pipeline.md` (streaming per-course discovery and `TaskChannel` workers)
- `docs/adr/0010-stateless-gateway-and-lazy-assignments.md` (stateless `MoodleAdapter` and lazy post-section assignment loading)

## Goals / Non-Goals

**Goals:**
- Keep `MoodleAdapter`, `CourseGateway`, and `CourseRepository` completely stateless.
- Guarantee `get_course_sections(course.id)` always acquires `MoodleClient`'s `AsyncRateLimiter` before `get_assignments()`, and skip `get_assignments()` entirely when no synced `Course` has `is_assignment` modules.
- Prevent any scheduling race between non-assignment and assignment streaming when `load_assignments()` resolves immediately from a prior course in the same `sync_courses` run.
- Preserve exact path layout, `PathDisambiguator` semantics, `RemoteServiceError` isolation, and `CredentialsExpiredError` abort behavior.

**Non-Goals:**
- Adding UI views for `Assignment` metadata (deadlines/submissions).
- Overlapping `get_recordings` with `get_course_sections` (SharePoint intentionally starts after sections are fetched).
- Preserving backwards compatibility with `populate_course_sections`, `invalidate_cache`, or `sync_courses(..., refresh=...)`.

## Decisions

### 1. Aggregate ownership on `Course` + indexed `Assignments` collection
`domain/course.py` defines `Assignment(id, module_id, course_id, name, inline_contents, contents)` and a read-only `Assignments` lookup collection (`for_course(course_id)` and `for_module(course_id, module_id)`), keeping `Course -> CourseSection -> CourseModule -> Assignment` strictly downward. `Course.has_assignment_modules() -> bool` checks whether any section contains an `is_assignment` module, and `Course.apply_assignments(assignments: Assignments) -> None` sets `self.assignments = assignments.for_course(self.id)` and populates `module.assignment`, `module.inline_contents`, and `module.contents` idempotently on matched `is_assignment` modules.

- *Alternatives considered*:
  - `Assignment.apply(course)` — rejected because it forces a child entity to traverse its parent aggregate and introduces circular coupling.
  - Returning `dict[int, list[Assignment]]` or flat `list[Assignment]` from `CourseGateway.get_assignments()` — rejected in favor of `Assignments` for a cleaner O(1) domain lookup API without exposing raw dict shapes.
- *Boundary*: `MoodleAdapter.get_assignments()` continues building `<name>-[<id>]-intro.html` `StringContent` and `ModuleContent` items so Moodle HTML/filename conventions stay in the adapter.

### 2. Per-run lazy once-loader in `IDATSync` (resetting on error)
`IDATSync.sync_courses` wraps `self.course_repository.get_assignments` in a small local `_lazy_once` callable (`Callable[[], Awaitable[Assignments]]`) and passes it into private `_sync_course(..., *, load_assignments=...)`, keeping public `sync_course(course, course_dir)` minimal (each standalone `sync_course` call creates its own per-call loader). The loader does not start a network task until first awaited, caches a successful `asyncio.Task` for remaining courses in that run, and clears the cached task in `except BaseException:` if it fails.

- *Alternatives considered*:
  - Eager `asyncio.create_task(repo.get_assignments())` at the start of `sync_courses` — rejected because `MoodleClient`'s serialized `AsyncRateLimiter` lets the eager task grab the lock before `get_course_sections()`, reproducing the startup stall and firing even when no course has assignments (see ADR-0010).
  - Memoizing failures for the entire run — rejected because `AsyncRateLimiter` does not stamp a cooldown on exceptions, so clearing the task lets subsequent courses recover from transient `RemoteServiceError`s without extra cooldown penalty.

### 3. Strictly disjoint `CourseRepository` streams (race-free discovery)
`CourseRepository` shares one internal `_collect_stream_plan` / `_stream_plan` helper across two disjoint public streams:
- `stream_course_content(course, course_dir)` — section `inline_contents` and `not module.is_assignment` modules only.
- `stream_course_assignments(course, course_dir)` — `module.is_assignment` modules only.

`_CourseStreamRun._discover()` spawns three symmetric tasks inside `asyncio.TaskGroup`: `_consume_content()`, `_consume_assignments()`, and `_consume_recordings()`.

- *Alternatives considered*:
  - Streaming all modules in `stream_course_content` while `_consume_assignments()` concurrently mutates `course.sections` — rejected because on Course #2+ (when `load_assignments()` resolves immediately), `_consume_assignments()` can populate modules before `_consume_content()` finishes planning, causing duplicate streaming.
  - Passing `load_assignments` and an error callback into `CourseRepository.stream_course_content` — rejected to keep `CourseRepository` free of error-sink callbacks while `_CourseStreamRun._consume_assignments()` mirrors `_consume_recordings()` error isolation cleanly.

### 4. Unconditional fresh section fetch and `refresh` removal
`IDATSync.sync_course` always fetches `course.sections = await self.course_repository.get_course_sections(course.id)` and resets `course.assignments = []` during pre-stream setup. The obsolete `refresh` parameter is removed from `IDATSync.sync_courses` and `SyncFrame._run_sync`.

## Modules Touched & Confirmed Public Test Seams

**Modules touched:**
- `src/idat_sync/domain/course.py`
- `src/idat_sync/application/ports.py`
- `src/idat_sync/infrastructure/moodle_adapter.py`
- `src/idat_sync/application/course_repository.py`
- `src/idat_sync/application/sync_service.py`
- `src/idat_sync/ui/sync_frame.py`

**Public test seams:**
1. `domain.course` (`Assignment`, `Assignments`, `Course.apply_assignments`)
2. `MoodleAdapter` (`get_course_sections`, `get_assignments`, statelessness)
3. `CourseRepository` (`get_course_sections`, `get_assignments`, `stream_course_content`, `stream_course_assignments`)
4. `IDATSync` (`sync_course`, `sync_courses`, lazy trigger order, skip when unused, shared once-per-run fetch, transient error retry, `RemoteServiceError` isolation, `CredentialsExpiredError` abort, race-free Course #2+ streaming)
5. `SyncFrame` (`sync_courses(path, targets)` without `refresh`)

## Risks / Trade-offs

- **Persistent assignment endpoint outage across many courses** → Because `_lazy_once` clears its cached task on exception, each subsequent course with `is_assignment` modules retries `get_assignments()` once. Mitigation: `AsyncRateLimiter` skips the cooldown stamp on exceptions, and non-auth `RemoteServiceError` is isolated per course so remaining files and recordings still finish.
- **Empty assignment `name` in Moodle payload** → Previously `_to_course_module` fell back to `module_name`; now `MoodleAdapter.get_assignments()` maps assignments independently of sections. Mitigation: `safe_suffixed_segment(assign_name, f"-[{assign_id}]-intro.html")` already handles an empty prefix cleanly (`"-[<assign_id>]-intro.html"`).
- **Existing tests passing `refresh=True` or mocking `populate_course_sections`/`invalidate_cache`** → Breaking refactor across `CourseGateway`, `CourseRepository`, `IDATSync`, and `SyncFrame`; all affected test doubles and seam assertions must be updated alongside each vertical slice.
