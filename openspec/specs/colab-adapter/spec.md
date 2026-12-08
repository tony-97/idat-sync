# colab-adapter Specification

## Purpose

Provides a packaged Google Colab driving adapter (`src/idat_sync/colab/`) owning `ipywidgets` authentication and `Course` synchronization UI, idempotent two-pass Google Drive post-processing, lazy optional dependencies, and thin `colab.ipynb` launcher cells.

## Requirements

### Requirement: Idempotent two-pass Drive post-processing
`postprocess_course_folder(course_folder, *, html_to_pdf=..., video_to_mp3=..., get_share_link=..., write_line=...)` in `src/idat_sync/colab/postprocess.py` SHALL convert stale `.html` -> `.pdf` and `video/*` -> `.mp3` in pass 1 (skipping when `mtime(source) <= mtime(output)`) and return deduplicated `(recordings, links)` Drive links in pass 2 (skipping `.html` and `video/*` sources). It MUST emit output via `write_line` without `print(...)` and lazy-load `moviepy`/`weasyprint`. Verified at `idat_sync.colab.postprocess.postprocess_course_folder` (`tests/test_colab.py`).

#### Scenario: Converting stale HTML and video outputs before collecting deduplicated Drive links
- **WHEN** `postprocess_course_folder` runs on a directory with `stale.html`, `fresh.html`, `stale.mp4`, `fresh.mp4`, and `notes.txt` using injected converters, link resolver, and `write_line`
- **THEN** pass 1 converts only `stale.html` and `stale.mp4`, pass 2 returns `recordings` with `fresh.mp3` and `stale.mp3` links once each and `links` with `fresh.pdf`, `stale.pdf`, and `notes.txt` links once each (excluding `.html` and `.mp4`), and zero Colab optional dependencies are imported

#### Scenario: Skipping video audio extraction when no audio track exists
- **WHEN** the default `video_to_mp3` helper processes a video clip whose `.audio` attribute is `None`
- **THEN** it closes the clip without writing an `.mp3`, emits a skip message via `write_line`, and returns `None`

### Requirement: Interactive Colab login with injected AuthService
`await render_login(auth_service, *, read_input=..., read_password=..., write_line=...)` in `src/idat_sync/colab/widgets.py` SHALL short-circuit via `write_line` when `auth_service.get_credentials()` returns existing `Credentials`, otherwise prompt for username, hidden password, and MFA code via cell stdin (`input`/`getpass.getpass`), invoke `await auth_service.login(username, password, get_mfa_token)`, and catch `IDATSyncError` without raising. The module MUST lazy-load `ipywidgets`/`IPython.display` via `importlib.import_module(...)` and MUST NOT call `print(...)`. Verified at `idat_sync.colab.widgets.render_login` (`tests/test_colab.py`).

#### Scenario: Short-circuiting when Credentials exist and handling login errors
- **WHEN** `render_login` runs with existing `Credentials`, or runs with missing `Credentials` and `auth_service.login` raises `IDATSyncError`
- **THEN** existing `Credentials` emit the already-logged-in notice via `write_line` without prompting, and login `IDATSyncError` is caught and written via `write_line` without raising

### Requirement: Interactive Colab Course sync widget with safe error handling
`render_course_sync(auth_service, sync_service_factory, *, sync_root=Path("drive/MyDrive/sync"), postprocess=postprocess_course_folder, write_line=...)` in `src/idat_sync/colab/widgets.py` SHALL list enrolled `Course` items, sync the selected `Course` into `sync_root / safe_filename(course.name)` streaming `SyncEvent`s via `write_line`, and run `postprocess`. Sync MUST NOT call `invalidate_cache()`, MUST catch `IDATSyncError` (including `CredentialsExpiredError`), and MUST skip `postprocess` on sync error. Verified at `idat_sync.colab.widgets.render_course_sync` (`tests/test_colab.py`).

#### Scenario: Syncing a selected Course and emitting post-processed Drive links
- **WHEN** `render_course_sync` runs with valid `Credentials`, a fake `sync_service_factory` yielding `SyncEvent`s, and an injected `postprocess` returning `recordings` and `links`
- **THEN** it syncs into `sync_root / safe_filename(course.name)` without calling `invalidate_cache()`, writes each `SyncEvent` plus `recordings` and `links` through `write_line`, and re-enables the sync button in `finally`

#### Scenario: Skipping post-processing when IDATSyncError occurs during sync
- **WHEN** `IDATSync.sync_course` raises `CredentialsExpiredError` or another `IDATSyncError` during Colab sync
- **THEN** the error is caught and written via `write_line`, `postprocess` is NOT invoked, no unhandled traceback escapes, and the sync button is re-enabled

### Requirement: Thin colab.ipynb Composition Root and optional Colab dependency extra
`pyproject.toml` SHALL declare `colab = ["moviepy", "weasyprint"]` under `[project.optional-dependencies]` (omitting `ipywidgets` so `%pip install -U` does not overwrite Colab's pinned `ipywidgets`/`ipython` runtime) without modifying `[project].dependencies` or `buildozer.spec`. `colab.ipynb` Cell 1 SHALL install `idat-sync[colab]` via `%pip install -U` with `-y` on all `apt`/`apt-get install` commands (never `apt` for `weasyprint`), Cell 2 SHALL mount Drive and invoke `await render_login(auth_service)`, and Cell 3 SHALL invoke `render_course_sync` with `partial(create_sync_service, config=config)`. Verified at `pyproject.toml`, `colab.ipynb`, and `tests/test_architecture.py`.

#### Scenario: Validating Colab optional extra and thin notebook launcher cells
- **WHEN** `pyproject.toml` and `colab.ipynb` are inspected by `tests/test_architecture.py`
- **THEN** `[project.optional-dependencies].colab` lists `moviepy` and `weasyprint` (and omits `ipywidgets`), Buildozer dependency checks remain green without Colab extras, Cell 1 installs `idat-sync[colab]` with `-y` on all `apt-get install` lines, and Cells 2-3 delegate to `idat_sync.colab.widgets` without inline `postprocess_course_folder` or `invalidate_cache()` calls

### Requirement: Mirror source modification timestamps on post-processed Drive outputs
`idat_sync.colab.postprocess` (`html_to_pdf`, `video_to_mp3`, and `postprocess_course_folder`) SHALL mirror `source_path`'s `mtime` onto each newly generated `.pdf` and `.mp3` output via best-effort `os.utime`, keeping `_is_stale` accurate when refreshed remote files predate an earlier run. On `OSError`/`OverflowError`/`ValueError`, it SHALL log a warning and keep the output without raising. Verified at `idat_sync.colab.postprocess` (`tests/test_colab.py`).

#### Scenario: Mirroring source mtime onto generated PDF and MP3 outputs
- **WHEN** `html_to_pdf`, `video_to_mp3`, or `postprocess_course_folder` converts a stale `.html` or `video/*` source whose `st_mtime` is an older remote timestamp (for example `T1`), and later the source is replaced with a newer remote timestamp `T2` (`T1 < T2 < now`)
- **THEN** the first conversion sets the generated `.pdf` or `.mp3` output's `mtime` to `T1` (so an unchanged re-run skips conversion), and after the source's `mtime` advances to `T2`, `_is_stale` detects `T2 > T1`, regenerates the output, and stamps its `mtime` to `T2`

#### Scenario: Keeping generated output and logging a warning when mirroring mtime fails
- **WHEN** mirroring `source_path`'s `mtime` onto a newly generated `.pdf` or `.mp3` raises `OSError`, `OverflowError`, or `ValueError`
- **THEN** a warning is logged, the generated `.pdf` or `.mp3` file remains on disk, and conversion/post-processing completes without raising
