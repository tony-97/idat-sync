import { renderToString } from "@solidjs/web";
import { App } from "./App";
import { seedInitialState } from "./bridge";
import { setLocale } from "./i18n";
import type { AppState, Locale } from "./types";

export { generateHydrationScript } from "@solidjs/web";

export function renderStartupView(
  state: Partial<AppState>,
  locale: Locale,
): string {
  seedInitialState({ ...state, locale });
  setLocale(locale);
  return renderToString(() => <App />);
}
