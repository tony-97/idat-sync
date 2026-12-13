# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec sharing dependency allowlists with android/p4a_hook.py."""

import os
import platform
import shutil
import sys
from pathlib import Path

from PyInstaller.utils.hooks import copy_metadata

ROOT = Path(SPECPATH).resolve()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from android import p4a_hook

is_win = sys.platform == "win32"
is_mac = sys.platform == "darwin"
target_arch = (
    "arm64" if platform.machine().lower() in {"arm64", "aarch64"} else "x64"
)

binaries: list[tuple[str, str]] = []
ffmpeg_path = os.environ.get("IDAT_FFMPEG_PATH") or shutil.which("ffmpeg")
if ffmpeg_path:
    binaries.append((ffmpeg_path, "."))
ffprobe_path = os.environ.get("IDAT_FFPROBE_PATH")
if ffprobe_path:
    binaries.append((ffprobe_path, "."))

datas: list[tuple[str, str]] = [
    ("src/idat_sync/ui/index.html", "idat_sync/ui"),
    ("src/idat_sync/ui/prerender", "idat_sync/ui/prerender"),
    ("src/idat_sync/ui/icon.png", "idat_sync/ui"),
    ("src/idat_sync/ui/icon.ico", "idat_sync/ui"),
    *copy_metadata("yt-dlp"),
]

a = Analysis(
    ["src/idat_sync/main.py"],
    pathex=["src/idat_sync"],
    binaries=binaries,
    datas=datas,
    hiddenimports=[
        "webview",
        "yt_dlp.extractor.common",
        "yt_dlp.extractor.commonprotocols",
        "yt_dlp.extractor.generic",
        "yt_dlp.extractor.sharepoint",
        "yt_dlp.postprocessor",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=list(p4a_hook.DESKTOP_EXCLUDES),
    noarchive=False,
    optimize=1,
)

stub_path = ROOT / "build" / "pyinstaller_stub" / "yt_dlp" / "extractor" / "_extractors.py"
stub_path.parent.mkdir(parents=True, exist_ok=True)
stub_path.write_bytes(p4a_hook.EXTRACTOR_REGISTRY_BYTES)

a.pure = [entry for entry in a.pure if p4a_hook.is_allowed_module(entry[0])]
a.pure.append(("yt_dlp.extractor._extractors", str(stub_path), "PYMODULE"))
a.binaries = [
    entry
    for entry in a.binaries
    if p4a_hook.is_allowed_desktop_asset(entry[0], target_arch=target_arch)
]
a.datas = [
    entry
    for entry in a.datas
    if p4a_hook.is_allowed_desktop_asset(entry[0], target_arch=target_arch)
]

pyz = PYZ(a.pure)

if is_mac:
    mac_icon = str(ROOT / "build" / "idat_sync.icns")
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="idat_sync",
        debug=False,
        bootloader_ignore_signals=False,
        strip=True,
        upx=False,
        console=False,
        icon=mac_icon if Path(mac_icon).exists() else None,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=True,
        upx=False,
        name="idat_sync",
    )
    app = BUNDLE(
        coll,
        name="idat_sync.app",
        icon=mac_icon if Path(mac_icon).exists() else None,
        bundle_identifier="pe.edu.idat.idatsync",
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name="idat_sync",
        debug=False,
        bootloader_ignore_signals=False,
        strip=not is_win,
        upx=False,
        console=False,
        icon="src/idat_sync/ui/icon.ico" if is_win else None,
    )
