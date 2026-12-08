import { createEffect, createSignal } from "solid-js";
import { api, appState } from "../bridge";
import { fileExt } from "../format";
import type { Locale, RowStatus, UiMessage } from "../types";
import {
  en,
  type MessageKey,
  type MessagesDict,
  type UiKey,
} from "./en";
import { es } from "./es";

const DICTS: Record<Locale, MessagesDict> = { en, es };

type StripSuffix<K, S extends string> = K extends `${infer Base}${S}`
  ? Base
  : never;

export type PluralBase =
  StripSuffix<UiKey, "_one"> & StripSuffix<UiKey, "_other">;

export function detectLocale(): Locale {
  if (appState.locale === "en" || appState.locale === "es") {
    return appState.locale;
  }
  if (typeof document !== "undefined") {
    const docLang = (document.documentElement.lang || "").toLowerCase();
    if (docLang.startsWith("es")) return "es";
    if (docLang.startsWith("en")) return "en";
  }
  const lang = typeof navigator !== "undefined" ? navigator.language || "" : "";
  return lang.toLowerCase().startsWith("es") ? "es" : "en";
}

const [locale, setLocaleSignal] = createSignal<Locale>(detectLocale());

export function setLocale(next: Locale): void {
  setLocaleSignal(next);
}

export function useLocaleSync(): void {
  createEffect(
    () => appState.locale,
    (persisted) => {
      if (persisted === "en" || persisted === "es") {
        setLocaleSignal(persisted);
      }
    },
  );

  createEffect(
    () => locale(),
    (current) => {
      if (typeof document !== "undefined") {
        document.documentElement.lang = current;
      }
    },
  );
}

export function toggleLocale(): void {
  const next: Locale = locale() === "es" ? "en" : "es";
  setLocaleSignal(next);
  void api.set_locale(next);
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
  return t(count === 1 ? `${base}_one` : `${base}_other`, { count, ...params });
}

export function fileBadge(name: string): string {
  return fileExt(name) || t("common.fileBadge");
}

export function tRowStatus(status: RowStatus): string {
  return DICTS[locale()].rowStatus[status] ?? status;
}

export function tRowSubtitle(status: RowStatus): string {
  return DICTS[locale()].rowSubtitle[status] ?? "";
}

export function tMessage(
  msg: UiMessage | null | undefined,
  fallback: string,
): string {
  if (!msg) return fallback;
  const dict = DICTS[locale()].messages;
  let code: string = msg.code;
  const params: Record<string, string | number> = { ...(msg.params ?? {}) };

  const pluralCode = `${code}_${params.count === 1 ? "one" : "other"}`;
  if (pluralCode in dict) {
    code = pluralCode;
  } else if (!params.service && `${code}_generic` in dict) {
    code = `${code}_generic`;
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
