"""Idempotent two-pass Google Drive post-processing for Colab syncs."""

from __future__ import annotations

import importlib
import logging
import mimetypes
import os
import subprocess
import sys
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    WriteLine = Callable[[str], None]
    Converter = Callable[[str], str | None]

_logger = logging.getLogger(__name__)


def _mirror_mtime(source_path: Path, output_path: Path) -> None:
    try:
        mtime_ns = source_path.stat().st_mtime_ns
        os.utime(output_path, ns=(mtime_ns, mtime_ns))
    except (OSError, OverflowError, ValueError) as exc:
        _logger.warning(
            "Failed to mirror mtime from '%s' to '%s': %s",
            source_path,
            output_path,
            exc,
        )


def default_write_line(message: str) -> None:
    """Write a single line to stdout and flush immediately for Colab Output."""
    sys.stdout.write(f"{message}\n")
    sys.stdout.flush()


def get_share_link(path: str | Path) -> str:
    """Read the Google Drive file ID xattr and return its share URL."""
    file_id = subprocess.check_output(  # noqa: S603
        ["xattr", "-p", "user.drive.id", str(path)],  # noqa: S607
        text=True,
    ).strip()
    return f"https://drive.google.com/file/d/{file_id}"


def html_to_pdf(
    path: str | Path,
    *,
    write_line: WriteLine = default_write_line,
) -> str:
    """Convert an HTML file to a sibling PDF using lazy-loaded WeasyPrint."""
    weasyprint = importlib.import_module("weasyprint")
    src = Path(path)
    out = src.with_suffix(".pdf")
    output_path = str(out)
    weasyprint.HTML(filename=str(path)).write_pdf(output_path)
    _mirror_mtime(src, out)
    write_line(f"Successfully converted {path} to {output_path}")
    return output_path


def video_to_mp3(
    path: str | Path,
    *,
    write_line: WriteLine = default_write_line,
) -> str | None:
    """Extract an MP3 audio track from a video file using lazy-loaded MoviePy."""
    moviepy = importlib.import_module("moviepy")
    src = Path(path)
    out = src.with_suffix(".mp3")
    output_audio_path = str(out)
    video_clip = moviepy.VideoFileClip(str(path))
    audio_clip = video_clip.audio
    if audio_clip is None:
        write_line(f"Skipping: No audio track found in '{path}'.")
        video_clip.close()
        return None

    audio_clip.write_audiofile(output_audio_path, logger=None)
    audio_clip.close()
    video_clip.close()
    _mirror_mtime(src, out)
    write_line(f"Successfully extracted audio to {output_audio_path}")
    return output_audio_path


def _is_stale(source_path: Path, output_path: Path) -> bool:
    return not (
        output_path.exists()
        and source_path.stat().st_mtime_ns <= output_path.stat().st_mtime_ns
    )


def _is_video_mime(path: Path) -> bool:
    mime_type, _ = mimetypes.guess_type(path)
    return bool(mime_type and mime_type.startswith("video/"))


def _convert_stale_outputs(
    course_folder: Path,
    convert_html: Converter,
    convert_video: Converter,
) -> None:
    for path in course_folder.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix == ".html":
            output_path, converter = path.with_suffix(".pdf"), convert_html
        elif _is_video_mime(path):
            output_path, converter = path.with_suffix(".mp3"), convert_video
        else:
            continue
        if (
            _is_stale(path, output_path)
            and converter(str(path)) is not None
            and output_path.exists()
        ):
            _mirror_mtime(path, output_path)


_default_html_to_pdf = html_to_pdf
_default_video_to_mp3 = video_to_mp3


def postprocess_course_folder(
    course_folder: str | Path,
    *,
    html_to_pdf: Converter | None = None,  # pylint: disable=redefined-outer-name
    video_to_mp3: Converter | None = None,  # pylint: disable=redefined-outer-name
    get_share_link: Callable[[str], str] = get_share_link,  # pylint: disable=redefined-outer-name
    write_line: WriteLine = default_write_line,
) -> tuple[list[str], list[str]]:
    """Convert stale HTML/video outputs, then collect Drive share links."""
    root = Path(course_folder)
    convert_html = html_to_pdf or partial(_default_html_to_pdf, write_line=write_line)
    convert_video = video_to_mp3 or partial(
        _default_video_to_mp3, write_line=write_line
    )
    _convert_stale_outputs(root, convert_html, convert_video)

    recordings: list[str] = []
    links: list[str] = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix == ".html" or _is_video_mime(path):
            continue
        target = recordings if path.suffix == ".mp3" else links
        target.append(get_share_link(str(path)))
    return recordings, links
