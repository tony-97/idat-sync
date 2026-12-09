# Design

## Context

See `proposal.md` for motivation and scope, `specs/course-synchronization/spec.md` for normative behavior, [ADR-0001](../../../docs/adr/0001-hexagonal-ports-and-adapters.md) for package boundaries (`config.py`, `bootstrap.py`, `infrastructure/downloaders.py`), and [ADR-0012](../../../docs/adr/0012-peer-driving-adapters-and-strict-composition-root.md) for Composition Root wiring.

In `yt-dlp`'s Python API, leaving `retries`, `fragment_retries`, `retry_sleep_functions`, and `concurrent_fragment_downloads` unset causes `DashSegmentsFD` / `FragmentFD` to download 1 fragment at a time and `RetryManager(None)` to execute `0` retries. On SharePoint/Teams `mediap.svc.ms` DASH streams (1,000+ ~10 KiB audio fragments and ~200 KiB video fragments), this causes ~50-minute audio crawls and immediate fragment drops on transient `Read timed out (20.0s)` and `HTTP 503` responses.

No new ADR is needed: every option here is reversible infrastructure configuration with no architectural boundary shift. No `GLOSSARY.md` edits are needed because `RecordingContent` already defines the domain concept.

## Goals / Non-Goals

**Goals:**
- Speed up DASH `RecordingContent` downloads (both audio+video and video-only recordings) via `yt-dlp`'s native `concurrent_fragment_downloads`, configurable on `SyncConfig` with default `4`.
- Recover automatically from transient `Read timed out`, `HTTP 503`/`5xx`, and `HTTP 429` fragment errors via explicit `retries`, `fragment_retries`, and cancel-aware exponential backoff while preserving `skip_unavailable_fragments: True` for permanently dead segments.
- Keep `src/idat_sync/infrastructure/downloaders.py` free of `time` imports and keep cancellation responsive during retry backoff.

**Non-Goals:**
- Custom multi-threaded video+audio download orchestration or manual FFmpeg merging.
- Direct `source` format selection changes or UI controls.
- Exposing retry counts, backoff caps, or `socket_timeout` in `SyncConfig`.

## Decisions

### 1. Native `concurrent_fragment_downloads` instead of custom video+audio thread orchestration
- **Choice**: Use `yt-dlp`'s built-in `concurrent_fragment_downloads` while keeping `"format": "bestvideo+bestaudio/bestvideo"` and `"format_sort": ["proto:dash"]` unchanged.
- **Rationale**: Under a bounded concurrency budget against SharePoint/mediap.svc.ms, parallelizing fragments natively achieves the same batch throughput as splitting video/audio into two threads while also accelerating video-only `RecordingContent` items, avoiding custom FFmpeg merge logic, avoiding `io.StringIO` cookie-cursor duplication, and preserving `_make_progress_hook` (because `FragmentFD` still emits `"finished"` once per track on the main thread after its fragment pool drains) and frozen/Android `ffmpeg_location`.
- **Alternatives considered**:
  - `extract_info(..., download=False)` + 2-thread video/audio download + manual `FFmpegMergerPP` — rejected as higher complexity for no throughput advantage over native fragment concurrency when both tracks are fragmented DASH.
  - Blind parallel `bestvideo` + `bestaudio` invocations — rejected because recordings without audio would fail the audio worker and risk either aborting video or silently swallowing real audio errors.

### 2. Setting both `retries = 5` and `fragment_retries = 5` with `skip_unavailable_fragments = True`
- **Choice**: Configure `"retries": 5`, `"fragment_retries": 5`, `"skip_unavailable_fragments": True`, and keep `yt-dlp`'s default `20.0s` socket timeout.
- **Rationale**: In `yt-dlp`, `HttpFD.real_download` retries `Read timed out` (`TransportError`) and `5xx` (`HTTP 503`) using `retries` + `retry_sleep_functions["http"]`, whereas `FragmentFD` retries `HTTP 429` and non-5xx `HTTPError` using `fragment_retries` + `retry_sleep_functions["fragment"]`. Setting both to `5` recovers transient `mediap.svc.ms` hiccups without stalling for minutes if credentials expire mid-download. Keeping `skip_unavailable_fragments: True` ensures fragment `0` remains fatal (`DashSegmentsFD` `is_fatal=lambda idx: idx == 0`) while a permanently corrupt later fragment skips cleanly after exhausting all 5 retries so the recording stays viewable.
- **Alternatives considered**:
  - `skip_unavailable_fragments: False` — rejected so a single permanently missing fragment on SharePoint does not make an entire class recording undownloadable.
  - `retries = 10` — rejected to bound total backoff time (~31s max across 5 retries vs minutes) if a session expires mid-stream.

### 3. Cancel-aware exponential backoff via `cancel_event.wait(delay)`
- **Choice**: Pass a helper `_make_retry_sleep(cancel_event)` to `retry_sleep_functions` for both `"http"` and `"fragment"`:
  ```python
  def _retry_sleep(n: int) -> float:
      delay = min(2**n, 16)
      if cancel_event.wait(delay):
          raise DownloadCancelled("Download cancelled")
      return 0.0
  ```
- **Rationale**: `RetryManager.report_retry` calls `sleep_func(n=count - 1)` (0-indexed) and only calls `time.sleep(delay)` when the returned delay is truthy. Waiting on `cancel_event.wait(delay)` and returning `0.0` sleeps `1s, 2s, 4s, 8s, 16s`, wakes immediately on task cancellation (`cancel_event.set()`), raises `DownloadCancelled` cleanly out of `RetryManager`, and preserves the spec invariant that `downloaders.py` MUST NOT import `time`.

### 4. `SyncConfig.recording_concurrent_fragments` and keyword-only `RecordingDownloader` injection
- **Choice**: Add `recording_concurrent_fragments: int = 4` to `SyncConfig` (validated via `_normalize_positive_int` and coerced in `load_config` via `_coerce_positive_int`, rejecting `bool`, floats, non-integer strings, and `<= 0` with `ValueError`), inject it from `bootstrap.create_sync_service` into `RecordingDownloader(..., *, concurrent_fragments: int = 4)` (validated with the same `int >= 1` check).
- **Rationale**: Default `4` matches browser-like concurrency safely on desktop and Android while allowing power users to tune via `config.json` or `IDAT_SYNC_RECORDING_CONCURRENT_FRAGMENTS`. Making `concurrent_fragments` keyword-only with default `4` on `RecordingDownloader` preserves existing unit test call sites while keeping `bootstrap.py` as the single Composition Root.

### 5. Touched Modules and Confirmed Public Test Seams
- **Modules touched**:
  - `src/idat_sync/config.py`
  - `src/idat_sync/bootstrap.py`
  - `src/idat_sync/infrastructure/downloaders.py`
- **Confirmed public test seams**:
  - `idat_sync.config` (`SyncConfig`, `load_config`) in `tests/test_config.py`
  - `bootstrap.create_sync_service` and `RecordingDownloader` in `tests/test_sync_pipeline.py`
  - AST import boundary in `tests/test_architecture.py` (confirming `downloaders.py` still never imports `time`)

## Risks / Trade-offs

- **[Risk] Higher fragment concurrency (`> 4`) could trigger SharePoint/mediap.svc.ms HTTP 429 throttling** → Mitigated by conservative default `4` plus `fragment_retries = 5` and exponential backoff (`1s..16s`).
- **[Risk] Prolonged network outage exhausting all 5 retries skips fragments under `skip_unavailable_fragments: True`** → Accepted trade-off so a permanently dead fragment on SharePoint does not block downloading the rest of a class recording; 5 retries across 31s already absorbs ordinary transient stalls and 503s.
- **[Risk] Mid-download `401`/`403` cookie expiration retries 5 times per fragment** → Bounded to 31s per fragment by `5` retries / `16s` cap, and cancellation aborts immediately via `cancel_event.wait`.
