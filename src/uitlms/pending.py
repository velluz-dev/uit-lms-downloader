"""Files waiting for the user's OK (big zips, programs, reference books)."""

import time
from pathlib import Path

from .constants import STATE_DIR
from .db import open_db
from .index_page import write_index


def list_waiting(root: Path) -> list:
    if not (root / STATE_DIR / "state.db").exists():
        return []
    db = open_db(root)
    try:
        return [dict(r) for r in db.execute(
            "SELECT f.site, f.key, f.course, f.category, f.week, f.module, f.filename, "
            "f.size, f.time_created, f.time_modified, a.reason, a.decision "
            "FROM asks a JOIN files f ON f.site=a.site AND f.key=a.key "
            "WHERE f.status IN ('pending','declined') "
            "ORDER BY a.decision IS NOT NULL, f.course, f.category, f.filename")]
    finally:
        db.close()


def set_decisions(root: Path, choices: list) -> int:
    """choices: [(site, key, 'yes'|'no'|None)]. Returns how many were approved."""
    db = open_db(root)
    now = int(time.time())
    try:
        for site, key, d in choices:
            db.execute("UPDATE asks SET decision=?, decided_at=? WHERE site=? AND key=?",
                       (d, now if d else None, site, key))
            db.execute("UPDATE files SET status=? WHERE site=? AND key=?",
                       ("declined" if d == "no" else "pending", site, key))
        db.commit()
        write_index(root, db)
    finally:
        db.close()
    return sum(1 for c in choices if c[2] == "yes")
