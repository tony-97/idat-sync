import { createEffect, createSignal } from "solid-js";
import { appState, callApi } from "../bridge";
import type { Locale, RowStatus, UiMessage } from "../types";
import {
  en,
  type GenericMessageCode,
  type MessageKey,
  type MessagesDict,
  type UiKey,
} from "./en";
import { es } from "./es";

const DICTS: Record<Locale, MessagesDict> = { en, es };

export type PluralBase =
  | "sidebar.courseCount"
  | "sync.selected"
  | "sync.downloadingCount"
  | "course.statOutdated"
  | "course.statNew"
  | "course.statDiscovered"
  | "course.fileCount"
  | "activity.progressFiles"
  | "activity.skippedFiles";

export function detectLocale(): Locale {
  const lang = typeof navigator !== "undefined" ? navigator.language || "" : "";
  return lang.toLowerCase().startsWith("es") ? "es" : "en";
}

const [locale, setLocaleSignal] = createSignal<Locale>(detectLocale());

export function useLocaleSync(): void {
  createEffect(() => {
    const persisted = appState.locale;
    if (persisted === "en" || persisted === "es") {
      setLocaleSignal(persisted);
    }
  });

  createEffect(() => {
    if (typeof document !== "undefined") {
      document.documentElement.lang = locale();
    }
  });
}

export function toggleLocale(): void {
  const next: Locale = locale() === "es" ? "en" : "es";
  setLocaleSignal(next);
  callApi("set_locale", next);
}

function interpolate(
  template: string,
  params?: Record<string, string | number>,
): string {
  if (!params) return template;
  return template.replace(/\{(\w+)\}/g, (match, key) =>
    key in params ? String(params[key]) : match,
  );
}

export function t(
  key: UiKey,
  params?: Record<string, string | number>,
): string {
  const template = DICTS[locale()].ui[key] ?? en.ui[key];
  return interpolate(template, params);
}

export function tCount(
  base: PluralBase,
  count: number,
  params?: Record<string, string | number>,
): string {
  const key = (count === 1 ? `${base}_one` : `${base}_other`) as UiKey;
  return t(key, { count, ...params });
}

export function tRowStatus(status: RowStatus): string {
  return DICTS[locale()].rowStatus[status] ?? status;
}

export function tRowSubtitle(status: RowStatus): string {
  return DICTS[locale()].rowSubtitle[status] ?? "";
}

const GENERIC_FALLBACK_CODES: Record<GenericMessageCode, MessageKey> = {
  credentials_expired: "credentials_expired_generic",
  remote_http_error: "remote_http_error_generic",
  remote_network_error: "remote_network_error_generic",
  remote_service_error: "remote_service_error_generic",
};

export function tMessage(
  msg: UiMessage | null | undefined,
  fallback: string,
): string {
  if (!msg) return fallback;
  const dict = DICTS[locale()].messages;
  let code: string = msg.code;
  const params: Record<string, string | number> = { ...(msg.params ?? {}) };

  if (code === "files_failed" || code === "loaded_courses") {
    code = `${code}_${params.count === 1 ? "one" : "other"}`;
  } else if (!params.service && code in GENERIC_FALLBACK_CODES) {
    code = GENERIC_FALLBACK_CODES[code as GenericMessageCode];
  }

  if (msg.cause) {
    const causeText = tMessage(msg.cause, "");
    if (!causeText) return fallback;
    params.cause = causeText;
  }

  const template = dict[code as MessageKey];
  if (!template) return fallback;
  return interpolate(template, params);
}
