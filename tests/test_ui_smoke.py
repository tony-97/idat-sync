"""Headless Chromium smoke tests for the compiled single-file UI bundle."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from idat_sync.ui.app import load_ui_html

_CHROMIUM_BINARIES = (
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "msedge",
    "chrome",
)
_WINDOWS_CHROMIUM_PATHS = (
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"),
)
_MACOS_CHROMIUM_PATHS = (
    Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
    Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
)
_RESULT_RE = re.compile(
    r'<script[^>]*id="__smoke_result__"[^>]*>(.*?)</script>',
    re.DOTALL,
)
_HARNESS_TEMPLATE = """<script>
(function () {{
  const errors = [];
  const warns = [];
  const consoleErrors = [];
  const origWarn = console.warn.bind(console);
  const origError = console.error.bind(console);
  console.warn = (...a) => {{
    warns.push(a.map(String).join(" "));
    origWarn(...a);
  }};
  console.error = (...a) => {{
    consoleErrors.push(a.map(String).join(" "));
    origError(...a);
  }};
  window.addEventListener("error", (e) => {{
    errors.push("error: " + (e.message || e.error));
  }});
  window.addEventListener("unhandledrejection", (e) => {{
    errors.push("rejection: " + e.reason);
  }});
  const initialState = {initial_state};
  const apiCalls = [];
  const pushState = (detail) => {{
    window.dispatchEvent(new CustomEvent("idat:state", {{ detail }}));
  }};
  const pushProgress = (detail) => {{
    window.dispatchEvent(new CustomEvent("idat:progress", {{ detail }}));
  }};
  {pre_mount_js}
  const tick = () => new Promise((resolve) => setTimeout(resolve, 30));
  const setInput = async (el, value) => {{
    el.value = value;
    el.dispatchEvent(new Event("input", {{ bubbles: true }}));
    await tick();
  }};
  const buttonByText = (text) =>
    Array.from(document.querySelectorAll("button")).find((b) =>
      (b.textContent || "").includes(text),
    );
  const buttonByTitle = (title) =>
    Array.from(document.querySelectorAll("button")).find(
      (b) => b.getAttribute("title") === title,
    );
  window.addEventListener("load", async () => {{
    const data = {{}};
    try {{
      await tick();
      {scenario_js}
    }} catch (err) {{
      errors.push("scenario: " + String(err));
    }} finally {{
      const out = document.createElement("script");
      out.id = "__smoke_result__";
      out.type = "application/json";
      out.textContent = JSON.stringify({{
        data,
        apiCalls,
        errors,
        warns,
        consoleErrors,
      }}).replace(
        /</g,
        "\\\\u003c",
      );
      document.body.appendChild(out);
    }}
  }});
}})();
</script>"""

_DEFAULT_PRE_MOUNT_JS = """
  window.pywebview = {
    api: new Proxy({ get_state: () => initialState }, {
      get(target, prop) {
        if (prop in target) return target[prop];
        return (...args) => { apiCalls.push([String(prop), ...args]); };
      },
    }),
  };
"""


def _find_chromium() -> str | None:
    """Return the first installed Chromium-based browser executable, or None."""
    for name in _CHROMIUM_BINARIES:
        found = shutil.which(name)
        if found:
            return found
    candidates = (
        _WINDOWS_CHROMIUM_PATHS
        if os.name == "nt"
        else _MACOS_CHROMIUM_PATHS
        if sys.platform == "darwin"
        else ()
    )
    for path in candidates:
        if path.is_file():
            return str(path)
    return None


_CHROMIUM_BIN = _find_chromium()
_NODE_BIN = shutil.which("node")
_FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


def _base_state(**overrides: Any) -> dict[str, Any]:
    """Build a minimal Partial<AppState> payload with overrides."""
    state: dict[str, Any] = {
        "view": "login",
        "locale": "en",
        "theme": "dark",
        "can_sync": True,
        "can_download": True,
    }
    state.update(overrides)
    return state


def _run_chromium_page(
    html: str,
    *,
    extra_chromium_args: tuple[str, ...] = (),
    strict_console: bool = False,
) -> tuple[dict[str, Any], list[list[Any]]]:
    """Load ``html`` in headless Chromium and parse its smoke result payload."""
    assert _CHROMIUM_BIN is not None
    with tempfile.TemporaryDirectory() as tmpdir:
        page = Path(tmpdir) / "index.html"
        page.write_text(html, encoding="utf-8")
        cmd = [
            _CHROMIUM_BIN,
            "--headless=new",
            "--disable-gpu",
            f"--user-data-dir={Path(tmpdir) / 'profile'}",
            "--virtual-time-budget=3000",
            "--dump-dom",
            *extra_chromium_args,
            *(["--no-sandbox"] if sys.platform.startswith("linux") else []),
            page.as_uri(),
        ]
        proc = subprocess.run(  # noqa: S603
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
            timeout=30,
        )
    match = _RESULT_RE.search(proc.stdout)
    assert match is not None, f"Smoke result tag missing. stderr={proc.stderr[:400]}"
    payload = json.loads(match.group(1))
    assert payload["errors"] == [], f"Uncaught UI errors: {payload['errors']}"
    if strict_console:
        assert payload["warns"] == [], f"Console warnings: {payload['warns']}"
        assert payload["consoleErrors"] == [], (
            f"Console errors: {payload['consoleErrors']}"
        )
    return payload["data"], payload["apiCalls"]


def _run_ui_scenario(
    initial_state: dict[str, Any],
    scenario_js: str,
    *,
    pre_mount_js: str = _DEFAULT_PRE_MOUNT_JS,
    extra_chromium_args: tuple[str, ...] = (),
    strict_console: bool = False,
) -> tuple[dict[str, Any], list[list[Any]]]:
    """Run ``scenario_js`` against compiled index.html in headless Chromium."""
    harness = _HARNESS_TEMPLATE.format(
        initial_state=json.dumps(initial_state).replace("<", r"\u003c"),
        pre_mount_js=pre_mount_js,
        scenario_js=scenario_js,
    )
    html = load_ui_html(initial_state).replace("<head>", f"<head>{harness}", 1)
    return _run_chromium_page(
        html,
        extra_chromium_args=extra_chromium_args,
        strict_console=strict_console,
    )


@unittest.skipUnless(
    _CHROMIUM_BIN is not None,
    "Requires Chrome, Chromium, or Edge for headless UI smoke tests",
)
class TestCompiledUiSmoke(unittest.TestCase):
    """End-to-end browser smoke tests against bundled src/idat_sync/ui/index.html."""

    def test_login_and_mfa_flow(self) -> None:
        """Validate login/MFA form errors, submissions, and MFA cancellation."""
        scenario = """
        data.noLegacyGlobals = (
          !("__onPythonState" in window) && !("__onFileProgress" in window)
        );
        const form = document.querySelector("form");
        data.hasSignIn = document.body.innerText.includes("Sign in to IDAT Sync");
        form.requestSubmit();
        await tick();
        data.missingCredsErr = document.body.innerText.includes(
          "Enter your username and password.",
        );
        data.callsAfterEmpty = apiCalls.length;

        const inputs = document.querySelectorAll("input");
        await setInput(inputs[0], "student@idat.edu.pe");
        await setInput(inputs[1], "secret123");
        form.requestSubmit();
        await tick();

        pushState({ ...initialState, mfa_open: true });
        await tick();
        data.hasMfaTitle = document.body.innerText.includes(
          "Enter your verification code",
        );
        const mfaForm = document.querySelector("form");
        const mfaInput = mfaForm.querySelector("input");
        await setInput(mfaInput, "123");
        mfaForm.requestSubmit();
        await tick();
        data.shortMfaErr = document.body.innerText.includes(
          "Enter the 6-digit verification code.",
        );

        await setInput(mfaInput, "654321");
        mfaForm.requestSubmit();
        await tick();
        buttonByText("Cancel verification").click();
        await tick();
        """
        data, calls = _run_ui_scenario(_base_state(), scenario)
        assert data == {
            "noLegacyGlobals": True,
            "hasSignIn": True,
            "missingCredsErr": True,
            "callsAfterEmpty": 0,
            "hasMfaTitle": True,
            "shortMfaErr": True,
        }
        assert calls == [
            ["login", "student@idat.edu.pe", "secret123"],
            ["submit_mfa", "654321"],
            ["cancel_mfa"],
        ]

    def test_workspace_courses_batched_progress_pruning_and_actions(self) -> None:
        """Render Course files, batched progress, active pruning, and actions."""
        course = {
            "id": 101,
            "name": "Algorithms",
            "term": "2026-2",
            "in_progress": True,
            "checked": True,
            "status": "Syncing",
            "progress": "1/4",
            "open": True,
            "children": [
                {
                    "id": "fold-1",
                    "type": "folder",
                    "name": "Week 1",
                    "status": "Syncing",
                    "open": True,
                    "children": [
                        {
                            "id": "file-1",
                            "type": "file",
                            "name": "slides.pdf",
                            "rel_path": "Week 1/slides.pdf",
                            "status": "Downloading",
                            "percent": 25,
                            "downloaded": 2500,
                            "total": 10000,
                            "speed_bps": 102400,
                            "error": "",
                        },
                        {
                            "id": "file-4",
                            "type": "file",
                            "name": "lecture.mp4",
                            "rel_path": "Week 1/lecture.mp4",
                            "status": "Downloading",
                            "percent": 10,
                            "downloaded": 1000,
                            "total": 10000,
                            "speed_bps": 102400,
                            "error": "",
                        },
                        {
                            "id": "file-2",
                            "type": "file",
                            "name": "notes.docx",
                            "rel_path": "Week 1/notes.docx",
                            "status": "Synced",
                            "percent": 100,
                            "downloaded": 1024,
                            "total": 1024,
                            "speed_bps": None,
                            "error": "",
                        },
                        {
                            "id": "file-3",
                            "type": "file",
                            "name": "lab.zip",
                            "rel_path": "Week 1/lab.zip",
                            "status": "New",
                            "percent": None,
                            "downloaded": 0,
                            "total": None,
                            "speed_bps": None,
                            "error": "",
                        },
                    ],
                }
            ],
        }
        state = _base_state(
            view="sync",
            folder_path="/Courses",
            courses_loaded=True,
            is_syncing=True,
            has_active_tasks=True,
            courses=[course],
            activity={
                "total_pending": 2,
                "completed": 1,
                "skipped": 1,
                "failed_count": 0,
                "percent": 50,
                "downloading": [
                    {
                        "id": "file-1",
                        "course_id": 101,
                        "course_name": "Algorithms",
                        "name": "slides.pdf",
                        "rel_path": "Week 1/slides.pdf",
                        "downloaded": 2500,
                        "total": 10000,
                        "percent": 25,
                        "speed_bps": 102400,
                    },
                    {
                        "id": "file-4",
                        "course_id": 101,
                        "course_name": "Algorithms",
                        "name": "lecture.mp4",
                        "rel_path": "Week 1/lecture.mp4",
                        "downloaded": 1000,
                        "total": 10000,
                        "percent": 10,
                        "speed_bps": 102400,
                    },
                ],
                "queued": [],
                "finished": [],
                "failed": [],
            },
        )
        scenario = """
        data.hasCourse = document.body.innerText.includes("Algorithms");
        data.hasFolder = document.body.innerText.includes("Week 1");
        pushProgress({
          "file-1": {
            id: "file-1",
            course_id: 101,
            downloaded: 7500,
            total: 10000,
            percent: 75,
            speed_bps: 204800,
          },
          "file-4": {
            id: "file-4",
            course_id: 101,
            downloaded: 4000,
            total: 10000,
            percent: 40,
            speed_bps: 102400,
          },
        });
        await tick();
        const dlRow1 = document.querySelector('[data-file-id="file-1"]');
        const dlRow4 = document.querySelector('[data-file-id="file-4"]');
        data.liveProgress75 = dlRow1.textContent.includes("75%");
        data.liveProgress40 = dlRow4.textContent.includes("40%");

        // Prune file-1 while has_active_tasks remains true (only file-4 downloading).
        pushState({
          ...initialState,
          activity: {
            ...initialState.activity,
            downloading: [initialState.activity.downloading[1]],
          },
        });
        await tick();
        // file-1 was pruned from progressById so it falls back to state's 25%,
        // while file-4 retains its live 40%.
        data.prunedFile1BackTo25 = dlRow1.textContent.includes("25%");
        data.retainedFile4At40 = dlRow4.textContent.includes("40%");

        const syncedRow = document.querySelector('[data-file-id="file-2"]');
        data.syncedTabindex = syncedRow.getAttribute("tabindex");
        syncedRow.click();
        await tick();

        const newRow = document.querySelector('[data-file-id="file-3"]');
        newRow.querySelector("button").click();
        await tick();

        buttonByText("Up to date").click();
        await tick();
        data.filteredHidesNew = !document.querySelector('[data-file-id="file-3"]');
        data.filteredKeepsSynced = Boolean(
          document.querySelector('[data-file-id="file-2"]'),
        );

        const recBtn = document.querySelector("[aria-pressed]");
        data.ariaPressed = recBtn.getAttribute("aria-pressed");
        pushState({
          ...initialState,
          is_syncing: false,
          has_active_tasks: false,
        });
        await tick();
        recBtn.click();
        await tick();
        """
        data, calls = _run_ui_scenario(state, scenario)
        assert data == {
            "hasCourse": True,
            "hasFolder": True,
            "liveProgress75": True,
            "liveProgress40": True,
            "prunedFile1BackTo25": True,
            "retainedFile4At40": True,
            "syncedTabindex": "0",
            "filteredHidesNew": True,
            "filteredKeepsSynced": True,
            "ariaPressed": "true",
        }
        assert calls == [
            ["open_file", "file-2"],
            ["download_item", "file-3"],
            ["set_download_recordings", False],
        ]

    def test_theme_and_locale_reactivity(self) -> None:
        """Toggle locale and theme from UI controls and accept backend overrides."""
        state = _base_state(
            view="sync",
            locale="en",
            theme="dark",
            folder_path="/Courses",
            courses_loaded=True,
        )
        scenario = """
        data.initialTheme = document.documentElement.dataset.theme;
        data.initialLang = document.documentElement.lang;

        buttonByTitle("Switch language to Spanish").click();
        await tick();
        data.toggledLang = document.documentElement.lang;
        data.spanishLabel = document.body.innerText.includes("Carpeta local");

        buttonByTitle("Cambiar tema").click();
        await tick();
        data.toggledTheme = document.documentElement.dataset.theme;

        pushState({ ...initialState, locale: "es", theme: "light" });
        await tick();
        pushState({ ...initialState, locale: "en", theme: "dark" });
        await tick();
        data.restoredLang = document.documentElement.lang;
        data.restoredTheme = document.documentElement.dataset.theme;
        """
        data, calls = _run_ui_scenario(state, scenario)
        assert data == {
            "initialTheme": "dark",
            "initialLang": "en",
            "toggledLang": "es",
            "spanishLabel": True,
            "toggledTheme": "light",
            "restoredLang": "en",
            "restoredTheme": "dark",
        }
        assert calls == [
            ["set_locale", "es"],
            ["set_theme", "light"],
        ]

    def test_stale_hydration_discarded_when_idat_state_arrives_first(self) -> None:
        """Discard late get_state() response if idat:state arrived in flight."""
        pre_mount = """
        let resolveGetState;
        window.__resolveGetState = (val) => resolveGetState(val);
        window.pywebview = {
          api: {
            get_state: () => new Promise((res) => { resolveGetState = res; }),
          },
        };
        """
        scenario = """
        pushState({ ...initialState, view: "login", mfa_open: true });
        await tick();
        data.pushedMfaVisible = document.body.innerText.includes(
          "Enter your verification code",
        );
        window.__resolveGetState({ ...initialState, view: "login", mfa_open: false });
        await tick();
        data.stillMfaAfterStaleHydrate = document.body.innerText.includes(
          "Enter your verification code",
        );
        """
        data, _calls = _run_ui_scenario(_base_state(), scenario, pre_mount_js=pre_mount)
        assert data == {
            "pushedMfaVisible": True,
            "stillMfaAfterStaleHydrate": True,
        }

    def test_pre_ready_warn_and_rejected_promise_console_error(self) -> None:
        """Log console.warn before pywebviewready and console.error on rejection."""
        pre_mount = """
        // Intentionally leave window.pywebview undefined until scenario injects it.
        """
        scenario = """
        pushState({ ...initialState, view: "login", locale: "en", theme: "dark" });
        await tick();
        // Click theme toggle before pywebview.api exists -> warns without throwing.
        buttonByTitle("Toggle theme").click();
        await tick();
        data.warnedPreReady = warns.some((w) => w.includes("set_theme"));

        // Inject pywebview.api whose set_theme rejects, then fire pywebviewready.
        window.pywebview = {
          api: {
            get_state: () => initialState,
            set_theme: () => Promise.reject(new Error("boom-theme")),
          },
        };
        window.dispatchEvent(new Event("pywebviewready"));
        await tick();
        buttonByTitle("Toggle theme").click();
        await tick();
        data.loggedRejectError = consoleErrors.some((e) => e.includes("set_theme"));
        """
        data, _calls = _run_ui_scenario(_base_state(), scenario, pre_mount_js=pre_mount)
        assert data == {
            "warnedPreReady": True,
            "loggedRejectError": True,
        }

    def test_empty_pywebview_api_waits_for_pywebviewready_and_flips_is_ready(
        self,
    ) -> None:
        """Empty pywebview.api {} waits for pywebviewready before hydrating."""
        pre_mount = """
        window.pywebview = { api: {} };
        """
        scenario = """
        const root = document.querySelector("[data-bridge-ready]");
        data.readyBefore = root ? root.dataset.bridgeReady : null;
        data.warnsBefore = warns.length;

        let getStateCalls = 0;
        window.pywebview.api.get_state = () => {
          getStateCalls += 1;
          return initialState;
        };
        window.dispatchEvent(new Event("pywebviewready"));
        window.dispatchEvent(new Event("pywebviewready"));
        await tick();
        data.readyAfter = root ? root.dataset.bridgeReady : null;
        data.hydratedSignIn = document.body.innerText.includes("Sign in to IDAT Sync");
        data.getStateCalls = getStateCalls;
        """
        data, _calls = _run_ui_scenario(_base_state(), scenario, pre_mount_js=pre_mount)
        assert data == {
            "readyBefore": "false",
            "warnsBefore": 0,
            "readyAfter": "true",
            "hydratedSignIn": True,
            "getStateCalls": 1,
        }

    def test_prerendered_startup_views_hydrate_cleanly(self) -> None:
        """All 6 startup views hydrate cleanly with working interactive controls."""
        theme_titles = {"en": "Toggle theme", "es": "Cambiar tema"}
        cases: list[tuple[dict[str, Any], dict[str, str]]] = [
            (
                {
                    "view": "login",
                    "mfa_open": False,
                    "is_login": False,
                    "error": "",
                    "username": "",
                },
                {"en": "Sign in to IDAT Sync", "es": "Inicia sesión en IDAT Sync"},
            ),
            (
                {
                    "view": "sync",
                    "folder_path": "",
                    "courses_loaded": False,
                    "is_syncing": False,
                    "error": "",
                },
                {
                    "en": "Keep your course files in sync",
                    "es": "Mantén tus archivos de cursos sincronizados",
                },
            ),
            (
                {
                    "view": "sync",
                    "folder_path": "/var/idat-sync/courses",
                    "courses": [],
                    "courses_loaded": False,
                    "is_syncing": False,
                    "can_sync": True,
                    "can_download": True,
                    "status": "Loading courses...",
                    "status_msg": {"code": "loading_courses"},
                    "error": "",
                },
                {"en": "Loading courses...", "es": "Cargando cursos..."},
            ),
        ]
        for base_state, expected_texts in cases:
            for loc, expected_text in expected_texts.items():
                state = _base_state(**base_state, locale=loc)
                raw_html = load_ui_html(state)
                assert '<div id="root"><div' in raw_html
                assert expected_text in raw_html.split('<div id="root">', 1)[1]
                data, calls = _run_ui_scenario(
                    state,
                    f"""
                    data.hasExpected = document.body.innerText.includes(
                      {json.dumps(expected_text)}
                    );
                    data.lang = document.documentElement.lang;
                    buttonByTitle({json.dumps(theme_titles[loc])}).click();
                    await tick();
                    data.themeAfterClick =
                      document.documentElement.getAttribute("data-theme");
                    """,
                    strict_console=True,
                )
                assert data == {
                    "hasExpected": True,
                    "lang": loc,
                    "themeAfterClick": "light",
                }
                assert ["set_theme", "light"] in calls

    def test_hydrated_workspace_tracks_desktop_viewport(self) -> None:
        """Post-mount isDesktop and enabled Sync button match viewport width."""
        ws_state = _base_state(
            view="sync",
            folder_path="/var/idat-sync/courses",
            courses=[],
            courses_loaded=False,
            is_syncing=False,
            can_sync=True,
            can_download=True,
            status="Loading courses...",
            status_msg={"code": "loading_courses"},
            error="",
            locale="en",
        )
        desktop_data, _ = _run_ui_scenario(
            ws_state,
            """
            const btn = buttonByTitle("Toggle courses");
            data.toggleActive = btn ? btn.className.includes("bg-accent-soft") : null;
            data.syncEnabled = buttonByText("Sync").disabled === false;
            """,
            extra_chromium_args=("--window-size=1280,800",),
            strict_console=True,
        )
        assert desktop_data == {"toggleActive": True, "syncEnabled": True}

        mobile_data, _ = _run_ui_scenario(
            ws_state,
            """
            const btn = buttonByTitle("Toggle courses");
            data.toggleActive = btn ? btn.className.includes("bg-accent-soft") : null;
            """,
            extra_chromium_args=("--window-size=390,844",),
            strict_console=True,
        )
        assert mobile_data["toggleActive"] is False

    def test_initial_state_reconciles_on_ready_and_escapes_folder(self) -> None:
        """Inline state renders pre-ready, escapes XSS, and reconciles on ready."""
        xss_path = "/var/idat-sync/</script><img src=x>"
        state = _base_state(
            view="sync",
            folder_path=xss_path,
            courses=[],
            courses_loaded=False,
            is_syncing=False,
            can_sync=True,
            can_download=True,
            status="Loading courses...",
            status_msg={"code": "loading_courses"},
            error="",
            locale="en",
        )
        data, _ = _run_ui_scenario(
            state,
            """
            const el = document.querySelector("[data-bridge-ready]");
            data.bridgeReadyBefore = el?.getAttribute("data-bridge-ready");
            data.inlinePath = window.__INITIAL_STATE__?.folder_path;
            data.hasPathText = document.body.innerText.includes(
              "/var/idat-sync/<" + "/script><img src=x>"
            );
            data.injectedImgs = document.querySelectorAll("img").length;

            window.pywebview = {
              api: {
                get_state: () => ({
                  ...initialState,
                  status: "Sync done.",
                  status_msg: { code: "sync_done" },
                }),
              },
            };
            window.dispatchEvent(new Event("pywebviewready"));
            await tick();
            data.bridgeReadyAfter = el?.getAttribute("data-bridge-ready");
            data.reconciledDone = document.body.innerText.includes("Sync done.");
            """,
            pre_mount_js="",
            strict_console=True,
        )
        assert data == {
            "bridgeReadyBefore": "false",
            "inlinePath": xss_path,
            "hasPathText": True,
            "injectedImgs": 0,
            "bridgeReadyAfter": "true",
            "reconciledDone": True,
        }

    def test_empty_and_comment_root_fall_back_to_render(self) -> None:
        """Non-startup empty root and Vite-dev comment-only root use render()."""
        non_startup = _base_state(view="login", mfa_open=True, locale="en")
        raw_html = load_ui_html(non_startup)
        assert '<div id="root"></div>' in raw_html
        dev_like_html = re.sub(
            r"<script>window\._\$HY.*?</script>",
            "<!--HYDRATION_SCRIPT-->",
            raw_html.replace(
                '<div id="root"></div>',
                '<div id="root"><!--APP_HTML--></div>',
                1,
            ),
            count=1,
            flags=re.DOTALL,
        )
        assert "window._$HY" not in dev_like_html
        harness = _HARNESS_TEMPLATE.format(
            initial_state=json.dumps(non_startup).replace("<", r"\u003c"),
            pre_mount_js=_DEFAULT_PRE_MOUNT_JS,
            scenario_js="""
            data.mfaVisible = document.body.innerText.includes(
              "Enter your verification code",
            );
            data.hasHy = "_$HY" in window;
            """,
        )
        for html_variant, expect_hy in ((raw_html, True), (dev_like_html, False)):
            data, _ = _run_chromium_page(
                html_variant.replace("<head>", f"<head>{harness}", 1),
                strict_console=True,
            )
            assert data == {"mfaVisible": True, "hasHy": expect_hy}


@unittest.skipUnless(
    _NODE_BIN is not None and (_FRONTEND_DIR / "node_modules" / "solid-js").is_dir(),
    "Requires Node.js and installed frontend/node_modules",
)
class TestBridgeModuleRuntime(unittest.TestCase):
    """Direct Node runtime checks for bridge.ts initBridge idempotency and isReady."""

    def test_init_bridge_idempotent_and_is_ready_tracks_pywebviewready(self) -> None:
        """Calling initBridge() twice registers listeners once and flips isReady."""
        assert _NODE_BIN is not None
        script = """
        const target = new EventTarget();
        const registered = [];
        const origAdd = target.addEventListener.bind(target);
        target.addEventListener = (type, fn, opts) => {
          registered.push(type);
          return origAdd(type, fn, opts);
        };
        target.pywebview = { api: {} };
        globalThis.window = target;
        const { initBridge, isReady, appState } = await import("./src/bridge.ts");
        initBridge();
        initBridge();
        const readyBefore = isReady();
        let getStateCalls = 0;
        target.pywebview.api.get_state = () => {
          getStateCalls += 1;
          return { view: "login", locale: "en", theme: "dark" };
        };
        target.dispatchEvent(new Event("pywebviewready"));
        await new Promise((r) => setTimeout(r, 0));
        console.log(JSON.stringify({
          registered,
          readyBefore,
          readyAfter: isReady(),
          getStateCalls,
          view: appState.view,
        }));
        """
        proc = subprocess.run(  # noqa: S603
            [_NODE_BIN, "--input-type=module", "-e", script],
            cwd=_FRONTEND_DIR,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
            timeout=15,
        )
        result = json.loads(proc.stdout.strip().splitlines()[-1])
        assert result == {
            "registered": ["idat:state", "idat:progress", "pywebviewready"],
            "readyBefore": False,
            "readyAfter": True,
            "getStateCalls": 1,
            "view": "login",
        }


if __name__ == "__main__":
    unittest.main()
