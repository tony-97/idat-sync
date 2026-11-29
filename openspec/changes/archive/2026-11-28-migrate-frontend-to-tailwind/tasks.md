# Tasks

## 1. Tailwind v4 Tokens & Shared UI Primitives

- [x] 1.1 Add `@theme inline` semantic color tokens (`surface`, `surface-alt`, `ink`, `muted`, `border`, `accent`, `accent-soft`, `on-accent`, `ok`, `ok-soft`, `warn`, `warn-soft`, `info`, `info-soft`, `err`, `err-soft`), `@theme` breakpoints (`xs: 30rem`, `desk: 60rem`) and animations (`indet`, `flash`), and `@layer base` rules to `frontend/src/styles/global.css`; verify `npm --prefix frontend run build` succeeds.
- [x] 1.2 Create shared UI primitives under `frontend/src/components/ui/` (`Button.tsx`, `Badge.tsx` with `Badge` & `StatusPill`, `ProgressBar.tsx`, `Checkbox.tsx`, `FileExtBadge.tsx`) using plain typed variant maps and zero new runtime dependencies; verify `npm --prefix frontend run typecheck` passes.

## 2. Migrate Feature Components to Tailwind Utilities & UI Primitives

- [x] 2.1 Migrate `frontend/src/App.tsx`, `frontend/src/components/LocaleToggle.tsx`, and `frontend/src/components/FileProgressBar.tsx` to Tailwind utilities and UI primitives (including safe-area padding and `desk:` 3-column grid layout); verify `npm --prefix frontend run typecheck` passes.
- [x] 2.2 Migrate `frontend/src/components/AuthOnboarding.tsx` and `frontend/src/components/SyncBar.tsx` to `Button`, `ProgressBar`, and Tailwind utilities (including form inputs, OTP input, alerts, and running/error bar states); verify `npm --prefix frontend run typecheck` passes.
- [x] 2.3 Migrate `frontend/src/components/Sidebar.tsx` to `Button`, `Badge`, `Checkbox`, and Tailwind utilities (including mobile drawer vs. `desk:` docked sidebar, `max-sm:` / `max-xs:` pathbar responsiveness, and term collapse rotation); verify `npm --prefix frontend run typecheck` passes.
- [x] 2.4 Migrate `frontend/src/components/CourseMain.tsx` and `frontend/src/components/ActivityPanel.tsx` to `Button`, `StatusPill`, `ProgressBar`, `FileExtBadge`, and Tailwind utilities (including filter chips, folder tree, `animate-flash` highlight, `animate-spin` indicator, scrim, and mobile bottom sheet vs. `desk:` docked activity panel); verify `npm --prefix frontend run typecheck` passes.

## 3. Clean Up Legacy CSS & Rebuild Bundle

- [x] 3.1 Remove all legacy custom component and utility classes from `frontend/src/styles/global.css` so only `@import "tailwindcss";`, `:root` light/dark variables, `@theme` / `@theme inline`, `@keyframes`, and `@layer base` remain; verify no legacy class names remain in `frontend/src/` and `npm --prefix frontend run build` updates `src/idat_sync/ui/index.html`.

## 4. Final Verification

- [x] 4.1 Run `npm --prefix frontend run typecheck`, `npm --prefix frontend run build`, and the full Python test suite (`pytest`) and verify all checks pass with zero regressions and visual parity across light/dark and mobile/desktop (`<960px` / `>=960px`) viewports.

## Workflow follow-up

- Commit the changes and run `/code-review` on the committed diff.
- Archive the change with `/openspec-archive-change` once review and tests pass.
