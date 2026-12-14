"""Which of the student's semesters a course belongs to, worked out from upload dates.

The course code's first digit is the year, not the semester (CST-3115 is year 3 and the
student's Semester 5), and teachers reuse course pages across years. So a course's time is
when most of its files were uploaded, terms are groups of courses close in time, and terms
are numbered in order. Everything here is pure: callers load and save the results.

A course key is "<site>:<course code>" ("lms:CST-3115"), or "<site>:<short name>" for a
course without a code.
"""

import statistics
import time

from .naming import course_code, course_dir_name

DAY = 86400
CLUSTER_DAYS = 150       # a course's files this close to its latest one form its current run
MIN_CLUSTER = 3          # ... which counts if it has this many files
MIN_SHARE = 0.25         # ... or this share of all the course's files
TERM_GAP_DAYS = 75       # courses further apart than this belong to different terms
HALF_YEAR_DAYS = 182     # one semester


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
        act = int(now if now is not None else time.time())
    return act


def split_terms(actives: dict) -> list:
    """Course keys grouped into terms, oldest first: a gap over TERM_GAP_DAYS starts a new one."""
    terms, last = [], None
    for key, t in sorted(actives.items(), key=lambda kv: (kv[1], kv[0])):
        if last is None or t - last > TERM_GAP_DAYS * DAY:
            terms.append([])
        terms[-1].append(key)
        last = t
    return terms


def number_terms(term_times: list, current=None, now=None) -> list:
    """Semester numbers for terms (each given by its latest course time), oldest first.

    Without `current` they are 1..n. With it, the latest term is `current`, or fewer
    semesters when that term is more than half a year old; earlier terms count down.
    Never below 1."""
    n = len(term_times)
    if not n:
        return []
    if current:
        now = time.time() if now is None else now
        age = now - term_times[-1]
        back = round(age / (HALF_YEAR_DAYS * DAY)) if age > HALF_YEAR_DAYS * DAY else 0
        last = int(current) - back
    else:
        last = n
    return [max(1, last - (n - 1 - i)) for i in range(n)]


def _place(t, known: dict) -> int:
    """Semester for one new course at time t, next to the courses already numbered."""
    half = HALF_YEAR_DAYS * DAY
    near_key = min(known, key=lambda k: (abs(known[k][0] - t), k))
    near_t, near_sem = known[near_key]
    if abs(near_t - t) <= TERM_GAP_DAYS * DAY:
        return near_sem
    latest = max(known.values(), key=lambda v: v[0])
    earliest = min(known.values(), key=lambda v: v[0])
    if t > latest[0]:
        return latest[1] + max(1, round((t - latest[0]) / half))
    if t < earliest[0]:
        return max(1, earliest[1] - 1)
    steps = max(1, round(abs(t - near_t) / half))   # between terms: count from the nearest
    return max(1, near_sem + steps if t > near_t else near_sem - steps)


def assign_semesters(actives: dict, known=None, current=None, now=None, weak=()) -> dict:
    """Semesters for the courses in `actives` ({key: time}) that `known` doesn't have yet.

    known: {key: (time, semester)} for courses already numbered; they keep their semester.
    With nothing known, all courses are split into terms and numbered in one batch.
    Otherwise each new course joins the nearest course within TERM_GAP_DAYS, or comes
    after the latest (one semester per half year) or before the earliest (one less).
    weak: courses whose time is only a guess ("now": no files, no start date). They don't
    make terms of their own and are placed afterwards. Returns {key: semester}."""
    known = dict(known or {})
    new = {k: t for k, t in actives.items() if k not in known}
    out = {}
    if not known and new:
        batch = {k: t for k, t in new.items() if k not in weak} or dict(new)
        terms = split_terms(batch)
        nums = number_terms([max(batch[k] for k in term) for term in terms], current, now)
        for term, n in zip(terms, nums):
            for k in term:
                out[k] = n
                known[k] = (batch[k], n)
    rest = [k for k in new if k not in out]
    if rest:
        dist = {k: min(abs(a - new[k]) for a, _ in known.values()) for k in rest}
        for k in sorted(rest, key=lambda k: (dist[k], k)):
            out[k] = _place(new[k], known)
            known[k] = (new[k], out[k])
    return out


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
