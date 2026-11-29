# Tasks

## 1. Unified Preferences Store (`src/idat_sync/ui/preferences.py`)

- [x] 1.1 Replace `load_locale` / `save_locale` with frozen `Preferences(sync_folder, theme, locale)`, `SUPPORTED_THEMES`, `is_supported_theme`, `load_preferences(path)`, and `save_preferences(path, prefs)` (auto-create on missing/unreadable/corrupt/non-object, field-by-field repair without rewriting already-normalized files, `.strip()` on `sync_folder`, direct-call validation, `ensure_ascii=False, indent=2`, warning-only `OSError`), and verify via `python -m unittest tests.test_i18n_ui`.

## 2. MainApp, `_JsApi`, and Startup Theme Injection (`src/idat_sync/ui/app.py`)

- [x] 2.1 Isolate `SyncConfig.preferences_file` under `tmpdir` in `tests/test_auth.py` fixtures that construct `MainApp`, wire `MainApp` (`locale`, `theme`, `sync_folder`, `get_state()`, `set_locale`, `set_theme`, `set_sync_folder`) and `_JsApi.set_theme` (keeping `_JsApi` without `set_folder_path`), and verify persistence, invalid-value rejection, and write-`OSError` resilience via `python -m unittest tests.test_i18n_ui tests.test_auth`.
- [x] 2.2 Update `load_ui_html(theme: ThemeSetting = "")`, `MainApp.run()` (passing `theme=self.theme`), and desktop `MainApp.pick_folder()` (starting at `self.sync_folder` when it exists as a directory, else `Path.home()`), and verify desktop/Android theme injection and picker directory selection via `python -m unittest tests.test_auth`.

## 3. SyncFrame Restoration and Desktop Pre-Sync Folder Guard (`src/idat_sync/ui/sync_frame.py`)

- [x] 3.1 Add optional `folder_path: str = ""` to `SyncFrame.__init__` (passed from `MainApp.switch_to_sync()`), delegate persistence from `SyncFrame.set_folder_path()` to `self.app.set_sync_folder()`, and verify restoration across restart and `do_logout()` via `python -m unittest tests.test_i18n_ui tests.test_auth`.
- [x] 3.2 Add the desktop (`not is_android()`) `Path(path).is_dir()` pre-check (catching `OSError`) at the start of `SyncFrame._execute_sync()` before `_prepare_sync_run()` and `self._busy`, failing fast with `_set_error_status(FileSystemError(...))` while leaving course rows and persisted `sync_folder` intact and skipping the check on Android; verify both `do_sync()` and `sync_course()` via `python -m unittest tests.test_i18n_ui tests.test_auth`.

## 4. Frontend Theme Sync and Bundle (`frontend/`)

- [x] 4.1 Add `Theme`, `AppState.theme`, and `PywebviewApi.set_theme` in `frontend/src/types.ts` and `frontend/src/bridge.ts`, add `useThemeSync()` in `frontend/src/format.ts` / `frontend/src/App.tsx` (preserving Android's startup `data-theme` when `appState.theme === ""`), update `toggleTheme()` to call `callApi("set_theme", next)`, rebuild `src/idat_sync/ui/index.html`, and verify via `npm --prefix frontend run typecheck`, `npm --prefix frontend run build`, and `python -m unittest tests.test_auth`.

## 5. Full Verification

- [x] 5.1 Run the full test suite, typecheck, and linters (`python -m unittest`, `ruff check .`, `pylint src tests`, `mypy src`, `npm --prefix frontend run typecheck`, `npm --prefix frontend run build`) and verify no stray `./preferences.json` exists in the repository root.
