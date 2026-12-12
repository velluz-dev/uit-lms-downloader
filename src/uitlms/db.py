"""Local state: SQLite database inside <download folder>/.uitlms/."""

import os
import sqlite3
import subprocess
import threading
from pathlib import Path

from .constants import NO_WINDOW, STATE_DIR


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
  site TEXT, id INTEGER, folder TEXT, shortname TEXT, fullname TEXT,
  PRIMARY KEY(site, id));
CREATE TABLE IF NOT EXISTS sorting(
  site TEXT, key TEXT, category TEXT, source TEXT, sure INTEGER, sha256 TEXT, sub TEXT,
  PRIMARY KEY(site, key));
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, started INTEGER, finished INTEGER,
  summary TEXT);
"""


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
        _DB_READY.add(key)
    return db
