import pytest

from uitlms.naming import course_dir, course_dir_name, note_new_semesters, safe_name, semester_dir

A = "LMS Archive/"
REAL = [
    (A + "CST-1201-D - CST-1201_Calculus", "CST-1201 Calculus"),
    (A + "CST-1301-D - CST-1301_Introduction to Business and Fundamentals of Information S",
     "CST-1301 Introduction to Business and Fundamentals of Information"),
    (A + "CST-1401-D - CST-1401_Digital Fundamentals of Computer Systems",
     "CST-1401 Digital Fundamentals of Computer Systems"),
    (A + "CST-1501-D - CST-1501_Integrating Critical Thought and Language Skills",
     "CST-1501 Integrating Critical Thought and Language Skills"),
    (A + "CST-1601-D - CST-1601_Myanmar Literature", "CST-1601 Myanmar Literature"),
    (A + "CST-1701-D - CST-1701_Physics (Mechanics and Electromagnetism)",
     "CST-1701 Physics (Mechanics and Electromagnetism)"),
    (A + "CST-2101-SEM-II-D - CST-2101 Programming in C++ (Cornerstone Project)",
     "CST-2101 Programming in C++ (Cornerstone Project)"),
    (A + "CST-2202-SEM-II-D - CST-2202 Discrete Mathematics", "CST-2202 Discrete Mathematics"),
    (A + "CST-2302-SEM-II-D - CST-2302 Web Technology", "CST-2302 Web Technology"),
    (A + "CST-2303-SEM-II-D - CST-2303 Human Computer Interaction and Information Security",
     "CST-2303 Human Computer Interaction and Information Security"),
    (A + "CST-2402-SEM-II-D - CST-2402 Networking Fundamentals", "CST-2402 Networking Fundamentals"),
    (A + "CST-2502-SEM-II-D - CST-2502 Professional Communications",
     "CST-2502 Professional Communications"),
    (A + "CST-2602-SEM-II-D - CST-2602 Myanmar Literature and Language (Social Communicati",
     "CST-2602 Myanmar Literature and Language"),
    (A + "CST-3102-Sec-D - CST-3102_Data Structures and Algorithms",
     "CST-3102 Data Structures and Algorithms"),
    (A + "CST-3103-Sec-D - CST-3103_Operating Systems Fundamentals",
     "CST-3103 Operating Systems Fundamentals"),
    (A + "CST-3203-Sec-D - CST-3203_Engineering Mathematics", "CST-3203 Engineering Mathematics"),
    (A + "CST-3304-Sec-D - CST-3304_Database Management Systems",
     "CST-3304 Database Management Systems"),
    (A + "CST-3305-Sec-D - CST-3305_Software Requirement Analysis and Design",
     "CST-3305 Software Requirement Analysis and Design"),
    (A + "CST-3403-Sec-D - CST-3403_Electronic Devices (Cornerstone Project)",
     "CST-3403 Electronic Devices (Cornerstone Project)"),
    (A + "CST-4104 Artificial Intelligence - 2026S2D - CST-4104 Artificial Intelligence",
     "CST-4104 Artificial Intelligence"),
    (A + "CST-4105 Enterprise Applications Development using Java (Keystone Project) - 202",
     "CST-4105 Enterprise Applications Development using Java"),
    (A + "CST-4204 Linear Algebra - 2026S2D - CST-4204 Linear Algebra", "CST-4204 Linear Algebra"),
    (A + "CST-4306 Management Principles and Engineering Economics - 2026S2D - CST-4306 Ma",
     "CST-4306 Management Principles and Engineering Economics"),
    (A + "CST-4404 Network Design and Engineering - 2026S2D - CST-4404 Network Design and",
     "CST-4404 Network Design and Engineering"),
    (A + "CST-4405 Computer Architecture and Organization - 2026S2D - CST-4405 Computer Ar",
     "CST-4405 Computer Architecture and Organization"),
]


@pytest.mark.parametrize("stored,expected", REAL)
def test_course_dir_name_real(stored, expected):
    out = course_dir_name(stored)
    assert out == expected
    assert len(out) <= 70
    assert out == safe_name(out)
    assert course_dir_name(stored) == out          # stable


def test_course_dir_name_from_moodle():
    assert course_dir_name("CST-4104 Artificial Intelligence - 2026S2D",
                           "CST-4104 Artificial Intelligence") == "CST-4104 Artificial Intelligence"
    assert course_dir_name("CST-3304-Sec-D", "CST-3304_Database Management Systems") == \
        "CST-3304 Database Management Systems"
    assert course_dir_name("CST-4104", "") == "CST-4104"


def test_course_dir_name_drops_a_year_tag_before_the_code():
    assert course_dir_name("2026-2027-T1-Y3-KE-CST-3115-Sec-D", "CST-3115 Linear Algebra") == \
        "CST-3115 Linear Algebra"


def test_course_dir_name_without_code():
    assert course_dir_name("Library Orientation", "") == "Library Orientation"
    assert course_dir_name("", "") == "Course"


def test_semester_dir_and_course_dir():
    assert semester_dir(4) == "Semester 4"
    assert semester_dir(None) == "Other courses"
    assert course_dir("CST-1401-D", "CST-1401_Digital Fundamentals of Computer Systems") == \
        "Semester 1/CST-1401 Digital Fundamentals of Computer Systems"
    assert course_dir(A + "CST-4204 Linear Algebra - 2026S2D - CST-4204 Linear Algebra") == \
        "Semester 4/CST-4204 Linear Algebra"
    assert course_dir("Library Orientation", "") == "Other courses/Library Orientation"


from uitlms.layout import section_dir, section_type, target_rel  # noqa: E402

AI = "Semester 4/CST-4104 Artificial Intelligence"


@pytest.mark.parametrize("week", [
    "02 Tutorials", "03 Assignments", "02 Lectures", "04 Exercises", "02 Lab Practices",
    "01 Lecture PPTs", "02 Lecture Slides", "01 Lecture PDFs", "00 General", "04 Quizzes",
    "01 Reference Books", "02 Text Book", "01 TEACHING MATERIALS", "03 Lab Activities",
    "02 Lecture Files", "01 Lecture Slide", "04 Tutorials & Assignments",
])
def test_section_dir_drops_type_only_names(week):
    assert section_dir(week) is None


@pytest.mark.parametrize("week", [
    "05 Logic Simplification with Boolean Algebra and DeMorgan’s", "Week 03", "01 Week-1",
    "02 Core Java - Lecture PPTs", "01 စကားပြေ", "03 Unit 3 Differences(on Point)", "07 Relations",
])
def test_section_dir_keeps_topics(week):
    assert section_dir(week) == week


@pytest.mark.parametrize("week,expected", [
    ("02 Lab Practices", "Tutorials"), ("05 Lab Test", "Tests"), ("04 Lab Assignment", "Assignments"),
    ("04 Tutorials & Assignments", None), ("02 Tutorials", "Tutorials"),
    ("01 Lecture Slide", "Lectures"), ("01 Text Book and References", "Reference Books"),
    ("07 Relations", None), ("04 Quizzes", "Tests"), ("04 Exercises", "Tutorials"),
    ("03 Information System (Lectures)", "Lectures"), ("00 General", None),
])
def test_section_type(week, expected):
    assert section_type(week) == expected


def test_target_rel_layout():
    assert target_rel(AI, "Tutorials", "02 Tutorials", [], "AI.pdf", 30) == \
        AI + "/Tutorials/AI.pdf"
    topic = "05 Logic Simplification with Boolean Algebra"
    assert target_rel(AI, "Lectures", topic, [], "a.pdf", 30) == AI + "/Lectures/" + topic + "/a.pdf"
    assert target_rel(AI, "Lectures", "00 General", ["Prolog Materials (SW, note)"], "rel.pl", 30) == \
        AI + "/Lectures/Prolog Materials (SW, note)/rel.pl"
    assert target_rel(AI, "Tutorials", "02 Tutorials", ["A", "B", "C"], "x.txt", 30) == \
        AI + "/Tutorials/A - B - C/x.txt"


def test_target_rel_respects_max_len():
    week = "05 " + "Logic Simplification with Boolean Algebra " * 3
    sub = ["Lecture Videos (Logic Simplification with Boolean Algebra and DeMorgan)"]
    fname = "04 Lecture Videos (Boolean Algebra and Logic Simplification) " * 2 + ".zip"
    out = target_rel(AI, "Lectures", week, sub, fname, 150)
    assert 150 + 1 + len(out) <= 235
    assert out.startswith(AI + "/Lectures/")
    assert out.endswith(".zip")


def test_new_semester_added_to_selection():
    cfg = {"semesters": [4], "semesters_seen": {"lms": [1, 2, 3, 4]}}
    assert note_new_semesters(cfg, "lms", {4, 5}) == [5]
    assert cfg["semesters"] == [4, 5]
    assert 5 in cfg["semesters_seen"]["lms"]


def test_all_semesters_selection_unchanged():
    cfg = {"semesters": [], "semesters_seen": {"lms": [1, 2, 3, 4]}}
    assert note_new_semesters(cfg, "lms", {4, 5}) == [5]
    assert cfg["semesters"] == []
    assert cfg["semesters_seen"]["lms"] == [1, 2, 3, 4, 5]


@pytest.mark.parametrize("seen", [None, [], {}, [3, 4]])
def test_first_run_marks_all_seen(seen):
    cfg = {"semesters": [4]}
    if seen is not None:
        cfg["semesters_seen"] = seen
    assert note_new_semesters(cfg, "lms", {3, 4, 5}) == []
    assert cfg["semesters_seen"]["lms"] == [3, 4, 5]
    assert cfg["semesters"] == [4]


def test_first_run_per_site_keeps_unticked_semesters():
    cfg = {"semesters": [4], "semesters_seen": {}}
    assert note_new_semesters(cfg, "lms", {4}) == []
    assert note_new_semesters(cfg, "archive", {1, 2, 3}) == []      # first time this site
    assert cfg["semesters"] == [4]
    assert note_new_semesters(cfg, "lms", {4, 5}) == [5]
    assert cfg["semesters"] == [4, 5]


def test_unknown_semester_ignored():
    cfg = {"semesters": [4], "semesters_seen": {"lms": [4]}}
    assert note_new_semesters(cfg, "lms", {4, None, "other"}) == []
    assert cfg["semesters"] == [4]


@pytest.mark.parametrize("stored,expected", [
    ("CST-1102 C Programming", "CST-1102 C Programming"),
    ("CS-1024 A Brief History of Computing", "CS-1024 A Brief History of Computing"),
    ("CST-3301 Section Leaders Training", "CST-3301 Section Leaders Training"),
    ("CST-3301-Sec-D - CST-3301 Software Engineering", "CST-3301 Software Engineering"),
    ("CST-3301 Sec D - CST-3301 Software Engineering", "CST-3301 Software Engineering"),
])
def test_single_letter_words_kept(stored, expected):
    assert course_dir_name(stored) == expected
