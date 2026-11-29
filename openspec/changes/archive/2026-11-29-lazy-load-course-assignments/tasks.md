# Tasks

## 1. Domain Models (`domain.course` seam)

- [x] 1.1 Write failing unit tests in `tests/test_sync_pipeline.py` covering `Assignment`, `Assignments` (`for_course`, `for_module`), `CourseModule.is_assignment`/`assignment`, and `Course.assignments`/`apply_assignments` (matched, unmatched, non-assignment untouched, idempotent re-application, and no vendor `cmid` field), then implement minimal code in `src/idat_sync/domain/course.py` and verify `python -m unittest tests.test_sync_pipeline` passes.

## 2. Stateless Gateway & Moodle Adapter (`MoodleAdapter` seam)

- [x] 2.1 Update `tests/test_moodle_adapter.py` with failing tests for stateless `get_course_sections(course_id)` (flagging `modname == "assign"` modules with `is_assignment=True` without calling `fetch_assignments()`), `get_assignments() -> Assignments` (preserving `<name>-[<id>]-intro.html` sanitization and `ModuleContent.filepath`), and removal of `_assignments_cache`, `_get_assignments_by_course`, `populate_course_sections`, and `invalidate_cache`; implement in `src/idat_sync/application/ports.py` (`CourseGateway`) and `src/idat_sync/infrastructure/moodle_adapter.py`, then verify `python -m unittest tests.test_moodle_adapter` passes.

## 3. Disjoint Repository Streams (`CourseRepository` seam)

- [x] 3.1 Update `tests/test_course_repository.py` with failing tests for `get_course_sections(course_id)`, `get_assignments()`, removal of `populate_course_sections` and `invalidate_cache`, and strictly disjoint `stream_course_content` (skips `is_assignment=True` modules) and `stream_course_assignments` (skips section `inline_contents` and non-assignment modules, preserves path sanitization, ordering, and task cancellation); implement in `src/idat_sync/application/course_repository.py` sharing one internal planning/resolution helper, then verify `python -m unittest tests.test_course_repository` passes.

## 4. Lazy Assignment Discovery & Fresh Sections (`IDATSync` seam)

- [x] 4.1 Update `tests/test_sync_pipeline.py` with failing tests for unconditional fresh `get_course_sections(course.id)` and `course.assignments = []` in `sync_course`, removal of `refresh` from `sync_courses`, lazy `_consume_assignments()` triggered strictly after `get_course_sections` and skipped when no `is_assignment` modules exist, per-run once-loader reuse across `sync_courses` with zero duplicate streaming on Course #2+, transient `RemoteServiceError` isolation and retry on subsequent courses, and immediate abort on `CredentialsExpiredError`; implement in `src/idat_sync/application/sync_service.py`, then verify `python -m unittest tests.test_sync_pipeline` passes.

## 5. UI & Offline Fixture Callers (`SyncFrame` & `TestRealCourseContentsFixture` seams)

- [x] 5.1 Update `tests/test_auth.py` and `tests/test_i18n_ui.py` with failing assertions expecting `SyncFrame` to invoke `idat_sync.sync_courses(path, targets)` without a `refresh` argument, remove `refresh=True` in `src/idat_sync/ui/sync_frame.py`, and verify `python -m unittest tests.test_auth tests.test_i18n_ui` passes.
- [x] 5.2 Update `tests/test_real_data.py` offline fixture flow (`TestRealCourseContentsFixture`) to exercise `get_course_sections`, `get_assignments`, `course.apply_assignments`, `stream_course_content`, and `stream_course_assignments`, and verify `python -m unittest tests.test_real_data` passes.

## 6. Final Verification

- [x] 6.1 Run the full test suite, architecture checks, and strict lint/static analysis (`python -m unittest`, `ruff check .`, `pylint src tests`) and verify all checks pass with zero errors and a 10.00/10.00 pylint score.

## Workflow follow-up

- Commit the implementation before running `/code-review`.
- Archive the change with `/openspec-archive-change` after code review and full verification pass.
