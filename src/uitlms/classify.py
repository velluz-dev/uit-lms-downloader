"""Decide a file's type (Lectures, Tutorials, ...) offline, from its content and names.

Order, first match wins:
 1. files attached to a Moodle assignment          -> Assignments
 2. the file's content: book signals, or a type word in the title area
 3. short-form file names: T1, Lab3, HW2, Q1, Lec5 ...
 4. a strong type word in the file name, then in the Moodle title
 5. a section named after one type ("02 Tutorials")
 6. answer / solution files                         -> Tutorials (unsure)
 7. a weak word ("note", "unit", "week") in a name  -> unsure
 8. slide decks, and PDFs in a topic section ("07 Relations") -> Lectures,
    anything else -> Others (unsure)
Unsure files later follow the majority of their section (apply_majority).
"""

import re
from collections import Counter
from pathlib import Path
from typing import NamedTuple

from .constants import CATEGORY_ORDER
from .layout import section_dir, section_type

WEAK = {"note", "notes", "unit", "topic", "week", "chapter", "ch"}

# Whole words that name a type; safe to look for in a document's title lines too.
FULL = {
    "Assignments": ["assignment", "assign", "asg", "homework"],
    "Tests": ["midterm", "mid-term", "quiz", "exam", "examination", "test", "past paper"],
    "Tutorials": ["tutorial", "tute", "tuto", "tut", "lab", "exercise", "practical", "practice",
                  "worksheet", "problem set"],
    "Lectures": ["lecture", "lect", "lec", "slide", "chapter"],
}
# Short codes, only in file names and only with a number: T1, A2, Q1, L5, HW2, Ex 4, Ch3.
SHORT = {
    "Assignments": ["a", "hw"],
    "Tests": ["q", "mid", "final"],
    "Tutorials": ["t", "ex"],
    "Lectures": ["l", "ch"],
}
ANSWER = re.compile(r"(?<![a-z])(answers?|ans|solutions?|key)(?![a-z])")
SLIDE_EXTS = {".ppt", ".pptx", ".pps", ".ppsx", ".odp"}
TITLE_LINES, TITLE_MAX = 6, 60
BOOK_PAGES = 150


class Decision(NamedTuple):
    category: str
    source: str     # assign | content | short | name | section | answer | majority | fallback | you
    sure: bool


def _full_re(word):
    return re.compile(r"(?<![a-z])" + re.escape(word).replace(r"\ ", r"[\s_\-]+")
                      + r"(?:s|es)?(?![a-z])")


def _short_re(code):
    return re.compile(r"(?<![a-z0-9])" + re.escape(code) + r"[\s_\-.]?\d+(?![a-z])")


_FULL_RES = {cat: [_full_re(w) for w in words] for cat, words in FULL.items()}
_SHORT_RES = {cat: [_short_re(w) for w in words] for cat, words in SHORT.items()}
_ORDER = [c for c in CATEGORY_ORDER if c in FULL]


def _full_kind(text: str):
    t = text.lower()
    for cat in _ORDER:
        if any(r.search(t) for r in _FULL_RES[cat]):
            return cat
    return None


def _title_kind(line: str):
    """Type named by a title line. A line that starts with a lecture word is a lecture
    ("Lecture 4: Assignment Operators"); otherwise test and assignment words win, because
    real test papers say "Tutorial-II (Mid-Term)" or "Listening Practice Test"."""
    t = line.strip().lower()
    if any(m.start() == 0 for r in _FULL_RES["Lectures"] for m in [r.search(t)] if m):
        return "Lectures"
    return _full_kind(t)


def short_form(filename: str):
    """Type from a file name's words and short codes (T1, Lab3, HW2, Q1, Lec5), or None."""
    stem = Path(filename).stem.lower()
    for cat in _ORDER:
        if any(r.search(stem) for r in _FULL_RES[cat]) or any(r.search(stem) for r in _SHORT_RES[cat]):
            return cat
    return None


def _match(cfg, text):
    """(category, strong) using the configured keyword lists; strong=False for weak words."""
    t = (text or "").lower()
    if not t:
        return None, False
    cats = cfg["categories"]
    order = [c for c in CATEGORY_ORDER if c in cats] + [c for c in cats if c not in CATEGORY_ORDER]
    weak = None
    for cat in order:
        for kw in cats[cat]:
            if re.search(r"(?<![a-z])" + re.escape(kw.lower()) + r"(?![a-z])", t):
                if kw.lower() not in WEAK:
                    return cat, True
                weak = weak or cat
    return weak, False


def _from_content(doc):
    if (doc.pages and doc.pages > BOOK_PAGES) or "isbn" in doc.text.lower():
        return "Reference Books"
    for line in doc.text.splitlines()[:TITLE_LINES]:
        if len(line) <= TITLE_MAX:
            cat = _title_kind(line)
            if cat:
                return cat
    return None


def classify(cfg, filename, module, week, doc, is_assign=False) -> Decision:
    if is_assign:
        return Decision("Assignments", "assign", True)
    cat = _from_content(doc)
    if cat:
        return Decision(cat, "content", True)
    cat = short_form(filename)
    if cat:
        return Decision(cat, "short", True)
    weak = None
    for text in (Path(filename).stem, module):
        cat, strong = _match(cfg, text)
        if cat and strong:
            return Decision(cat, "name", True)
        weak = weak or cat
    cat = section_type(week)
    if cat:
        return Decision(cat, "section", True)
    if ANSWER.search(f"{Path(filename).stem} {module}".lower()):
        return Decision("Tutorials", "answer", False)
    weak = weak or _match(cfg, week)[0]
    if weak:
        return Decision(weak, "name", False)
    ext = Path(filename).suffix.lower()
    if ext in SLIDE_EXTS or (ext == ".pdf" and section_dir(week)):
        return Decision("Lectures", "fallback", False)
    return Decision("Others", "fallback", False)


def apply_majority(items):
    """items: [(section_key, Decision)]. Unsure decisions take the type most of the sure
    files in the same section have (at least two, and more than any other type)."""
    counts = {}
    for key, d in items:
        if d.sure:
            counts.setdefault(key, Counter())[d.category] += 1
    out = []
    for key, d in items:
        c = counts.get(key)
        if not d.sure and c:
            (top, n), *rest = c.most_common(2) + [(None, 0)]
            if n >= 2 and n > rest[0][1] and top != d.category:
                d = Decision(top, "majority", False)
        out.append(d)
    return out
