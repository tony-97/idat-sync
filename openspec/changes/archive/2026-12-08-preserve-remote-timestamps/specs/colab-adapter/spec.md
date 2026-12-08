# Spec Delta

## ADDED Requirements

### Requirement: Mirror source modification timestamps on post-processed Drive outputs
`idat_sync.colab.postprocess` (`html_to_pdf`, `video_to_mp3`, and `postprocess_course_folder`) SHALL mirror `source_path`'s `mtime` onto each newly generated `.pdf` and `.mp3` output via best-effort `os.utime`, keeping `_is_stale` accurate when refreshed remote files predate an earlier run. On `OSError`/`OverflowError`/`ValueError`, it SHALL log a warning and keep the output without raising. Verified at `idat_sync.colab.postprocess` (`tests/test_colab.py`).

#### Scenario: Mirroring source mtime onto generated PDF and MP3 outputs
- **WHEN** `html_to_pdf`, `video_to_mp3`, or `postprocess_course_folder` converts a stale `.html` or `video/*` source whose `st_mtime` is an older remote timestamp (for example `T1`), and later the source is replaced with a newer remote timestamp `T2` (`T1 < T2 < now`)
- **THEN** the first conversion sets the generated `.pdf` or `.mp3` output's `mtime` to `T1` (so an unchanged re-run skips conversion), and after the source's `mtime` advances to `T2`, `_is_stale` detects `T2 > T1`, regenerates the output, and stamps its `mtime` to `T2`

#### Scenario: Keeping generated output and logging a warning when mirroring mtime fails
- **WHEN** mirroring `source_path`'s `mtime` onto a newly generated `.pdf` or `.mp3` raises `OSError`, `OverflowError`, or `ValueError`
- **THEN** a warning is logged, the generated `.pdf` or `.mp3` file remains on disk, and conversion/post-processing completes without raising
