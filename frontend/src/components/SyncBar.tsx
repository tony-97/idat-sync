import { Show, type Component } from "solid-js";
import { appState, callApi } from "../bridge";
import { t, tCount, tMessage } from "../i18n";
import { Icon } from "./Icons";

interface SyncBarProps {
  onToggleActivity: () => void;
}

export const SyncBar: Component<SyncBarProps> = (props) => {
  const act = () => appState.activity;
  const selectedCount = () => appState.courses.filter((c) => c.checked).length;
  const statusText = () => tMessage(appState.status_msg, appState.status);
  const errorText = () => tMessage(appState.error_msg, appState.error);
  const activeNames = () =>
    act()
      .downloading.map((f) => f.name)
      .join(" · ");

  return (
    <div
      class={`syncbar${appState.is_syncing ? " run" : appState.error ? " err" : ""}`}
      onClick={() => props.onToggleActivity()}
    >
      <Show
        when={appState.is_syncing}
        fallback={
          <Show
            when={appState.error}
            fallback={
              <>
                <div class="sbm">
                  <b>
                    <Show
                      when={
                        appState.status_msg
                          ? appState.status_msg.code === "sync_done"
                          : appState.status === "Sync done."
                      }
                    >
                      <span class="ck">
                        <Icon name="check" size={15} />
                      </span>
                    </Show>
                    {statusText() || t("sync.ready")}
                  </b>
                  <span>
                    {selectedCount() > 0
                      ? tCount("sync.selected", selectedCount())
                      : t("sync.fallbackActiveTerm")}
                  </span>
                </div>
                <button
                  type="button"
                  class="btn pri"
                  disabled={!appState.can_sync}
                  onClick={(e) => {
                    e.stopPropagation();
                    callApi("sync");
                  }}
                >
                  <Icon name="dl" size={14} />
                  {t("sync.sync")}
                </button>
              </>
            }
          >
            <div class="sbm">
              <b style={{ color: "var(--err)" }}>
                <Icon name="alert" size={14} />
                {appState.auth_expired
                  ? t("sync.credentialsExpired")
                  : t("sync.errorTitle")}
              </b>
              <span class="sbn" title={errorText()}>
                {errorText()}
              </span>
            </div>
            <Show
              when={appState.auth_expired}
              fallback={
                <Show
                  when={!appState.courses_loaded}
                  fallback={
                    <button
                      type="button"
                      class="btn pri"
                      disabled={!appState.can_sync}
                      onClick={(e) => {
                        e.stopPropagation();
                        callApi("sync");
                      }}
                    >
                      {t("common.retry")}
                    </button>
                  }
                >
                  <button
                    type="button"
                    class="btn pri"
                    onClick={(e) => {
                      e.stopPropagation();
                      callApi("retry_load");
                    }}
                  >
                    {t("common.retry")}
                  </button>
                </Show>
              }
            >
              <button
                type="button"
                class="btn danger"
                onClick={(e) => {
                  e.stopPropagation();
                  callApi("logout");
                }}
              >
                {t("sidebar.logout")}
              </button>
            </Show>
          </Show>
        }
      >
        <div class="sbm">
          <div class="sbt">
            <b>
              {act().downloading.length > 0
                ? tCount("sync.downloadingCount", act().downloading.length)
                : statusText() || t("sync.syncing")}
            </b>
            <span>
              {t("sync.queuedPercent", {
                queued: act().queued.length,
                percent: act().percent,
              })}
            </span>
          </div>
          <div class="bar">
            <u
              class={act().total_pending === 0 ? "indet" : ""}
              style={{
                width: act().total_pending === 0 ? "40%" : `${act().percent}%`,
              }}
            />
          </div>
          <div class="sbn">{activeNames() || statusText() || "…"}</div>
        </div>
        <button
          type="button"
          class="btn danger"
          onClick={(e) => {
            e.stopPropagation();
            callApi("cancel_sync");
          }}
        >
          {t("sync.cancel")}
        </button>
      </Show>
      <span class="chev">
        <Icon name="chev" />
      </span>
    </div>
  );
};
