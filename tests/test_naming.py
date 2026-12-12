import json

import pytest

from uitlms.config import DEFAULT_CONFIG
from uitlms.naming import (
    categorize,
    course_folder,
    fmt_size,
    safe_name,
    semester_of,
    week_folder,
)


@pytest.fixture
def cfg():
    return json.loads(json.dumps(DEFAULT_CONFIG))


@pytest.mark.parametrize("raw, expected", [
    ("Lecture 1: Intro?.pdf", "Lecture 1 - Intro_.pdf"),
    ("CON", "_CON"),                       # reserved Windows name
    ("  tut*1 <x>.docx ", "tut_1 .docx"),
    ("midterm_2025.pdf", "midterm_2025.pdf"),
])
def test_safe_name(raw, expected):
    assert safe_name(raw) == expected


def test_safe_name_is_length_limited():
    assert len(safe_name("a" * 200)) == 90


@pytest.mark.parametrize("text, sem", [
    ("CST-1401 Java", 1), ("CS-1024", 1), ("cst 4105", 4), ("E-1101", None),
])
def test_semester_of(text, sem):
    assert semester_of(text) == sem


@pytest.mark.parametrize("texts, category", [
    (("assignment1.pdf",), "Assignments"),
    (("slides.pptx",), "Lectures"),
    (("x.pdf", "Quiz 2"), "Tests"),
    (("deitel_java.pdf", "Reference book"), "Reference Books"),
    (("random.bin",), "Others"),
])
def test_categorize(cfg, texts, category):
    assert categorize(cfg, *texts) == category


def test_course_folder():
    assert course_folder({"shortname": "CST-4105", "fullname": "Java Programming"}) \
        == "CST-4105 - Java Programming"


@pytest.mark.parametrize("section, expected", [
    ({"section": 0, "name": "General"}, "00 General"),
    ({"section": 3, "name": ""}, "Week 03"),
    ({"section": 5, "name": "Week 5 OOP"}, "05 Week 5 OOP"),
])
def test_week_folder(section, expected):
    assert week_folder(section) == expected


@pytest.mark.parametrize("n, text", [
    (0, "0 B"), (1023, "1023 B"), (2048, "2.0 KB"), (5 * 1024 ** 3, "5.0 GB"),
])
def test_fmt_size(n, text):
    assert fmt_size(n) == text
