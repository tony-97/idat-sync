# android-packaging Specification

## Purpose

Defines the Android APK packaging contract for `idat-sync`, covering Kivyless `sdl2` Buildozer configuration, manifest `FileProvider` injection, deterministic `libpybundle.so` pruning, and fail-loud bundle integrity verification.

## Requirements

### Requirement: Kivyless sdl2 Buildozer dependency configuration
The Android packaging configuration MUST omit `kivy`, explicitly set `p4a.bootstrap = sdl2`, keep `tzdata` and `ffmpeg`, and declare `requests`, `urllib3`, and `idna` alongside `charset-normalizer==3.3.2` for `office365` runtime imports. Verified at the `buildozer.spec` packaging configuration seam.

#### Scenario: Requirements exclude Kivy and retain runtime dependencies
- **WHEN** `buildozer.spec` is parsed for the `[app]` section
- **THEN** `p4a.bootstrap` equals `sdl2`, `requirements` omits `kivy`, and `requirements` includes `python3`, `android`, `pyjnius`, `openssl`, `certifi`, `requests`, `urllib3`, `idna`, `charset-normalizer==3.3.2`, `pywebview`, `httpx`, `office365-rest-python-client>=3.3.1`, `yt-dlp`, `ffmpeg`, and `tzdata`

#### Scenario: Direct APK architecture and manifest hook preserved
- **WHEN** `buildozer.spec` is parsed for Android build settings
- **THEN** `android.archs` remains `arm64-v8a`, `p4a.hook` remains `android/p4a_hook.py`, and no Google Play `.aab` release artifact is required

### Requirement: Office365 top-level subpackage pruning
`prune_pybundle(bundle_path)` MUST remove unused top-level `office365` subpackages while retaining `office365/__init__`, `office365/sharepoint/`, `office365/runtime/`, `office365/permissions/`, `office365/azure_env`, `office365/logger`, `office365/entity`, and `office365/directory/applications/app_ids` (with parent `__init__` files). Verified at `prune_pybundle` and the live dependency import contract test in `tests/test_p4a_hook.py`.

#### Scenario: Unused Office365 subpackages are removed while SharePoint imports stay intact
- **WHEN** `prune_pybundle` runs on a `libpybundle.so` archive containing `office365/sharepoint/`, `office365/runtime/`, `office365/permissions/`, `office365/directory/applications/app_ids.pyc`, and unused subpackages such as `office365/intune/`, `office365/security/`, `office365/teams/`, and `office365/directory/users/`
- **THEN** the repacked archive drops all unused subpackages and retains every allowlisted `office365` path without modifying files inside `office365/sharepoint/` or `office365/runtime/`

#### Scenario: Live import contract covers installed Office365 runtime modules
- **WHEN** the live dependency contract test imports `SharepointClient` and `SharepointAdapter` in the installed Python environment
- **THEN** every imported `office365.*` module matches the hook's `office365` allowlist

### Requirement: yt-dlp extractor pruning and minimal registry injection
`prune_pybundle(bundle_path)` MUST prune `yt_dlp/extractor/` to the `SharePointIE` and `GenericIE` transitive closure (`__init__`, `extractors`, `common`, `commonprotocols`, `generic`, `sharepoint`, `youtube/`), remove `lazy_extractors`, and inject a plain `_extractors.py` exporting `SharePointIE` and `GenericIE`. Verified at `prune_pybundle` and the live dependency import contract test in `tests/test_p4a_hook.py`.

#### Scenario: Non-SharePoint extractors are removed and minimal _extractors.py is injected
- **WHEN** `prune_pybundle` runs on a `libpybundle.so` archive containing `yt_dlp/extractor/sharepoint.pyc`, `generic.pyc`, `common.pyc`, `commonprotocols.pyc`, `youtube/`, `lazy_extractors.pyc`, `_extractors.pyc`, and unrelated extractors such as `tiktok.pyc`
- **THEN** unrelated extractors, `lazy_extractors.pyc`, and the original `_extractors.pyc` are removed, the `SharePointIE` + `GenericIE` closure is retained, and `_python_bundle/site-packages/yt_dlp/extractor/_extractors.py` exports `SharePointIE` and `GenericIE`

#### Scenario: Live import contract covers SharePointIE and GenericIE closure
- **WHEN** the live dependency contract test traces relative imports from `yt_dlp.extractor.sharepoint` and `yt_dlp.extractor.generic`
- **THEN** every transitively required `yt_dlp.extractor` module is covered by the hook's extractor allowlist

### Requirement: Dead build, desktop, and duplicate package stripping
`prune_pybundle(bundle_path)` MUST remove build-time, desktop-only, and duplicate runtime files from `_python_bundle/site-packages/`: `setuptools/`, `pkg_resources/`, `chardet/`, `*__mypyc.so`, `webview/lib/*.dll`, `webview/lib/runtimes/`, `share/man/`, and `*.dist-info/RECORD`. Verified at the `prune_pybundle` public seam.

#### Scenario: Dead runtime bloat is stripped while required package assets remain
- **WHEN** `prune_pybundle` runs on a `libpybundle.so` archive containing `setuptools/`, `chardet/`, `650fdafa2468af73c11f__mypyc.so`, `webview/lib/Microsoft.Web.WebView2.Core.dll`, `webview/lib/runtimes/win-x64/native/WebView2Loader.dll`, `share/man/man1/yt-dlp.1`, `*.dist-info/RECORD`, and `tzdata/`
- **THEN** all listed dead entries are removed while `tzdata/`, `webview/platforms/android/`, `charset_normalizer/`, and `*.dist-info/METADATA` are preserved

### Requirement: Dev, test, and CJK stdlib pruning
`prune_pybundle(bundle_path)` MUST strip `_test*.so`, `_ctypes_test*.so`, and CJK `_codecs_{jp,hk,cn,kr,tw}*.so` from `_python_bundle/modules/`, and repack `_python_bundle/stdlib.zip` without `pydoc_data/`, `_pyrepl/`, `unittest/`, `pdb.pyc`, `pydoc.pyc`, `turtle.pyc`, or `doctest.pyc`. Verified at the `prune_pybundle` public seam.

#### Scenario: Non-production stdlib modules and C extensions are removed
- **WHEN** `prune_pybundle` runs on a `libpybundle.so` archive containing `_testcapi.cpython-314-aarch64-linux-android.so`, `_codecs_jp.cpython-314-aarch64-linux-android.so`, `unicodedata.cpython-314-aarch64-linux-android.so`, and a `stdlib.zip` with `unittest/`, `pydoc_data/`, `_pyrepl/`, `pdb.pyc`, `asyncio/`, and `zoneinfo/`
- **THEN** the test and CJK `.so` modules and dev-only `stdlib.zip` entries are removed, while `unicodedata`, `asyncio/`, and `zoneinfo/` remain intact

### Requirement: Idempotent pre-assemble hook preserving native Activity libraries
`before_apk_assemble(toolchain)` MUST inject `FileProvider` into `AndroidManifest.xml`, locate and atomically prune every `libpybundle.so` under the Gradle project directory, succeed idempotently on repeated runs, and MUST NOT delete native libraries loaded by `PythonActivity` (`libSDL2*.so`, `libsqlite3.so`). Verified at the `before_apk_assemble` public seam.

#### Scenario: Repeated execution on a cached dist directory is idempotent
- **WHEN** `before_apk_assemble` runs twice consecutively against a Gradle directory containing `src/main/AndroidManifest.xml` and `libs/arm64-v8a/libpybundle.so`
- **THEN** both invocations succeed without duplicating `<provider>` or failing on the already-pruned `libpybundle.so`, and sibling `.so` libraries such as `libSDL2_ttf.so` and `libsqlite3.so` remain untouched

### Requirement: Fail-loud bundle and runtime anchor integrity checks
The packaging hook MUST raise `RuntimeError` without corrupting the original archive if `libpybundle.so` is missing from the Gradle directory or if any required runtime anchor (`yt_dlp/extractor/sharepoint.pyc`, `yt_dlp/extractor/_extractors.py`, `office365/sharepoint/`, `tzdata/`) is absent after pruning. Verified at the `before_apk_assemble` and `prune_pybundle` public seams.

#### Scenario: Missing bundle or missing runtime anchor aborts build loudly
- **WHEN** `before_apk_assemble` runs with no `libpybundle.so` present, or `prune_pybundle` runs on a bundle lacking `tzdata/` or `yt_dlp/extractor/sharepoint.pyc`
- **THEN** a `RuntimeError` is raised identifying the missing bundle or anchor and the original archive is not left partially written
