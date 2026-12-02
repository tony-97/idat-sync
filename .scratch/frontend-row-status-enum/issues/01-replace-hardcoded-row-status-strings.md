# Replace hardcoded `RowStatus` string literals in frontend components

Status: needs-triage

## Context

Several frontend components branch directly on `RowStatus` display string literals (`"Fetching contents..."`, `"Fetching & Syncing"`, `"New"`, `"Outdated"`, `"Downloading"`, `"Completed"`, `"Synced"`, `"Failed"`):

- `frontend/src/components/ActivityPanel.tsx` (`isDiscovering`)
- `frontend/src/components/SyncBar.tsx` (`isDiscovering`)
- `frontend/src/components/Sidebar.tsx` (`ACTIVE_STATUSES`, `courseBadge`)
- `frontend/src/components/CourseMain.tsx` (`matchesFilter`, `STATUS_STYLE`, `FileRow`, filter counts)

## Options to review later

1. Introduce a shared `RowStatus` enum / `as const` object in `frontend/src/types.ts` (and helper predicates like `isCourseDiscovering(course)`).
2. Alternatively, emit an explicit `is_discovering: boolean` flag from `SyncFrame.to_dict()` (next to `is_syncing` and `scanning_local`) so `SyncBar` and `ActivityPanel` do not reconstruct discovery state from course statuses.
