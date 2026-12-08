# Tasks

## 1. Pure-Python WebViewBridge (`src/idat_sync/ui/bridge.py`)

- [x] 1.1 Add failing unit tests in `tests/test_webview_bridge.py` verifying `WebViewBridge` synchronous `"idat:state"` and batched `"idat:progress"` (`Record<string, FileProgressPayload>`, ignoring missing/empty `"id"`) dispatch exclusively via `window.run_js("window.dispatchEvent(new CustomEvent(...));void 0")` (never `window.evaluate_js`), implement `WebViewBridge` in `src/idat_sync/ui/bridge.py` with zero `webview` imports, and verify `python -m unittest tests/test_webview_bridge.py tests/test_architecture.py` passes.
- [x] 1.2 Add failing live-loop unit tests in `tests/test_webview_bridge.py` covering 2-stage coalescing (single `get_state()` per `app.loop` turn + worker backpressure), `"idat:progress"` flushing before `"idat:state"`, pre-`loaded` buffering (`mark_loaded()` flushing only buffered payloads and sending zero pushes when empty), non-fatal `run_js` error logging (`WARNING` normally, `DEBUG` while closing), and `close()` dropping post-close pushes and joining the worker (`timeout=5`); implement live worker coalescing and lifecycle gating in `src/idat_sync/ui/bridge.py` and verify `python -m unittest tests/test_webview_bridge.py` passes.

## 2. MainApp Wiring and Thread-Safe `_JsApi` (`src/idat_sync/ui/app.py`)

- [x] 2.1 Update mock-window push assertions in `tests/test_auth.py` and `tests/test_i18n_ui.py` from `window.evaluate_js` (`__onPythonState`/`__onFileProgress`) to `window.run_js` (`idat:state`/`idat:progress`) and add a failing `MainApp.run()` lifecycle test verifying `events.loaded` gating, parallel `load_idat_sync`, and `bridge.close()` on teardown; wire `MainApp` to `WebViewBridge` (exposing `MainApp.window` property/setter) in `src/idat_sync/ui/app.py` and verify `python -m unittest tests/test_auth.py tests/test_i18n_ui.py` passes.
- [x] 2.2 Add failing concurrency and shutdown-race unit tests in `tests/test_webview_bridge.py` for `_JsApi` covering worker-thread `get_state()` (`timeout=5`, `{}` on close/timeout, direct call only when non-running and not closing), `toggle_course`, `toggle_term`, `select_in_progress`, `clear_selection`, `open_file`, stale-frame no-ops after view switch, zero unawaited-coroutine `RuntimeWarning` on shutdown, and absence of `select_all` / `set_folder_path`; refactor `_JsApi` in `src/idat_sync/ui/app.py` to marshal every method onto `app.loop` with in-loop `active_frame` resolution and verify `python -m unittest tests/test_webview_bridge.py tests/test_auth.py tests/test_i18n_ui.py` passes.
- [x] 2.3 Add failing concurrency tests in `tests/test_webview_bridge.py` verifying `_JsApi.browse_folder()` runs blocking `pick_folder()` off `app.loop` while reading state and re-verifying the same `SyncFrame` + `not has_active_tasks` on `app.loop` (`timeout=5`, returning `""` on close/timeout/frame switch, keeping `SyncFrame.browse_folder()` intact); implement split `browse_folder()` in `src/idat_sync/ui/app.py` and verify `python -m unittest tests/test_webview_bridge.py tests/test_auth.py` passes.

## 3. SolidJS Bridge, Component Callers, and Single-File Bundle (`frontend/`)

- [x] 3.1 Update `tests/test_ui_smoke.py` and the bundle assertion in `tests/test_auth.py` to test `"idat:state"` / `"idat:progress"` `CustomEvent`s (zero `__onPythonState`/`__onFileProgress`), idempotent `initBridge()`, `isReady()`, stale `get_state()` discard (`hasPushedState`), batched progress updates with active-download `progressById` pruning, pre-ready `api` warning without throwing, and rejected-Promise `console.error` logging; update `frontend/src/types.ts`, `frontend/src/bridge.ts`, `frontend/src/theme.ts`, `frontend/src/i18n/index.ts`, and `frontend/src/components/{ActivityPanel,AuthOnboarding,CourseMain,Sidebar,SyncBar}.tsx`, rebuild `src/idat_sync/ui/index.html` (`npm run typecheck` and `npm run build`), and verify `python -m unittest tests/test_ui_smoke.py tests/test_auth.py` passes.

## 4. Full Verification

- [x] 4.1 Run `npm run typecheck` and `npm run build` in `frontend/`, then run `python -m unittest`, `mypy src tests`, `ruff check .`, `ruff format --check .`, and `pylint src tests`, verifying all checks pass cleanly with a 10.00/10 pylint score.

## Workflow follow-up

- Commit the completed implementation before running `/code-review` in a fresh session against `openspec/changes/cleanup-webview-bridge`.
- Archive `cleanup-webview-bridge` via `/openspec-archive-change` once code review and the full test suite pass.
