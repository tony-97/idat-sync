"""Content downloader implementations for Moodle, SharePoint, text, and video."""

from __future__ import annotations

import asyncio
import io
import logging
import os
import platform
import re
import shutil
import sys
import threading
import urllib.error
from typing import TYPE_CHECKING, Any, BinaryIO, cast
from urllib.parse import urlparse

import yt_dlp
from yt_dlp.utils import DownloadCancelled, DownloadError

from idat_sync.application.ports import (
    CookieData,
    CredentialsExpiredError,
    Downloader,
    FileSystemError,
    ProgressCallback,
    RemoteServiceError,
)
from idat_sync.domain.content import (
    MoodleContent,
    RecordingContent,
    SharepointContent,
    StringContent,
)
from idat_sync.infrastructure.filesystem import windows_long_path

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable
    from pathlib import Path

    from idat_sync.infrastructure.moodle_client import MoodleClient
    from idat_sync.infrastructure.rate_limiter import AsyncRateLimiter
    from idat_sync.infrastructure.sharepoint_client import SharepointClient

_logger = logging.getLogger(__name__)


def _apply_last_modified(os_path: Path, last_modified: int) -> None:
    if last_modified <= 0:
        return
    try:
        os.utime(os_path, (last_modified, last_modified))
    except (OSError, OverflowError, ValueError) as exc:
        _logger.warning(
            "Failed to set modification time %s on '%s': %s",
            last_modified,
            os_path,
            exc,
        )


async def _atomic_download(
    target_path: Path,
    writer: Callable[[BinaryIO], Awaitable[None]],
    *,
    last_modified: int = 0,
) -> None:
    os_target = windows_long_path(target_path)
    part_path = os_target.with_name(f"{os_target.name}.part")
    try:
        os_target.parent.mkdir(parents=True, exist_ok=True)
        with part_path.open("wb") as f:
            await writer(f)
        _apply_last_modified(part_path, last_modified)
        part_path.replace(os_target)
    except OSError as exc:
        part_path.unlink(missing_ok=True)
        raise FileSystemError(
            f"Failed to write '{target_path}': {exc}", operation="write"
        ) from exc
    except BaseException:
        part_path.unlink(missing_ok=True)
        raise


class MoodleDownloader(Downloader[MoodleContent]):
    """Downloader for files hosted on Moodle."""

    content_type = MoodleContent

    def __init__(self, client: MoodleClient) -> None:
        """Initialize the downloader with a MoodleClient."""
        self.moodle_client = client

    async def download(
        self,
        content: MoodleContent,
        on_progress: ProgressCallback | None = None,
    ) -> None:
        """Download ``content`` atomically using the Moodle client."""
        await _atomic_download(
            content.path,
            lambda f: self.moodle_client.download_file(
                content.url, f, on_progress=on_progress
            ),
            last_modified=content.last_modified,
        )


class SharepointDownloader(Downloader[SharepointContent]):
    """Downloader for files hosted on SharePoint or OneDrive."""

    content_type = SharepointContent

    def __init__(self, client: SharepointClient) -> None:
        """Initialize the downloader with a SharepointClient."""
        self.sharepoint_client = client

    async def download(
        self,
        content: SharepointContent,
        on_progress: ProgressCallback | None = None,
    ) -> None:
        """Download ``content`` atomically using the SharePoint client."""
        await _atomic_download(
            content.path,
            lambda f: self.sharepoint_client.download_file(
                content.file, f, on_progress=on_progress
            ),
            last_modified=content.last_modified,
        )


class StringDownloader(Downloader[StringContent]):
    """Downloader that renders StringContent items to disk."""

    content_type = StringContent

    def can_handle(self, content: StringContent) -> bool:
        """Return whether ``content`` renders to non-empty UTF-8 bytes."""
        return content.rendered_bytes() is not None

    async def download(
        self,
        content: StringContent,
        on_progress: ProgressCallback | None = None,
    ) -> None:
        """Write rendered bytes of ``content`` atomically to disk."""
        del on_progress
        data = content.rendered_bytes() or b""

        async def _write(f: BinaryIO) -> None:
            f.write(data)

        await _atomic_download(
            content.path, _write, last_modified=content.last_modified
        )


class RecordingDownloader(Downloader[RecordingContent]):
    """Downloader for SharePoint/Teams video recordings via yt-dlp."""

    content_type = RecordingContent

    def __init__(
        self,
        cookies: list[CookieData],
        sharepoint_host: str,
        sharepoint_personal_host: str,
        rate_limiter: AsyncRateLimiter,
        *,
        concurrent_fragments: int = 4,
    ) -> None:
        """Initialize the recording downloader with cookies, hosts, and limiter."""
        if (
            isinstance(concurrent_fragments, bool)
            or not isinstance(concurrent_fragments, int)
            or concurrent_fragments < 1
        ):
            raise ValueError(
                "concurrent_fragments must be an integer >= 1: "
                f"{concurrent_fragments!r}"
            )
        self.cookies = self.netscape_cookies_format(cookies)
        self.sharepoint_host = sharepoint_host.lower()
        self.sharepoint_personal_host = sharepoint_personal_host.lower()
        self.rate_limiter = rate_limiter
        self.concurrent_fragments = concurrent_fragments

    def can_handle(self, content: RecordingContent) -> bool:
        """Return whether ``content`` points to a configured SharePoint host."""
        parsed = urlparse(content.url)
        hostname = (parsed.hostname or "").lower()
        path = parsed.path.lower()
        return hostname in {
            self.sharepoint_host,
            self.sharepoint_personal_host,
        } and ("/:v:" in path or path.endswith("/stream.aspx"))

    @staticmethod
    def netscape_cookies_format(cookies: list[CookieData]) -> str:
        """Serialize CookieData entries into Netscape HTTP Cookie File format."""
        lines = ["# Netscape HTTP Cookie File"]

        for cookie in cookies:
            name = cookie.get("name", "")
            value = cookie.get("value", "")
            domain = cookie.get("domain", "")
            path = cookie.get("path", "/")
            secure = "TRUE" if cookie.get("secure", False) else "FALSE"
            expires = cookie.get("expires", 0)
            try:
                expires_int = int(expires if expires and expires > 0 else 0)
            except (TypeError, ValueError):
                expires_int = 0

            if not domain or not name:
                continue

            include_subdomains = "TRUE" if domain.startswith(".") else "FALSE"
            lines.append(
                "\t".join(
                    [
                        domain,
                        include_subdomains,
                        path,
                        secure,
                        str(expires_int),
                        name,
                        value,
                    ]
                )
            )
        return "\n".join(lines)

    @staticmethod
    def _make_progress_hook(
        cancel_event: threading.Event,
        loop: asyncio.AbstractEventLoop,
        on_progress: ProgressCallback | None,
    ) -> Callable[[dict[str, Any]], None]:
        completed_bytes = 0

        def _progress_hook(status: dict[str, Any]) -> None:
            nonlocal completed_bytes
            if cancel_event.is_set():
                raise DownloadCancelled("Download cancelled")
            if on_progress is None:
                return
            state = status.get("status")
            downloaded = int(status.get("downloaded_bytes") or 0)
            raw_total = status.get("total_bytes") or status.get("total_bytes_estimate")
            total = int(raw_total) if raw_total is not None else None
            if state == "downloading":
                loop.call_soon_threadsafe(
                    on_progress,
                    completed_bytes + downloaded,
                    completed_bytes + total if total is not None else None,
                )
            elif state == "finished":
                completed_bytes += total if total is not None else downloaded
                loop.call_soon_threadsafe(
                    on_progress,
                    completed_bytes,
                    completed_bytes if total is not None else None,
                )

        return _progress_hook

    @staticmethod
    def _make_retry_sleep(
        cancel_event: threading.Event,
    ) -> Callable[[int], float]:
        def _retry_sleep(n: int) -> float:
            delay = min(2**n, 16)
            if cancel_event.wait(delay):
                raise DownloadCancelled("Download cancelled")
            return 0.0

        return _retry_sleep

    @staticmethod
    def _translate_download_error(
        exc: DownloadError,
    ) -> CredentialsExpiredError | RemoteServiceError:
        cause = exc.exc_info[1] if exc.exc_info and len(exc.exc_info) > 1 else None
        if (
            isinstance(cause, urllib.error.HTTPError) and cause.code in (401, 403)
        ) or re.search(
            r"\b(?:HTTP Error 40[13]|401 Unauthorized|403 Forbidden)\b",
            str(exc),
        ):
            return CredentialsExpiredError(str(exc), service="SharePoint")
        status_code = cause.code if isinstance(cause, urllib.error.HTTPError) else None
        is_network = (
            isinstance(cause, (urllib.error.URLError, TimeoutError))
            and status_code is None
        )
        return RemoteServiceError(
            str(exc),
            service="SharePoint",
            status_code=status_code,
            is_network=is_network,
        )

    def _download_sync(
        self,
        content: RecordingContent,
        cancel_event: threading.Event,
        loop: asyncio.AbstractEventLoop,
        on_progress: ProgressCallback | None,
    ) -> None:
        _logger.info("Downloading share url: %s", content.url)
        os_target = windows_long_path(content.path)
        try:
            os_target.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise FileSystemError(
                f"Could not create directory for '{content.path}': {exc}"
            ) from exc
        part_dir = os_target.with_name(f"{os_target.name}.part")
        staged_target = part_dir / os_target.name
        ydl_opts: dict[str, Any] = {
            "cookiefile": io.StringIO(self.cookies),
            "format_sort": ["proto:dash"],
            "postprocessors": [{"key": "FFmpegMetadata"}],
            "format": "bestvideo+bestaudio/bestvideo",
            "concurrent_fragment_downloads": self.concurrent_fragments,
            "retries": 5,
            "fragment_retries": 5,
            "skip_unavailable_fragments": True,
            "retry_sleep_functions": dict.fromkeys(
                ("http", "fragment"), self._make_retry_sleep(cancel_event)
            ),
            "outtmpl": (
                str(staged_target)
                if platform.system() == "Windows"
                else os.path.abspath(staged_target)  # noqa: PTH100
            ),
            "updatetime": False,
            "overwrites": True,
            "progress_hooks": [
                self._make_progress_hook(cancel_event, loop, on_progress)
            ],
        }
        meipass = getattr(sys, "_MEIPASS", None)
        if getattr(sys, "frozen", False) and meipass is not None:
            ydl_opts["ffmpeg_location"] = meipass
        try:
            shutil.rmtree(part_dir, ignore_errors=True)
            part_dir.mkdir(parents=True, exist_ok=True)
            with yt_dlp.YoutubeDL(cast("Any", ydl_opts)) as ydl:
                ydl.download([content.url])
            _apply_last_modified(staged_target, content.last_modified)
            staged_target.replace(os_target)
        except DownloadError as exc:
            raise self._translate_download_error(exc) from exc
        except OSError as exc:
            raise FileSystemError(
                f"Failed to write recording '{content.path}': {exc}",
                operation="write",
            ) from exc
        finally:
            shutil.rmtree(part_dir, ignore_errors=True)

    async def download(
        self,
        content: RecordingContent,
        on_progress: ProgressCallback | None = None,
    ) -> None:
        """Download ``content`` in a worker thread, supporting cancellation."""
        cancel_event = threading.Event()
        loop = asyncio.get_running_loop()
        async with self.rate_limiter:
            try:
                await asyncio.to_thread(
                    self._download_sync, content, cancel_event, loop, on_progress
                )
            except asyncio.CancelledError:
                cancel_event.set()
                raise


__all__ = [
    "MoodleDownloader",
    "RecordingDownloader",
    "SharepointDownloader",
    "StringDownloader",
]
