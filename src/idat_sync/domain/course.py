"""Curriculum domain models and academic term helpers."""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from idat_sync.domain.content import StringContent

_TERM_PATTERN = re.compile(r"(\d{4})-(I{1,3}|IV)([A-Z]?)$")
_ROMAN_TERMS = {"I": 1, "II": 2, "III": 3, "IV": 4}


@dataclass
class ModuleContent:
    """Represents a file or content item belonging to a module or assignment."""

    filename: str
    fileurl: str
    timemodified: int = 0
    filepath: str = "/"


@dataclass
class Assignment:
    """Represents a course assignment matched to a course module."""

    id: int
    module_id: int
    course_id: int
    name: str
    inline_contents: list[StringContent] = field(default_factory=list)
    contents: list[ModuleContent] = field(default_factory=list)


class Assignments:
    """Read-only indexed collection of assignments keyed by course and module."""

    def __init__(self, items: Iterable[Assignment] = ()) -> None:
        """Index ``items`` by course ID and ``(course_id, module_id)``."""
        by_course: dict[int, list[Assignment]] = {}
        by_module: dict[tuple[int, int], Assignment] = {}
        for item in items:
            by_course.setdefault(item.course_id, []).append(item)
            by_module[(item.course_id, item.module_id)] = item
        self._by_course = {cid: tuple(group) for cid, group in by_course.items()}
        self._by_module = by_module

    def for_course(self, course_id: int) -> list[Assignment]:
        """Return all assignments belonging to ``course_id``."""
        return list(self._by_course.get(course_id, ()))

    def for_module(self, course_id: int, module_id: int) -> Assignment | None:
        """Return the assignment matching ``(course_id, module_id)``, if any."""
        return self._by_module.get((course_id, module_id))


@dataclass
class CourseModule:
    """Represents a module / activity within a course section."""

    id: int
    name: str
    inline_contents: list[StringContent] = field(default_factory=list)
    contents: list[ModuleContent] = field(default_factory=list)
    is_assignment: bool = False
    assignment: Assignment | None = None


@dataclass
class CourseSection:
    """Represents a section (topic / week) within a course."""

    id: int
    name: str
    inline_contents: list[StringContent] = field(default_factory=list)
    modules: list[CourseModule] = field(default_factory=list)


@dataclass
class Course:
    """Domain model representing a course, including its sections."""

    id: int
    name: str
    sections: list[CourseSection] = field(default_factory=list)
    category: str = ""
    section_code: str = ""
    assignments: list[Assignment] = field(default_factory=list)

    @property
    def title(self) -> str:
        """Return ``name`` without a leading ``category`` prefix, if present."""
        name = self.name.strip()
        prefix = self.category.strip()
        if (
            prefix
            and name.lower().startswith(prefix.lower())
            and len(name) > len(prefix)
            and name[len(prefix)].isspace()
        ):
            rest = name[len(prefix) :].strip()
            if rest:
                return rest
        return name

    def has_assignment_modules(self) -> bool:
        """Return whether any section contains an assignment module."""
        return any(
            module.is_assignment
            for section in self.sections
            for module in section.modules
        )

    def apply_assignments(self, assignments: Assignments) -> None:
        """Attach matching assignments onto this course and its assignment modules."""
        self.assignments = assignments.for_course(self.id)
        for section in self.sections:
            for module in section.modules:
                if not module.is_assignment:
                    continue
                matched = assignments.for_module(self.id, module.id)
                if matched is None:
                    module.assignment = None
                    module.inline_contents = []
                    module.contents = []
                    continue
                module.assignment = matched
                module.inline_contents = list(matched.inline_contents)
                module.contents = list(matched.contents)


def _match_course_term(course: Course) -> re.Match[str] | None:
    """Match the academic term token from ``course.category`` or ``course.name``."""
    source = course.category.strip()
    if not source:
        parts = course.name.split(None, 1)
        source = parts[0] if parts else ""
    return _TERM_PATTERN.search(source)


def _parse_course_term(course: Course) -> tuple[int, int, str] | None:
    """Extract a sortable (year, roman_term, suffix) key from category or name."""
    match = _match_course_term(course)
    if not match:
        return None
    year_str, roman, suffix = match.groups()
    return (int(year_str), _ROMAN_TERMS[roman], suffix)


def course_term_sort_key(course: Course) -> tuple[int, int, int, str]:
    """Return a sortable ``(has_term, year, roman_rank, suffix)`` key."""
    parsed = _parse_course_term(course)
    if parsed is None:
        return (0, 0, 0, "")
    year, roman, suffix = parsed
    return (1, year, roman, suffix)


def get_course_term(course: Course) -> str:
    """Return the normalized ``<YEAR>-<ROMAN><SUFFIX>`` term label or ``"Other"``."""
    match = _match_course_term(course)
    if not match:
        return "Other"
    year_str, roman, suffix = match.groups()
    return f"{year_str}-{roman}{suffix}"


def get_in_progress_course_ids(courses: Sequence[Course]) -> set[int]:
    """Return IDs of courses belonging to the highest academic term."""
    ranked = [
        (course.id, term)
        for course in courses
        if (term := _parse_course_term(course)) is not None
    ]
    if not ranked:
        return set()
    max_term = max(term for _, term in ranked)
    return {course_id for course_id, term in ranked if term == max_term}


__all__ = [
    "Assignment",
    "Assignments",
    "Course",
    "CourseModule",
    "CourseSection",
    "ModuleContent",
    "course_term_sort_key",
    "get_course_term",
    "get_in_progress_course_ids",
]
