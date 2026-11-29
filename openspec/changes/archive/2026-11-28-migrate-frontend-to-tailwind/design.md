# Design: Migrate Frontend to Component-Driven Tailwind v4

## Context

See [proposal.md](./proposal.md) for motivation. The frontend is a Vite + SolidJS + Tailwind CSS v4 single-file application compiled into `src/idat_sync/ui/index.html` (see [ADR-0008](../../../docs/adr/0008-vite-solidjs-single-file-ui.md)). Currently, `frontend/src/styles/global.css` imports Tailwind v4 on line 1 but defines 330 lines of custom CSS variables and semantic component classes (`.win`, `.btn`, `.bdg`, `.pill`, `.courses`, `.act`, `.syncbar`, etc.) consumed across `App.tsx` and 8 feature components.

Theme toggling is handled by `toggleTheme()` in `frontend/src/format.ts`, which toggles `document.documentElement.dataset.theme` between `"dark"` and `"light"` (falling back to OS `prefers-color-scheme: dark` when unset). Responsive layout behavior in `frontend/src/App.tsx` relies on `window.matchMedia("(min-width: 960px)")`.

## Goals / Non-Goals

**Goals**
- Express all component styling via Tailwind v4 utilities and reusable SolidJS UI primitives.
- Reduce `frontend/src/styles/global.css` to tokens (`:root` variables + `@theme` / `@theme inline`), `@keyframes`, and minimal `@layer base` defaults — zero custom component or utility classes.
- Preserve exact visual parity across light/dark themes and mobile/desktop (`<960px` / `>=960px`) viewports.

**Non-Goals**
- Visual redesign, layout changes, or altering light/dark color values.
- Adding runtime styling dependencies (`clsx`, `tailwind-merge`, `cva`).
- Modifying PyWebView bridge contracts, i18n keys, or Python modules.

## Decisions

### 1. Dynamic Light/Dark Color Tokens via `@theme inline`
Register readable semantic color tokens in `@theme inline` backed by `:root`, `@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) }`, and `:root[data-theme="dark"]` CSS variables:

| CSS Variable | Tailwind v4 `@theme inline` Token | Utility Example |
|---|---|---|
| `--bg` | `--color-bg` | `bg-bg` |
| `--surf` | `--color-surface` | `bg-surface` |
| `--surf2` | `--color-surface-alt` | `bg-surface-alt` |
| `--ink` | `--color-ink` | `text-ink`, `bg-ink` |
| `--mut` | `--color-muted` | `text-muted` |
| `--line` | `--color-border` | `border-border` |
| `--acc` / `--acc-s` / `--onacc` | `--color-accent` / `--color-accent-soft` / `--color-on-accent` | `bg-accent`, `text-on-accent` |
| `--ok` / `--ok-s` | `--color-ok` / `--color-ok-soft` | `text-ok`, `bg-ok-soft` |
| `--warn` / `--warn-s` | `--color-warn` / `--color-warn-soft` | `text-warn`, `bg-warn-soft` |
| `--new` / `--new-s` | `--color-info` / `--color-info-soft` | `text-info`, `bg-info-soft` |
| `--err` / `--err-s` | `--color-err` / `--color-err-soft` | `text-err`, `bg-err-soft` |

- **Why `@theme inline`**: Tailwind v4 inlines `var(--...)` directly into generated utilities, so `bg-surface` or `text-ink` automatically resolves against whichever light/dark `:root` block is active without sprinkling `dark:` prefixes across every component.
- **Alternative considered**: Replacing CSS variables with Tailwind's built-in palette (`zinc`/`blue`) + `@custom-variant dark`. Rejected because `@theme inline` preserves exact existing hex values and keeps component markup cleaner (no duplicated `dark:` class pairs).

### 2. Custom Breakpoint and Animation Tokens via `@theme`
Define in `@theme`:
- `--breakpoint-xs: 30rem;` (480px — replaces `@media (max-width: 480px)` with `max-xs:hidden`)
- `--breakpoint-desk: 60rem;` (960px — replaces `@media (min-width: 960px)` with `desk:...` and stays aligned with `App.tsx`'s `matchMedia("(min-width: 960px)")`)
- `--animate-indet: ind 1.1s infinite ease-in-out;`
- `--animate-flash: flash 1.6s;`
- Existing `@media (max-width: 639px)` maps directly to Tailwind's built-in `max-sm:`.

- **Alternative considered**: Snapping to standard `lg:` (1024px) or scattering arbitrary `min-[960px]:` classes. Rejected because `App.tsx` already hardcodes `960px` and a named `desk:` token is clearer and easier to maintain.

### 3. Five Shared SolidJS UI Primitives under `frontend/src/components/ui/`
Extract only patterns reused across multiple feature components:
- `Button.tsx`: `variant` (`"default" | "primary" | "danger"`), `size` (`"md" | "lg" | "icon"`), optional `active` state, full native button props passthrough.
- `Badge.tsx`: exports `Badge` (compact count/status badge) and `StatusPill` (file status pill) with `tone` (`"accent" | "ok" | "warn" | "info" | "err" | "muted"`).
- `ProgressBar.tsx`: determinate fill width (`percent`) and indeterminate mode (`indeterminate` using `animate-indet`).
- `Checkbox.tsx`: tri-state visual indicator (`"off" | "on" | "mix"`) used by `Sidebar` for term and course selection.
- `FileExtBadge.tsx`: 36x36 rounded file-extension chip accepting dynamic accent color via inline `style` (`color-mix(in srgb, ...)`), used in `CourseMain` and `ActivityPanel`.

Single-use layouts (`.pathbar`, `.syncbar`, `.courses`, `.act`, `.tree`, `.onb`, auth form inputs) stay inline as Tailwind utilities inside their owning feature component.

### 4. Zero New Runtime Dependencies
Use plain typed `Record<Variant, string>` lookup maps and `[...].filter(Boolean).join(" ")` (plus Solid's `classList` where helpful) inside UI primitives.
- **Alternative considered**: Adding `clsx`, `tailwind-merge`, or `cva`. Rejected as unnecessary overhead for an internal 9-component single-file app with closed primitive variants.

### 5. Strict `global.css` Floor
After migration, `frontend/src/styles/global.css` contains only:
1. `@import "tailwindcss";`
2. `:root` light/dark variable blocks
3. `@theme inline` (colors) and `@theme` (breakpoints, animations) + `@keyframes` (`ind`, `flash`)
4. `@layer base` (`html, body, #root` sizing/font, `button:focus-visible`, `prefers-reduced-motion`)

Dynamic/special cases live in TSX: safe-area insets use arbitrary Tailwind padding (`pt-[env(safe-area-inset-top,0px)]`, `pb-[env(safe-area-inset-bottom,0px)]`), spinner uses Tailwind's `animate-spin`, and `.ext` uses an inline `style` in `FileExtBadge`.

## Risks / Trade-offs

- **Tailwind v4 Preflight reset differences** → Tailwind v4 already runs via `@import "tailwindcss";` today, so Preflight is already active; removing legacy overrides (`button { ... }`, `input { ... }`) requires ensuring `Button` and form inputs explicitly declare height, border, padding, and font styles.
- **Responsive drawer/docked panel state (`<960px` vs `>=960px`)** → `Sidebar` and `ActivityPanel` have distinct mobile overlay vs. desktop grid states (`m-on` / `d-on`, `open` / `collapsed`). Map each media-query override carefully to `desk:` variants and verify both viewports visually.
- **Single-file bundle drift** → Always run `npm run build` in `frontend/` so `src/idat_sync/ui/index.html` stays in sync with `frontend/src/`.

## Migration Plan

1. Add `@theme inline` color tokens, `@theme` breakpoints/animations, and `@layer base` to `frontend/src/styles/global.css` while temporarily retaining legacy classes so the app remains buildable after every task.
2. Create the 5 UI primitives in `frontend/src/components/ui/`.
3. Migrate `App.tsx` and the 8 feature components incrementally to use the UI primitives and Tailwind utilities.
4. Delete all legacy component classes from `frontend/src/styles/global.css`, rebuild `src/idat_sync/ui/index.html`, and verify with `npm run typecheck`, `npm run build`, and existing Python tests.
