# Design

## Context

See [proposal.md](./proposal.md) for motivation and scope, and [specs/ui-preferences/spec.md](./specs/ui-preferences/spec.md) for behavioral contracts. Long-lived architectural choices are recorded in:
- [ADR-0005](../../../docs/adr/0005-platformdirs-gui-root-and-file-credentials.md) (`platformdirs` per-user root for runtime files)
- [ADR-0008](../../../docs/adr/0008-vite-solidjs-single-file-ui.md) (Vite + SolidJS single-file `src/idat_sync/ui/index.html` over `pywebview`)
- [ADR-0009](../../../docs/adr/0009-frontend-i18n-and-preferences-persistence.md) (frontend-owned i18n, additive `UiMessage`, and unified file-backed UI preferences in `preferences.json`)

Existing tests in `tests/test_auth.py` assert `_JsApi` has no `set_folder_path`, invoke `load_ui_html()` with zero arguments, and in several places construct `SyncConfig(session_file=Path(tmpdir) / ...)` without setting `preferences_file`.

## Goals / Non-Goals

**Goals:**
- Persist `sync_folder`, `theme`, and `locale` together in `SyncConfig.preferences_file` with startup auto-creation and field-by-field repair.
- Prevent light/dark startup flash on desktop and honor persisted theme over Android's `_android_system_theme()`.
- Restore `sync_folder` into `SyncFrame` across restarts and logout while failing fast on desktop if a previously saved directory was deleted or unmounted.
- Keep `domain/`, `application/`, `infrastructure/`, and `src/idat_sync/config.py` untouched (respecting `global/layer-boundaries`).

**Non-Goals:**
- See [proposal.md](./proposal.md) Non-Goals (3-state theme cycle, Android SAF picker, load-time `is_dir()` checks, new i18n keys, `GLOSSARY.md` edits).

## Decisions

### 1. Frozen `Preferences` model and field-by-field healing in `src/idat_sync/ui/preferences.py`
- Replace `load_locale` / `save_locale` with:
  - `Theme = Literal["light", "dark"]`, `ThemeSetting = Literal["light", "dark", ""]`, `SUPPORTED_THEMES = frozenset({"light", "dark"})`, `is_supported_theme`.
  - `@dataclass(frozen=True) class Preferences: sync_folder: str = ""; theme: ThemeSetting = ""; locale: LocaleSetting = ""`.
  - `load_preferences(path: Path) -> Preferences`: reads JSON; on `OSError` / `ValueError` / non-`dict` root, logs a warning, calls `save_preferences(path, Preferences())`, and returns `Preferences()`. On a `dict`, validates each field independently (`sync_folder` must be `str`, stripped; `theme` must be `""` or in `SUPPORTED_THEMES`; `locale` must be `""` or in `SUPPORTED_LOCALES`), logs warnings for invalid values or unknown keys, and calls `save_preferences(path, repaired)` only when the file differs from the normalized 3-key dict (`raw != expected`).
  - `save_preferences(path: Path, prefs: Preferences) -> None`: validates all three fields (logging a warning and returning without writing if invalid), creates parent directories, and writes `json.dumps(..., ensure_ascii=False, indent=2)` via `path.write_text(..., encoding="utf-8")`, catching and logging `OSError`.
- *Alternatives considered*:
  - Atomic `.part` + `replace()` swap (rejected as unnecessary complexity for small UI preferences and breaks existing `Path.write_text` error-injection seam).
  - Keeping legacy `load_locale`/`save_locale` wrappers (rejected; only `app.py` and `test_i18n_ui.py` import `ui.preferences`).

### 2. Unified preference ownership on `MainApp` and startup `load_ui_html(theme=...)`
- `MainApp.__init__` loads `prefs = load_preferences(self.config.preferences_file)` and sets `self.locale`, `self.theme`, `self.sync_folder`.
- `MainApp.get_state()` adds `"locale": self.locale` and `"theme": self.theme` (`folder_path` stays on `SyncFrame.to_dict()`).
- `MainApp.set_locale(locale)` and `MainApp.set_theme(theme)` validate strictly (`is_supported_locale` / `is_supported_theme`), update memory, persist all three preferences via `_save_preferences()`, and call `push_state()`.
- `MainApp.set_sync_folder(path)` validates `isinstance(path, str)` and `cleaned := path.strip()`, updates `self.sync_folder = cleaned`, and persists via `_save_preferences()` without calling `push_state()` (avoiding a double JS push because `SyncFrame.set_folder_path` calls `self._notify()`).
- `load_ui_html(theme: ThemeSetting = "") -> str` resolves `resolved_theme = theme if is_supported_theme(theme) else _android_system_theme()` so persisted `"light"`/`"dark"` works on desktop and overrides Android night mode while zero-arg callers stay backward compatible.
- `MainApp.pick_folder()` resolves the desktop initial `directory` to `self.sync_folder` when it exists as a directory (guarded against `OSError`), else `str(Path.home())`.
- *Alternative considered*: Exposing `set_folder_path` on `_JsApi` (rejected; `tests/test_auth.py` explicitly forbids it so folder paths come only from the native picker / Android fallback).

### 3. `SyncFrame` folder restoration and desktop pre-sync directory check
- `SyncFrame.__init__` adds optional `folder_path: str = ""`; `MainApp.switch_to_sync()` passes `folder_path=self.sync_folder`.
- `SyncFrame.set_folder_path(path)` updates `self.folder_path`, calls `self.app.set_sync_folder(path)` when `self.app is not None`, and calls `self._notify()`.
- `SyncFrame._execute_sync()` checks, when `not is_android()`, whether `Path(path).is_dir()` (catching `OSError`). On failure, it logs the missing/inaccessible path and calls `self._set_error_status(FileSystemError(f"Sync folder does not exist: '{path}'"))` before `_prepare_sync_run()` or `self._busy`, leaving existing course rows and persisted `sync_folder` intact.
- *Alternative considered*: Checking `is_dir()` inside `load_preferences()` or inside `IDATSync.sync_courses()` (rejected: load-time checks would wipe transient USB/network mounts and Android's uncreated `Download/idat-sync`, and `IDATSync` belongs to `application/` where synthetic paths are tested against `FileSystemPort` mocks).

### 4. Frontend theme sync (`frontend/src/`)
- Add `Theme = "light" | "dark"`, `theme: Theme | ""` on `AppState`, and `set_theme(theme: Theme)` on `PywebviewApi` in `types.ts` and `bridge.ts`.
- Add `useThemeSync()` in `format.ts` (called from `App.tsx` alongside `useLocaleSync()`): when `appState.theme` is `"light"` or `"dark"`, set `document.documentElement.dataset.theme = appState.theme`; when `""`, leave `dataset.theme` untouched so Android's injected attribute is preserved.
- Update `toggleTheme()` in `format.ts` to call `callApi("set_theme", next)` right after setting `root.dataset.theme = next`.

### 5. Modules Touched & Confirmed Public Test Seams
- **Python modules**: `src/idat_sync/ui/preferences.py`, `src/idat_sync/ui/app.py`, `src/idat_sync/ui/sync_frame.py`.
- **Frontend modules**: `frontend/src/types.ts`, `frontend/src/bridge.ts`, `frontend/src/format.ts`, `frontend/src/App.tsx`, rebuilt `src/idat_sync/ui/index.html`.
- **Test files**: `tests/test_i18n_ui.py` (preferences + theme + folder persistence tests), `tests/test_auth.py` (isolate `SyncConfig.preferences_file` under `tmpdir` in tests that construct `MainApp`, plus `load_ui_html` / `SyncFrame` / `pick_folder` coverage).
- **Confirmed public test seams**:
  - Python (`python -m unittest`): `idat_sync.ui.preferences` (`Preferences`, `load_preferences`, `save_preferences`), `MainApp` / `_JsApi` / `load_ui_html` (`src/idat_sync/ui/app.py`), `SyncFrame` (`src/idat_sync/ui/sync_frame.py`), and `tests/test_architecture.py`.
  - Frontend: `npm run typecheck` (`tsc --noEmit`) and `npm run build` (`vite build` -> `src/idat_sync/ui/index.html`).

## Risks / Trade-offs

- **Existing tests constructing `SyncConfig` without `preferences_file` writing `./preferences.json` into the repo root** -> Mitigated by isolating `preferences_file=Path(tmpdir) / "preferences.json"` in `tests/test_auth.py` fixtures that instantiate `MainApp` (verified by checking `git status` after running `python -m unittest`).
- **Stale `sync_folder` on an unplugged drive or deleted folder** -> Mitigated by preserving `sync_folder` on load (so transient mounts aren't wiped) and failing fast in `SyncFrame._execute_sync()` on desktop with a clear localized `FileSystemError` instead of recreating deleted folders.
- **Unset `appState.theme === ""` clobbering Android's startup `data-theme` attribute** -> Mitigated by only assigning `document.documentElement.dataset.theme` in `useThemeSync()` when `appState.theme` is `"light"` or `"dark"`.
