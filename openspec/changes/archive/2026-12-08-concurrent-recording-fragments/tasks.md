# Tasks

## 1. Configurable `recording_concurrent_fragments` in `SyncConfig`

- [x] 1.1 Add failing tests in `tests/test_config.py` at the `idat_sync.config` (`SyncConfig`, `load_config`) seam verifying `recording_concurrent_fragments` defaults to `4`, obeys `IDAT_SYNC_RECORDING_CONCURRENT_FRAGMENTS` > JSON `"recording_concurrent_fragments"` > default `4` precedence (including whitespace-trimmed integer strings and uncapped values `>= 1`), and raises `ValueError` on `0`, `-1`, `True`, `False`, `2.5`, `"2.5"`, `""`, or `"abc"`; implement `recording_concurrent_fragments: int = 4` validation and coercion in `src/idat_sync/config.py`, and verify `python -m unittest tests/test_config.py -v` passes.

## 2. Concurrent DASH Fragments and Cancel-Aware Retries in `RecordingDownloader`

- [x] 2.1 Add failing tests in `tests/test_sync_pipeline.py` at the `RecordingDownloader` seam verifying keyword-only `concurrent_fragments: int = 4` (rejecting `0`, `-2`, `True`, `1.5` with `ValueError`), verifying `ydl_opts` sets `"concurrent_fragment_downloads"`, `"retries": 5`, `"fragment_retries": 5`, `"skip_unavailable_fragments": True`, keeps `"format": "bestvideo+bestaudio/bestvideo"` and `"format_sort": ["proto:dash"]`, omits `"socket_timeout"`, and wires `"http"` and `"fragment"` `"retry_sleep_functions"` callbacks that wait `1, 2, 4, 8, 16, 16` seconds via `cancel_event.wait` and return `0.0` when unset or raise `yt_dlp.utils.DownloadCancelled` immediately when cancelled; implement these options and `_make_retry_sleep` in `src/idat_sync/infrastructure/downloaders.py` without importing `time`, and verify `python -m unittest tests/test_sync_pipeline.py -v` passes.

## 3. Composition Root Wiring in `bootstrap.create_sync_service`

- [x] 3.1 Add a failing test in `tests/test_sync_pipeline.py` at the `bootstrap.create_sync_service` seam verifying `config.recording_concurrent_fragments` is forwarded to `RecordingDownloader(..., concurrent_fragments=...)`; update `create_sync_service` in `src/idat_sync/bootstrap.py`, and verify `python -m unittest tests/test_sync_pipeline.py -v` passes.

## 4. Final Verification

- [x] 4.1 Run the full test suite (`python -m unittest discover -s tests -v`), AST architecture checks (`python -m unittest tests/test_architecture.py -v`), typecheck (`mypy src tests`), lint (`ruff check src tests` and `pylint src tests`), and `openspec validate concurrent-recording-fragments --strict`, and verify all pass.
