# Design

## Context

See `proposal.md` for motivation and scope, and `specs/webview-bridge/spec.md` / `specs/ui-preferences/spec.md` for behavioral requirements.

Current architectural constraints:
- `tests/test_architecture.py` enforces that `webview` imports stay confined to `src/idat_sync/ui/app.py` and `src/idat_sync/infrastructure/sharepoint_auth.py`, and `ui/` never imports `infrastructure/`.
- `pyproject.toml` enforces `pylint` `fail-under = 10.0` with `max-attributes = 7`, `max-args = 5`, `max-locals = 12`, `max-branches = 10`, and `max-statements = 35`. `MainApp` is currently at 7 instance attributes.
- `IDATSync` already throttles per-file progress emission at `progress_interval = 0.15` seconds (`src/idat_sync/application/sync_service.py`), and the UI runs across Windows WebView2, macOS WKWebView, Linux GTK, and Android WebView via a single-file Vite/SolidJS bundle (`docs/adr/0008-vite-solidjs-single-file-ui.md`).
- Long-lived transport choice (`window.run_js` + `CustomEvent` over `window.evaluate_js` and `pywebview 6.2.1`'s `window.state`) is recorded in `docs/adr/0011-run-js-custom-event-bridge.md`.

## Goals / Non-Goals

**Goals:**
- Isolate Python -> JS delivery, 2-stage coalescing, startup gating, and error-safe teardown in a pure-Python `WebViewBridge` (`src/idat_sync/ui/bridge.py`) without importing `webview`.
- Guarantee that every read/mutation of `LoginFrame`, `SyncFrame`, and `CourseTree` via `_JsApi` executes on `app.loop`, while keeping blocking OS folder dialogs off `app.loop`.
- Replace ad-hoc `window.__on*` globals, stringly `callApi(...)`, and the 32-line field-by-field `normalizeState()` in `frontend/src/bridge.ts` with `"idat:state"` / `"idat:progress"` `CustomEvent`s, `isReady()`, a typed `api` Proxy, stale-hydration guarding, and active-download `progressById` pruning.

**Non-Goals:**
- Changing `LoginFrame`, `SyncFrame`, `CourseTree`, `GLOSSARY.md`, or UI visual layout/loading screens.
- Adding a second timer-based throttle inside `WebViewBridge`.
- Supporting a Vite dev-server HMR mode in `MainApp.run()`.

## Decisions

### 1. Pure-Python `WebViewBridge` module (`src/idat_sync/ui/bridge.py`)
- **Decision**: Extract push transport and coalescing into `WebViewBridge(loop, state_provider, window=None)` in `src/idat_sync/ui/bridge.py` with zero `webview` imports. Replace `MainApp.window` attribute with `self._bridge` and expose `MainApp.window` as a `@property` / `@window.setter` delegating to `self._bridge.window` (keeping `MainApp` at <= 7 attributes and preserving `app.window` compatibility).
- **Encoding**: Format scripts exclusively as:
  `f"window.dispatchEvent(new CustomEvent({event_name!r},{{detail:{payload_json}}}));void 0"`
  sent via `window.run_js(script)` (no `evaluate_js` fallback; see `docs/adr/0011-run-js-custom-event-bridge.md`). Because `json.dumps(...)` defaults to `ensure_ascii=True`, non-ASCII characters and `\u2028`/`\u2029` are escaped cleanly as valid JS literals, and `;void 0` ensures a 4-byte `null` return on WebView2 and Android WebView.
- **2-stage coalescing & ordering**:
  - **Unit-test / non-running loop mode (`not loop.is_running()`)**: `push_state()` calls `state_provider()` + `window.run_js(...)` synchronously; `push_progress(payload)` ignores payloads without a truthy `"id"` and dispatches `{"<id>": payload}` synchronously on `"idat:progress"`. No worker thread is started and no `events.loaded` gate blocks.
  - **Live mode (`start(defer_until_loaded=...)` in `MainApp.run()`)**:
    1. `push_state()` sets a locked `_state_dirty` flag and schedules a single `loop.call_soon_threadsafe(_flush_state_on_loop)` per asyncio turn. `_flush_state_on_loop` clears `_state_dirty`, calls `state_provider()` on `app.loop`, serializes JSON, stores it in the bridge's single latest-state slot, and notifies the worker condition.
    2. `push_progress(payload)` validates truthy `"id"`, merges `pending_progress[file_id] = payload` under lock, and notifies the worker condition.
    3. A single daemon worker thread waits until `(loaded or not deferred)` and `(pending_progress or pending_state or closed)`. On each wake it atomically pops `pending_progress` and `pending_state`, delivering `"idat:progress"` **before** `"idat:state"`, so terminal state snapshots (`Completed`/`Failed`/`!has_active_tasks`) are never clobbered by an older in-flight progress tick.
    4. `mark_loaded()` sets `_loaded = True` and notifies the worker—flushing only payloads buffered pre-`loaded` (zero extra push if nothing was buffered).
    5. `close()` sets `_closed = True`, drops pending payloads, notifies the worker, and joins it with `timeout=5` seconds. Any `Exception` from `window.run_js(...)` is caught and logged (`DEBUG` if closing, `WARNING` otherwise).
- **Alternatives considered**: Keeping push logic directly in `MainApp` (exceeds pylint `max-attributes = 7` and couples threading mechanics to app coordination); using `pywebview.state` (rejected in `docs/adr/0011-run-js-custom-event-bridge.md`).

### 2. Full `app.loop` marshaling and split `browse_folder()` on `_JsApi` (`src/idat_sync/ui/app.py`)
- **Decision**: Consolidate `_JsApi` helpers around three loop-marshaling primitives:
  - `_call_on_loop(func, *args)`: schedules `func(*args)` via `loop.call_soon_threadsafe` when `loop.is_running()` (catching `RuntimeError` if loop closed), or calls directly when not running.
  - `_call_sync_on_loop(func, *args, default=...)`: submits via `loop.call_soon_threadsafe` into a `concurrent.futures.Future` and awaits `future.result(timeout=5)` when `loop.is_running()`; returns `default` on closing / `RuntimeError` / `TimeoutError`, and calls `func(*args)` directly only when `not loop.is_running()` and not closing.
  - `_dispatch_frame(frame_type, method_name, *args)` / `_dispatch_frame_async(frame_type, method_name, *args)`: resolves `self._app.active_frame` **inside** the `app.loop` callback, checks `isinstance(frame, frame_type)`, and invokes or `asyncio.create_task`s the method (closing any coroutine if loop scheduling fails with `RuntimeError`, preventing `RuntimeWarning`).
- **`browse_folder()` split**:
  1. On `app.loop` (`_call_sync_on_loop`, `timeout=5`): snapshot `(frame, frame.has_active_tasks, frame.folder_path)` if `isinstance(active_frame, SyncFrame)` else `None`. Return `""` if not `SyncFrame` (or closing/error); return `folder_path` immediately if `has_active_tasks`.
  2. Off-loop (on `pywebview`'s worker thread): call `chosen = self._app.pick_folder()`. Because `MainApp._preferences` is a frozen `Preferences` dataclass replaced atomically, reading `self.sync_folder` inside `pick_folder()` is race-free.
  3. On `app.loop` (`_call_sync_on_loop`, `timeout=5`): if `chosen`, re-verify `self._app.active_frame is frame and not frame.has_active_tasks`, then call `frame.set_folder_path(chosen)` and return `chosen`; otherwise return current `folder_path` (or `""` if switched away).
- **Surface cleanup**: Drop `_JsApi.select_all` (unused in frontend); preserve `SyncFrame.select_all()` and `SyncFrame.browse_folder()` untouched for direct frame tests; keep `set_folder_path` unexposed on `_JsApi`.
- **`MainApp.run()` lifecycle**: Arm `self._bridge.start(defer_until_loaded=has_loaded)` before `_start_webview(webview)`. Hook `events.loaded += self._bridge.mark_loaded` (and call `mark_loaded()` immediately only if `events.loaded.is_set() is True`, using strict `is True` to avoid `MagicMock` false positives). Keep scheduling `load_idat_sync` in parallel with WebView creation. Close the bridge in `_on_window_closing()` and `run()`'s `finally` before stopping `app.loop`.

### 3. SolidJS bridge contract (`frontend/src/bridge.ts` & `frontend/src/types.ts`)
- **Decision**:
  - Augment `WindowEventMap` in `frontend/src/types.ts` with `"idat:state": CustomEvent<Partial<AppState>>` and `"idat:progress": CustomEvent<Record<string, FileProgressPayload>>`; remove `PywebviewApi.select_all`, `window.__onPythonState`, and `window.__onFileProgress`.
  - Export `initBridge()` (idempotent via module-level `initialized` guard), `isReady` (`createSignal(false)` accessor), `api` (typed `Proxy` implementing `PywebviewApi`), `appState`, and `progressById` from `frontend/src/bridge.ts`.
  - In `initBridge()`: attach `"idat:state"` and `"idat:progress"` listeners immediately; hydrate once—immediately if `window.pywebview?.api` exists, otherwise on `window.addEventListener("pywebviewready", onReady, { once: true })`—marking `isReady(true)`. Track `hasPushedState = false`; `"idat:state"` sets `hasPushedState = true`, and `hydrateFromPython()` discards the `api.get_state()` response if `hasPushedState` became `true` in flight.
  - Typed `api` Proxy: looks up `window.pywebview?.api?.[method]`. If missing, logs `console.warn` and returns `Promise.resolve(undefined)`. Otherwise invokes it, wraps with `Promise.resolve(...)`, attaches a rejection logger (`console.error`) without swallowing the returned Promise chain's ability to be awaited (or catches cleanly for UI event handlers), and returns it.
  - Replace the 32-line manual `normalizeState` with `{ ...INITIAL_STATE, ...raw }` plus explicit nullish/array guards for `activity`, `courses`, `refreshing_course_ids`, `bulk_sync_course_ids`, and `download_recordings: raw.download_recordings ?? true`.
  - In `applyPythonState`: if `!next.has_active_tasks`, `setProgressById(reconcile({}))`; else prune keys from `progressById` not in `new Set(next.activity.downloading.map((item) => item.id))`.
  - Update all frontend callers (`theme.ts`, `i18n/index.ts`, `ActivityPanel.tsx`, `AuthOnboarding.tsx`, `CourseMain.tsx`, `Sidebar.tsx`, `SyncBar.tsx`) from `callApi("x", ...)` to `api.x(...)`, and rebuild `src/idat_sync/ui/index.html`.

### 4. Modules Touched & Confirmed Public Test Seams
- **Modules touched**: `src/idat_sync/ui/bridge.py` (new), `src/idat_sync/ui/app.py`, `frontend/src/{types,bridge,theme}.ts`, `frontend/src/i18n/index.ts`, `frontend/src/components/{ActivityPanel,AuthOnboarding,CourseMain,Sidebar,SyncBar}.tsx`, `src/idat_sync/ui/index.html`, `tests/test_auth.py`, `tests/test_i18n_ui.py`, `tests/test_ui_smoke.py`, plus new bridge/concurrency unit tests.
- **Confirmed public test seams**:
  - `WebViewBridge` (`src/idat_sync/ui/bridge.py`)
  - `MainApp` and `_JsApi` (`src/idat_sync/ui/app.py`)
  - Compiled `src/idat_sync/ui/index.html` headless Chromium harness (`tests/test_ui_smoke.py`) + `npm run typecheck` / `npm run build`
  - Architecture boundary seam (`tests/test_architecture.py`)

## Risks / Trade-offs

- [`MagicMock.events.loaded` truthiness in unit tests] -> Arm `defer_until_loaded` only inside `MainApp.run()` and check `events.loaded.is_set() is True` strictly, so `MagicMock()` windows in unit tests never stall or skip deferring unexpectedly.
- [Unhandled Promise rejection noise in Chromium smoke tests or runtime when `api.method()` returns a rejected Promise to an unawaited `onClick` handler] -> Attach `.catch((err) => { console.error(...); return undefined; })` inside the `api` Proxy for void UI calls (or return a handled Promise) so `window.addEventListener("unhandledrejection", ...)` in `test_ui_smoke.py` never trips unexpectedly while still surfacing failures in DevTools console.
- [`MainApp.run()` exiting before `events.loaded` fires (e.g., mocked `webview.start` in tests or early window close)] -> `bridge.close()` wakes the worker via `Condition.notify_all()` regardless of `_loaded`, so shutdown joins immediately without hitting the 5-second timeout.
- [Test updates across `test_auth.py`, `test_i18n_ui.py`, and `test_ui_smoke.py`] -> Existing assertions on `window.evaluate_js`, `__onPythonState`, and `__onFileProgress` are updated in lockstep with each vertical slice so the full suite stays green throughout.
