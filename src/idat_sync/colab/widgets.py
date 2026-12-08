"""Interactive ipywidgets UI for Google Colab authentication and course sync."""

from __future__ import annotations

import asyncio
import getpass
import importlib
import queue
import threading
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from idat_sync.application.exceptions import CredentialsExpiredError, IDATSyncError
from idat_sync.colab.postprocess import default_write_line, postprocess_course_folder
from idat_sync.domain.path_utils import safe_filename

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Coroutine
    from types import ModuleType

    from idat_sync.application.auth_service import AuthService
    from idat_sync.application.ports import Credentials
    from idat_sync.application.sync_service import IDATSync
    from idat_sync.domain.course import Course

    WriteLine = Callable[[str], None]
    SyncServiceFactory = Callable[[Credentials], Awaitable[IDATSync]]
    PostprocessFn = Callable[[Path], tuple[list[str], list[str]]]


class _DropdownWidget(Protocol):  # pylint: disable=too-few-public-methods
    value: Course


class _ButtonWidget(Protocol):  # pylint: disable=too-few-public-methods
    disabled: bool

    def on_click(self, callback: Callable[[object], object]) -> None:
        """Register click callback."""


class _OutputWidget(Protocol):
    def __enter__(self) -> object:
        """Enter output capture context."""

    def __exit__(self, *args: object) -> None:
        """Exit output capture context."""

    def clear_output(self) -> None:
        """Clear captured output."""


def _run_streaming_in_thread(
    coro_factory: Callable[[WriteLine], Coroutine[object, object, None]],
    output_widget: _OutputWidget,
    write_line: WriteLine,
) -> None:
    """Run an async job on a worker thread while draining output on the main thread."""
    lines_queue: queue.Queue[str | None] = queue.Queue()

    def runner() -> None:
        try:
            asyncio.run(coro_factory(lines_queue.put))
        except Exception as exc:
            lines_queue.put(f"Unexpected error: {exc}")
        finally:
            lines_queue.put(None)

    worker = threading.Thread(target=runner, daemon=True)
    worker.start()
    try:
        with output_widget:
            output_widget.clear_output()
            while (line := lines_queue.get()) is not None:
                write_line(line)
    finally:
        worker.join()


async def render_login(
    auth_service: AuthService,
    *,
    read_input: Callable[[str], str] = input,
    read_password: Callable[[str], str] = getpass.getpass,
    write_line: WriteLine = default_write_line,
) -> None:
    """Prompt for Colab credentials via cell stdin, or short-circuit if logged in."""
    if auth_service.get_credentials():
        write_line("Already logged in. Run the next cell to select a course and sync.")
        return

    username = read_input("Username (user@idat.edu.pe): ").strip()
    password = read_password("Password: ")
    write_line("Logging in...")

    async def get_mfa_token() -> str:
        return read_input("MFA Code (6-digit): ").strip()

    try:
        await auth_service.login(username, password, get_mfa_token)
        write_line("Login successful! Run the next cell to select a course and sync.")
    except IDATSyncError as exc:
        write_line(f"Login failed: {exc}")
        write_line(
            "Please retry logging in later. Because this is running in a "
            "Google Colab environment, the datacenter IP might be "
            "temporarily blocked."
        )


async def _stream_course_sync(
    course: Course,
    sync_service_factory: SyncServiceFactory,
    credentials: Credentials,
    course_folder: Path,
    write_line: WriteLine,
) -> bool:
    write_line(f"Syncing: {course.name} (id={course.id}) ...")
    try:
        async with await sync_service_factory(credentials) as idat_sync:
            async for event in idat_sync.sync_course(course, course_folder):
                write_line(str(event))
    except CredentialsExpiredError as exc:
        write_line(
            f"Credentials expired: {exc}. Please re-run login in the previous cell."
        )
        return False
    except IDATSyncError as exc:
        write_line(f"Sync failed: {exc}")
        return False
    return True


def _emit_postprocess_links(
    course_folder: Path,
    postprocess: PostprocessFn,
    write_line: WriteLine,
) -> None:
    recordings, links = postprocess(course_folder)
    write_line("=========Recordings=======")
    for recording in recordings:
        write_line(recording)
    write_line("=========Links=======")
    for link in links:
        write_line(link)


def _build_sync_widgets(
    widgets: ModuleType, courses: list[Course]
) -> tuple[_DropdownWidget, _ButtonWidget, _OutputWidget]:
    course_dropdown = widgets.Dropdown(
        options=[(f"[{c.id}] {c.name}", c) for c in courses],
        description="Course:",
        layout=widgets.Layout(width="600px"),
    )
    sync_button = widgets.Button(description="Sync Course", button_style="primary")
    sync_output = widgets.Output()
    return course_dropdown, sync_button, sync_output


async def _fetch_courses(
    sync_service_factory: SyncServiceFactory,
    credentials: Credentials,
) -> list[Course]:
    async with await sync_service_factory(credentials) as idat_sync:
        return await idat_sync.list_courses()


async def render_course_sync(
    auth_service: AuthService,
    sync_service_factory: SyncServiceFactory,
    *,
    sync_root: Path = Path("drive/MyDrive/sync"),
    postprocess: PostprocessFn = postprocess_course_folder,
    write_line: WriteLine = default_write_line,
) -> None:
    """Render Colab course selection and sync widgets."""
    credentials = auth_service.get_credentials()
    if not credentials:
        write_line("Not logged in. Please complete login in the previous cell first.")
        return

    courses = await _fetch_courses(sync_service_factory, credentials)
    ipywidgets = importlib.import_module("ipywidgets")
    course_dropdown, sync_button, sync_output = _build_sync_widgets(ipywidgets, courses)

    def on_sync_click(_: object) -> None:
        sync_button.disabled = True
        course = course_dropdown.value
        course_folder = sync_root / safe_filename(course.name)

        async def do_sync(emit: WriteLine) -> None:
            if await _stream_course_sync(
                course,
                sync_service_factory,
                credentials,
                course_folder,
                emit,
            ):
                _emit_postprocess_links(
                    course_folder,
                    partial(postprocess_course_folder, write_line=emit)
                    if postprocess is postprocess_course_folder
                    else postprocess,
                    emit,
                )

        try:
            _run_streaming_in_thread(do_sync, sync_output, write_line)
        finally:
            sync_button.disabled = False

    sync_button.on_click(on_sync_click)
    importlib.import_module("IPython.display").display(
        ipywidgets.VBox([course_dropdown, sync_button, sync_output])
    )
