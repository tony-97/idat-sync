# Proposal

## Why

`src/idat_sync/ui/` currently violates strict Composition Root inversion by importing `create_auth_service` and `create_sync_service` directly from `idat_sync.bootstrap`, forcing UI tests to monkey-patch imports instead of injecting fakes. Meanwhile, `ui/app.py` (560 lines) mixes application lifecycle, `_JsApi` thread marshaling, and OS/Android JNI platform calls, and `ui/sync_frame.py` performs raw `Path.is_dir()`/`Path.is_file()` checks, inspects `is_android()`, and fabricates `application.exceptions.FileSystemError`. Tightening the `ui/` driving boundary now establishes clean, symmetric rules before adding peer driving adapters (see [ADR-0012](../../../docs/adr/0012-peer-driving-adapters-and-strict-composition-root.md)).

## What Changes

- Wire `MainApp` in `src/idat_sync/main.py` using `bootstrap.create_auth_service(config)` and `functools.partial(bootstrap.create_sync_service, config=config)` so `bootstrap.py` stays driving-adapter-agnostic (zero imports from `ui/`) and `ui/` never imports `idat_sync.bootstrap`.
- Update `MainApp.__init__` to receive constructor-injected `auth: AuthService`, `sync_service_factory`, a frozen `AppOptions(preferences_file, log_file_name)` dataclass, optional `window`, and optional `platform: PlatformHost` (staying within `pylint`'s `max-args = 5` and `max-attributes = 7`).
- Introduce `src/idat_sync/ui/platform.py` (`PlatformHost` `Protocol` + `NativePlatformHost`) owning `check_sync_folder`, `open_path`, `pick_folder`, `system_theme`, and `icon_resource_name`.
- Extract `_JsApi` from `src/idat_sync/ui/app.py` into `src/idat_sync/ui/js_api.py` (re-exporting `_JsApi` from `ui/app.py` only if needed by existing test imports or updating test imports cleanly).
- Introduce a `SyncHost` `Protocol` in `src/idat_sync/ui/base.py` (or `ui/sync_frame.py`) and update `SyncFrame` to accept `sync_service_factory` and `log_file_name`, delegating folder checks and file opening to the host and removing `bootstrap`, `config`, `is_android`, `Path.is_dir()`, `path.is_file()`, and `FileSystemError` fabrication from `SyncFrame`.
- Update `tests/test_architecture.py` to forbid `ui/` -> `idat_sync.bootstrap` and `bootstrap.py` -> `idat_sync.ui`, and update the `webview` allowlist to `{"ui/app.py", "ui/platform.py", "infrastructure/sharepoint_auth.py"}`.
- Update UI tests (`tests/test_auth.py`, `tests/test_i18n_ui.py`) to inject fake `AuthService`, `sync_service_factory`, and `PlatformHost` via constructor instead of patching `create_*_service`.
- Update `agent-os/standards/global/layer-boundaries.md` and `agent-os/standards/testing/composition-and-seams.md`.

## Non-Goals

- Moving or renaming `src/idat_sync/ui/` or `src/idat_sync/infrastructure/` (zero PyInstaller, Buildozer, or Vite packaging churn).
- Moving `src/idat_sync/ui/preferences.py` out of `ui/` or behind an `application/` port.
- Splitting `SyncFrame` into multiple classes.
- Changing any user-facing behavior, English status/error strings, `UiMessage` codes, or frontend bundle (`frontend/`).
- Adding the Google Colab or CLI driving adapter (handled in separate change `add-colab-driving-adapter`).

## Standards

- `global/layer-boundaries`
- `testing/composition-and-seams`
- `frontend/i18n-messages`

## Capabilities

### New Capabilities
*(None — pure refactor; `.openspec.yaml` sets `skip_specs: true`.)*

### Modified Capabilities
*(None — zero spec-level behavior changes.)*

## Impact

- **Code:** `src/idat_sync/main.py`, `src/idat_sync/ui/{app.py,base.py,sync_frame.py,platform.py,js_api.py}`.
- **Tests:** `tests/test_architecture.py`, `tests/test_auth.py`, `tests/test_i18n_ui.py`.
- **Docs/Standards:** `agent-os/standards/global/layer-boundaries.md`, `agent-os/standards/testing/composition-and-seams.md`.
- **Dependencies/Packaging:** None.
