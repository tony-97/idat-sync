import { Show, type Component } from "solid-js";
import { appState, callApi } from "../bridge";
import { t, tCount, tMessage } from "../i18n";
import { Icon, Spinner } from "./Icons";
import { Button } from "./ui/Button";
import { ProgressBar } from "./ui/ProgressBar";

interface SyncBarProps {
  onToggleActivity: () => void;
}

export const SyncBar: Component<SyncBarProps> = (props) => {
  const act = () => appState.activity;
  const selectedCount = () => appState.courses.filter((c) => c.checked).length;
  const statusText = () => tMessage(appState.status_msg, appState.status);
  const errorText = () => tMessage(appState.error_msg, appState.error);
  // shortcut: checks RowStatus string literals (same pattern as ActivityPanel/Sidebar/CourseMain), replace with shared enum or is_discovering flag when refactoring RowStatus
  const isDiscovering = () =>
    appState.is_syncing &&
    appState.courses.some(
      (c) =>
        appState.bulk_sync_course_ids.includes(c.id) &&
        (c.status === "Fetching contents..." || c.status === "Fetching & Syncing"),
    );
  const isRefreshing = () => appState.refreshing_course_ids.length > 0;
  const activeNames = () =>
    act()
      .downloading.map((f) => f.name)
      .join(" · ");

  return (
    <div
      class={`flex-none flex items-center gap-2.5 px-3.5 py-2.5 border-b border-border cursor-pointer desk:col-span-full desk:row-start-3 desk:border-b-0 desk:border-t ${
        appState.is_syncing
          ? "bg-accent-soft"
          : appState.error
            ? "bg-err-soft"
            : "bg-surface-alt"
      }`}
      onClick={() => props.onToggleActivity()}
    >
      <Show
        when={appState.is_syncing}
        fallback={
          <Show
            when={appState.error}
            fallback={
              <>
                <div class="flex-1 min-w-0 flex flex-col gap-1">
                  <b class="font-[650] flex gap-1.5 items-center">
                    <Show when={isRefreshing()}>
                      <Spinner class="w-[13px] h-[13px] flex-none text-accent" />
                    </Show>
                    <Show
                      when={
                        !isRefreshing() &&
                        (appState.status_msg
                          ? appState.status_msg.code === "sync_done"
                          : appState.status === "Sync done.")
                      }
                    >
                      <span class="text-ok grid">
                        <Icon name="check" size={15} />
                      </span>
                    </Show>
                    <span class="truncate">{statusText() || t("sync.ready")}</span>
                  </b>
                  <span class="text-xs text-muted">
                    {selectedCount() > 0
                      ? tCount("sync.selected", selectedCount())
                      : t("sync.fallbackActiveTerm")}
                  </span>
                </div>
                <Button
                  variant="primary"
                  disabled={!appState.can_sync}
                  onClick={(e) => {
                    e.stopPropagation();
                    callApi("sync");
                  }}
                >
                  <Icon name="dl" size={14} />
                  {t("sync.sync")}
                </Button>
              </>
            }
          >
            <div class="flex-1 min-w-0 flex flex-col gap-1">
              <b class="font-[650] flex gap-1.5 items-center text-err">
                <Icon name="alert" size={14} />
                {appState.auth_expired
                  ? t("sync.credentialsExpired")
                  : t("sync.errorTitle")}
              </b>
              <span
                class="text-xs text-muted truncate"
                title={errorText()}
              >
                {errorText()}
              </span>
            </div>
            <Show
              when={appState.auth_expired}
              fallback={
                <Show
                  when={!appState.courses_loaded}
                  fallback={
                    <Button
                      variant="primary"
                      disabled={!appState.can_sync}
                      onClick={(e) => {
                        e.stopPropagation();
                        callApi("sync");
                      }}
                    >
                      {t("common.retry")}
                    </Button>
                  }
                >
                  <Button
                    variant="primary"
                    onClick={(e) => {
                      e.stopPropagation();
                      callApi("retry_load");
                    }}
                  >
                    {t("common.retry")}
                  </Button>
                </Show>
              }
            >
              <Button
                variant="danger"
                onClick={(e) => {
                  e.stopPropagation();
                  callApi("logout");
                }}
              >
                {t("sidebar.logout")}
              </Button>
            </Show>
          </Show>
        }
      >
        <div class="flex-1 min-w-0 flex flex-col gap-1">
          <div class="flex items-center justify-between gap-2 min-w-0">
            <b class="font-[650] min-w-0 truncate flex-1">
              {act().downloading.length > 0
                ? tCount("sync.downloadingCount", act().downloading.length)
                : statusText() || t("sync.syncing")}
            </b>
            <span class="flex-none whitespace-nowrap text-xs text-muted">
              {isDiscovering()
                ? t("activity.scanning")
                : t("sync.queuedPercent", {
                    queued: act().queued.length,
                    percent: act().percent,
                  })}
            </span>
          </div>
          <ProgressBar
            percent={act().percent}
            indeterminate={act().total_pending === 0 || isDiscovering()}
          />
          <div class="text-xs text-muted truncate">
            {activeNames() || statusText() || "…"}
          </div>
        </div>
        <Button
          variant="danger"
          onClick={(e) => {
            e.stopPropagation();
            callApi("cancel_sync");
          }}
        >
          {t("sync.cancel")}
        </Button>
      </Show>
      <span class="text-muted grid">
        <Icon name="chev" />
      </span>
    </div>
  );
};
