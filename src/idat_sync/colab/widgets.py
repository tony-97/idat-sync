"""Interactive ipywidgets UI for Google Colab authentication and course sync."""

from __future__ import annotations

import asyncio
import importlib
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


class _BoxWidget(Protocol):  # pylint: disable=too-few-public-methods
    children: tuple[object, ...]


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


_BACKGROUND_TASKS: set[asyncio.Task[None]] = set()


def _spawn_task(coro: Coroutine[object, object, None]) -> None:
    task = asyncio.create_task(coro)
    _BACKGROUND_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_TASKS.discard)


async def _prompt_mfa_token(widgets: ModuleType, mfa_box: _BoxWidget) -> str:
    mfa_future: asyncio.Future[str] = asyncio.get_running_loop().create_future()
    mfa_input = widgets.Text(description="MFA Code:", placeholder="6-digit code")
    mfa_button = widgets.Button(description="Submit MFA", button_style="success")

    def on_mfa_submit(_: object) -> None:
        if not mfa_future.done():
            mfa_future.set_result(mfa_input.value.strip())
        mfa_box.children = ()

    mfa_button.on_click(on_mfa_submit)
    mfa_box.children = (widgets.HBox([mfa_input, mfa_button]),)
    return await mfa_future


def render_login(
    auth_service: AuthService,
    *,
    write_line: WriteLine = default_write_line,
) -> None:
    """Render Colab login widgets, or short-circuit if credentials already exist."""
    if auth_service.get_credentials():
        write_line("Already logged in. Run the next cell to select a course and sync.")
        return

    widgets = importlib.import_module("ipywidgets")
    display = importlib.import_module("IPython.display").display

    username_input = widgets.Text(
        description="Username:", placeholder="user@idat.edu.pe"
    )
    password_input = widgets.Password(description="Password:")
    login_button = widgets.Button(description="Login", button_style="primary")
    mfa_box = widgets.VBox([])
    login_output = widgets.Output()

    async def do_login() -> None:
        login_button.disabled = True
        with login_output:
            login_output.clear_output()
            write_line("Logging in...")
            try:
                await auth_service.login(
                    username_input.value.strip(),
                    password_input.value,
                    lambda: _prompt_mfa_token(widgets, mfa_box),
                )
                write_line(
                    "Login successful! Run the next cell to select a course and sync."
                )
            except IDATSyncError as exc:
                write_line(f"Login failed: {exc}")
                write_line(
                    "Please retry logging in later. Because this is running in a "
                    "Google Colab environment, the datacenter IP might be "
                    "temporarily blocked."
                )
            finally:
                mfa_box.children = ()
                login_button.disabled = False

    login_button.on_click(lambda _: _spawn_task(do_login()))
    display(
        widgets.VBox(
            [username_input, password_input, login_button, mfa_box, login_output]
        )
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

    async def do_sync() -> None:
        sync_button.disabled = True
        try:
            with sync_output:
                sync_output.clear_output()
                course = course_dropdown.value
                course_folder = sync_root / safe_filename(course.name)
                if await _stream_course_sync(
                    course,
                    sync_service_factory,
                    credentials,
                    course_folder,
                    write_line,
                ):
                    _emit_postprocess_links(
                        course_folder,
                        partial(postprocess_course_folder, write_line=write_line)
                        if postprocess is postprocess_course_folder
                        else postprocess,
                        write_line,
                    )
        finally:
            sync_button.disabled = False

    sync_button.on_click(lambda _: _spawn_task(do_sync()))
    importlib.import_module("IPython.display").display(
        ipywidgets.VBox([course_dropdown, sync_button, sync_output])
    )
