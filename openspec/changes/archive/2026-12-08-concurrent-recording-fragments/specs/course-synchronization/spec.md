# Spec Delta

## ADDED Requirements

### Requirement: Configurable concurrent DASH fragment count in SyncConfig and bootstrap wiring
`SyncConfig` SHALL define `recording_concurrent_fragments: int = 4`, validated as an integer `>= 1` with no upper cap (raising `ValueError` on `bool`, floats, non-integer strings, or `<= 0`). `load_config` SHALL resolve `IDAT_SYNC_RECORDING_CONCURRENT_FRAGMENTS` > JSON > `4`, and `create_sync_service` SHALL pass `concurrent_fragments=config.recording_concurrent_fragments` to `RecordingDownloader`. Verified at `idat_sync.config` and `bootstrap.create_sync_service`.

#### Scenario: Resolving recording_concurrent_fragments across default, JSON, and environment precedence
- **WHEN** `SyncConfig()` is instantiated with defaults, or `load_config(root)` reads `{"recording_concurrent_fragments": 6}` from `config.json` with and without `IDAT_SYNC_RECORDING_CONCURRENT_FRAGMENTS="8"` (or whitespace-trimmed `" 6 "`) in the environment
- **THEN** `SyncConfig().recording_concurrent_fragments` equals `4`, the JSON-only run resolves `recording_concurrent_fragments == 6`, and the env-override run resolves `recording_concurrent_fragments == 8`

#### Scenario: Rejecting invalid recording_concurrent_fragments values in SyncConfig and load_config
- **WHEN** `SyncConfig` or `load_config` receives `recording_concurrent_fragments` set to `0`, `-1`, `True`, `False`, `2.5`, `"2.5"`, `""`, or `"abc"`
- **THEN** `SyncConfig.__post_init__` and `load_config` raise `ValueError`

#### Scenario: Forwarding recording_concurrent_fragments through create_sync_service
- **WHEN** `await create_sync_service(credentials, config=SyncConfig(recording_concurrent_fragments=8))` runs
- **THEN** the wired `RecordingDownloader` has `concurrent_fragments == 8`

### Requirement: Concurrent DASH fragment downloads in RecordingDownloader
`RecordingDownloader.__init__` SHALL accept keyword-only `concurrent_fragments: int = 4` (`int >= 1`, rejecting `bool` and `< 1` with `ValueError`). `_download_sync` SHALL set `"concurrent_fragment_downloads": self.concurrent_fragments` in `ydl_opts`, keep `"format": "bestvideo+bestaudio/bestvideo"` and `"format_sort": ["proto:dash"]` unchanged, and MUST NOT set `socket_timeout`. Verified at `RecordingDownloader`.

#### Scenario: Configuring yt-dlp concurrent fragments and preserving no-audio DASH format options
- **WHEN** `await RecordingDownloader(cookies, sharepoint_host, sharepoint_personal_host, rate_limiter, concurrent_fragments=6).download(recording)` runs (and when constructed with default `concurrent_fragments`)
- **THEN** `ydl_opts` contains `"format": "bestvideo+bestaudio/bestvideo"`, `"format_sort": ["proto:dash"]`, `"concurrent_fragment_downloads": 6` (or `4` by default), `"updatetime": False`, `"overwrites": True`, and omits `"socket_timeout"`

#### Scenario: Rejecting invalid concurrent_fragments on RecordingDownloader
- **WHEN** `RecordingDownloader` is constructed with `concurrent_fragments=0`, `concurrent_fragments=-2`, `concurrent_fragments=True`, or `concurrent_fragments=1.5`
- **THEN** `RecordingDownloader.__init__` raises `ValueError`

### Requirement: Cancel-aware fragment retries and backoff in RecordingDownloader
`RecordingDownloader._download_sync` SHALL set `"retries": 5`, `"fragment_retries": 5`, `"skip_unavailable_fragments": True`, and `"retry_sleep_functions"` for `"http"` and `"fragment"` using exponential backoff `min(2 ** n, 16)` via `cancel_event.wait(delay)` (raising `DownloadCancelled` when cancelled, returning `0.0` otherwise), and MUST NOT import `time`. Verified at `RecordingDownloader` and `tests/test_architecture.py`.

#### Scenario: Configuring yt-dlp retries, fragment_retries, and skip_unavailable_fragments
- **WHEN** `await RecordingDownloader(cookies, sharepoint_host, sharepoint_personal_host, rate_limiter).download(recording)` runs
- **THEN** `ydl_opts` contains `"retries": 5`, `"fragment_retries": 5`, `"skip_unavailable_fragments": True`, and `"retry_sleep_functions"` with callables for both `"http"` and `"fragment"`

#### Scenario: Applying exponential backoff and aborting immediately on cancellation during retry sleep
- **WHEN** the `"http"` or `"fragment"` callback in `ydl_opts["retry_sleep_functions"]` is invoked with `n=0, 1, 2, 3, 4, 5` while `cancel_event` is unset vs when `cancel_event` is set by task cancellation
- **THEN** when unset it waits on `cancel_event.wait(delay)` with exact delays `1`, `2`, `4`, `8`, `16`, `16` and returns `0.0`, and when `cancel_event` is set it wakes immediately and raises `yt_dlp.utils.DownloadCancelled` without returning `0.0`
