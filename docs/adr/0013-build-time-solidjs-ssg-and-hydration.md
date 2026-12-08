# Build-Time SolidJS SSG and Client Hydration

## Context

Launching `idat-sync` on Android and older laptops previously produced a 0.5–1 second blank screen after the native WebView window opened because `src/idat_sync/ui/index.html` shipped an empty `<div id="root"></div>`, parsed ~134 KB of JavaScript, mounted an empty initial view (`view: ""`), and waited for `pywebviewready` plus an async `api.get_state()` IPC round-trip before painting anything.

Existing architectural constraints ([ADR-0008](./0008-vite-solidjs-single-file-ui.md), [ADR-0009](./0009-frontend-i18n-and-preferences-persistence.md), [ADR-0011](./0011-run-js-custom-event-bridge.md), and [ADR-0012](./0012-peer-driving-adapters-and-strict-composition-root.md)) require keeping a single-file `index.html` bundle with zero Node runtime, pure-Python testable UI controllers, and `PlatformHost` OS abstractions.

## Decision

We adopt build-time SolidJS 2 SSR pre-rendering with in-place client hydration (`hydrate()`):

1. **Build-time SSG fragments**: `npm run build` in `frontend/` compiles a hydratable client bundle (`src/idat_sync/ui/index.html` with Solid's `generateHydrationScript()` and `<!--INITIAL_STATE-->` / `<!--APP_HTML-->` placeholders) and executes an SSR build + Node prerender script (`frontend/scripts/prerender.mjs`) using `renderToString()` to emit 6 static fragments under `src/idat_sync/ui/prerender/{login,onboarding,workspace}-{en,es}.html`.
2. **Startup HTML & inline state injection**: `load_ui_html(initial_state, *, platform=None)` in `src/idat_sync/ui/app.py` resolves `theme` and `locale` (via `PlatformHost.system_theme()` and `PlatformHost.system_locale()`), injects `data-theme` and `lang` onto `<html>`, injects `</script>`-safe `window.__INITIAL_STATE__`, and injects the matching pre-rendered fragment only when `initial_state` matches one of the 3 clean startup shapes (`login`, `onboarding`, `workspace`, with HTML-escaped `folder_path` substitution). Non-startup states leave `#root` empty.
3. **SSR-safe hydration & bridge seeding**: `App.tsx` defers `window.matchMedia` to `createEffect` (post-mount), `i18n/index.ts` resolves initial locale from `appState.locale` / `document.documentElement.lang` before `navigator.language`, `bridge.ts` seeds `appState` synchronously from `window.__INITIAL_STATE__` while keeping the guarded `api.get_state()` catch-up on `pywebviewready`, and `index.tsx` calls `hydrate()` when `#root` has children (falling back to `render()` when empty).

## Consequences

- **Zero-delay first paint**: The WebView renders the real startup UI in the user's resolved theme and locale from HTML + inline CSS before JavaScript finishes parsing or `pywebviewready` fires.
- **No hydration mismatches**: Only the 3 clean startup shapes inject pre-rendered DOM; rich or mid-flow states fall back cleanly to `render()`.
- **Atomic build & packaging**: `npm run build` regenerates `index.html` and all 6 `prerender/*.html` fragments together, and `pyproject.toml` packages `prerender/*.html` alongside `index.html`.
