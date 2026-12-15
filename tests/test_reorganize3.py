"""Moving files saved in layout 1 or 2 into layout 3 (UIT_lms|Archive / Semester N / CODE / Type)."""

import json
from datetime import datetime
from pathlib import Path

import pytest

import uitlms.reorganize as reorg
import uitlms.semesters as semesters
from uitlms.config import DEFAULT_CONFIG
from uitlms.db import load_terms, open_db, save_term
from uitlms.semesters import DAY

T0 = int(datetime(2026, 7, 15, 12).timestamp())    # LMS uploads: the June 2026 term
NOW = int(datetime(2026, 8, 20, 12).timestamp())   # (archive ones, 182 days before: Jan 2026)


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    monkeypatch.setattr(semesters, "clock", lambda: NOW)
AI1 = "LMS Archive/CST-4104 Artificial Intelligence - 2026S2D - CST-4104 Artificial Intelligence"
AI2 = "Semester 4/CST-4104 Artificial Intelligence"
SE1 = "CST-3115 - CST-3115 Software Engineering"


def add(db, root, site, key, course, rel, *, cat="Lectures", week="00 General", module="",
        t=T0, sha=None, status="new", data=b"x"):
    if rel:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    fn = rel.rsplit("/", 1)[-1] if rel else key.rsplit("/", 1)[-1]
    db.execute("INSERT INTO files(site, key, course, category, week, module, filename, rel_path, "
               "status, sha256, time_created, time_modified) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
               (site, key, course, cat, week, module, fn, rel, status, sha, t, t))


@pytest.fixture
def cfg(tmp_path):
    c = json.loads(json.dumps(DEFAULT_CONFIG))
    c["root"] = str(tmp_path / "UIT-LMS")
    return c


@pytest.fixture
def old1(cfg):
    """Layout 1: archive CST-4104 (January 2026) and LMS CST-3115 (July 2026)."""
    root = Path(cfg["root"])
    db = open_db(root)
    for i in range(3):
        add(db, root, "archive", f"mod:{i}:/T{i}.pdf", AI1, f"{AI1}/Tutorials/02 Tutorials/Tutorial_{i}.pdf",
            cat="Tutorials", week="02 Tutorials", module=f"Tutorial {i}", t=T0 - 182 * DAY + i * DAY)
        add(db, root, "lms", f"mod:{10 + i}:/L{i}.pdf", SE1, f"{SE1}/Lectures/Week 01/Lecture {i}.pdf",
            week="Week 01", module=f"Lecture {i}", t=T0 + i * DAY)
    add(db, root, "archive", "mod:5:/color.pl", AI1,
        f"{AI1}/Lectures/00 General/Prolog Materials (SW, note)/color.pl", module="Prolog Materials (SW, note)",
        t=T0 - 180 * DAY)
    ai = f"{AI1}/Tutorials/02 Tutorials/Tutorial_0.pdf"
    add(db, root, "archive", "mod:6:/copy.pdf", AI1, None, status="duplicate", t=T0 - 180 * DAY)
    db.execute("UPDATE files SET dup_of=? WHERE key='mod:6:/copy.pdf'", (ai,))
    db.execute("INSERT INTO local_hashes VALUES(?, 'h', 1, 0)", (ai,))
    db.execute("INSERT INTO courses(site, id, folder, shortname, fullname) VALUES"
               "('archive', 1, ?, 'CST-4104 Artificial Intelligence - 2026S2D', "
               "'CST-4104 Artificial Intelligence')", (AI1,))
    db.execute("INSERT INTO assignments VALUES('archive', 9, ?, 'A1', 0, 0, 0, '')", (AI1,))
    db.execute("INSERT INTO assignments VALUES('lms', 9, ?, 'A1', 0, 0, 0, '')", (SE1,))
    db.execute("INSERT INTO links(site, cmid, course, name) VALUES('lms', 4, ?, 'Book')", (SE1,))
    db.commit()
    mine = root / SE1 / "Lectures" / "Week 01" / "my notes.txt"
    mine.write_text("mine")
    yield root, db, mine
    db.close()


def by_key(moves):
    return {m.key: m for m in moves}


def test_plan_1_to_3(old1, cfg):
    root, db, _ = old1
    moves = by_key(reorg.plan_moves(root, db, cfg))
    assert moves["mod:0:/T0.pdf"].new_rel == "Archive/Semester 1/CST-4104 Artificial Intelligence/Tuto/Tutorial_0.pdf"
    assert moves["mod:5:/color.pl"].new_rel == \
        "Archive/Semester 1/CST-4104 Artificial Intelligence/Lecture/Prolog Materials (SW, note)/color.pl"
    assert moves["mod:10:/L0.pdf"].new_rel == "UIT_lms/Semester 2/CST-3115 Software Engineering/Lecture/Week 01/Lecture 0.pdf"
    assert moves["mod:10:/L0.pdf"].course == "UIT_lms/Semester 2/CST-3115 Software Engineering"
    assert "mod:6:/copy.pdf" not in moves
    assert {k: v[1] for k, v in load_terms(db).items()} == {"archive:CST-4104": 1, "lms:CST-3115": 2}


def test_plan_1_to_3_with_current_semester(old1, cfg):
    root, db, _ = old1
    cfg["current_semester"] = 5
    moves = by_key(reorg.plan_moves(root, db, cfg))
    assert moves["mod:10:/L0.pdf"].new_rel.startswith("UIT_lms/Semester 5/CST-3115 Software Engineering/Lecture/")
    assert moves["mod:0:/T0.pdf"].new_rel.startswith("Archive/Semester 4/CST-4104 Artificial Intelligence/Tuto/")


def test_apply_1_to_3(old1, cfg):
    root, db, mine = old1
    counts = reorg.apply_moves(root, db, reorg.plan_moves(root, db, cfg), log=lambda m: None)
    assert counts == {"moved": 7, "unchanged": 0, "skipped": 0, "failed": 0}
    ai = "Archive/Semester 1/CST-4104 Artificial Intelligence/Tuto/Tutorial_0.pdf"
    assert (root / ai).exists()
    assert db.execute("SELECT dup_of FROM files WHERE key='mod:6:/copy.pdf'").fetchone()[0] == ai
    assert db.execute("SELECT rel_path FROM local_hashes").fetchone()[0] == ai
    assert dict(db.execute("SELECT site, course FROM assignments").fetchall()) == \
        {"archive": "Archive/Semester 1/CST-4104 Artificial Intelligence", "lms": "UIT_lms/Semester 2/CST-3115 Software Engineering"}
    assert db.execute("SELECT course FROM links").fetchone()[0] == "UIT_lms/Semester 2/CST-3115 Software Engineering"
    assert {r[0] for r in db.execute("SELECT DISTINCT course FROM files")} == \
        {"Archive/Semester 1/CST-4104 Artificial Intelligence", "UIT_lms/Semester 2/CST-3115 Software Engineering"}
    assert db.execute("SELECT category FROM files WHERE key='mod:0:/T0.pdf'").fetchone()[0] == "Tutorials"
    assert mine.read_text() == "mine"                                # hand-added file untouched
    assert not (root / AI1).exists() and not (root / "LMS Archive").exists()
    assert (root / SE1 / "Lectures" / "Week 01").exists()            # still holds my notes
    log = (root / ".uitlms" / "reorganize-log.txt").read_text(encoding="utf-8")
    assert log.count(" -> ") == 7
    assert reorg.needs_reorganize(root, {"layout": 2}) == 0


def test_same_code_on_both_sites_gets_a_folder_per_site(old1, cfg):
    root, db, _ = old1
    add(db, root, "lms", "mod:20:/x.pdf", AI1.split("/", 1)[1], "CST-4104 AI/Lectures/Week 01/x.pdf",
        week="Week 01", t=T0)
    db.commit()
    moves = by_key(reorg.plan_moves(root, db, cfg))
    assert moves["mod:20:/x.pdf"].new_rel.startswith("UIT_lms/Semester 2/CST-4104 Artificial Intelligence/Lecture/")
    assert moves["mod:0:/T0.pdf"].new_rel.startswith("Archive/Semester 1/CST-4104 Artificial Intelligence/")


def test_apply_clears_empty_leftover_folders(old1, cfg):
    """Folders that never held a saved file (declined videos, say) go too, but a folder
    that still has one of your own files stays."""
    root, db, mine = old1
    (root / AI1 / "Lectures/02 Basics/Lecture Videos (Basics)").mkdir(parents=True)
    (root / SE1 / "Tutorials/Week 02").mkdir(parents=True)
    reorg.apply_moves(root, db, reorg.plan_moves(root, db, cfg), log=lambda m: None)
    assert not (root / "LMS Archive").exists()
    assert not (root / SE1 / "Tutorials").exists()
    assert mine.read_text() == "mine"
    assert sorted(p.name for p in root.iterdir()) == [".uitlms", "Archive", SE1, "UIT_lms"]


@pytest.fixture
def old2(cfg):
    """Layout 2, already sorted: decisions and Moodle folders are in the sorting table."""
    root = Path(cfg["root"])
    db = open_db(root)
    rel = f"{AI2}/Tutorials/AI.pdf"
    add(db, root, "archive", "mod:1:/AI.pdf", AI2, rel, cat="Tutorials", week="02 Tutorials",
        module="AI Note", t=T0 - 182 * DAY, sha="s1")
    db.execute("INSERT INTO sorting VALUES('archive','mod:1:/AI.pdf','Tutorials','section',1,'s1','[]')")
    rel2 = f"{AI2}/Lectures/Week3 Pack/a.pdf"
    add(db, root, "archive", "mod:2:/a.pdf", AI2, rel2, week="03 Search Strategies Explained In Depth",
        module="Week3 Pack", t=T0 - 181 * DAY, sha="s2")
    db.execute("INSERT INTO sorting VALUES('archive','mod:2:/a.pdf','Lectures','name',1,'s2',?)",
               (json.dumps(["Week3 Pack"]),))
    add(db, root, "lms", "mod:3:/L.pdf", "Semester 3/CST-3115 Software Engineering",
        "Semester 3/CST-3115 Software Engineering/Lectures/L.pdf", t=T0, sha="s3")
    db.execute("INSERT INTO sorting VALUES('lms','mod:3:/L.pdf','Lectures','you',1,'s3','[]')")
    db.commit()
    yield root, db
    db.close()


def test_plan_2_to_3_reuses_stored_decisions(old2, cfg, monkeypatch):
    root, db = old2
    monkeypatch.setattr(reorg, "read_doc", lambda *a, **k: pytest.fail("re-read a sorted file"))
    moves = by_key(reorg.plan_moves(root, db, cfg))
    assert moves["mod:1:/AI.pdf"].new_rel == "Archive/Semester 1/CST-4104 Artificial Intelligence/Tuto/AI.pdf"
    assert (moves["mod:1:/AI.pdf"].category, moves["mod:1:/AI.pdf"].source) == ("Tutorials", "section")
    assert moves["mod:2:/a.pdf"].new_rel == \
        "Archive/Semester 1/CST-4104 Artificial Intelligence/Lecture/03 Search Strategies Explained In Depth/Week3 Pack/a.pdf"
    assert moves["mod:3:/L.pdf"].new_rel == "UIT_lms/Semester 2/CST-3115 Software Engineering/Lecture/L.pdf"


def test_changed_file_is_sorted_again(old2, cfg, monkeypatch):
    root, db = old2
    db.execute("UPDATE files SET sha256='new' WHERE key='mod:1:/AI.pdf'")
    db.commit()
    seen, real = [], reorg.read_doc
    monkeypatch.setattr(reorg, "read_doc", lambda p, **k: seen.append(p.name) or real(p, **k))
    reorg.plan_moves(root, db, cfg)
    assert seen == ["AI.pdf"]


def test_needs_reorganize_for_layout2_user(old2):
    root, db = old2
    assert reorg.needs_reorganize(root, {"layout": 2}) == 3
    assert reorg.needs_reorganize(root, {"layout": 3}) == 0


def test_semester_fix_moves_course_and_replans_fast(old2, cfg, monkeypatch):
    root, db = old2
    reorg.apply_moves(root, db, reorg.plan_moves(root, db, cfg), log=lambda m: None)
    save_term(db, "archive:CST-4104", T0 - 182 * DAY, 4, "you")
    db.commit()
    monkeypatch.setattr(reorg, "read_doc", lambda *a, **k: pytest.fail("re-read a sorted file"))
    moves = reorg.plan_moves(root, db, cfg, only_old=False)
    counts = reorg.apply_moves(root, db, moves, log=lambda m: None)
    assert counts["moved"] == 2 and counts["unchanged"] == 1
    assert (root / "Archive/Semester 4/CST-4104 Artificial Intelligence/Tuto/AI.pdf").exists()
    assert (root / "Archive/Semester 4/CST-4104 Artificial Intelligence/Lecture/03 Search Strategies Explained In Depth"
                   "/Week3 Pack/a.pdf").exists()
    assert not (root / "Archive/Semester 1").exists()
    assert {r[0] for r in db.execute("SELECT course FROM files WHERE site='archive'")} == \
        {"Archive/Semester 4/CST-4104 Artificial Intelligence"}


def test_locked_file_skipped_and_retried(old2, cfg, monkeypatch):
    root, db = old2
    real = reorg._move
    monkeypatch.setattr(reorg, "_move", lambda s, d: (_ for _ in ()).throw(PermissionError())
                        if s.name == "AI.pdf" else real(s, d))
    counts = reorg.apply_moves(root, db, reorg.plan_moves(root, db, cfg), log=lambda m: None)
    assert counts["skipped"] == 1
    assert reorg.needs_reorganize(root, {"layout": 2}) == 1
    monkeypatch.setattr(reorg, "_move", real)
    left = reorg.plan_moves(root, db, cfg)
    assert [m.key for m in left] == ["mod:1:/AI.pdf"]
    reorg.apply_moves(root, db, left, log=lambda m: None)
    assert (root / "Archive/Semester 1/CST-4104 Artificial Intelligence/Tuto/AI.pdf").exists()
    assert not (root / AI2).exists()


def test_finish_layout_resets_semester_choices():
    c = {"layout": 2, "semesters": [4], "semesters_seen": {"lms": [4]}, "excluded_courses": {"lms": ["3"]}}
    reorg.finish_layout(c)
    assert c == {"layout": 3, "semesters": [], "semesters_seen": {}, "excluded_courses": {"lms": ["3"]}}


def test_renames_take_names_from_the_reorganize_log(cfg):
    """Courses whose Moodle names aren't stored get them from the old folders the
    one-time reorganize moved them out of."""
    root = Path(cfg["root"])
    db = open_db(root)
    try:
        add(db, root, "archive", "mod:1:/x.pdf", "Archive/Semester 1/CST-1201",
            "Archive/Semester 1/CST-1201/Lecture/x.pdf", sha="s1")
        db.execute("INSERT INTO sorting VALUES('archive','mod:1:/x.pdf','Lectures','name',1,'s1','[]')")
        add(db, root, "lms", "mod:2:/y.pdf", "UIT_lms/Semester 5/CST-3115",
            "UIT_lms/Semester 5/CST-3115/Lecture/y.pdf")
        db.commit()
        (root / ".uitlms" / "reorganize-log.txt").write_text(
            "\n=== 2026-12-14 09:50 ===\n"
            "LMS Archive/CST-1201-D - CST-1201_Calc/Lectures/x.pdf -> Archive/Semester 1/CST-1201/Lecture/x.pdf\n"
            "LMS Archive/CST-1201-D - CST-1201_Calculus/Lectures/z.pdf -> Archive/Semester 1/CST-1201/Lecture/z.pdf\n",
            encoding="utf-8")
        moves = reorg.plan_renames(root, db, cfg)
        assert moves.courses == {("archive", "Archive/Semester 1/CST-1201"):
                                 "Archive/Semester 1/CST-1201 Calculus"}
        assert [m.new_rel for m in moves] == ["Archive/Semester 1/CST-1201 Calculus/Lecture/x.pdf"]
    finally:
        db.close()
