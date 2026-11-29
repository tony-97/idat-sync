# Proposal

## Why

Today `preferences.json` only persists `locale` and never creates or repairs the file when missing or malformed. Every time the user restarts IDAT Sync, their chosen theme is lost and their local sync folder resets to empty, forcing them back through the folder-picker onboarding screen on every launch.

## What Changes

- Replace the locale-only `load_locale` / `save_locale` helpers in `src/idat_sync/ui/preferences.py` with a frozen `Preferences(sync_folder, theme, locale)` model, `load_preferences(path)`, and `save_preferences(path, prefs)` persisting all three keys (`""` meaning unset / auto-detect) in UTF-8 JSON (`ensure_ascii=False, indent=2`).
- Auto-create `preferences.json` with default values when missing, unreadable, invalid JSON, or non-object, and heal partially valid JSON objects field-by-field (preserving valid fields, resetting missing/invalid fields to `""`, dropping unknown keys, and saving the normalized 3-key file) while skipping rewrites when already valid and normalized.
- Persist `theme` (`"" | "light" | "dark"`) through `MainApp`, `get_state()["theme"]`, `_JsApi.set_theme(theme)`, and the frontend 2-state theme toggle, injecting a persisted `theme` into `load_ui_html(theme=...)` at startup to avoid light/dark flash and override Android's system theme when explicitly chosen.
- Persist `sync_folder` through `SyncFrame.set_folder_path(path)` -> `MainApp.set_sync_folder(path)` (keeping `_JsApi` free of `set_folder_path`), restore it into `SyncFrame` on startup and across `logout`, and start the desktop folder picker dialog at `sync_folder` when it exists as a directory.
- Fail fast in `SyncFrame._execute_sync()` on desktop (`not is_android()`) with `FileSystemError` when the configured `sync_folder` does not exist as a directory instead of silently recreating a deleted folder during sync, while keeping Android's fixed `$EXTERNAL_STORAGE/Download/idat-sync` auto-creation intact.
- Update `SyncConfig` fixtures in `tests/test_auth.py` to isolate `preferences_file` under `tmpdir` so auto-creating `preferences.json` never writes to the repository root.

## Non-Goals

- Adding a 3-state (`system` / `light` / `dark`) theme cycle or changing the theme icon in the UI.
- Implementing a native Android Storage Access Framework (`ACTION_OPEN_DOCUMENT_TREE`) folder picker.
- Validating `Path(sync_folder).is_dir()` on application load (transiently unmounted drives and Android's uncreated `Download/idat-sync` path must not be wiped at startup).
- Adding new i18n message keys for missing sync folders (reuses existing `FileSystemError` / `fs_read_error` copy).
- Modifying `domain/`, `application/`, `infrastructure/`, `src/idat_sync/config.py`, or `GLOSSARY.md`.

## Capabilities

### New Capabilities

- `ui-preferences`: Unified file-backed persistence and startup auto-creation/repair for `sync_folder`, `theme`, and `locale` in `preferences.json`, startup/reactive theme synchronization, folder restoration across restarts and logout, and desktop missing-folder pre-sync validation.

### Modified Capabilities

<!-- None: existing authentication and course-synchronization specs remain unchanged. -->

## Impact

- **Python**: `src/idat_sync/ui/preferences.py`, `src/idat_sync/ui/app.py`, `src/idat_sync/ui/sync_frame.py`, `tests/test_i18n_ui.py`, `tests/test_auth.py`.
- **Frontend**: `frontend/src/types.ts`, `frontend/src/bridge.ts`, `frontend/src/format.ts`, `frontend/src/App.tsx`, and rebuilt `src/idat_sync/ui/index.html`.
- **Docs**: [ADR-0009](../../../docs/adr/0009-frontend-i18n-and-preferences-persistence.md) (updated).
- **Applicable Agent OS Standards**: `global/layer-boundaries`, `testing/composition-and-seams`, `frontend/i18n-messages`.
