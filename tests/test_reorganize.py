import json
import threading

import pytest

import uitlms.reorganize as reorg
from uitlms.config import DEFAULT_CONFIG
from uitlms.db import open_db

AI_OLD = "LMS Archive/CST-4104 Artificial Intelligence - 2026S2D - CST-4104 Artificial Intelligence"
DF_OLD = "LMS Archive/CST-1401-D - CST-1401_Digital Fundamentals of Computer Systems"
DF_DISK = "LMS Archive/CST-1401-D - CST-1401_Digital Funda"        # shortened on disk
AI_NEW = "Semester 4/CST-4104 Artificial Intelligence"
DF_NEW = "Semester 1/CST-1401 Digital Fundamentals of Computer Systems"

FILES = [  # key, course, disk course, category, week, module, filename, sub, content
    ("mod:1:/AI.pdf", AI_OLD, AI_OLD, "Lectures", "02 Tutorials", "AI Note", "AI.pdf", [], b"ai"),
    ("mod:2:/color.pl", AI_OLD, AI_OLD, "Lectures", "00 General", "Prolog Materials (SW, note)",
     "color.pl", ["Prolog Materials (SW, note)"], b"pl"),
    ("mod:3:/Tutorial_1.pdf", DF_OLD, DF_DISK, "Tutorials", "02 Tutorials", "Tutorial 1",
     "Tutorial_1.pdf", [], b"t1"),
    ("mod:4:/Tutorial_1.pdf", DF_OLD, DF_DISK, "Tutorials", "04 Tutorials", "Tutorial 1 (again)",
     "Tutorial_1.pdf", [], b"t1b"),
]


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "UIT-LMS"
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    cfg["root"] = str(root)
    db = open_db(root)
    for key, course, disk, cat, week, module, fn, sub, data in FILES:
        rel = "/".join([disk, cat, week] + sub + [fn])
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
        db.execute("INSERT INTO files(site, key, course, category, week, module, filename, rel_path, "
                   "status) VALUES('archive',?,?,?,?,?,?,?, 'new')", (key, course, cat, week, module, fn, rel))
    ai_rel = f"{AI_OLD}/Lectures/02 Tutorials/AI.pdf"
    db.execute("INSERT INTO files(site, key, course, category, week, module, filename, rel_path, status, "
               "dup_of) VALUES('archive','mod:5:/AI copy.pdf',?,'Lectures','02 Tutorials','AI copy',"
               "'AI copy.pdf',NULL,'duplicate',?)", (AI_OLD, ai_rel))
    db.execute("INSERT INTO local_hashes VALUES(?, 'h', 2, 0)", (ai_rel,))
    db.execute("INSERT INTO courses VALUES('archive', 1, ?, 'CST-4104 Artificial Intelligence - 2026S2D',"
               " 'CST-4104 Artificial Intelligence')", (AI_OLD,))
    db.execute("INSERT INTO assignments VALUES('archive', 9, ?, 'A1', 0, 0, 0, '')", (AI_OLD,))
    db.commit()
    mine = root / AI_OLD / "Lectures" / "02 Tutorials" / "my notes.txt"
    mine.write_text("mine")
    return root, db, cfg, mine


def by_key(moves):
    return {m.key: m for m in moves}


def test_plan_maps_old_to_new(world):
    root, db, cfg, _ = world
    moves = by_key(reorg.plan_moves(root, db, cfg))
    assert moves["mod:1:/AI.pdf"].new_rel == f"{AI_NEW}/Tutorials/AI.pdf"
    assert moves["mod:1:/AI.pdf"].category == "Tutorials"
    assert moves["mod:2:/color.pl"].new_rel == f"{AI_NEW}/Lectures/Prolog Materials (SW, note)/color.pl"
    assert moves["mod:3:/Tutorial_1.pdf"].new_rel == f"{DF_NEW}/Tutorials/Tutorial_1.pdf"
    assert "mod:5:/AI copy.pdf" not in moves                     # duplicates have no file of their own


def test_apply_moves_files_and_updates_db(world):
    root, db, cfg, mine = world
    counts = reorg.apply_moves(root, db, reorg.plan_moves(root, db, cfg), log=lambda m: None)
    assert counts["moved"] == 4 and counts["skipped"] == 0
    rels = {r["key"]: r["rel_path"] for r in db.execute("SELECT key, rel_path FROM files")}
    for key, rel in rels.items():
        if rel:
            assert (root / rel).exists(), key
    assert rels["mod:1:/AI.pdf"] == f"{AI_NEW}/Tutorials/AI.pdf"
    assert db.execute("SELECT dup_of FROM files WHERE key='mod:5:/AI copy.pdf'").fetchone()[0] == \
        f"{AI_NEW}/Tutorials/AI.pdf"
    assert db.execute("SELECT rel_path FROM local_hashes").fetchone()[0] == f"{AI_NEW}/Tutorials/AI.pdf"
    assert {r[0] for r in db.execute("SELECT DISTINCT course FROM files")} == {AI_NEW, DF_NEW}
    assert db.execute("SELECT course FROM assignments").fetchone()[0] == AI_NEW
    srt = db.execute("SELECT category, source FROM sorting WHERE key='mod:1:/AI.pdf'").fetchone()
    assert tuple(srt) == ("Tutorials", "section")
    assert mine.read_text() == "mine"                               # hand-added file untouched
    assert not (root / DF_DISK).exists()                            # emptied folders removed
    log = (root / ".uitlms" / "reorganize-log.txt").read_text(encoding="utf-8")
    assert log.count(" -> ") == 4


def test_clash_gets_suffix(world):
    root, db, cfg, _ = world
    reorg.apply_moves(root, db, reorg.plan_moves(root, db, cfg), log=lambda m: None)
    t = root / DF_NEW / "Tutorials"
    assert sorted(p.name for p in t.iterdir()) == ["Tutorial_1 (2).pdf", "Tutorial_1.pdf"]
    assert {p.read_bytes() for p in t.iterdir()} == {b"t1", b"t1b"}


def test_locked_file_skipped(world, monkeypatch):
    root, db, cfg, _ = world
    real = reorg._move

    def fake(src, dst):
        if src.name == "AI.pdf":
            raise PermissionError("in use")
        real(src, dst)
    monkeypatch.setattr(reorg, "_move", fake)
    counts = reorg.apply_moves(root, db, reorg.plan_moves(root, db, cfg), log=lambda m: None)
    assert counts["skipped"] == 1 and counts["moved"] == 3
    rel = db.execute("SELECT rel_path FROM files WHERE key='mod:1:/AI.pdf'").fetchone()[0]
    assert rel == f"{AI_OLD}/Lectures/02 Tutorials/AI.pdf" and (root / rel).exists()


def test_stop_midway_consistent(world):
    root, db, cfg, _ = world
    stop = threading.Event()
    reorg.apply_moves(root, db, reorg.plan_moves(root, db, cfg), log=lambda m: None,
                      progress=lambda d, t: stop.set(), stop=stop)
    rows = db.execute("SELECT rel_path FROM files WHERE rel_path IS NOT NULL").fetchall()
    assert all((root / r[0]).exists() for r in rows)
    assert sum(r[0].startswith("Semester") for r in rows) == 1


def test_needs_reorganize(world, tmp_path):
    root, db, cfg, _ = world
    assert reorg.needs_reorganize(root, cfg) == 4
    cfg["layout"] = 2
    assert reorg.needs_reorganize(root, cfg) == 0
    assert reorg.needs_reorganize(tmp_path / "empty", {"layout": 1}) == 0


def test_resume_handles_only_leftovers(world, monkeypatch):
    root, db, cfg, _ = world
    real = reorg._move
    monkeypatch.setattr(reorg, "_move", lambda s, d: (_ for _ in ()).throw(PermissionError())
                        if s.name == "AI.pdf" else real(s, d))
    reorg.apply_moves(root, db, reorg.plan_moves(root, db, cfg), log=lambda m: None)
    assert reorg.needs_reorganize(root, cfg) == 1                  # only AI.pdf is left
    monkeypatch.setattr(reorg, "_move", real)
    left = reorg.plan_moves(root, db, cfg, only_old=True)
    assert [m.key for m in left] == ["mod:1:/AI.pdf"]
    reorg.apply_moves(root, db, left, log=lambda m: None)
    assert reorg.needs_reorganize(root, cfg) == 0


def test_resume_keeps_moodle_folder_for_current_site(world, monkeypatch):
    root, db, cfg, _ = world
    old = "CST-4104 - CST-4104 Artificial Intelligence"
    rel = f"{old}/Lectures/03 Search/Week3 Pack/a.pdf"
    (root / rel).parent.mkdir(parents=True)
    (root / rel).write_bytes(b"a")
    db.execute("INSERT INTO files(site, key, course, category, week, module, filename, rel_path, status) "
               "VALUES('lms','mod:7:/a.pdf',?,'Lectures','03 Search','Week3 Pack','a.pdf',?,'new')", (old, rel))
    db.commit()
    real = reorg._move
    monkeypatch.setattr(reorg, "_move", lambda s, d: (_ for _ in ()).throw(PermissionError())
                        if s.name == "a.pdf" else real(s, d))
    reorg.apply_moves(root, db, reorg.plan_moves(root, db, cfg), log=lambda m: None)
    monkeypatch.setattr(reorg, "_move", real)
    left = by_key(reorg.plan_moves(root, db, cfg, only_old=True))["mod:7:/a.pdf"]
    assert left.sub == ["Week3 Pack"]
    assert left.new_rel.endswith("03 Search/Week3 Pack/a.pdf")


def test_course_folder_chosen_once_per_code(world):
    root, db, cfg, _ = world
    from uitlms.db import stable_course_dir
    stored = "LMS Archive/CST-2602-D - CST-2602 Myanmar Literature and Language (Social Communicati"
    first = stable_course_dir(db, stored)
    assert first == "Semester 2/CST-2602 Myanmar Literature and Language"
    assert stable_course_dir(db, "CST-2602-D", "CST-2602 Myanmar Literature and Language (Social Communication)") == first
    assert stable_course_dir(db, "CST-2602", "Myanmar Literature (renamed by teacher)") == first
    from uitlms.naming import course_dir
    assert stable_course_dir(db, "E-1101", "English") == course_dir("E-1101", "English")     # no code: not stored
    assert db.execute("SELECT COUNT(*) FROM course_dirs").fetchone()[0] == 1   # only CST-2602


class _FailingDB:
    """Wraps the state DB; the per-file update for one key fails like a locked database."""

    def __init__(self, db, key):
        self.db, self.key = db, key

    def execute(self, sql, params=()):
        if sql.startswith("UPDATE files SET rel_path") and self.key in params:
            import sqlite3
            raise sqlite3.OperationalError("database is locked")
        return self.db.execute(sql, params)

    def __getattr__(self, name):
        return getattr(self.db, name)


def test_db_failure_moves_file_back(world):
    root, db, cfg, _ = world
    old = f"{AI_OLD}/Lectures/02 Tutorials/AI.pdf"
    counts = reorg.apply_moves(root, _FailingDB(db, "mod:1:/AI.pdf"), reorg.plan_moves(root, db, cfg),
                               log=lambda m: None)
    assert counts["failed"] == 1 and counts["moved"] == 3
    assert (root / old).exists()
    assert db.execute("SELECT rel_path FROM files WHERE key='mod:1:/AI.pdf'").fetchone()[0] == old
    assert not (root / AI_NEW / "Tutorials").exists()               # no empty folder left


def test_failed_move_back_is_logged_not_raised(world, monkeypatch):
    root, db, cfg, _ = world
    real = reorg._move

    def fake(src, dst):
        if dst.name == "AI.pdf" and dst.parent.name == "02 Tutorials":
            raise PermissionError("locked by antivirus")       # the move back fails too
        real(src, dst)
    monkeypatch.setattr(reorg, "_move", fake)
    logs = []
    counts = reorg.apply_moves(root, _FailingDB(db, "mod:1:/AI.pdf"), reorg.plan_moves(root, db, cfg),
                               log=logs.append)
    assert counts["failed"] == 1 and counts["moved"] == 3
    new = f"{AI_NEW}/Tutorials/AI.pdf"
    assert (root / new).exists()
    assert any(new in m for m in logs)
    assert new in (root / ".uitlms" / "reorganize-log.txt").read_text(encoding="utf-8")
    assert db.execute("SELECT course FROM assignments").fetchone()[0] == AI_NEW   # finished the run


def test_locked_file_leaves_no_empty_folders(world, monkeypatch):
    root, db, cfg, _ = world
    real = reorg._move
    monkeypatch.setattr(reorg, "_move", lambda s, d: (_ for _ in ()).throw(PermissionError())
                        if s.name == "AI.pdf" else real(s, d))
    reorg.apply_moves(root, db, reorg.plan_moves(root, db, cfg), log=lambda m: None)
    assert not (root / AI_NEW / "Tutorials").exists()


def test_replanning_moved_files_changes_nothing(world):
    root, db, cfg, _ = world
    reorg.apply_moves(root, db, reorg.plan_moves(root, db, cfg), log=lambda m: None)
    assert reorg.plan_moves(root, db, cfg) == []                    # default: only old-layout files
    again = by_key(reorg.plan_moves(root, db, cfg, only_old=False))
    assert again["mod:2:/color.pl"].sub == ["Prolog Materials (SW, note)"]
    assert all(m.new_rel == m.old_rel for m in again.values())


def test_sorting_keeps_content_hash(world):
    root, db, cfg, _ = world
    db.execute("UPDATE files SET sha256='abc' WHERE key='mod:1:/AI.pdf'")
    db.commit()
    reorg.apply_moves(root, db, reorg.plan_moves(root, db, cfg), log=lambda m: None)
    assert db.execute("SELECT sha256 FROM sorting WHERE key='mod:1:/AI.pdf'").fetchone()[0] == "abc"
