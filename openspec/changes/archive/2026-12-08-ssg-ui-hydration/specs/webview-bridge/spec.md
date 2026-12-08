# Spec Delta

## MODIFIED Requirements

### Requirement: SolidJS bridge lifecycle and stale-hydration guard

`bridge.ts` and `types.ts` SHALL export idempotent `initBridge()`, `isReady()`, `appState`, and `progressById` while keeping `window.__onPythonState` and `window.__onFileProgress` removed. On module/bridge initialization before `hydrate()`, `bridge.ts` SHALL seed `appState` synchronously via `normalizeState(window.__INITIAL_STATE__)` when `window.__INITIAL_STATE__` is present. `initBridge()` SHALL attach `"idat:state"` and `"idat:progress"` immediately and still run a catch-up `api.get_state()` once on `pywebview.api` or `pywebviewready` (`{ once: true }`), discarding late `get_state()` if `"idat:state"` arrived (`hasPushedState`). Verified via `npm run typecheck`, `npm run build`, and `tests/test_ui_smoke.py`.

#### Scenario: Inline initial state seeds appState synchronously before pywebviewready
- **WHEN** the page loads with `window.__INITIAL_STATE__` populated and `window.pywebview` is not yet injected
- **THEN** `appState` immediately reflects the normalized inline state during hydration without waiting for `pywebviewready`, and once `pywebviewready` fires a catch-up `api.get_state()` still reconciles any newer Python state

#### Scenario: Stale initial hydration does not overwrite pushed state
- **WHEN** `initBridge()` starts an async `api.get_state()` call and an `"idat:state"` `CustomEvent` arrives before `get_state()` resolves
- **THEN** `appState` reflects the pushed `"idat:state"` snapshot and ignores the late `get_state()` result when it resolves
