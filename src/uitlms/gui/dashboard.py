"""Data and formatting helpers for the desktop window."""

import json
import os
import time
from datetime import datetime
from pathlib import Path

from ..constants import STATE_DIR
from ..db import open_db
from ..layout import dir_semester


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


def dashboard_data(root: Path, semester=None) -> dict:
    """semester: None = all, an int, or "other"."""
    out = {"week": {}, "recent": [], "deadlines": [], "last": None, "waiting": 0, "semesters": set()}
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
        last = db.execute("SELECT finished, summary FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        if last:
            out["last"] = (last["finished"], json.loads(last["summary"]).get("counts", {}))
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
