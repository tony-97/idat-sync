"""Unit tests for the Google Colab driving adapter (idat_sync.colab)."""

from __future__ import annotations

import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, Self, cast
from unittest.mock import patch

from idat_sync.application.exceptions import CredentialsExpiredError, IDATSyncError
from idat_sync.colab.postprocess import (
    get_share_link,
    html_to_pdf,
    postprocess_course_folder,
    video_to_mp3,
)
from idat_sync.colab.widgets import render_course_sync, render_login
from idat_sync.domain.course import Course

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
    from types import TracebackType

    from idat_sync.application.ports import Credentials


class _FakeHtml:  # pylint: disable=too-few-public-methods
    def __init__(self, *, filename: str) -> None:
        self.filename = filename

    def write_pdf(self, output_path: str) -> None:
        """Write a fake PDF file."""
        Path(output_path).write_bytes(b"%PDF-fake")


class _FakeAudioClip:
    def __init__(self) -> None:
        self.closed = False
        self.written_to: str | None = None

    def write_audiofile(self, output_path: str, *, logger: object = None) -> None:
        """Write a fake MP3 file."""
        assert logger is None
        self.written_to = output_path
        Path(output_path).write_bytes(b"ID3-fake")

    def close(self) -> None:
        """Mark the audio clip closed."""
        self.closed = True


class _FakeVideoClip:  # pylint: disable=too-few-public-methods
    def __init__(self, audio: _FakeAudioClip | None) -> None:
        self.audio = audio
        self.closed = False

    def close(self) -> None:
        """Mark the video clip closed."""
        self.closed = True


class TestColabPostprocess(unittest.TestCase):
    """Verify two-pass Drive post-processing and lazy optional dependencies."""

    def test_two_pass_staleness_and_deduplicated_links(self) -> None:
        """Convert only stale HTML/video files and deduplicate Drive links."""
        converted_html: list[str] = []
        converted_video: list[str] = []

        def fake_html_to_pdf(path: str) -> str:
            converted_html.append(Path(path).name)
            out = Path(path).with_suffix(".pdf")
            out.write_bytes(b"new-pdf")
            return str(out)

        def fake_video_to_mp3(path: str) -> str:
            converted_video.append(Path(path).name)
            out = Path(path).with_suffix(".mp3")
            out.write_bytes(b"new-mp3")
            return str(out)

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            for name, ts in {
                "stale.pdf": 100,
                "stale.html": 200,
                "fresh.html": 100,
                "fresh.pdf": 200,
                "stale.mp3": 100,
                "stale.mp4": 200,
                "fresh.mp4": 100,
                "fresh.mp3": 200,
                "notes.txt": 100,
            }.items():
                p = root / name
                p.write_bytes(b"x")
                os.utime(p, (ts, ts))

            recordings, links = postprocess_course_folder(
                root,
                html_to_pdf=fake_html_to_pdf,
                video_to_mp3=fake_video_to_mp3,
                get_share_link=lambda p: f"link:{Path(p).name}",
                write_line=lambda _msg: None,
            )

        assert converted_html == ["stale.html"]
        assert converted_video == ["stale.mp4"]
        assert sorted(recordings) == ["link:fresh.mp3", "link:stale.mp3"]
        assert sorted(links) == [
            "link:fresh.pdf",
            "link:notes.txt",
            "link:stale.pdf",
        ]
        assert "moviepy" not in sys.modules
        assert "weasyprint" not in sys.modules

    def test_video_to_mp3_skips_when_no_audio_track(self) -> None:
        """Close clip without writing .mp3 and emit skip message when audio is None."""
        clip = _FakeVideoClip(audio=None)
        fake_moviepy = types.SimpleNamespace(VideoFileClip=lambda _path: clip)
        lines: list[str] = []

        with tempfile.TemporaryDirectory() as tmpdir:
            video_path = Path(tmpdir) / "silent.mp4"
            video_path.write_bytes(b"video")

            with patch(
                "idat_sync.colab.postprocess.importlib.import_module",
                return_value=fake_moviepy,
            ) as mock_import:
                result = video_to_mp3(str(video_path), write_line=lines.append)

            assert result is None
            assert clip.closed is True
            assert not (Path(tmpdir) / "silent.mp3").exists()
            assert any("No audio track found" in line for line in lines)
            mock_import.assert_called_once_with("moviepy")

    def test_video_to_mp3_extracts_audio_and_closes_clips(self) -> None:
        """Extract .mp3 via lazy moviepy and close both audio and video clips."""
        audio = _FakeAudioClip()
        clip = _FakeVideoClip(audio=audio)
        fake_moviepy = types.SimpleNamespace(VideoFileClip=lambda _path: clip)
        lines: list[str] = []

        with tempfile.TemporaryDirectory() as tmpdir:
            video_path = Path(tmpdir) / "lecture.mp4"
            video_path.write_bytes(b"video")

            with patch(
                "idat_sync.colab.postprocess.importlib.import_module",
                return_value=fake_moviepy,
            ):
                result = video_to_mp3(str(video_path), write_line=lines.append)

            expected_mp3 = str(Path(tmpdir) / "lecture.mp3")
            assert result == expected_mp3
            assert audio.written_to == expected_mp3
            assert audio.closed is True
            assert clip.closed is True
            assert any("Successfully extracted audio" in line for line in lines)

    def test_html_to_pdf_lazy_loads_weasyprint_and_writes_line(self) -> None:
        """Convert HTML to PDF via lazy weasyprint and report via write_line."""
        fake_weasyprint = types.SimpleNamespace(HTML=_FakeHtml)
        lines: list[str] = []

        with tempfile.TemporaryDirectory() as tmpdir:
            html_path = Path(tmpdir) / "page.html"
            html_path.write_text("<h1>Hi</h1>", encoding="utf-8")

            with patch(
                "idat_sync.colab.postprocess.importlib.import_module",
                return_value=fake_weasyprint,
            ) as mock_import:
                result = html_to_pdf(str(html_path), write_line=lines.append)

            expected_pdf = str(Path(tmpdir) / "page.pdf")
            assert result == expected_pdf
            assert Path(expected_pdf).is_file()
            assert any("Successfully converted" in line for line in lines)
            mock_import.assert_called_once_with("weasyprint")

    def test_get_share_link_formats_xattr_drive_id(self) -> None:
        """Read user.drive.id via xattr and format Google Drive share URL."""
        with patch(
            "idat_sync.colab.postprocess.subprocess.check_output",
            return_value="abc123\n",
        ) as mock_check_output:
            url = get_share_link("/content/drive/MyDrive/sync/Course/file.pdf")

        assert url == "https://drive.google.com/file/d/abc123"
        mock_check_output.assert_called_once_with(
            [
                "xattr",
                "-p",
                "user.drive.id",
                "/content/drive/MyDrive/sync/Course/file.pdf",
            ],
            text=True,
        )

    def test_html_to_pdf_and_video_to_mp3_mirror_source_mtime(self) -> None:
        """Mirror source_path mtime onto generated .pdf and .mp3 outputs."""
        fake_weasyprint = types.SimpleNamespace(HTML=_FakeHtml)
        fake_moviepy = types.SimpleNamespace(
            VideoFileClip=lambda _path: _FakeVideoClip(audio=_FakeAudioClip())
        )
        html_ts = 1_700_000_100
        video_ts = 1_700_000_200

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "page.html"
            html_path.write_text("<h1>Hi</h1>", encoding="utf-8")
            os.utime(html_path, (html_ts, html_ts))

            video_path = root / "lecture.mp4"
            video_path.write_bytes(b"video")
            os.utime(video_path, (video_ts, video_ts))

            with patch(
                "idat_sync.colab.postprocess.importlib.import_module",
                return_value=fake_weasyprint,
            ):
                pdf_out = html_to_pdf(str(html_path), write_line=lambda _m: None)

            with patch(
                "idat_sync.colab.postprocess.importlib.import_module",
                return_value=fake_moviepy,
            ):
                mp3_out = video_to_mp3(str(video_path), write_line=lambda _m: None)

            assert mp3_out is not None
            assert int(Path(pdf_out).stat().st_mtime) == html_ts
            assert int(Path(mp3_out).stat().st_mtime) == video_ts

    def test_postprocess_course_folder_mirrors_mtime_and_detects_refreshed_source(
        self,
    ) -> None:
        """Mirror T1, skip unchanged re-run, and regenerate on T2 source."""
        t1 = 1_700_000_100
        t2 = 1_700_000_200
        html_calls: list[str] = []
        video_calls: list[str] = []

        def fake_html(path: str) -> str:
            html_calls.append(Path(path).name)
            out = Path(path).with_suffix(".pdf")
            out.write_bytes(b"pdf")
            return str(out)

        def fake_video(path: str) -> str:
            video_calls.append(Path(path).name)
            out = Path(path).with_suffix(".mp3")
            out.write_bytes(b"mp3")
            return str(out)

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_file = root / "slide.html"
            video_file = root / "rec.mp4"
            html_file.write_text("<p>v1</p>", encoding="utf-8")
            video_file.write_bytes(b"v1")
            os.utime(html_file, (t1, t1))
            os.utime(video_file, (t1, t1))

            postprocess_course_folder(
                root,
                html_to_pdf=fake_html,
                video_to_mp3=fake_video,
                get_share_link=lambda p: p,
                write_line=lambda _m: None,
            )
            assert html_calls == ["slide.html"]
            assert video_calls == ["rec.mp4"]
            assert int((root / "slide.pdf").stat().st_mtime) == t1
            assert int((root / "rec.mp3").stat().st_mtime) == t1

            postprocess_course_folder(
                root,
                html_to_pdf=fake_html,
                video_to_mp3=fake_video,
                get_share_link=lambda p: p,
                write_line=lambda _m: None,
            )
            assert len(html_calls) == 1
            assert len(video_calls) == 1

            os.utime(html_file, (t2, t2))
            os.utime(video_file, (t2, t2))
            postprocess_course_folder(
                root,
                html_to_pdf=fake_html,
                video_to_mp3=fake_video,
                get_share_link=lambda p: p,
                write_line=lambda _m: None,
            )
            assert html_calls == ["slide.html", "slide.html"]
            assert video_calls == ["rec.mp4", "rec.mp4"]
            assert int((root / "slide.pdf").stat().st_mtime) == t2
            assert int((root / "rec.mp3").stat().st_mtime) == t2

    def test_postprocess_warns_and_keeps_output_when_utime_fails(self) -> None:
        """Log a warning and keep output when mirroring mtime raises."""
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            html_path = root / "doc.html"
            video_path = root / "vid.mp4"
            html_path.write_text("<p>hi</p>", encoding="utf-8")
            video_path.write_bytes(b"v")

            for exc in (OSError("FUSE"), OverflowError("range"), ValueError("bad")):
                with (
                    patch(
                        "idat_sync.colab.postprocess.os.utime",
                        side_effect=exc,
                    ),
                    patch(
                        "idat_sync.colab.postprocess.importlib.import_module",
                        return_value=types.SimpleNamespace(HTML=_FakeHtml),
                    ),
                    self.assertLogs(
                        "idat_sync.colab.postprocess", level="WARNING"
                    ) as logs,
                ):
                    pdf_out = html_to_pdf(str(html_path), write_line=lambda _m: None)
                assert Path(pdf_out).is_file()
                assert logs.output

            with (
                patch(
                    "idat_sync.colab.postprocess.os.utime",
                    side_effect=OSError("utime failed"),
                ),
                patch(
                    "idat_sync.colab.postprocess.importlib.import_module",
                    return_value=types.SimpleNamespace(
                        VideoFileClip=lambda _p: _FakeVideoClip(audio=_FakeAudioClip())
                    ),
                ),
                self.assertLogs("idat_sync.colab.postprocess", level="WARNING") as logs,
            ):
                mp3_out = video_to_mp3(str(video_path), write_line=lambda _m: None)
            assert mp3_out is not None
            assert Path(mp3_out).is_file()
            assert logs.output

            html_path.write_text("<p>v2</p>", encoding="utf-8")
            future_mtime = (root / "doc.pdf").stat().st_mtime + 100
            os.utime(html_path, (future_mtime, future_mtime))

            def fake_html(path: str) -> str:
                out = Path(path).with_suffix(".pdf")
                out.write_bytes(b"pdf-v2")
                return str(out)

            with (
                patch(
                    "idat_sync.colab.postprocess.os.utime",
                    side_effect=OSError("utime failed"),
                ),
                self.assertLogs("idat_sync.colab.postprocess", level="WARNING") as logs,
            ):
                postprocess_course_folder(
                    root,
                    html_to_pdf=fake_html,
                    video_to_mp3=lambda _p: None,
                    get_share_link=lambda p: p,
                    write_line=lambda _m: None,
                )
            assert (root / "doc.pdf").read_bytes() == b"pdf-v2"
            assert logs.output

    def test_postprocess_does_not_stamp_stale_mp3_when_video_has_no_audio(
        self,
    ) -> None:
        """Leave pre-existing stale .mp3 mtime untouched if converter returns None."""
        old_mp3_ts = 1_700_000_100
        new_video_ts = 1_700_000_200
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            video_path = root / "silent.mp4"
            mp3_path = root / "silent.mp3"
            video_path.write_bytes(b"video")
            mp3_path.write_bytes(b"old-mp3")
            os.utime(mp3_path, (old_mp3_ts, old_mp3_ts))
            os.utime(video_path, (new_video_ts, new_video_ts))

            postprocess_course_folder(
                root,
                video_to_mp3=lambda _p: None,
                get_share_link=lambda p: p,
                write_line=lambda _m: None,
            )

            assert int(mp3_path.stat().st_mtime) == old_mp3_ts


class _StubWidget:
    def __init__(
        self,
        children: Sequence[object] = (),
        *,
        options: Sequence[tuple[str, object]] = (),
        **kwargs: object,
    ) -> None:
        self.value: object = kwargs.get("value", "")
        self.disabled: bool = bool(kwargs.get("disabled", False))
        self.children: tuple[object, ...] = tuple(children)
        self.options: list[tuple[str, object]] = list(options)
        if self.options and "value" not in kwargs:
            self.value = self.options[0][1]
        self.description: str = str(kwargs.get("description", ""))
        self._on_click: list[Callable[[object], object]] = []

    def on_click(self, callback: Callable[[object], object]) -> None:
        """Register a click handler."""
        self._on_click.append(callback)

    def click(self) -> None:
        """Simulate a user click."""
        for cb in list(self._on_click):
            cb(self)


class _StubOutput(_StubWidget):
    def __init__(self) -> None:
        super().__init__()
        self.cleared = 0

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def clear_output(self) -> None:
        """Record output clearing."""
        self.cleared += 1


def _make_stub_colab_importer() -> tuple[list[object], Callable[[str], object]]:
    displayed: list[object] = []
    widgets_mod = types.SimpleNamespace(
        Text=_StubWidget,
        Password=_StubWidget,
        Button=_StubWidget,
        VBox=_StubWidget,
        HBox=_StubWidget,
        Dropdown=_StubWidget,
        Layout=_StubWidget,
        Output=_StubOutput,
    )
    display_mod = types.SimpleNamespace(display=displayed.append)

    def _fake_import(name: str) -> object:
        return widgets_mod if name == "ipywidgets" else display_mod

    return displayed, _fake_import


class _FakeAuthService:
    def __init__(
        self,
        credentials: Credentials | None = None,
        error: Exception | None = None,
    ) -> None:
        self._credentials = credentials
        self._error = error
        self.login_calls: list[tuple[str, str, str]] = []

    def get_credentials(self) -> Credentials | None:
        """Return configured credentials."""
        return self._credentials

    async def login(
        self,
        username: str,
        password: str,
        get_mfa_code: Callable[[], Awaitable[str]],
    ) -> None:
        """Invoke MFA callback or raise configured error."""
        if self._error is not None:
            raise self._error
        code = await get_mfa_code()
        self.login_calls.append((username, password, code))


class TestColabLoginWidgets(unittest.IsolatedAsyncioTestCase):
    """Verify render_login short-circuit, interactive MFA, and error handling."""

    async def test_render_login_short_circuits_when_credentials_exist(self) -> None:
        """Emit already-logged-in notice without prompting for credentials."""
        auth = _FakeAuthService(credentials=cast("Credentials", {"token": "tok"}))
        lines: list[str] = []

        def fail_prompt(_prompt: str) -> str:
            raise AssertionError("Should not prompt when already logged in")

        await render_login(
            auth,  # type: ignore[arg-type]
            read_input=fail_prompt,
            read_password=fail_prompt,
            write_line=lines.append,
        )

        assert lines == [
            "Already logged in. Run the next cell to select a course and sync."
        ]

    async def test_render_login_interactive_mfa_flow(self) -> None:
        """Prompt for username, password, and MFA via cell stdin and invoke login."""
        auth = _FakeAuthService(credentials=None)
        prompts: list[str] = []
        answers = iter([" student@idat.edu.pe ", " 123456 "])
        lines: list[str] = []

        def fake_input(prompt: str) -> str:
            prompts.append(prompt)
            return next(answers)

        def fake_password(prompt: str) -> str:
            prompts.append(prompt)
            return "secret"

        await render_login(
            auth,  # type: ignore[arg-type]
            read_input=fake_input,
            read_password=fake_password,
            write_line=lines.append,
        )

        assert auth.login_calls == [("student@idat.edu.pe", "secret", "123456")]
        assert len(prompts) == 3
        assert any("Login successful!" in line for line in lines)

    async def test_render_login_catches_idat_sync_error(self) -> None:
        """Report IDATSyncError via write_line without raising."""
        auth = _FakeAuthService(
            credentials=None, error=IDATSyncError("IP temporarily blocked")
        )
        lines: list[str] = []

        await render_login(
            auth,  # type: ignore[arg-type]
            read_input=lambda _p: "student@idat.edu.pe",
            read_password=lambda _p: "secret",
            write_line=lines.append,
        )

        assert any("Login failed: IP temporarily blocked" in line for line in lines)
        assert any("datacenter IP" in line for line in lines)


class _FakeSyncService:
    def __init__(
        self,
        courses: list[Course],
        events: list[object] | None = None,
        sync_error: Exception | None = None,
    ) -> None:
        self._courses = courses
        self._events = events or []
        self._sync_error = sync_error
        self.synced_to: list[tuple[int, Path]] = []

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc_val: BaseException | None,
        _exc_tb: TracebackType | None,
    ) -> None:
        return None

    async def list_courses(self) -> list[Course]:
        """Return configured courses."""
        return self._courses

    async def sync_course(
        self, course: Course, course_dir: str | Path
    ) -> AsyncIterator[object]:
        """Yield configured events or raise configured sync error."""
        self.synced_to.append((course.id, Path(course_dir)))
        if self._sync_error is not None:
            raise self._sync_error
        for event in self._events:
            yield event


class TestColabCourseSyncWidgets(unittest.IsolatedAsyncioTestCase):
    """Verify render_course_sync dropdown, streaming sync, and error handling."""

    async def test_render_course_sync_missing_credentials_notice(self) -> None:
        """Emit not-logged-in notice without calling factory or ipywidgets."""
        auth = _FakeAuthService(credentials=None)
        lines: list[str] = []

        async def fail_factory(_creds: Credentials) -> _FakeSyncService:
            raise AssertionError("sync_service_factory should not be called")

        with patch(
            "idat_sync.colab.widgets.importlib.import_module",
            side_effect=AssertionError("Should not import ipywidgets"),
        ):
            await render_course_sync(
                auth,  # type: ignore[arg-type]
                fail_factory,  # type: ignore[arg-type]
                write_line=lines.append,
            )

        assert lines == [
            "Not logged in. Please complete login in the previous cell first."
        ]

    async def test_render_course_sync_streams_events_and_links(self) -> None:
        """Sync selected Course into safe_filename folder and stream links."""
        course = Course(id=42, name="Cálculo: II")
        fake_sync = _FakeSyncService([course], events=["Event: start", "Event: done"])
        displayed, fake_import = _make_stub_colab_importer()
        lines: list[str] = []
        postprocess_calls: list[Path] = []

        async def sync_factory(_creds: Credentials) -> _FakeSyncService:
            return fake_sync

        def fake_postprocess(folder: str | Path) -> tuple[list[str], list[str]]:
            postprocess_calls.append(Path(folder))
            return ["rec-1"], ["link-1"]

        sync_root = Path("drive/MyDrive/sync")
        with patch(
            "idat_sync.colab.widgets.importlib.import_module",
            side_effect=fake_import,
        ):
            await render_course_sync(
                _FakeAuthService(credentials=cast("Credentials", {"token": "tok"})),  # type: ignore[arg-type]
                sync_factory,  # type: ignore[arg-type]
                sync_root=sync_root,
                postprocess=fake_postprocess,
                write_line=lines.append,
            )

        root_vbox = displayed[0]
        assert isinstance(root_vbox, _StubWidget)
        assert isinstance(root_vbox.children[0], _StubWidget)
        assert isinstance(root_vbox.children[1], _StubWidget)
        assert root_vbox.children[0].options == [("[42] Cálculo: II", course)]

        root_vbox.children[1].click()

        assert fake_sync.synced_to == [(42, sync_root / "Calculo II")]
        assert postprocess_calls == [sync_root / "Calculo II"]
        assert root_vbox.children[1].disabled is False
        assert "Event: start" in lines
        assert "Event: done" in lines
        assert "rec-1" in lines
        assert "link-1" in lines

    async def test_render_course_sync_skips_postprocess_on_sync_error(self) -> None:
        """Catch CredentialsExpiredError/IDATSyncError and skip postprocess."""
        for error in (
            CredentialsExpiredError("Session expired"),
            IDATSyncError("Network failure"),
        ):
            fake_sync = _FakeSyncService(
                [Course(id=7, name="Algebra")], sync_error=error
            )
            displayed, fake_import = _make_stub_colab_importer()
            lines: list[str] = []
            postprocess_called = False

            async def sync_factory(
                _creds: Credentials, svc: _FakeSyncService = fake_sync
            ) -> _FakeSyncService:
                return svc

            def fake_postprocess(_folder: str | Path) -> tuple[list[str], list[str]]:
                nonlocal postprocess_called
                postprocess_called = True
                return [], []

            with patch(
                "idat_sync.colab.widgets.importlib.import_module",
                side_effect=fake_import,
            ):
                await render_course_sync(
                    _FakeAuthService(credentials=cast("Credentials", {"token": "tok"})),  # type: ignore[arg-type]
                    sync_factory,  # type: ignore[arg-type]
                    postprocess=fake_postprocess,
                    write_line=lines.append,
                )

            root_vbox = displayed[0]
            assert isinstance(root_vbox, _StubWidget)
            assert isinstance(root_vbox.children[1], _StubWidget)
            root_vbox.children[1].click()

            assert postprocess_called is False
            assert root_vbox.children[1].disabled is False
            assert any(str(error) in line for line in lines)


if __name__ == "__main__":
    unittest.main()
