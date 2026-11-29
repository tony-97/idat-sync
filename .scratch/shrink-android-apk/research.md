# Android APK Size Optimization Research & Roadmap

Captured from the `openspec-explore` + `grill-with-docs` session (2026-11-29) on `idat-sync` v1.0.0 (`arm64-v8a`, direct `.apk` distribution via GitHub Releases — no Google Play `.aab`).

---

## 1. Forensic Breakdown of Baseline APK (`idatsync-1.0.0-arm64-v8a-debug`)

Measured directly from the unzipped APK built by `.github/workflows/build_and_deploy.yml` (`kivy/buildozer android debug`, `android.archs = arm64-v8a`):

- **Total APK size:** ~42.3 MB compressed (`68.43 MB` raw inside APK)
- **`lib/arm64-v8a/libpybundle.so`:** **25.16 MB** (60% of APK; gzipped tar containing **9,942 files** / **65.40 MB** unpacked)
- **`assets/private.tar` (the entire `idat-sync` app `src/`):** **0.16 MB** (0.4% of APK)

### Top-Level APK Breakdown

| Component | Raw (MB) | Compressed (MB) | Share | Notes |
|---|---:|---:|---:|---|
| `lib/arm64-v8a/libpybundle.so` | 25.21 | 25.16 | 59.5% | Pre-compressed `.tar.gz` (`_python_bundle/`) |
| `lib/arm64-v8a/lib{av*,sw*,ffmpegbin}.so` | 15.68 | 8.06 | 19.1% | 8 FFmpeg libraries (already stripped) |
| `lib/arm64-v8a/libSDL2*.so` | 8.49 | 2.49 | 5.9% | `SDL2_ttf` 1.48, `SDL2` 0.59, `SDL2_image` 0.24, `SDL2_mixer` 0.18 |
| `lib/arm64-v8a/lib{crypto,ssl}.so` | 6.47 | 2.11 | 5.0% | OpenSSL for HTTPS |
| `lib/arm64-v8a/libpython3.14.so` | 5.77 | 1.89 | 4.5% | Core CPython 3.14 runtime |
| `classes*.dex` (6 DEX files) | 5.13 | 1.82 | 4.3% | Android/Java/AndroidX/SDL2/pywebview classes |
| `lib/arm64-v8a/libsqlite3.so` | 1.24 | 0.49 | 1.2% | Pulled by p4a `python3` recipe; loaded by `PythonActivity` |
| `assets/private.tar` | 0.16 | 0.16 | 0.4% | Application source (`src/`) |
| `res/`, `resources.arsc`, `META-INF`, `libffi`, `libmain` | 0.28 | 0.14 | 0.3% | Minimal overhead |
| **TOTAL** | **68.43** | **42.32** | **100%** | |

### FFmpeg Native Library Breakdown (`lib/arm64-v8a/`)

| Library | Raw (MB) | Compressed (MB) |
|---|---:|---:|
| `libavcodec.so` | 8.94 | 4.96 |
| `libavfilter.so` | 2.94 | 1.25 |
| `libavformat.so` | 2.32 | 1.16 |
| `libavutil.so` | 0.56 | 0.24 |
| `libswscale.so` | 0.44 | 0.22 |
| `libffmpegbin.so` | 0.35 | 0.16 |
| `libswresample.so` | 0.07 | 0.04 |
| `libavdevice.so` | 0.06 | 0.03 |
| **Total FFmpeg** | **15.68** | **8.06** |

### Inside `libpybundle.so` (25.16 MB gz / 65.40 MB unpacked / 9,942 files)

| Package / Path | Unpacked (MB) | Per-file gz (MB) | Files | Status |
|---|---:|---:|---:|---|
| `site-packages/office365` (+ `.dist-info`) | 20.07 | 8.63 | 6,961 | **#1 bloat**: `sharepoint`+`runtime` = 3.31 MB; unused Graph/Intune/etc. = 4.97 MB; `.dist-info/RECORD` = 0.35 MB |
| `_python_bundle/stdlib.zip` | 4.25 | 4.20 | 594 | Contains `pydoc_data` (0.16), `_pyrepl` (0.14), `unittest` (0.12), `pdb` (0.06), `pydoc` (0.06), `turtle` (0.05) |
| `_python_bundle/modules/` | 5.31 | 2.05 | 65 | Contains `_test*capi.so` / `_ctypes_test*.so` (0.26 MB) and CJK `_codecs_{jp,hk,cn,kr,tw}*.so` (0.37 MB) |
| `site-packages/yt_dlp` (+ `.dist-info` + `share/man`) | 12.04 | 5.95 | 1,058 | `extractor/` = 5.02 MB (975 files); core = 0.71 MB; metadata + manpage = 0.22 MB |
| `site-packages/kivy` (+ `.dist-info`) | 10.74 | 4.61 | 401 | **0 runtime imports** in `idat-sync` or `pywebview 6.2.1` |
| `site-packages/setuptools` | 3.16 | 1.35 | 347 | Build-time residue |
| `site-packages/chardet` + `650fdafa...__mypyc.so` | 2.50 | 1.22 | 55 | Duplicate of pinned `charset-normalizer==3.3.2` (0.07 MB) |
| `site-packages/webview` | 1.83 | 0.67 | 60 | Bundles **1.13 MB raw** (~0.5 MB gz) of Windows `.dll`s (`WebView2`, `WebBrowserInterop`) |
| `site-packages/tzdata` | 0.52 | 0.26 | 627 | **Required** on Android (see Section 2) |
| Remaining core deps (`jnius`, `android`, `httpx`, `httpcore`, `requests`, `urllib3`, `certifi`, `bottle`, `platformdirs`, `typing_extensions`, `idna`, `h11`, `sniffio`, `six`, `proxy_tools`) | ~4.5 | ~1.7 | ~250 | Keep |

---

## 2. Primary-Source Fact Checks (Myths & Footguns Debunked)

1. **`tzdata` MUST be kept (0.26 MB gz, not 4 MB).**
   - Android stores IANA zones in a single binary `/system/usr/share/zoneinfo/tzdata` archive that CPython's `zoneinfo.ZoneInfo("America/Lima")` (`src/idat_sync/config.py`, `src/idat_sync/infrastructure/sharepoint_adapter.py`) cannot parse. Confirmed crash without `tzdata` (commit `494f292`).
2. **`.aab` / Google Play is out of scope.**
   - Distribution is direct `.apk` sideloading via GitHub Releases.
3. **`p4a.blacklist` does not exist; `android.blacklist_src` replaces p4a's defaults.**
   - Source: `kivy/buildozer` `default.spec` (`android.blacklist_src`) and `kivy/python-for-android` `--blacklist` behavior.
   - Supplying a custom `android.blacklist_src` **replaces** p4a's built-in `blacklist.txt` rather than appending to it, risking APK growth if built-in exclusions are lost. Repacking `libpybundle.so` in `android/p4a_hook.py` preserves p4a's default blacklist intact.
4. **`PYTHONOPTIMIZE=2` / `-OO` and `.so` stripping are ALREADY active in `android debug`.**
   - Verified directly in `idatsync-1.0.0-arm64-v8a-debug`:
     - All 20 native `.so` libraries have **zero** `.debug_info`/`.debug_line`/`.symtab` sections (p4a's recipes including `ffmpeg` pass `--strip=llvm-strip`).
     - `.pyc` files inside `libpybundle.so` (`YoutubeDL.pyc`, `client_context.pyc`, `_client.pyc`) already have docstrings stripped (`-OO`, via `p4a`'s `bootstraps/common/build/build.py`).
5. **Switching `buildozer android debug` to `android release` saves ~0 MB.**
   - `p4a`'s default `build.tmpl.gradle` does not enable R8 (`minifyEnabled true` / `shrinkResources true`) because R8 strips Java classes invoked via `pyjnius` reflection unless custom ProGuard keep rules are maintained, and `classes*.dex` is only 1.82 MB total anyway.
   - `android release` is only worthwhile later when provisioning a persistent release signing keystore (`P4A_RELEASE_KEYSTORE`, etc.) for seamless in-place APK upgrades across releases.
6. **`source.exclude_dirs = tests, bin, .git, .venv, docs` saves 0 bytes.**
   - `buildozer.spec` already sets `source.dir = src` and `source.include_exts = py,png,jpg,html,jar,js,css`.
7. **Cythonizing app `.py` files increases APK size.**
   - Compiled `.so` binaries are larger than `.pyc` bytecode, and `assets/private.tar` is already only 0.16 MB.
8. **`pywebview 6.2.1` is Kivyless on Android.**
   - Verified in `webview/platforms/android/{__init__,app,base}.py`: imports only `android.activity`, `android.runnable`, `jnius`, and native Android `Choreographer`/`WebView` — zero `kivy` imports.
   - `p4a`'s `AndroidRecipe` (`recipes/android/__init__.py`) declares `depends = [('sdl3', 'sdl2', 'genericndkbuild'), 'pyjnius']` and supports `org.kivy.android.PythonActivity` under `p4a.bootstrap = sdl2` without `kivy`.
   - Note: `p4a`'s `sdl2` recipe still depends on `sdl2_ttf`, `sdl2_image`, `sdl2_mixer`, and `classes6.dex` (`PythonActivity`) calls `System.loadLibrary()` on them and `sqlite3`. Do not delete those `.so` files from `lib/arm64-v8a/` without changing the bootstrap/recipe graph.
9. **`p4a`'s `ffmpeg` recipe DOES provide the `ffmpeg` CLI executable.**
   - Source: `kivy/python-for-android` `recipes/ffmpeg/__init__.py` builds `libffmpegbin.so`, and `start.c` (`libmain.so`) symlinks `lib<name>bin.so` onto `PATH` at startup as `ffmpeg`.
   - `src/idat_sync/infrastructure/downloaders.py` uses `format_sort: ["proto:dash"]`, `format: "bestvideo+bestaudio/bestvideo"`, and `postprocessors: [{"key": "FFmpegMetadata"}]`, so `ffmpeg` is genuinely required.
10. **Runtime import closures verified against `idat-sync`:**
    - `office365`: `SharepointClient` + `SharepointAdapter` import 681 of 6,956 modules at load time, spanning `office365.{sharepoint,runtime,permissions,azure_env,logger,entity}` plus `office365.directory.applications.app_ids`, and also import `requests`, `urllib3`, `idna`, `certifi`, `charset_normalizer` (even when using `HttpxTransport`).
    - `yt_dlp`: `extractors.py` requires `_extractors.GenericIE`; `generic.py` imports `common`, `commonprotocols`, and `youtube` at top level; `sharepoint.py` imports only `common`. Keeping `{common, commonprotocols, generic, sharepoint, youtube/}` is only **0.39 MB gz** (dropping **4.63 MB gz** / ~950 extractors).

---

## 3. Three-Tier Optimization Roadmap

### Tier 1 — Implemented First (OpenSpec change: `shrink-android-apk`)
- **Target:** `~42.3 MB -> ~23–24 MB` (~44% reduction; `9,942 -> ~3,500` unpacked files)
- **Changes:**
  1. `buildozer.spec`: remove `kivy`, set `p4a.bootstrap = sdl2`, explicitly add `requests,urllib3,idna`.
  2. `android/p4a_hook.py`: extend `before_apk_assemble` with `prune_pybundle(bundle_path: Path)` to repack `libpybundle.so` atomically and idempotently:
     - Prune `office365/` to top-level allowlist (`sharepoint/`, `runtime/`, `permissions/`, `azure_env`, `logger`, `entity`, `directory/applications/app_ids`).
     - Prune `yt_dlp/extractor/` to `SharePointIE` + `GenericIE` transitive closure (`__init__`, `extractors`, `common`, `commonprotocols`, `generic`, `sharepoint`, `youtube/`), remove `lazy_extractors`, and inject a 2-line plain `_extractors.py`.
     - Strip `setuptools/`, `pkg_resources/`, `chardet/`, `*__mypyc.so`, `webview/lib/*.dll`, `webview/lib/runtimes/`, `share/man/`, and `*.dist-info/RECORD`.
     - Strip `_test*.so`, `_ctypes_test*.so`, CJK `_codecs_{jp,hk,cn,kr,tw}*.so` from `_python_bundle/modules/` and `pydoc_data/`, `_pyrepl/`, `unittest/`, `pdb.pyc`, `pydoc.pyc`, `turtle.pyc`, `doctest.pyc` from `_python_bundle/stdlib.zip`.
     - Fail loudly with `RuntimeError` if `libpybundle.so` or required runtime anchors (`sharepoint.pyc`, `_extractors.py`, `office365/sharepoint/`, `tzdata/`) are missing.
  3. `tests/test_p4a_hook.py`: unit + synthetic bundle + live dependency import contract tests.
- **Verification:** Run a GitHub Actions `workflow_dispatch` build and smoke-test launch, Moodle/SharePoint login, course sync, and recording download on a real Android device (especially verifying Kivyless `sdl2` bootstrap).

---

### Tier 2 — Future: Custom Minimal `ffmpeg` Local p4a Recipe
- **Projected additional savings:** **~5–6.5 MB** (`~23–24 MB -> ~16–18 MB`)
- **Why it works:**
  - `downloaders.py` downloads DASH streams (`proto:dash`, `bestvideo+bestaudio/bestvideo`) and runs `FFmpegMetadata` — it performs **stream-copy remuxing (`-c copy`) + metadata tagging**, NOT video/audio transcoding, video filtering, scaling, or capture-device input.
  - Current `ffmpeg` takes **8.06 MB compressed** across 8 `.so` libs (`libavcodec` 4.96 MB, `libavfilter` 1.25 MB, `libavformat` 1.16 MB, `libavutil` 0.24 MB, `libswscale` 0.22 MB, `libffmpegbin` 0.16 MB, `libswresample` 0.04 MB, `libavdevice` 0.03 MB).
- **Implementation outline for later:**
  1. Add `p4a.local_recipes = android/recipes` in `buildozer.spec`.
  2. Copy upstream `pythonforandroid/recipes/ffmpeg/__init__.py` into `android/recipes/ffmpeg/__init__.py` and customize `./configure` flags:
     - Start from `--disable-everything`, `--disable-doc`, `--disable-avdevice`, `--disable-swscale`, `--disable-postproc`, `--disable-network` (if yt-dlp downloads segments locally before invoking ffmpeg — verify first!).
     - Check whether `libavfilter` / `libswresample` can be disabled (`--disable-avfilter`, `--disable-swresample`) or if the `ffmpeg` CLI binary requires minimal `avfilter`/`swresample` linkage (often `--disable-filters --disable-encoders --disable-decoders` keeps the libs tiny even if linked, or build static `libffmpegbin.so` only with `--disable-shared --enable-static` so `libav*.so` disappear completely!).
     - Enable only the container/codec support needed by SharePoint DASH recordings + `yt-dlp`:
       - Protocols: `file`, `pipe` (and `https`/`http` only if `yt-dlp` ever delegates segment fetching)
       - Demuxers: `mov` (covers MP4/M4A/M4V/F4V/ISMV), `matroska`, `mpegts`, `aac`, `h264`, `hevc`
       - Muxers: `mp4`, `ipod` (M4A), `matroska`
       - Parsers / BSFs: `h264`, `hevc`, `aac`, `opus`, `aac_adtstoasc` (critical for MP4 muxing!)
       - Minimal decoders (if `ffmpeg` probes stream parameters): `aac`, `h264` (test whether `-c copy` + `FFmpegMetadata` works with zero decoders or needs `aac`/`h264` parsers only).
  3. **Potential bonus in Tier 2:** If `ffmpeg` is compiled as a **single static binary** renamed `libffmpegbin.so` (`--disable-shared --enable-static --enable-ffmpeg`), you eliminate all 7 separate `libav*.so`/`libsw*.so` libraries and dead code across them is LTO/GC-section eliminated (`-ffunction-sections -fdata-sections -Wl,--gc-sections`) — potentially shrinking FFmpeg from **8.06 MB down to ~1.5–2.0 MB**!
  4. **Risks to test on real SharePoint recordings:**
     - `yt-dlp` runs `ffmpeg -version` and inspects muxer/bsf capabilities; verify `FFmpegMetadata` and `FFmpegMergerPP` succeed on actual IDAT SharePoint/Teams recordings.
     - Verify `p4a`'s `PythonActivity.getLibraries()` only lists libraries declared in the local recipe's `built_libraries`.

---

### Tier 3 — Future: Replace `office365-rest-python-client` with Direct `httpx` Calls
- **Projected additional savings:** **~3.3–3.6 MB** (`~16–18 MB -> ~12–14 MB`, near the ~8–10 MB floor of Python 3.14 + OpenSSL + SDL2 + minimal FFmpeg + DEX)
- **Why it works:**
  - Even after Tier 1 pruning, `office365/sharepoint` + `office365/runtime` + `permissions` still weigh **~3.3 MB compressed** (~2,400 files), plus `requests` + `urllib3` (~0.3 MB) are only kept because `office365` imports `requests`.
  - `idat-sync` already uses `httpx` (`HttpxTransport`) and wraps all SharePoint interactions cleanly behind `SharepointClient` (`src/idat_sync/infrastructure/sharepoint_client.py`, 331 lines) and `SharepointAdapter` (`src/idat_sync/infrastructure/sharepoint_adapter.py`).
- **Implementation outline for later:**
  1. Audit the exact SharePoint REST endpoints invoked by `SharepointClient` (`_api/contextinfo`, `_api/web/GetFolderByServerRelativeUrl(...)`, `_api/web/GetFileByServerRelativeUrl(...)/$value`, `_api/search/query`, list item properties, etc.).
  2. Replace `office365` SDK calls inside `SharepointClient` with direct async/sync `httpx` REST requests carrying the existing `FedAuth`/`rtFa` cookies and `X-RequestDigest` (`FormDigestValue` from `_api/contextinfo`).
  3. Remove `office365-rest-python-client`, `requests`, `urllib3`, and `charset-normalizer` from `pyproject.toml` and `buildozer.spec` (also shrinks desktop PyInstaller binaries!).
  4. Remove the `office365` pruning rules from `android/p4a_hook.py`.
- **Bonus future items (separate from size):**
  - Persistent release signing keystore in GitHub Secrets (`P4A_RELEASE_KEYSTORE`, `android.release_artifact = apk`) so users can install new APK versions over old ones without uninstalling.
  - Investigate whether `p4a`'s `sdl2` recipe can drop `sdl2_ttf` (1.48 MB), `sdl2_image` (0.24 MB), and `sdl2_mixer` (0.18 MB) via a minimal `sdl2` local recipe (another **~1.9 MB** savings, bringing Tier 2+3 down toward ~10–12 MB).
