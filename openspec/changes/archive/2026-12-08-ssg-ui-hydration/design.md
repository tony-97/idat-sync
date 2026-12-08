# Design

## Context

See `proposal.md` for motivation and scope. Existing long-lived architecture decisions live in [ADR-0008](../../../docs/adr/0008-vite-solidjs-single-file-ui.md) (Vite + SolidJS single-file bundle), [ADR-0009](../../../docs/adr/0009-frontend-i18n-and-preferences-persistence.md) (i18n & preferences), [ADR-0011](../../../docs/adr/0011-run-js-custom-event-bridge.md) (`run_js` + `CustomEvent` bridge), and [ADR-0012](../../../docs/adr/0012-peer-driving-adapters-and-strict-composition-root.md) (driving-adapter boundaries & `PlatformHost`).

`frontend/` uses Solid 2 (`solid-js` ^2.0.4, `@solidjs/web` ^2.0.4, `@solidjs/vite-plugin` ^3.0.1, `vite` ^8.4.0, `vite-plugin-singlefile` ^2.3.4), which already provides `renderToString`, `generateHydrationScript`, and `hydrate` with zero added dependencies. This change introduces a new architectural trade-off that will be recorded in `docs/adr/0013-build-time-solidjs-ssg-and-hydration.md` (with a cross-reference note added to ADR-0008).

## Goals / Non-Goals

**Goals:**
- Paint the real startup screen (`login`, `onboarding`, or `workspace`) in the user's resolved theme and locale at 0ms from pure HTML + inline CSS before JavaScript finishes parsing.
- Hydrate SolidJS in-place without DOM replacement or hydration mismatches across desktop and Android viewports.
- Eliminate the startup `pywebviewready` → `api.get_state()` IPC wait for initial render while keeping catch-up state reconciliation intact.
- Preserve `npm run dev` ergonomics and single-file CSS/JS packaging inside `src/idat_sync/ui/index.html`.

**Non-Goals:**
- Changing Android `PythonActivity` / p4a splash lifecycle or adding a native splash overlay.
- Pre-rendering post-startup states (loaded course trees, active downloads, MFA, errors).
- Keeping the legacy `load_ui_html(theme=...)` signature.

## Decisions

### 1. Build-time SolidJS 2 SSG + `hydrate()` (over splash shell or `render()` swap)
- **Choice**: Enable `hydratable: true` on the Vite client build, inject Solid's `generateHydrationScript()` into `<head>` of `src/idat_sync/ui/index.html`, and run a Vite SSR build + Node prerender script calling `renderToString()` for the 6 startup variants (`{login, onboarding, workspace} × {en, es}`). On the client, `index.tsx` calls `hydrate(() => <App />, root)` when `#root` has pre-rendered children and falls back to `render(() => <App />, root)` when empty (Vite dev server and non-startup states).
- **Alternatives rejected**:
  - *Single generic loading shell*: Still shows a splash screen until JS boots instead of the real UI.
  - *Static HTML snapshot + `render()` DOM replacement*: Simpler build, but feels like a workaround and drops early user input on the login form during the swap.
  - *Extending p4a native splash on Android*: Only hides the blank flash by extending total wait time, requires native Android workarounds, and does not help older desktop machines.

### 2. Packaging 6 pre-rendered `.html` fragments under `src/idat_sync/ui/prerender/`
- **Choice**: Emit `src/idat_sync/ui/prerender/{login,onboarding,workspace}-{en,es}.html` alongside `src/idat_sync/ui/index.html` (which carries `<div id="root"><!--APP_HTML--></div>` and a `<!--INITIAL_STATE-->` script slot). Add `"prerender/*.html"` to `pyproject.toml` `[tool.setuptools.package-data]`. `buildozer.spec` already includes `html` in `source.include_exts`.
- **Alternatives rejected**:
  - *Single `prerender.json`*: Requires adding `json` to `buildozer.spec` `source.include_exts` and parsing JSON for all 6 views on every startup.
  - *Embedding all 6 views inside `index.html`*: Bloats `index.html` and adds runtime stripping logic.

### 3. Startup HTML & inline state injection in `load_ui_html(initial_state, *, platform=None)`
- **Choice**: Replace `load_ui_html(theme="", *, platform=None)` with `load_ui_html(initial_state: Mapping[str, Any], *, platform: PlatformHost | None = None) -> str` and update all callers (`MainApp.run()`, `tests/test_auth.py`, `tests/test_ui_smoke.py`).
  - **Theme & Locale**: Resolve `theme` (`initial_state["theme"]` if supported, else `platform.system_theme()`) and `locale` (`initial_state["locale"]` if supported, else `platform.system_locale()` normalized to `"en" | "es"`, defaulting to `"en"`). Set `lang="{resolved_locale}"` and (when non-empty) `data-theme="{resolved_theme}"` on `<html>`.
  - **Startup shape matching**: Match a pre-rendered fragment only when `initial_state` matches one of the 3 clean startup shapes emitted by `LoginFrame.__init__` / `SyncFrame.__init__`:
    - `login`: `view == "login"`, `not mfa_open`, `not is_login`, `not error`, `not username`
    - `onboarding`: `view == "sync"`, `not folder_path`, `not courses_loaded`, `not is_syncing`, `not error`
    - `workspace`: `view == "sync"`, `bool(folder_path)`, `not courses`, `not courses_loaded`, `not is_syncing`, `not error`
    For any other state (e.g. rich-state smoke tests with pre-populated courses or MFA), leave `#root` empty so `index.tsx` falls back to `render()` with zero hydration mismatch.
  - **`folder_path` substitution**: Pre-render `workspace` with `folder_path: "__IDAT_FOLDER_PATH__"`; at startup, substitute `html.escape(folder_path, quote=True)` into the fragment before injecting into `#root`.
  - **Safe inline state**: Inject `<script>window.__INITIAL_STATE__ = <json>;</script>` before the main bundle script, escaping `<` as `\u003c`, `>` as `\u003e`, `&` as `\u0026`, `\u2028`, and `\u2029` so arbitrary `folder_path` strings cannot break out of `<script>`.

### 4. OS system locale resolution on `PlatformHost`
- **Choice**: Add `system_locale(self) -> str | None` to `PlatformHost` in `src/idat_sync/ui/platform.py`:
  - `DesktopPlatformHost`: inspect `locale.getlocale()[0]` (falling back to `LC_ALL`/`LANG` env vars) and return `"es"` when it starts with `"es"` (case-insensitive), else `"en"` (or `None` if unavailable, which `load_ui_html` defaults to `"en"`).
  - `AndroidPlatformHost`: read `java.util.Locale.getDefault().getLanguage()` via `jnius.autoclass("java.util.Locale")` (catching failures cleanly).
  - `frontend/src/i18n/index.ts`: resolve initial `locale` signal from `appState.locale` (`"en" | "es"`), then `document.documentElement.lang` (`es*` → `"es"`, `"en"` → `"en"`), then `navigator.language`, ensuring SSR HTML and client hydration always agree.

### 5. SSR-safe `App.tsx` and synchronous `bridge.ts` seed
- **Choice**:
  - In `App.tsx`, initialize `isDesktop` signal to `false` and register/read `window.matchMedia("(min-width: 60rem)")` inside `onMount()`. Layout breakpoints already use pure CSS (`desk:...`, `max-sm:...`), so deferring `isDesktop` causes zero structural DOM mismatch during hydration on both Android and Desktop.
  - In `bridge.ts`, add an explicit SSR-safe state setter helper (`seedInitialState` / reading `window.__INITIAL_STATE__` when `!isServer`) so `appState` is already populated before `hydrate()` runs. Retain the existing `api.get_state()` call on `pywebviewready` (still guarded by `hasPushedState`) so any state transition occurring between `create_window()` and `pywebviewready` is reconciled without regressions.
  - During SSR prerendering, provide an entry module (`frontend/src/entry-server.tsx`) that sets the view's exact startup state + locale into `bridge.ts` / `i18n` and calls `renderToString(() => <App />)`.

### 6. Modules Touched & Public Verification Seams
- **Modules touched**:
  - Frontend build & SSR: `frontend/vite.config.ts`, `frontend/package.json`, `frontend/index.html`, `frontend/src/entry-server.tsx`, `frontend/scripts/prerender.mjs` (or `.ts`)
  - Frontend runtime: `frontend/src/types.ts`, `frontend/src/bridge.ts`, `frontend/src/i18n/index.ts`, `frontend/src/App.tsx`, `frontend/src/index.tsx`
  - Built assets: `src/idat_sync/ui/index.html`, `src/idat_sync/ui/prerender/{login,onboarding,workspace}-{en,es}.html`
  - Python UI & packaging: `src/idat_sync/ui/platform.py`, `src/idat_sync/ui/app.py`, `pyproject.toml`
  - Docs & tests: `docs/adr/0008-vite-solidjs-single-file-ui.md`, `docs/adr/0013-build-time-solidjs-ssg-and-hydration.md`, `tests/test_auth.py`, `tests/test_ui_smoke.py`
- **Public verification seams**:
  1. `frontend/`: `npm run typecheck` and `npm run build`
  2. Python unit seam (`tests/test_auth.py`): `load_ui_html()`, `PlatformHost.system_locale()`, and `MainApp.run()`
  3. Headless Chromium E2E seam (`tests/test_ui_smoke.py`): pre-JS rendered DOM checks, zero-error `hydrate()` across all 3 startup views (`en` & `es`), `isDesktop` post-mount check, and all existing bridge/UI smoke scenarios
  4. Packaging seam: `pyproject.toml` package-data (`"prerender/*.html"`) and `buildozer.spec` (`html` in `source.include_exts`)

## Risks / Trade-offs

- **Hydration mismatch if startup state diverges from SSR template** → Mitigation: `load_ui_html()` injects a pre-rendered fragment only when `initial_state` matches the exact 3 clean startup shapes, and `tests/test_ui_smoke.py` runs headless Chromium hydration tests against real `MainApp` startup snapshots with zero-error / zero-warning assertions.
- **Slight client JS bundle size increase from `hydratable: true` + hydration script** → Mitigation: First paint no longer waits on JS parsing at all (0ms HTML+CSS paint), so a few KB of hydration runtime is far outweighed by removing the 0.5–1s blank screen.
- **SolidJS 2 SSR/Vite 8 plugin configuration nuances** → Mitigation: Verify `npm run build` output and headless Chromium hydration early in the first frontend vertical slice; keep the prerender script minimal using standard Vite SSR build + Node import of the compiled server bundle.
- **Stale pre-rendered fragments if frontend components change without rebuilding** → Mitigation: Make `npm run build` generate both `src/idat_sync/ui/index.html` and `src/idat_sync/ui/prerender/*.html` in one atomic command.
