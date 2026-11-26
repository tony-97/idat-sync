# Proposal

## Why

IDAT Sync serves Spanish-speaking students at IDAT, yet the entire SolidJS desktop/Android UI and all backend status and error summaries are hardcoded in English. Adding English (`en`) and Spanish (`es`) internationalization lets users switch languages immediately in the UI while preserving all existing English fallback contracts and test seams.

## What Changes

- Add a zero-dependency typed i18n module (`frontend/src/i18n/`) with `en` and `es` dictionaries statically bundled into `src/idat_sync/ui/index.html`, translating all SolidJS views, `RowStatus` labels/subtitles, the `"Other"` fallback term label, and reactive `<html lang>` updates.
- Add an `EN / ES` language toggle button next to the theme button in `AuthOnboarding` and `Sidebar`, auto-detecting `navigator.language` (`es*` -> `"es"`, else `"en"`) when no explicit preference is saved.
- Add `preferences_file: Path` to `SyncConfig` (defaulting to `root_dir / "preferences.json"` in `load_config`), read and written by a small `src/idat_sync/ui/` helper owned by `MainApp`, exposing `locale` in `MainApp.get_state()` and `set_locale(locale)` on `_JsApi`.
- Emit additive structured `UiMessage` payloads (`{ code, params?, cause? } | null`) as `status_msg` and `error_msg` on `AppState` and `error_msg` on `FileNode` and `ActivityFailedItem` alongside existing English `status` and `error` strings.
- Replace string-equality checks on `appState.status` in the frontend (such as `"Sync done."`) with structured `status_msg?.code` checks.
- Document and index a new `agent-os/standards/frontend/i18n-messages.md` standard after implementation so future copy and backend UI messages stay localized.

## Non-Goals

- Translating the native window title (stays `"IDAT Sync"` in all locales).
- Changing synced disk folder names (`recordings_folder_name = "Grabaciones"`, `week_folder_prefix = "Semana"` remain governed solely by `SyncConfig`).
- Locale-specific byte/speed number formatting in `frontend/src/format.ts` (stays locale-neutral, e.g., `1.5 MB`, `2.3 MB/s`).
- Adding a Python `gettext` toolchain, third-party frontend i18n package, or JavaScript test runner (`vitest`).
- Modifying `domain/`, `application/`, or `infrastructure/` layers.

## Capabilities

### New Capabilities

- `ui-localization`: English (`en`) and Spanish (`es`) UI localization, additive structured backend `UiMessage` bridge serialization, automatic `navigator.language` detection, and file-backed locale preference persistence across restarts.

### Modified Capabilities

<!-- None: existing authentication and course-synchronization requirements and English fallback strings remain unchanged. -->

## Impact

- **Python**: `src/idat_sync/config.py`, `src/idat_sync/ui/preferences.py` (new), `src/idat_sync/ui/error_format.py`, `src/idat_sync/ui/course_tree.py`, `src/idat_sync/ui/login_frame.py`, `src/idat_sync/ui/sync_frame.py`, `src/idat_sync/ui/app.py`, and `tests/` (`unittest`).
- **Frontend**: `frontend/src/i18n/` (new), `frontend/src/types.ts`, `frontend/src/bridge.ts`, `frontend/src/format.ts`, `frontend/src/App.tsx`, `frontend/src/components/{AuthOnboarding,Sidebar,SyncBar,CourseMain,ActivityPanel}.tsx`, and rebuilt `src/idat_sync/ui/index.html`.
- **Docs & Standards**: [ADR-0009](../../../docs/adr/0009-frontend-i18n-and-preferences-persistence.md) (recorded), and follow-up `agent-os/standards/frontend/i18n-messages.md` + `agent-os/standards/index.yml`.
- **Applicable Agent OS Standards**: `global/layer-boundaries`, `testing/composition-and-seams`.
