import type { Component } from "solid-js";
import { t, toggleLocale } from "../i18n";
import { Button } from "./ui/Button";

export const LocaleToggle: Component = () => (
  <Button title={t("lang.toggleTitle")} onClick={toggleLocale}>
    {t("lang.toggle")}
  </Button>
);
