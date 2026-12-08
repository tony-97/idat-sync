# ui-prerendering Specification

## Purpose

Defines build-time SolidJS static pre-rendering of startup UI views (`login`, `onboarding`, `workspace` in `en` and `es`), packaging of pre-rendered HTML fragments, startup HTML and inline state injection in Python, and SSR-safe client hydration with empty-root fallback.

## Requirements

### Requirement: Build-time startup view pre-rendering and fragment packaging

`npm run build` in `frontend/` SHALL emit a hydratable `src/idat_sync/ui/index.html` (with SolidJS hydration script and root placeholder) and 6 fragments at `src/idat_sync/ui/prerender/{login,onboarding,workspace}-{en,es}.html`. `pyproject.toml` SHALL include `"prerender/*.html"` in `idat_sync.ui` package data and `buildozer.spec` SHALL keep `html` in `source.include_exts`. Verified via `npm run typecheck`, `npm run build`, and packaging checks.

#### Scenario: Production build emits index.html and all 6 startup view fragments
- **WHEN** `npm run typecheck` and `npm run build` run in `frontend/`
- **THEN** `src/idat_sync/ui/index.html` contains the SolidJS hydration script and root placeholder, and all 6 non-empty fragment files exist at `src/idat_sync/ui/prerender/{login,onboarding,workspace}-{en,es}.html` with `workspace` containing the `__IDAT_FOLDER_PATH__` sentinel

#### Scenario: Pre-rendered fragments are packaged for desktop wheels and Android APK
- **WHEN** `pyproject.toml` package data for `idat_sync.ui` and `buildozer.spec` `source.include_exts` are inspected
- **THEN** `pyproject.toml` includes `"prerender/*.html"` alongside `"index.html"` and `buildozer.spec` includes `html`

### Requirement: Startup HTML fragment matching and workspace folder substitution

`load_ui_html(initial_state, *, platform=None)` (`src/idat_sync/ui/app.py`) SHALL inject a pre-rendered fragment into `#root` ONLY for the 3 clean startup shapes (`login`, `onboarding`, `workspace`), substituting HTML-escaped `folder_path` for `__IDAT_FOLDER_PATH__` in `workspace`. For any non-startup state, it MUST leave `#root` empty to avoid hydration mismatch. Verified at `load_ui_html` in `tests/test_auth.py` and `tests/test_ui_smoke.py`.

#### Scenario: Clean startup states inject matching localized pre-rendered HTML
- **WHEN** `load_ui_html(initial_state)` is called with a clean `login` (`view="login"`, `mfa_open=False`, `is_login=False`, `error=""`), `onboarding` (`view="sync"`, `folder_path=""`, `courses_loaded=False`, `is_syncing=False`, `error=""`), or `workspace` (`view="sync"`, non-empty `folder_path`, `courses=[]`, `courses_loaded=False`, `is_syncing=False`, `error=""`) state
- **THEN** `#root` contains the matching localized pre-rendered HTML before any JavaScript executes, and `workspace` replaces `__IDAT_FOLDER_PATH__` with HTML-escaped `folder_path` (escaping `&`, `<`, `>`, `"`, `'`)

#### Scenario: Non-startup state leaves root empty to avoid hydration mismatch
- **WHEN** `load_ui_html(initial_state)` is called with non-startup state such as `mfa_open=True`, `is_syncing=True`, non-empty `error`, or pre-populated `courses`
- **THEN** the returned HTML leaves `#root` empty while still injecting `data-theme`, `lang`, and `window.__INITIAL_STATE__`

### Requirement: Inline initial state injection with safe script escaping

`load_ui_html(initial_state, *, platform=None)` SHALL inject an inline `<script>window.__INITIAL_STATE__ = ...;</script>` tag before the main bundle script containing the JSON-serialized startup state (with resolved `locale` when applicable). Serialized JSON MUST escape `<` (preventing `</script>` or HTML comment breakout) so arbitrary `folder_path` or state values cannot corrupt the HTML document. Verified at `load_ui_html` in `tests/test_auth.py` and `tests/test_ui_smoke.py`.

#### Scenario: Special characters in folder_path cannot break out of inline script tag
- **WHEN** `load_ui_html(initial_state)` runs with `folder_path="/tmp/</script><img src=x>"`
- **THEN** the injected inline script contains valid JavaScript that parses back to the exact `folder_path` string, contains no unescaped `</script>` sequence inside the payload, and renders HTML-escaped text in `#root`

### Requirement: SSR-safe client hydration and empty-root render fallback

`App` (`frontend/src/App.tsx`) SHALL default `isDesktop` to `false` during SSR/hydration and sync `window.matchMedia("(min-width: 60rem)")` in `onMount()`. `i18n/index.ts` SHALL resolve initial locale from `appState.locale` or `document.documentElement.lang` before `navigator.language`. `index.tsx` SHALL call `hydrate()` when `#root` has children and fall back to `render()` when empty. Verified via `npm run typecheck`, `npm run build`, and `tests/test_ui_smoke.py`.

#### Scenario: Pre-rendered startup views hydrate in-place without errors on desktop and mobile viewports
- **WHEN** headless Chromium loads `load_ui_html(initial_state)` for each of the 3 startup views (`login`, `onboarding`, `workspace`) in both `en` and `es`
- **THEN** the initial HTML already contains rendered view DOM prior to JS execution, SolidJS hydrates with zero runtime errors, zero console errors, and zero hydration warnings, interactive controls work immediately, and `isDesktop` reflects the viewport after mount

#### Scenario: Empty root falls back cleanly to client render
- **WHEN** `index.tsx` boots against an empty `<div id="root"></div>` (such as Vite dev mode or a non-startup `load_ui_html` state)
- **THEN** the app mounts via `render()` with zero errors and renders the state provided by `window.__INITIAL_STATE__` or `pywebview`
