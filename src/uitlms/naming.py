"""Folder/file naming, semester detection and category sorting."""

import hashlib
import html
import re
from datetime import datetime
from pathlib import Path

from .constants import CATEGORY_ORDER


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


def course_folder(course: dict) -> str:
    short = (course.get("shortname") or "").strip()
    full = (course.get("fullname") or "").strip()
    if not short or short == full:
        return safe_name(full or short or f"Course {course.get('id')}", 80)
    if short.lower() in full.lower():
        return safe_name(full, 80)
    return safe_name(f"{short} - {full}", 80)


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
