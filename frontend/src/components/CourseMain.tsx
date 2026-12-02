import { For, Show, createMemo, type Component, type JSX } from "solid-js";
import { appState, callApi } from "../bridge";
import {
  collectFiles,
  compactFolder,
  courseColor,
  extColor,
} from "../format";
import {
  fileBadge,
  t,
  tCount,
  tMessage,
  tRowStatus,
  tRowSubtitle,
} from "../i18n";
import type { CourseNode, FileNode, FolderNode, RowStatus } from "../types";
import { FileProgressBar } from "./FileProgressBar";
import { Icon, Spinner } from "./Icons";
import { Badge, StatusPill, type Tone } from "./ui/Badge";
import { Button } from "./ui/Button";
import { FileExtBadge } from "./ui/FileExtBadge";

export type FileFilter = "all" | "need" | "sync" | "done" | "failed";

interface CourseMainProps {
  course: () => CourseNode | null;
  filter: () => FileFilter;
  onFilterChange: (f: FileFilter) => void;
  closedFolders: () => Record<string, boolean>;
  onToggleFolder: (id: string) => void;
  flashFileId: () => string | null;
}

function matchesFilter(file: FileNode, filter: FileFilter): boolean {
  switch (filter) {
    case "need":
      return file.status === "New" || file.status === "Outdated";
    case "sync":
      return file.status === "Downloading";
    case "done":
      return file.status === "Completed" || file.status === "Synced";
    case "failed":
      return file.status === "Failed";
    default:
      return true;
  }
}

interface StatusStyle {
  tone: Tone;
  spin?: boolean;
  ok?: boolean;
}

const STATUS_STYLE: Partial<Record<RowStatus, StatusStyle>> = {
  Synced: { tone: "ok", ok: true },
  Completed: { tone: "ok", ok: true },
  Outdated: { tone: "warn" },
  New: { tone: "info" },
  Downloading: { tone: "accent", spin: true },
  Failed: { tone: "err" },
};

function getStatusMeta(status: RowStatus) {
  const base = STATUS_STYLE[status];
  return {
    label: tRowStatus(status),
    tone: base?.tone ?? ("muted" as Tone),
    subtitle: tRowSubtitle(status),
    spin: base?.spin,
    ok: base?.ok,
  };
}

const FileRow: Component<{ file: FileNode; flash: boolean; courseBlocked: boolean }> = (props) => {
  const isDownloading = () => props.file.status === "Downloading";
  const canOpen = () =>
    props.file.status === "Synced" || props.file.status === "Completed";
  const meta = () => getStatusMeta(props.file.status);

  return (
    <div
      class={`flex items-center gap-3 py-2 pr-2 pl-6 rounded-lg hover:bg-surface-alt${
        props.flash ? " animate-flash" : ""
      }${canOpen() ? " cursor-pointer" : ""}`}
      data-file-id={props.file.id}
      role={canOpen() ? "button" : undefined}
      tabIndex={canOpen() ? 0 : undefined}
      onClick={() => {
        if (canOpen()) callApi("open_file", props.file.id);
      }}
      onKeyDown={(e) => {
        if (canOpen() && (e.key === "Enter" || e.key === " ")) {
          e.preventDefault();
          callApi("open_file", props.file.id);
        }
      }}
    >
      <FileExtBadge
        label={fileBadge(props.file.name)}
        color={extColor(props.file.name)}
      />
      <div class="flex-1 min-w-0 flex flex-col gap-px">
        <b class="font-semibold text-[13px] truncate" title={props.file.name}>
          {props.file.name}
        </b>
        <small class="text-xs text-muted">{meta().subtitle}</small>
        <Show when={props.file.status === "Failed" && (props.file.error_msg || props.file.error)}>
          <span class="text-err text-[11.5px]">
            {tMessage(props.file.error_msg, props.file.error)}
          </span>
        </Show>
        <Show when={isDownloading()}>
          <FileProgressBar
            id={props.file.id}
            percent={props.file.percent}
            downloaded={props.file.downloaded}
            total={props.file.total}
            speedBps={props.file.speed_bps}
          />
        </Show>
      </div>
      <Show
        when={
          props.file.status === "New" ||
          props.file.status === "Outdated" ||
          props.file.status === "Failed"
        }
      >
        <Button
          disabled={!appState.can_download || props.courseBlocked}
          onClick={(e) => {
            e.stopPropagation();
            callApi("download_item", props.file.id);
          }}
        >
          <Icon name="dl" size={13} />
          {t("course.downloadItem")}
        </Button>
      </Show>
      <StatusPill tone={meta().tone}>
        <Show when={meta().spin}>
          <Spinner class="w-[11px] h-[11px]" />
        </Show>
        <Show when={meta().ok}>
          <Icon name="check" size={12} />
        </Show>
        {meta().label}
      </StatusPill>
    </div>
  );
};

const FolderBranch: Component<{
  folder: FolderNode;
  filter: () => FileFilter;
  closedFolders: () => Record<string, boolean>;
  onToggleFolder: (id: string) => void;
  flashFileId: () => string | null;
  courseBlocked: () => boolean;
}> = (props) => {
  const compacted = createMemo(() => compactFolder(props.folder));
  const allFiles = createMemo(() => collectFiles(compacted().node.children));
  const visibleFiles = createMemo(() =>
    allFiles().filter((f) => matchesFilter(f, props.filter())),
  );
  const isOpen = () => !props.closedFolders()[compacted().id];
  const activeCount = () =>
    allFiles().filter((f) => f.status === "Downloading").length;
  const needCount = () =>
    allFiles().filter((f) => f.status === "New" || f.status === "Outdated").length;
  const failedCount = () =>
    allFiles().filter((f) => f.status === "Failed").length;

  return (
    <Show when={visibleFiles().length > 0}>
      <div class="mb-1">
        <button
          type="button"
          class="w-full flex items-center gap-2 p-2 rounded-lg hover:bg-surface-alt cursor-pointer text-left"
          onClick={() => props.onToggleFolder(compacted().id)}
        >
          <span
            class={`flex-none text-muted transition-transform duration-150 ${
              isOpen() ? "rotate-90" : ""
            }`}
          >
            <Icon name="chev" size={14} />
          </span>
          <span class="flex-none text-accent">
            <Icon name="folder" size={16} />
          </span>
          <b class="min-w-0 truncate text-[13px] font-[650]" title={compacted().label}>
            {compacted().label}
          </b>
          <span class="text-muted text-xs flex-1 whitespace-nowrap">
            {tCount("course.fileCount", allFiles().length)}
          </span>
          <Show when={activeCount() > 0}>
            <Badge tone="accent">↓ {activeCount()}</Badge>
          </Show>
          <Show when={activeCount() === 0 && failedCount() > 0}>
            <Badge tone="err">{t("course.statFailed", { count: failedCount() })}</Badge>
          </Show>
          <Show when={activeCount() === 0 && failedCount() === 0 && needCount() > 0}>
            <Badge tone="warn">{t("course.toUpdate", { count: needCount() })}</Badge>
          </Show>
        </button>

        <Show when={isOpen()}>
          <div class="pl-3.5">
            <For each={compacted().node.children}>
              {(child) =>
                child.type === "folder" ? (
                  <FolderBranch
                    folder={child}
                    filter={props.filter}
                    closedFolders={props.closedFolders}
                    onToggleFolder={props.onToggleFolder}
                    flashFileId={props.flashFileId}
                    courseBlocked={props.courseBlocked}
                  />
                ) : (
                  <Show when={matchesFilter(child, props.filter())}>
                    <FileRow
                      file={child}
                      flash={props.flashFileId() === child.id}
                      courseBlocked={props.courseBlocked()}
                    />
                  </Show>
                )
              }
            </For>
          </div>
        </Show>
      </div>
    </Show>
  );
};

const FilterChip: Component<{
  active: boolean;
  count: number;
  onClick: () => void;
  children: JSX.Element;
}> = (props) => (
  <button
    type="button"
    class={`flex-none inline-flex items-center gap-1.5 h-[30px] px-3 rounded-full border text-[12.5px] font-semibold cursor-pointer ${
      props.active
        ? "bg-ink text-surface border-ink"
        : "border-border text-muted"
    }`}
    onClick={props.onClick}
  >
    {props.children}{" "}
    <em
      class={`not-italic text-[11px] rounded-full px-1.5 py-px ${
        props.active ? "bg-transparent text-inherit" : "bg-surface-alt text-ink"
      }`}
    >
      {props.count}
    </em>
  </button>
);

export const CourseMain: Component<CourseMainProps> = (props) => {
  const allFiles = createMemo(() =>
    props.course() ? collectFiles(props.course()!.children) : [],
  );
  const syncedCount = () =>
    allFiles().filter((f) => f.status === "Synced" || f.status === "Completed").length;
  const outdatedCount = () =>
    allFiles().filter((f) => f.status === "Outdated").length;
  const newCount = () => allFiles().filter((f) => f.status === "New").length;
  const syncCount = () =>
    allFiles().filter((f) => f.status === "Downloading").length;
  const failedCount = () =>
    allFiles().filter((f) => f.status === "Failed").length;
  const visibleCount = () =>
    allFiles().filter((f) => matchesFilter(f, props.filter())).length;

  return (
    <main class="flex-1 min-h-0 overflow-hidden flex flex-col desk:col-start-2 desk:row-start-2">
      <Show
        when={props.course()}
        fallback={
          <div class="py-10 px-4 text-center text-muted">
            {appState.courses_loaded
              ? t("course.noCourses")
              : t("course.loadingCourses")}
          </div>
        }
      >
        {(course) => (
          <>
            <div class="flex-none flex flex-wrap items-center gap-y-2.5 gap-x-3.5 px-3.5 pt-3 pb-1.5 desk:px-5 desk:pt-4 desk:pb-1.5">
              <div class="flex gap-2.5 items-center flex-[1_1_220px] min-w-0">
                <span
                  class="w-3.5 h-3.5 rounded-full flex-none inline-block"
                  style={{ background: courseColor(course().id) }}
                />
                <div class="min-w-0">
                  <h1 class="text-[17px] leading-[1.25]">
                    {course().name}
                  </h1>
                  <p class="mt-0.5 mb-0 text-xs text-muted flex gap-[5px] items-center truncate">
                    <Icon name="folder" size={13} />
                    {appState.folder_path}/{course().name}
                  </p>
                </div>
              </div>
              <div class="flex items-center gap-2">
                <Button
                  disabled={
                    !appState.folder_path.trim() ||
                    appState.scanning_local ||
                    appState.refreshing_course_ids.includes(course().id) ||
                    appState.bulk_sync_course_ids.includes(course().id)
                  }
                  onClick={() => callApi("refresh_course", course().id)}
                >
                  <Show when={appState.refreshing_course_ids.includes(course().id)}>
                    <Spinner class="w-[12px] h-[12px]" />
                  </Show>
                  {t("course.refreshCourse")}
                </Button>
                <Button
                  variant="primary"
                  disabled={!appState.can_sync}
                  onClick={() => callApi("sync_course", course().id)}
                >
                  <Icon name="dl" size={14} />
                  {appState.is_syncing ? t("sync.syncing") : t("course.syncCourse")}
                </Button>
              </div>
              <div class="flex flex-wrap gap-y-1 gap-x-3 text-xs text-muted w-full order-3">
                <span class="inline-flex items-center gap-[5px]">
                  <i class="w-[7px] h-[7px] rounded-full bg-ok" />
                  {t("course.statUpToDate", { count: syncedCount() })}
                </span>
                <span class="inline-flex items-center gap-[5px]">
                  <i class="w-[7px] h-[7px] rounded-full bg-warn" />
                  {tCount("course.statOutdated", outdatedCount())}
                </span>
                <span class="inline-flex items-center gap-[5px]">
                  <i class="w-[7px] h-[7px] rounded-full bg-info" />
                  {tCount("course.statNew", newCount())}
                </span>
                <Show when={failedCount() > 0}>
                  <span class="inline-flex items-center gap-[5px]">
                    <i class="w-[7px] h-[7px] rounded-full bg-err" />
                    {t("course.statFailed", { count: failedCount() })}
                  </span>
                </Show>
                <span class="inline-flex items-center gap-[5px]">
                  {tCount("course.statDiscovered", allFiles().length)}
                </span>
              </div>
            </div>

            <div class="flex-none flex gap-1.5 overflow-x-auto px-3.5 pt-1.5 pb-2.5 [scrollbar-width:none] desk:px-5 desk:pt-2 desk:pb-3">
              <FilterChip
                active={props.filter() === "all"}
                count={allFiles().length}
                onClick={() => props.onFilterChange("all")}
              >
                {t("course.filterAll")}
              </FilterChip>
              <FilterChip
                active={props.filter() === "need"}
                count={newCount() + outdatedCount()}
                onClick={() => props.onFilterChange("need")}
              >
                {t("course.filterNeed")}
              </FilterChip>
              <FilterChip
                active={props.filter() === "sync"}
                count={syncCount()}
                onClick={() => props.onFilterChange("sync")}
              >
                <Show when={syncCount() > 0}>
                  <span class="w-[7px] h-[7px] rounded-full bg-accent animate-[pulse-live_1.2s_infinite]" />
                </Show>
                {t("course.filterSync")}
              </FilterChip>
              <FilterChip
                active={props.filter() === "done"}
                count={syncedCount()}
                onClick={() => props.onFilterChange("done")}
              >
                {t("course.filterDone")}
              </FilterChip>
              <Show when={failedCount() > 0}>
                <FilterChip
                  active={props.filter() === "failed"}
                  count={failedCount()}
                  onClick={() => props.onFilterChange("failed")}
                >
                  {t("course.filterFailed")}
                </FilterChip>
              </Show>
            </div>

            <div class="flex-1 min-h-0 overflow-y-auto px-2 pb-4 desk:px-3.5">
              <Show
                when={visibleCount() > 0}
                fallback={
                  <div class="py-10 px-4 text-center text-muted">
                    {allFiles().length === 0
                      ? t("course.emptyNoFiles")
                      : props.filter() === "sync"
                        ? t("course.emptyDownloading")
                        : t("course.emptyFilter")}
                  </div>
                }
              >
                <For each={course().children}>
                  {(child) => {
                    const isCourseBlocked = () =>
                      appState.refreshing_course_ids.includes(course().id) ||
                      appState.bulk_sync_course_ids.includes(course().id);
                    return child.type === "folder" ? (
                      <FolderBranch
                        folder={child}
                        filter={props.filter}
                        closedFolders={props.closedFolders}
                        onToggleFolder={props.onToggleFolder}
                        flashFileId={props.flashFileId}
                        courseBlocked={isCourseBlocked}
                      />
                    ) : (
                      <Show when={matchesFilter(child, props.filter())}>
                        <FileRow
                          file={child}
                          flash={props.flashFileId() === child.id}
                          courseBlocked={isCourseBlocked()}
                        />
                      </Show>
                    );
                  }}
                </For>
              </Show>
            </div>
          </>
        )}
      </Show>
    </main>
  );
};
