# Mobile Platform Quirks (Android Lessons & iOS Port Checklist)

Catalog of runtime, WebView, OS integration, and packaging quirks hit during the Android port, paired with what to address up front in a future iOS port.

---

## 1. WebView & SharePoint SSO (`src/idat_sync/infrastructure/sharepoint_auth.py`)

### 1.1 Single-window limit & `PyWebViewClient` POST body stripping (`20c3cf8`, [ADR-0007](adr/0007-pywebview-and-static-astro-ui.md))
- **Android quirk:** `pywebview` rejects secondary windows on Android, and `PyWebViewClient.shouldInterceptRequest` strips HTTP POST bodies, breaking Entra ID / SharePoint form-POST SSO redirects.
- **Android fix:** Dedicated `AndroidWebViewDriver` attaches a `1x1` `View.INVISIBLE` `android.webkit.WebView` via `activity.addContentView(...)` with a plain `android.webkit.WebViewClient`.
- **iOS action:** Implement an `IOSWebViewDriver` behind `WebViewDriver` using a dedicated `WKWebView` with a standard `WKNavigationDelegate` (no custom request interceptor touching HTTPS POSTs). Verify `WKWebView` does not pause JS/CSS/rAF when hidden (if `isHidden = true` throttles animations, keep it attached to the key window at `1x1`, `alpha = 0`, `isUserInteractionEnabled = false`).

### 1.2 `pywebview` `private_mode=True` disables process-wide cookies & third-party cookies default off (`13aa385`)
- **Android quirk:** `pywebview` defaults `_state["private_mode"] = True` and calls `CookieManager.getInstance().setAcceptCookie(False)` when the main UI WebView finishes loading. Because `CookieManager` is a process-wide singleton (and third-party cookies default to `False` per `WebView` on API 21+), Entra ID served *"Your browser is currently set to block cookies"* instead of `#i0116`, causing a 180s timeout.
- **Android fix:** `AndroidWebViewDriver._create_webview_on_ui()` explicitly calls `cm.setAcceptCookie(True)` and `cm.setAcceptThirdPartyCookies(wv, True)`.
- **iOS action:** Give the auth `WKWebView` its own `WKWebsiteDataStore` (`nonPersistent()` or dedicated store) so main-UI privacy settings cannot disable auth cookies. Verify cross-site cookie handoff (`login.microsoftonline.com` → `<tenant>.sharepoint.com` → `<tenant>-my.sharepoint.com`) under WebKit ITP, and read `HttpOnly` cookies (`FedAuth`, `SPOIDCRL`, `rtFa`) via `WKHTTPCookieStore.getAllCookies` (not `document.cookie`).

### 1.3 Partial native bridge class stubs & interface casting (`c1d2731`)
- **Android quirk:** `pywebview` pre-registers partial `(True, True)` `pyjnius` `MetaJavaClass` stubs for `android.webkit.WebView` and `android.view.View` that omit `setVisibility`, `getParent`, and `View.INVISIBLE`. Also, `View.getParent()` returns `ViewParent`, which lacks `removeView`.
- **Android fix:** Load `WebView` and `View` with `autoclass(..., include_protected=False, include_private=False)` to reflect full public Java classes, and `jnius.cast("android.view.ViewGroup", parent)` before `removeView(wv)`.
- **iOS action:** When bridging Objective-C (`rubicon-objc` / `pyobjus`), verify superclass/protocol methods exist on wrapped classes and call `removeFromSuperview()` + tear down `WKWebView` on the main thread.

### 1.4 Native callback GC & UI-thread marshaling (`20c3cf8`)
- **Android quirk:** `pyjnius` can garbage-collect Python `ValueCallback` proxies before Android invokes `onReceiveValue` asynchronously, hanging `evaluateJavascript`. All `WebView` and `CookieManager` calls must run on the UI thread via `android.runnable.run_on_ui_thread`.
- **Android fix:** Keep a strong Python reference (`callback_ref`) until the `Future` resolves; marshal all WebView ops through `_run_on_ui_thread`.
- **iOS action:** Retain strong references to `WKNavigationDelegate` and `evaluateJavaScript` completion blocks until invoked, and dispatch all `WKWebView` / `WKHTTPCookieStore` calls onto the main queue (`DispatchQueue.main`).

### 1.5 Mobile User-Agent & Entra ID DOM (`20c3cf8`)
- **Android quirk:** Auth WebView sets `WEBVIEW_USER_AGENT` (mobile Chrome UA) so Entra ID renders the expected `#i0116` / `#i0118` / `#idSIButton9` / `#idDiv_SAOTCS_Proofs` / `#KmsiCheckboxField` selectors. (Also note: `PyWebViewClient` logs a harmless `Protocol not supported for custom requests` stack trace for `data:text/html;charset=utf-8;base64,` on main UI startup.)
- **iOS action:** Set `customUserAgent = WEBVIEW_USER_AGENT` on the auth `WKWebView` (or test native iOS WebKit UA against Entra ID to confirm all selectors still match).

---

## 2. UI, Filesystem & OS Integration (`src/idat_sync/ui/app.py`, `src/idat_sync/config.py`)

### 2.1 System color scheme ignored by `prefers-color-scheme` (`c833c3d`, `1c65d54`)
- **Android quirk:** Under p4a's default Activity theme, Android WebView ignores CSS `prefers-color-scheme`.
- **Android fix:** Read `Configuration.uiMode & UI_MODE_NIGHT_MASK` at startup and inject `data-theme="dark"|"light"` into `<html>` in `load_ui_html()` (one-shot at startup; no live switch until restart).
- **iOS action:** Confirm `WKWebView` honors `prefers-color-scheme` under the app's `Info.plist`, or mirror startup injection from `UITraitCollection.currentTraitCollection.userInterfaceStyle` (and hook `traitCollectionDidChange` for live updates).

### 2.2 Opening downloaded files (`1b6a369`, `android/fileprovider_manifest.xml`, `android/res/xml/file_paths.xml`)
- **Android quirk:** Android 7+ throws `FileUriExposedException` for `file://` intents; `buildozer.spec`'s `android.extra_manifest_application_arguments` did not reliably insert a `<provider>` block.
- **Android fix:** Inject `androidx.core.content.FileProvider` into `AndroidManifest.xml` via `android/p4a_hook.py` (`before_apk_assemble`), bundle `res/xml/file_paths.xml`, and launch `ACTION_VIEW` with `FLAG_GRANT_READ_URI_PERMISSION`.
- **iOS action:** Replace `open_path` with `QLPreviewController` (Quick Look), `UIDocumentInteractionController`, or `UIActivityViewController` (Share sheet) for sandboxed files.

### 2.3 Folder picker & storage root (`20c3cf8`)
- **Android quirk:** `pywebview`'s `create_file_dialog` is unsupported on Android; `pick_folder()` falls back to `$EXTERNAL_STORAGE/Download/idat-sync`.
- **iOS action:** Default to the app's `Documents/` directory (`NSDocumentDirectory`) and enable `UIFileSharingEnabled` + `LSSupportsOpeningDocumentsInPlace` in `Info.plist` so synced courses appear in the iOS Files app (or use `UIDocumentPickerViewController` with security-scoped bookmarks for external folders).

### 2.4 Platform guards & desktop-only options (`20c3cf8`, `670291c`)
- **Android quirk:** `is_android()` checks `ANDROID_ARGUMENT` / `ANDROID_BOOTLOGO`; `_icon_resource_name()` skips `webview.start(icon=...)` on Android.
- **iOS action:** Add `is_ios()` (`sys.platform == "ios"` on Python 3.13+, PEP 730) and wire `IOSWebViewDriver` in `bootstrap.py` plus iOS branches for icons, folder picking, and file opening.

---

## 3. Packaging, Dependencies & Runtime Safety (`buildozer.spec`, `android/p4a_hook.py`)

### 3.1 Missing transitive dependencies in mobile build recipes (`a6cc0ab`, `077dd24`, `494f292`, `920148f`)
- **Android quirk:** p4a recipes omit transitive deps that desktop `pip` installs automatically:
  - `anyio` — omitted by `HttpxRecipe`, causing `httpcore` `RuntimeError` during async Moodle login (`a6cc0ab`).
  - `proxy_tools` — required by `pywebview` (`077dd24`).
  - `tzdata` — Android lacks system `zoneinfo` files for `ZoneInfo("America/Lima")` (`494f292`).
  - `charset-normalizer==3.3.2` + `office365-rest-python-client>=3.3.1` + Java 17 pin in CI (`920148f`).
- **iOS action:** Audit all transitive deps explicitly in the iOS packaging manifest (`anyio`, `tzdata`, `certifi`, `httpx`, `office365-rest-python-client`, `yt-dlp`) and check C-extension / binary wheel availability (`cryptography`, `cffi`, `charset-normalizer`, `ffmpeg` static/dynamic frameworks signed for iOS).

### 3.2 Bundle pruning & archive format pitfalls (`4023eb6`, `48a7118`, `2f9f676`)
- **Android quirks:**
  - Dropping Kivy (`p4a.bootstrap = sdl2` without `kivy`) and pruning `office365` / `yt_dlp.extractor.*` / stdlib dev files / desktop DLLs shrank the APK substantially (`4023eb6`).
  - `yt_dlp` core unconditionally imports `yt_dlp.extractor.afreecatv`, `adobepass`, and `openload` at import time; pruning them broke startup (`48a7118`).
  - Android's `jtar` (`AssetExtract.java`) only parses `USTAR_FORMAT`, ignoring Python's default `PAX_FORMAT` headers and silently truncating paths > 100 bytes (`2f9f676`).
- **iOS action:** iOS does not use `jtar` bundles, but App Store signing requires every native library (`ffmpeg`, C extensions) to be properly signed `.framework`/`.dylib` artifacts (no dynamic executable downloads). If pruning `office365` or `yt_dlp` in the iOS bundle, reuse the allowlists in [p4a_hook.py](../android/p4a_hook.py) and keep the live import contract test in [test_p4a_hook.py](../tests/test_p4a_hook.py).

### 3.3 Silent exceptions in background asyncio tasks (`a6cc0ab`)
- **Android quirk:** Uncaught non-`IDATSyncError` exceptions inside `_JsApi._schedule` (`asyncio.run_coroutine_threadsafe`) vanished silently while resetting login UI state, hiding missing-dep and bridge errors on-device.
- **Android fix:** `LoginFrame.do_login` catches unexpected `Exception`, logs the traceback, and surfaces an error banner in the UI.
- **iOS action:** Preserve catch-log-and-surface handling across all scheduled coroutines (`LoginFrame`, `SyncFrame`) and ensure `config.log_file` is accessible (e.g., via Files app / export) since iOS logs are harder to grab than `adb logcat`.

---

## 4. Headless Linux & Google Colab (`src/idat_sync/infrastructure/sharepoint_auth.py`, `src/idat_sync/colab/widgets.py`)

### 4.1 `webview.create_window()` mutates `webview.windows` before `webview.start()`
- **Linux/macOS quirk:** `pywebview.create_window(...)` appends the new window to `webview.windows` immediately. Checking `if getattr(webview, "windows", None): window.hide()` *after* `create_window()` is always truthy — even in `_run_standalone_worker` before `webview.start()` has run — which raises `WebViewException('Main window failed to start')`.
- **Fix:** Check `had_windows = bool(getattr(webview, "windows", None))` *before* `webview.create_window(...)`, and only call `window.hide()` immediately for dynamic secondary windows (`if had_windows:`). The standalone worker hides its primary window inside the `webview.start(_serve, ...)` callback instead.

### 4.2 Headless Linux (`DISPLAY` unset) requires `xvfb-run` for `_SubprocessWorker`
- **Colab/headless Linux quirk:** `pywebview` with GTK/WebKit requires an X11 display; even with `xvfb` installed via `apt-get`, spawning `[sys.executable, "-m", "idat_sync.infrastructure.sharepoint_auth", ...]` directly fails without `DISPLAY`.
- **Fix:** `_SubprocessWorker.__init__` prefixes the subprocess command with `xvfb-run -a` when `sys.platform.startswith("linux")`, `DISPLAY` is unset, and `shutil.which("xvfb-run")` succeeds.

### 4.3 Colab `ipywidgets` `on_click` lifecycle & `input()` restriction (`src/idat_sync/colab/widgets.py`)
- **Colab quirks:**
  - Google Colab stops streaming widget state/output updates to the browser as soon as an `on_click` callback returns (`status: idle`), so `asyncio.create_task(...)` and detached `threading.Thread` updates sit buffered until another cell or click occurs.
  - Inside `on_click`, `input()` raises `EOFError` because Colab only allows `stdin_request` prompts during normal cell execution (`execute_request`), not inside widget `comm_msg` callbacks.
- **Fix:**
  - `render_login` is an `async def` awaited directly in Cell 2 (`await render_login(auth_service)`) using native cell `input()` and `getpass.getpass()` for username, password, and MFA code.
  - `render_course_sync` keeps the `ipywidgets` `Dropdown` + `Button` + `Output`, running `asyncio.run(...)` on a daemon worker thread while `on_click` stays active draining a `queue.Queue` on the main thread inside `with sync_output:`.

### 4.4 Colab runtime corruption from `ipywidgets` in `[project.optional-dependencies].colab`
- **Colab quirk:** Google Colab pins `ipywidgets==7.7.1`, `widgetsnbextension==3.6.10`, `traitlets==5.7.1`, and `ipython==7.34.0` (`google-colab 1.0.0 requires ipython==7.34.0`). Listing `"ipywidgets"` in `[project.optional-dependencies].colab` causes `%pip install -U "idat-sync[colab] @ ..."` to upgrade `ipywidgets` to `8.x` and `ipython` to `9.x`, breaking Colab's runtime and widget manager.
- **Fix:** Omit `ipywidgets` from `[project.optional-dependencies].colab` (keep `colab = ["moviepy", "weasyprint"]`), relying on Colab's pre-installed `ipywidgets==7.7.1` just like `google.colab` and `IPython`. Also note that `%pip install -U` may skip reinstalling newer git commits when `pyproject.toml` version stays at `1.0.0`; use `--force-reinstall --no-cache-dir` (or reset the runtime) when testing unreleased commits.

### 4.5 WebKitGTK `hidden=True` / `window.hide()` freezes Entra ID CSS/rAF slide transitions
- **Linux/Colab quirk:** Just like Windows WebView2 (`Form.Hide()`), creating a `pywebview` GTK window with `hidden=True` or calling `win.hide()` sets `document.visibilityState = 'hidden'` in WebKitGTK and pauses CSS transitions / `requestAnimationFrame`. Microsoft Entra ID's email (`#i0116`) → password (`#i0118`) slide transition never finishes, timing out after 180s on `fill #i0118`.
- **Fix:** `_create_hidden_window` and `_run_standalone_worker` cloak Linux GTK windows with `focus=False, frameless=True, shadow=False` and `_cloak_gtk_window()` (`set_opacity(0.0)`, `set_skip_taskbar_hint(True)`, `set_skip_pager_hint(True)`, `set_accept_focus(False)`) instead of `hidden=True` / `hide()`, keeping `document.visibilityState == 'visible'`.
- **IPC stdout noise quirk:** GTK/WebKitGTK/pywebview/Xvfb can emit non-JSON warnings or blank lines on stdout; `_run_standalone_worker` redirects `sys.stdout` to `sys.stderr` (keeping the original RPC handle) and `_SubprocessWorker._read_response` skips non-JSON / non-RPC lines instead of crashing with `JSONDecodeError`.
