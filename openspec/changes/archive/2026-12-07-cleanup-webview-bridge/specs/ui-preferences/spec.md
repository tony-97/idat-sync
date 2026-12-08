# ui-preferences Spec Delta

## MODIFIED Requirements

### Requirement: Frontend theme state hydration and persisted 2-state toggle

The SolidJS frontend (`types.ts`, `bridge.ts`, `theme.ts`, `App.tsx`, rebuilt into `src/idat_sync/ui/index.html`) SHALL define `Theme = "light" | "dark"`, `theme: Theme | ""` on `AppState` (default `""`), and `set_theme(theme: Theme)` on `PywebviewApi`. `App` SHALL sync `appState.theme` to `document.documentElement.dataset.theme` ONLY when `"light"` or `"dark"` and MUST NOT clear `dataset.theme` when `""`. `toggleTheme()` SHALL update the DOM immediately and call `api.set_theme(next)`. Verified via `npm run typecheck`, `npm run build`, and `tests/test_ui_smoke.py`.

#### Scenario: Toggling theme updates DOM immediately and calls Python bridge
- **WHEN** the user clicks the theme toggle button while the effective theme is light
- **THEN** `document.documentElement.dataset.theme` becomes `"dark"` immediately and `api.set_theme("dark")` is invoked

#### Scenario: Unset theme preserves Android startup data-theme attribute
- **WHEN** `appState.theme` hydrates as `""` and `<html data-theme="dark">` was injected at startup on Android
- **THEN** `document.documentElement.dataset.theme` remains `"dark"`

### Requirement: Frontend download-recordings toggle and state hydration

The SolidJS frontend (`types.ts`, `bridge.ts`, `Icons.tsx`, `Sidebar.tsx`, `i18n/en.ts`, `i18n/es.ts`, rebuilt into `src/idat_sync/ui/index.html`) SHALL add `download_recordings: boolean` on `AppState` (default `true`), `set_download_recordings(enabled: boolean)` on `PywebviewApi`, and a localized top-bar toggle button disabled only while `is_syncing`. Verified via `npm run typecheck`, `npm run build`, and `tests/test_ui_smoke.py`.

#### Scenario: Hydrating download_recordings default and toggling via top-bar button
- **WHEN** `normalizeState` receives a partial state omitting `download_recordings`, or the user clicks the top-bar recordings toggle while `is_syncing` is `false`
- **THEN** `appState.download_recordings` defaults to `true` when omitted, and clicking the toggle calls `api.set_download_recordings(!appState.download_recordings)`

#### Scenario: Rendering localized responsive top-bar toggle and disabling only during sync
- **WHEN** the top bar renders on desktop vs narrow mobile (`max-sm`), and when `is_syncing` is `true` vs when only `refresh_course` or `download_item` is active
- **THEN** the button renders a video icon with localized `"Recordings"` (`en`) / `"Grabaciones"` (`es`) text on desktop and hides the label text on `max-sm` (keeping `active={appState.download_recordings}`, `aria-pressed`, and localized tooltip), and is disabled only while `appState.is_syncing` is `true`
