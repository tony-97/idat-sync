# Design

## Context

See `proposal.md` for motivation. This refactor implements the GUI side of [ADR-0012](../../../docs/adr/0012-peer-driving-adapters-and-strict-composition-root.md) while preserving [ADR-0001](../../../docs/adr/0001-hexagonal-ports-and-adapters.md), [ADR-0009](../../../docs/adr/0009-frontend-i18n-and-preferences-persistence.md), and [ADR-0011](../../../docs/adr/0011-run-js-custom-event-bridge.md). Strict lint/type gates (`ruff` `ALL`, `pylint` `fail-under = 10.0` with `max-args = 5` and `max-attributes = 7`, `mypy`, and stdlib `unittest`) apply across `src/` and `tests/`.

## Goals / Non-Goals

**Goals:**
- Break all `ui/` -> `bootstrap.py` imports while keeping `bootstrap.py` free of `ui/` imports.
- Isolate OS/Android/filesystem host behavior behind `PlatformHost` (`ui/platform.py`) and isolate JS-thread marshaling in `ui/js_api.py`.
- Replace `patch("idat_sync.ui.*.create_*_service")` and `# type: ignore[arg-type]` host stubs in UI tests with explicit constructor injection and a structural `SyncHost` protocol.
- Enforce the tightened boundaries via AST checks in `tests/test_architecture.py`.

**Non-Goals:**
- Renaming or moving `src/idat_sync/ui/` or `src/idat_sync/infrastructure/`.
- Changing `ui/preferences.py`, `frontend/`, `domain/`, or `application/`.
- Altering any user-visible strings, `UiMessage` payloads, or runtime behavior.

## Decisions

### 1. Composition Root in `main.py`, not `bootstrap.py`
- **Decision:** `src/idat_sync/main.py` constructs `AuthService` (`create_auth_service(config)`), `sync_service_factory = partial(create_sync_service, config=config)`, `AppOptions(preferences_file=config.preferences_file, log_file_name=config.log_file.name)`, and `NativePlatformHost()`, passing them into `MainApp`.
- **Rationale:** Keeping `MainApp` construction in `main.py` keeps `bootstrap.py` 100% driving-adapter-agnostic (zero imports from `ui/` or future peer adapters like `colab/`).
- **Alternative rejected:** Adding `create_main_app(config)` inside `bootstrap.py`, which would make `bootstrap.py` transitively depend on `idat_sync.ui`.

### 2. `AppOptions` and `MainApp` constructor shape (Pylint `max-args = 5`, `max-attributes = 7`)
- **Decision:** Define `SyncServiceFactory = Callable[[Credentials], Awaitable[IDATSync]]` and a frozen dataclass `AppOptions(preferences_file: Path, log_file_name: str = "log.err")` in `ui/app.py`. Signature:
  ```python
  MainApp(
      auth: AuthService,
      sync_service_factory: SyncServiceFactory,
      options: AppOptions,
      window: Any | None = None,
      platform: PlatformHost | None = None,
  )
  ```
  `MainApp` keeps runtime wiring grouped (e.g., `_runtime` or `_options` + `_platform` + `_sync_service_factory` kept within `<= 7` instance attributes, or a small frozen `_AppDeps` holder) so zero `# pylint: disable=too-many-arguments` or `too-many-instance-attributes` suppressions are needed.
- **Alternative rejected:** Passing `SyncConfig` into `MainApp` or `SyncFrame`, which leaks infrastructure config fields (`moodle_base_url`, `sharepoint_host`, `request_delay`, etc.) into `ui/`.

### 3. `ui/platform.py` (`PlatformHost` + `NativePlatformHost`)
- **Decision:** Extract all OS, Android JNI, `webview.FileDialog`, and local desktop directory/file checks into `src/idat_sync/ui/platform.py`:
  - `check_sync_folder(path: Path) -> bool`: returns `True` on Android; on desktop returns `path.is_dir()` (catching `OSError` -> `False` after logging).
  - `open_path(path: Path) -> None`: verifies `path.is_file()` (raising `FileNotFoundError(path)` when missing), then dispatches Android `FileProvider` intent or desktop `os.startfile` / `open` / `xdg-open`.
  - `pick_folder(window: Any, sync_folder: str) -> str`: returns Android `Download/idat-sync` fallback or opens `window.create_file_dialog(webview.FileDialog.FOLDER, directory=...)` starting at `sync_folder` if it exists as a directory else `Path.home()`.
  - `system_theme() -> str | None`: reads Android `UI_MODE_NIGHT_*` via `jnius`, else `None`.
  - `icon_resource_name() -> str | None`: returns `None` on Android, `"icon.ico"` on `win32`, `"icon.png"` otherwise.
- **Rationale:** Isolates all `jnius`, `subprocess`, `os.startfile`, `is_android()`, and desktop folder/file checks behind one testable seam, while `MainApp.pick_folder()` and `MainApp.open_path(path)` remain intact public methods delegating to `self._platform`. `load_ui_html(theme, *, platform=None)` uses `platform.system_theme()` (defaulting to `NativePlatformHost()`).
- **Alternative rejected:** Putting desktop missing-folder checks into `FileSystemPort` / `application/`, which would leak GUI/Android host policy (ADR-0009) into the core hexagon.

### 4. `ui/js_api.py` and `SyncHost` protocol
- **Decision:** Move `_JsApi` verbatim into `src/idat_sync/ui/js_api.py` (re-exporting `_JsApi` from `ui/app.py` only if needed for compatibility with existing imports, or updating internal/test imports cleanly). Define `SyncHost(Protocol)` in `src/idat_sync/ui/base.py` (or `ui/sync_frame.py`) covering the methods `SyncFrame` calls on `self.app` (`loop`, `download_recordings`, `push_state`, `push_progress`, `pick_folder`, `set_sync_folder`, `open_path`, `check_sync_folder`, `switch_to_login`).
- **Decision on `SyncFrame`:** Accept `(app: SyncHost, credentials: Credentials, sync_service_factory: SyncServiceFactory, folder_path: str = "", log_file_name: str = "log.err")`. In `_check_desktop_sync_folder`, call `await asyncio.to_thread(self.app.check_sync_folder, Path(path))` (or delegate directly via `asyncio.to_thread`), and on `False` format `UiText("Could not access local folder", ui_message("fs_read_error"))` with `_with_log_hint(...)` and status `"Sync error: Could not access local folder"` (`sync_error`, `cause=fs_read_error`) — byte-for-byte identical to today without instantiating `FileSystemError` or calling `is_android()` / `Path.is_dir()`. In `open_file`, call `self.app.open_path(path)` directly without `path.is_file()` in `SyncFrame`.

## Modules Touched & Public Test Seams

- **Modules touched:**
  - `src/idat_sync/main.py`
  - `src/idat_sync/ui/platform.py` (new)
  - `src/idat_sync/ui/js_api.py` (new)
  - `src/idat_sync/ui/app.py`
  - `src/idat_sync/ui/base.py`
  - `src/idat_sync/ui/sync_frame.py`
  - `tests/test_architecture.py`, `tests/test_auth.py`, `tests/test_i18n_ui.py`
  - `agent-os/standards/global/layer-boundaries.md`, `agent-os/standards/testing/composition-and-seams.md`
- **Confirmed public test seams:**
  - `idat_sync.ui.platform.NativePlatformHost`: tested directly across Windows/macOS/Linux/Android branches, folder existence/inaccessible errors, missing file `FileNotFoundError`, theme, and icons.
  - `idat_sync.ui.js_api._JsApi`: tested with fake `MainApp`/frames for loop marshaling, `timeout=5`, shutdown safety, and `browse_folder`.
  - `idat_sync.ui.app.MainApp`: tested with injected fake `AuthService`, fake `sync_service_factory`, `AppOptions`, fake `window`, and fake `PlatformHost`.
  - `idat_sync.ui.sync_frame.SyncFrame`: tested with `SyncHost` test double (`_SyncStubMaster` without `# type: ignore[arg-type]`) and injected fake `sync_service_factory`.
  - `tests/test_architecture.py`: AST checks enforcing zero `ui/` -> `idat_sync.infrastructure` / `idat_sync.bootstrap` imports, zero `bootstrap.py` -> `idat_sync.ui` imports, and `webview` confined to `{"ui/app.py", "ui/platform.py", "infrastructure/sharepoint_auth.py"}`.

## Must-Not Constraints

- `ui/` MUST NOT import `idat_sync.infrastructure` or `idat_sync.bootstrap`.
- `bootstrap.py` MUST NOT import `idat_sync.ui` or `idat_sync.colab`.
- `SyncFrame` MUST NOT call `Path.is_dir()`, `Path.is_file()`, `is_android()`, or construct `FileSystemError`.
- `ui/preferences.py` MUST remain in `ui/`.
- English status/error strings and `UiMessage` codes (`fs_read_error`, `open_file_error`, `with_log_hint`, `sync_error`) MUST stay byte-for-byte identical.

## Risks / Trade-offs

- **Existing tests patching `idat_sync.ui.app.is_android` or `create_*_service`** -> Update those tests to test `NativePlatformHost` directly (for OS/Android dispatch) and inject fake `PlatformHost` / `AuthService` / `sync_service_factory` into `MainApp` and `SyncFrame` tests, reducing mock fragility.
- **`SyncFrame.open_file` missing-file behavior when stubbing `open_path`** -> Ensure `NativePlatformHost.open_path` raises `FileNotFoundError` when `not path.is_file()` AND update `_SyncStubMaster.open_path` in `tests/test_auth.py` so missing-file and `OSError` scenarios remain explicitly verified at both `NativePlatformHost` and `SyncFrame` seams.
