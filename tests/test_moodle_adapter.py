"""Unit tests for MoodleAdapter and MoodleTokenAdapter."""

import asyncio
import inspect
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

from idat_sync.application.ports import (
    AuthenticationError,
    CourseGateway,
    RemoteServiceError,
)
from idat_sync.domain.content import MoodleContent, StringContent
from idat_sync.domain.course import (
    Assignment,
    Assignments,
    Course,
    CourseSection,
    ModuleContent,
)
from idat_sync.infrastructure.moodle_adapter import MoodleAdapter, MoodleTokenAdapter
from idat_sync.infrastructure.moodle_client import MoodleClient, MoodleTokenClient


class TestMoodleAdapter(unittest.TestCase):
    """Tests for MoodleAdapter URL matching and vendor-to-domain mapping."""

    def setUp(self):
        """Initialize a MoodleAdapter with a mocked MoodleClient."""
        self.mock_client = MagicMock(spec=MoodleClient)
        self.adapter = MoodleAdapter(
            client=self.mock_client,
            moodle_base_url="https://aulavirtual.idat.edu.pe",
        )

    def test_can_handle(self):
        """Match Moodle host URLs and reject SharePoint URLs."""
        assert self.adapter.can_handle(
            "https://aulavirtual.idat.edu.pe/mod/resource/view.php?id=123"
        )
        assert not self.adapter.can_handle(
            "https://idat628.sharepoint.com/sites/my_site"
        )

    def test_can_handle_uses_injected_moodle_base_url_host(self):
        """Use the injected moodle_base_url host for can_handle checks."""
        custom_adapter = MoodleAdapter(
            client=self.mock_client,
            moodle_base_url="https://lms.example.edu/portal",
        )
        assert custom_adapter.can_handle(
            "https://lms.example.edu/mod/resource/view.php?id=1"
        )
        assert not custom_adapter.can_handle(
            "https://aulavirtual.idat.edu.pe/mod/resource/view.php?id=1"
        )

    def test_list_url_content(self):
        """Wrap a Moodle URL as a single MoodleContent item."""
        items = asyncio.run(
            self.adapter.list_url_content(
                "https://aulavirtual.idat.edu.pe/file.pdf", "file.pdf", 123456
            )
        )
        assert len(items) == 1
        assert isinstance(items[0], MoodleContent)
        assert items[0].path == Path("file.pdf")
        assert items[0].filename == "file.pdf"
        assert items[0].last_modified == 123456

    def test_list_courses_converts_to_domain_models(self):
        """Convert raw enrolled course dicts into Course domain models."""
        self.mock_client.fetch_enrolled_courses = AsyncMock(
            return_value=[
                {
                    "id": 10,
                    "fullname": "Software Engineering",
                    "shortname": "0281.5680.13802.12SEM-679865",
                    "coursecategory": "IV.01.2026-III",
                },
                {"id": 20, "fullname": "", "shortname": "DB101"},
            ]
        )

        courses = asyncio.run(self.adapter.list_courses())

        assert len(courses) == 2
        for c in courses:
            assert isinstance(c, Course)
            assert not isinstance(c, dict)
            assert c.sections == []

        assert courses[0].id == 10
        assert courses[0].name == "Software Engineering"
        assert courses[0].category == "IV.01.2026-III"
        assert courses[0].section_code == "679865"
        assert courses[1].id == 20
        assert courses[1].name == "DB101"
        assert not courses[1].category
        assert not courses[1].section_code
        self.mock_client.fetch_assignments.assert_not_called()
        self.mock_client.fetch_course_contents.assert_not_called()

    def test_section_summary_generates_inline_content(self):
        """Map section summary HTML to a StringContent artifact."""
        raw_section = {
            "id": 1,
            "name": "Week 1",
            "summary": "<p>Introduction</p>",
            "modules": [],
        }

        section = self.adapter._to_course_section(raw_section)  # noqa: SLF001  # pylint: disable=protected-access

        assert isinstance(section, CourseSection)
        assert section.id == 1
        assert section.name == "Week 1"
        assert not hasattr(section, "summary")
        assert len(section.inline_contents) == 1
        summary_content = section.inline_contents[0]
        assert isinstance(summary_content, StringContent)
        assert summary_content.path == Path("Week 1-[1]-resumen.html")
        assert summary_content.contents == ["<p>Introduction</p>"]

    def test_consolidates_section_labels_into_info_html_and_ignores_empty(self):
        """Consolidate non-empty label descriptions into info.html."""
        self.mock_client.fetch_course_contents = AsyncMock(
            return_value=[
                {
                    "id": 1,
                    "name": "Week 1",
                    "summary": "<p>Intro</p>",
                    "modules": [
                        {
                            "id": 101,
                            "name": "Notice 1",
                            "modname": "label",
                            "description": "<p>First</p>",
                        },
                        {
                            "id": 102,
                            "name": "Blank Notice",
                            "modname": "label",
                            "description": "",
                        },
                        {
                            "id": 103,
                            "name": "Notice 2",
                            "modname": "label",
                            "description": "<p>Second</p>",
                        },
                        {
                            "id": 104,
                            "name": "Slides",
                            "modname": "resource",
                            "contents": [
                                {
                                    "filename": "slides.pdf",
                                    "fileurl": "https://aulavirtual/slides.pdf",
                                    "timemodified": 100,
                                }
                            ],
                        },
                    ],
                },
                {
                    "id": 2,
                    "name": "Empty Labels",
                    "modules": [
                        {
                            "id": 201,
                            "name": "Blank",
                            "modname": "label",
                            "description": "",
                        }
                    ],
                },
            ]
        )

        sections = asyncio.run(self.adapter.get_course_sections(10))

        assert len(sections) == 2
        sec1 = sections[0]
        assert len(sec1.inline_contents) == 2
        assert sec1.inline_contents[0].path == Path("Week 1-[1]-resumen.html")
        assert sec1.inline_contents[1].path == Path("info.html")
        assert sec1.inline_contents[1].contents == ["<p>First</p>\n<p>Second</p>"]
        assert len(sec1.modules) == 1
        assert sec1.modules[0].name == "Slides"

        sec2 = sections[1]
        assert sec2.inline_contents == []
        assert sec2.modules == []

    def test_bibliografia_section_dumps_labels_and_escaped_urls(self):
        """Dump labels and escaped URLs in Bibliografia into bibliografia.html."""
        self.mock_client.fetch_course_contents = AsyncMock(
            return_value=[
                {
                    "id": 10,
                    "name": " Bibliografía ",
                    "modules": [
                        {
                            "id": 301,
                            "name": "E-Libro",
                            "modname": "label",
                            "description": (
                                "<p><strong>Base de datos E-Libro:</strong></p>"
                            ),
                        },
                        {
                            "id": 302,
                            "name": "Libro <A & B>",
                            "modname": "url",
                            "contents": [
                                {
                                    "filename": "Libro",
                                    "fileurl": "https://elibro.net/es/titulos/1?a=1&b=2",
                                    "timemodified": 100,
                                }
                            ],
                        },
                        {
                            "id": 303,
                            "name": "Blank",
                            "modname": "label",
                            "description": "",
                        },
                        {
                            "id": 304,
                            "name": "Guía",
                            "modname": "resource",
                            "contents": [
                                {
                                    "filename": "guia.pdf",
                                    "fileurl": "https://aulavirtual/guia.pdf",
                                    "timemodified": 200,
                                }
                            ],
                        },
                    ],
                },
                {
                    "id": 11,
                    "name": "bibliografia",
                    "modules": [],
                },
            ]
        )

        sections = asyncio.run(self.adapter.get_course_sections(10))

        assert len(sections) == 2
        bib = sections[0]
        assert len(bib.inline_contents) == 1
        assert bib.inline_contents[0].path == Path("bibliografia.html")
        assert bib.inline_contents[0].contents == [
            (
                "<p><strong>Base de datos E-Libro:</strong></p>\n"
                '<p><a href="https://elibro.net/es/titulos/1?a=1&amp;b=2">'
                "Libro &lt;A &amp; B&gt;</a></p>"
            )
        ]
        assert len(bib.modules) == 1
        assert bib.modules[0].name == "Guía"

        empty_bib = sections[1]
        assert empty_bib.inline_contents == []
        assert empty_bib.modules == []

    def test_get_course_sections_flags_assign_modules_without_assignments(self):
        """Flag assign modules with is_assignment=True without fetch_assignments."""
        self.mock_client.fetch_course_contents = AsyncMock(
            return_value=[
                {
                    "id": 1,
                    "name": "Topic 1",
                    "summary": "Intro",
                    "modules": [
                        {
                            "id": 999,
                            "name": "Assignment Module",
                            "modname": "assign",
                            "contents": [],
                        },
                        {
                            "id": 1000,
                            "name": "Slides",
                            "modname": "resource",
                            "contents": [
                                {
                                    "filename": "slides.pdf",
                                    "fileurl": "https://aulavirtual/slides.pdf",
                                    "timemodified": 100,
                                }
                            ],
                        },
                    ],
                }
            ]
        )

        sections = asyncio.run(self.adapter.get_course_sections(42))

        self.mock_client.fetch_course_contents.assert_awaited_once_with(42)
        self.mock_client.fetch_assignments.assert_not_called()
        assert len(sections) == 1
        assign_mod, regular_mod = sections[0].modules
        assert assign_mod.id == 999
        assert assign_mod.is_assignment is True
        assert assign_mod.assignment is None
        assert assign_mod.inline_contents == []
        assert assign_mod.contents == []
        assert regular_mod.is_assignment is False
        assert regular_mod.assignment is None
        assert len(regular_mod.contents) == 1

    def test_get_assignments_returns_domain_assignments_without_caching(self):
        """Map mod_assign_get_assignments payloads to Assignments and never cache."""
        self.mock_client.fetch_assignments = AsyncMock(
            side_effect=[
                [
                    {
                        "id": 42,
                        "assignments": [
                            {
                                "id": 501,
                                "cmid": 201,
                                "name": "Lab 1",
                                "intro": "<p>Lab info</p>",
                                "timemodified": 1751550162,
                                "introattachments": [
                                    {
                                        "filename": "instructions.pdf",
                                        "fileurl": "https://aulavirtual/instructions.pdf",
                                        "timemodified": 1690000000,
                                    }
                                ],
                            }
                        ],
                    }
                ],
                [
                    {
                        "id": 42,
                        "assignments": [
                            {
                                "id": 501,
                                "cmid": 201,
                                "name": "Lab 1 Updated",
                                "intro": "<p>New</p>",
                            }
                        ],
                    }
                ],
            ]
        )

        async def exercise():
            first = await self.adapter.get_assignments()
            second = await self.adapter.get_assignments()
            return first, second

        first, second = asyncio.run(exercise())

        assert self.mock_client.fetch_assignments.await_count == 2
        assert isinstance(first, Assignments)
        assign = first.for_module(42, 201)
        assert isinstance(assign, Assignment)
        assert assign.id == 501
        assert assign.module_id == 201
        assert assign.course_id == 42
        assert assign.name == "Lab 1"
        assert len(assign.inline_contents) == 1
        assert assign.inline_contents[0].path == Path("Lab 1-[501]-intro.html")
        assert assign.inline_contents[0].last_modified == 1751550162
        assert assign.inline_contents[0].contents == ["<p>Lab info</p>"]
        assert len(assign.contents) == 1
        assert assign.contents[0].filename == "instructions.pdf"

        updated = second.for_module(42, 201)
        assert updated is not None
        assert updated.inline_contents[0].contents == ["<p>New</p>"]

    def test_moodle_adapter_and_gateway_are_stateless_and_remove_legacy_methods(self):
        """Ensure legacy cache/populate methods and attributes are removed."""
        removed = (
            "_assignments_cache",
            "_get_assignments_by_course",
            "populate_course_sections",
            "invalidate_cache",
            "get_courses_with_contents",
            "get_courses",
            "get_all_courses_contents",
        )
        for attr in removed:
            assert not hasattr(self.adapter, attr), f"MoodleAdapter still has {attr}"
            assert not hasattr(CourseGateway, attr), f"CourseGateway still has {attr}"
        assert hasattr(CourseGateway, "get_course_sections")
        assert hasattr(CourseGateway, "get_assignments")

    def test_sanitizes_unsafe_inline_and_resource_filenames(self):
        """Sanitize unsafe filenames while preserving accents and suffixes."""
        long_title = "Tema " + "a" * 120
        self.mock_client.fetch_enrolled_courses = AsyncMock(
            return_value=[{"id": 10, "fullname": "Curso"}]
        )
        self.mock_client.fetch_assignments = AsyncMock(
            return_value=[
                {
                    "id": 10,
                    "assignments": [
                        {"id": 99, "cmid": 20, "name": long_title, "intro": "<p>x</p>"}
                    ],
                }
            ]
        )
        self.mock_client.fetch_course_contents = AsyncMock(
            return_value=[
                {
                    "id": 12,
                    "name": long_title,
                    "summary": "<p>s</p>",
                    "modules": [
                        {
                            "id": 1,
                            "modname": "label",
                            "name": "Aviso: CON/1",
                            "description": "<p>l</p>",
                        },
                        {
                            "id": 2,
                            "modname": "label",
                            "name": "CON",
                            "description": "<p>c</p>",
                        },
                        {"id": 20, "modname": "assign", "name": "Ignored"},
                    ],
                }
            ]
        )

        async def exercise():
            courses = await self.adapter.list_courses()
            courses[0].sections = await self.adapter.get_course_sections(courses[0].id)
            assignments = await self.adapter.get_assignments()
            courses[0].apply_assignments(assignments)
            resolved = await self.adapter.list_url_content(
                "https://aulavirtual.idat.edu.pe/f.pdf", "Guía: Tema 1/2?.pdf", 123
            )
            reserved = await self.adapter.list_url_content(
                "https://aulavirtual.idat.edu.pe/c.txt", "CON.txt", 123
            )
            return courses, resolved, reserved

        courses, resolved, reserved = asyncio.run(exercise())
        sec = courses[0].sections[0]
        sec_path = sec.inline_contents[0].path.name
        assert len(sec_path) <= 100
        assert sec_path.endswith("-[12]-resumen.html")

        assert len(sec.inline_contents) == 2
        assert sec.inline_contents[1].path == Path("info.html")
        assert sec.inline_contents[1].contents == ["<p>l</p>\n<p>c</p>"]
        assert len(sec.modules) == 1
        assign_path = sec.modules[0].inline_contents[0].path.name
        assert len(assign_path) <= 100
        assert assign_path.endswith("-[99]-intro.html")

        assert resolved[0].path == Path("Guía Tema 1 2.pdf")
        assert reserved[0].path == Path("_CON.txt")

    def test_moodle_adapter_does_not_expose_token(self):
        """Ensure MoodleAdapter does not expose a token attribute."""
        assert not hasattr(MoodleAdapter, "token")
        assert not hasattr(self.adapter, "token")

    def test_get_course_sections_and_assignments_preserve_module_content_filepath(self):
        """Preserve Moodle folder/attachment filepath values on ModuleContent."""
        self.mock_client.fetch_assignments = AsyncMock(
            return_value=[
                {
                    "id": 10,
                    "assignments": [
                        {
                            "id": 1,
                            "cmid": 51,
                            "name": "Task",
                            "intro": "<p>t</p>",
                            "introattachments": [
                                {
                                    "filename": "rubric.pdf",
                                    "filepath": "/Rubrics/",
                                    "fileurl": "https://aulavirtual.idat.edu.pe/rubric.pdf",
                                    "timemodified": 100,
                                }
                            ],
                        }
                    ],
                }
            ]
        )
        self.mock_client.fetch_course_contents = AsyncMock(
            return_value=[
                {
                    "id": 1,
                    "name": "S1",
                    "summary": "",
                    "modules": [
                        {
                            "id": 50,
                            "modname": "folder",
                            "name": "Carpeta",
                            "contents": [
                                {
                                    "filename": "guia.pdf",
                                    "filepath": "/Parte 1/",
                                    "fileurl": "https://aulavirtual.idat.edu.pe/1/guia.pdf",
                                    "timemodified": 10,
                                },
                                {
                                    "filename": "flat.pdf",
                                    "filepath": "",
                                    "fileurl": "https://aulavirtual.idat.edu.pe/flat.pdf",
                                    "timemodified": 20,
                                },
                                {
                                    "filename": "default.pdf",
                                    "fileurl": "https://aulavirtual.idat.edu.pe/default.pdf",
                                    "timemodified": 30,
                                },
                            ],
                        },
                        {"id": 51, "modname": "assign", "name": "Task"},
                    ],
                }
            ]
        )

        async def exercise():
            course = Course(id=10, name="C10")
            course.sections = await self.adapter.get_course_sections(10)
            course.apply_assignments(await self.adapter.get_assignments())
            return course

        course = asyncio.run(exercise())

        folder_contents = course.sections[0].modules[0].contents
        assert [c.filepath for c in folder_contents] == ["/Parte 1/", "/", "/"]
        assign_contents = course.sections[0].modules[1].contents
        assert assign_contents[0].filepath == "/Rubrics/"

    def test_null_json_fields_are_coerced(self):
        """Coerce null JSON fields safely and omit filesize on ModuleContent."""
        assert not hasattr(
            ModuleContent("a.pdf", "https://example.com/a.pdf"), "filesize"
        )

        self.mock_client.fetch_assignments = AsyncMock(
            return_value=[
                {
                    "id": 20,
                    "assignments": [
                        {
                            "id": 900,
                            "cmid": 60,
                            "name": "Null Task",
                            "intro": None,
                            "introattachments": None,
                        }
                    ],
                },
                {"id": 21, "assignments": None},
            ]
        )
        self.mock_client.fetch_course_contents = AsyncMock(
            return_value=[
                {
                    "id": 1,
                    "name": "Week 1",
                    "summary": None,
                    "modules": [
                        {
                            "id": 59,
                            "modname": "resource",
                            "name": "Res",
                            "contents": None,
                        },
                        {"id": 60, "modname": "assign", "name": "Null Task"},
                    ],
                },
                {"id": 2, "name": "Week 2", "modules": None},
            ]
        )

        async def exercise():
            course = Course(id=20, name="C20")
            course.sections = await self.adapter.get_course_sections(20)
            course.apply_assignments(await self.adapter.get_assignments())
            return course

        course = asyncio.run(exercise())

        assert course.sections[0].inline_contents[0].rendered_bytes() is None
        assert course.sections[0].modules[0].contents == []
        assign_mod = course.sections[0].modules[1]
        assert assign_mod.inline_contents[0].rendered_bytes() is None
        assert assign_mod.contents == []
        assert course.sections[1].modules == []


class TestMoodleTokenAdapter(unittest.TestCase):
    """Tests for MoodleTokenAdapter token exchange and error mapping."""

    def test_requires_client_without_base_url(self):
        """Require client argument and omit base_url from constructor."""
        with self.assertRaisesRegex(TypeError, "client"):
            MoodleTokenAdapter()  # type: ignore[call-arg]  # pylint: disable=no-value-for-parameter
        assert (
            "base_url" not in inspect.signature(MoodleTokenAdapter.__init__).parameters
        )

    def test_fetch_token_delegates_to_client_and_returns_token(self):
        """Delegate token fetch to MoodleTokenClient and return token string."""
        mock_client = MagicMock(spec=MoodleTokenClient)
        mock_client.request_token = AsyncMock(return_value={"token": "tok123"})

        adapter = MoodleTokenAdapter(mock_client)
        token = asyncio.run(adapter.fetch_token("jdoe", "pw"))

        assert token == "tok123"  # noqa: S105
        mock_client.request_token.assert_awaited_once_with("jdoe", "pw")

    def test_fetch_token_raises_and_logs_warning_on_error_or_missing_token(self):
        """Log warning and raise AuthenticationError on error or missing token."""
        for payload in [
            {"error": "Invalid login"},
            {"error": "Invalid login", "token": "ignored"},
            {},
            {"token": ""},
            {"token": 123},
            None,
            [],
            "unexpected",
        ]:
            with self.subTest(payload=payload):
                mock_client = MagicMock(spec=MoodleTokenClient)
                mock_client.request_token = AsyncMock(return_value=payload)
                adapter = MoodleTokenAdapter(mock_client)

                with (
                    self.assertLogs(
                        "idat_sync.infrastructure.moodle_adapter", level="WARNING"
                    ) as cm,
                    self.assertRaises(AuthenticationError),
                ):
                    asyncio.run(adapter.fetch_token("jdoe", "bad"))

                assert any("[!]" in msg for msg in cm.output)

    def test_fetch_token_propagates_client_http_error(self):
        """Propagate RemoteServiceError from MoodleTokenClient."""
        mock_client = MagicMock(spec=MoodleTokenClient)
        mock_client.request_token = AsyncMock(
            side_effect=RemoteServiceError("HTTP 500 from Moodle login endpoint.")
        )
        adapter = MoodleTokenAdapter(mock_client)

        with self.assertRaisesRegex(RemoteServiceError, "HTTP 500"):
            asyncio.run(adapter.fetch_token("jdoe", "pw"))


if __name__ == "__main__":
    unittest.main()
