# Spec Delta

## MODIFIED Requirements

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

### Requirement: Non-interactive Colab setup and idempotent Drive post-processing
`colab.ipynb` cell 1 SHALL install `idat-sync[colab]` via `%pip install -U` (with `weasyprint`, `moviepy`, and `ipywidgets` declared in `pyproject.toml` `[project.optional-dependencies].colab`), MUST NOT install `weasyprint` via `apt`, and SHALL pass `-y` to every `apt-get install` command. `idat_sync.colab.postprocess.postprocess_course_folder` SHALL run stale `.html`/video conversions in pass 1 and collect deduplicated Drive links in pass 2. Verified at `pyproject.toml`, `colab.ipynb`, `tests/test_architecture.py`, and `tests/test_colab.py`.

#### Scenario: Running Colab setup cell non-interactively with Python weasyprint
- **WHEN** `pyproject.toml` and cell 1 of `colab.ipynb` are inspected
- **THEN** `%pip install -U` installs `idat-sync[colab]`, `[project.optional-dependencies].colab` includes `weasyprint`, `moviepy`, and `ipywidgets`, no `apt install weasyprint` command exists, and every `apt`/`apt-get install` command includes `-y` (`!apt-get install -y xattr`)

#### Scenario: Converting updated HTML and video files before collecting deduplicated Drive links
- **WHEN** `idat_sync.colab.postprocess.postprocess_course_folder` runs on a folder containing an `.html` file newer than its existing `.pdf` and a video file newer than its existing `.mp3`
- **THEN** pass 1 compares `os.path.getmtime(path) <= os.path.getmtime(out_path)` for both `.pdf` and `.mp3` and regenerates stale outputs, and pass 2 emits each `.pdf` share link once under `links` and each `.mp3` share link once under `recordings` while skipping `.html` and `video/*` source files
