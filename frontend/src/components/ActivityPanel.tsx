import { For, Show, type Component } from "solid-js";
import { appState, callApi, progressById } from "../bridge";
import {
  courseColor,
  extColor,
  fileExt,
  formatSpeed,
} from "../format";
import { t, tCount, tMessage } from "../i18n";
import { FileProgressBar } from "./FileProgressBar";
import { Icon } from "./Icons";

interface ActivityPanelProps {
  open: () => boolean;
  onClose: () => void;
  onJumpToFile: (courseId: number, fileId: string) => void;
}

export const ActivityPanel: Component<ActivityPanelProps> = (props) => {
  const act = () => appState.activity;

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
      <div
        class={`scrim${props.open() ? " on" : ""}`}
        onClick={props.onClose}
      />
      <aside class={`act${props.open() ? " open" : ""}`}>
        <div class="ah">
          <div class="ahr">
            <h2>{t("activity.title")}</h2>
            <div class="ahb">
              <Show when={appState.is_syncing}>
                <button
                  type="button"
                  class="btn danger"
                  onClick={() => callApi("cancel_sync")}
                >
                  {t("sync.cancel")}
                </button>
              </Show>
              <button
                type="button"
                class="btn ico"
                title={t("common.close")}
                onClick={props.onClose}
              >
                <Icon name="x" size={14} />
              </button>
            </div>
          </div>

          <Show
            when={act().total_pending > 0}
            fallback={
              <div class="ov">
                <small>
                  {appState.is_syncing
                    ? t("activity.scanning")
                    : t("activity.idle")}
                </small>
              </div>
            }
          >
            <div class="ov">
              <b>{act().percent}%</b>
              <small>
                {tCount("activity.progressFiles", act().total_pending, {
                  completed: act().completed,
                  total: act().total_pending,
                })}
                {appState.is_syncing && totalSpeed() > 0
                  ? ` · ${formatSpeed(totalSpeed())}`
                  : ""}
              </small>
            </div>
            <div class="bar">
              <u style={{ width: `${act().percent}%` }} />
            </div>
          </Show>
        </div>

        <div class="ab">
          <div class="sec">
            <h3>
              {t("activity.downloadingNow")}<span>{act().downloading.length}</span>
            </h3>
            <Show
              when={act().downloading.length > 0}
              fallback={<small>{t("activity.nothingDownloading")}</small>}
            >
              <For each={act().downloading}>
                {(item) => (
                  <button
                    type="button"
                    class="ai"
                    onClick={() => props.onJumpToFile(item.course_id, item.id)}
                  >
                    <span
                      class="ext"
                      style={{ "--c": extColor(item.name) }}
                    >
                      {fileExt(item.name) || t("common.fileBadge")}
                    </span>
                    <div class="fi">
                      <b title={item.name}>{item.name}</b>
                      <small>{item.course_name}</small>
                      <FileProgressBar
                        id={item.id}
                        percent={item.percent}
                        downloaded={item.downloaded}
                        total={item.total}
                        speedBps={item.speed_bps}
                      />
                    </div>
                  </button>
                )}
              </For>
            </Show>
          </div>

          <Show when={act().queued.length > 0}>
            <div class="sec">
              <h3>
                {t("activity.upNext")}<span>{act().queued.length}</span>
              </h3>
              <For each={act().queued.slice(0, 6)}>
                {(item) => (
                  <div class="mini">
                    <span
                      class="dot"
                      style={{ background: courseColor(item.course_id) }}
                    />
                    <div class="mni">
                      <span class="mn" title={item.name}>
                        {item.name}
                      </span>
                      <small title={item.course_name}>{item.course_name}</small>
                    </div>
                  </div>
                )}
              </For>
              <Show when={act().queued.length > 6}>
                <small>{t("activity.more", { count: act().queued.length - 6 })}</small>
              </Show>
            </div>
          </Show>

          <Show when={act().failed.length > 0}>
            <div class="sec">
              <h3 style={{ color: "var(--err)" }}>
                {t("activity.failed")}<span>{act().failed.length}</span>
              </h3>
              <For each={act().failed}>
                {(item) => (
                  <button
                    type="button"
                    class="ai"
                    onClick={() => props.onJumpToFile(item.course_id, item.id)}
                  >
                    <span
                      class="ext"
                      style={{ "--c": "var(--err)" }}
                    >
                      {fileExt(item.name) || t("common.fileBadge")}
                    </span>
                    <div class="fi">
                      <b title={item.name}>{item.name}</b>
                      <small>{item.course_name}</small>
                      <span class="ferr">
                        {tMessage(item.error_msg, item.error) || t("activity.failed")}
                      </span>
                    </div>
                  </button>
                )}
              </For>
            </div>
          </Show>

          <Show when={act().finished.length > 0}>
            <div class="sec">
              <h3>
                {t("activity.finished")}<span>{act().finished.length}</span>
              </h3>
              <For each={act().finished.slice(-6).reverse()}>
                {(item) => (
                  <button
                    type="button"
                    class="mini clickable"
                    onClick={() => callApi("open_file", item.id)}
                  >
                    <span
                      class="dot"
                      style={{ background: courseColor(item.course_id) }}
                    />
                    <span class="mn" title={item.name}>
                      {item.name}
                    </span>
                    <span class="ck">
                      <Icon name="check" size={13} />
                    </span>
                  </button>
                )}
              </For>
            </div>
          </Show>
        </div>

        <div class="af">
          <Icon name="check" size={14} />
          {tCount("activity.skippedFiles", act().skipped)}
        </div>
      </aside>
    </>
  );
};
