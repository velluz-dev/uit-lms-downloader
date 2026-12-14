"""Where a file goes.

Layout 2: Semester N / CODE Name / Type / [topic] / [Moodle folder] / file
Layout 3: UIT_lms|Archive / Semester N / CODE / Lecture|Tuto|... / [topic] / [Moodle folder] / file
"""

import re

from .naming import safe_name, semester_of

# Layout 3: one top folder per site, and short type folder names. Only paths use these;
# the stored category names (database, filters, index.html) stay as they are.
SITE_DIRS = {"lms": "UIT_lms", "archive": "Archive"}
TYPE_DIRS = {"Lectures": "Lecture", "Tutorials": "Tuto", "Assignments": "Assignment",
             "Tests": "Test", "Reference Books": "Ref_book", "Others": "other"}
OTHER_SEMESTER = "Other"
_DIR3_RE = re.compile(r"^(?:%s)/(?:Semester (\d+)|%s)(?:/|$)"
                      % ("|".join(map(re.escape, SITE_DIRS.values())), OTHER_SEMESTER))


def course_dir3(site: str, name: str, semester) -> str:
    """'UIT_lms/Semester 5/CST-3115': a course's folder in layout 3."""
    sem = f"Semester {semester}" if semester else OTHER_SEMESTER
    return f"{SITE_DIRS[site]}/{sem}/{name}"


def layout_of(rel: str) -> int:
    """Which layout a stored path (or course folder) is in: 1, 2 or 3."""
    if rel.split("/", 1)[0] in SITE_DIRS.values():
        return 3
    if rel.startswith(("Semester ", "Other courses/")):
        return 2
    return 1


def dir_semester(course: str):
    """The semester a course folder string stands for. Layout 3 says it in the folder
    ('UIT_lms/Semester 5/CST-3115'); older folders fall back to the code's first digit."""
    m = _DIR3_RE.match(course or "")
    if m:
        return int(m.group(1)) if m.group(1) else None
    return semester_of(course)

# Words that name a type of material. "weak" words only count when nothing stronger
# is there: "Lab Test" is a test, "Lecture Slide" a lecture, "Lab Practices" a tutorial.
TYPE_WORDS = {
    "Lectures": {"lecture", "lec"},
    "Tutorials": {"tutorial", "tuto", "tut", "tute", "exercise", "practice", "practical",
                  "worksheet"},
    "Assignments": {"assignment", "assign", "homework", "hw"},
    "Tests": {"test", "quiz", "exam", "midterm", "mid", "final"},
    "Reference Books": {"reference", "ref", "book", "textbook", "ebook"},
}
WEAK_WORDS = {
    "Lectures": {"slide", "ppt", "pptx", "pdf", "note"},
    "Tutorials": {"lab"},
}
# Words that add nothing to a section name.
FILLER = {"file", "material", "teaching", "class", "resource", "and", "text", "general",
          "activity", "outline", "the", "of", "for", "all"}

_VOCAB = set().union(*TYPE_WORDS.values(), *WEAK_WORDS.values(), FILLER)


def _stem(tok: str) -> str:
    for cand in (tok, tok[:-3] + "y" if tok.endswith("ies") else None,
                 tok[:-1] if tok.endswith("s") else None,
                 tok[:-2] if tok.endswith("es") else None,
                 tok[:-3] if tok.endswith("zes") else None):
        if cand and cand in _VOCAB:
            return cand
    return tok


def _tokens(week: str) -> list:
    name = re.sub(r"^\s*\d+\s*", "", week or "")
    return [_stem(t) for t in re.findall(r"[^\W\d_]+", name.lower())]


def section_type(week: str):
    """The one type a section's name stands for ("02 Tutorials" -> Tutorials), else None."""
    toks = set(_tokens(week))
    strong = {cat for cat, words in TYPE_WORDS.items() if toks & words}
    if len(strong) == 1:
        return strong.pop()
    if not strong:
        weak = {cat for cat, words in WEAK_WORDS.items() if toks & words}
        if len(weak) == 1:
            return weak.pop()
    return None


def section_dir(week: str):
    """The section's folder name, or None when it only repeats a type ("02 Tutorials")."""
    toks = _tokens(week)
    if not toks or all(t in _VOCAB for t in toks):
        return None
    return safe_name(week, 60)


def target_rel(course_dir: str, category: str, week: str, sub: list, filename: str,
               root_len: int, max_len: int = 235, layout: int = 2) -> str:
    """Relative path (with /) for a file. Keeps the whole path under max_len characters,
    shortening the topic, then the Moodle folder, then the file name; never the course.
    Layout 3 names the type folder with TYPE_DIRS."""
    if layout >= 3:
        category = TYPE_DIRS.get(category, category)
    sec = section_dir(week)
    subs = [safe_name(x, 60) for x in sub if x]
    if len(subs) > 1:
        subs = [safe_name(" - ".join(subs), 60)]
    fname = safe_name(filename, 120)

    def build(s, ss, f):
        return "/".join([course_dir, category] + ([s] if s else []) + ss + [f])

    def fits(rel):
        return root_len + 1 + len(rel) <= max_len

    rel = build(sec, subs, fname)
    if fits(rel):
        return rel
    for lim in (45, 35, 25, 18):
        s = safe_name(sec, lim) if sec else None
        ss = [safe_name(x, lim) for x in subs]
        rel = build(s, ss, fname)
        if fits(rel):
            return rel
    for s, ss in ((None, ss), (None, [])):     # still too long: drop the topic, then the folder
        rel = build(s, ss, fname)
        if fits(rel):
            return rel
    over = root_len + 1 + len(rel) - max_len
    return build(None, [], safe_name(fname, max(len(fname) - over, 24)))
