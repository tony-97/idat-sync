import type { Component } from "solid-js";
import { t, toggleLocale } from "../i18n";

export const LocaleToggle: Component = () => (
  <button
    type="button"
    class="btn"
    title={t("lang.toggleTitle")}
    onClick={toggleLocale}
  >
    {t("lang.toggle")}
  </button>
);
