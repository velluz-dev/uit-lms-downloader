import json

import pytest

from uitlms.classify import Decision, apply_majority, classify, short_form
from uitlms.config import DEFAULT_CONFIG
from uitlms.reader import Doc

CFG = json.loads(json.dumps(DEFAULT_CONFIG))
NONE = Doc("", "", None)


def doc(text, pages=1):
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return Doc(lines[0], text, pages)


@pytest.mark.parametrize("name,expected", [
    ("T1.pdf", "Tutorials"), ("Tut2.pdf", "Tutorials"), ("Lab3.docx", "Tutorials"),
    ("Ex 4.pdf", "Tutorials"), ("Practical Exercise( I to VI).pdf", "Tutorials"),
    ("Tutorial_3.pdf", "Tutorials"), ("A1.pdf", "Assignments"), ("HW2.pdf", "Assignments"),
    ("CST-3304 Assign II.pdf", "Assignments"), ("Q1.pdf", "Tests"), ("Midterm 2025.pdf", "Tests"),
    ("Final Exam.pdf", "Tests"), ("L5.pdf", "Lectures"), ("Lec5.pptx", "Lectures"),
    ("Ch3.pdf", "Lectures"), ("4104-AI-Lecture1.pdf", "Lectures"), ("Lect 4-3.pdf", "Lectures"),
    ("Lect 4.1.pdf", "Lectures"),
    ("AI.pdf", None), ("Java.pdf", None), ("Calculus.pdf", None), ("color.pl", None),
    ("Data1.csv", None), ("BT1 notes.pdf", None),
])
def test_short_form(name, expected):
    assert short_form(name) == expected


def test_assignment_attachment_always_assignments():
    d = classify(CFG, "Tutorial_1.pdf", "Assignment 1", "03 Assignments", doc("Tutorial 1"),
                 is_assign=True)
    assert d == Decision("Assignments", "assign", True)


def test_content_title_wins_over_name():
    d = classify(CFG, "AI.pdf", "AI Note", "02 Tutorials", doc("CST-4104\nTutorial 2: Search\n1. What"))
    assert d == Decision("Tutorials", "content", True)
    d = classify(CFG, "slides.pdf", "Week 3", "Week 03", doc(
        "University of Information Technology (UIT)\n2025-2026 Academic Year\n"
        "Second Year (Semester III)\nCST-3304 (Database Management Systems)\nAssignment I\n"
        "I. Answer the following questions."))
    assert d == Decision("Assignments", "content", True)


def test_real_title_pages():
    tut = doc("University of Information Technology (UIT)\n2025-2026 Academic Year\n"
              "CST- 4104 Artificial Intelligence\nTutorial-1\n1. (a) What is Artificial Intelligence")
    assert classify(CFG, "Tutorial_1.pdf", "Tutorial 1", "02 Tutorials", tut).category == "Tutorials"
    lec = doc("CST-4104\nLecture-1\nIntroduction to Artificial Intelligence\nContent", pages=23)
    assert classify(CFG, "x.pdf", "Lecture 1", "01 Lecture PDFs", lec) == \
        Decision("Lectures", "content", True)


def test_section_beats_weak_module_word():
    questions = doc("(1). List and explain six disciplines that compose most of AI.\n"
                    "- Natural Language Processing", pages=5)
    assert classify(CFG, "AI.pdf", "AI Note", "02 Tutorials", questions) == \
        Decision("Tutorials", "section", True)
    assert classify(CFG, "AI.pdf", "AI Note", "02 Tutorials", NONE) == \
        Decision("Tutorials", "section", True)


def test_strong_module_word_beats_section():
    assert classify(CFG, "x.pdf", "Tutorial 3", "02 Lectures", NONE) == \
        Decision("Tutorials", "name", True)


def test_book_signals():
    assert classify(CFG, "Java.pdf", "Java", "01 TEACHING MATERIALS", doc("Core Java", pages=320)) == \
        Decision("Reference Books", "content", True)
    assert classify(CFG, "x.pdf", "x", "07 Relations", doc("Title\nISBN 978-0-13-468599-1")) == \
        Decision("Reference Books", "content", True)


def test_answer_files():
    assert classify(CFG, "Tutorial I Answer.pdf", "Tutorial I Answer", "07 Relations", NONE) \
        .category == "Tutorials"
    assert classify(CFG, "Answer Key.pdf", "Answer Key", "07 Relations", NONE) == \
        Decision("Tutorials", "answer", False)


def test_weak_word_only_is_unsure():
    assert classify(CFG, "x.pdf", "AI Note", "07 Relations", NONE) == Decision("Lectures", "name", False)


def test_unsure_slides_fall_back_to_lectures():
    d = classify(CFG, "ရှင်သာရိပုတ္တရာ ဂုဏ်ရည် အရေးအသား.pptx", "ရှင်သာရိပုတ္တရာဂုဏ်ရည်အရေးအသား",
                 "01 စကားပြေ", NONE)
    assert d == Decision("Lectures", "fallback", False)
    assert classify(CFG, "data.csv", "data", "07 Relations", NONE) == Decision("Others", "fallback", False)



def test_unsure_pdf_in_topic_section_falls_back_to_lectures():
    # Real: "07 Relations/9.1.pdf", "05 Determinants/Determinants.pdf"
    assert classify(CFG, "9.1.pdf", "9.1", "07 Relations", NONE) == Decision("Lectures", "fallback", False)
    assert classify(CFG, "Determinants.pdf", "Determinants", "05 Determinants", NONE) ==         Decision("Lectures", "fallback", False)


def test_unsure_pdf_without_topic_stays_others():
    assert classify(CFG, "x.pdf", "x", "General", NONE) == Decision("Others", "fallback", False)
    assert classify(CFG, "x.pdf", "x", "", NONE) == Decision("Others", "fallback", False)
    assert classify(CFG, "Login.jsp", "Login", "01 SW Materials", NONE) == Decision("Others", "fallback", False)

def test_majority():
    tut = Decision("Tutorials", "short", True)
    unsure = Decision("Lectures", "fallback", False)
    out = apply_majority([("s1", tut), ("s1", tut), ("s1", tut), ("s1", unsure), ("s2", unsure)])
    assert out[:3] == [tut, tut, tut]
    assert out[3] == Decision("Tutorials", "majority", False)
    assert out[4] == unsure                                   # nothing sure in s2
    tie = apply_majority([("s", tut), ("s", Decision("Lectures", "short", True)), ("s", unsure)])
    assert tie[2] == unsure
    one = apply_majority([("s", tut), ("s", unsure)])
    assert one[1] == unsure                                   # a single sibling isn't a majority


def test_title_starting_with_lecture_is_a_lecture():
    d = classify(CFG, "Lecture_4.pptx", "Lecture 4", "", doc("CST-2101\nLecture 4: Assignment Operators\nx"))
    assert d == Decision("Lectures", "content", True)


@pytest.mark.parametrize("title", ["Listening Practice Test", "Tutorial-II (Mid-Term)",
                                   "TUTORIAL-I (Mid-Term)"])
def test_real_test_papers_stay_tests(title):
    d = classify(CFG, "x.pdf", "x", "", doc(f"Name:____\n{title}\nAnswer ALL questions."))
    assert d == Decision("Tests", "content", True)
