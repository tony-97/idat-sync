# Proposal

## Why

The `arm64-v8a` Android APK currently weighs ~42.3 MB compressed (~68.4 MB unpacked), with 60% of the archive (`25.16 MB`, 9,942 files) sitting inside `libpybundle.so` even though the application source itself is only 0.16 MB. Because `pywebview 6.2.1` runs Kivyless on Android and `idat-sync` uses only a small slice of `office365` and `yt-dlp`, shipping unused packages, extractors, Windows DLLs, and build-time residue doubles the APK download size and slows first-launch extraction.

## What Changes

- Remove unused `kivy` from `buildozer.spec`, configure `p4a.bootstrap = sdl2`, and declare `requests`, `urllib3`, and `idna` explicitly (previously pulled transitively by `kivy` and still imported by `office365`).
- Extend `android/p4a_hook.py` (`before_apk_assemble`) with a reusable `prune_pybundle(bundle_path)` pass that atomically and idempotently repacks `libpybundle.so`:
  - Prune `office365/` to the top-level subpackages imported by `idat-sync` (`sharepoint/`, `runtime/`, `permissions/`, `azure_env`, `logger`, `entity`, `directory/applications/app_ids`).
  - Prune `yt_dlp/extractor/` to the `SharePointIE` + `GenericIE` transitive closure (`__init__`, `extractors`, `common`, `commonprotocols`, `generic`, `sharepoint`, `youtube/`), remove `lazy_extractors`, and inject a minimal `_extractors.py`.
  - Strip dead runtime bloat (`setuptools/`, `pkg_resources/`, `chardet/`, `*__mypyc.so`, `webview/lib/*.dll`, `webview/lib/runtimes/`, `share/man/`, `*.dist-info/RECORD`).
  - Strip dev/test/CJK stdlib artifacts (`_test*.so`, `_ctypes_test*.so`, CJK `_codecs_*.so` from `_python_bundle/modules/`; `pydoc_data/`, `_pyrepl/`, `unittest/`, `pdb.pyc`, `pydoc.pyc`, `turtle.pyc`, `doctest.pyc` from `_python_bundle/stdlib.zip`).
  - Fail loudly with `RuntimeError` if `libpybundle.so` or required runtime anchors (`sharepoint.pyc`, `_extractors.py`, `office365/sharepoint/`, `tzdata/`) are absent.
- Add `tests/test_p4a_hook.py` covering `before_apk_assemble`, `prune_pybundle`, and a live import contract check against the installed `office365` and `yt_dlp` packages.

## Non-Goals

- Custom minimal `ffmpeg` p4a recipe (deferred to Tier 2; see `.scratch/shrink-android-apk/research.md`).
- Replacing `office365-rest-python-client` with direct `httpx` calls (deferred to Tier 3).
- Removing `tzdata` (required on Android by `zoneinfo.ZoneInfo("America/Lima")`).
- Switching CI from `buildozer android debug` to signed `android release` or `.aab` (direct `.apk` distribution only; native `.so` stripping and `-OO` bytecode optimization are already active in debug builds).
- Deleting `libSDL2_ttf/image/mixer.so` or `libsqlite3.so` (loaded by `PythonActivity` via `System.loadLibrary`).

## Capabilities

### New Capabilities
- `android-packaging`: Buildozer/p4a Android APK packaging contract, including Kivyless `sdl2` dependency configuration, manifest `FileProvider` injection, and deterministic `libpybundle.so` pruning with fail-loud integrity checks.

### Modified Capabilities
- *(none)*

## Impact

- **Modules touched:** `buildozer.spec`, `android/p4a_hook.py`, `tests/test_p4a_hook.py`.
- **Expected outcome:** APK shrinks from ~42.3 MB to ~23–24 MB (~44% reduction) and unpacked bundle file count drops from ~9,942 to ~3,500.
- **Verification:** Unit/contract tests in `tests/test_p4a_hook.py` plus a GitHub Actions `workflow_dispatch` APK build and Android device smoke test (launch, login, sync, `RecordingContent` download).
- **Applicable `agent-os` standards (`index.yml`):** `testing/composition-and-seams`.
