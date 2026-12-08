# Tasks

## 1. Downloader Remote Timestamp Preservation

- [x] 1.1 Add failing tests at the `MoodleDownloader`, `SharepointDownloader`, and `StringDownloader` seams in `tests/test_sync_pipeline.py` for stamping `(content.last_modified, content.last_modified)` on staged `.part` files before atomic `replace` when `last_modified > 0` (past and future values, verifying `classify_content` returns `ContentSyncState.SYNCED`), skipping `os.utime` when `last_modified <= 0`, and logging a warning while keeping the downloaded file when `os.utime` raises `OSError`, `OverflowError`, or `ValueError`; implement `_apply_last_modified` and pass `last_modified=content.last_modified` through `_atomic_download` in `src/idat_sync/infrastructure/downloaders.py`; verify with `python -m unittest tests.test_sync_pipeline`.
- [x] 1.2 Add failing tests at the `RecordingDownloader` seam in `tests/test_sync_pipeline.py` for stamping `RecordingContent.last_modified` onto `staged_target` before `staged_target.replace(os_target)` while keeping `"updatetime": False` in `ydl_opts`, skipping `os.utime` when `last_modified <= 0`, and logging a warning while keeping the recording when `os.utime` raises `OSError`, `OverflowError`, or `ValueError`; call `_apply_last_modified(staged_target, content.last_modified)` in `RecordingDownloader._download_sync` in `src/idat_sync/infrastructure/downloaders.py`; verify with `python -m unittest tests.test_sync_pipeline`.

## 2. Colab Post-Processing Timestamp Mirroring

- [x] 2.1 Add failing tests at the `idat_sync.colab.postprocess` seam in `tests/test_colab.py` for `html_to_pdf`, `video_to_mp3`, and `postprocess_course_folder` mirroring `source_path`'s `mtime` onto generated `.pdf` and `.mp3` outputs (including detecting staleness and regenerating when a refreshed source advances from `T1` to `T2` with `T1 < T2 < now`), and for logging a warning while keeping the generated output when `os.utime` raises `OSError`, `OverflowError`, or `ValueError`; implement `_mirror_mtime` in `src/idat_sync/colab/postprocess.py` without `print(...)` or `infrastructure/` imports; verify with `python -m unittest tests.test_colab`.

## 3. Verification

- [x] 3.1 Run the full test suite and linters (`python -m unittest`, `ruff check .`, `pylint src tests`, and `tests.test_architecture`) and confirm all checks pass with zero warnings or errors.
