# Design

## Context

See `proposal.md` for motivation and `specs/colab-adapter/spec.md` + `specs/course-synchronization/spec.md` for requirements. This change implements the Google Colab driving adapter side of [ADR-0012](../../../docs/adr/0012-peer-driving-adapters-and-strict-composition-root.md), building on `tighten-ui-driving-boundary` so both peer driving packages (`ui/` and `colab/`) share identical AST-enforced hexagonal boundaries. CI runs `python -m unittest`, `ruff check .`, `pylint src tests`, and `mypy src tests` without Colab-only libraries installed.

## Goals / Non-Goals

**Goals:**
- Move all Python workflow logic out of `colab.ipynb` into a tested, linted, typechecked peer package `src/idat_sync/colab/`.
- Preserve 1:1 Colab user workflow (`drive.mount`, `ipywidgets` login/MFA + `Course` dropdown/sync into `drive/MyDrive/sync/<Course>`, two-pass HTML->PDF / video->MP3 / `xattr` Drive links) while removing the stale `invalidate_cache()` call and adding `IDATSyncError` handling in sync.
- Keep desktop executables, Android Buildozer packaging, and CI runs 100% free of Colab optional dependencies and keep zero `print()` calls across `src/idat_sync/`.

**Non-Goals:**
- Adding a terminal CLI driving adapter (`src/idat_sync/cli/`) or modifying `scripts/login_cli.py`.
- Adding new Colab UI controls (folder picker, `download_recordings` toggle, etc.).
- Moving or renaming `src/idat_sync/ui/` or touching `buildozer.spec`, `frontend/`, `domain/`, `application/`, or `infrastructure/`.

## Decisions

### 1. Peer package `src/idat_sync/colab/` (`postprocess.py` + `widgets.py`)
- **Decision:** Structure `src/idat_sync/colab/` with a docstring-only `__init__.py` (matching `domain/`, `application/`, `infrastructure/`), `postprocess.py` (pure Python two-pass converter + Drive `xattr` link collector), and `widgets.py` (`render_login` and `render_course_sync` driving `AuthService` and `IDATSync`).
- **Rationale:** Separating `postprocess.py` from `widgets.py` isolates filesystem/media/Drive post-processing from `ipywidgets` UI callbacks, keeps functions well within `pylint`'s strict complexity limits (`max-statements = 35`, `max-locals = 12`, `max-args = 5`), and allows direct unit tests against real temp directories without mocking widgets.
- **Alternative rejected:** Single `src/idat_sync/colab.py` module, which mixes media post-processing and async widget orchestration in one file.

### 2. Strict Composition Root in `colab.ipynb`
- **Decision:** `colab.ipynb` acts as Colab's top-level entrypoint (analogous to `src/idat_sync/main.py` for desktop/Android): Cell 2 mounts Drive, runs `config = load_config()` and `auth_service = create_auth_service(config)`, and passes `auth_service` to `render_login(auth_service)`; Cell 3 passes `auth_service` and `partial(create_sync_service, config=config)` to `render_course_sync(...)`.
- **Rationale:** `src/idat_sync/colab/` never imports `idat_sync.bootstrap`, `idat_sync.infrastructure`, or `idat_sync.ui`, matching the exact symmetry established in [ADR-0012](../../../docs/adr/0012-peer-driving-adapters-and-strict-composition-root.md) and letting unit tests inject fake `AuthService` and `sync_service_factory` directly.

### 3. Lazy `importlib.import_module(...)` and injectable `write_line`
- **Decision:** Load `ipywidgets`, `IPython.display`, `moviepy`, and `weasyprint` dynamically inside the functions that use them via `importlib.import_module(...)` (same pattern used for `webview` and `jnius` in `ui/`), and declare `colab = ["ipywidgets", "moviepy", "weasyprint"]` under `[project.optional-dependencies]` in `pyproject.toml`. Route all user-facing lines through `write_line: Callable[[str], None] = _default_write_line` (where `_default_write_line` calls `sys.stdout.write(f"{msg}\n")` and flushes).
- **Rationale:**
  - Zero `mypy` missing-stub errors, zero `pylint` `import-error` warnings, and zero runtime requirement on desktop/Android/CI.
  - Preserves the repo-wide zero-`print()` invariant (`tests/test_architecture.py` and Ruff `T201`) while still displaying inside `with output_widget:` in Colab (which captures `sys.stdout`).
  - Makes output lines directly assertable in `tests/test_colab.py`.

### 4. Colab sync error handling and bug fix
- **Decision:** Remove the stale `idat_sync.course_repository.invalidate_cache()` call (removed in [ADR-0010](../../../docs/adr/0010-stateless-gateway-and-lazy-assignments.md)), default `sync_root: Path = Path("drive/MyDrive/sync")`, and wrap `sync_course` in `try ... except IDATSyncError as exc:` inside `do_sync()` to write a clear failure line (distinguishing `CredentialsExpiredError` so the user knows to re-run login) and return early without running `postprocess`.

## Modules Touched & Public Test Seams

- **Modules touched:**
  - `src/idat_sync/colab/__init__.py` (new, docstring-only)
  - `src/idat_sync/colab/postprocess.py` (new)
  - `src/idat_sync/colab/widgets.py` (new)
  - `colab.ipynb`
  - `pyproject.toml`
  - `tests/test_colab.py` (new)
  - `tests/test_architecture.py`
  - `agent-os/standards/global/layer-boundaries.md`, `agent-os/standards/testing/composition-and-seams.md`
- **Confirmed public test seams:**
  - `idat_sync.colab.postprocess.postprocess_course_folder`: tested against `tempfile.TemporaryDirectory()` with injected fake `html_to_pdf`, `video_to_mp3`, `get_share_link`, and `write_line` (plus default converter/link-helper tests with patched `importlib.import_module` / `subprocess.check_output`).
  - `idat_sync.colab.widgets.render_login` and `render_course_sync`: tested with fake `AuthService`, fake `sync_service_factory`, fake `ipywidgets`/`IPython.display` module stubs, and captured `write_line`.
  - `tests/test_architecture.py`: peer driving boundary rules (`colab/` vs `infrastructure/`, `bootstrap`, `ui/`), `colab/__init__.py` docstring-only rule, zero-`print()` check, `pyproject.toml` `[project.optional-dependencies].colab` + `colab.ipynb` Cell 1 checks, and Buildozer dep check unaffected.

## Must-Not Constraints

- `colab/` MUST NOT import `idat_sync.infrastructure`, `idat_sync.bootstrap`, or `idat_sync.ui` (and `ui/` MUST NOT import `idat_sync.colab`).
- `colab/` MUST NOT call `print(...)` anywhere.
- `colab/` MUST lazy-load `ipywidgets`, `IPython`, `moviepy`, and `weasyprint` via `importlib.import_module(...)`; `[project].dependencies` and `buildozer.spec` requirements MUST remain unchanged.
- `colab/__init__.py` MUST contain only its module docstring.
- `do_sync()` MUST NOT call `invalidate_cache()` and MUST NOT run `postprocess` when `IDATSyncError` occurs during sync.
- `src/idat_sync/ui/` MUST NOT be moved or renamed.

## Risks / Trade-offs

- **Colab `ipywidgets.Output` stdout capture** -> `sys.stdout.write(f"{line}\n")` with flush matches `print()` inside `with output_widget:` on IPython/Colab; keeping `with login_output:` / `with sync_output:` context managers preserves exact Colab cell rendering.
- **Sequencing relative to `tighten-ui-driving-boundary`** -> `tests/test_architecture.py` and `agent-os/standards/` are touched by both changes; applying and archiving `tighten-ui-driving-boundary` first avoids merge conflicts and ensures `bootstrap.py` / `ui/` boundary tests are already in place when adding `colab/` rules.
