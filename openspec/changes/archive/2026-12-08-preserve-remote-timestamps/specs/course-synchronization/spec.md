# Spec Delta

## ADDED Requirements

### Requirement: Preserve remote modification timestamps on downloaded Content
`MoodleDownloader`, `SharepointDownloader`, `StringDownloader`, and `RecordingDownloader` SHALL stamp `(content.last_modified, content.last_modified)` as `(atime, mtime)` on the staged file before atomic `replace` whenever `content.last_modified > 0` (without clamping future values), skip timestamping when `<= 0`, keep `yt-dlp` `"updatetime": False`, and warn without failing on `OSError`/`OverflowError`/`ValueError`. Verified at the `*Downloader` seams (`tests/test_sync_pipeline.py`).

#### Scenario: Stamping positive remote last_modified across all four Content downloaders
- **WHEN** `MoodleDownloader.download`, `SharepointDownloader.download`, `StringDownloader.download`, and `RecordingDownloader.download` complete for `Content` items with positive `last_modified` timestamps (both past and future values, with `RecordingContent.last_modified` coming from SharePoint `time_last_modified`)
- **THEN** each downloader stamps `(content.last_modified, content.last_modified)` onto its staged `.part` file before atomically moving it onto `content.path`, `RecordingDownloader` keeps `"updatetime": False` in `ydl_opts`, `int(Path(content.path).stat().st_mtime)` equals `content.last_modified` without clamping future timestamps or altering OS birth time, and `classify_content` against `scan_mtimes` returns `ContentSyncState.SYNCED`

#### Scenario: Skipping os.utime when last_modified is zero or negative
- **WHEN** any `*Downloader.download` completes for a `Content` item with `content.last_modified == 0` (such as a section summary, `info.html`, `bibliografia.html`, or remote item without a timestamp) or `content.last_modified < 0`
- **THEN** `os.utime` is NOT called, no HTTP `Last-Modified` header fallback is attempted, and the saved file retains its local OS write time

#### Scenario: Keeping downloaded file and logging a warning when os.utime fails
- **WHEN** `os.utime` raises `OSError`, `OverflowError`, or `ValueError` while stamping a staged file for any `*Downloader`
- **THEN** a warning is logged, the staged file is still atomically replaced onto `content.path` with its downloaded bytes intact, and `download()` succeeds without raising `FileSystemError`
