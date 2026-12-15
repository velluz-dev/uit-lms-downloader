"""Move already-downloaded files into the newest layout.

Layout 3 is UIT_lms|Archive / Semester N / CODE / Lecture|Tuto|... / [topic] / file.
plan_moves() works out where every tracked file should be: it numbers the courses'
semesters from the database, reuses each file's stored sort decision when the file hasn't
changed, and reads the first pages of the rest. apply_moves() moves them one by one: each
file is either fully at its old path (and the database says so) or fully at its new one.
Files the app didn't download are never touched, and only folders left empty are removed.
The same two steps move a course's files after its semester is changed.
"""

import json
import os
import time
from pathlib import Path
from typing import NamedTuple

from .classify import Decision, apply_majority, classify
from .constants import SITES, STATE_DIR
from .db import TERM_TABLES, assign_terms_from_db, course_title, open_db, stable_course_dir
from .layout import SITE_DIRS, course_dir3, dir_semester, layout_of, section_dir, target_rel
from .naming import course_code, fmt_time, unique_path
from .naming import prune_empty as _prune
from .reader import read_doc
from .semesters import course_key, current_semester

LATEST = 3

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


class MovePlan(list):
    """The moves, plus each course's new folder: {(site, old course string): new}."""

    def __init__(self, moves=(), courses=None):
        super().__init__(moves)
        self.courses = dict(courses or {})


def in_new_layout(rel: str) -> bool:
    """True for a path already in the newest layout (UIT_lms/..., Archive/...)."""
    return layout_of(rel) >= LATEST


def finish_layout(cfg: dict):
    """Mark the move to layout 3 done. The old semester choices counted code digits, which
    meant something else, so they start over."""
    cfg["layout"] = LATEST
    cfg["semesters"] = []
    cfg["semesters_seen"] = {}


def _move(src: Path, dst: Path):
    os.replace(src, dst)


def _course_map(db, target=LATEST, cfg=None) -> dict:
    """(site, course folder string) -> the course's folder in the target layout. Keyed by
    site too: in layout 3 the site is part of the path, so a code on both sites gets a
    folder on each. Layout 3 first gives every course a semester (see semesters.py)."""
    if target >= 3:
        keys, terms = assign_terms_from_db(db, current_semester(cfg))
        return {k: course_dir3(k[0], course_title(db, ck, fallback=k[1:]), terms[ck][1] if ck in terms else None)
                for k, ck in keys.items() if k[0] in SITE_DIRS}
    known = {(r["site"], r["folder"]): (r["shortname"], r["fullname"])
             for r in db.execute("SELECT site, folder, shortname, fullname FROM courses")}
    out = {}
    for table in TERM_TABLES:
        for site, c in db.execute(f"SELECT DISTINCT site, course FROM {table}"):
            if c and (site, c) not in out:
                out[(site, c)] = stable_course_dir(db, *known.get((site, c), (c,)))
    return out


def needs_reorganize(root: Path, cfg: dict, target=LATEST) -> int:
    """How many downloaded files the one-time move would look at (0 = nothing to do)."""
    if int(cfg.get("layout") or 1) >= target or not (Path(root) / STATE_DIR / "state.db").exists():
        return 0
    db = open_db(Path(root))
    try:
        rows = db.execute("SELECT rel_path FROM files WHERE rel_path IS NOT NULL").fetchall()
        return sum(1 for (rel,) in rows if layout_of(rel) < target and (Path(root) / rel).exists())
    finally:
        db.close()


def _sub_folders(r, parts, saved) -> list:
    """The Moodle folders a stored path has between its type/topic folder and the file."""
    lay = layout_of(r["rel_path"])
    topic = 1 if section_dir(r["week"] or "") else 0
    if lay >= 3:                    # Site/Semester/Course/Type/[topic]/[Moodle folders]/file
        skip = 4 + topic
    elif lay == 2:                  # Semester/Course/Type/[topic]/[Moodle folders]/file
        skip = 3 + topic
    else:
        # [site folder/]course/type/section/[Moodle folders/]file. Count from the site, not
        # from r["course"], which a stopped run may already have renamed.
        site_dir = SITES.get(r["site"], {}).get("folder") or ""
        skip = len([x for x in site_dir.split("/") if x]) + 3
        return parts[skip:-1] if len(parts) > skip + 1 else []
    return json.loads(saved) if saved else parts[skip:-1]


def plan_moves(root: Path, db, cfg, progress=None, stop=None, only_old=True,
               target=LATEST, cmap=None) -> list:
    """only_old (default): just the files not yet in the target layout. only_old=False also
    re-plans files already there (after a semester fix), keeping their Moodle folders.
    cmap: only the files of these courses ({(site, course): new folder}).
    A file whose stored sort decision matches its content hash isn't read again."""
    root = Path(root)
    only = cmap is not None
    cmap = cmap if only else _course_map(db, target, cfg)
    db.commit()                          # keep the course folders / semesters chosen above
    stored = {(r["site"], r["key"]): r for r in db.execute(
        "SELECT site, key, category, source, sure, sha256, sub FROM sorting")}
    rows = [r for r in db.execute(
        "SELECT site, key, course, week, module, filename, rel_path, sha256 FROM files "
        "WHERE rel_path IS NOT NULL") if (root / r["rel_path"]).exists()
        and not (only_old and layout_of(r["rel_path"]) >= target)
        and not (only and (r["site"], r["course"]) not in cmap)]
    found = []
    for i, r in enumerate(rows, 1):
        if stop is not None and stop.is_set():
            return []
        parts = r["rel_path"].split("/")
        got = stored.get((r["site"], r["key"]))
        sub = _sub_folders(r, parts, got["sub"] if got else None)
        if got and got["source"] == "you":
            d = Decision(got["category"], "you", True)
        elif got and got["sha256"] and got["sha256"] == r["sha256"]:
            d = Decision(got["category"], got["source"], bool(got["sure"]))
        else:
            d = classify(cfg, r["filename"] or parts[-1], r["module"] or "", r["week"] or "",
                         read_doc(root / r["rel_path"]), is_assign=r["key"].startswith("assign:"))
        new_course = cmap.get((r["site"], r["course"]))
        if not new_course:
            new_course = (course_dir3(r["site"], course_title(db, course_key(r["site"], r["course"] or ""),
                                                   fallback=(r["course"] or "",)),
                                      None) if target >= 3 else stable_course_dir(db, r["course"] or ""))
        found.append((r, parts[-1], sub, new_course, d))
        if progress:
            progress(i, len(rows))
    db.commit()
    decisions = apply_majority([((r["site"], c, r["week"]), d) for r, _, _, c, d in found])
    moves = MovePlan(courses=cmap)
    for (r, disk_name, sub, new_course, _), d in zip(found, decisions):
        new_rel = target_rel(new_course, d.category, r["week"] or "", sub, disk_name,
                             len(str(root)), MAX_PATH_LEN, layout=target)
        moves.append(Move(r["site"], r["key"], r["rel_path"], new_rel, new_course, d.category,
                          d.source, d.sure, sub))
    return moves


def _old_names(root: Path) -> dict:
    """{course key: [old course folder names]} from the reorganize log, whose lines say
    where each file moved from ('LMS Archive/CST-1201-D - CST-1201_Calculus/...')."""
    sites = {v: k for k, v in SITE_DIRS.items()}
    out = {}
    try:
        lines = (root / STATE_DIR / "reorganize-log.txt").read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for line in lines:
        old, sep, new = line.partition(" -> ")
        new = new.split("   (")[0].split("/")
        if not sep or len(new) < 3 or new[0] not in sites:
            continue
        code = course_code(new[2])
        name = next((p for p in old.split("/") if code and course_code(p) == code), None)
        if name:
            out.setdefault(f"{sites[new[0]]}:{code}", set()).add(name)
    return {k: sorted(v, key=len, reverse=True) for k, v in out.items()}


def plan_renames(root: Path, db, cfg, stop=None) -> MovePlan:
    """Moves for courses already in the newest layout whose folder should be named
    differently now (an earlier version named them with the code alone). Files still in an
    older layout are left for the one-time reorganize the student is asked about."""
    cmap, logged = {}, None
    for table in TERM_TABLES:
        for site, course in db.execute(f"SELECT DISTINCT site, course FROM {table}"):
            if course and site in SITE_DIRS and layout_of(course) >= LATEST:
                if logged is None:
                    logged = _old_names(Path(root))
                ck = course_key(site, course)
                new = course_dir3(site, course_title(db, ck, fallback=(course, *logged.get(ck, ())[:1])),
                                  dir_semester(course))
                if new != course:
                    cmap[(site, course)] = new
    db.commit()
    if not cmap:
        return MovePlan()
    return plan_moves(root, db, cfg, stop=stop, only_old=False, cmap=cmap)


def apply_moves(root: Path, db, moves, log, progress=None, stop=None) -> dict:
    """moves: from plan_moves. Course names in every table follow its course map."""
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
        for (site, old), new in getattr(moves, "courses", {}).items():
            if old != new:
                for table in TERM_TABLES:
                    db.execute(f"UPDATE {table} SET course=? WHERE site=? AND course=?",
                               (new, site, old))
        db.commit()
    finally:
        logf.close()
    for folder in sorted(left, key=lambda p: len(p.parts), reverse=True):
        _prune(root, folder)
    for (site, old), new in getattr(moves, "courses", {}).items():
        if old and old != new:
            _clear_empty(root, root / old)
    return counts


def _clear_empty(root: Path, folder: Path):
    """Remove the empty folders left in a course's old folder (ones that never held a saved
    file, like declined videos), then the folder itself and its parents if that empties them.
    A folder with anything in it stays."""
    if root not in folder.parents or STATE_DIR in folder.relative_to(root).parts:
        return
    if not folder.is_dir():
        _prune(root, folder.parent)
        return
    for d, _, _ in os.walk(folder, topdown=False):        # deepest first
        try:
            os.rmdir(d)                     # fails if anything is left inside
        except OSError:
            pass
    _prune(root, folder.parent)
