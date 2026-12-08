import { createEffect } from "solid-js";
import { api, appState } from "./bridge";

export function useThemeSync(): void {
  createEffect(
    () => appState.theme,
    (theme) => {
      if (theme === "light" || theme === "dark") {
        document.documentElement.dataset.theme = theme;
      }
    },
  );
}

export function toggleTheme(): void {
  const root = document.documentElement;
  const isDark = root.dataset.theme
    ? root.dataset.theme === "dark"
    : window.matchMedia("(prefers-color-scheme: dark)").matches;
  const next = isDark ? "light" : "dark";
  root.dataset.theme = next;
  void api.set_theme(next);
}
