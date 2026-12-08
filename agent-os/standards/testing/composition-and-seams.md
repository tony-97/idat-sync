# Composition Root & Testable Seams

Wire concrete clients, adapters, and services solely in `bootstrap.py` (`create_sync_service`, `create_auth_service`), and wire them into driving adapters at top-level entrypoints (e.g., `main.py` constructing `MainApp`). All application, domain, and adapter classes must receive collaborators via constructor injection.

```python
# Production wiring in bootstrap.py
async def create_sync_service(credentials: Credentials, config: SyncConfig) -> IDATSync:
    moodle_limiter = AsyncRateLimiter(config.request_delay)
    moodle_client = MoodleClient(
        credentials.get("token"),
        base_url=config.moodle_base_url,
        rate_limiter=moodle_limiter,
    )
    moodle_adapter = MoodleAdapter(
        moodle_client, moodle_base_url=config.moodle_base_url
    )
    ...
    return IDATSync(
        course_repository,
        download_manager,
        downloader_groups,
        file_system,
        recordings_folder_name=config.recordings_folder_name,
    )


# Seam testing with spec-constrained mocks + real domain objects
mock_gw = MagicMock(spec=CourseGateway)
repo = CourseRepository(
    course_gateway=mock_gw, recording_gateway=mock_rec, url_strategies=[mock_strat]
)
```

- **Single composition root**: Only `create_sync_service(credentials: Credentials, config: SyncConfig) -> IDATSync` and `create_auth_service(config: SyncConfig) -> AuthService` in `bootstrap.py` instantiate concrete clients, adapters, credential stores, filesystem adapters, and downloader groups from `Credentials` and `SyncConfig`.
- **Pure constructors**: `AuthService`, `CourseRepository`, `DownloadManager`, `TaskChannel`, `IDATSync`, and `*Adapter` classes must only store injected dependencies in `__init__` — never instantiate clients from raw tokens/cookies or perform network/disk I/O in `__init__`.
- **Confirmed test seams**:
  - `idat_sync.config` (`SyncConfig`, `load_config`, `is_android`, `WEBVIEW_USER_AGENT`): unit-tested directly against normalization, validation, and precedence rules.
  - `bootstrap.create_sync_service`: tested by calling the real factory with `SyncConfig` while patching only external HTTP/SDK transport (`ClientContext`).
  - `bootstrap.create_auth_service`: tested by calling the real factory with `SyncConfig` and verifying wired `MoodleTokenAdapter` (wrapping `MoodleTokenClient`), `SharepointBrowserAuth` (with platform `PyWebviewDriver` or `AndroidWebViewDriver`), and `JsonCredentialStore` attributes.
  - `*Client` tests (`MoodleClient`, `MoodleTokenClient`, `SharepointClient`): patch HTTP/SDK transport (`httpx.AsyncClient`, `ClientContext`, `HttpxTransport`, `idat_sync.infrastructure.rate_limiter.asyncio.sleep`).
  - `AsyncRateLimiter` (`src/idat_sync/infrastructure/rate_limiter.py`): unit-tested directly against end-to-start cooldown, `delay <= 0`, exception unlocking, and cancellation during sleep.
  - `SharepointBrowserAuth` tests: inject a fake `WebViewDriver` (and patch `asyncio.sleep` / native `webview` or Android JNI entrypoints only for driver adapter tests).
  - `JsonCredentialStore` tests: tested against real temporary files (`tempfile.TemporaryDirectory()` and unreadable-file `PermissionError`).
  - `*Adapter` tests (`MoodleAdapter`, `MoodleTokenAdapter`, `SharepointApiAdapter`): inject `MagicMock(spec=*Client)` and assert outputs are `domain/` dataclasses (`Course`, `CourseSection`, `CourseModule`, `RecordingContent`) or port return values, never raw dicts or SDK objects.
  - Domain seam: `ContentSyncState`, `classify_content`, `get_course_term`, `get_in_progress_course_ids`, `PathDisambiguator`, `safe_filename`, `Content.in_folder` tested purely in memory without disk I/O.
  - Application orchestration seam: `AuthService`, `CourseRepository`, `DownloadManager`, `TaskChannel`, `IDATSync` tested with fake ports and stubs.
  - UI seams: `idat_sync.ui.preferences` tested against real temp files (`tempfile.TemporaryDirectory()`); `idat_sync.ui.messages` / `idat_sync.ui.error_format`, `CourseTree`, and `WebViewBridge` (`idat_sync.ui.bridge`) tested directly in memory (with a fake `window` for `WebViewBridge`); `idat_sync.ui.platform.NativePlatformHost` (`DesktopPlatformHost` / `AndroidPlatformHost` / `create_platform_host`) tested directly across desktop/Android branches; `idat_sync.ui.js_api.JsApi` tested with fake `MainApp`/frames for loop marshaling, shutdown safety, and `browse_folder`; `MainApp`, `LoginFrame`, and `SyncFrame` tested with constructor-injected fake `AuthService`, `sync_service_factory`, `AppOptions`, `PlatformHost`, and `SyncHost` stubs (zero `create_*_service` patching).
  - Architecture boundary seam: AST inspection verifying zero forbidden imports in `domain/` and `application/`, zero `idat_sync.infrastructure` and `idat_sync.bootstrap` imports in `ui/`, zero `idat_sync.ui` imports in `bootstrap.py`, zero `idat_sync.utils` and `idat_sync.infrastructure.auth` imports (`src/idat_sync/utils.py` and `src/idat_sync/infrastructure/auth.py` removed), zero `playwright` and `tkinter` imports across `src/idat_sync/`, and `webview` isolated to `ui/app.py`, `ui/platform.py`, and `infrastructure/sharepoint_auth.py`.
