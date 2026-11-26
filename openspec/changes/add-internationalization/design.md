# Design

## Context

See [proposal.md](./proposal.md) for motivation and scope. Long-lived architectural choices are recorded in:
- [ADR-0005](../../../docs/adr/0005-platformdirs-gui-root-and-file-credentials.md) (`platformdirs` per-user root for runtime files)
- [ADR-0008](../../../docs/adr/0008-vite-solidjs-single-file-ui.md) (Vite + SolidJS single-file `src/idat_sync/ui/index.html` over `pywebview`)
- [ADR-0009](../../../docs/adr/0009-frontend-i18n-and-preferences-persistence.md) (frontend-owned i18n dictionaries, additive `UiMessage` payloads, and `preferences.json` persistence)

Existing Python UI tests in `tests/test_auth.py` assert directly on English strings for `frame.error`, `frame.status`, `format_ui_error`, and `activity_to_dict()["failed"][i]["error"]`.

## Goals / Non-Goals

**Goals:**
- Support English (`en`) and Spanish (`es`) across all SolidJS components and all backend status/error surfaces with zero extra npm or Python dependencies.
- Preserve 100% backward compatibility with existing English `status`, `error`, and `RowStatus` fields and tests.
- Keep `domain/`, `application/`, and `infrastructure/` completely untouched (respecting `global/layer-boundaries`).

**Non-Goals:**
- See [proposal.md](./proposal.md) Non-Goals (native window title, synced folder names on disk, locale-specific byte/speed decimals, `gettext`, `vitest`).

## Decisions

### 1. Preferences persistence in `src/idat_sync/ui/preferences.py` + `SyncConfig.preferences_file`
- Add `preferences_file: Path = Path("./preferences.json")` to `SyncConfig` and default it to `root_dir / "preferences.json"` in `load_config(root)`.
- Create a minimal helper `src/idat_sync/ui/preferences.py` with `SUPPORTED_LOCALES = frozenset({"en", "es"})`, `load_locale(path: Path) -> str`, and `save_locale(path: Path, locale: str) -> None`.
- `MainApp` loads `self.locale = load_locale(self.config.preferences_file)` in `__init__`, merges `"locale": self.locale` into `MainApp.get_state()`, and exposes `set_locale(self, locale: str) -> None` (wired from `_JsApi.set_locale`).
- Failure handling: missing/malformed/unreadable/unsupported file values log a warning and return `""`; invalid `set_locale` arguments return early without writing or pushing state; write `OSError` logs a warning, updates `self.locale` in memory, and still pushes state.
- *Alternative considered*: `localStorage` in WebView (rejected per ADR-0009 due to `html=load_ui_html()` opaque-origin behavior) or an `application/` port + `infrastructure/` adapter (rejected as unnecessary indirection for a UI-only preference).

### 2. Uniform recursive `UiMessage` schema for additive backend messages
- Define `UiMessage = dict[str, Any]` (typed helper `ui_message(code: str, *, params: dict[str, str | int] | None = None, cause: UiMessage | None = None) -> UiMessage`) in `src/idat_sync/ui/error_format.py`, omitting `params`/`cause` keys when empty/None for compact JSON.
- Backend `MessageCode` catalog:
  - **Errors (`error_format.py`)**: `auth_mfa`, `auth_timeout`, `auth_sharepoint`, `auth_credentials`, `credentials_expired` (`service?`), `credential_store_error`, `fs_write_error`, `fs_read_error`, `remote_http_error` (`service?`, `status_code`), `remote_network_error` (`service?`), `remote_service_error` (`service?`), `unexpected_sync_error`.
  - **Sync/file statuses & errors (`sync_frame.py`)**: `loading_courses`, `loaded_courses` (`count`), `credentials_expired_status`, `fetching_course` (`course`), `downloading_file` (`file`), `starting_sync`, `sync_completed_with_errors`, `sync_done`, `sync_cancelled`, `open_file_error`, `files_failed` (`count`).
  - **Compound wrappers**: `with_log_hint` (`log_file`, `cause`), `sync_error` (`cause`).
- `LoginFrame` tracks `self.error_msg: UiMessage | None`, `SyncFrame` tracks `self.status_msg: UiMessage | None` and `self.error_msg: UiMessage | None`, and `_FileNode` tracks `error_msg: UiMessage | None` (serialized in both `_FileNode.to_dict()` and `CourseTree.activity_to_dict()["failed"]`).
- *Alternative considered*: Replacing `status`/`error` with structured objects directly (rejected because it breaks existing tests and removes built-in English fallback for unexpected codes).

### 3. Zero-dependency typed frontend i18n (`frontend/src/i18n/`)
- Structure:
  - `frontend/src/i18n/en.ts`: canonical English dictionaries (`ui`, `rowStatus`, `rowSubtitle`, `messages`) exported `as const`.
  - `frontend/src/i18n/es.ts`: Spanish dictionaries typed against `typeof en` (`satisfies MessagesDict`) so any missing or misspelled key fails `npm run typecheck`.
  - `frontend/src/i18n/index.ts`: `detectLocale()`, reactive `locale` signal synced with `appState.locale` (optimistically updated on toggle before `callApi("set_locale", next)`), `createEffect` syncing `document.documentElement.lang = locale()`, `t(key, params?)`, `tRowStatus(status)`, `tRowSubtitle(status)`, and recursive `tMessage(msg, fallback)`.
- Pluralization for `en` and `es` uses explicit `_one` / `_other` keys (e.g., `files_failed_one` / `files_failed_other`, `course_count_one` / `course_count_other`) resolved by a tiny count helper—sufficient for both languages without ICU runtime overhead.
- Term fallback: `groupCoursesByTerm` keeps `term` as the raw string (`""` or `"Other"` key matching Python's `get_course_term`) and displays `t("term.other")` when `group.term === "Other"` so `callApi("toggle_term", group.term)` keeps matching Python's term filter.

### 4. Modules Touched & Confirmed Public Test Seams
- **Python modules**: `src/idat_sync/config.py`, `src/idat_sync/ui/preferences.py`, `src/idat_sync/ui/error_format.py`, `src/idat_sync/ui/course_tree.py`, `src/idat_sync/ui/login_frame.py`, `src/idat_sync/ui/sync_frame.py`, `src/idat_sync/ui/app.py`.
- **Frontend modules**: `frontend/src/i18n/{en,es,index}.ts`, `frontend/src/types.ts`, `frontend/src/bridge.ts`, `frontend/src/format.ts`, `frontend/src/App.tsx`, `frontend/src/components/{AuthOnboarding,Sidebar,SyncBar,CourseMain,ActivityPanel}.tsx`, and rebuilt `src/idat_sync/ui/index.html`.
- **Confirmed seams**:
  - Python (`python -m unittest`): `load_config` / `SyncConfig`, `ui.preferences`, `MainApp` / `_JsApi`, `error_format`, `LoginFrame`, `SyncFrame`, `CourseTree`, and `tests/test_architecture.py`.
  - Frontend: `npm run typecheck` (`tsc --noEmit`) and `npm run build` (`vite build` -> `src/idat_sync/ui/index.html`).

## Risks / Trade-offs

- **Drift between Python `MessageCode` strings and frontend `messages` keys** → Mitigated by keeping the complete `MessageCode` catalog centralized in `error_format.py` / `sync_frame.py`, covering every code in Python unit tests, enforcing `en`/`es` parity in TypeScript, and falling back to the paired English `status`/`error` string if an unknown code ever appears.
- **Spanish labels slightly longer than English in compact UI controls (filter chips, pills, toolbar buttons)** → Mitigated by using concise natural Spanish copy (`Sincronizar`, `Pendientes`, `Listo`, `Error`, `EN`/`ES`) and verifying layout in the built bundle.
- **Future contributors adding hardcoded English text** → Mitigated by documenting and indexing `agent-os/standards/frontend/i18n-messages.md` in `agent-os/standards/index.yml` as the final documentation step.
