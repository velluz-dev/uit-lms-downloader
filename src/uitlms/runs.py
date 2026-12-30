"""How each check for new files went (the `runs` table).

A check is good (`ok`) when the main site was read to the end: UIT LMS, or LMS Archive for a
student who only uses that one. Otherwise `problems` says why, the reason first. Each problem
is [site, kind, text]; the kinds are "offline" (the site couldn't be used), "login" (the
student has to log in again) and "error" (anything else). A good check can still list a
problem with the other site."""

import json
import time
from typing import NamedTuple

clock = time.time


class Run(NamedTuple):
    id: int
    finished: int
    ok: bool
    counts: dict
    changes: list
    problems: list

    @property
    def why(self):
        """The kind of problem that spoiled this check, or None for a good one."""
        return None if self.ok else self.problems[0][1]


def _read(row):
    s = json.loads(row["summary"])
    counts = s.get("counts") or {}
    if "ok" not in s and not any(counts.values()):
        return None               # how 1.0.8 and earlier stored a check that couldn't read anything
    return Run(row["id"], row["finished"], bool(s.get("ok", True)), counts,
               s.get("changes") or [], s.get("problems") or [])


def _newest(db, good_only=False):
    cur = db.execute("SELECT id, finished, summary FROM runs ORDER BY id DESC")
    try:
        for row in cur:
            run = _read(row)
            if run and (run.ok or not good_only):
                return run
        return None
    finally:
        cur.close()


def last_run(db):
    """The newest check, good or not. None before the first one."""
    return _newest(db)


def last_good(db):
    """The newest good check, or None."""
    return _newest(db, good_only=True)


def all_runs(db, since: float = 0) -> list:
    """Checks that finished at or after a time, newest first."""
    rows = db.execute("SELECT id, finished, summary FROM runs WHERE finished >= ? ORDER BY id DESC",
                      (since,)).fetchall()
    return [run for run in map(_read, rows) if run]


def record_run(db, started, counts, changes=(), problems=(), ok=True):
    """Remember a check; one that isn't ok needs a problem that says why. While the site stays
    away, failures that read nothing share one row."""
    summary = json.dumps({"ok": bool(ok), "counts": dict(counts), "changes": list(changes),
                          "problems": [list(p) for p in problems]})
    finished = int(clock())
    last = db.execute("SELECT id, summary FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    if last and not ok and not any(counts.values()) and _read_nothing(last["summary"]):
        db.execute("UPDATE runs SET finished=?, summary=? WHERE id=?",
                   (finished, summary, last["id"]))
    else:
        db.execute("INSERT INTO runs(started, finished, summary) VALUES(?,?,?)",
                   (started, finished, summary))
    db.commit()


def _read_nothing(summary: str) -> bool:
    s = json.loads(summary)
    return not s.get("ok", False) and not any((s.get("counts") or {}).values())
