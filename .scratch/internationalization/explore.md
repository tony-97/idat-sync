# Internationalization (i18n) Exploration Notes

**Status**: In progress (paused during `/opsx-explore`)
**Date**: 2026-11-25

## Codebase Context

- **Frontend**: SolidJS + TypeScript + Tailwind CSS (`frontend/src/`), bundled into a single `index.html` via `vite-plugin-singlefile` and served by `pywebview` (`idat_sync.ui/index.html`).
- **Backend**: Python 3.12 (`src/idat_sync/`), communicating with the frontend over the `pywebview` bridge (`frontend/src/bridge.ts`).
- **Two surfaces of user-facing strings**:
  1. **Closed status enums (`RowStatus` in `frontend/src/types.ts`)**:
     `"Idle" | "Queued" | "Fetching contents..." | "Fetching & Syncing" | "Syncing" | "Synced" | "New" | "Outdated" | "Downloading" | "Completed" | "Failed"`
  2. **Dynamic `status` and `error` strings**:
     Top-level `status` / `error` in `frontend/src/bridge.ts`, plus per-file `error` on `FileNode` and `ActivityFailedItem`.

## Confirmed Requirements

- **Target language**: Add Spanish (`es`) support (alongside existing English `en`).
- **Scope**: Translate both the SolidJS UI and backend status/error messages.

## Proposed Direction (Not Yet Finalized)

Keep all translation dictionaries in the SolidJS frontend (`en` and `es` statically imported so `vite-plugin-singlefile` bundles them cleanly):

```text
Python Backend                    Bridge                    SolidJS Frontend
--------------                    ------                    ----------------
RowStatus ("Downloading")  ------------------------------>  tStatus("Downloading") -> "Descargando"
status_code + params       ------------------------------>  t(code, params)        -> "Sincronizando..."
error_code  + params       -- (with raw error fallback) ->  t(code, params)        -> "Error de red..."
```

- **Why**:
  - Instant language switching in the UI without restarting Python or re-fetching state.
  - Single source of truth for translations (no duplicate `gettext` setup in Python).
  - `RowStatus` can be translated purely on the frontend without changing Python's status values.
  - Unexpected Python exceptions can fall back safely (e.g., `error_code: "UNKNOWN_ERROR"` + raw detail).
- **Frontend i18n options**: `@solid-primitives/i18n` or a lightweight typed dictionary + `createSignal`/`createContext` with zero extra dependencies.

## Open Questions to Resume With

1. **Language selection & persistence**: Auto-detect from system/webview locale, manual toggle in the UI, or both? If persisted, store in `localStorage` or Python app config (`platformdirs`)?
2. **Backend message inventory**: Audit all places in `src/idat_sync/` that emit user-facing `status` and `error` strings to define the exact `status_code` / `error_code` contract.
3. **Formatting & HTML metadata**: Whether dates/numbers/speeds (`frontend/src/format.ts`) and `<html lang="...">` should also adapt to the active locale.

## Next Step

Resume exploration with `/opsx-explore` referencing this file, or run `/opsx-propose` once the open questions are settled.
