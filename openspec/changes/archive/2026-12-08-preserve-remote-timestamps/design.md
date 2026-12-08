# Design

## Context

See `proposal.md` for motivation and scope. Per [ADR-0001](../../../docs/adr/0001-hexagonal-ports-and-adapters.md), [ADR-0006](../../../docs/adr/0006-streaming-sync-pipeline.md), and [ADR-0012](../../../docs/adr/0012-peer-driving-adapters-and-strict-composition-root.md), `infrastructure/downloaders.py` owns atomic disk writes for all four `Content` subtypes (`MoodleContent`, `SharepointContent`, `StringContent`, `RecordingContent`), `domain/sync.py` classifies items purely against `local_mtimes`, and `colab/postprocess.py` is an independent peer driving adapter with zero `infrastructure/` imports. No `GLOSSARY.md` changes or new ADRs are needed (existing terms fit and the change is easily reversible).

Applicable standards: `backend/content-strategy-dispatch`, `global/layer-boundaries`, `testing/composition-and-seams`.

## Goals / Non-Goals

**Goals:**
- Stamp `(content.last_modified, content.last_modified)` atomically onto staged files before `Path.replace` across all four downloaders whenever `content.last_modified > 0`.
- Keep `RecordingDownloader` on `yt-dlp`'s `"updatetime": False` so stamped `mtime` always comes from SharePoint's `Content.last_modified` (`time_last_modified`), never DASH stream headers or `time_created`.
- Mirror `source_path`'s `st_mtime` onto newly generated `.pdf` and `.mp3` files in `colab/postprocess.py` for both direct converter calls and `postprocess_course_folder`.
- Keep timestamp stamping strictly best-effort so OS/FUSE errors never fail a completed download or conversion.

**Non-Goals:**
- Widening `FileSystemPort` or introducing cross-package helpers between `infrastructure/` and `colab/`.
- Modifying `domain/sync.py`, `application/`, `ui/`, `bootstrap.py`, or `SharepointApiAdapter` timestamp extraction.

## Decisions

### 1. Best-effort `_apply_last_modified` on staged `.part` files in `infrastructure/downloaders.py`
- **Choice**: Add a module-private helper `_apply_last_modified(os_path: Path, last_modified: int) -> None` in `src/idat_sync/infrastructure/downloaders.py`:
  - Return immediately when `last_modified <= 0`.
  - Call `os.utime(os_path, (last_modified, last_modified))` without clamping future timestamps (`> 0`).
  - Catch `(OSError, OverflowError, ValueError)` and log via `_logger.warning(...)` without raising.
  - Extend `_atomic_download(target_path, writer, *, last_modified: int = 0)` to call `_apply_last_modified(part_path, last_modified)` **after** the `with part_path.open("wb")` block exits and **before** `part_path.replace(os_target)`. Pass `last_modified=content.last_modified` from `MoodleDownloader`, `SharepointDownloader`, and `StringDownloader`.
  - In `RecordingDownloader._download_sync`, keep `"updatetime": False` and call `_apply_last_modified(staged_target, content.last_modified)` **after** `with yt_dlp.YoutubeDL(...)` exits and **before** `staged_target.replace(os_target)`.
- **Rationale**: Stamping after closing the file handle avoids Windows handle-lock issues and ensures the final write does not overwrite `mtime`; stamping before `replace` makes the file appear at `os_target` atomically with both its final bytes and final `mtime` (verified that `Path.replace` preserves `mtime` on both Windows and POSIX). Keeping the helper private in `downloaders.py` preserves `FileSystemPort` minimality because downloaders already own atomic file I/O inside `infrastructure/`.
- **Alternatives considered**:
  - Adding `set_mtime` to `FileSystemPort`: Rejected — no `application/` class writes downloaded files, and downloaders do not take `FileSystemPort`.
  - Setting `os.utime` on `os_target` after `replace`: Rejected — creates a brief window where `os_target` is visible with local write time instead of remote `last_modified`.
  - Enabling `yt-dlp` `"updatetime": True`: Rejected — DASH stream HTTP `Last-Modified` headers can differ from SharePoint's `file.time_last_modified` and trigger infinite re-downloads (the original bug fixed in `2026-11-23-fix-ponytail-audit`).

### 2. Best-effort `_mirror_mtime` in `colab/postprocess.py`
- **Choice**: Add a module-private `_mirror_mtime(source_path: Path, output_path: Path) -> None` helper in `src/idat_sync/colab/postprocess.py` that reads `mtime = source_path.stat().st_mtime`, calls `os.utime(output_path, (mtime, mtime))`, and catches `(OSError, OverflowError, ValueError)` by logging a warning via module `_logger.warning(...)` (no `print(...)`).
  - Call `_mirror_mtime(src, out)` inside `html_to_pdf` after `write_pdf`, inside `video_to_mp3` after closing both `audio_clip` and `video_clip`, and inside `_convert_stale_outputs` after `convert_html` / `convert_video` returns when `output_path.exists()`.
- **Rationale**: Calling `_mirror_mtime` in the default converters covers direct callers (`html_to_pdf`, `video_to_mp3`), while also calling it in `_convert_stale_outputs` ensures `postprocess_course_folder` behaves identically even when custom converters are injected in tests or callers. Keeping the helper inside `colab/postprocess.py` respects `global/layer-boundaries` (ADR-0012: `colab/` MUST NOT import `infrastructure/`).
- **Alternatives considered**:
  - Sharing one helper between `infrastructure/downloaders.py` and `colab/postprocess.py`: Rejected — violates hexagonal layer boundaries (`colab/` cannot import `infrastructure/`, and `domain/` must not perform disk I/O).
  - Mirroring only inside `_convert_stale_outputs`: Rejected — direct callers of `html_to_pdf` and `video_to_mp3` would still leave outputs with generation-time `mtime`.

### 3. Preserve `classify_content` and existing synced files unchanged
- **Choice**: Keep `src/idat_sync/domain/sync.py` (`content.last_modified > local_mtime`) and `src/idat_sync/application/download_manager.py` untouched.
- **Rationale**: Already-`Synced` local files have download-time `mtime >= content.last_modified`, so they stay `Synced` without surprise re-downloads; newly downloaded files have `local_mtime == content.last_modified`, so `content.last_modified > local_mtime` is `False` (`Synced`) until a newer remote version appears.

## Risks / Trade-offs

- **[Risk] FAT32 2-second mtime truncation on USB/SD drives** → Accepted trade-off; `classify_content` stays strict `>` without artificial slack because primary targets (NTFS, ext4, APFS, Google Drive) preserve 1-second resolution.
- **[Risk] `os.utime` failing on Android external storage FUSE, Google Drive FUSE, or out-of-range server timestamps** → Both `_apply_last_modified` and `_mirror_mtime` catch `(OSError, OverflowError, ValueError)`, log a warning, and keep the written file intact.
- **[Risk] `downloaders.py` import constraints in `tests/test_architecture.py`** → Only `os` (already imported in `downloaders.py`) and `logging` (already imported in `downloaders.py`, added cleanly to `colab/postprocess.py`) are used; `time` is never imported in `downloaders.py`, and `colab/postprocess.py` stays free of `print(...)` and `infrastructure/` imports.
