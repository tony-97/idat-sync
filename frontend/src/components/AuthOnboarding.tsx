import type { JSX } from "@solidjs/web";
import { Show, createSignal, type Component } from "solid-js";
import { api, appState } from "../bridge";
import { t, tMessage } from "../i18n";
import { toggleTheme } from "../theme";
import { Icon, Spinner } from "./Icons";
import { LocaleToggle } from "./LocaleToggle";
import { Button } from "./ui/Button";
import { ProgressBar } from "./ui/ProgressBar";

const CARD_CLASS = "max-w-[420px] w-full flex flex-col items-center gap-3";
const INPUT_BASE =
  "font-[inherit] w-full px-3 border border-border rounded-lg bg-surface text-ink placeholder:text-muted/70 focus:outline-2 focus:-outline-offset-1 focus:outline-accent focus:border-accent";
const INPUT_CLASS = `${INPUT_BASE} text-[15px] font-medium h-[42px]`;
const OTP_INPUT_CLASS = `${INPUT_BASE} h-[54px] pl-[0.45em] text-center tracking-[0.45em] text-2xl font-bold tabular-nums`;

const OnboardingHeader: Component<{
  icon: JSX.Element;
  title: string;
  subtitle: string;
}> = (props) => (
  <>
    <div class="w-16 h-16 rounded-[18px] bg-accent-soft text-accent grid place-items-center">
      {props.icon}
    </div>
    <h1 class="mt-1.5 text-[22px] leading-[1.2]">{props.title}</h1>
    <p class="m-0 text-muted">{props.subtitle}</p>
  </>
);

const ErrorNote: Component<{ text: string }> = (props) => (
  <Show when={props.text}>
    <div class="w-full px-3 py-[9px] rounded-lg text-[13px] text-left bg-err-soft text-err">
      {props.text}
    </div>
  </Show>
);

const LoadingCard: Component<{ title: string; subtitle: string }> = (props) => (
  <div class={CARD_CLASS}>
    <OnboardingHeader
      icon={<Spinner class="w-[26px] h-[26px]" />}
      title={props.title}
      subtitle={props.subtitle}
    />
    <ProgressBar indeterminate class="w-[260px]" />
  </div>
);

export const AuthOnboarding: Component = () => {
  const [username, setUsername] = createSignal(appState.username);
  const [password, setPassword] = createSignal("");
  const [showPw, setShowPw] = createSignal(false);
  const [mfaCode, setMfaCode] = createSignal("");
  const [localErr, setLocalErr] = createSignal<
    "auth.errMissingCreds" | "auth.errMissingMfa" | ""
  >("");

  const submitLogin = (e: SubmitEvent) => {
    e.preventDefault();
    const u = username().trim();
    const p = password();
    if (!u || !p) {
      setLocalErr("auth.errMissingCreds");
      return;
    }
    setLocalErr("");
    void api.login(u, p);
  };

  const submitMfa = (e: SubmitEvent) => {
    e.preventDefault();
    const code = mfaCode().trim();
    if (code.length < 6) {
      setLocalErr("auth.errMissingMfa");
      return;
    }
    setLocalErr("");
    void api.submit_mfa(code);
    setMfaCode("");
  };

  const errorText = () => {
    const local = localErr();
    return local ? t(local) : tMessage(appState.error_msg, appState.error);
  };

  return (
    <div class="flex-1 min-h-0 overflow-y-auto flex flex-col px-6 pt-3.5 pb-8 text-center">
      <div class="flex justify-end gap-1.5 shrink-0">
        <LocaleToggle />
        <Button size="icon" title={t("theme.toggle")} onClick={toggleTheme}>
          <Icon name="moon" />
        </Button>
        <Show when={appState.view === "sync"}>
          <Button
            size="icon"
            title={t("sidebar.logout")}
            disabled={appState.is_syncing}
            onClick={() => void api.logout()}
          >
            <Icon name="logout" />
          </Button>
        </Show>
      </div>

      <div class="w-full flex flex-col items-center pt-4 pb-6 desk:my-auto desk:py-6">
      <Show when={appState.view === "login"}>
        <Show
          when={!appState.mfa_open}
          fallback={
            <form class={CARD_CLASS} onSubmit={submitMfa}>
              <OnboardingHeader
                icon={<Icon name="shield" size={30} />}
                title={t("auth.mfaTitle")}
                subtitle={t("auth.mfaPrompt")}
              />
              <input
                class={OTP_INPUT_CLASS}
                inputmode="numeric"
                maxlength="6"
                autocomplete="one-time-code"
                placeholder="······"
                value={mfaCode()}
                onInput={(e) =>
                  setMfaCode(e.currentTarget.value.replace(/\D/g, "").slice(0, 6))
                }
                autofocus
              />
              <ErrorNote text={errorText()} />
              <Button
                type="submit"
                variant="primary"
                size="lg"
                class="w-full justify-center"
              >
                {t("auth.mfaSubmit")}
              </Button>
              <div class="flex gap-3 flex-wrap justify-center">
                <button
                  type="button"
                  class="text-accent font-semibold text-[13px] cursor-pointer"
                  onClick={() => {
                    setMfaCode("");
                    setLocalErr("");
                    void api.cancel_mfa();
                  }}
                >
                  {t("auth.mfaCancel")}
                </button>
              </div>
            </form>
          }
        >
          <Show
            when={!appState.is_login}
            fallback={
              <LoadingCard
                title={t("auth.signingIn")}
                subtitle={t("auth.signingInHint")}
              />
            }
          >
            <form class={CARD_CLASS} onSubmit={submitLogin}>
              <OnboardingHeader
                icon={<Icon name="dl" size={30} />}
                title={t("auth.title")}
                subtitle={t("auth.subtitle")}
              />
              <label class="w-full flex flex-col gap-1.5 text-left text-[13px] font-semibold">
                {t("auth.usernameLabel")}
                <input
                  class={INPUT_CLASS}
                  autocomplete="username"
                  placeholder={t("auth.usernamePlaceholder")}
                  value={username()}
                  onInput={(e) => setUsername(e.currentTarget.value)}
                  autofocus
                />
              </label>
              <label class="w-full flex flex-col gap-1.5 text-left text-[13px] font-semibold">
                {t("auth.passwordLabel")}
                <div class="relative">
                  <input
                    class={`${INPUT_CLASS} pr-[70px]`}
                    type={showPw() ? "text" : "password"}
                    autocomplete="current-password"
                    placeholder={t("auth.passwordPlaceholder")}
                    value={password()}
                    onInput={(e) => setPassword(e.currentTarget.value)}
                  />
                  <button
                    type="button"
                    class="absolute right-0 top-0 h-[42px] px-3.5 text-accent text-[13px] font-semibold cursor-pointer"
                    onClick={() => setShowPw((v) => !v)}
                  >
                    {showPw() ? t("auth.hidePassword") : t("auth.showPassword")}
                  </button>
                </div>
              </label>
              <ErrorNote text={errorText()} />
              <Button
                type="submit"
                variant="primary"
                size="lg"
                class="w-full justify-center"
              >
                {t("auth.signIn")}
              </Button>
            </form>
          </Show>
        </Show>
      </Show>

      <Show when={appState.view === "sync"}>
        <Show
          when={!appState.courses_loaded && appState.is_syncing}
          fallback={
            <div class={CARD_CLASS}>
              <OnboardingHeader
                icon={<Icon name={appState.error ? "alert" : "folder"} size={30} />}
                title={t("onboarding.title")}
                subtitle={t("onboarding.body")}
              />
              <ErrorNote text={tMessage(appState.error_msg, appState.error)} />
              <div class="flex gap-3 flex-wrap justify-center">
                <Show
                  when={!appState.courses_loaded && appState.error}
                  fallback={
                    <Button
                      variant="primary"
                      size="lg"
                      onClick={() => void api.browse_folder()}
                    >
                      {t("onboarding.chooseFolder")}
                    </Button>
                  }
                >
                  <Button
                    variant="primary"
                    size="lg"
                    onClick={() => void api.retry_load()}
                  >
                    {t("common.retry")}
                  </Button>
                </Show>
                <Show when={appState.auth_expired || (!appState.courses_loaded && appState.error)}>
                  <Button size="lg" onClick={() => void api.logout()}>
                    {t("sidebar.logout")}
                  </Button>
                </Show>
              </div>
              <small class="text-xs text-muted">{t("onboarding.changeAnytime")}</small>
            </div>
          }
        >
          <LoadingCard
            title={t("onboarding.loadingTitle")}
            subtitle={
              tMessage(appState.status_msg, appState.status) ||
              t("onboarding.connecting")
            }
          />
        </Show>
      </Show>
      </div>
    </div>
  );
};
