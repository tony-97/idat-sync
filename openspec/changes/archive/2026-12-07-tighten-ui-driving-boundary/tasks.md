# Tasks

## 1. PlatformHost Seam (`ui/platform.py`)

- [x] 1.1 Add unit tests for `NativePlatformHost` (`check_sync_folder` on desktop existing/missing/`OSError` and Android bypass, `open_path` missing-file `FileNotFoundError` + Windows/macOS/Linux/Android `FileProvider` dispatch, `pick_folder` saved/fallback/Android paths, `system_theme`, and `icon_resource_name`), then implement `PlatformHost` and `NativePlatformHost` in `src/idat_sync/ui/platform.py` and verify `python -m unittest tests.test_auth` passes.

## 2. JS Bridge Extraction (`ui/js_api.py`)

- [x] 2.1 Add/point `_JsApi` loop-marshaling, shutdown-safety, and `browse_folder` tests at `idat_sync.ui.js_api._JsApi`, move `_JsApi` out of `src/idat_sync/ui/app.py` into `src/idat_sync/ui/js_api.py`, and verify `python -m unittest tests.test_webview_bridge tests.test_auth tests.test_i18n_ui` passes.

## 3. SyncFrame Injection & Host Protocol (`ui/base.py`, `ui/sync_frame.py`)

- [x] 3.1 Update `SyncFrame` tests in `tests/test_auth.py` and `tests/test_i18n_ui.py` to pass `SyncHost` stubs (without `# type: ignore[arg-type]`) and injected `sync_service_factory` + `log_file_name` (dropping `patch("idat_sync.ui.sync_frame.create_sync_service")` and `is_android` patches), then define `SyncHost` in `src/idat_sync/ui/base.py`, refactor `SyncFrame` to delegate `check_sync_folder` and `open_path` to `self.app` without importing `bootstrap`, `config`, or `FileSystemError`, and verify `python -m unittest tests.test_auth tests.test_i18n_ui` passes with identical `UiMessage` and error strings.

## 4. Strict Composition Root (`main.py`, `ui/app.py`) & Architecture Guardrails

- [x] 4.1 Update `MainApp` tests in `tests/test_auth.py` and `tests/test_i18n_ui.py` to inject fake `AuthService`, `sync_service_factory`, `AppOptions`, and `PlatformHost` (dropping `patch("idat_sync.ui.app.create_auth_service")` and `is_android` patches), refactor `MainApp` in `src/idat_sync/ui/app.py` and wire it in `src/idat_sync/main.py` via `create_auth_service` + `functools.partial(create_sync_service, config=config)` + `NativePlatformHost()`, and verify `python -m unittest tests.test_auth tests.test_i18n_ui tests.test_webview_bridge` passes.
- [x] 4.2 Add AST boundary tests in `tests/test_architecture.py` forbidding `ui/` -> `idat_sync.bootstrap` and `bootstrap.py` -> `idat_sync.ui`, updating the `webview` allowlist to `{"ui/app.py", "ui/platform.py", "infrastructure/sharepoint_auth.py"}`, update `agent-os/standards/global/layer-boundaries.md` and `agent-os/standards/testing/composition-and-seams.md` to document the new seams, and verify `python -m unittest tests.test_architecture` passes.

## 5. Full Verification

- [x] 5.1 Run the full test suite (`python -m unittest`), typecheck (`mypy src tests`), and lint (`ruff check .` and `pylint src tests`), verifying zero errors and a `10.0/10.0` Pylint score.
