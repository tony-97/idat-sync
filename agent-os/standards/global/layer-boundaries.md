# Layer Boundaries

Organize code into four packages under `src/idat_sync/`: `domain/`, `application/`, `infrastructure/`, and `ui/`, with `bootstrap.py` providing driving-adapter-agnostic service factories wired by top-level entrypoints (e.g. `main.py`).

```
 ui/ ──► application/ ◄── infrastructure/
            │
            ▼
         domain/
            ▲
            │
   main.py (Entrypoint) ──► wires bootstrap.py factories into ui/
   bootstrap.py ──► wires application/ and infrastructure/ (zero ui/ imports)
```

- **`domain/`**: Pure dataclasses, enums, and value helpers (e.g., `Content.in_folder`, `safe_filename`, `PathDisambiguator`, `ContentSyncState`, `classify_content`, `get_course_term`). Zero imports from `application/`, `infrastructure/`, `ui/`, or third-party SDKs (`httpx`, `requests`, `office365`, `yt_dlp`, `playwright`, `webview`, `tkinter`).
- **`application/`**: Use-case orchestration (`AuthService`, `CourseRepository`, `DownloadManager`, `TaskChannel`, `IDATSync`), driven ports (`application/ports.py`: `CourseGateway`, `RecordingGateway`, `UrlContentStrategy`, `Downloader[C]`, `DownloadTask[C]`, `FileSystemPort`, `MoodleTokenPort`, `SharepointAuthPort`, `CredentialStorePort`, and typed credential shapes `Credentials`, `StorageStateData`, `CookieData`), and port-boundary exceptions (`application/exceptions.py`: `IDATSyncError`, `AuthenticationError`, `CredentialsExpiredError`, `CredentialStoreError`, `RemoteServiceError`, `FileSystemError`, re-exported from `application/ports.py`). Depends strictly on `domain/`; zero imports from `infrastructure/`, `ui/`, or third-party SDKs (`httpx`, `requests`, `office365`, `yt_dlp`, `playwright`, `webview`, `tkinter`). `task_orchestrator.py` (`TaskChannel`) has zero imports from `application/events.py` or `threading`.
- **`infrastructure/`**: Adapters and clients (`MoodleClient`, `MoodleTokenClient`, `MoodleAdapter`, `MoodleTokenAdapter`, `SharepointClient`, `SharepointApiAdapter`, `SharepointBrowserAuth`, `JsonCredentialStore`, `LocalFileSystemAdapter`, `*Downloader`) implementing application ports and translating vendor/transport/OS failures into `IDATSyncError` subclasses. All network/API transport (`httpx`, `office365` with `HttpxTransport`), vendor SDKs (`yt_dlp`, native `WebViewDriver` / `pywebview`, with `webview` isolated to `ui/app.py`, `ui/platform.py`, and `infrastructure/sharepoint_auth.py`), auth persistence, and filesystem I/O; zero `requests`, `playwright`, or `tkinter` imports across the package.
- **`ui/`**: Pure-Python UI controllers (`LoginFrame`, `SyncFrame` via `SyncHost` protocol, `CourseTree`) and `pywebview` + bundled Vite/SolidJS single-file (`src/idat_sync/ui/index.html`, per ADR-0008) event-loop glue (`MainApp`, `JsApi` in `ui/js_api.py`, `PlatformHost` / `NativePlatformHost` with `DesktopPlatformHost` & `AndroidPlatformHost` via `create_platform_host()` in `ui/platform.py`). Receives `AuthService`, `sync_service_factory`, `AppOptions`, and `PlatformHost` via constructor injection from `main.py` (never imports `idat_sync.bootstrap` or `idat_sync.infrastructure`), and uses `AuthService`, `Credentials`, and `IDATSyncError` (`CredentialsExpiredError`) from `application/`. `bootstrap.py` stays driving-adapter-agnostic (zero imports from `ui/`).
- **Filesystem boundary**: `application/` has zero direct filesystem I/O (`os`, `stat`, `rglob`, `mkdir`); all local file scanning and directory creation are delegated to `FileSystemPort` (`LocalFileSystemAdapter`).
