# Proposal

## Why

SharePoint and Teams `RecordingContent` streams are served via DASH as 1,000+ small fragments (~10 KiB audio, ~200 KiB video) from `mediap.svc.ms`. Because `RecordingDownloader` leaves `yt-dlp`'s Python API defaults unset, fragments download strictly one at a time (`concurrent_fragment_downloads=1`), causing audio tracks to crawl for ~50 minutes, and transient `Read timed out` or `HTTP 503` responses get zero retries and immediately drop fragments.

## What Changes

- Add `recording_concurrent_fragments: int = 4` to `SyncConfig` in `src/idat_sync/config.py`, configurable via `config.json` (`"recording_concurrent_fragments"`) and `IDAT_SYNC_RECORDING_CONCURRENT_FRAGMENTS`, validated as an integer `>= 1` (rejecting booleans, floats, non-integer strings, and values `< 1`).
- Forward `concurrent_fragments=config.recording_concurrent_fragments` from `create_sync_service` in `src/idat_sync/bootstrap.py` into `RecordingDownloader`.
- Add keyword-only `concurrent_fragments: int = 4` (validated `>= 1`) to `RecordingDownloader.__init__` in `src/idat_sync/infrastructure/downloaders.py` and configure `ydl_opts` with:
  - `"concurrent_fragment_downloads": self.concurrent_fragments`
  - `"retries": 5` and `"fragment_retries": 5`
  - `"skip_unavailable_fragments": True`
  - `"retry_sleep_functions": {"http": retry_sleep, "fragment": retry_sleep}` using exponential backoff `min(2 ** n, 16)` via `cancel_event.wait(delay)` so cancellation aborts immediately without importing `time`.
- Keep `"format": "bestvideo+bestaudio/bestvideo"` and `"format_sort": ["proto:dash"]` unchanged so `RecordingContent` items without audio continue downloading natively.

## Non-Goals

- Custom dual-stream parallel video/audio orchestration or manual FFmpeg merging.
- Switching format selection to direct `source` downloads.
- Adding retry counts, backoff schedules, or socket timeouts to `SyncConfig`.
- Modifying `GLOSSARY.md`, creating a new ADR, or changing UI controls or `SyncEvent` progress semantics.

## Applicable Standards

- `backend/client-adapter-acl`
- `global/layer-boundaries`
- `testing/composition-and-seams`

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `course-synchronization`: Add `recording_concurrent_fragments` to `SyncConfig` and `load_config`, wire it through `create_sync_service` into `RecordingDownloader`, and specify concurrent DASH fragment downloads with cancel-aware retry/backoff and `skip_unavailable_fragments: True` in `RecordingDownloader`.

## Impact

- `src/idat_sync/config.py`
- `src/idat_sync/bootstrap.py`
- `src/idat_sync/infrastructure/downloaders.py`
- `tests/test_config.py`
- `tests/test_sync_pipeline.py`
