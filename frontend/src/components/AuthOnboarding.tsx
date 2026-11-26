import { Show, createSignal, type Component } from "solid-js";
import { appState, callApi } from "../bridge";
import { toggleTheme } from "../format";
import { t, tMessage } from "../i18n";
import { Icon } from "./Icons";
import { LocaleToggle } from "./LocaleToggle";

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
    callApi("login", u, p);
  };

  const submitMfa = (e: SubmitEvent) => {
    e.preventDefault();
    const code = mfaCode().trim();
    if (code.length < 6) {
      setLocalErr("auth.errMissingMfa");
      return;
    }
    setLocalErr("");
    callApi("submit_mfa", code);
    setMfaCode("");
  };

  const errorText = () => {
    const local = localErr();
    return local ? t(local) : tMessage(appState.error_msg, appState.error);
  };

  return (
    <div class="onb">
      <div class="onb-tools">
        <LocaleToggle />
        <button
          type="button"
          class="btn ico"
          title={t("theme.toggle")}
          onClick={toggleTheme}
        >
          <Icon name="moon" />
        </button>
        <Show when={appState.view === "sync"}>
          <button
            type="button"
            class="btn ico"
            title={t("sidebar.logout")}
            disabled={appState.is_syncing}
            onClick={() => callApi("logout")}
          >
            <Icon name="logout" />
          </button>
        </Show>
      </div>

      <Show when={appState.view === "login"}>
        <Show
          when={!appState.mfa_open}
          fallback={
            <form class="ob" onSubmit={submitMfa}>
              <div class="obi">
                <Icon name="shield" size={30} />
              </div>
              <h1>{t("auth.mfaTitle")}</h1>
              <p>{t("auth.mfaPrompt")}</p>
              <input
                class="otp"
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
              <Show when={errorText()}>
                <div class="note err">{errorText()}</div>
              </Show>
              <button type="submit" class="btn pri lg w">
                {t("auth.mfaSubmit")}
              </button>
              <div class="rs">
                <button
                  type="button"
                  class="lnk"
                  onClick={() => {
                    setMfaCode("");
                    setLocalErr("");
                    callApi("cancel_mfa");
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
              <div class="ob">
                <div class="obi">
                  <i class="spin" style={{ width: "26px", height: "26px" }} />
                </div>
                <h1>{t("auth.signingIn")}</h1>
                <p>{t("auth.signingInHint")}</p>
                <div class="bar">
                  <u class="indet" />
                </div>
              </div>
            }
          >
            <form class="ob" onSubmit={submitLogin}>
              <div class="obi">
                <Icon name="dl" size={30} />
              </div>
              <h1>{t("auth.title")}</h1>
              <p>{t("auth.subtitle")}</p>
              <label class="fld">
                {t("auth.usernameLabel")}
                <input
                  autocomplete="username"
                  placeholder={t("auth.usernamePlaceholder")}
                  value={username()}
                  onInput={(e) => setUsername(e.currentTarget.value)}
                  autofocus
                />
              </label>
              <label class="fld">
                {t("auth.passwordLabel")}
                <div class="pw">
                  <input
                    type={showPw() ? "text" : "password"}
                    autocomplete="current-password"
                    placeholder={t("auth.passwordPlaceholder")}
                    value={password()}
                    onInput={(e) => setPassword(e.currentTarget.value)}
                  />
                  <button type="button" onClick={() => setShowPw((v) => !v)}>
                    {showPw() ? t("auth.hidePassword") : t("auth.showPassword")}
                  </button>
                </div>
              </label>
              <Show when={errorText()}>
                <div class="note err">{errorText()}</div>
              </Show>
              <button type="submit" class="btn pri lg w">
                {t("auth.signIn")}
              </button>
            </form>
          </Show>
        </Show>
      </Show>

      <Show when={appState.view === "sync"}>
        <Show
          when={!appState.courses_loaded && appState.is_syncing}
          fallback={
            <div class="ob">
              <div class="obi">
                <Icon name={appState.error ? "alert" : "folder"} size={30} />
              </div>
              <h1>{t("onboarding.title")}</h1>
              <p>{t("onboarding.body")}</p>
              <Show when={appState.error_msg || appState.error}>
                <div class="note err">
                  {tMessage(appState.error_msg, appState.error)}
                </div>
              </Show>
              <div class="rs">
                <Show
                  when={!appState.courses_loaded && appState.error}
                  fallback={
                    <button
                      type="button"
                      class="btn pri lg"
                      onClick={() => callApi("browse_folder")}
                    >
                      {t("onboarding.chooseFolder")}
                    </button>
                  }
                >
                  <button
                    type="button"
                    class="btn pri lg"
                    onClick={() => callApi("retry_load")}
                  >
                    {t("common.retry")}
                  </button>
                </Show>
                <Show when={appState.auth_expired || (!appState.courses_loaded && appState.error)}>
                  <button
                    type="button"
                    class="btn lg"
                    onClick={() => callApi("logout")}
                  >
                    {t("sidebar.logout")}
                  </button>
                </Show>
              </div>
              <small>{t("onboarding.changeAnytime")}</small>
            </div>
          }
        >
          <div class="ob">
            <div class="obi">
              <i class="spin" style={{ width: "26px", height: "26px" }} />
            </div>
            <h1>{t("onboarding.loadingTitle")}</h1>
            <p>
              {tMessage(appState.status_msg, appState.status) ||
                t("onboarding.connecting")}
            </p>
            <div class="bar">
              <u class="indet" />
            </div>
          </div>
        </Show>
      </Show>
    </div>
  );
};
