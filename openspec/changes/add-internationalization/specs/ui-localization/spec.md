# Spec Delta

## Purpose

Provides English (`en`) and Spanish (`es`) UI localization for IDAT Sync across the SolidJS frontend and Python UI controllers, with automatic browser-locale detection, file-backed locale persistence across desktop and Android restarts, and additive structured backend message payloads.

## ADDED Requirements

### Requirement: Preferences file configuration in SyncConfig and load_config

`SyncConfig` in `src/idat_sync/config.py` SHALL define `preferences_file: Path = Path("./preferences.json")`, normalized via `_normalize_path`. `load_config(root)` SHALL default `preferences_file` to `root_dir / "preferences.json"` alongside `session_file` and `log_file`, and SHALL accept overrides from `config.json` (`"preferences_file"`) and environment variable `IDAT_SYNC_PREFERENCES_FILE` with env taking precedence over JSON. Verified at the `SyncConfig` and `load_config` (`src/idat_sync/config.py`) seams.

#### Scenario: Default preferences file under root directory
- **WHEN** `load_config(root_dir)` is called without a `preferences_file` override
- **THEN** `config.preferences_file` equals `root_dir / "preferences.json"`

#### Scenario: Environment override takes precedence over config.json
- **WHEN** `config.json` sets `preferences_file` and `IDAT_SYNC_PREFERENCES_FILE` is set in the environment
- **THEN** `config.preferences_file` equals the path from `IDAT_SYNC_PREFERENCES_FILE`

### Requirement: File-backed locale preference persistence on MainApp

`MainApp` in `src/idat_sync/ui/app.py` SHALL own `self.locale: str` (`"en"`, `"es"`, or `""`), loading it at initialization from `config.preferences_file` via a `src/idat_sync/ui/` helper without introducing any new `domain/`, `application/`, or `infrastructure/` modules. `MainApp.get_state()` SHALL include `"locale": self.locale` merged into the active frame's serialized state so `LoginFrame` and `SyncFrame` stay unaware of locale persistence. `MainApp` SHALL expose `set_locale(locale: str) -> None` and `_JsApi` SHALL expose `set_locale(locale: str) -> None`. Only `"en"` and `"es"` SHALL be accepted; missing, malformed JSON, unreadable, or unsupported values on disk SHALL log a warning and resolve to `""`; unsupported values passed to `set_locale` SHALL be ignored without writing to disk or pushing state; write `OSError` failures during `set_locale` SHALL log a warning while still updating `self.locale` in memory and pushing state without raising or setting `frame.error`. Verified at the `MainApp` and `_JsApi` (`src/idat_sync/ui/app.py`) and `src/idat_sync/ui/preferences.py` seams.

#### Scenario: Persisting and reloading a valid locale
- **WHEN** `app.set_locale("es")` is called and a new `MainApp` is constructed with the same `config.preferences_file`
- **THEN** `preferences.json` stores `{"locale": "es"}`, `app.get_state()["locale"]` is `"es"`, and the new `MainApp` loads `locale == "es"`

#### Scenario: Corrupt or unsupported preferences file falls back to unset
- **WHEN** `preferences.json` contains malformed JSON or `{"locale": "fr"}`
- **THEN** `MainApp` logs a warning and exposes `get_state()["locale"] == ""`

#### Scenario: Invalid locale passed to set_locale is ignored
- **WHEN** `app.set_locale("fr")` is called
- **THEN** `self.locale` is unchanged, `preferences.json` is not written, and no state update is pushed

#### Scenario: Write failure still applies locale in memory
- **WHEN** writing `preferences.json` raises `OSError` during `app.set_locale("es")`
- **THEN** a warning is logged, `app.get_state()["locale"]` becomes `"es"`, state is pushed to the window, and no exception or `frame.error` is produced

### Requirement: Additive structured UiMessage payloads for backend status and errors

`src/idat_sync/ui/error_format.py` SHALL preserve `format_ui_error(exc: IDATSyncError) -> str` returning the existing English summaries and SHALL also provide a structured formatter returning a `UiMessage` mapping (`{"code": str, "params"?: dict[str, str | int], "cause"?: UiMessage}`) covering all 11 error cases (`auth_mfa`, `auth_timeout`, `auth_sharepoint`, `auth_credentials`, `credentials_expired`, `credential_store_error`, `fs_write_error`, `fs_read_error`, `remote_http_error`, `remote_network_error`, `remote_service_error`, `unexpected_sync_error`). `LoginFrame.to_dict()` SHALL include additive `"error_msg"` alongside `"error"`. `SyncFrame.to_dict()` SHALL include additive `"status_msg"` and `"error_msg"` alongside `"status"` and `"error"`, representing compound log-hint errors with `{"code": "with_log_hint", "params": {"log_file": ...}, "cause": <inner UiMessage>}` and compound sync-error statuses with `{"code": "sync_error", "cause": <inner UiMessage>}`. `CourseTree` SHALL preserve `RowStatus` string values and include additive `"error_msg"` alongside `"error"` on serialized `FileNode` items and `ActivityFailedItem` entries. All existing English `status`, `error`, and `RowStatus` values MUST remain unchanged. Verified at the `idat_sync.ui.error_format`, `LoginFrame`, `SyncFrame`, and `CourseTree` seams.

#### Scenario: Login error emits paired English string and structured error_msg
- **WHEN** `LoginFrame.do_login()` catches an `AuthenticationError(reason="timeout")`
- **THEN** `to_dict()["error"]` equals `"Sign-in timed out — try again"` and `to_dict()["error_msg"]` equals `{"code": "auth_timeout"}`

#### Scenario: Sync error with log hint composes cause recursively
- **WHEN** `SyncFrame` handles a `RemoteServiceError("boom", service="Moodle", status_code=500)`
- **THEN** `to_dict()["error_msg"]` equals `{"code": "with_log_hint", "params": {"log_file": config.log_file.name}, "cause": {"code": "remote_http_error", "params": {"service": "Moodle", "status_code": 500}}}` and `to_dict()["status_msg"]` equals `{"code": "sync_error", "cause": {"code": "remote_http_error", "params": {"service": "Moodle", "status_code": 500}}}` while `error` and `status` retain their exact English strings

#### Scenario: Failed file download carries error_msg in both tree and activity snapshot
- **WHEN** `SyncFrame` handles `TaskDownloadFailed` with `FileSystemError("disk full", operation="write")`
- **THEN** both the serialized `FileNode` and the `activity["failed"]` entry include `"error": "Could not save file to disk"` and `"error_msg": {"code": "fs_write_error"}`

#### Scenario: Sync completion emits sync_done status_msg
- **WHEN** `SyncFrame` completes synchronization with no errors
- **THEN** `to_dict()["status"]` equals `"Sync done."` and `to_dict()["status_msg"]` equals `{"code": "sync_done"}`

### Requirement: Frontend zero-dependency English and Spanish localization

The SolidJS frontend (`frontend/src/i18n/`) SHALL bundle `en` and `es` translation dictionaries statically into `src/idat_sync/ui/index.html` with zero new runtime or dev dependencies in `frontend/package.json` and compile-time key parity enforced by TypeScript (`tsc --noEmit`). When `appState.locale` is `""`, the frontend SHALL auto-detect the initial locale from `navigator.language` (`es*` case-insensitively resolves to `"es"`, all other values resolve to `"en"`). When `appState.locale` is `"en"` or `"es"`, that persisted locale SHALL override auto-detection. Both `AuthOnboarding` and `Sidebar` SHALL render a compact `EN / ES` toggle button next to the theme button that updates the active locale immediately and calls `callApi("set_locale", next)`. Changing the active locale SHALL update `document.documentElement.lang` reactively, translate all UI copy, `RowStatus` labels/subtitles, and backend `status_msg` / `error_msg` payloads (falling back to raw `status` / `error` when a structured message is absent or unrecognized), and translate the `"Other"` fallback term display label to `"Otros"` in Spanish while preserving the raw term string passed to `toggle_term`. `SyncBar` SHALL detect sync completion via `appState.status_msg?.code === "sync_done"` (with fallback to `appState.status === "Sync done."`). The native window title (`"IDAT Sync"`), synced disk folder names (`recordings_folder_name`, `week_folder_prefix`), and locale-neutral byte/speed formatting in `frontend/src/format.ts` MUST NOT change when switching locales. Verified at the `frontend/` TypeScript (`npm run typecheck`), Vite single-file bundle (`npm run build` -> `src/idat_sync/ui/index.html`), and `tests/test_architecture.py` seams.

#### Scenario: Auto-detection selects Spanish for es-* browser locales
- **WHEN** `appState.locale` is `""` and `navigator.language` is `"es-PE"`
- **THEN** the active frontend locale resolves to `"es"` and `<html lang="es">` is set

#### Scenario: Manual toggle switches language immediately and persists via bridge
- **WHEN** the user clicks the `EN / ES` toggle button while active locale is `"en"`
- **THEN** the UI switches to Spanish immediately, `<html lang="es">` is updated, and `callApi("set_locale", "es")` is invoked

#### Scenario: Missing translation key fails typecheck
- **WHEN** a key is present in `frontend/src/i18n/en.ts` (or in `RowStatus` / `MessageCode`) but omitted from `frontend/src/i18n/es.ts`
- **THEN** `npm run typecheck` fails with a TypeScript compile error
