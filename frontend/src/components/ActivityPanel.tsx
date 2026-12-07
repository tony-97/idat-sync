import type { JSX } from "@solidjs/web";
import { For, Show, type Component } from "solid-js";
import { appState, callApi, progressById } from "../bridge";
import {
  courseColor,
  extColor,
  formatSpeed,
} from "../format";
import { fileBadge, t, tCount, tMessage } from "../i18n";
import { FileProgressBar } from "./FileProgressBar";
import { Icon } from "./Icons";
import { Button } from "./ui/Button";
import { FileExtBadge } from "./ui/FileExtBadge";
import { ProgressBar } from "./ui/ProgressBar";
import { Scrim } from "./ui/Scrim";

interface ActivityPanelProps {
  open: () => boolean;
  onClose: () => void;
  onJumpToFile: (courseId: number, fileId: string) => void;
}

const ActivityCard: Component<{
  name: string;
  courseName: string;
  badgeColor: string;
  onClick: () => void;
  children: JSX.Element;
}> = (props) => (
  <button
    type="button"
    class="w-full flex gap-2.5 items-center p-2 border border-border rounded-[10px] mb-1.5 bg-surface hover:bg-surface-alt cursor-pointer text-left"
    onClick={props.onClick}
  >
    <FileExtBadge label={fileBadge(props.name)} color={props.badgeColor} />
    <div class="flex-1 min-w-0 flex flex-col gap-px">
      <b class="font-semibold text-[13px] truncate" title={props.name}>
        {props.name}
      </b>
      <small class="text-xs text-muted">{props.courseName}</small>
      {props.children}
    </div>
  </button>
);

export const ActivityPanel: Component<ActivityPanelProps> = (props) => {
  const act = () => appState.activity;
  // shortcut: checks RowStatus string literals (same pattern as SyncBar/Sidebar/CourseMain), replace with shared enum or is_discovering flag when refactoring RowStatus
  const isDiscovering = () =>
    appState.is_syncing &&
    appState.courses.some(
      (c) =>
        appState.bulk_sync_course_ids.includes(c.id) &&
        (c.status === "Fetching contents..." || c.status === "Fetching & Syncing"),
    );

  const totalSpeed = () => {
    let sum = 0;
    for (const item of act().downloading) {
      const live = progressById[item.id];
      const sp = live ? live.speed_bps : item.speed_bps;
      if (sp && sp > 0) sum += sp;
    }
    return sum;
  };

  return (
    <>
      <Scrim open={props.open()} onClick={props.onClose} class="desk:hidden" />
      <aside
        class={`flex flex-col min-h-0 overflow-hidden bg-surface fixed inset-x-0 bottom-0 max-h-[78dvh] rounded-t-2xl shadow-[0_-8px_30px_rgb(0_0_0/0.25)] transition-transform duration-250 z-20 pb-[env(safe-area-inset-bottom,0px)] desk:static desk:col-start-3 desk:row-start-2 desk:w-[330px] desk:translate-y-0 desk:max-h-none desk:rounded-none desk:shadow-none desk:p-0 desk:border-l desk:border-border ${
          props.open()
            ? "translate-y-0 desk:flex"
            : "translate-y-[105%] desk:hidden"
        }`}
      >
        <div class="flex-none px-3.5 pt-3.5 pb-3 border-b border-border">
          <div class="flex justify-between items-center">
            <h2 class="text-base">{t("activity.title")}</h2>
            <div class="flex gap-1.5">
              <Show when={appState.is_syncing}>
                <Button
                  variant="danger"
                  onClick={() => callApi("cancel_sync")}
                >
                  {t("sync.cancel")}
                </Button>
              </Show>
              <Button
                size="icon"
                title={t("common.close")}
                onClick={props.onClose}
              >
                <Icon name="x" size={14} />
              </Button>
            </div>
          </div>

          <Show
            when={act().total_pending > 0}
            fallback={
              <div class="flex items-baseline gap-2 mt-2.5 mb-1.5">
                <small class="text-xs text-muted">
                  {appState.is_syncing
                    ? t("activity.scanning")
                    : t("activity.idle")}
                </small>
              </div>
            }
          >
            <div class="flex items-baseline gap-2 mt-2.5 mb-1.5">
              <b class="text-[26px] font-[650] tabular-nums">
                {isDiscovering()
                  ? `${act().completed}/${act().total_pending}+`
                  : `${act().percent}%`}
              </b>
              <small class="text-xs text-muted">
                {isDiscovering()
                  ? t("activity.scanning")
                  : tCount("activity.progressFiles", act().total_pending, {
                      completed: act().completed,
                      total: act().total_pending,
                    })}
                {appState.is_syncing && totalSpeed() > 0
                  ? ` · ${formatSpeed(totalSpeed())}`
                  : ""}
              </small>
            </div>
            <ProgressBar percent={act().percent} indeterminate={isDiscovering()} />
          </Show>
        </div>

        <div class="flex-1 min-h-0 overflow-y-auto px-3.5 pt-1 pb-3">
          <div class="mt-3">
            <h3 class="mb-1.5 text-xs text-muted flex justify-between font-semibold">
              {t("activity.downloadingNow")}<span>{act().downloading.length}</span>
            </h3>
            <Show
              when={act().downloading.length > 0}
              fallback={<small class="text-xs text-muted">{t("activity.nothingDownloading")}</small>}
            >
              <For each={act().downloading}>
                {(item) => (
                  <ActivityCard
                    name={item.name}
                    courseName={item.course_name}
                    badgeColor={extColor(item.name)}
                    onClick={() => props.onJumpToFile(item.course_id, item.id)}
                  >
                    <FileProgressBar
                      id={item.id}
                      percent={item.percent}
                      downloaded={item.downloaded}
                      total={item.total}
                      speedBps={item.speed_bps}
                    />
                  </ActivityCard>
                )}
              </For>
            </Show>
          </div>

          <Show when={act().queued.length > 0}>
            <div class="mt-3">
              <h3 class="mb-1.5 text-xs text-muted flex justify-between font-semibold">
                {t("activity.upNext")}<span>{act().queued.length}</span>
              </h3>
              <For each={act().queued.slice(0, 6)}>
                {(item) => (
                  <div class="flex items-center gap-2 text-[12.5px] py-1">
                    <span
                      class="w-2.5 h-2.5 rounded-full flex-none inline-block"
                      style={{ background: courseColor(item.course_id) }}
                    />
                    <div class="flex-1 min-w-0">
                      <span class="block truncate" title={item.name}>
                        {item.name}
                      </span>
                      <small
                        class="block text-[11px] text-muted truncate"
                        title={item.course_name}
                      >
                        {item.course_name}
                      </small>
                    </div>
                  </div>
                )}
              </For>
              <Show when={act().queued.length > 6}>
                <small class="text-xs text-muted">{t("activity.more", { count: act().queued.length - 6 })}</small>
              </Show>
            </div>
          </Show>

          <Show when={act().failed.length > 0}>
            <div class="mt-3">
              <h3 class="mb-1.5 text-xs text-err flex justify-between font-semibold">
                {t("activity.failed")}<span>{act().failed.length}</span>
              </h3>
              <For each={act().failed}>
                {(item) => (
                  <ActivityCard
                    name={item.name}
                    courseName={item.course_name}
                    badgeColor="var(--err)"
                    onClick={() => props.onJumpToFile(item.course_id, item.id)}
                  >
                    <span class="text-err text-[11.5px]">
                      {tMessage(item.error_msg, item.error) || t("activity.failed")}
                    </span>
                  </ActivityCard>
                )}
              </For>
            </div>
          </Show>

          <Show when={act().finished.length > 0}>
            <div class="mt-3">
              <h3 class="mb-1.5 text-xs text-muted flex justify-between font-semibold">
                {t("activity.finished")}<span>{act().finished.length}</span>
              </h3>
              <For each={act().finished.slice(-6).reverse()}>
                {(item) => (
                  <button
                    type="button"
                    class="w-full rounded-md py-1 px-1.5 -mx-1.5 flex items-center gap-2 text-[12.5px] hover:bg-surface-alt cursor-pointer text-left"
                    onClick={() => callApi("open_file", item.id)}
                  >
                    <span
                      class="w-2.5 h-2.5 rounded-full flex-none inline-block"
                      style={{ background: courseColor(item.course_id) }}
                    />
                    <span class="flex-1 min-w-0 truncate" title={item.name}>
                      {item.name}
                    </span>
                    <span class="text-ok grid">
                      <Icon name="check" size={13} />
                    </span>
                  </button>
                )}
              </For>
            </div>
          </Show>
        </div>

        <div class="flex-none py-2.5 px-3.5 border-t border-border text-xs text-muted flex gap-1.5 items-center">
          <Icon name="check" size={14} />
          {tCount("activity.skippedFiles", act().skipped)}
        </div>
      </aside>
    </>
  );
};
