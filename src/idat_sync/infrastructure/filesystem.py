"""Local filesystem adapter and Windows extended-length path helpers."""

import os
import platform
from collections.abc import Iterable
from pathlib import Path

from idat_sync.application.ports import FileSystemError, FileSystemPort


def windows_long_path(path: Path | str) -> Path:
    r"""Return a ``\\?\`` extended-length Path on Windows, or Path(path) elsewhere."""
    if platform.system() != "Windows":
        return Path(path)
    raw = str(path)
    if raw.startswith("\\\\?\\"):
        return Path(raw)
    abspath = os.path.abspath(raw)  # noqa: PTH100
    if abspath.startswith("\\\\?\\"):
        resolved = abspath
    elif abspath.startswith("\\\\"):
        resolved = f"\\\\?\\UNC\\{abspath[2:]}"
    else:
        resolved = f"\\\\?\\{abspath}"
    return Path(resolved)


def _collect_scandir_entries(
    entries: Iterable[os.DirEntry[str]],
    caller_dir: Path,
    stack: list[tuple[str, Path]],
    local_map: dict[Path, int],
) -> None:
    for entry in entries:
        if entry.name.endswith(".part"):
            continue
        target = caller_dir / entry.name
        if entry.is_dir(follow_symlinks=False):
            stack.append((entry.path, target))
        elif entry.is_file():
            local_map[target] = int(entry.stat().st_mtime)


class LocalFileSystemAdapter(FileSystemPort):
    """Filesystem port implementation backed by local disk."""

    def scan_mtimes(self, root_dir: Path | str) -> dict[Path, int]:
        """Scan ``root_dir`` recursively and return relative-path mtime map."""
        caller_root = Path(root_dir)
        os_root = str(windows_long_path(caller_root))
        local_map: dict[Path, int] = {}
        try:
            try:
                root_it = os.scandir(os_root)
            except (FileNotFoundError, NotADirectoryError):
                return local_map
            stack: list[tuple[str, Path]] = []
            with root_it:
                _collect_scandir_entries(root_it, caller_root, stack, local_map)
            while stack:
                os_cur, call_cur = stack.pop()
                with os.scandir(os_cur) as it:
                    _collect_scandir_entries(it, call_cur, stack, local_map)
        except OSError as exc:
            raise FileSystemError(
                f"Could not scan directory '{root_dir}': {exc}"
            ) from exc
        return local_map

    def ensure_dir(self, path: Path | str) -> None:
        """Ensure directory ``path`` exists."""
        try:
            windows_long_path(path).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise FileSystemError(
                f"Could not create directory '{path}': {exc}"
            ) from exc

    def read_bytes(self, path: Path | str) -> bytes | None:
        """Read bytes from ``path``, or return None on OSError."""
        try:
            return windows_long_path(path).read_bytes()
        except OSError:
            return None


__all__ = ["LocalFileSystemAdapter", "windows_long_path"]
