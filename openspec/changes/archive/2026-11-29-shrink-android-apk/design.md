# Design

## Context

See `proposal.md` for motivation and `.scratch/shrink-android-apk/research.md` for the full forensic breakdown of the baseline `42.3 MB` debug APK (`25.16 MB` in `libpybundle.so` across 9,942 files).

Key architectural constraints established during exploration and grilling:
- `pywebview 6.2.1` uses a Kivyless Android backend (`webview/platforms/android/{__init__,app,base}.py`) that imports only `android.activity`, `android.runnable`, and `jnius` — zero `kivy` imports.
- `idat-sync` references `org.kivy.android.PythonActivity` (`sharepoint_auth.py`, `ui/app.py`), which is supplied by `python-for-android`'s `sdl2` bootstrap + `android` recipe (`depends = [('sdl3', 'sdl2', 'genericndkbuild'), 'pyjnius']`), not the `kivy` Python package.
- `android.blacklist_src` in Buildozer **replaces** p4a's default `blacklist.txt` rather than appending to it; using a custom blacklist file risks silently re-including p4a's default exclusions.
- `p4a`'s `android debug` build already strips all native `.so` binaries (`--strip=llvm-strip`) and byte-compiles `.pyc` with `-OO` (`PYTHONOPTIMIZE=2`); default `android release` does not enable R8 (`minifyEnabled` breaks `pyjnius` reflection without custom keep rules).
- `classes6.dex` (`PythonActivity`) calls `System.loadLibrary()` on `SDL2_ttf`, `SDL2_image`, `SDL2_mixer`, and `sqlite3`, so those `.so` libraries must remain untouched in `lib/arm64-v8a/`.
- No new ADR is created under `docs/adr/` because the packaging hook and `buildozer.spec` changes are trivially reversible (existing ADRs `0007` and `0008` cover the `pywebview`/frontend architecture).

## Goals / Non-Goals

**Goals:**
- Reduce the `arm64-v8a` APK from ~42.3 MB to ~23–24 MB and cut unpacked bundle files from ~9,942 to ~3,500 without native C cross-compilation recipes.
- Keep `android/p4a_hook.py` pure-stdlib (`pathlib`, `tarfile`, `zipfile`, `tempfile`, `io`), atomic, idempotent, and fully unit-tested under `tests/test_p4a_hook.py`.
- Fail fast at build time if a future `kivy/buildozer` or dependency upgrade breaks bundle layout or removes a required runtime anchor.

**Non-Goals:**
- Custom minimal `ffmpeg` local p4a recipe (Tier 2) or replacing `office365-rest-python-client` with direct `httpx` calls (Tier 3) — both documented in `.scratch/shrink-android-apk/research.md`.
- Changing CI from `buildozer android debug` to signed `android release` or `.aab`.
- Modifying any runtime application code under `src/idat_sync/`.

## Decisions

### 1. Drop `kivy` while pinning `p4a.bootstrap = sdl2` and explicit HTTP deps
- **Choice:** Remove `kivy` from `buildozer.spec` `requirements`, set `p4a.bootstrap = sdl2`, and explicitly list `requests`, `urllib3`, and `idna` alongside `charset-normalizer==3.3.2`.
- **Why:** `kivy` adds 4.61 MB compressed (10.7 MB unpacked) with zero runtime imports, but `kivy` was transitively pulling `requests` (which `office365` imports even when configured with `HttpxTransport`). Declaring `requests,urllib3,idna` explicitly prevents `ModuleNotFoundError` on launch.
- **Alternatives considered:**
  - *Keep `kivy` and prune Kivy submodules in the hook*: leaves compiled Kivy `.so` files and still wastes build time compiling Kivy.
  - *Switch to `p4a.bootstrap = webview`*: p4a's `webview` bootstrap launches its own WebView tied to a local HTTP server and conflicts with `pywebview`'s native Activity/WebView lifecycle.

### 2. Prune `libpybundle.so` inside `before_apk_assemble` instead of `android.blacklist_src`
- **Choice:** Discover `**/libpybundle.so` relative to the Gradle project working directory inside `before_apk_assemble(toolchain)` and call `prune_pybundle(bundle_path: Path)` to stream-filter the `.tar.gz` into a sibling temporary file before atomic `os.replace`.
- **Why:** Preserves p4a's built-in `blacklist.txt`, runs in the exact same hook already wired in `buildozer.spec` (`p4a.hook = android/p4a_hook.py`), supports repacking nested `_python_bundle/stdlib.zip` and injecting `_extractors.py`, and is directly unit-testable without Docker.
- **Alternatives considered:**
  - *`android.blacklist_src`*: replaces p4a's default blacklist, cannot repack `stdlib.zip`, and cannot inject a minimal `_extractors.py`.

### 3. Inject plain `_extractors.py` instead of compiling `_extractors.pyc`
- **Choice:** Drop `_extractors.pyc` and `lazy_extractors.pyc`, keep the exact transitive import closure of `SharePointIE` + `GenericIE` (`__init__`, `extractors`, `common`, `commonprotocols`, `generic`, `sharepoint`, `youtube/`), and write a 2-line plain-text `_extractors.py` (`from .generic import GenericIE` / `from .sharepoint import SharePointIE`) into the tar archive.
- **Why:** `p4a_hook.py` executes under the Docker image's host Python, which may differ in bytecode magic number from the Android target Python (3.14). A 65-byte `.py` file imports cleanly on any Python version with negligible overhead, and keeping real `GenericIE` + `youtube/` (0.39 MB compressed) avoids fragile stubbing of `generic.py`.

### 4. Subpackage-level allowlist for `office365`
- **Choice:** Retain `office365/__init__`, `office365/sharepoint/`, `office365/runtime/`, `office365/permissions/`, `office365/azure_env`, `office365/logger`, `office365/entity`, and `office365/directory/applications/app_ids` (plus `directory/__init__` and `directory/applications/__init__`), dropping all other top-level `office365/` subpackages and the rest of `office365/directory/`.
- **Why:** Cuts ~4.8 MB (~4,400 files) while leaving `office365/sharepoint/` and `office365/runtime/` untouched so minor SDK upgrades do not break internal imports.

### 5. Confirmed Modules Touched & Public Test Seams
- **Modules touched:** `buildozer.spec`, `android/p4a_hook.py`, `tests/test_p4a_hook.py`.
- **Public seams:**
  1. `android.p4a_hook.before_apk_assemble(toolchain)` — tested in a temporary directory with synthetic `src/main/AndroidManifest.xml` and `libs/arm64-v8a/libpybundle.so` (verifying manifest injection, bundle pruning, idempotency, untouched sibling `.so` files, and fail-loud `RuntimeError`).
  2. `android.p4a_hook.prune_pybundle(bundle_path: Path) -> None` — tested directly on synthetic `.tar.gz` archives covering every keep/drop rule, nested `stdlib.zip` repacking, `_extractors.py` injection, atomic replacement, and missing-anchor failure.
  3. Live dependency contract test in `tests/test_p4a_hook.py` — validates that the hook's `office365` and `yt_dlp` allowlist predicates cover every module actually imported by `SharepointClient`, `SharepointAdapter`, `SharePointIE`, and `GenericIE` in the installed environment.

## Risks / Trade-offs

- **Kivyless `sdl2` bootstrap compatibility on real Android hardware** → Mitigate by running a GitHub Actions `workflow_dispatch` build and smoke-testing app launch, Moodle/SharePoint WebView auth, course sync, and `RecordingContent` download on an Android device before tagging a release. Rollback is a 1-line revert in `buildozer.spec` (`kivy` back in `requirements`) without losing any `p4a_hook.py` savings.
- **Future `office365-rest-python-client` or `yt-dlp` upgrade adds a cross-package import** → Mitigated by the live dependency contract test in `tests/test_p4a_hook.py`, which runs in CI (`check` job) on every PR/push and fails immediately before an APK is built.
- **Future `kivy/buildozer` Docker image renames or relocates `libpybundle.so`** → Mitigated by globbing `**/libpybundle.so` and raising `RuntimeError` if zero bundles are found or if required runtime anchors are missing.
- **Corrupted archive on mid-repack failure** → Mitigated by writing to a sibling temporary file in the same directory and replacing `bundle_path` atomically only after anchor verification succeeds.
