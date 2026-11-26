# Tasks

## 1. Locale Preference Config & Persistence

- [x] 1.1 Add `preferences_file: Path = Path("./preferences.json")` to `SyncConfig` and default it to `root_dir / "preferences.json"` in `load_config(root)` (`src/idat_sync/config.py`), with failing-then-passing `unittest` cases in `tests/test_config.py` covering default path, `config.json` override, and `IDAT_SYNC_PREFERENCES_FILE` precedence. Verify with `python -m unittest tests.test_config`.
- [x] 1.2 Create `src/idat_sync/ui/preferences.py` (`load_locale`, `save_locale`) and wire `MainApp.locale`, `MainApp.get_state()["locale"]`, `MainApp.set_locale`, and `_JsApi.set_locale` in `src/idat_sync/ui/app.py`, with failing-then-passing `unittest` cases in `tests/test_auth.py` covering persist/reload, missing/corrupt/unsupported file warning fallback to `""`, ignored invalid `set_locale`, and write `OSError` warning + in-memory fallback. Verify with `python -m unittest tests.test_auth`.

## 2. Additive Backend UiMessage Payloads

- [x] 2.1 Add `ui_message` and `format_ui_error_message` to `src/idat_sync/ui/error_format.py` covering all 11 `IDATSyncError` variants while preserving `format_ui_error`, and emit additive `"error_msg"` in `LoginFrame.to_dict()` (`src/idat_sync/ui/login_frame.py`), with failing-then-passing `unittest` cases in `tests/test_auth.py`. Verify with `python -m unittest tests.test_auth`.
- [x] 2.2 Add additive `"error_msg"` to `_FileNode.to_dict()` and `CourseTree.activity_to_dict()["failed"]` (`src/idat_sync/ui/course_tree.py`) and additive `"status_msg"` and `"error_msg"` (including recursive `with_log_hint` and `sync_error` wrappers and `sync_done`) to `SyncFrame.to_dict()` (`src/idat_sync/ui/sync_frame.py`) while preserving all existing English strings, with failing-then-passing `unittest` cases in `tests/test_auth.py`. Verify with `python -m unittest tests.test_auth`.

## 3. Frontend i18n Module & Localized Components

- [x] 3.1 Extend `frontend/src/types.ts` and `frontend/src/bridge.ts` with `Locale`, `UiMessage`, `locale`, `status_msg`, `error_msg`, and `PywebviewApi.set_locale`, and create `frontend/src/i18n/{en,es,index}.ts` with zero-dep typed dictionaries (compile-time parity across `ui`, `rowStatus`, `rowSubtitle`, and `messages`), `navigator.language` auto-detection (`es*` -> `"es"`, else `"en"`), reactive `<html lang>` sync, and recursive `tMessage`. Verify with `npm --prefix frontend run typecheck`.
- [x] 3.2 Wire `AuthOnboarding.tsx` and `Sidebar.tsx` to `frontend/src/i18n/`, add the compact `EN / ES` toggle button next to the theme button in both views, translate the `"Other"` fallback term display label to `"Otros"` in Spanish while keeping raw term keys for `toggle_term`, and verify with `npm --prefix frontend run typecheck`.
- [x] 3.3 Wire `SyncBar.tsx`, `CourseMain.tsx`, and `ActivityPanel.tsx` to `frontend/src/i18n/` (replacing `appState.status === "Sync done."` with `appState.status_msg?.code === "sync_done"` fallback and keeping byte/speed formatting in `format.ts` locale-neutral), and rebuild `src/idat_sync/ui/index.html`. Verify with `npm --prefix frontend run typecheck` and `npm --prefix frontend run build`.

## 4. Standards & Full Verification

- [x] 4.1 Document the implemented i18n and additive `UiMessage` convention in `agent-os/standards/frontend/i18n-messages.md` and index it in `agent-os/standards/index.yml`. Verify both files exist and match the implemented pattern.
- [x] 4.2 Run full test suite, typecheck, build, and lint across Python and frontend: `python -m unittest`, `mypy src`, `ruff check .`, `pylint src tests`, `npm --prefix frontend run typecheck`, and `npm --prefix frontend run build`.

## Workflow follow-up

- Commit the completed implementation before running `/code-review`.
- Archive the change with `/openspec-archive-change` after code review and verification pass.
