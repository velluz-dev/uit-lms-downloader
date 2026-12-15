"""Folder/file naming, semester detection and category sorting."""

import hashlib
import html
import re
from datetime import datetime
from pathlib import Path

from .constants import CATEGORY_ORDER, STATE_DIR


_RESERVED = {"CON", "PRN", "AUX", "NUL", *[f"COM{i}" for i in range(1, 10)],
             *[f"LPT{i}" for i in range(1, 10)]}


def safe_name(name, maxlen=90) -> str:
    name = html.unescape(str(name or ""))
    name = re.sub(r"<[^>]+>", "", name)
    name = re.sub(r"\s*:\s*", " - ", name)
    name = re.sub(r'[<>"/\\|?*\x00-\x1f]', "_", name)
    name = re.sub(r"\s+", " ", name).strip().strip(".").strip()
    if not name:
        name = "_"
    if name.split(".")[0].upper() in _RESERVED:
        name = "_" + name
    if len(name) > maxlen:
        stem, dot, ext = name.rpartition(".")
        if dot and 0 < len(ext) <= 8:
            name = stem[: maxlen - len(ext) - 1].rstrip() + "." + ext
        else:
            name = name[:maxlen].rstrip()
    return name


# UIT course codes: the first digit is the semester, e.g. CST-1401 -> Semester 1,
# CS-1024 -> Semester 1, CST-4105 -> Semester 4.
_SEM_RE = re.compile(r"(?<![A-Za-z])(?:CST|CT|CS)\s*[-_ ]?\s*(\d)\d{2,3}(?!\d)", re.I)


def semester_of(*texts):
    """Return the semester number from a course code/name, or None."""
    for t in texts:
        m = _SEM_RE.search(t or "")
        if m and m.group(1) != "0":
            return int(m.group(1))
    return None


def course_semester(course: dict):
    return semester_of(course.get("shortname"), course.get("fullname"))


def semester_allowed(cfg: dict, sem) -> bool:
    allowed = cfg.get("semesters") or []
    if not allowed:
        return True
    return (sem in allowed) if sem is not None else ("other" in allowed)


def prune_empty(root: Path, folder: Path):
    """Remove folder and its parents while they are empty (never the root or state dir)."""
    while folder != root and root in folder.parents and folder.name != STATE_DIR:
        try:
            folder.rmdir()                   # fails if anything is left inside
        except OSError:
            return
        folder = folder.parent


def note_new_semesters(cfg: dict, site: str, sems) -> list:
    """Semesters never seen before on this site. When the user picked certain semesters,
    new ones join that choice, so a new semester is never skipped without them knowing.
    The first time a site is seen only records what it has, so semesters the user left
    unticked stay unticked."""
    found = {s for s in sems if isinstance(s, int) and not isinstance(s, bool)}
    seen_all = cfg.get("semesters_seen")
    if not isinstance(seen_all, dict):
        seen_all = {}
    first = site not in seen_all
    seen = set(seen_all.get(site) or [])
    new = [] if first else sorted(found - seen)
    seen_all[site] = sorted(seen | found)
    cfg["semesters_seen"] = seen_all
    if new and cfg.get("semesters"):
        cfg["semesters"] = list(cfg["semesters"]) + [s for s in new if s not in cfg["semesters"]]
    return new


def course_folder(course: dict) -> str:
    short = (course.get("shortname") or "").strip()
    full = (course.get("fullname") or "").strip()
    if not short or short == full:
        return safe_name(full or short or f"Course {course.get('id')}", 80)
    if short.lower() in full.lower():
        return safe_name(full, 80)
    return safe_name(f"{short} - {full}", 80)


_CODE_RE = re.compile(r"(?<![A-Za-z])(CST|CT|CS)\s*[-_ ]?\s*(\d{3,4})(?!\d)", re.I)
# Section / year tags teachers add to course names: -D, -SEM-II-D, -Sec-D, 2026S2D ...
# A lone section letter or "Sec" counts only when a dash or the end follows ("-D", "Sec-D",
# "Sec D"), so names like "C Programming" or "Section Leaders" keep their words.
_TAG_RE = re.compile(r"^(?:(?:SEM[-_ ]?[IVX]+|\d{4}S\d+[A-Z]?)(?:[-_ ]+|$)"
                     r"|Sec(?:tion)?(?:[-_]+|\s+(?=[A-D]$)|$)|[A-D](?:[-_]+|$))", re.I)
OLD_COURSE_CAP = 80        # course_folder() cut names at this length
_STOP_WORDS = {"and", "of", "the", "to", "for", "in", "with", "&"}


def course_code(*texts):
    """Normalised course code like 'CST-4104', or None."""
    for t in texts:
        m = _CODE_RE.search(t or "")
        if m:
            return f"{m.group(1).upper()}-{m.group(2)}"
    return None


def _name_segments(text: str, code):
    text = (text or "").split("/")[-1].strip()
    if len(text) == OLD_COURSE_CAP and " " in text:      # maybe cut by the old cap
        head, last = text.rsplit(" ", 1)
        if len(last) <= 2 or last.lower() in _STOP_WORDS:   # an obvious fragment
            text = head
    out = []
    for seg in text.split(" - "):
        seg = seg.strip()
        if code:
            # the code and anything before it ("2026-2027-T1-Y3-KE-CST-3115-Sec-D")
            seg = re.sub(r"^.*?" + _CODE_RE.pattern + r"[-_ ]*", "", seg, count=1, flags=re.I)
        prev = None
        while prev != seg:
            prev, seg = seg, _TAG_RE.sub("", seg, count=1)
        seg = re.sub(r"\s+", " ", seg.replace("_", " ")).strip(" -")
        if seg and not seg.isdigit():
            out.append(seg)
    return out


def _cap_words(name: str, cap: int) -> str:
    if len(name) > cap:
        name = name[:cap + 1].rsplit(" ", 1)[0]
    while name.count("(") > name.count(")"):            # don't leave "(Keystone" dangling
        name = name[:name.rindex("(")].rstrip(" -")
    return name


def course_dir_name(*texts, cap=70) -> str:
    """Short, stable course folder name, e.g. 'CST-4104 Artificial Intelligence'."""
    code = course_code(*texts)
    segs = [s for t in texts for s in _name_segments(t, code)]
    name = max(segs, key=len) if segs else ""
    full = f"{code} {name}".strip() if code else name
    return safe_name(_cap_words(full, cap), cap + 10) if full else (code or "Course")


def semester_dir(sem) -> str:
    return f"Semester {sem}" if sem else "Other courses"


def course_dir(*texts) -> str:
    """'Semester 4/CST-4104 Artificial Intelligence' (folder under the download root)."""
    last = [(t or "").split("/")[-1] for t in texts]
    return f"{semester_dir(semester_of(*last))}/{course_dir_name(*texts)}"


def week_folder(section: dict) -> str:
    num = int(section.get("section") or 0)
    name = html.unescape(section.get("name") or "").strip()
    if num == 0:
        return "00 General"
    if not name or re.fullmatch(r"(topic|week|section)\s*\d+", name, re.I):
        return f"Week {num:02d}"
    return safe_name(f"{num:02d} {name}", 60)


def categorize(cfg: dict, *texts) -> str:
    cats = cfg["categories"]
    order = [c for c in CATEGORY_ORDER if c in cats]
    order += [c for c in cats if c not in order]
    for text in texts:
        t = (text or "").lower()
        if not t:
            continue
        for cat in order:
            for kw in cats[cat]:
                if re.search(r"(?<![a-z])" + re.escape(kw.lower()) + r"(?![a-z])", t):
                    return cat
    return "Others"


def unique_path(p: Path) -> Path:
    if not p.exists():
        return p
    i = 2
    while True:
        q = p.with_name(f"{p.stem} ({i}){p.suffix}")
        if not q.exists():
            return q
        i += 1


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fmt_time(ts) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else ""


def fmt_size(n) -> str:
    n = n or 0
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
