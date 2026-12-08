# Proposal

## Why

On Android and older laptops, launching the app produces a noticeable 0.5–1 second blank screen after the native window opens because `src/idat_sync/ui/index.html` ships an empty `<div id="root"></div>`, parses ~134 KB of JavaScript, mounts with an empty initial view (`view: ""`), and waits for `pywebviewready` plus a `get_state()` IPC round-trip before painting anything. Pre-rendering the startup views to static HTML at build time and injecting the matching fragment alongside inline initial state from Python eliminates the blank screen and IPC wait while keeping SolidJS reactivity.

## What Changes

- Add build-time SolidJS 2 SSR pre-rendering (`renderToString` + `generateHydrationScript`) in `frontend/` producing `src/idat_sync/ui/index.html` (hydratable client bundle + hydration script + root placeholder) and 6 pre-rendered view fragments under `src/idat_sync/ui/prerender/{login,onboarding,workspace}-{en,es}.html`.
- Package `prerender/*.html` in `pyproject.toml` `[tool.setuptools.package-data]` (`buildozer.spec` already includes `.html` files).
- **BREAKING**: Change `load_ui_html(initial_state, *, platform=None) -> str` in `src/idat_sync/ui/app.py` to accept `initial_state` instead of `theme`, and update `MainApp.run()`, `tests/test_auth.py`, and `tests/test_ui_smoke.py` accordingly.
- Add `PlatformHost.system_locale()` in `src/idat_sync/ui/platform.py` (OS locale on desktop, `Locale.getDefault()` on Android, fallback `"en"`) so unset `locale == ""` resolves consistently at 0ms.
- Inject `data-theme`, `lang`, `</script>`-safe `window.__INITIAL_STATE__`, and—when `initial_state` matches one of the 3 clean startup shapes—the matching pre-rendered fragment (with HTML-escaped `folder_path` substituted into `workspace`).
- Update `frontend/src/` for SSR-safe hydration: defer `window.matchMedia` in `App.tsx` to `onMount()`, resolve initial locale from `appState.locale` / `document.documentElement.lang` in `i18n/index.ts`, seed `appState` synchronously from `window.__INITIAL_STATE__` in `bridge.ts` (keeping guarded `api.get_state()` catch-up on `pywebviewready`), and call `hydrate()` in `index.tsx` when `#root` has pre-rendered children (falling back to `render()` when empty).
- Record the architecture trade-off in `docs/adr/0013-build-time-solidjs-ssg-and-hydration.md` with a cross-reference note on `docs/adr/0008-vite-solidjs-single-file-ui.md`.

## Non-Goals

- Replacing SolidJS or dropping single-file CSS/JS inlining inside `index.html`.
- Modifying Android `PythonActivity` / p4a splash screen Java internals.
- Pre-rendering dynamic post-login course lists, error banners, MFA screens, or active sync progress.
- Maintaining backward compatibility for the old `load_ui_html(theme=...)` signature.

## Capabilities

### New Capabilities
- `ui-prerendering`: Build-time SolidJS SSR pre-rendering of startup views (`login`, `onboarding`, `workspace` × `en`, `es`), fragment packaging, startup HTML/state injection with safe escaping, and client-side hydration with empty-root fallback.

### Modified Capabilities
- `ui-preferences`: Update startup HTML injection contract from `load_ui_html(theme=...)` to `load_ui_html(initial_state, *, platform=None)` with `PlatformHost.system_locale()` resolution and `<html lang="..." data-theme="...">` injection.
- `webview-bridge`: Seed `bridge.ts` `appState` synchronously from `window.__INITIAL_STATE__` before hydration while retaining the guarded `api.get_state()` catch-up on `pywebviewready`.

## Impact

- **Frontend**: `frontend/vite.config.ts`, `frontend/package.json`, `frontend/index.html`, new SSR entry/prerender script, `frontend/src/App.tsx`, `frontend/src/bridge.ts`, `frontend/src/i18n/index.ts`, `frontend/src/index.tsx`, `frontend/src/types.ts`.
- **Python UI & Packaging**: `src/idat_sync/ui/app.py`, `src/idat_sync/ui/platform.py`, `src/idat_sync/ui/index.html`, `src/idat_sync/ui/prerender/*.html`, `pyproject.toml`.
- **Tests & Docs**: `tests/test_auth.py`, `tests/test_ui_smoke.py`, `docs/adr/0008-vite-solidjs-single-file-ui.md`, `docs/adr/0013-build-time-solidjs-ssg-and-hydration.md`.
- **Applicable `agent-os` standards**: `frontend/i18n-messages`, `global/layer-boundaries`, `testing/composition-and-seams`.
