"""Buildozer/p4a hook for AndroidManifest FileProvider and libpybundle.so pruning."""

import io
import os
import tarfile
import tempfile
import zipfile
from pathlib import Path

MANIFEST_PATH = Path("src/main/AndroidManifest.xml")
PROVIDER_XML = (
    (Path(__file__).resolve().parent / "fileprovider_manifest.xml")
    .read_text(encoding="utf-8")
    .strip()
)

_SITE_PREFIX = "_python_bundle/site-packages/"

OFFICE365_ALLOWLIST_PREFIXES = (
    "office365.sharepoint",
    "office365.runtime",
    "office365.permissions",
)
OFFICE365_ALLOWLIST_MODULES = frozenset(
    {
        "office365",
        "office365.azure_env",
        "office365.logger",
        "office365.entity",
        "office365.directory",
        "office365.directory.applications",
        "office365.directory.applications.app_ids",
        # Runtime-imported by office365.runtime.paths.{service_operation,v4.entity}
        # and office365.runtime.types.{public_error,public_inner_error}.
        "office365.onedrive",
        "office365.onedrive.internal",
        "office365.onedrive.internal.paths",
        "office365.onedrive.internal.paths.children",
        "office365.onedrive.internal.paths.root",
        "office365.onedrive.internal.paths.url",
        "office365.onedrive.operations",
        "office365.onedrive.operations.public_error_detail",
        "office365.teams",
        "office365.teams.internal",
        "office365.teams.internal.paths",
        "office365.teams.internal.paths.joined_teams",
    }
)

_DEAD_SITE_PREFIXES = (
    "setuptools/",
    "pkg_resources/",
    "chardet/",
    "share/man/",
    "webview/lib/runtimes/",
)

YT_DLP_EXTRACTOR_ALLOWLIST_MODULES = frozenset(
    {
        "yt_dlp.extractor",
        "yt_dlp.extractor.extractors",
        "yt_dlp.extractor._extractors",
        "yt_dlp.extractor.common",
        "yt_dlp.extractor.commonprotocols",
        "yt_dlp.extractor.generic",
        "yt_dlp.extractor.sharepoint",
        # Top-level imports inside yt_dlp core (__init__, YoutubeDL, downloader.soop).
        "yt_dlp.extractor.adobepass",
        "yt_dlp.extractor.afreecatv",
        "yt_dlp.extractor.openload",
    }
)
YT_DLP_EXTRACTOR_ALLOWLIST_PREFIXES = ("yt_dlp.extractor.youtube",)

_MODULES_PREFIX = "_python_bundle/modules/"
_STDLIB_ZIP_PATH = "_python_bundle/stdlib.zip"
_DROP_MODULE_PREFIXES = (
    "_test",
    "_ctypes_test",
    "_codecs_jp",
    "_codecs_hk",
    "_codecs_cn",
    "_codecs_kr",
    "_codecs_tw",
)
_DROP_STDLIB_PREFIXES = ("pydoc_data/", "_pyrepl/", "unittest/")
_DROP_STDLIB_FILES = frozenset({"pdb.pyc", "pydoc.pyc", "turtle.pyc", "doctest.pyc"})

_EXTRACTOR_REGISTRY_PATH = f"{_SITE_PREFIX}yt_dlp/extractor/_extractors.py"
EXTRACTOR_REGISTRY_BYTES = (
    b"from .generic import GenericIE\nfrom .sharepoint import SharePointIE\n"
)
_EXTRACTOR_REGISTRY_BYTES = EXTRACTOR_REGISTRY_BYTES

DESKTOP_EXCLUDES = (
    "tkinter",
    "unittest",
    "pydoc",
    "pydoc_data",
    "doctest",
    "pdb",
    "turtle",
    "_pyrepl",
    "_codecs_jp",
    "_codecs_hk",
    "_codecs_cn",
    "_codecs_kr",
    "_codecs_tw",
    "_testcapi",
    "_testinternalcapi",
    "_ctypes_test",
    "yt_dlp.extractor._extractors",
    "yt_dlp.extractor.lazy_extractors",
)

_REQUIRED_ANCHOR_FILES = (
    f"{_SITE_PREFIX}yt_dlp/extractor/sharepoint.pyc",
    _EXTRACTOR_REGISTRY_PATH,
)
_REQUIRED_ANCHOR_PREFIXES = (
    f"{_SITE_PREFIX}office365/sharepoint/",
    f"{_SITE_PREFIX}tzdata/",
)


def _is_allowed_module(
    module_name: str,
    exact: frozenset[str],
    prefixes: tuple[str, ...],
) -> bool:
    """Return whether module_name matches an exact name or dotted package prefix."""
    return module_name in exact or any(
        module_name == prefix or module_name.startswith(f"{prefix}.")
        for prefix in prefixes
    )


def is_allowed_office365_module(module_name: str) -> bool:
    """Return whether an office365.* module is retained in the pruned bundle."""
    return _is_allowed_module(
        module_name, OFFICE365_ALLOWLIST_MODULES, OFFICE365_ALLOWLIST_PREFIXES
    )


def is_allowed_yt_dlp_extractor_module(module_name: str) -> bool:
    """Return whether a yt_dlp.extractor.* module is retained."""
    return _is_allowed_module(
        module_name,
        YT_DLP_EXTRACTOR_ALLOWLIST_MODULES,
        YT_DLP_EXTRACTOR_ALLOWLIST_PREFIXES,
    )


def is_allowed_module(module_name: str) -> bool:
    """Return whether a dotted Python module name passes shared pruning rules."""
    if module_name == "office365" or module_name.startswith("office365."):
        return is_allowed_office365_module(module_name)
    if module_name == "yt_dlp.extractor" or module_name.startswith("yt_dlp.extractor."):
        return is_allowed_yt_dlp_extractor_module(module_name)
    return True


def is_allowed_desktop_asset(dest_path: str, *, target_arch: str = "x64") -> bool:
    """Return whether a PyInstaller data/binary destination path should be kept."""
    norm = dest_path.replace("\\", "/")
    if norm.endswith("pywebview-android.jar"):
        return False
    if "webview/lib/runtimes/win-" in norm:
        return f"webview/lib/runtimes/win-{target_arch}/" in norm
    if "WebBrowserInterop." in norm and norm.endswith(".dll"):
        return norm.endswith(f"WebBrowserInterop.{target_arch}.dll")
    return True


def _path_to_module(rel_path: str) -> str:
    """Convert a site-packages relative path to a dotted Python module name."""
    stripped = rel_path.rstrip("/")
    for suffix in (".pyc", ".py"):
        if stripped.endswith(suffix):
            stripped = stripped[: -len(suffix)]
            break
    if stripped.endswith("/__init__"):
        stripped = stripped.removesuffix("/__init__")
    return stripped.replace("/", ".")


def _is_dead_site_entry(rel_path: str) -> bool:
    """Return whether a site-packages path is known dead build/desktop bloat."""
    return (
        f"{rel_path.rstrip('/')}/".startswith(_DEAD_SITE_PREFIXES)
        or (rel_path.startswith("webview/lib/") and rel_path.endswith(".dll"))
        or rel_path.endswith("__mypyc.so")
        or ".dist-info/RECORD" in rel_path
    )


def _should_keep_site_package(rel_path: str) -> bool:
    """Return whether a file under _python_bundle/site-packages/ should be kept."""
    if _is_dead_site_entry(rel_path) or rel_path in (
        "yt_dlp/extractor/_extractors.py",
        "yt_dlp/extractor/_extractors.pyc",
    ):
        return False
    if rel_path.startswith("office365/"):
        return is_allowed_office365_module(_path_to_module(rel_path))
    if rel_path.startswith("yt_dlp/extractor/"):
        return is_allowed_yt_dlp_extractor_module(_path_to_module(rel_path))
    return True


def _should_keep_member(name: str) -> bool:
    """Return whether a tar member path should be kept in libpybundle.so."""
    normalized = name.removeprefix("./")
    if normalized.startswith(_SITE_PREFIX):
        return _should_keep_site_package(normalized[len(_SITE_PREFIX) :])
    if normalized.startswith(_MODULES_PREFIX):
        filename = normalized[len(_MODULES_PREFIX) :]
        if filename.endswith(".so") and filename.startswith(_DROP_MODULE_PREFIXES):
            return False
    return True


def _repack_stdlib_zip(raw_zip: bytes) -> bytes:
    """Strip dev/test entries from _python_bundle/stdlib.zip."""
    out_buf = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(raw_zip), "r") as src_zip,
        zipfile.ZipFile(out_buf, "w", compression=zipfile.ZIP_DEFLATED) as dst_zip,
    ):
        for info in src_zip.infolist():
            if info.filename.startswith(_DROP_STDLIB_PREFIXES):
                continue
            if info.filename in _DROP_STDLIB_FILES:
                continue
            dst_zip.writestr(info, src_zip.read(info.filename))
    return out_buf.getvalue()


def _verify_anchors(kept_names: set[str], bundle_path: Path) -> None:
    """Raise RuntimeError if any required runtime anchor is absent."""
    for anchor in _REQUIRED_ANCHOR_FILES:
        if anchor not in kept_names:
            raise RuntimeError(
                f"Missing required runtime anchor '{anchor}' in {bundle_path}"
            )
    for prefix in _REQUIRED_ANCHOR_PREFIXES:
        if not any(name.startswith(prefix) for name in kept_names):
            raise RuntimeError(
                f"Missing required runtime anchor '{prefix}' in {bundle_path}"
            )


def _write_pruned_tar(bundle_path: Path, tmp_path: Path) -> set[str]:
    """Stream-filter bundle_path into tmp_path and return kept member names."""
    kept_names: set[str] = set()
    with (
        tarfile.open(bundle_path, "r:gz") as src,
        # Android's jtar AssetExtract only parses USTAR prefix/name, not PAX headers.
        tarfile.open(tmp_path, "w:gz", format=tarfile.USTAR_FORMAT) as dst,
    ):
        for member in src.getmembers():
            if not _should_keep_member(member.name):
                continue
            normalized = member.name.removeprefix("./")
            kept_names.add(normalized)
            if member.isfile() and normalized == _STDLIB_ZIP_PATH:
                raw = src.extractfile(member)
                repacked = _repack_stdlib_zip(raw.read() if raw else b"")
                member.size = len(repacked)
                dst.addfile(member, io.BytesIO(repacked))
            else:
                fileobj = src.extractfile(member) if member.isfile() else None
                dst.addfile(member, fileobj)
        registry_info = tarfile.TarInfo(name=_EXTRACTOR_REGISTRY_PATH)
        registry_info.size = len(_EXTRACTOR_REGISTRY_BYTES)
        dst.addfile(registry_info, io.BytesIO(_EXTRACTOR_REGISTRY_BYTES))
        kept_names.add(_EXTRACTOR_REGISTRY_PATH)
    return kept_names


def prune_pybundle(bundle_path: Path) -> None:
    """Atomically repack libpybundle.so without unused packages and bloat."""
    fd, tmp_name = tempfile.mkstemp(
        dir=bundle_path.parent,
        prefix=f".{bundle_path.name}.",
        suffix=".tmp",
    )
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        kept_names = _write_pruned_tar(bundle_path, tmp_path)
        _verify_anchors(kept_names, bundle_path)
        tmp_path.replace(bundle_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _inject_fileprovider() -> None:
    """Insert the FileProvider <provider> element inside <application>."""
    manifest = MANIFEST_PATH.read_text(encoding="utf-8")
    if "androidx.core.content.FileProvider" in manifest:
        return
    if "</application>" not in manifest:
        raise RuntimeError(f"Missing </application> tag in {MANIFEST_PATH}")
    MANIFEST_PATH.write_text(
        manifest.replace(
            "</application>", f"    {PROVIDER_XML}\n    </application>", 1
        ),
        encoding="utf-8",
    )


def before_apk_assemble(_toolchain: object) -> None:
    """Inject FileProvider into AndroidManifest.xml and prune libpybundle.so."""
    _inject_fileprovider()
    bundles = sorted(Path().rglob("libpybundle.so"))
    if not bundles:
        raise RuntimeError("No libpybundle.so found under Gradle project directory")
    for bundle in bundles:
        prune_pybundle(bundle)
