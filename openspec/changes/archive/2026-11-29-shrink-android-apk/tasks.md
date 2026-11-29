# Tasks

## 1. Kivyless Buildozer Configuration

- [x] 1.1 Add a failing configuration test in `tests/test_p4a_hook.py` asserting `buildozer.spec` omits `kivy`, sets `p4a.bootstrap = sdl2`, retains `arm64-v8a`, `tzdata`, `ffmpeg`, and `p4a.hook = android/p4a_hook.py`, and declares `requests`, `urllib3`, `idna`, and `charset-normalizer==3.3.2`; update `buildozer.spec` to pass and verify via `python -m unittest tests/test_p4a_hook.py`

## 2. Core `prune_pybundle` Seam

- [x] 2.1 Add failing tests in `tests/test_p4a_hook.py` for `prune_pybundle(bundle_path)` covering `office365` top-level subpackage pruning (retaining `sharepoint/`, `runtime/`, `permissions/`, `azure_env`, `logger`, `entity`, `directory/applications/app_ids`) and dead bloat stripping (`setuptools/`, `pkg_resources/`, `chardet/`, `*__mypyc.so`, `webview/lib/*.dll`, `webview/lib/runtimes/`, `share/man/`, `*.dist-info/RECORD`) while preserving `tzdata/`; implement minimal `prune_pybundle` in `android/p4a_hook.py` and verify via `python -m unittest tests/test_p4a_hook.py`
- [x] 2.2 Add failing tests in `tests/test_p4a_hook.py` for `yt_dlp/extractor/` pruning (keeping `__init__`, `extractors`, `common`, `commonprotocols`, `generic`, `sharepoint`, `youtube/`, removing `lazy_extractors` and other extractors, injecting plain `_extractors.py` exporting `SharePointIE` and `GenericIE`); implement in `android/p4a_hook.py` and verify via `python -m unittest tests/test_p4a_hook.py`
- [x] 2.3 Add failing tests in `tests/test_p4a_hook.py` for `_python_bundle/modules/` pruning (`_test*.so`, `_ctypes_test*.so`, CJK `_codecs_{jp,hk,cn,kr,tw}*.so`) and nested `_python_bundle/stdlib.zip` repacking (stripping `pydoc_data/`, `_pyrepl/`, `unittest/`, `pdb.pyc`, `pydoc.pyc`, `turtle.pyc`, `doctest.pyc` while retaining `asyncio/` and `zoneinfo/`); implement in `android/p4a_hook.py` and verify via `python -m unittest tests/test_p4a_hook.py`

## 3. Pre-Assemble Hook Integration, Idempotency & Live Dependency Contract

- [x] 3.1 Add failing tests in `tests/test_p4a_hook.py` for `before_apk_assemble(toolchain)` covering `FileProvider` manifest injection, `**/libpybundle.so` discovery and atomic replacement, idempotent repeated runs, untouched sibling `.so` libraries (`libSDL2_ttf.so`, `libsqlite3.so`), and loud `RuntimeError` when `libpybundle.so` or required anchors (`sharepoint.pyc`, `_extractors.py`, `office365/sharepoint/`, `tzdata/`) are missing; wire `prune_pybundle` into `before_apk_assemble` in `android/p4a_hook.py` and verify via `python -m unittest tests/test_p4a_hook.py`
- [x] 3.2 Add live dependency contract tests in `tests/test_p4a_hook.py` verifying that the hook's `office365` and `yt_dlp` allowlist predicates cover every module imported by `SharepointClient`, `SharepointAdapter`, `SharePointIE`, and `GenericIE` in the installed Python environment, and verify via `python -m unittest tests/test_p4a_hook.py`

## 4. Verification

- [x] 4.1 Run the full test suite (`python -m unittest`), Ruff (`ruff check .`), and Pylint (`pylint src tests android`) and confirm all checks pass with zero warnings or errors

## Workflow follow-up

- Remove the temporary local `idatsync-1.0.0-arm64-v8a-debug/` folder before committing.
- Commit the change and run `/code-review` in a fresh session against `openspec/changes/shrink-android-apk`.
- Trigger a GitHub Actions `workflow_dispatch` Android build and smoke-test the resulting APK on an Android device (launch, Moodle/SharePoint login, course sync, and `RecordingContent` download) to verify Kivyless `sdl2` bootstrap and measure the final APK size before archiving.
