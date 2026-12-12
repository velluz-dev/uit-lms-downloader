"""Move already-downloaded files into the new layout (Semester / Course / Type / ...).

plan_moves() works out where every tracked file should be, reading each file's first
pages to sort it. apply_moves() moves them one by one: each file is either fully at its
old path (and the database says so) or fully at its new one. Files the app didn't
download are never touched, and only folders left empty are removed.
"""

import json
import os
import time
from pathlib import Path
from typing import NamedTuple

from .classify import Decision, apply_majority, classify
from .constants import SITES, STATE_DIR
from .db import open_db, stable_course_dir
from .layout import target_rel
from .layout import section_dir
from .naming import fmt_time, unique_path
from .naming import prune_empty as _prune
from .reader import read_doc

MAX_PATH_LEN = 235


class Move(NamedTuple):
    site: str
    key: str
    old_rel: str
    new_rel: str
    course: str
    category: str
    source: str
    sure: bool
    sub: list


NEW_TOP = ("Semester ", "Other courses/")


def in_new_layout(rel: str) -> bool:
    return rel.startswith(NEW_TOP)


def _move(src: Path, dst: Path):
    os.replace(src, dst)


def _course_map(db) -> dict:
    """Old course folder string -> new 'Semester N/CODE Name'."""
    known = {r["folder"]: (r["shortname"], r["fullname"])
             for r in db.execute("SELECT folder, shortname, fullname FROM courses")}
    out = {}
    for table in ("files", "assignments", "tests", "links"):
        for (c,) in db.execute(f"SELECT DISTINCT course FROM {table}"):
            if c and c not in out:
                out[c] = stable_course_dir(db, *known[c]) if c in known else stable_course_dir(db, c)
    return out


def needs_reorganize(root: Path, cfg: dict) -> int:
    """How many downloaded files the one-time move would look at (0 = nothing to do)."""
    if int(cfg.get("layout") or 1) >= 2 or not (Path(root) / STATE_DIR / "state.db").exists():
        return 0
    db = open_db(Path(root))
    try:
        rows = db.execute("SELECT rel_path FROM files WHERE rel_path IS NOT NULL").fetchall()
        return sum(1 for (rel,) in rows if not in_new_layout(rel) and (Path(root) / rel).exists())
    finally:
        db.close()


def plan_moves(root: Path, db, cfg, progress=None, stop=None, only_old=True) -> list:
    """only_old (default): just the files still in the old layout. only_old=False also
    re-plans files already in the new layout, keeping their Moodle folders."""
    root = Path(root)
    cmap = _course_map(db)
    manual = {(r["site"], r["key"]): r["category"] for r in db.execute(
        "SELECT site, key, category FROM sorting WHERE source='you'")}
    saved_sub = {(r["site"], r["key"]): r["sub"] for r in db.execute(
        "SELECT site, key, sub FROM sorting WHERE sub IS NOT NULL")}
    rows = [r for r in db.execute(
        "SELECT site, key, course, week, module, filename, rel_path FROM files "
        "WHERE rel_path IS NOT NULL") if (root / r["rel_path"]).exists()
        and not (only_old and in_new_layout(r["rel_path"]))]
    found = []
    for i, r in enumerate(rows, 1):
        if stop is not None and stop.is_set():
            return []
        parts = r["rel_path"].split("/")
        # Old layout: [site folder/]course/type/section/[Moodle folders/]file. Count from the
        # site, not from r["course"], which a stopped run may already have renamed.
        site_dir = SITES.get(r["site"], {}).get("folder") or ""
        skip = len([x for x in site_dir.split("/") if x]) + 3
        if in_new_layout(r["rel_path"]):     # Semester/Course/Type/[topic]/[Moodle folders]/file
            got = saved_sub.get((r["site"], r["key"]))
            skip = 3 + (1 if section_dir(r["week"] or "") else 0)
            sub = json.loads(got) if got else parts[skip:-1]
        else:
            sub = parts[skip:-1] if len(parts) > skip + 1 else []
        if (r["site"], r["key"]) in manual:
            d = Decision(manual[(r["site"], r["key"])], "you", True)
        else:
            d = classify(cfg, r["filename"] or parts[-1], r["module"] or "", r["week"] or "",
                         read_doc(root / r["rel_path"]), is_assign=r["key"].startswith("assign:"))
        new_course = cmap.get(r["course"]) or stable_course_dir(db, r["course"] or "")
        found.append((r, parts[-1], sub, new_course, d))
        if progress:
            progress(i, len(rows))
    db.commit()                          # keep the course folders chosen above
    decisions = apply_majority([((r["site"], c, r["week"]), d) for r, _, _, c, d in found])
    moves = []
    for (r, disk_name, sub, new_course, _), d in zip(found, decisions):
        new_rel = target_rel(new_course, d.category, r["week"] or "", sub, disk_name,
                             len(str(root)), MAX_PATH_LEN)
        moves.append(Move(r["site"], r["key"], r["rel_path"], new_rel, new_course, d.category,
                          d.source, d.sure, sub))
    return moves


def apply_moves(root: Path, db, moves, log, progress=None, stop=None) -> dict:
    root = Path(root)
    counts = {"moved": 0, "unchanged": 0, "skipped": 0, "failed": 0}
    left = set()
    logf = open(root / STATE_DIR / "reorganize-log.txt", "a", encoding="utf-8")
    logf.write(f"\n=== {fmt_time(time.time())} ===\n")
    try:
        for i, m in enumerate(moves, 1):
            if stop is not None and stop.is_set():
                log("Stopped. The rest will be moved next time.")
                break
            src = root / m.old_rel
            rel = m.old_rel
            if m.new_rel != m.old_rel:
                dst = unique_path(root / m.new_rel)
                try:
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    _move(src, dst)
                except OSError as e:
                    counts["skipped"] += 1
                    _prune(root, dst.parent)             # don't leave empty new folders
                    log(f"  ! couldn't move (is it open?): {m.old_rel} ({e})")
                    if progress:
                        progress(i, len(moves))
                    continue
                rel = dst.relative_to(root).as_posix()
            try:
                db.execute("UPDATE files SET rel_path=?, category=?, course=? WHERE site=? AND key=?",
                           (rel, m.category, m.course, m.site, m.key))
                if rel != m.old_rel:
                    db.execute("UPDATE files SET dup_of=? WHERE dup_of=?", (rel, m.old_rel))
                    db.execute("UPDATE OR REPLACE local_hashes SET rel_path=? WHERE rel_path=?",
                               (rel, m.old_rel))
                db.execute("INSERT OR REPLACE INTO sorting(site, key, category, source, sure, sha256, sub) "
                           "VALUES(?,?,?,?,?,(SELECT sha256 FROM files WHERE site=? AND key=?),?)",
                           (m.site, m.key, m.category, m.source, int(m.sure), m.site, m.key,
                            json.dumps(list(m.sub), ensure_ascii=False)))
                db.commit()
            except Exception as e:           # keep disk and database in step
                db.rollback()
                counts["failed"] += 1
                log(f"  ! failed: {m.old_rel} ({e})")
                if rel != m.old_rel:
                    try:
                        _move(root / rel, src)
                        _prune(root, (root / rel).parent)
                    except OSError as e2:        # can't undo: say where the file is now
                        log(f"  ! {m.old_rel} is now at {rel} ({e2})")
                        logf.write(f"{m.old_rel} -> {rel}   (database not updated)\n")
                if progress:
                    progress(i, len(moves))
                continue
            if rel != m.old_rel:
                counts["moved"] += 1
                left.add(src.parent)
                logf.write(f"{m.old_rel} -> {rel}\n")
            else:
                counts["unchanged"] += 1
            if progress:
                progress(i, len(moves))
        # Course names everywhere else (duplicates, deadlines, links) follow the new folders.
        for old, new in _course_map(db).items():
            if old != new:
                for table in ("files", "assignments", "tests", "links"):
                    db.execute(f"UPDATE {table} SET course=? WHERE course=?", (new, old))
        db.commit()
    finally:
        logf.close()
    for folder in sorted(left, key=lambda p: len(p.parts), reverse=True):
        _prune(root, folder)
    return counts
