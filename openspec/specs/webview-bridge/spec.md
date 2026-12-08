# webview-bridge Specification

## Purpose

Defines the thread-safe Python <-> `pywebview` <-> SolidJS communication bridge, covering `WebViewBridge` `run_js` + `CustomEvent` transport with 2-stage coalescing and startup/teardown lifecycle gating, full `app.loop` marshaling on `_JsApi`, and the reactive SolidJS `bridge.ts` contract.

## Requirements

### Requirement: Pure-Python WebViewBridge transport via window.run_js and CustomEvents

`WebViewBridge` (`src/idat_sync/ui/bridge.py`) SHALL have zero `webview` imports and push via `window.run_js("window.dispatchEvent(new CustomEvent(...));void 0")` on `"idat:state"` and batched `"idat:progress"` (`Record<string, FileProgressPayload>`, ignoring missing/empty `"id"`). It MUST NOT fall back to `evaluate_js`, use `window.state`, or emit `__onPythonState`/`__onFileProgress`. Verified at `WebViewBridge`, `MainApp`, and `tests/test_architecture.py`.

#### Scenario: State and progress pushes emit run_js CustomEvents ending in void 0
- **WHEN** `app.push_state()` or `app.push_progress({"id": "file:1:a.pdf", "downloaded": 512, "total": 1024, "percent": 50, "speed_bps": 1024.0})` runs with an attached window
- **THEN** `window.run_js(...)` is invoked with a script dispatching `new CustomEvent('idat:state', ...)` or `new CustomEvent('idat:progress', {detail: {"file:1:a.pdf": ...}})` ending with `;void 0`, and `window.evaluate_js` is never called

#### Scenario: Progress payload without a valid id is ignored
- **WHEN** `push_progress({})` or `push_progress({"id": ""})` is called on `WebViewBridge`
- **THEN** no `window.run_js(...)` call is made and no error is raised

### Requirement: Two-stage non-blocking coalescing and flush ordering

In live mode (`MainApp.run()` while `app.loop.is_running()`), `WebViewBridge` SHALL do 2-stage coalescing with no extra timer: collapse same-turn `push_state()` calls via one `loop.call_soon` so `get_state()` and `json.dumps()` run once per turn on `app.loop`, and queue latest state plus merged `{file_id: payload}` progress on one daemon worker. Pending `"idat:progress"` SHALL flush before `"idat:state"`. Verified at `WebViewBridge`.

#### Scenario: Burst notifications coalesce on app.loop and flush progress before state
- **WHEN** multiple `push_state()` calls occur within the same `app.loop` turn and both progress updates and a state snapshot are queued while the push worker is busy
- **THEN** `get_state()` is invoked once for the turn on `app.loop`, merged `"idat:progress"` flushes before the latest `"idat:state"`, and intermediate superseded snapshots are dropped

### Requirement: Startup events.loaded gating and synchronous test mode

`events.loaded` gating SHALL be armed only in `MainApp.run()` (keeping `load_idat_sync` in parallel): `WebViewBridge` MUST NOT call `run_js` pre-`loaded`, and `mark_loaded()` SHALL flush only pre-`loaded` buffered payloads. When `not app.loop.is_running()`, pushes SHALL run synchronously on the caller thread. `MainApp.window` SHALL delegate to `WebViewBridge`. Verified at `WebViewBridge` and `MainApp`.

#### Scenario: Pushes pre-loaded are buffered and flushed only when buffered
- **WHEN** `MainApp.run()` arms `events.loaded` gating and state updates occur before `loaded` fires, versus when no state updates occur pre-`loaded` (such as `LoginFrame` startup)
- **THEN** zero `window.run_js` calls happen before `mark_loaded()`; on `mark_loaded()`, buffered state/progress flushes once, and when nothing was buffered zero redundant pushes are sent

#### Scenario: Synchronous dispatch outside MainApp.run()
- **WHEN** `app.push_state()` or `app.push_progress(payload)` runs on a `MainApp` constructed with a mock window without calling `run()` (`not app.loop.is_running()`)
- **THEN** `window.run_js(...)` is called synchronously on the caller thread without spawning a worker thread or blocking on `events.loaded`

### Requirement: Error-resilient push teardown

On `close()`, `WebViewBridge` SHALL mark closed, drop further pushes silently, and join the push worker with `timeout=5` seconds. Any `Exception` raised by `window.run_js(...)` SHALL be logged (`WARNING`, or `DEBUG` while closing) and MUST NOT crash the push worker or `app.loop`. Verified at `WebViewBridge` and `MainApp`.

#### Scenario: Teardown and run_js failures never crash worker or loop
- **WHEN** `window.run_js(...)` raises an `Exception` during normal operation or closing, or pushes occur after `close()`
- **THEN** the error is logged (`WARNING` normally, `DEBUG` while closing) without crashing the worker or `app.loop`, post-close pushes are silently dropped, and `close()` joins the worker with `timeout=5`

### Requirement: Full app.loop marshaling and frame-switch safety on _JsApi

Every `_JsApi` method (`src/idat_sync/ui/app.py`) SHALL marshal onto `app.loop` and resolve `active_frame` inside the loop callback so frames and `CourseTree` MUST NOT be touched from worker threads and stale frames after a view switch are safely ignored. `get_state()` SHALL execute via `Future.result(timeout=5)` when running, and directly only when non-running and not closing. Verified at `_JsApi` and `MainApp`.

#### Scenario: Worker-thread selection, toggle, open_file, and get_state calls run on app.loop
- **WHEN** `get_state()`, `toggle_course(1)`, `toggle_term("2026-2")`, `select_in_progress()`, `clear_selection()`, or `open_file("f1")` is invoked from a non-loop worker thread while `app.loop` is running
- **THEN** frame lookup and all frame/`CourseTree` reads and mutations execute on `app.loop`'s thread, and calls targeting a stale frame after a view switch become safe no-ops

### Requirement: Shutdown-safe _JsApi and restricted surface

When `MainApp` is closing or `app.loop` closes/times out (`timeout=5`), `_JsApi.get_state()` SHALL return `{}`, and fire-and-forget `_JsApi` calls SHALL catch `RuntimeError` cleanly and `.close()` any unscheduled coroutine (zero `RuntimeWarning`). `_JsApi` MUST NOT expose `select_all` or `set_folder_path`; `SyncFrame.select_all()` remains intact. Verified at `_JsApi` and `MainApp`.

#### Scenario: Shutdown races return safe defaults without unawaited coroutine warnings
- **WHEN** `_JsApi.get_state()` or an async `_JsApi` command (such as `sync()` or `login()`) runs as `app.loop` closes or times out
- **THEN** `get_state()` returns `{}`, unscheduled coroutines are explicitly closed with zero `RuntimeWarning`, and `_JsApi` exposes neither `select_all` nor `set_folder_path`

### Requirement: Split off-loop folder dialog and on-loop frame re-verification for browse_folder

`_JsApi.browse_folder()` (`src/idat_sync/ui/app.py`) SHALL check `(isinstance(frame, SyncFrame), has_active_tasks, folder_path)` on `app.loop` (`timeout=5`), run blocking `MainApp.pick_folder()` off-loop, and re-verify the same `SyncFrame` with `not has_active_tasks` on `app.loop` (`timeout=5`) before `set_folder_path(chosen)`. It SHALL return `""` if not `SyncFrame`, closing, or on hop failure/timeout. `SyncFrame.browse_folder()` remains intact. Verified at `_JsApi` and `MainApp`.

#### Scenario: browse_folder keeps blocking folder dialog off app.loop and re-verifies frame on apply
- **WHEN** `_JsApi.browse_folder()` runs while `app.loop` is running and `pick_folder()` returns a chosen directory
- **THEN** `pick_folder()` executes on the worker thread without blocking `app.loop`, `set_folder_path(chosen)` runs on `app.loop` only if the active frame is still the same `SyncFrame` with `not has_active_tasks`, and if the user logged out or started syncing during the dialog the chosen path is not applied

#### Scenario: browse_folder returns empty string on shutdown or timeout
- **WHEN** `_JsApi.browse_folder()` runs while `MainApp` is closing or a loop hop times out
- **THEN** `browse_folder()` returns `""` without raising

### Requirement: SolidJS bridge lifecycle and stale-hydration guard

`bridge.ts` and `types.ts` SHALL export idempotent `initBridge()`, `isReady()`, `appState`, and `progressById` while keeping `window.__onPythonState` and `window.__onFileProgress` removed. On module/bridge initialization before `hydrate()`, `bridge.ts` SHALL seed `appState` synchronously via `normalizeState(window.__INITIAL_STATE__)` when `window.__INITIAL_STATE__` is present. `initBridge()` SHALL attach `"idat:state"` and `"idat:progress"` immediately and still run a catch-up `api.get_state()` once on `pywebview.api` or `pywebviewready` (`{ once: true }`), discarding late `get_state()` if `"idat:state"` arrived (`hasPushedState`). Verified via `npm run typecheck`, `npm run build`, and `tests/test_ui_smoke.py`.

#### Scenario: Inline initial state seeds appState synchronously before pywebviewready
- **WHEN** the page loads with `window.__INITIAL_STATE__` populated and `window.pywebview` is not yet injected
- **THEN** `appState` immediately reflects the normalized inline state during hydration without waiting for `pywebviewready`, and once `pywebviewready` fires a catch-up `api.get_state()` still reconciles any newer Python state

#### Scenario: Stale initial hydration does not overwrite pushed state
- **WHEN** `initBridge()` starts an async `api.get_state()` call and an `"idat:state"` `CustomEvent` arrives before `get_state()` resolves
- **THEN** `appState` reflects the pushed `"idat:state"` snapshot and ignores the late `get_state()` result when it resolves

### Requirement: Typed SolidJS api Proxy with pre-ready and rejection handling

`frontend/src/bridge.ts` and `types.ts` (rebuilt into `src/idat_sync/ui/index.html`) SHALL export a typed `api` Proxy implementing `PywebviewApi` (replacing `callApi(...)` across all callers and removing `PywebviewApi.select_all`). Pre-ready calls SHALL log `console.warn` and resolve `undefined` without throwing; rejected Promises SHALL log `console.error`. Verified via `npm run typecheck`, `npm run build`, `tests/test_ui_smoke.py`, and `tests/test_auth.py`.

#### Scenario: Typed api Proxy handles pre-ready calls and Promise rejections without throwing
- **WHEN** a component invokes `api.sync()` before `window.pywebview?.api` is injected, or an underlying `pywebview.api` method returns a rejected Promise
- **THEN** the pre-ready call logs via `console.warn` and resolves `undefined`, rejected Promises are logged via `console.error`, and compiled `src/idat_sync/ui/index.html` contains `"idat:state"` / `"idat:progress"` and neither `__onPythonState` nor `__onFileProgress`

### Requirement: Spread-based state normalization and active-download progress pruning

`normalizeState` (`frontend/src/bridge.ts`) SHALL merge partial payloads via `{ ...INITIAL_STATE, ...raw }` with nullish/array guards on `activity`, `courses`, `refreshing_course_ids`, `bulk_sync_course_ids`, and `download_recordings` (default `true`). `applyPythonState` SHALL clear `progressById` to `{}` when `!next.has_active_tasks` and prune it to `next.activity.downloading` IDs when `true`. Verified via `npm run typecheck`, `npm run build`, and `tests/test_ui_smoke.py`.

#### Scenario: Batched progress updates render live bars and stale completed ids are pruned
- **WHEN** `"idat:progress"` delivers a batch map `{"file-1": ..., "file-2": ...}` during concurrent downloads, and a subsequent `"idat:state"` keeps `has_active_tasks: true` with only `"file-2"` in `activity.downloading`
- **THEN** both files render live progress from the batch, and after the state update `"file-1"` is pruned from `progressById` while `"file-2"` is retained
