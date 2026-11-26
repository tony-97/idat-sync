import { For, Show, createMemo, createSignal, type Component } from "solid-js";
import { appState, callApi } from "../bridge";
import {
  OTHER_TERM,
  collectFiles,
  courseColor,
  groupCoursesByTerm,
  toggleTheme,
} from "../format";
import { t, tCount, tRowStatus } from "../i18n";
import type { CourseNode, RowStatus } from "../types";
import { Icon } from "./Icons";
import { LocaleToggle } from "./LocaleToggle";

interface SidebarProps {
  activeCourseId: () => number | null;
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

function courseBadge(course: CourseNode): { cls: string; text: string; ok?: boolean } {
  const files = collectFiles(course.children);
  const failed = files.filter((f) => f.status === "Failed").length;
  const active = files.filter((f) => f.status === "Downloading").length;
  const pending = files.filter(
    (f) => f.status === "New" || f.status === "Outdated",
  ).length;
  if (ACTIVE_STATUSES.has(course.status) || active > 0) {
    return { cls: "bdg acc", text: course.progress || "…" };
  }
  if (course.status === "Failed" || failed > 0) {
    return { cls: "bdg err", text: String(failed || "!") };
  }
  if (pending > 0) {
    return { cls: "bdg warn", text: String(pending) };
  }
  if (course.status === "Completed" || course.status === "Synced") {
    return { cls: "bdg ok", text: "", ok: true };
  }
  return { cls: "bdg", text: "" };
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

  const activityBadgeClass = createMemo(() => {
    const act = appState.activity;
    if (act.failed.length > 0 && act.downloading.length === 0 && act.queued.length === 0) {
      return "bdg err";
    }
    return "bdg acc";
  });

  return (
    <>
      <div class="pathbar">
        <button
          type="button"
          class={`btn pbtn${props.desktopOpen() ? " d-on" : ""}${props.mobileOpen() ? " m-on" : ""}`}
          title={t("sidebar.toggleCourses")}
          onClick={props.onToggleSidebar}
        >
          <Icon name="sidebar" size={15} />
          <span>{t("sidebar.courses")}</span>
          <span class="bdg">
            {selectedCount()}/{appState.courses.length}
          </span>
        </button>

        <div class="pathfolder">
          <span class="pi">
            <Icon name="folder" size={20} />
          </span>
          <div class="pp">
            <small>{t("sidebar.localFolder")}</small>
            <b title={appState.folder_path}>{appState.folder_path}</b>
          </div>
          <button
            type="button"
            class="btn"
            disabled={appState.is_syncing}
            onClick={() => callApi("browse_folder")}
          >
            {t("sidebar.changeFolder")}
          </button>
        </div>

        <div class="pactions">
          <button
            type="button"
            class={`btn pbtn${props.activityOpen() ? " on" : ""}`}
            title={t("activity.toggle")}
            onClick={props.onToggleActivity}
          >
            <Icon name="activity" size={15} />
            <span>{t("activity.title")}</span>
            <Show when={activityBadgeCount() > 0}>
              <span class={activityBadgeClass()}>{activityBadgeCount()}</span>
            </Show>
          </button>
          <LocaleToggle />
          <button
            type="button"
            class="btn ico"
            title={t("theme.toggle")}
            onClick={toggleTheme}
          >
            <Icon name="moon" />
          </button>
          <button
            type="button"
            class="btn ico"
            title={t("sidebar.logout")}
            disabled={appState.is_syncing}
            onClick={() => callApi("logout")}
          >
            <Icon name="logout" />
          </button>
        </div>
      </div>

      <div
        class={`scrim${props.mobileOpen() ? " on" : ""}`}
        onClick={props.onCloseMobile}
      />

      <nav
        class={`courses${props.mobileOpen() ? " open" : ""}${props.desktopOpen() ? "" : " collapsed"}`}
      >
        <div class="cl">
          <div class="chd">
            <div class="chd-l">
              <b>{t("sidebar.coursesByTerm")}</b>
              <span class="bdg">
                {selectedCount()}/{appState.courses.length}
              </span>
              <button
                type="button"
                class="btn ico mo"
                title={t("common.close")}
                onClick={props.onCloseMobile}
              >
                <Icon name="x" size={14} />
              </button>
            </div>
            <div class="chd-r">
              <button
                type="button"
                class="lnk"
                disabled={appState.is_syncing}
                onClick={() => callApi("select_in_progress")}
              >
                {t("sidebar.activeTerm")}
              </button>
              <span class="sep">·</span>
              <button
                type="button"
                class="lnk"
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
              const triState = () => {
                const n = checkedInTerm();
                if (n === group.courses.length && n > 0) return "on";
                if (n > 0) return "mix";
                return "";
              };
              const collapsed = () => isTermCollapsed(group.term);
              const termLabel = () =>
                group.term === OTHER_TERM ? t("term.other") : group.term;

              return (
                <div class={`term${collapsed() ? "" : " open"}`}>
                  <div class="th">
                    <button
                      type="button"
                      class="cb"
                      title={t("sidebar.selectAllInTerm", { term: termLabel() })}
                      disabled={appState.is_syncing}
                      onClick={() => callApi("toggle_term", group.term)}
                    >
                      <i class={`bx ${triState()}`}>
                        <Show when={triState() === "on"}>
                          <Icon name="check" size={12} />
                        </Show>
                        <Show when={triState() === "mix"}>
                          <u />
                        </Show>
                      </i>
                    </button>
                    <button
                      type="button"
                      class="tbt"
                      onClick={() => toggleTermFold(group.term)}
                    >
                      <Icon name="chev" size={14} />
                      <b>{termLabel()}</b>
                      <small>
                        {tCount("sidebar.courseCount", group.courses.length)}
                      </small>
                    </button>
                  </div>

                  <Show when={!collapsed()}>
                    <For each={group.courses}>
                      {(course) => {
                        const badge = () => courseBadge(course);
                        return (
                          <div class="crow">
                            <button
                              type="button"
                              class="cb"
                              title={t("sidebar.selectCourse")}
                              disabled={appState.is_syncing}
                              onClick={() => callApi("toggle_course", course.id)}
                            >
                              <i class={`bx ${course.checked ? "on" : ""}`}>
                                <Show when={course.checked}>
                                  <Icon name="check" size={12} />
                                </Show>
                              </i>
                            </button>
                            <button
                              type="button"
                              class={`course${props.activeCourseId() === course.id ? " on" : ""}`}
                              title={course.name}
                              onClick={() => {
                                props.onSelectCourse(course.id);
                              }}
                            >
                              <span
                                class="dot"
                                style={{ background: courseColor(course.id) }}
                              />
                              <span class="cn">
                                <b>{course.name}</b>
                                <small>{tRowStatus(course.status)}</small>
                              </span>
                              <Show when={badge().ok || badge().text}>
                                <span class={badge().cls}>
                                  <Show when={badge().ok} fallback={badge().text}>
                                    <Icon name="check" size={12} />
                                  </Show>
                                </span>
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
