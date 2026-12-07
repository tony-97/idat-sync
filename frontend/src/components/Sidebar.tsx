import { For, Show, createMemo, createSignal, type Component } from "solid-js";
import { appState, callApi } from "../bridge";
import {
  OTHER_TERM,
  collectFiles,
  courseColor,
  groupCoursesByTerm,
} from "../format";
import { t, tCount, tRowStatus } from "../i18n";
import { toggleTheme } from "../theme";
import type { CourseNode, RowStatus } from "../types";
import { Icon } from "./Icons";
import { LocaleToggle } from "./LocaleToggle";
import { Badge, type Tone } from "./ui/Badge";
import { Button } from "./ui/Button";
import { Checkbox, type CheckState } from "./ui/Checkbox";
import { Scrim } from "./ui/Scrim";

interface SidebarProps {
  activeCourseId: () => number | null;
  isDesktop: () => boolean;
  desktopOpen: () => boolean;
  mobileOpen: () => boolean;
  activityOpen: () => boolean;
  onToggleSidebar: () => void;
  onCloseMobile: () => void;
  onToggleActivity: () => void;
  onSelectCourse: (id: number) => void;
}

const ACTIVE_STATUSES = new Set<RowStatus>([
  "Queued",
  "Fetching contents...",
  "Fetching & Syncing",
  "Syncing",
]);

function courseBadge(course: CourseNode): { tone: Tone; text: string; ok?: boolean } {
  const files = collectFiles(course.children);
  const failed = files.filter((f) => f.status === "Failed").length;
  const active = files.filter((f) => f.status === "Downloading").length;
  const pending = files.filter(
    (f) => f.status === "New" || f.status === "Outdated",
  ).length;
  if (ACTIVE_STATUSES.has(course.status) || active > 0) {
    return { tone: "accent", text: course.progress || "…" };
  }
  if (course.status === "Failed" || failed > 0) {
    return { tone: "err", text: String(failed || "!") };
  }
  if (pending > 0) {
    return { tone: "warn", text: String(pending) };
  }
  if (course.status === "Completed" || course.status === "Synced") {
    return { tone: "ok", text: "", ok: true };
  }
  return { tone: "muted", text: "" };
}

export const Sidebar: Component<SidebarProps> = (props) => {
  const [collapsedTerms, setCollapsedTerms] = createSignal<Record<string, boolean>>({});

  const termGroups = createMemo(() => groupCoursesByTerm(appState.courses));
  const newestTerm = createMemo(() => termGroups()[0]?.term ?? "");

  const isTermCollapsed = (term: string): boolean => {
    const manual = collapsedTerms()[term];
    if (manual !== undefined) return manual;
    return term !== newestTerm();
  };

  const toggleTermFold = (term: string) => {
    setCollapsedTerms((prev) => ({ ...prev, [term]: !isTermCollapsed(term) }));
  };

  const selectedCount = createMemo(
    () => appState.courses.filter((c) => c.checked).length,
  );

  const activityBadgeCount = createMemo(() => {
    const act = appState.activity;
    return act.downloading.length + act.queued.length + act.failed.length;
  });

  const activityBadgeTone = createMemo<Tone>(() => {
    const act = appState.activity;
    if (act.failed.length > 0 && act.downloading.length === 0 && act.queued.length === 0) {
      return "err";
    }
    return "accent";
  });

  return (
    <>
      <div class="flex-none flex items-center gap-2.5 px-3.5 py-2.5 border-b border-border bg-surface-alt max-sm:flex-wrap max-sm:gap-y-2 max-sm:gap-x-2.5 desk:col-span-full desk:row-start-1">
        <Button
          active={props.isDesktop() ? props.desktopOpen() : props.mobileOpen()}
          title={t("sidebar.toggleCourses")}
          onClick={props.onToggleSidebar}
        >
          <Icon name="sidebar" size={15} />
          <span>{t("sidebar.courses")}</span>
          <Badge>
            {selectedCount()}/{appState.courses.length}
          </Badge>
        </Button>

        <div class="flex-1 min-w-0 flex items-center gap-2.5 max-sm:order-3 max-sm:flex-[1_0_100%]">
          <span class="text-accent grid max-xs:hidden">
            <Icon name="folder" size={20} />
          </span>
          <div class="flex-1 min-w-0">
            <small class="block text-xs text-muted">{t("sidebar.localFolder")}</small>
            <b
              class="block truncate text-[13px] font-[650]"
              title={appState.folder_path}
            >
              {appState.folder_path}
            </b>
          </div>
          <Button
            disabled={appState.has_active_tasks}
            onClick={() => callApi("browse_folder")}
          >
            {t("sidebar.changeFolder")}
          </Button>
        </div>

        <div class="flex gap-1.5 flex-none max-sm:ml-auto">
          <Button
            active={props.activityOpen()}
            title={t("activity.toggle")}
            onClick={props.onToggleActivity}
          >
            <Icon name="activity" size={15} />
            <span>{t("activity.title")}</span>
            <Show when={activityBadgeCount() > 0}>
              <Badge tone={activityBadgeTone()}>{activityBadgeCount()}</Badge>
            </Show>
          </Button>
          <Button
            active={appState.download_recordings}
            aria-pressed={appState.download_recordings ? "true" : "false"}
            title={t("recordings.toggleTitle")}
            disabled={appState.is_syncing}
            onClick={() =>
              callApi("set_download_recordings", !appState.download_recordings)
            }
          >
            <Icon name="video" size={15} />
            <span class="max-sm:hidden">{t("recordings.toggle")}</span>
          </Button>
          <LocaleToggle />
          <Button
            size="icon"
            title={t("theme.toggle")}
            onClick={toggleTheme}
          >
            <Icon name="moon" />
          </Button>
          <Button
            size="icon"
            title={t("sidebar.logout")}
            disabled={appState.has_active_tasks}
            onClick={() => callApi("logout")}
          >
            <Icon name="logout" />
          </Button>
        </div>
      </div>

      <Scrim open={props.mobileOpen()} onClick={props.onCloseMobile} class="desk:hidden" />

      <nav
        class={`fixed inset-y-0 left-0 w-[min(85vw,300px)] bg-surface-alt border-r border-border shadow-[8px_0_30px_rgb(0_0_0/0.25)] transition-transform duration-250 z-20 flex flex-col min-h-0 pt-[env(safe-area-inset-top,0px)] pb-[env(safe-area-inset-bottom,0px)] desk:static desk:col-start-1 desk:row-start-2 desk:w-[280px] desk:translate-x-0 desk:shadow-none desk:z-auto desk:p-0 desk:overflow-hidden ${
          props.mobileOpen() ? "translate-x-0" : "-translate-x-[105%]"
        }${props.desktopOpen() ? "" : " desk:hidden"}`}
      >
        <div class="flex-1 overflow-y-auto min-h-0 px-3 pt-1.5 pb-3">
          <div class="flex flex-col gap-1 px-0.5 pt-1.5 pb-1 text-xs text-muted whitespace-nowrap">
            <div class="flex items-center gap-1.5 min-h-6">
              <b class="font-[650]">{t("sidebar.coursesByTerm")}</b>
              <Badge>
                {selectedCount()}/{appState.courses.length}
              </Badge>
              <Button
                size="icon"
                class="ml-auto desk:hidden"
                title={t("common.close")}
                onClick={props.onCloseMobile}
              >
                <Icon name="x" size={14} />
              </Button>
            </div>
            <div class="flex items-center gap-1.5 min-h-6">
              <button
                type="button"
                class="text-accent font-semibold text-xs cursor-pointer disabled:opacity-45 disabled:cursor-default"
                disabled={appState.is_syncing}
                onClick={() => callApi("select_in_progress")}
              >
                {t("sidebar.activeTerm")}
              </button>
              <span class="text-muted">·</span>
              <button
                type="button"
                class="text-accent font-semibold text-xs cursor-pointer disabled:opacity-45 disabled:cursor-default"
                disabled={selectedCount() === 0 || appState.is_syncing}
                onClick={() => callApi("clear_selection")}
              >
                {t("sidebar.clear")}
              </button>
            </div>
          </div>

          <For each={termGroups()}>
            {(group) => {
              const checkedInTerm = () =>
                group.courses.filter((c) => c.checked).length;
              const triState = (): CheckState => {
                const n = checkedInTerm();
                if (n === group.courses.length && n > 0) return "on";
                if (n > 0) return "mix";
                return "off";
              };
              const collapsed = () => isTermCollapsed(group.term);
              const termLabel = () =>
                group.term === OTHER_TERM ? t("term.other") : group.term;

              return (
                <div>
                  <div class="flex items-center mt-1.5">
                    <Checkbox
                      state={triState()}
                      title={t("sidebar.selectAllInTerm", { term: termLabel() })}
                      disabled={appState.is_syncing}
                      onClick={() => callApi("toggle_term", group.term)}
                    />
                    <button
                      type="button"
                      class="flex-1 min-w-0 flex items-center gap-2 py-2 px-1.5 rounded-lg hover:bg-border cursor-pointer text-left"
                      onClick={() => toggleTermFold(group.term)}
                    >
                      <span
                        class={`flex-none text-muted transition-transform duration-150 ${
                          collapsed() ? "" : "rotate-90"
                        }`}
                      >
                        <Icon name="chev" size={14} />
                      </span>
                      <b class="text-[12.5px] font-[650] whitespace-nowrap">{termLabel()}</b>
                      <small class="flex-1 whitespace-nowrap text-xs text-muted">
                        {tCount("sidebar.courseCount", group.courses.length)}
                      </small>
                    </button>
                  </div>

                  <Show when={!collapsed()}>
                    <For each={group.courses}>
                      {(course) => {
                        const badge = () => courseBadge(course);
                        return (
                          <div class="flex items-center mb-1.5">
                            <Checkbox
                              state={course.checked ? "on" : "off"}
                              title={t("sidebar.selectCourse")}
                              disabled={appState.is_syncing}
                              onClick={() => callApi("toggle_course", course.id)}
                            />
                            <button
                              type="button"
                              class={`relative flex-1 min-w-0 flex items-center gap-2.5 px-[11px] py-[9px] border rounded-[10px] cursor-pointer text-left ${
                                props.activeCourseId() === course.id
                                  ? "border-accent bg-accent-soft"
                                  : "border-border bg-surface"
                              }`}
                              title={course.name}
                              onClick={() => {
                                props.onSelectCourse(course.id);
                              }}
                            >
                              <span
                                class="w-2.5 h-2.5 rounded-full flex-none inline-block"
                                style={{ background: courseColor(course.id) }}
                              />
                              <span class="flex-1 min-w-0 flex flex-col">
                                <b class="truncate text-[13px] font-[650]">{course.name}</b>
                                <small class="text-xs text-muted">{tRowStatus(course.status)}</small>
                              </span>
                              <Show when={badge().ok || badge().text}>
                                <Badge tone={badge().tone}>
                                  <Show when={badge().ok} fallback={badge().text}>
                                    <Icon name="check" size={12} />
                                  </Show>
                                </Badge>
                              </Show>
                            </button>
                          </div>
                        );
                      }}
                    </For>
                  </Show>
                </div>
              );
            }}
          </For>
        </div>
      </nav>
    </>
  );
};
