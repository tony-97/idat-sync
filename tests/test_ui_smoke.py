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
  window.addEventListener("error", (e) => {{
    errors.push("error: " + (e.message || e.error));
  }});
  window.addEventListener("unhandledrejection", (e) => {{
    errors.push("rejection: " + e.reason);
  }});
  const initialState = {initial_state};
  const apiCalls = [];
  window.pywebview = {{
    api: new Proxy({{ get_state: () => initialState }}, {{
      get(target, prop) {{
        if (prop in target) return target[prop];
        return (...args) => {{ apiCalls.push([String(prop), ...args]); }};
      }},
    }}),
  }};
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
      out.textContent = JSON.stringify({{ data, apiCalls, errors }}).replace(
        /</g,
        "\\\\u003c",
      );
      document.body.appendChild(out);
    }}
  }});
}})();
</script>"""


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


def _run_ui_scenario(
    initial_state: dict[str, Any],
    scenario_js: str,
) -> tuple[dict[str, Any], list[list[Any]]]:
    """Run ``scenario_js`` against compiled index.html in headless Chromium."""
    assert _CHROMIUM_BIN is not None
    state_json = json.dumps(initial_state).replace("<", r"\u003c")
    harness = _HARNESS_TEMPLATE.format(
        initial_state=state_json,
        scenario_js=scenario_js,
    )
    html = load_ui_html().replace("<head>", f"<head>{harness}", 1)
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        page = tmp / "index.html"
        page.write_text(html, encoding="utf-8")
        cmd = [
            _CHROMIUM_BIN,
            "--headless=new",
            "--disable-gpu",
            f"--user-data-dir={tmp / 'profile'}",
            "--virtual-time-budget=3000",
            "--dump-dom",
        ]
        if sys.platform.startswith("linux"):
            cmd.append("--no-sandbox")
        cmd.append(page.as_uri())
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
    return payload["data"], payload["apiCalls"]


@unittest.skipUnless(
    _CHROMIUM_BIN is not None,
    "Requires Chrome, Chromium, or Edge for headless UI smoke tests",
)
class TestCompiledUiSmoke(unittest.TestCase):
    """End-to-end browser smoke tests against bundled src/idat_sync/ui/index.html."""

    def test_login_and_mfa_flow(self) -> None:
        """Validate login/MFA form errors, submissions, and MFA cancellation."""
        scenario = """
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

        window.__onPythonState({ ...initialState, mfa_open: true });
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

    def test_workspace_courses_progress_and_actions(self) -> None:
        """Render Course files, live progress, filters, open_file, and toggles."""
        course = {
            "id": 101,
            "name": "Algorithms",
            "term": "2026-2",
            "in_progress": True,
            "checked": True,
            "status": "Syncing",
            "progress": "1/3",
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
                    }
                ],
                "queued": [],
                "finished": [],
                "failed": [],
            },
        )
        scenario = """
        data.hasCourse = document.body.innerText.includes("Algorithms");
        data.hasFolder = document.body.innerText.includes("Week 1");
        window.__onFileProgress({
          id: "file-1",
          course_id: 101,
          downloaded: 7500,
          total: 10000,
          percent: 75,
          speed_bps: 204800,
        });
        await tick();
        const dlRow = document.querySelector('[data-file-id="file-1"]');
        data.liveProgress75 = dlRow.textContent.includes("75%");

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
        window.__onPythonState({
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

        window.__onPythonState({ ...initialState, locale: "es", theme: "light" });
        await tick();
        window.__onPythonState({ ...initialState, locale: "en", theme: "dark" });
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


if __name__ == "__main__":
    unittest.main()
