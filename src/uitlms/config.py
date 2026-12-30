"""User settings (config.json) and where the app keeps its own files."""

import json
import os
from pathlib import Path

from .constants import SITES


DEFAULT_CONFIG = {
    "root": str(Path.home() / "Documents" / "UIT-LMS"),
    "excluded_courses": {"lms": [], "archive": []},
    # Semesters to sync, e.g. [4, 5]. Empty list = all semesters.
    # "other" = courses whose code isn't CST/CT/CS-xxxx.
    "semesters": [],
    # Semesters the app has seen, per site; a new one is added to "semesters" automatically.
    "semesters_seen": {},
    "max_file_mb": 300,        # ask before downloading any file bigger than this
    "ask_zip_mb": 30,          # ask before downloading zip/rar/7z bigger than this
    "notify": True,            # Windows notification when new files appear
    "auto_sync": False,        # daily check by Windows Task Scheduler, at auto_time
    "auto_time": "20:00",
    "auto_task": {},           # what that task was made with (scheduler.task_mark)
    "sync_on_open": True,      # check for new files when the window opens
    # Updates (exe only): check GitHub once a day; Later hides the banner until update_snooze.
    "check_updates": True,
    "update_checked": 0,
    "update_latest": "",
    "update_snooze": 0,
    # 1 = old folders (Site/Course/Type/Week), 2 = Semester/Course/Type/[topic].
    "layout": 1,
    # Keywords are matched against the file name first, then the activity
    # name, then the week/section name. First category (in CATEGORY_ORDER)
    # that matches wins.
    "categories": {
        "Assignments": ["assignment", "assign", "homework", "hw", "project",
                        "submission", "submit"],
        "Tests": ["test", "tests", "quiz", "exam", "midterm", "mid-term", "mid term",
                  "final exam", "mock", "past paper", "question paper", "moodle test"],
        "Tutorials": ["tutorial", "tuto", "tut", "lab", "exercise", "exercises",
                      "practical", "worksheet", "practice", "problem set"],
        "Reference Books": ["reference", "references", "ref book", "textbook",
                            "text book", "ebook", "e-book", "book", "books"],
        "Lectures": ["lecture", "lec", "chapter", "ch", "slide", "slides",
                     "note", "notes", "lesson", "unit", "topic", "week"],
    },
}


def app_home() -> Path:
    base = os.environ.get("UITLMS_HOME")
    if base:
        return Path(base)
    if os.name == "nt" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "uitlms"
    return Path.home() / ".uitlms"


def config_path() -> Path:
    return app_home() / "config.json"


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    p = config_path()
    if p.exists():
        try:
            saved = json.loads(p.read_text(encoding="utf-8"))
            for k, v in saved.items():
                if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                    cfg[k].update(v)
                else:
                    cfg[k] = v
        except Exception:
            pass
    return cfg


def save_config(cfg: dict) -> None:
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        os.replace(tmp, p)               # never leaves a half-written config.json
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


def site_url(site: str) -> str:
    # Override only for testing against a local mock server.
    return os.environ.get(f"UITLMS_URL_{site.upper()}", SITES[site]["url"]).rstrip("/")
