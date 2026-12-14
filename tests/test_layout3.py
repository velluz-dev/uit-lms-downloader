import pytest

from uitlms.layout import TYPE_DIRS, course_dir3, dir_semester, layout_of, target_rel

CRS = "UIT_lms/Semester 5/CST-3115"


def test_course_dir3():
    assert course_dir3("lms", "CST-3115", 5) == CRS
    assert course_dir3("archive", "CST-1401", 1) == "Archive/Semester 1/CST-1401"
    assert course_dir3("archive", "English for Communication", None) == \
        "Archive/Other/English for Communication"


def test_type_folder_names_only_in_path():
    assert TYPE_DIRS == {"Lectures": "Lecture", "Tutorials": "Tuto", "Assignments": "Assignment",
                         "Tests": "Test", "Reference Books": "Ref_book", "Others": "other"}
    for cat, folder in TYPE_DIRS.items():
        assert target_rel(CRS, cat, "02 Tutorials", [], "a.pdf", 30, layout=3) == \
            f"{CRS}/{folder}/a.pdf"
    assert target_rel(CRS, "Lectures", "02 Tutorials", [], "a.pdf", 30) == f"{CRS}/Lectures/a.pdf"


def test_layout3_keeps_topic_and_moodle_folder():
    topic = "05 Logic Simplification with Boolean Algebra"
    assert target_rel(CRS, "Lectures", topic, ["Prolog Materials"], "a.pdf", 30, layout=3) == \
        f"{CRS}/Lecture/{topic}/Prolog Materials/a.pdf"
    assert target_rel(CRS, "Tutorials", "02 Tutorials", ["A", "B"], "x.txt", 30, layout=3) == \
        f"{CRS}/Tuto/A - B/x.txt"


def test_layout3_path_length_shortening_order():
    week = "05 " + "Logic Simplification with Boolean Algebra " * 3
    sub = ["Lecture Videos (Logic Simplification with Boolean Algebra and DeMorgan)"]
    fname = "04 Lecture Videos (Boolean Algebra and Logic Simplification) " * 2 + ".zip"
    for root_len in (60, 120, 150):
        out = target_rel(CRS, "Lectures", week, sub, fname, root_len, layout=3)
        assert root_len + 1 + len(out) <= 235, root_len
        assert out.startswith(CRS + "/Lecture/")           # the course is never shortened
        assert out.endswith(".zip")
    # A little too long: only the topic gets shorter, the Moodle folder and file stay.
    short_sub, short_name = ["Videos"], "a.zip"
    full = target_rel(CRS, "Lectures", week, short_sub, short_name, 30, layout=3)
    trimmed = target_rel(CRS, "Lectures", week, short_sub, short_name, 235 - len(full) + 10,
                         layout=3)
    assert trimmed.endswith("/Videos/a.zip") and len(trimmed) < len(full)


@pytest.mark.parametrize("rel,layout", [
    ("UIT_lms/Semester 5/CST-3115/Lecture/a.pdf", 3),
    ("Archive/Other/English/Tuto/a.pdf", 3),
    ("Semester 4/CST-4104 Artificial Intelligence/Tutorials/AI.pdf", 2),
    ("Other courses/Library Orientation/Others/a.pdf", 2),
    ("LMS Archive/CST-4104 AI - 2026S2D/Lectures/02 Tutorials/AI.pdf", 1),
    ("CST-3115 - CST-3115 Software/Lectures/Week 01/a.pdf", 1),
])
def test_layout_of(rel, layout):
    assert layout_of(rel) == layout


@pytest.mark.parametrize("course,sem", [
    ("UIT_lms/Semester 5/CST-3115", 5), ("Archive/Semester 12/CST-1401", 12),
    ("Archive/Other/English", None), ("Semester 4/CST-4104 Artificial Intelligence", 4),
    ("LMS Archive/CST-3102-Sec-D - CST-3102_Data Structures", 3),
    ("Other courses/Library Orientation", None),
])
def test_dir_semester(course, sem):
    assert dir_semester(course) == sem
