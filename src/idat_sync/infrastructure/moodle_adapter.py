"""Anti-corruption adapters mapping Moodle HTTP payloads to domain models."""

import html
import logging
import re
import unicodedata
from pathlib import Path
from urllib.parse import urlparse

from idat_sync.application.ports import AuthenticationError
from idat_sync.domain.content import MoodleContent, StringContent
from idat_sync.domain.course import (
    Assignment,
    Assignments,
    Course,
    CourseModule,
    CourseSection,
    ModuleContent,
)
from idat_sync.domain.path_utils import safe_path_segment, safe_suffixed_segment
from idat_sync.infrastructure.moodle_client import MoodleClient, MoodleTokenClient

_logger = logging.getLogger(__name__)


class MoodleTokenAdapter:  # pylint: disable=too-few-public-methods
    """Adapter implementing MoodleTokenPort over MoodleTokenClient."""

    def __init__(self, client: MoodleTokenClient) -> None:
        """Initialize the token adapter with a MoodleTokenClient."""
        self.client = client

    async def fetch_token(self, username: str, password: str) -> str:
        """Exchange ``username`` and ``password`` for a Moodle token."""
        payload = await self.client.request_token(username, password)
        if isinstance(payload, dict):
            if "error" in payload:
                _logger.warning("[!] Token error: %s", payload.get("error"))
                raise AuthenticationError(str(payload.get("error")))
            token = payload.get("token")
            if isinstance(token, str) and token:
                return token
        msg = (
            "Could not obtain token. Check URL/credentials or if mobile "
            "service is enabled."
        )
        _logger.warning("[!] %s", msg)
        raise AuthenticationError(msg)


class MoodleAdapter:
    """Anti-Corruption Layer mapping raw Moodle payloads into domain models."""

    def __init__(
        self,
        client: MoodleClient,
        moodle_base_url: str,
    ) -> None:
        """Initialize the adapter with a MoodleClient and base URL."""
        self.client = client
        self.moodle_host = (urlparse(moodle_base_url).hostname or "").lower()

    def can_handle(self, url: str) -> bool:
        """Return whether ``url`` belongs to the configured Moodle host."""
        return (urlparse(url).hostname or "").lower() == self.moodle_host

    async def list_url_content(
        self, url: str, filename: str, last_modified: int
    ) -> list[MoodleContent]:
        """Wrap a Moodle file URL as a single MoodleContent item."""
        # Recursive Moodle folder URLs are not expanded yet.
        return [MoodleContent(Path(safe_path_segment(filename)), last_modified, url)]

    # -------------------------------------------------------------------------
    # Internal Vendor-to-Domain Mappers
    # -------------------------------------------------------------------------

    def _to_module_content(self, raw_content: dict) -> ModuleContent:
        return ModuleContent(
            filename=raw_content.get("filename") or "",
            fileurl=raw_content.get("fileurl") or "",
            timemodified=int(raw_content.get("timemodified", 0) or 0),
            filepath=raw_content.get("filepath") or "/",
        )

    def _to_course_module(self, raw_module: dict) -> CourseModule:
        modname = raw_module.get("modname", "")
        module_name = raw_module.get("name", "")
        module_id = int(raw_module.get("id", 0))
        if modname == "assign":
            return CourseModule(id=module_id, name=module_name, is_assignment=True)
        contents = [
            self._to_module_content(item)
            for item in (raw_module.get("contents") or [])
            if isinstance(item, dict)
        ]
        return CourseModule(id=module_id, name=module_name, contents=contents)

    @staticmethod
    def _is_bibliografia_section(section_name: str) -> bool:
        normalized = "".join(
            ch
            for ch in unicodedata.normalize("NFKD", section_name)
            if not unicodedata.combining(ch)
        )
        return normalized.strip().lower() == "bibliografia"

    @staticmethod
    def _format_bibliografia_url(raw_module: dict) -> str | None:
        name = (raw_module.get("name") or "").strip()
        urls = [
            item["fileurl"]
            for item in raw_module.get("contents") or []
            if isinstance(item, dict) and item.get("fileurl")
        ]
        if urls:
            label = html.escape(name)
            return "\n".join(
                f'<p><a href="{html.escape(url, quote=True)}">'
                f"{label or html.escape(url)}</a></p>"
                for url in urls
            )
        if name:
            return f"<p>{html.escape(name)}</p>"
        return None

    def _to_course_section(self, raw_section: dict) -> CourseSection:
        sec_id = int(raw_section.get("id", 0))
        sec_name = raw_section.get("name", "")
        inline_contents: list[StringContent] = []
        if "summary" in raw_section:
            inline_contents = [
                StringContent(
                    Path(safe_suffixed_segment(sec_name, f"-[{sec_id}]-resumen.html")),
                    0,
                    [raw_section.get("summary") or ""],
                )
            ]

        is_bib = self._is_bibliografia_section(sec_name)
        inline_parts: list[str] = []
        modules: list[CourseModule] = []
        for module in raw_section.get("modules") or []:
            if not isinstance(module, dict):
                continue
            if module.get("modname") == "label":
                if desc := module.get("description", ""):
                    inline_parts.append(desc)
                continue
            if is_bib and module.get("modname") == "url":
                if entry := self._format_bibliografia_url(module):
                    inline_parts.append(entry)
                continue
            modules.append(self._to_course_module(module))

        if inline_parts:
            inline_contents.append(
                StringContent(
                    Path("bibliografia.html" if is_bib else "info.html"),
                    0,
                    ["\n".join(inline_parts)],
                )
            )
        return CourseSection(
            id=sec_id,
            name=sec_name,
            inline_contents=inline_contents,
            modules=modules,
        )

    # -------------------------------------------------------------------------
    # Domain-facing Retrieval Methods
    # -------------------------------------------------------------------------

    @staticmethod
    def _extract_section_code(shortname: object) -> str:
        match = re.search(r"-(\d+)$", str(shortname or "").strip())
        return match.group(1) if match else ""

    async def list_courses(self) -> list[Course]:
        """List all enrolled courses with basic metadata (id, name, category)."""
        raw_courses = await self.client.fetch_enrolled_courses()
        courses: list[Course] = []
        for raw in raw_courses:
            if not isinstance(raw, dict):
                continue
            course_id = raw.get("id")
            course_name = raw.get("fullname") or raw.get("shortname") or ""
            course_category = raw.get("coursecategory") or ""
            if course_id:
                courses.append(
                    Course(
                        id=int(course_id),
                        name=str(course_name),
                        category=str(course_category),
                        section_code=self._extract_section_code(raw.get("shortname")),
                    )
                )
        return courses

    async def get_course_sections(self, course_id: int) -> list[CourseSection]:
        """Retrieve sections and modules for a specific course as domain models."""
        raw_sections = await self.client.fetch_course_contents(course_id)
        return [
            self._to_course_section(raw_sec)
            for raw_sec in raw_sections
            if isinstance(raw_sec, dict)
        ]

    async def get_assignments(self) -> Assignments:
        """Retrieve all assignments across enrolled courses as domain models."""
        raw_courses = await self.client.fetch_assignments()
        items: list[Assignment] = []
        for raw_course in raw_courses:
            if not isinstance(raw_course, dict):
                continue
            cid = raw_course.get("id")
            if not cid:
                continue
            course_id = int(cid)
            for raw_assignment in raw_course.get("assignments") or []:
                if not isinstance(raw_assignment, dict):
                    continue
                assignment_id = int(raw_assignment.get("id", 0))
                assignment_name = raw_assignment.get("name") or ""
                assignment_intro = raw_assignment.get("intro") or ""
                inline_contents = [
                    StringContent(
                        Path(
                            safe_suffixed_segment(
                                assignment_name, f"-[{assignment_id}]-intro.html"
                            )
                        ),
                        int(raw_assignment.get("timemodified") or 0),
                        [assignment_intro],
                    )
                ]
                contents = [
                    self._to_module_content(att)
                    for att in (raw_assignment.get("introattachments") or [])
                    if isinstance(att, dict)
                ]
                items.append(
                    Assignment(
                        id=assignment_id,
                        module_id=int(raw_assignment.get("cmid", 0)),
                        course_id=course_id,
                        name=assignment_name,
                        inline_contents=inline_contents,
                        contents=contents,
                    )
                )
        return Assignments(items)
