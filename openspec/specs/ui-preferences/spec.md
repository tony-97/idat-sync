# ui-preferences Specification

## Purpose

Provides unified file-backed persistence in `preferences.json` for `sync_folder`, `theme`, and `locale` with startup auto-creation and field-by-field repair, startup and reactive theme synchronization across desktop and Android WebViews, sync folder restoration across restarts and logout, and desktop pre-sync directory validation.

## Requirements

### Requirement: Unified Preferences model and direct-save validation

`src/idat_sync/ui/preferences.py` SHALL replace `load_locale` and `save_locale` with a frozen `Preferences(sync_folder: str = "", theme: ThemeSetting = "", locale: LocaleSetting = "", download_recordings: bool = True)` dataclass, `SUPPORTED_THEMES = frozenset({"light", "dark"})`, `is_supported_theme`, `load_preferences(path)`, and `save_preferences(path, prefs)` (retaining `SUPPORTED_LOCALES` and `is_supported_locale`). `save_preferences` SHALL validate all fields (`locale` in `{"", "en", "es"}`, `theme` in `{"", "light", "dark"}`, `sync_folder` as `str` trimmed via `.strip()`, `download_recordings` via strict `isinstance(..., bool)`), warn and skip writing if invalid, write UTF-8 JSON (`ensure_ascii=False, indent=2`) via `path.write_text`, and log a warning without raising on `OSError`. Verified at `src/idat_sync/ui/preferences.py`.

#### Scenario: Invalid values passed directly to save_preferences are rejected
- **WHEN** `save_preferences(path, Preferences(locale="fr"))`, `save_preferences(path, Preferences(theme="neon"))`, or `save_preferences(path, Preferences(download_recordings=1))` (or `"true"`) is called
- **THEN** a warning is logged and `path` is not created or modified

#### Scenario: UTF-8 paths are written with readable formatting
- **WHEN** `save_preferences(path, Preferences(sync_folder="  /Cursos/Educación  ", theme="dark", locale="es", download_recordings=False))` is called
- **THEN** `path` is created with UTF-8 `indent=2` JSON containing `{"sync_folder": "/Cursos/Educación", "theme": "dark", "locale": "es", "download_recordings": false}` without ASCII escaping

### Requirement: Auto-creation and field-by-field repair on preferences load

`load_preferences(path)` SHALL NOT check `Path(sync_folder).is_dir()` on load. When `path` is missing, unreadable (`OSError`), invalid JSON, or non-object, it SHALL log a warning, write default `{"sync_folder": "", "theme": "", "locale": "", "download_recordings": true}`, and return `Preferences()`. When `path` is a JSON object with missing keys, extra keys, invalid values, or unstripped `sync_folder`, it SHALL preserve valid fields, heal bad/missing string fields to `""` and bad/missing `download_recordings` (validated with strict `isinstance(value, bool)`) to `True` (logging warnings for invalid values or extra keys, and upgrading missing keys without warning), and save the normalized 4-key file. Already valid normalized files MUST NOT be rewritten. Write `OSError` SHALL log a warning without raising. Verified at `src/idat_sync/ui/preferences.py`.

#### Scenario: Missing preferences.json creates and saves defaults
- **WHEN** `load_preferences(path)` is called and `path` does not exist
- **THEN** a warning is logged, `path` is created with `{"sync_folder": "", "theme": "", "locale": "", "download_recordings": true}`, and `Preferences()` is returned

#### Scenario: Malformed JSON or non-object root resets and saves defaults
- **WHEN** `load_preferences(path)` reads `"{not-json"` or `"[]"`
- **THEN** a warning is logged, `path` is overwritten with default `{"sync_folder": "", "theme": "", "locale": "", "download_recordings": true}`, and `Preferences()` is returned

#### Scenario: Partially valid or legacy object preserves valid fields and repairs the rest
- **WHEN** `load_preferences(path)` reads a legacy 3-key object `{"sync_folder": "/Cursos", "theme": "dark", "locale": "es"}` or `{"locale": "es", "theme": "neon", "sync_folder": "  /Cursos/Educación  ", "download_recordings": 0, "extra": 1}`
- **THEN** the legacy 3-key object upgrades silently (no warning logged) to 4-key JSON with `"download_recordings": true`, while the invalid object preserves valid fields, heals invalid string fields to `""` and non-`bool` `download_recordings` (`0`, `"false"`) to `True`, drops extra keys, saves the normalized 4-key UTF-8 JSON, and logs warnings for invalid values or extra keys

#### Scenario: Already valid normalized file is not rewritten on load
- **WHEN** `load_preferences(path)` reads a valid 4-key JSON object whose values are already valid and normalized
- **THEN** the parsed `Preferences` is returned and `path` is not rewritten

### Requirement: MainApp and _JsApi preference state and setters

`MainApp` in `src/idat_sync/ui/app.py` SHALL load `Preferences` in `__init__` (`self.locale`, `self.theme`, `self.sync_folder`, `self.download_recordings`), merge `"locale"`, `"theme"`, and `"download_recordings"` into `get_state()`, and expose `set_locale`, `set_theme`, `set_sync_folder`, and `set_download_recordings`. `_JsApi` SHALL expose `set_locale`, `set_theme`, and `set_download_recordings` on the app loop and MUST NOT expose `set_folder_path`. Invalid values SHALL be ignored without writing or pushing state (`set_sync_folder` ignores non-string or blank inputs and saves without double-pushing state; `set_download_recordings` rejects any non-`bool` including `0`/`1`/`"false"`/`None`). Write `OSError` SHALL log a warning while keeping in-memory updates and state pushes without raising or setting `frame.error`. Verified at `MainApp` and `_JsApi` (`src/idat_sync/ui/app.py`).

#### Scenario: Persisting and reloading theme, locale, and sync_folder across restarts
- **WHEN** `set_locale("es")`, `set_theme("dark")`, `set_download_recordings(False)`, and `SyncFrame.set_folder_path("/path/Educación")` run on a `MainApp` and a new `MainApp` is constructed with the same `config.preferences_file`
- **THEN** `preferences.json` stores `{"sync_folder": "/path/Educación", "theme": "dark", "locale": "es", "download_recordings": false}`, and the new `MainApp` restores all four values

#### Scenario: Invalid theme passed to set_theme is ignored
- **WHEN** `app.set_theme("sepia")`, `app.set_theme("")`, or `app.set_theme(None)` is called
- **THEN** `app.theme` is unchanged, `preferences.json` is not rewritten, and no state update is pushed

#### Scenario: Non-bool download_recordings passed to set_download_recordings is ignored
- **WHEN** `app.set_download_recordings(0)`, `app.set_download_recordings(1)`, `app.set_download_recordings("false")`, or `app.set_download_recordings(None)` is called
- **THEN** `app.download_recordings` is unchanged, `preferences.json` is not rewritten, and no state update is pushed

#### Scenario: Write OSError during set_theme still applies theme in memory
- **WHEN** `Path.write_text` raises `OSError` during `app.set_theme("dark")` or `app.set_download_recordings(False)`
- **THEN** a warning is logged, `app.get_state()` reflects the updated value in memory, state is pushed to the window, and no exception or `frame.error` is produced

### Requirement: Startup theme injection and folder picker initial directory

`load_ui_html(initial_state: Mapping[str, Any], *, platform: PlatformHost | None = None) -> str` in `src/idat_sync/ui/app.py` SHALL read `"theme"` and `"locale"` from `initial_state`, inject `data-theme="{resolved_theme}"` onto `<html>` when persisted theme or `platform.system_theme()` is `"light"` or `"dark"` (persisted theme overriding system theme), and resolve `locale` via `platform.system_locale()` (OS locale on desktop, `Locale.getDefault()` on Android, defaulting to `"en"`) when unset to set `<html lang="{resolved_locale}">` and select the matching pre-rendered fragment. `MainApp.run()` SHALL pass `self.get_state()` and `platform=self._deps.platform` to `load_ui_html`. Desktop `MainApp.pick_folder()` SHALL pass `directory=self.sync_folder` to `create_file_dialog` when `self.sync_folder` exists as a directory, else `str(Path.home())`. Verified at `load_ui_html`, `PlatformHost`, and `MainApp` (`tests/test_auth.py`).

#### Scenario: Persisted theme overrides Android system theme in load_ui_html
- **WHEN** `load_ui_html({"view": "login", "theme": "light"}, platform=dark_platform)` is called while Android night mode is dark
- **THEN** the returned HTML opens with `<html` containing `data-theme="light"` rather than `"dark"`

#### Scenario: Unset locale resolves via PlatformHost.system_locale for startup HTML
- **WHEN** `load_ui_html({"view": "login", "locale": ""}, platform=es_platform)` is called where `platform.system_locale()` returns `"es"`, versus a platform with an unsupported or unknown system locale
- **THEN** the Spanish platform produces `lang="es"` with the Spanish pre-rendered fragment, while an unsupported or unknown system locale defaults to `lang="en"` with the English fragment, and a persisted `"en"` or `"es"` in `initial_state` overrides `platform.system_locale()`

#### Scenario: Desktop folder picker opens at saved sync_folder when it exists
- **WHEN** `app.sync_folder` points to an existing directory and `app.pick_folder()` runs on desktop
- **THEN** `window.create_file_dialog` receives `directory=app.sync_folder`; when unset or missing on disk, it receives `str(Path.home())`

### Requirement: SyncFrame folder restoration and logout retention

`SyncFrame.__init__` in `src/idat_sync/ui/sync_frame.py` SHALL accept optional `folder_path: str = ""`, and `MainApp.switch_to_sync()` SHALL pass `folder_path=self.sync_folder`. `SyncFrame.set_folder_path(path)` SHALL update `self.folder_path`, delegate persistence to `self.app.set_sync_folder(path)` when `self.app is not None`, and call `self._notify()`. `SyncFrame.do_logout()` MUST NOT clear `sync_folder`, `theme`, `locale`, or `download_recordings` from `MainApp` or `preferences.json`. Verified at `SyncFrame` (`src/idat_sync/ui/sync_frame.py`) and `MainApp` (`src/idat_sync/ui/app.py`).

#### Scenario: Logout preserves sync_folder across re-authentication
- **WHEN** a user selects a folder and disables `download_recordings`, logs out via `SyncFrame.do_logout()`, and signs back in via `MainApp.switch_to_sync()`
- **THEN** `preferences.json` and `MainApp` retain `sync_folder`, `theme`, `locale`, and `download_recordings == False`, and the new `SyncFrame` initializes with `folder_path == app.sync_folder`

### Requirement: Desktop missing-folder pre-sync guard

At the start of `SyncFrame._execute_sync()` (covering both `do_sync()` and `sync_course()`), when `not is_android()`, `SyncFrame` SHALL verify `Path(path).is_dir()` (catching `OSError`) BEFORE `_prepare_sync_run()`, `self._busy`, or Moodle/`IDATSync.sync_courses()` calls. On failure, it SHALL log the error and call `self._set_error_status(FileSystemError(...))` (reusing `fs_read_error`), leaving existing course rows and persisted `sync_folder` untouched. Android (`is_android()`) SHALL skip this pre-check. Verified at `SyncFrame` (`src/idat_sync/ui/sync_frame.py`).

#### Scenario: Desktop sync fails fast when saved sync_folder is missing
- **WHEN** `not is_android()`, `frame.folder_path` points to a deleted or non-directory path, and `frame.do_sync()` or `frame.sync_course(course_id)` is called
- **THEN** `_execute_sync()` fails fast without creating the directory, calling `sync_courses()`, or resetting course rows, setting `error` to `"Could not access local folder. Check log.err for details."` with `fs_read_error` while keeping `frame.folder_path` and `preferences.json` unchanged

#### Scenario: Android skips desktop missing-folder pre-check
- **WHEN** `is_android()` is `True` and `frame.folder_path` points to a not-yet-created `Download/idat-sync` path
- **THEN** `frame.do_sync()` proceeds to `IDATSync.sync_courses()` instead of failing the pre-check

### Requirement: Frontend theme state hydration and persisted 2-state toggle

The SolidJS frontend (`types.ts`, `bridge.ts`, `theme.ts`, `App.tsx`, rebuilt into `src/idat_sync/ui/index.html`) SHALL define `Theme = "light" | "dark"`, `theme: Theme | ""` on `AppState` (default `""`), and `set_theme(theme: Theme)` on `PywebviewApi`. `App` SHALL sync `appState.theme` to `document.documentElement.dataset.theme` ONLY when `"light"` or `"dark"` and MUST NOT clear `dataset.theme` when `""`. `toggleTheme()` SHALL update the DOM immediately and call `api.set_theme(next)`. Verified via `npm run typecheck`, `npm run build`, and `tests/test_ui_smoke.py`.

#### Scenario: Toggling theme updates DOM immediately and calls Python bridge
- **WHEN** the user clicks the theme toggle button while the effective theme is light
- **THEN** `document.documentElement.dataset.theme` becomes `"dark"` immediately and `api.set_theme("dark")` is invoked

#### Scenario: Unset theme preserves Android startup data-theme attribute
- **WHEN** `appState.theme` hydrates as `""` and `<html data-theme="dark">` was injected at startup on Android
- **THEN** `document.documentElement.dataset.theme` remains `"dark"`

### Requirement: Frontend download-recordings toggle and state hydration

The SolidJS frontend (`types.ts`, `bridge.ts`, `Icons.tsx`, `Sidebar.tsx`, `i18n/en.ts`, `i18n/es.ts`, rebuilt into `src/idat_sync/ui/index.html`) SHALL add `download_recordings: boolean` on `AppState` (default `true`), `set_download_recordings(enabled: boolean)` on `PywebviewApi`, and a localized top-bar toggle button disabled only while `is_syncing`. Verified via `npm run typecheck`, `npm run build`, and `tests/test_ui_smoke.py`.

#### Scenario: Hydrating download_recordings default and toggling via top-bar button
- **WHEN** `normalizeState` receives a partial state omitting `download_recordings`, or the user clicks the top-bar recordings toggle while `is_syncing` is `false`
- **THEN** `appState.download_recordings` defaults to `true` when omitted, and clicking the toggle calls `api.set_download_recordings(!appState.download_recordings)`

#### Scenario: Rendering localized responsive top-bar toggle and disabling only during sync
- **WHEN** the top bar renders on desktop vs narrow mobile (`max-sm`), and when `is_syncing` is `true` vs when only `refresh_course` or `download_item` is active
- **THEN** the button renders a video icon with localized `"Recordings"` (`en`) / `"Grabaciones"` (`es`) text on desktop and hides the label text on `max-sm` (keeping `active={appState.download_recordings}`, `aria-pressed`, and localized tooltip), and is disabled only while `appState.is_syncing` is `true`
