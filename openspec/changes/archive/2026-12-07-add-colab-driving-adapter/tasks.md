# Tasks

## 1. Colab Drive Post-Processing (`colab/postprocess.py`)

- [x] 1.1 Add unit tests in `tests/test_colab.py` covering two-pass `postprocess_course_folder` staleness checks (`.html` -> `.pdf`, `video/*` -> `.mp3`), deduplicated `(recordings, links)` collection skipping source files, no-audio video skip, `xattr` share-link formatting, lazy `importlib.import_module` loading, and injectable `write_line` without `print()`; implement `src/idat_sync/colab/__init__.py` (docstring-only) and `src/idat_sync/colab/postprocess.py`, and verify `python -m unittest tests.test_colab` passes.

## 2. Colab Widgets (`colab/widgets.py`)

- [x] 2.1 Add unit tests in `tests/test_colab.py` for `render_login` (existing `Credentials` short-circuit, interactive username/password/MFA login flow, and `IDATSyncError` retry reporting using fake `AuthService` and stub `ipywidgets`/`IPython.display`) and implement `render_login` in `src/idat_sync/colab/widgets.py`; verify `python -m unittest tests.test_colab` passes.
- [x] 2.2 Add unit tests in `tests/test_colab.py` for `render_course_sync` (missing `Credentials` notice, `Course` dropdown rendering, syncing into `sync_root / safe_filename(course.name)` without calling `invalidate_cache()`, streaming `SyncEvent`s + post-processed `recordings`/`links` via `write_line`, and catching `CredentialsExpiredError`/`IDATSyncError` without calling `postprocess`), implement `render_course_sync` in `src/idat_sync/colab/widgets.py`, and verify `python -m unittest tests.test_colab` passes.

## 3. Packaging, Thin `colab.ipynb`, Boundaries & Standards

- [x] 3.1 Update `tests/test_architecture.py` to enforce peer driving boundaries (`colab/` never imports `infrastructure/`, `bootstrap`, or `ui/`; `ui/`, `domain/`, `application/`, and `bootstrap.py` never import `colab/`), require docstring-only `colab/__init__.py`, verify `[project.optional-dependencies].colab` in `pyproject.toml` and non-interactive `idat-sync[colab]` + thin launcher cells in `colab.ipynb`, and retire the `exec(ast.parse(...))` cell-3 test; update `pyproject.toml`, `colab.ipynb`, `agent-os/standards/global/layer-boundaries.md`, and `agent-os/standards/testing/composition-and-seams.md`, and verify `python -m unittest tests.test_architecture tests.test_colab` passes.

## 4. Full Verification

- [x] 4.1 Run the full test suite (`python -m unittest`), typecheck (`mypy src tests`), and lint (`ruff check .` and `pylint src tests`), verifying zero errors and a `10.0/10.0` Pylint score without Colab optional dependencies installed.
