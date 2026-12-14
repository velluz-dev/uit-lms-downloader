"""Which of the student's semesters a course belongs to, worked out from upload dates.

The course code's first digit is the year, not the semester (CST-3115 is year 3 and the
student's Semester 5), and teachers reuse course pages across years. So a course's time is
when most of its recent files were uploaded, that time falls in one term of the UIT
calendar (Nov-Mar, Jun-Sep), and terms are counted from the student's Semester 1.
Everything here is pure: callers load and save the results.

A course key is "<site>:<course code>" ("lms:CST-3115"), or "<site>:<short name>" for a
course without a code.
"""

import re
import statistics
import time
from collections import Counter
from datetime import datetime

from .naming import course_code, course_dir_name

DAY = 86400
CLUSTER_DAYS = 150       # a course's files this close to its latest one form its current run
MIN_CLUSTER = 3          # ... which counts if it has this many files
MIN_SHARE = 0.25         # ... or this share of all the course's files
NOVEMBER_TERM_FROM = (10, 21)   # (month, day): odd semesters start 1 Nov
JUNE_TERM_FROM = (5, 1)         # even semesters start 1 Jun

clock = time.time               # tests replace this


def current_semester(cfg: dict):
    """The "Current semester" setting as a number, or None when it isn't set."""
    try:
        n = int((cfg or {}).get("current_semester") or 0)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def course_key(site: str, *texts) -> str:
    """'lms:CST-3115' from a course's short/full name or its folder string."""
    return f"{site}:{course_code(*texts) or course_dir_name(*texts)}"


def course_name(key: str) -> str:
    """The course's folder name: its code, or its short name when it has none."""
    return key.split(":", 1)[1]


def active_time(times, startdate=None, now=None) -> int:
    """When a course was taught, from its files' upload times (0/None are ignored).

    Take the latest upload and the files within CLUSTER_DAYS before it. If that run is big
    enough it is the course's time (its median); if not, the latest file is a stray late
    upload: drop it and try again. Old files on a reused page sit before the new run, so
    they don't count either. The Moodle start date wins when it is later."""
    ts = sorted(int(t) for t in times if t)
    act = None
    pool = list(ts)
    while pool:
        latest = pool[-1]
        run = [t for t in pool if t >= latest - CLUSTER_DAYS * DAY]
        if len(run) >= MIN_CLUSTER or len(run) >= MIN_SHARE * len(ts):
            act = int(statistics.median(run))
            break
        pool.pop()
    if act is None and ts:                  # no run anywhere: files spread over years
        act = int(statistics.median(ts))
    if startdate:
        act = max(act, int(startdate)) if act is not None else int(startdate)
    if act is None:
        act = int(now if now is not None else clock())
    return act


def term_index(t) -> int:
    """The UIT term an instant falls in, as a number that goes up by one each term.

    Odd semesters start on 1 November and run to about March (often into April); even
    ones start on 1 June and run to about September (often into October). The breaks
    are split so that a teacher getting a course ready in May or late October counts
    for the term that is about to start. November terms are even numbers."""
    d = datetime.fromtimestamp(int(t))
    md = (d.month, d.day)
    if md >= NOVEMBER_TERM_FROM:
        return 2 * d.year
    if md < JUNE_TERM_FROM:
        return 2 * (d.year - 1)
    return 2 * (d.year - 1) + 1


# "2026-2027-T1-Y3-KE-CS-3115": year 3, term 1 = Semester 5. Only the new LMS has these.
_TAG_RE = re.compile(r"(?<![A-Za-z0-9])(?:T(?P<t1>[12])[-_ ]?Y(?P<y1>[1-6])"
                     r"|Y(?P<y2>[1-6])[-_ ]?T(?P<t2>[12]))(?![0-9])", re.I)


def tag_semester(*texts):
    """The semester a course name's year/term tag stands for (T1-Y3 -> 5), or None."""
    for text in texts:
        m = _TAG_RE.search(text or "")
        if m:
            year, term = (m["y1"], m["t1"]) if m["y1"] else (m["y2"], m["t2"])
            return 2 * (int(year) - 1) + int(term)
    return None


def first_term(actives: dict, known=None, current=None, now=None, weak=(), tags=None,
               account_start=None) -> int:
    """term_index() of the student's Semester 1, from the best evidence there is:

    1. courses already numbered automatically (so numbers never change),
    2. the "Current semester" setting (the term we're in now is that semester),
    3. year/term tags in course names (T1-Y3 = Semester 5), by majority,
    4. when the student's account was first used: Semester 1 is that November's term
       (an account first used in a June term starts at the next November),
    5. the earliest course; Semester 1 is always a November term, so a first course in a
       June term was Semester 2."""
    known = known or {}
    auto = [(v[0], v[1]) for v in known.values()
            if v[0] and (v[2] if len(v) > 2 else "time") == "time"]
    if auto:
        t, sem = max(auto)
        return term_index(t) - (sem - 1)
    if current:
        return term_index(clock() if now is None else now) - (int(current) - 1)
    votes = Counter()
    for k, sem in (tags or {}).items():
        t = actives.get(k) or (known.get(k) or (None,))[0]
        if t and sem:
            votes[term_index(t) - (sem - 1)] += 1
    if votes:
        return max(votes, key=lambda a: (votes[a], -a))
    if account_start:
        i = term_index(account_start)
        return i + i % 2
    times = [t for k, t in actives.items() if k not in weak] or list(actives.values())
    if times:
        i = term_index(min(times))
        return i - i % 2
    return term_index(clock() if now is None else now)


def assign_semesters(actives: dict, known=None, current=None, now=None, weak=(), tags=None,
                     account_start=None) -> dict:
    """Semesters for the courses in `actives` ({key: time}) that `known` doesn't have yet.

    known: {key: (time, semester[, source])} for courses already numbered; they keep their
    semester, and automatic ones fix where Semester 1 is. Each new course gets the
    semester of the term its time falls in, counted from Semester 1 (first_term()).
    weak: courses whose time is only a guess ("now": no files, no start date); they never
    decide where Semester 1 is. tags: {key: semester} from year/term tags.
    account_start: when the student's account was first used. Returns {key: semester}."""
    known = known or {}
    new = {k: t for k, t in actives.items() if k not in known}
    if not new:
        return {}
    first = first_term(actives, known, current, now, weak, tags, account_start)
    return {k: max(1, term_index(t) - first + 1) for k, t in new.items()}


def shift_semesters(terms: dict, diff: int) -> dict:
    """New semesters after the current semester changed by diff. terms: {key: (time,
    semester, source)}. Only automatic ('time') courses move; a semester set by hand stays."""
    if not diff:
        return {}
    return {k: max(1, sem + diff) for k, (_, sem, src) in terms.items() if src == "time"}


def latest_semester(terms: dict):
    """The semester of the latest automatically numbered course, or None."""
    auto = [(t, sem) for t, sem, src in terms.values() if src == "time"]
    return max(auto)[1] if auto else None


def timeline(terms: dict) -> list:
    """[(semester, [course names], first time, last time)] by semester, for Settings."""
    groups = {}
    for key, (t, sem, _) in terms.items():
        groups.setdefault(sem, []).append((key, t))
    out = []
    for sem in sorted(groups, key=lambda s: (s is None, s or 0)):
        items = groups[sem]
        times = [t for _, t in items]
        out.append((sem, sorted(course_name(k) for k, _ in items), min(times), max(times)))
    return out
