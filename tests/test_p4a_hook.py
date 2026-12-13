"""Tests for Android packaging configuration and python-for-android hook."""

import ast
import configparser
import contextlib
import gzip
import importlib
import importlib.machinery
import importlib.util
import io
import shutil
import sys
import tarfile
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from unittest import mock

from android import p4a_hook

REPO_ROOT = Path(__file__).resolve().parent.parent
BUILDOZER_SPEC = REPO_ROOT / "buildozer.spec"
SITE_PACKAGES = "_python_bundle/site-packages"
_MINIMAL_ANCHORS: dict[str, bytes | None] = {
    f"{SITE_PACKAGES}/office365/sharepoint/__init__.pyc": b"x",
    f"{SITE_PACKAGES}/tzdata/zoneinfo/America/Lima": b"x",
    f"{SITE_PACKAGES}/yt_dlp/extractor/sharepoint.pyc": b"x",
}
_SAMPLE_MANIFEST = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<manifest xmlns:android="http://schemas.android.com/apk/res/android">\n'
    '    <application android:label="IDAT Sync">\n'
    "    </application>\n"
    "</manifest>\n"
)


def _make_bundle(
    bundle_path: Path,
    entries: dict[str, bytes | None],
) -> None:
    """Create a synthetic libpybundle.so tar.gz archive (None = DIRTYPE)."""
    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(bundle_path, "w:gz", format=tarfile.USTAR_FORMAT) as tar:
        for name, data in entries.items():
            info = tarfile.TarInfo(name=name)
            if data is None:
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            else:
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))


def _read_jtar_headers(bundle_path: Path) -> list[tuple[str, str]]:
    """Parse raw 512-byte USTAR headers the same way Android's jtar does."""
    headers: list[tuple[str, str]] = []
    with gzip.open(bundle_path, "rb") as stream:
        while True:
            block = stream.read(512)
            if len(block) < 512 or not any(block):
                break
            name = block[0:100].split(b"\x00", 1)[0].decode("ascii")
            size_raw = block[124:136].split(b"\x00", 1)[0].strip()
            size = int(size_raw, 8) if size_raw else 0
            linkflag = chr(block[156])
            prefix = block[345:500].split(b"\x00", 1)[0].decode("ascii")
            full_name = f"{prefix}/{name}" if prefix else name
            headers.append((linkflag, full_name))
            padded = ((size + 511) // 512) * 512
            if padded:
                stream.read(padded)
    return headers


def _read_bundle_names(bundle_path: Path) -> set[str]:
    """Return all member names inside a tar.gz archive."""
    with tarfile.open(bundle_path, "r:gz") as tar:
        return {m.name for m in tar.getmembers()}


def _build_stdlib_zip() -> bytes:
    """Create a synthetic stdlib.zip with kept and stripped entries."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for zname in (
            "asyncio/__init__.pyc",
            "zoneinfo/__init__.pyc",
            "unittest/case.pyc",
            "pydoc_data/topics.pyc",
            "_pyrepl/readline.pyc",
            "pdb.pyc",
            "pydoc.pyc",
            "turtle.pyc",
            "doctest.pyc",
        ):
            zf.writestr(zname, b"z")
    return buf.getvalue()


class TestBuildozerSpec(unittest.TestCase):
    """Verify buildozer.spec Kivyless sdl2 packaging configuration."""

    def test_kivyless_sdl2_requirements_and_settings(self) -> None:
        """buildozer.spec omits kivy, uses sdl2, and declares HTTP/runtime deps."""
        parser = configparser.ConfigParser()
        parser.read(BUILDOZER_SPEC, encoding="utf-8")
        app = parser["app"]

        assert app.get("p4a.bootstrap") == "sdl2"
        assert app.get("android.archs") == "arm64-v8a"
        assert app.get("p4a.hook") == "android/p4a_hook.py"
        assert app.get("p4a.local_recipes") == "android/recipes"

        reqs = [r.strip() for r in app["requirements"].split(",") if r.strip()]
        assert "kivy" not in reqs
        for required in (
            "python3",
            "android",
            "pyjnius",
            "openssl",
            "certifi",
            "requests",
            "urllib3",
            "idna",
            "charset-normalizer==3.3.2",
            "pywebview",
            "httpx",
            "anyio",
            "office365-rest-python-client>=3.3.1",
            "yt-dlp",
            "ffmpeg",
            "tzdata",
        ):
            assert required in reqs


class TestPrunePybundle(unittest.TestCase):
    """Verify prune_pybundle filtering rules."""

    def test_prunes_unused_office365_and_dead_bloat(self) -> None:
        """Retain allowlisted office365 and tzdata; strip dead bloat."""
        win_loader = "webview/lib/runtimes/win-x64/native/WebView2Loader.dll"
        entries: dict[str, bytes | None] = {
            **_MINIMAL_ANCHORS,
            f"{SITE_PACKAGES}/office365/__init__.pyc": b"x",
            f"{SITE_PACKAGES}/office365/sharepoint/client_context.pyc": b"x",
            f"{SITE_PACKAGES}/office365/runtime/__init__.pyc": b"x",
            f"{SITE_PACKAGES}/office365/permissions/__init__.pyc": b"x",
            f"{SITE_PACKAGES}/office365/azure_env.pyc": b"x",
            f"{SITE_PACKAGES}/office365/logger.pyc": b"x",
            f"{SITE_PACKAGES}/office365/entity.pyc": b"x",
            f"{SITE_PACKAGES}/office365/directory/__init__.pyc": b"x",
            f"{SITE_PACKAGES}/office365/directory/applications/__init__.pyc": b"x",
            f"{SITE_PACKAGES}/office365/directory/applications/app_ids.pyc": b"x",
            f"{SITE_PACKAGES}/office365/directory/users/user.pyc": b"x",
            f"{SITE_PACKAGES}/office365/intune": None,
            f"{SITE_PACKAGES}/office365/intune/device.pyc": b"x",
            f"{SITE_PACKAGES}/office365/security/alert.pyc": b"x",
            f"{SITE_PACKAGES}/office365/teams/team.pyc": b"x",
            f"{SITE_PACKAGES}/setuptools": None,
            f"{SITE_PACKAGES}/setuptools/__init__.pyc": b"x",
            f"{SITE_PACKAGES}/pkg_resources": None,
            f"{SITE_PACKAGES}/pkg_resources/__init__.pyc": b"x",
            f"{SITE_PACKAGES}/chardet": None,
            f"{SITE_PACKAGES}/chardet/__init__.pyc": b"x",
            f"{SITE_PACKAGES}/650fdafa2468af73c11f__mypyc.so": b"x",
            f"{SITE_PACKAGES}/webview/lib/Microsoft.Web.WebView2.Core.dll": b"x",
            f"{SITE_PACKAGES}/webview/lib/runtimes": None,
            f"{SITE_PACKAGES}/{win_loader}": b"x",
            f"{SITE_PACKAGES}/webview/platforms/android/app.pyc": b"x",
            f"{SITE_PACKAGES}/share/man": None,
            f"{SITE_PACKAGES}/share/man/man1/yt-dlp.1": b"x",
            f"{SITE_PACKAGES}/yt_dlp-2025.0.dist-info/RECORD": b"x",
            f"{SITE_PACKAGES}/yt_dlp-2025.0.dist-info/METADATA": b"x",
            f"{SITE_PACKAGES}/charset_normalizer/__init__.pyc": b"x",
            f"{SITE_PACKAGES}/yt_dlp/extractor/_extractors.pyc": b"x",
        }
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "libpybundle.so"
            _make_bundle(bundle, entries)
            p4a_hook.prune_pybundle(bundle)
            kept = _read_bundle_names(bundle)

        for expected in (
            f"{SITE_PACKAGES}/office365/__init__.pyc",
            f"{SITE_PACKAGES}/office365/sharepoint/client_context.pyc",
            f"{SITE_PACKAGES}/office365/runtime/__init__.pyc",
            f"{SITE_PACKAGES}/office365/permissions/__init__.pyc",
            f"{SITE_PACKAGES}/office365/azure_env.pyc",
            f"{SITE_PACKAGES}/office365/logger.pyc",
            f"{SITE_PACKAGES}/office365/entity.pyc",
            f"{SITE_PACKAGES}/office365/directory/__init__.pyc",
            f"{SITE_PACKAGES}/office365/directory/applications/__init__.pyc",
            f"{SITE_PACKAGES}/office365/directory/applications/app_ids.pyc",
            f"{SITE_PACKAGES}/webview/platforms/android/app.pyc",
            f"{SITE_PACKAGES}/yt_dlp-2025.0.dist-info/METADATA",
            f"{SITE_PACKAGES}/charset_normalizer/__init__.pyc",
            f"{SITE_PACKAGES}/tzdata/zoneinfo/America/Lima",
        ):
            assert expected in kept

        for removed in (
            f"{SITE_PACKAGES}/office365/directory/users/user.pyc",
            f"{SITE_PACKAGES}/office365/intune",
            f"{SITE_PACKAGES}/office365/intune/device.pyc",
            f"{SITE_PACKAGES}/office365/security/alert.pyc",
            f"{SITE_PACKAGES}/office365/teams/team.pyc",
            f"{SITE_PACKAGES}/setuptools",
            f"{SITE_PACKAGES}/setuptools/__init__.pyc",
            f"{SITE_PACKAGES}/pkg_resources",
            f"{SITE_PACKAGES}/pkg_resources/__init__.pyc",
            f"{SITE_PACKAGES}/chardet",
            f"{SITE_PACKAGES}/chardet/__init__.pyc",
            f"{SITE_PACKAGES}/650fdafa2468af73c11f__mypyc.so",
            f"{SITE_PACKAGES}/webview/lib/Microsoft.Web.WebView2.Core.dll",
            f"{SITE_PACKAGES}/webview/lib/runtimes",
            f"{SITE_PACKAGES}/{win_loader}",
            f"{SITE_PACKAGES}/share/man",
            f"{SITE_PACKAGES}/share/man/man1/yt-dlp.1",
            f"{SITE_PACKAGES}/yt_dlp-2025.0.dist-info/RECORD",
        ):
            assert removed not in kept

    def test_prunes_yt_dlp_extractors_and_injects_minimal_registry(self) -> None:
        """Keep SharePointIE + GenericIE closure and inject _extractors.py."""
        entries: dict[str, bytes | None] = {
            **_MINIMAL_ANCHORS,
            f"{SITE_PACKAGES}/yt_dlp/extractor/__init__.pyc": b"x",
            f"{SITE_PACKAGES}/yt_dlp/extractor/extractors.pyc": b"x",
            f"{SITE_PACKAGES}/yt_dlp/extractor/common.pyc": b"x",
            f"{SITE_PACKAGES}/yt_dlp/extractor/commonprotocols.pyc": b"x",
            f"{SITE_PACKAGES}/yt_dlp/extractor/generic.pyc": b"x",
            f"{SITE_PACKAGES}/yt_dlp/extractor/adobepass.pyc": b"x",
            f"{SITE_PACKAGES}/yt_dlp/extractor/afreecatv.pyc": b"x",
            f"{SITE_PACKAGES}/yt_dlp/extractor/openload.pyc": b"x",
            f"{SITE_PACKAGES}/yt_dlp/extractor/youtube/_base.pyc": b"x",
            f"{SITE_PACKAGES}/yt_dlp/extractor/lazy_extractors.pyc": b"x",
            f"{SITE_PACKAGES}/yt_dlp/extractor/_extractors.pyc": b"old",
            f"{SITE_PACKAGES}/yt_dlp/extractor/tiktok.pyc": b"x",
        }
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "libpybundle.so"
            _make_bundle(bundle, entries)
            p4a_hook.prune_pybundle(bundle)
            with tarfile.open(bundle, "r:gz") as tar:
                kept = {m.name for m in tar.getmembers()}
                injected = tar.extractfile(
                    f"{SITE_PACKAGES}/yt_dlp/extractor/_extractors.py"
                )
                injected_text = (
                    injected.read().decode("utf-8") if injected is not None else ""
                )

        for expected in (
            f"{SITE_PACKAGES}/yt_dlp/extractor/__init__.pyc",
            f"{SITE_PACKAGES}/yt_dlp/extractor/extractors.pyc",
            f"{SITE_PACKAGES}/yt_dlp/extractor/common.pyc",
            f"{SITE_PACKAGES}/yt_dlp/extractor/commonprotocols.pyc",
            f"{SITE_PACKAGES}/yt_dlp/extractor/generic.pyc",
            f"{SITE_PACKAGES}/yt_dlp/extractor/sharepoint.pyc",
            f"{SITE_PACKAGES}/yt_dlp/extractor/adobepass.pyc",
            f"{SITE_PACKAGES}/yt_dlp/extractor/afreecatv.pyc",
            f"{SITE_PACKAGES}/yt_dlp/extractor/openload.pyc",
            f"{SITE_PACKAGES}/yt_dlp/extractor/youtube/_base.pyc",
            f"{SITE_PACKAGES}/yt_dlp/extractor/_extractors.py",
        ):
            assert expected in kept

        for removed in (
            f"{SITE_PACKAGES}/yt_dlp/extractor/lazy_extractors.pyc",
            f"{SITE_PACKAGES}/yt_dlp/extractor/_extractors.pyc",
            f"{SITE_PACKAGES}/yt_dlp/extractor/tiktok.pyc",
        ):
            assert removed not in kept

        assert "SharePointIE" in injected_text
        assert "GenericIE" in injected_text

    def test_prunes_modules_and_repacks_stdlib_zip(self) -> None:
        """Strip test/CJK .so modules and dev-only entries from stdlib.zip."""
        abi = "cpython-314-aarch64-linux-android.so"
        entries: dict[str, bytes | None] = {
            **_MINIMAL_ANCHORS,
            f"_python_bundle/modules/_testcapi.{abi}": b"x",
            f"_python_bundle/modules/_ctypes_test.{abi}": b"x",
            f"_python_bundle/modules/_codecs_jp.{abi}": b"x",
            f"_python_bundle/modules/_codecs_kr.{abi}": b"x",
            f"_python_bundle/modules/unicodedata.{abi}": b"x",
            "_python_bundle/stdlib.zip": _build_stdlib_zip(),
        }
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "libpybundle.so"
            _make_bundle(bundle, entries)
            p4a_hook.prune_pybundle(bundle)
            with tarfile.open(bundle, "r:gz") as tar:
                kept = {m.name for m in tar.getmembers()}
                stdlib_member = tar.extractfile("_python_bundle/stdlib.zip")
                assert stdlib_member is not None
                with zipfile.ZipFile(io.BytesIO(stdlib_member.read()), "r") as zf:
                    stdlib_kept = set(zf.namelist())

        assert f"_python_bundle/modules/unicodedata.{abi}" in kept
        for removed_mod in (
            f"_python_bundle/modules/_testcapi.{abi}",
            f"_python_bundle/modules/_ctypes_test.{abi}",
            f"_python_bundle/modules/_codecs_jp.{abi}",
            f"_python_bundle/modules/_codecs_kr.{abi}",
        ):
            assert removed_mod not in kept

        assert "asyncio/__init__.pyc" in stdlib_kept
        assert "zoneinfo/__init__.pyc" in stdlib_kept
        for removed_std in (
            "unittest/case.pyc",
            "pydoc_data/topics.pyc",
            "_pyrepl/readline.pyc",
            "pdb.pyc",
            "pydoc.pyc",
            "turtle.pyc",
            "doctest.pyc",
        ):
            assert removed_std not in stdlib_kept

    def test_missing_runtime_anchor_raises_and_preserves_original(self) -> None:
        """Raise RuntimeError without overwriting original when anchor is missing."""
        entries: dict[str, bytes | None] = {
            f"{SITE_PACKAGES}/office365/sharepoint/__init__.pyc": b"x",
            f"{SITE_PACKAGES}/yt_dlp/extractor/sharepoint.pyc": b"x",
        }
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "libpybundle.so"
            _make_bundle(bundle, entries)
            original_bytes = bundle.read_bytes()
            with self.assertRaisesRegex(RuntimeError, "tzdata/"):
                p4a_hook.prune_pybundle(bundle)
            assert bundle.read_bytes() == original_bytes

    def test_preserves_ustar_format_for_paths_over_100_bytes(self) -> None:
        """Emit USTAR headers without PAX records so Android jtar keeps long paths."""
        long_path = (
            f"{SITE_PACKAGES}/office365/sharepoint/permissions/roles/definitions/"
            "creation_information.pyc"
        )
        assert len(long_path) > 100
        entries: dict[str, bytes | None] = {**_MINIMAL_ANCHORS, long_path: b"x"}
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "libpybundle.so"
            _make_bundle(bundle, entries)
            p4a_hook.prune_pybundle(bundle)
            headers = _read_jtar_headers(bundle)

        assert all(flag not in ("x", "g", "L", "K") for flag, _ in headers)
        assert long_path in {name for _, name in headers}


class TestBeforeApkAssemble(unittest.TestCase):
    """Verify before_apk_assemble manifest injection, pruning, and errors."""

    def test_injects_manifest_prunes_idempotently_and_keeps_native_libs(self) -> None:
        """Repeated runs emit valid XML, keep sibling .so libs, and prune bundle."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = root / "src/main/AndroidManifest.xml"
            manifest.parent.mkdir(parents=True, exist_ok=True)
            manifest.write_text(_SAMPLE_MANIFEST, encoding="utf-8")
            libs = root / "libs/arm64-v8a"
            libs.mkdir(parents=True, exist_ok=True)
            sdl_so = libs / "libSDL2_ttf.so"
            sqlite_so = libs / "libsqlite3.so"
            sdl_so.write_bytes(b"sdl-ttf")
            sqlite_so.write_bytes(b"sqlite3")

            bundle = libs / "libpybundle.so"
            _make_bundle(
                bundle,
                {
                    **_MINIMAL_ANCHORS,
                    f"{SITE_PACKAGES}/office365/intune/device.pyc": b"x",
                    f"{SITE_PACKAGES}/yt_dlp/extractor/tiktok.pyc": b"x",
                },
            )

            with contextlib.chdir(root):
                p4a_hook.before_apk_assemble(object())
                p4a_hook.before_apk_assemble(object())

            parsed = ET.fromstring(manifest.read_text(encoding="utf-8"))  # noqa: S314
            providers = parsed.findall("./application/provider")
            assert len(providers) == 1
            ns = "{http://schemas.android.com/apk/res/android}"
            assert (
                providers[0].attrib[f"{ns}name"] == "androidx.core.content.FileProvider"
            )
            assert (
                providers[0].attrib[f"{ns}authorities"]
                == "${applicationId}.fileprovider"
            )
            assert sdl_so.read_bytes() == b"sdl-ttf"
            assert sqlite_so.read_bytes() == b"sqlite3"
            kept = _read_bundle_names(bundle)
            assert f"{SITE_PACKAGES}/yt_dlp/extractor/_extractors.py" in kept
            assert f"{SITE_PACKAGES}/office365/intune/device.pyc" not in kept
            assert f"{SITE_PACKAGES}/yt_dlp/extractor/tiktok.pyc" not in kept

    def test_missing_libpybundle_raises_runtime_error(self) -> None:
        """Fail loudly if no libpybundle.so is found under Gradle dir."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = root / "src/main/AndroidManifest.xml"
            manifest.parent.mkdir(parents=True, exist_ok=True)
            manifest.write_text(
                "<manifest><application></application></manifest>",
                encoding="utf-8",
            )
            with (
                contextlib.chdir(root),
                self.assertRaisesRegex(RuntimeError, "libpybundle.so"),
            ):
                p4a_hook.before_apk_assemble(object())


def _is_extractor_name(name: str) -> bool:
    """Return whether a module name belongs to yt_dlp.extractor."""
    return name == "yt_dlp.extractor" or name.startswith("yt_dlp.extractor.")


def _find_spec_safe(name: str) -> importlib.machinery.ModuleSpec | None:
    """Resolve a module spec, returning None when a parent is not a package."""
    try:
        return importlib.util.find_spec(name)
    except ModuleNotFoundError:
        return None


def _collect_extractor_imports(spec: importlib.machinery.ModuleSpec) -> list[str]:
    """Return yt_dlp.extractor.* module candidates imported by spec."""
    assert spec.origin is not None
    tree = ast.parse(Path(spec.origin).read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(
                alias.name for alias in node.names if _is_extractor_name(alias.name)
            )
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                rel = "." * node.level + (node.module or "")
                target = importlib.util.resolve_name(rel, spec.parent or "")
            else:
                target = node.module or ""
            if _is_extractor_name(target):
                found.append(target)
                found.extend(
                    f"{target}.{alias.name}"
                    for alias in node.names
                    if alias.name != "*"
                )
    return found


_EXTRACTOR_REGISTRY_MODULES = frozenset(
    {
        "yt_dlp.extractor",
        "yt_dlp.extractor.extractors",
        "yt_dlp.extractor._extractors",
        "yt_dlp.extractor.lazy_extractors",
    }
)


def _collect_yt_dlp_core_extractor_seeds() -> list[str]:
    """Return yt_dlp.extractor.* modules imported directly by yt_dlp core."""
    yt_dlp_spec = importlib.util.find_spec("yt_dlp")
    assert yt_dlp_spec is not None
    assert yt_dlp_spec.origin is not None
    root = Path(yt_dlp_spec.origin).parent
    seeds: list[str] = []
    for py_path in sorted(root.rglob("*.py")):
        rel = py_path.relative_to(root)
        if rel.parts[0] == "extractor":
            continue
        mod_parts = list(rel.with_suffix("").parts)
        if mod_parts[-1] == "__init__":
            mod_parts.pop()
        mod_name = ".".join(["yt_dlp", *mod_parts])
        spec = _find_spec_safe(mod_name)
        if spec is None or spec.origin is None:
            continue
        seeds.extend(
            target
            for target in _collect_extractor_imports(spec)
            if target not in _EXTRACTOR_REGISTRY_MODULES
        )
    return seeds


def _trace_yt_dlp_extractor_closure(seeds: tuple[str, ...]) -> set[str]:
    """Trace transitive yt_dlp.extractor.* imports from seed modules via AST."""
    visited: set[str] = set()
    queue = list(seeds)
    while queue:
        mod = queue.pop()
        if mod in visited or mod in _EXTRACTOR_REGISTRY_MODULES:
            continue
        spec = _find_spec_safe(mod)
        if spec is None or spec.origin is None or not spec.origin.endswith(".py"):
            continue
        visited.add(mod)
        queue.extend(
            target
            for target in _collect_extractor_imports(spec)
            if target not in visited and target not in _EXTRACTOR_REGISTRY_MODULES
        )
    return visited


def _collect_office365_runtime_imports(
    spec: importlib.machinery.ModuleSpec,
) -> list[str]:
    """Return non-TYPE_CHECKING office365.* imports in ``spec``."""
    assert spec.origin is not None
    tree = ast.parse(Path(spec.origin).read_text(encoding="utf-8"))
    found: list[str] = []
    for top in tree.body:
        if isinstance(top, ast.If) and (
            (isinstance(top.test, ast.Name) and top.test.id == "TYPE_CHECKING")
            or (
                isinstance(top.test, ast.Attribute) and top.test.attr == "TYPE_CHECKING"
            )
        ):
            continue
        for node in ast.walk(top):
            if isinstance(node, ast.Import):
                found.extend(
                    alias.name
                    for alias in node.names
                    if alias.name == "office365" or alias.name.startswith("office365.")
                )
            elif isinstance(node, ast.ImportFrom):
                if node.level:
                    rel = "." * node.level + (node.module or "")
                    target = importlib.util.resolve_name(rel, spec.parent or "")
                else:
                    target = node.module or ""
                if target == "office365" or target.startswith("office365."):
                    found.append(target)
                    found.extend(
                        f"{target}.{alias.name}"
                        for alias in node.names
                        if alias.name != "*"
                        and _find_spec_safe(f"{target}.{alias.name}") is not None
                    )
    return found


def _trace_office365_runtime_closure() -> set[str]:
    """Trace transitive runtime office365.* imports from office365.runtime.*."""
    runtime_spec = importlib.util.find_spec("office365.runtime")
    assert runtime_spec is not None
    assert runtime_spec.origin is not None
    root = Path(runtime_spec.origin).parent
    queue: list[str] = []
    for py_path in sorted(root.rglob("*.py")):
        parts = list(py_path.relative_to(root).with_suffix("").parts)
        if parts[-1] == "__init__":
            parts.pop()
        queue.append(".".join(["office365", "runtime", *parts]))

    visited: set[str] = set()
    while queue:
        mod = queue.pop()
        if mod in visited:
            continue
        spec = _find_spec_safe(mod)
        if spec is None or spec.origin is None or not spec.origin.endswith(".py"):
            continue
        visited.add(mod)
        mod_parts = mod.split(".")
        queue.extend(
            ".".join(mod_parts[:i])
            for i in range(1, len(mod_parts))
            if ".".join(mod_parts[:i]) not in visited
        )
        queue.extend(
            target
            for target in _collect_office365_runtime_imports(spec)
            if target not in visited
        )
    return visited


class TestLiveDependencyContract(unittest.TestCase):
    """Verify hook allowlists cover installed office365 and yt_dlp imports."""

    def test_office365_allowlist_covers_sharepoint_imports(self) -> None:
        """Every office365.* module imported by SharePoint classes is allowlisted."""
        importlib.import_module("idat_sync.infrastructure.sharepoint_client")
        importlib.import_module("idat_sync.infrastructure.sharepoint_adapter")
        imported = [
            name
            for name, mod in sys.modules.items()
            if mod is not None
            and (name == "office365" or name.startswith("office365."))
        ]
        assert imported
        disallowed = [
            name for name in imported if not p4a_hook.is_allowed_office365_module(name)
        ]
        assert disallowed == []

    def test_office365_allowlist_covers_runtime_lazy_imports(self) -> None:
        """Lazy office365.* imports inside office365.runtime.* are allowlisted."""
        closure = _trace_office365_runtime_closure()
        assert "office365.onedrive.internal.paths.url" in closure
        assert "office365.onedrive.internal.paths.root" in closure
        disallowed = [
            mod
            for mod in sorted(closure)
            if not p4a_hook.is_allowed_office365_module(mod)
        ]
        assert disallowed == []

    def test_yt_dlp_allowlist_covers_core_and_sharepoint_closure(self) -> None:
        """Transitive yt_dlp.extractor imports of core + SharePoint/Generic pass."""
        core_seeds = _collect_yt_dlp_core_extractor_seeds()
        closure = _trace_yt_dlp_extractor_closure(
            ("yt_dlp.extractor.sharepoint", "yt_dlp.extractor.generic", *core_seeds)
        )
        assert "yt_dlp.extractor.sharepoint" in closure
        assert "yt_dlp.extractor.generic" in closure
        assert any(mod.startswith("yt_dlp.extractor.youtube.") for mod in closure)
        disallowed = [
            mod
            for mod in sorted(closure)
            if not p4a_hook.is_allowed_yt_dlp_extractor_module(mod)
        ]
        assert disallowed == []

    def test_desktop_asset_filter_keeps_pywebview_edgechromium_assets(self) -> None:
        """Filtered webview/lib resolves every asset edgechromium.py requests."""
        webview_util = importlib.import_module("webview.util")
        assert webview_util.__file__ is not None
        src_lib = Path(webview_util.__file__).parent / "lib"
        with tempfile.TemporaryDirectory() as tmp:
            dst_root = Path(tmp) / "webview"
            dst_lib = dst_root / "lib"
            for src_file in src_lib.rglob("*"):
                if not src_file.is_file():
                    continue
                rel = src_file.relative_to(src_lib).as_posix()
                if not p4a_hook.is_allowed_desktop_asset(
                    f"webview/lib/{rel}", target_arch="x64"
                ):
                    continue
                out_file = dst_lib / rel
                out_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_file, out_file)

            with mock.patch.object(webview_util, "__file__", str(dst_root / "util.py")):
                for asset in (
                    "Microsoft.Web.WebView2.Core.dll",
                    "Microsoft.Web.WebView2.WinForms.dll",
                    "win-arm64",
                    "win-x64",
                    "win-x86",
                ):
                    assert Path(webview_util.interop_dll_path(asset)).exists()


class TestFFmpegLocalRecipe(unittest.TestCase):
    """Verify local p4a ffmpeg recipe restores --disable-everything."""

    def test_patch_configure_args_prepends_disable_everything_and_extras(self) -> None:
        """Restores --disable-everything first and adds metadata/remux flags."""
        mod = importlib.import_module("android.recipes.ffmpeg")
        patched = mod.patch_configure_args(("--enable-jni", "--enable-small"))
        assert patched[0] == "--disable-everything"
        assert "--enable-jni" in patched
        assert "--enable-demuxer=ffmetadata,matroska" in patched
        assert "--enable-muxer=ffmetadata,matroska" in patched
        assert "--enable-bsf=aac_adtstoasc" in patched

    def test_patch_configure_args_does_not_duplicate_disable_everything(self) -> None:
        """Keep a single --disable-everything if upstream p4a already passes it."""
        mod = importlib.import_module("android.recipes.ffmpeg")
        patched = mod.patch_configure_args(("--disable-everything", "--enable-jni"))
        assert patched.count("--disable-everything") == 1


class TestSharedDesktopPruning(unittest.TestCase):
    """Verify shared allowlists and desktop asset filters used by idat_sync.spec."""

    def test_is_allowed_module_filters_office365_and_yt_dlp(self) -> None:
        """Allow non-pruned packages and allowlisted modules; reject unused ones."""
        assert p4a_hook.is_allowed_module("httpx")
        assert p4a_hook.is_allowed_module("office365.sharepoint.client_context")
        assert p4a_hook.is_allowed_module("yt_dlp.extractor.sharepoint")
        assert not p4a_hook.is_allowed_module("office365.intune.device")
        assert not p4a_hook.is_allowed_module("yt_dlp.extractor.tiktok")

    def test_is_allowed_desktop_asset_drops_android_and_foreign_arch(self) -> None:
        """Drop android jar and foreign WebBrowserInterop; keep win-* runtimes."""
        assert not p4a_hook.is_allowed_desktop_asset(
            "webview/lib/pywebview-android.jar", target_arch="x64"
        )
        assert not p4a_hook.is_allowed_desktop_asset(
            "webview/lib/WebBrowserInterop.x86.dll", target_arch="x64"
        )
        for arch in ("win-arm64", "win-x64", "win-x86"):
            assert p4a_hook.is_allowed_desktop_asset(
                f"webview/lib/runtimes/{arch}/native/WebView2Loader.dll",
                target_arch="x64",
            )
        assert p4a_hook.is_allowed_desktop_asset(
            "idat_sync/ui/index.html", target_arch="x64"
        )

    def test_idat_sync_spec_is_valid_python_and_uses_p4a_hook(self) -> None:
        """idat_sync.spec parses cleanly and imports shared pruning from p4a_hook."""
        spec_path = REPO_ROOT / "idat_sync.spec"
        source = spec_path.read_text(encoding="utf-8")
        ast.parse(source, filename=str(spec_path))
        assert "p4a_hook" in source


if __name__ == "__main__":
    unittest.main()
