# Proposal

## Why

The Python <-> `pywebview` <-> SolidJS bridge in `src/idat_sync/ui/app.py` and `frontend/src/bridge.ts` has two structural flaws: eight `_JsApi` methods read or mutate `SyncFrame` and `CourseTree` directly from `pywebview` worker threads concurrently with `app.loop` (and resolve `active_frame` off-loop), while `push_state()` and `push_progress()` call blocking `window.evaluate_js(...)` directly on `app.loop` using ad-hoc `window.__onPythonState` / `window.__onFileProgress` globals. Cleaning up both sides eliminates concurrency hazards, removes `eval()` and native UI-thread stalls from the asyncio loop, and simplifies the SolidJS bridge contract without adopting `pywebview 6.2.1`'s `window.state` (see `docs/adr/0011-run-js-custom-event-bridge.md`).

## What Changes

- Extract a pure-Python `WebViewBridge` (`src/idat_sync/ui/bridge.py`, zero `webview` imports) that pushes `"idat:state"` and batched `"idat:progress"` (`Record<string, FileProgressPayload>`) DOM `CustomEvent`s strictly via `window.run_js("window.dispatchEvent(new CustomEvent(...));void 0")`.
- Add 2-stage non-blocking coalescing (`loop.call_soon` per turn on `app.loop` + single daemon push worker thread gated on `window.events.loaded` during `MainApp.run()`), flushing pending progress before pending state, suppressing teardown errors, and preserving synchronous dispatch when `app.loop` is not running.
- Marshal every `_JsApi` method onto `app.loop` with in-loop `active_frame` resolution, split `browse_folder()` into off-loop `pick_folder()` with on-loop pre/post checks, and handle shutdown races cleanly without unawaited-coroutine warnings.
- **BREAKING (internal JS bridge)**: Remove `window.__onPythonState`, `window.__onFileProgress`, `_JsApi.select_all`, `PywebviewApi.select_all`, and `callApi(...)`; replace with `"idat:state"` / `"idat:progress"` `CustomEvent`s, an idempotent `initBridge()`, `isReady()` signal, typed `api` Proxy, stale-hydration guard, active-download `progressById` pruning, and spread-based `normalizeState()`.
- Rebuild the single-file frontend bundle `src/idat_sync/ui/index.html` and update Python unit tests and headless Chromium smoke tests.

## Capabilities

### New Capabilities
- `webview-bridge`: Thread-safe Python <-> `pywebview` <-> SolidJS bridge covering `WebViewBridge` (`run_js` + `CustomEvent` + 2-stage coalescing + `events.loaded` gating), full `app.loop` marshaling on `_JsApi`, and the reactive SolidJS `bridge.ts` contract (`isReady`, typed `api`, hydration race protection, and `progressById` pruning).

### Modified Capabilities
- `ui-preferences`: Update the two frontend requirements that reference `callApi("set_theme", ...)` and `callApi("set_download_recordings", ...)` to use the typed `api` Proxy (`api.set_theme(...)`, `api.set_download_recordings(...)`), while keeping all preference persistence, validation, and default-hydration behaviors unchanged.

## Non-Goals

- Adding a Vite dev-server HMR mode (`DEV=1` -> `localhost:5173`) to `MainApp.run()`.
- Using `pywebview`'s `window.state` / `pywebview.state` shared state transport.
- Changing `LoginFrame`, `SyncFrame`, `CourseTree`, `GLOSSARY.md`, or visual UI layouts (including no new `isReady()` loading screen).
- Splitting `AppState` into nested slices.

## Applicable Standards

From `agent-os/standards/index.yml`:
- `global/layer-boundaries`: Keep `webview` imports confined to `src/idat_sync/ui/app.py` (zero `webview` imports in `src/idat_sync/ui/bridge.py`) and zero `infrastructure/` imports in `ui/`.
- `testing/composition-and-seams`: Verify at confirmed UI seams (`WebViewBridge`, `MainApp`/`_JsApi`, compiled `index.html` Chromium harness, and `tests/test_architecture.py`).
- `frontend/i18n-messages`: Preserve existing `en`/`es` dictionary and `UiMessage` hydration behavior across `frontend/src/i18n/index.ts` callers.

## Impact

- Python: new `src/idat_sync/ui/bridge.py`; updated `src/idat_sync/ui/app.py`.
- Frontend: `frontend/src/{types,bridge,theme}.ts`, `frontend/src/i18n/index.ts`, `frontend/src/components/{ActivityPanel,AuthOnboarding,CourseMain,Sidebar,SyncBar}.tsx`, rebuilt `src/idat_sync/ui/index.html`.
- Tests: `tests/test_auth.py`, `tests/test_i18n_ui.py`, `tests/test_ui_smoke.py`, plus new bridge/concurrency unit tests.
- Docs: `docs/adr/0011-run-js-custom-event-bridge.md` and `docs/adr/0008-vite-solidjs-single-file-ui.md` (already recorded).
