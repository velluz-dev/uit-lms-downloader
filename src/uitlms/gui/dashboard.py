"""Data and formatting helpers for the desktop window."""

import os
import time
from datetime import datetime
from pathlib import Path

from ..constants import STATE_DIR
from ..db import open_db
from ..layout import dir_semester
from ..runs import last_good, last_run


def _system_theme() -> str:
    if os.name == "nt":
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                               r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
            v, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
            return "light" if v else "dark"
        except Exception:
            pass
    return "light"


def _upload_time(r):
    return r["time_created"] or r["time_modified"] or 0


def _stamp(run):
    return (run.id, run.finished)


def newest_check(root: Path):
    """dashboard_data's stamp alone, for asking often. None before the first check."""
    if not (root / STATE_DIR / "state.db").exists():
        return None
    db = open_db(root)
    try:
        last = last_run(db)
        return _stamp(last) if last else None
    finally:
        db.close()


def dashboard_data(root: Path, semester=None) -> dict:
    """semester: None = all, an int, or "other".
    last: the last good check (finished, counts); missed: sites it couldn't read;
    problem: why the newest check failed, or None; stamp: changes with every check."""
    out = {"week": {}, "recent": [], "deadlines": [], "last": None, "waiting": 0, "semesters": set(),
           "missed": [], "problem": None, "stamp": None}
    if not (root / STATE_DIR / "state.db").exists():
        return out
    db = open_db(root)

    def ok(course):
        sem = dir_semester(course)        # 'UIT_lms/Semester 5/CST-3115' -> 5
        out["semesters"].add(sem if sem is not None else "other")
        if semester is None:
            return True
        return sem == semester if semester != "other" else sem is None

    try:
        now = int(time.time())
        for r in db.execute(
                "SELECT category, course FROM files "
                "WHERE COALESCE(NULLIF(time_created, 0), time_modified) >= ? "
                "AND status != 'duplicate'", (now - 7 * 86400,)):
            if ok(r["course"]):
                out["week"][r["category"]] = out["week"].get(r["category"], 0) + 1
        for r in db.execute(
                "SELECT site, key, category, course, week, filename, rel_path, status, size, "
                "time_created, time_modified FROM files WHERE status NOT IN ('duplicate', 'declined') "
                "ORDER BY COALESCE(NULLIF(time_created, 0), time_modified) DESC"):
            if ok(r["course"]) and len(out["recent"]) < 80:
                out["recent"].append(dict(r))
        dl = []
        for r in db.execute("SELECT course, name, due AS t, url FROM assignments WHERE due >= ?",
                            (now - 86400,)):
            if ok(r["course"]):
                dl.append(dict(r, kind="Assignment"))
        for r in db.execute("SELECT course, name, closes AS t, url FROM tests WHERE closes >= ?",
                            (now - 86400,)):
            if ok(r["course"]):
                dl.append(dict(r, kind="Test"))
        out["deadlines"] = sorted(dl, key=lambda x: x["t"])[:30]
        good, last = last_good(db), last_run(db)
        if good:
            out["last"], out["missed"] = (good.finished, good.counts), good.problems
        if last:
            out["stamp"] = _stamp(last)
            if not last.ok:
                out["problem"] = dict(zip(("site", "kind", "text"), last.problems[0]))
        out["waiting"] = db.execute(
            "SELECT COUNT(*) FROM asks a JOIN files f ON f.site=a.site AND f.key=a.key "
            "WHERE f.status='pending' AND a.decision IS NULL").fetchone()[0]
    finally:
        db.close()
    return out


def friendly_when(ts: int) -> str:
    if not ts:
        return ""
    now = datetime.now()
    d = datetime.fromtimestamp(ts)
    days = (d.date() - now.date()).days
    hm = d.strftime("%H:%M")
    if ts < time.time():
        return f"Closed ({d:%d %b} {hm})"
    if days == 0:
        return f"Today {hm}"
    if days == 1:
        return f"Tomorrow {hm}"
    if days < 7:
        return f"{d:%a} {hm}  (in {days} days)"
    return f"{d:%d %b} {hm}"


def friendly_date(ts: int) -> str:
    if not ts:
        return ""
    d = datetime.fromtimestamp(ts)
    days = (datetime.now().date() - d.date()).days
    if days == 0:
        return f"Today {d:%H:%M}"
    if days == 1:
        return f"Yesterday {d:%H:%M}"
    return d.strftime("%d %b %Y")
