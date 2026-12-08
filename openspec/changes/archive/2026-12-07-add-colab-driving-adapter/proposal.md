# Proposal

## Why

Google Colab (`colab.ipynb`) is `idat-sync`'s primary non-GUI workflow, yet ~180 lines of its Python logic currently live inside notebook JSON excluded from `ruff`, `pylint`, and `mypy`. That forced `tests/test_architecture.py` to `ast.parse` + `exec(...)` cell 3 to test post-processing and let a broken `idat_sync.course_repository.invalidate_cache()` call survive after ADR-0010. Extracting Colab into a peer driving package `src/idat_sync/colab/` brings it under full lint, typecheck, and unit-test coverage while keeping desktop and Android packaging untouched (see [ADR-0012](../../../docs/adr/0012-peer-driving-adapters-and-strict-composition-root.md)).

> **Sequencing note:** Builds on `tighten-ui-driving-boundary` landing first so both driving packages (`ui/` and `colab/`) share the same strict Composition Root boundary rules.

## What Changes

- Add peer driving package `src/idat_sync/colab/` with a docstring-only `__init__.py`, `postprocess.py` (two-pass HTML->PDF, video->MP3, and `xattr` Google Drive share-link collection with injectable converters and `write_line`), and `widgets.py` (`render_login` and `render_course_sync` receiving injected `AuthService` and `sync_service_factory`).
- Lazy-load Colab-only dependencies (`ipywidgets`, `IPython`, `moviepy`, `weasyprint`) via `importlib.import_module(...)` and declare `[project.optional-dependencies] colab = ["ipywidgets", "moviepy", "weasyprint"]` in `pyproject.toml`.
- Shrink `colab.ipynb` to thin Composition Root cells: Cell 1 installs `idat-sync[colab]` plus `apt-get install -y ...`, Cell 2 mounts Google Drive and calls `render_login(auth_service)`, and Cell 3 calls `render_course_sync(auth_service, partial(create_sync_service, config=config))`.
- Remove the stale `invalidate_cache()` call in Colab sync and catch `IDATSyncError` (including `CredentialsExpiredError`) in `do_sync()` to report a clear error and skip post-processing instead of crashing.
- Add direct unit tests in `tests/test_colab.py`, retire the `exec(ast.parse(...))` cell-3 hack in `tests/test_architecture.py`, and add symmetric AST boundary rules for `colab/`, `ui/`, and `bootstrap.py`.
- Update `agent-os/standards/global/layer-boundaries.md` and `agent-os/standards/testing/composition-and-seams.md`.

## Non-Goals

- Adding a terminal CLI driving adapter (`src/idat_sync/cli/`) or modifying `scripts/login_cli.py` (deferred).
- Adding new Colab UI controls (such as a Drive folder picker or `download_recordings` toggle).
- Moving or renaming `src/idat_sync/ui/` or `src/idat_sync/infrastructure/`, or altering `[project].dependencies` / `buildozer.spec`.
- Modifying `GLOSSARY.md`, `domain/`, `application/`, or `infrastructure/`.

## Standards

- `global/layer-boundaries`
- `testing/composition-and-seams`

## Capabilities

### New Capabilities
- `colab-adapter`: Packaged Google Colab driving adapter (`src/idat_sync/colab/`) owning `ipywidgets` authentication and `Course` synchronization UI, idempotent two-pass Drive post-processing, lazy optional dependencies, injectable output without `print()`, and thin `colab.ipynb` launcher cells.

### Modified Capabilities
- `course-synchronization`: Extends `Strict inward package dependency boundary` to include peer driving package `idat_sync.colab` and strict Composition Root isolation, and updates `Non-interactive Colab setup and idempotent Drive post-processing` for `idat-sync[colab]` packaging and direct `idat_sync.colab.postprocess` verification.

## Impact

- **Code:** `src/idat_sync/colab/{__init__.py,postprocess.py,widgets.py}`, `colab.ipynb`, `pyproject.toml`.
- **Tests:** `tests/test_colab.py` (new), `tests/test_architecture.py`.
- **Docs/Standards:** `agent-os/standards/global/layer-boundaries.md`, `agent-os/standards/testing/composition-and-seams.md`.
- **Dependencies:** New optional extra `[project.optional-dependencies].colab`; zero changes to core `[project].dependencies` or Android `buildozer.spec`.
