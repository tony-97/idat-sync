# Proposal

## Why

The frontend already installs and imports Tailwind CSS v4 (`@tailwindcss/vite`), but all styling still lives in 330 lines of custom CSS component classes in `frontend/src/styles/global.css`. Continuing to maintain parallel custom CSS classes defeats Tailwind's component-driven workflow and adds friction whenever UI components evolve.

## What Changes

- Replace custom CSS component classes in `frontend/src/styles/global.css` with Tailwind v4 `@theme inline` color tokens, `@theme` breakpoint (`xs: 30rem`, `desk: 60rem`) and animation (`indet`, `flash`) tokens, `@keyframes`, and minimal `@layer base` defaults.
- Rename semantic color tokens to readable names (`surface`, `surface-alt`, `ink`, `muted`, `border`, `accent`, `accent-soft`, `on-accent`, `ok`, `ok-soft`, `warn`, `warn-soft`, `info`, `info-soft`, `err`, `err-soft`) while preserving exact light/dark values via `:root`, `prefers-color-scheme: dark`, and `:root[data-theme="dark"]`.
- Extract 5 shared SolidJS UI primitives under `frontend/src/components/ui/`: `Button`, `Badge` / `StatusPill`, `ProgressBar`, `Checkbox`, and `FileExtBadge`, using plain typed variant maps with zero new runtime dependencies.
- Migrate `App.tsx` and all 8 feature components (`ActivityPanel`, `AuthOnboarding`, `CourseMain`, `FileProgressBar`, `LocaleToggle`, `Sidebar`, `SyncBar`, `Icons`) to compose the UI primitives and inline Tailwind utilities.
- Rebuild the single-file frontend bundle into `src/idat_sync/ui/index.html`.

## Non-Goals

- Visual redesign or changing light/dark colors, spacing, typography, or responsive layout behavior.
- Adding runtime class-merging dependencies (`clsx`, `tailwind-merge`, `cva`).
- Changing any frontend behavior, PyWebView bridge contracts, i18n keys/translations, or Python code.
- Adding new OpenSpec capability requirements (pure refactor; `skip_specs: true`).

## Capabilities

### New Capabilities

None (pure styling refactor; no new system behavior).

### Modified Capabilities

None (no spec-level behavior changes; `.openspec.yaml` sets `skip_specs: true`).

## Applicable Standards

From `agent-os/standards/index.yml`:
- `frontend/i18n-messages`: preserve all existing `t(...)` message keys and `LocaleToggle` behavior untouched.
- `global/layer-boundaries`: keep changes strictly within the UI presentation layer (`frontend/` and its compiled `src/idat_sync/ui/index.html` output).

## Impact

- **Affected files**: `frontend/src/styles/global.css`, new `frontend/src/components/ui/*`, `frontend/src/App.tsx`, `frontend/src/components/*.tsx`, and compiled `src/idat_sync/ui/index.html`.
- **Dependencies**: None added or removed (`solid-js` remains the sole runtime dependency).
- **Verification**: `npm run typecheck`, `npm run build` in `frontend/`, and visual parity check across light/dark themes and mobile/desktop (`<960px` / `>=960px`) viewports.
