import pytest

from uitlms.naming import course_dir, course_dir_name, safe_name, semester_dir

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
