"""Local state: SQLite database inside <download folder>/.uitlms/."""

import os
import sqlite3
import subprocess
import threading
from pathlib import Path

from .constants import NO_WINDOW, STATE_DIR
from .naming import course_code, course_dir, course_dir_name
from .semesters import active_time, assign_semesters, course_key, course_name, tag_semester


SCHEMA = """
CREATE TABLE IF NOT EXISTS files(
  site TEXT, key TEXT, course TEXT, category TEXT, week TEXT, module TEXT,
  filename TEXT, rel_path TEXT, size INTEGER, sha256 TEXT,
  time_created INTEGER, time_modified INTEGER, status TEXT, dup_of TEXT,
  first_seen INTEGER, last_change INTEGER, url TEXT,
  PRIMARY KEY(site, key));
CREATE TABLE IF NOT EXISTS local_hashes(
  rel_path TEXT PRIMARY KEY, sha256 TEXT, size INTEGER, mtime REAL);
CREATE TABLE IF NOT EXISTS assignments(
  site TEXT, cmid INTEGER, course TEXT, name TEXT, opens INTEGER, due INTEGER,
  cutoff INTEGER, url TEXT, PRIMARY KEY(site, cmid));
CREATE TABLE IF NOT EXISTS tests(
  site TEXT, cmid INTEGER, course TEXT, name TEXT, opens INTEGER, closes INTEGER,
  timelimit INTEGER, url TEXT, PRIMARY KEY(site, cmid));
CREATE TABLE IF NOT EXISTS links(
  site TEXT, cmid INTEGER, course TEXT, week TEXT, name TEXT, category TEXT,
  url TEXT, time_modified INTEGER, PRIMARY KEY(site, cmid));
CREATE TABLE IF NOT EXISTS asks(
  site TEXT, key TEXT, reason TEXT, decision TEXT, decided_at INTEGER,
  PRIMARY KEY(site, key));
CREATE TABLE IF NOT EXISTS courses(
  site TEXT, id INTEGER, folder TEXT, shortname TEXT, fullname TEXT, startdate INTEGER,
  PRIMARY KEY(site, id));
CREATE TABLE IF NOT EXISTS course_terms(
  ckey TEXT PRIMARY KEY, active INTEGER, semester INTEGER, source TEXT);
CREATE TABLE IF NOT EXISTS accounts(
  site TEXT PRIMARY KEY, firstaccess INTEGER);
CREATE TABLE IF NOT EXISTS sorting(
  site TEXT, key TEXT, category TEXT, source TEXT, sure INTEGER, sha256 TEXT, sub TEXT,
  PRIMARY KEY(site, key));
CREATE TABLE IF NOT EXISTS course_dirs(
  code TEXT PRIMARY KEY, dir TEXT);
CREATE TABLE IF NOT EXISTS course_titles(
  ckey TEXT PRIMARY KEY, title TEXT);
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, started INTEGER, finished INTEGER,
  summary TEXT);
"""


def stable_course_dir(db, *texts) -> str:
    """The course's folder ('Semester 4/CST-4104 Artificial Intelligence'), chosen the first
    time a course code is seen and kept after that, so a course whose name differs between
    sources (or that a teacher renames) never splits into two folders."""
    new = course_dir(*texts)
    code = course_code(*texts)
    if not code:
        return new
    row = db.execute("SELECT dir FROM course_dirs WHERE code=?", (code,)).fetchone()
    if row:
        return row[0]
    db.execute("INSERT INTO course_dirs(code, dir) VALUES(?, ?)", (code, new))
    return new


def course_title(db, ckey, *texts, fallback=()) -> str:
    """A course's folder name in layout 3: 'CST-3115 Linear Algebra'. Made from its Moodle
    names (texts, else the courses table, else fallback such as an older folder name) and
    kept once it has more than the code, so a teacher renaming the course never splits its
    folder. Just the code while no name is known."""
    row = db.execute("SELECT title FROM course_titles WHERE ckey=?", (ckey,)).fetchone()
    if row:
        return row[0]
    if not any(texts):
        site = ckey.split(":", 1)[0]
        texts = next((tuple(r) for r in db.execute(
            "SELECT shortname, fullname FROM courses WHERE site=? ORDER BY id", (site,))
            if course_key(site, *r) == ckey), ())
    if not any(texts):
        texts = tuple(fallback)
    title = course_dir_name(*texts) if any(texts) else course_name(ckey)
    if title != course_name(ckey):
        db.execute("INSERT INTO course_titles(ckey, title) VALUES(?, ?)", (ckey, title))
    return title


TERM_TABLES = ("files", "assignments", "tests", "links")


def load_terms(db) -> dict:
    """{course key: (active time, semester, source)} for layout 3; source 'time' or 'you'."""
    return {r[0]: (r[1], r[2], r[3]) for r in
            db.execute("SELECT ckey, active, semester, source FROM course_terms")}


def save_term(db, ckey, active, semester, source):
    db.execute("INSERT OR REPLACE INTO course_terms VALUES(?,?,?,?)",
               (ckey, active, semester, source))


def save_account(db, site, firstaccess):
    """When the student's account on a site was first used (Moodle's firstaccess)."""
    if firstaccess:
        db.execute("INSERT OR REPLACE INTO accounts VALUES(?, ?)", (site, int(firstaccess)))


def account_start(db):
    """The earliest first use of the student's accounts, or None."""
    row = db.execute("SELECT MIN(firstaccess) FROM accounts WHERE firstaccess > 0").fetchone()
    return row[0] if row else None


def assign_terms_from_db(db, current=None, now=None):
    """Give every course the database knows about a semester, from its files' upload times,
    its Moodle start date, year/term tags in its name and when the account was first used
    (see semesters.py). Courses that already have one keep it. Commits.

    Returns ({(site, course folder string): course key}, load_terms(db))."""
    keys, times, starts, tags = {}, {}, {}, {}
    for r in db.execute("SELECT site, folder, shortname, fullname, startdate FROM courses"):
        ck = course_key(r[0], r[2], r[3])
        keys[(r[0], r[1])] = ck
        times.setdefault(ck, [])
        if r[4]:
            starts[ck] = max(starts.get(ck, 0), r[4])
        tags[ck] = tags.get(ck) or tag_semester(r[2], r[3])
    for table in TERM_TABLES:
        for site, course in db.execute(f"SELECT DISTINCT site, course FROM {table}"):
            if course and (site, course) not in keys:
                keys[(site, course)] = course_key(site, course)
            if course:
                ck = keys[(site, course)]
                times.setdefault(ck, [])
                tags[ck] = tags.get(ck) or tag_semester(course)
    for site, course, tc, tm in db.execute(
            "SELECT site, course, time_created, time_modified FROM files"):
        if course:
            times[keys[(site, course)]].append(tc or tm)
    known = load_terms(db)
    new = {ck: active_time(ts, starts.get(ck), now) for ck, ts in times.items() if ck not in known}
    weak = {ck for ck in new if not any(times[ck]) and not starts.get(ck)}
    sems = assign_semesters(new, known, current, now, weak,
                            {k: s for k, s in tags.items() if s}, account_start(db))
    for ck, sem in sems.items():
        save_term(db, ck, new[ck], sem, "time")
    db.commit()
    return keys, load_terms(db)


def _migrate(db):
    """Columns added after a database was created."""
    cols = {r[1] for r in db.execute("PRAGMA table_info(courses)")}
    if "startdate" not in cols:
        db.execute("ALTER TABLE courses ADD COLUMN startdate INTEGER")
        db.commit()


_DB_READY = set()
_DB_LOCK = threading.Lock()


def open_db(root: Path) -> sqlite3.Connection:
    """Open the state database. Setup (folder, hiding it, schema) runs only once
    per folder per run; opening it later is just a cheap sqlite connect."""
    d = root / STATE_DIR
    key = str(d)
    first = key not in _DB_READY
    if first:
        with _DB_LOCK:
            new = not d.exists()
            d.mkdir(parents=True, exist_ok=True)
            if os.name == "nt" and new:
                try:
                    subprocess.run(["attrib", "+h", key], capture_output=True, creationflags=NO_WINDOW)
                except Exception:
                    pass
    db = sqlite3.connect(d / "state.db", timeout=15)
    db.row_factory = sqlite3.Row
    if first:
        db.executescript(SCHEMA)
        _migrate(db)
        _DB_READY.add(key)
    return db
