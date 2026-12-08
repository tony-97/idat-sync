# Proposal

## Why

Downloaded `Content` items are currently saved with the local filesystem's write time instead of their remote `Content.last_modified` timestamp. Preserving the remote modification timestamp on disk makes local files match their true modification dates in file browsers and Google Drive, keeps `mtime` aligned with `classify_content`, and prevents Colab post-processing from missing regenerated outputs when an updated remote file predates an earlier post-processing run.

## What Changes

- **Preserve remote `last_modified` across all downloaders**: Update `MoodleDownloader`, `SharepointDownloader`, `StringDownloader` (via `_atomic_download`), and `RecordingDownloader` in `src/idat_sync/infrastructure/downloaders.py` so that whenever `content.last_modified > 0`, `(content.last_modified, content.last_modified)` is applied via `os.utime` to the staged file before atomic `replace`. Keep `yt-dlp`'s `"updatetime": False` so `RecordingContent` uses SharePoint's `Content.last_modified` (`time_last_modified`) rather than DASH stream headers.
- **Skip zero/non-positive timestamps and handle errors best-effort**: When `content.last_modified <= 0` (such as section summaries, `info.html`, `bibliografia.html`, or remote items without a timestamp), skip `os.utime` and leave the OS write time untouched. Do not clamp future timestamps (`> 0`). If `os.utime` raises `OSError`, `OverflowError`, or `ValueError` (e.g., Android external storage, FUSE mounts, or out-of-range server metadata), log a warning and keep the written file.
- **Mirror source `mtime` in Colab post-processing**: Update `src/idat_sync/colab/postprocess.py` so newly generated `.pdf` and `.mp3` outputs mirror `source_path`'s `mtime` (best-effort, logging a warning on `OSError`/`OverflowError`/`ValueError`), keeping `_is_stale` accurate when refreshed remote files have timestamps earlier than the previous Colab run.

## Non-Goals

- Changing `classify_content` semantics (`content.last_modified > local_mtime` stays strict with no FAT32 2-second tolerance).
- Re-downloading or retroactively re-stamping already-`Synced` local files on disk.
- Setting OS file creation/birth time or stamping `RecordingContent` with `file.time_created`.
- Adding HTTP `Last-Modified` header fallbacks or synthesizing timestamps for `last_modified <= 0` items.
- Modifying `GLOSSARY.md`, creating a new ADR, or altering `FileSystemPort`, `domain/`, `application/`, or `ui/`.

## Applicable Standards

- `backend/content-strategy-dispatch`
- `global/layer-boundaries`
- `testing/composition-and-seams`

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `course-synchronization`: Stamp `(content.last_modified, content.last_modified)` via best-effort `os.utime` on staged files before atomic `replace` across `MoodleDownloader`, `SharepointDownloader`, `StringDownloader`, and `RecordingDownloader` whenever `content.last_modified > 0`, skipping when `<= 0` and logging a warning on failure without discarding the file.
- `colab-adapter`: Mirror `source_path`'s `mtime` onto newly generated `.pdf` and `.mp3` outputs in `idat_sync.colab.postprocess` on a best-effort basis, logging a warning on timestamp failure without failing conversion.

## Impact

- `src/idat_sync/infrastructure/downloaders.py`
- `src/idat_sync/colab/postprocess.py`
- `tests/test_sync_pipeline.py`
- `tests/test_colab.py`
