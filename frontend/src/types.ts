export type Locale = "en" | "es";
export type Theme = "light" | "dark";

export type MessageCode =
  | "auth_mfa"
  | "auth_timeout"
  | "auth_sharepoint"
  | "auth_credentials"
  | "credentials_expired"
  | "credential_store_error"
  | "fs_write_error"
  | "fs_read_error"
  | "remote_http_error"
  | "remote_network_error"
  | "remote_service_error"
  | "unexpected_sync_error"
  | "loading_courses"
  | "loaded_courses"
  | "credentials_expired_status"
  | "fetching_course"
  | "downloading_file"
  | "starting_sync"
  | "sync_completed_with_errors"
  | "sync_done"
  | "sync_cancelled"
  | "open_file_error"
  | "files_failed"
  | "with_log_hint"
  | "sync_error";

export interface UiMessage {
  code: MessageCode;
  params?: Record<string, string | number>;
  cause?: UiMessage;
}

export type RowStatus =
  | "Idle"
  | "Queued"
  | "Fetching contents..."
  | "Fetching & Syncing"
  | "Syncing"
  | "Synced"
  | "New"
  | "Outdated"
  | "Downloading"
  | "Completed"
  | "Failed";

export interface FileNode {
  id: string;
  type: "file";
  name: string;
  rel_path: string;
  status: RowStatus;
  percent: number | null;
  downloaded: number;
  total: number | null;
  speed_bps: number | null;
  error: string;
  error_msg?: UiMessage | null;
}

export interface FolderNode {
  id: string;
  type: "folder";
  name: string;
  status: RowStatus;
  open: boolean;
  children: Array<FolderNode | FileNode>;
}

export interface CourseNode {
  id: number;
  name: string;
  term: string;
  in_progress: boolean;
  checked: boolean;
  status: RowStatus;
  progress: string;
  open: boolean;
  children: Array<FolderNode | FileNode>;
}

export interface ActivityItemBase {
  id: string;
  course_id: number;
  course_name: string;
  name: string;
  rel_path: string;
}

export interface ActivityDownloadingItem extends ActivityItemBase {
  downloaded: number;
  total: number | null;
  percent: number | null;
  speed_bps: number | null;
}

export interface ActivityQueuedItem extends ActivityItemBase {
  status: Extract<RowStatus, "New" | "Outdated">;
}

export interface ActivityFinishedItem extends ActivityItemBase {
  downloaded: number;
  total: number | null;
}

export interface ActivityFailedItem extends ActivityItemBase {
  error: string;
  error_msg?: UiMessage | null;
}

export interface ActivitySnapshot {
  total_pending: number;
  completed: number;
  skipped: number;
  failed_count: number;
  percent: number;
  downloading: ActivityDownloadingItem[];
  queued: ActivityQueuedItem[];
  finished: ActivityFinishedItem[];
  failed: ActivityFailedItem[];
}

export interface FileProgressPayload {
  id: string;
  course_id: number;
  downloaded: number;
  total: number | null;
  percent: number | null;
  speed_bps: number | null;
}

export interface AppState {
  view: "login" | "sync" | "";
  locale: Locale | "";
  theme: Theme | "";
  download_recordings: boolean;
  username: string;
  is_login: boolean;
  mfa_open: boolean;
  folder_path: string;
  status: string;
  status_msg: UiMessage | null;
  error: string;
  error_msg: UiMessage | null;
  auth_expired: boolean;
  courses_loaded: boolean;
  is_syncing: boolean;
  can_sync: boolean;
  has_active_tasks: boolean;
  scanning_local: boolean;
  refreshing_course_ids: number[];
  bulk_sync_course_ids: number[];
  can_download: boolean;
  courses: CourseNode[];
  activity: ActivitySnapshot;
}

export interface PywebviewApi {
  get_state(): Promise<Partial<AppState>> | Partial<AppState>;
  set_locale(locale: Locale): Promise<void> | void;
  set_theme(theme: Theme): Promise<void> | void;
  set_download_recordings(enabled: boolean): Promise<void> | void;
  login(username: string, password: string): Promise<void> | void;
  submit_mfa(code: string): Promise<void> | void;
  cancel_mfa(): Promise<void> | void;
  browse_folder(): Promise<string> | string;
  select_in_progress(): Promise<void> | void;
  clear_selection(): Promise<void> | void;
  toggle_course(courseId: number): Promise<void> | void;
  toggle_term(term: string): Promise<void> | void;
  sync(): Promise<void> | void;
  sync_course(courseId: number): Promise<void> | void;
  refresh_course(courseId: number): Promise<void> | void;
  download_item(fileId: string): Promise<void> | void;
  cancel_sync(): Promise<void> | void;
  retry_load(): Promise<void> | void;
  open_file(fileId: string): Promise<void> | void;
  logout(): Promise<void> | void;
}

declare global {
  interface WindowEventMap {
    "idat:state": CustomEvent<Partial<AppState>>;
    "idat:progress": CustomEvent<Record<string, FileProgressPayload>>;
  }

  interface Window {
    pywebview?: { api?: PywebviewApi };
    __INITIAL_STATE__?: Partial<AppState>;
  }
}
