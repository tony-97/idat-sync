import { createSignal, createStore, reconcile } from "solid-js";
import type {
  ActivitySnapshot,
  AppState,
  FileProgressPayload,
  PywebviewApi,
} from "./types";

const EMPTY_ACTIVITY: ActivitySnapshot = {
  total_pending: 0,
  completed: 0,
  skipped: 0,
  failed_count: 0,
  percent: 0,
  downloading: [],
  queued: [],
  finished: [],
  failed: [],
};

const INITIAL_STATE: AppState = {
  view: "",
  locale: "",
  theme: "",
  download_recordings: true,
  username: "",
  is_login: false,
  mfa_open: false,
  folder_path: "",
  status: "",
  status_msg: null,
  error: "",
  error_msg: null,
  auth_expired: false,
  courses_loaded: false,
  is_syncing: false,
  can_sync: false,
  has_active_tasks: false,
  scanning_local: false,
  refreshing_course_ids: [],
  bulk_sync_course_ids: [],
  can_download: false,
  courses: [],
  activity: EMPTY_ACTIVITY,
};

const [appState, setAppState] = createStore<AppState>(
  normalizeState(
    typeof window !== "undefined" ? window.__INITIAL_STATE__ : undefined,
  ),
);
const [progressById, setProgressById] = createStore<
  Record<string, FileProgressPayload>
>({});
const [isReady, setIsReady] = createSignal(false);

let initialized = false;
let hasPushedState = false;

function normalizeState(raw: Partial<AppState> | null | undefined): AppState {
  if (!raw) return INITIAL_STATE;
  return {
    ...INITIAL_STATE,
    ...raw,
    download_recordings: raw.download_recordings ?? true,
    refreshing_course_ids: Array.isArray(raw.refreshing_course_ids)
      ? raw.refreshing_course_ids
      : [],
    bulk_sync_course_ids: Array.isArray(raw.bulk_sync_course_ids)
      ? raw.bulk_sync_course_ids
      : [],
    courses: Array.isArray(raw.courses) ? raw.courses : [],
    activity: raw.activity ?? EMPTY_ACTIVITY,
  };
}

function applyPythonState(raw: Partial<AppState>): void {
  const next = normalizeState(raw);
  setAppState(reconcile(next));
  if (!next.has_active_tasks) {
    setProgressById(reconcile({}));
    return;
  }
  const activeIds = new Set(next.activity.downloading.map((item) => item.id));
  setProgressById((s) => {
    for (const key of Object.keys(s)) {
      if (!activeIds.has(key)) {
        delete s[key];
      }
    }
  });
}

function applyFileProgressBatch(
  batch: Record<string, FileProgressPayload> | null | undefined,
): void {
  if (!batch) return;
  setProgressById((s) => {
    for (const [id, payload] of Object.entries(batch)) {
      if (id && payload && payload.id) {
        s[id] = payload;
      }
    }
  });
}

export const api: PywebviewApi = new Proxy({} as PywebviewApi, {
  get(_target, prop) {
    if (typeof prop !== "string") return undefined;
    return (...args: unknown[]) => {
      const fn = window.pywebview?.api?.[prop as keyof PywebviewApi] as
        | ((...a: unknown[]) => unknown)
        | undefined;
      if (typeof fn !== "function") {
        console.warn(`[bridge] pywebview.api.${prop} called before ready`);
        return Promise.resolve(undefined);
      }
      return Promise.resolve()
        .then(() => fn(...args))
        .catch((err) => {
          console.error(`[bridge] pywebview.api.${prop} failed:`, err);
          return undefined;
        });
    };
  },
});

async function hydrateFromPython(): Promise<void> {
  const raw = await api.get_state();
  if (!raw || hasPushedState) return;
  applyPythonState(raw);
}

export function seedInitialState(raw?: Partial<AppState> | null): void {
  setAppState(reconcile(normalizeState(raw)));
}

export function initBridge(): void {
  if (initialized) return;
  initialized = true;
  window.addEventListener("idat:state", (e) => {
    hasPushedState = true;
    applyPythonState(e.detail);
  });
  window.addEventListener("idat:progress", (e) => {
    applyFileProgressBatch(e.detail);
  });
  const onReady = () => {
    setIsReady(true);
    void hydrateFromPython();
  };
  if (typeof window.pywebview?.api?.get_state === "function") {
    onReady();
  } else {
    window.addEventListener("pywebviewready", onReady, { once: true });
  }
}

export { appState, isReady, progressById };
