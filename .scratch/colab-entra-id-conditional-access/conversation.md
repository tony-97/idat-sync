# Google Colab SharePoint Sign-In Diagnosis & Google Drive Workflow

Date: 2026-12-08

> Note: Account username/email has been redacted as `<REDACTED>`.

---

## Summary

- **Symptom:** Google Colab login timed out after 180 seconds at `src/idat_sync/infrastructure/sharepoint_auth.py:719` waiting for `#idTxtBx_SAOTCC_OTC`, `#idDiv_SAOTCS_Proofs [data-value="PhoneAppOTP"]`, or `#idDiv_SAOTCS_Proofs [data-value="OneWaySMS"]`.
- **Root cause:** Not a WebKitGTK / `xvfb-run` bug. Email and password succeeded, and Microsoft Entra ID then blocked access on `/login` via a **Conditional Access policy (`AADSTS53003`)** (`#ErrorDescription`: *"You cannot access this right now — Your sign-in was successful but does not meet the criteria to access this resource. For example, you might be signing in from a browser, app, or location that is restricted by your admin."*). Because the block page stays on `https://login.microsoftonline.com/<tenant>/login`, `_complete_login` kept polling for MFA selectors until `_TIMEOUT_S` (180s) expired.
- **Confirmed:** Desktop login with the same account and `WEBVIEW_USER_AGENT` succeeds, confirming the block is due to Google Colab's GCP datacenter IP/location rather than the WebView automation.
- **Recommended workflow (without filling local disk):** Run `idat-sync` on desktop pointing to **Google Drive for Desktop (Stream files mode)** or **`rclone mount`** (`G:\My Drive\sync`), and optionally run `postprocess_course_folder` in Colab on `/content/drive/MyDrive/sync/<Course>` (which requires no IDAT/SharePoint login).

---

## Conversation Log

### User

why google colab is failing?

```text
Mounted at /content/drive
Username (user@idat.edu.pe): <REDACTED>
Password: ··········
Logging in...

ERROR:idat_sync.infrastructure.sharepoint_auth:SharePoint sign-in timed out
Traceback (most recent call last):
  File "/usr/local/lib/python3.13/dist-packages/idat_sync/infrastructure/sharepoint_auth.py", line 765, in fetch_storage_state
    return await self._complete_login(
           ^^^^^^^^^^^^^^^^^^^^^^^^^^^
        self.driver, site_url, login_email, password, get_mfa_code
        ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
    )
    ^
  File "/usr/local/lib/python3.13/dist-packages/idat_sync/infrastructure/sharepoint_auth.py", line 719, in _complete_login
    await _wait_for_selector(
        driver, f"#idTxtBx_SAOTCC_OTC, {phone_app_otp}, {one_way_sms}"
    )
  File "/usr/local/lib/python3.13/dist-packages/idat_sync/infrastructure/sharepoint_auth.py", line 665, in _wait_for_selector
    await _poll_until(
    ...<2 lines>...
    )
  File "/usr/local/lib/python3.13/dist-packages/idat_sync/infrastructure/sharepoint_auth.py", line 648, in _poll_until
    raise TimeoutError(f"Timed out waiting for {description}")
TimeoutError: Timed out waiting for selector #idTxtBx_SAOTCC_OTC, #idDiv_SAOTCS_Proofs [data-value="PhoneAppOTP"], #idDiv_SAOTCS_Proofs [data-value="OneWaySMS"]

Login failed: SharePoint sign-in timed out.
Please retry logging in later. Because this is running in a Google Colab environment, the datacenter IP might be temporarily blocked.
```

### Assistant

From the traceback alone, we can pinpoint **exactly where** it stopped, but not **what Microsoft rendered on the page** at that moment.

**What the traceback proves** (`src/idat_sync/infrastructure/sharepoint_auth.py:709-721`):
1. Everything up through password submission succeeded (lines 709–716): the hidden `xvfb-run` + WebKitGTK worker opened SharePoint, reached `login.microsoftonline.com`, filled `#i0116` (email), transitioned to `#i0118` (password — so the GTK cloaking fix from `8a98c19` worked), clicked `#idSIButton9`, and landed on `https://login.microsoftonline.com/*/login`.
2. It timed out after 180s at line 719 waiting for `#idTxtBx_SAOTCC_OTC`, `#idDiv_SAOTCS_Proofs [data-value="PhoneAppOTP"]`, or `#idDiv_SAOTCS_Proofs [data-value="OneWaySMS"]`.
3. The `"datacenter IP might be temporarily blocked"` message is printed unconditionally by `src/idat_sync/colab/widgets.py:103-109` on any `IDATSyncError` — it is not parsed from Microsoft's response.

**Diagnostic snippet requested for Colab:**

```python
import asyncio, getpass
from idat_sync.config import load_config
from idat_sync.infrastructure.sharepoint_auth import (
    PyWebviewDriver, _click, _fill, _wait_for_url,
)

cfg = load_config()
user = input("Username: ").strip()
pwd = getpass.getpass("Password: ")
email = user if "@" in user else f"{user}@{cfg.email_domain}"
site_url = f"https://{cfg.sharepoint_host}/_layouts/15/sharepoint.aspx"

driver = PyWebviewDriver()
try:
    await driver.goto(site_url)
    await _wait_for_url(driver, "https://login.microsoftonline.com/**")
    await _fill(driver, "#i0116", email)
    await _click(driver, "#idSIButton9")
    await _fill(driver, "#i0118", pwd)
    await _click(driver, "#idSIButton9")
    await _wait_for_url(driver, "https://login.microsoftonline.com/*/login")
    await asyncio.sleep(5)
    snap = await driver.evaluate_js("""(() => ({
        path: location.origin + location.pathname,
        title: document.title,
        vis: document.visibilityState,
        text: (document.body?.innerText || "").slice(0, 1000),
        proofsHtml: document.querySelector("#idDiv_SAOTCS_Proofs")?.outerHTML?.slice(0, 1500) || null,
        ids: [...document.querySelectorAll("[id]")].map(e => e.id).filter(Boolean).slice(0, 80),
    }))()""")
    print(snap)
finally:
    await driver.aclose()
```

---

### User

```text
Username: <REDACTED>
Password: ··········
{'path': 'https://login.microsoftonline.com/be6becf1-4fef-4388-a21c-7184584d38cb/login', 'title': 'Sign in to your account', 'vis': 'visible', 'text': '\n\n<REDACTED>@idat.pe\nYou cannot access this right now\nYour sign-in was successful but does not meet the criteria to access this resource.\xa0For example, you might be signing in from a browser, app, or location that is restricted by your admin.\nSign out and sign in with a different account\nMore details\nTerms of use Privacy & cookies ...\n', 'proofsHtml': None, 'ids': ['lightboxTemplateContainer', 'lightboxBackgroundContainer', 'backgroundImage', 'lightbox', 'bannerLogo', 'displayName', 'heading', 'ErrorDescription', 'SwitchUser', 'MoreDetails', 'footer', 'footerLinks', 'ftrTerms', 'ftrPrivacy', 'moreOptions']}
```

### Assistant

That explains it completely — **Microsoft Entra ID is blocking the sign-in via a Conditional Access policy (error `AADSTS53003`)**, not a bug in `xvfb-run` or WebKitGTK.

- Your email and password **succeeded** (`Your sign-in was successful`), and the headless WebKitGTK worker worked as expected.
- IDAT's Entra ID tenant then rejected access on `/login` with `#ErrorDescription`: *"You cannot access this right now — Your sign-in was successful but does not meet the criteria to access this resource. For example, you might be signing in from a browser, app, or location that is restricted by your admin."*
- Because that block page stays on `https://login.microsoftonline.com/<tenant>/login` and never renders `#idTxtBx_SAOTCC_OTC` or `#idDiv_SAOTCS_Proofs`, `sharepoint_auth.py:719-721` kept polling for 180 seconds until it timed out.
- **Most likely cause:** Location/IP restriction on Google Colab's US/non-Peru GCP datacenter IP.
- Suggested failing fast on `#ErrorDescription` / `#passwordError` in `sharepoint_auth.py` instead of waiting 3 minutes.

---

### User

i logged in on desktop succesfully. in the past i was able to login on colab but sometimes i was blocked now its more strict i think

### Assistant

Confirmed 100%: since desktop uses the exact same `WEBVIEW_USER_AGENT` and login flow, the code and headless WebKitGTK setup on Colab are working properly. IDAT's Entra ID Conditional Access / Identity Protection is flagging Google Colab's GCP datacenter IP (either a tighter named-location policy or higher sign-in risk scoring on datacenter IPs than before).

---

### User

wait but yesterday no webview error only moodle

### Assistant

Because `AuthService.login()` runs Moodle and SharePoint **in parallel** inside `asyncio.TaskGroup()` (`src/idat_sync/application/auth_service.py:48-62`):

- **If Moodle failed quickly yesterday** (before SharePoint reached `/login` or timed out), `TaskGroup` immediately cancelled `sharepoint_task`, so only the Moodle error appeared.
- **Today Moodle succeeded**, so `sharepoint_task` ran all the way through `/login` and hit Entra ID's Conditional Access block.
- If needed, clicking `#MoreDetails` on that screen prints Microsoft's exact `Error Code`, `Device platform`, `Browser`, and policy details.

---

### User

oh but no mfa yesterday so it was failing fast moodle but it can work sometimes if ip changes?

### Assistant

Yes — since you never reached MFA yesterday, Moodle failed first and `TaskGroup` cancelled SharePoint before it reached that screen.

Whether a different Colab IP can work sometimes depends on IDAT's rule:
- **IP reputation / sign-in risk scoring:** A fresh Colab runtime with a different IP can occasionally succeed (matching past intermittent behavior).
- **Strict country/location allowlist or datacenter IP block:** Rotating Colab runtimes won't get through because Colab VMs run in Google Cloud datacenters outside Peru.

Moodle (`aulavirtual.idat.edu.pe`) and SharePoint (`login.microsoftonline.com`) also enforce their checks independently, so one can allow a Colab IP while the other blocks it.

---

### User

so what i can do to download to google drive because i dont want to fill my disk space with recordings they are to heavy

### Assistant

Sync from desktop (where IDAT's Conditional Access allows sign-in) **directly into a cloud-mounted Google Drive folder**:

1. **Google Drive for Desktop in Stream files mode (easiest, zero code changes):**
   - Install Google Drive for Desktop on Windows and set sync mode to **Stream files** (not *Mirror files*).
   - Point `idat-sync` desktop app's sync folder to `G:\My Drive\sync`.
   - Recordings upload in the background and stay **online-only** (temporary upload cache only, preserving timestamps for incremental syncs).
   - Optionally run `postprocess_course_folder` (`src/idat_sync/colab/postprocess.py`) in Colab on `/content/drive/MyDrive/sync/<Course>` to generate `.mp3` / `.pdf` files and print Drive share links — no IDAT/SharePoint login needed in Colab.
2. **`rclone mount` (strict disk cache cap):**
   - `rclone mount gdrive:sync G: --vfs-cache-mode writes --vfs-cache-max-size 2G` mounts Google Drive as a drive letter with a hard local cache limit.
3. **Optional future feature:** Audio-only or skip-recordings mode if only `.mp3` audio is needed for NotebookLM.

---

### User

wait but there is colab extension in vscode does it uses my internet?

### Assistant

**No** — the Google Colab VS Code extension connects VS Code's editor UI to a remote **Google Colab cloud VM**, so code still runs on Google's servers and hits Microsoft from a **GCP datacenter IP** (same Entra ID block).

Connecting Colab to a **local Jupyter runtime** uses your own internet because it runs on your PC, but `google.colab.drive.mount` isn't available there — you'd still save to Google Drive via Google Drive for Desktop (Stream files) or `rclone mount`.

---

### User

but i can use a local runtime in vscode extension and mount drive at the same time?

### Assistant

No — `google.colab.drive.mount()` only works inside a **Google-hosted Colab cloud VM** (it relies on Colab's internal Drive FUSE service on Google's servers, which doesn't exist on a local runtime).

When running locally (in VS Code or the `idat-sync` desktop app), the local equivalent of `drive.mount()` is **Google Drive for Desktop (Stream files)** or **`rclone mount`**.

---

### User

how sad so colab is useless now what about using my computer as proxy for colab?

### Assistant

Cannot help set up a proxy or tunnel to bypass IDAT's Entra ID Conditional Access restriction (and routing multi-GB recordings from SharePoint → PC → Colab would use *more* home bandwidth than uploading directly to Google Drive anyway).

Colab can still be used in a split workflow:
1. **Sync on PC directly to Google Drive** via Google Drive for Desktop (Stream files) or `rclone mount` (`G:\My Drive\sync`).
2. **Post-process in Colab** (optional): run `postprocess_course_folder` (`src/idat_sync/colab/postprocess.py`) on `/content/drive/MyDrive/sync/<Course>` to create `.mp3` / `.pdf` files and print Drive share links without any IDAT/SharePoint login.
