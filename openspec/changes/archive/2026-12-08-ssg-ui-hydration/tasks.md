# Tasks

## 1. Frontend SSR Pre-rendering & Client Hydration

- [x] 1.1 Make the SolidJS frontend SSR-safe and hydration-ready (`App.tsx` deferred `window.matchMedia` inside `onMount()`, `i18n/index.ts` initial locale from `appState.locale` / `document.documentElement.lang` before `navigator.language`, `bridge.ts` synchronous `window.__INITIAL_STATE__` seed keeping guarded `api.get_state()` catch-up, `types.ts` `Window.__INITIAL_STATE__`, `index.tsx` `root.hasChildNodes() ? hydrate : render`) and verify `npm run typecheck` passes in `frontend/`.
- [x] 1.2 Add `frontend/src/entry-server.tsx`, SSR prerender script, `frontend/vite.config.ts` (`hydratable: true`), `frontend/index.html` placeholders (`<!--INITIAL_STATE-->` and `<!--APP_HTML-->`), and `"prerender/*.html"` in `pyproject.toml` `[tool.setuptools.package-data]`; verify `npm run build` produces `src/idat_sync/ui/index.html` (containing Solid's hydration script and placeholders) and all 6 non-empty fragments under `src/idat_sync/ui/prerender/{login,onboarding,workspace}-{en,es}.html` with `__IDAT_FOLDER_PATH__` in `workspace`.

## 2. Python Startup Locale, State, & Fragment Injection

- [x] 2.1 Add `PlatformHost.system_locale()` in `src/idat_sync/ui/platform.py` (desktop OS locale and Android `java.util.Locale.getDefault()` normalized to `"en"` / `"es"` or `None`) and verify via failing-first unit tests in `tests/test_auth.py`.
- [x] 2.2 Update `load_ui_html(initial_state, *, platform=None)` and `MainApp.run()` in `src/idat_sync/ui/app.py` to resolve `theme` and `locale`, inject `lang`/`data-theme`, inject `</script>`-safe `window.__INITIAL_STATE__`, match and inject pre-rendered fragments only for the 3 clean startup shapes (with HTML-escaped `folder_path` substitution for `__IDAT_FOLDER_PATH__`), and leave `#root` empty for non-startup states; verify via updated and new tests at the `load_ui_html` and `MainApp` seams in `tests/test_auth.py`.

## 3. End-to-End Hydration Smoke Tests & ADR

- [x] 3.1 Update `tests/test_ui_smoke.py` to pass `initial_state` to `load_ui_html()` and add headless Chromium smoke tests verifying pre-JS rendered DOM, zero-error/zero-warning `hydrate()` across `login`, `onboarding`, and `workspace` (`en` and `es`), synchronous `__INITIAL_STATE__` before `pywebviewready`, special-character `folder_path` escaping, and post-mount `isDesktop` behavior; verify `tests/test_ui_smoke.py` passes.
- [x] 3.2 Add `docs/adr/0013-build-time-solidjs-ssg-and-hydration.md` and a brief cross-reference note in `docs/adr/0008-vite-solidjs-single-file-ui.md`, verifying links and formatting.

## 4. Final Verification

- [x] 4.1 Run the full test suite, typecheck, and lint (`npm run typecheck` and `npm run build` in `frontend/`, full Python test suite including `tests/test_ui_smoke.py` and `tests/test_p4a_hook.py`, `mypy`, `ruff check`, and `pylint` at 10.0/10.0).
