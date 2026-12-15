"""Layout 3: UIT_lms|Archive / Semester N / CODE / Lecture|Tuto|... with semesters from upload dates."""

import hashlib
import json
from datetime import datetime

import pytest

import uitlms.reorganize as reorg
import uitlms.semesters as semesters
import uitlms.sync as syncmod
from uitlms.config import DEFAULT_CONFIG
from uitlms.db import load_terms, open_db
from uitlms.moodle import MoodleError
from uitlms.semesters import DAY
from uitlms.sync import Syncer


def ts(y, m, d=15):
    return int(datetime(y, m, d, 12).timestamp())


T0 = ts(2026, 12, 1)                       # this term's uploads (Semester 5: Nov 2026 - Mar 2027)
NOW = ts(2026, 12, 14)

ARCHIVE = [  # (id, code, upload time): Semesters 1-4 on the UIT calendar
    (11, "CST-1101", ts(2025, 1, 10)), (12, "CST-1201", ts(2025, 1, 19)),
    (13, "CST-1301", ts(2025, 7, 10)), (14, "CST-1401", ts(2025, 7, 15)),
    (15, "CST-2101", ts(2025, 12, 5)), (16, "CST-2202", ts(2025, 12, 8)),
    (17, "CST-2302", ts(2026, 7, 28)), (18, "CST-2402", ts(2026, 8, 5)),
]
LMS = [(31, "CST-3115", T0), (32, "CST-3201", T0 - 10 * DAY)]


class FakeSite:
    def __init__(self, name, courses, broken=(), prefix="", firstaccess=None):
        self.base = f"https://{name}.example"
        self.courses = {cid: (code, t) for cid, code, t in courses}
        self.broken = set(broken)
        self.prefix, self.firstaccess = prefix, firstaccess
        self.calls = []

    def call(self, fn, **kw):
        self.calls.append((fn, kw.get("courseid")))
        if fn == "core_user_get_users_by_field":
            return [{"id": kw["values"][0], "firstaccess": self.firstaccess or 0}]
        if fn == "core_enrol_get_users_courses":
            return [{"id": cid, "shortname": f"{self.prefix}{code}-Sec-D",
                     "fullname": f"{code} Course {cid}", "startdate": 0}
                    for cid, (code, _) in self.courses.items()]
        if fn == "core_course_get_contents":
            cid = kw["courseid"]
            if cid in self.broken:
                raise MoodleError("nopermissions", "can't read")
            _, t = self.courses[cid]
            mods = [{"id": cid * 100 + i, "modname": "resource", "name": f"Lecture {i}",
                     "contents": [{"type": "file", "filename": f"Lecture {i}.pdf", "filepath": "/",
                                   "fileurl": f"{self.base}/{cid}/{i}", "filesize": 3,
                                   "timecreated": t + i * DAY, "timemodified": t + i * DAY}]}
                    for i in range(3)]
            return [{"section": 1, "name": "Lectures", "modules": mods}]
        if fn == "mod_assign_get_assignments":
            return {"courses": [{"id": cid, "assignments": [{"cmid": cid * 10, "name": "A1"}]}
                                for cid in kw["courseids"]]}
        return {"quizzes": []}

    def download(self, url, tmp):
        tmp.write_bytes(url.encode())
        return hashlib.sha256(url.encode()).hexdigest()

    def contents_calls(self):
        return [cid for fn, cid in self.calls if fn == "core_course_get_contents"]


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setenv("UITLMS_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(syncmod, "save_config", lambda c: None)
    monkeypatch.setattr(semesters, "clock", lambda: NOW)
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    cfg.update(root=str(tmp_path / "UIT-LMS"), layout=3, notify=False)
    sites = {"lms": FakeSite("lms", LMS), "archive": FakeSite("archive", ARCHIVE)}
    monkeypatch.setattr(syncmod, "connect", lambda site, log: (sites[site], {"userid": 1}))

    def go(**kw):
        logs = []
        Syncer(cfg, log=logs.append).run(sites=["lms", "archive"], **kw)
        return logs
    go.cfg, go.sites, go.root = cfg, sites, tmp_path / "UIT-LMS"
    return go


def test_mock_sync_puts_course_under_its_real_semester(run):
    run()
    root = run.root
    assert (root / "UIT_lms/Semester 5/CST-3115 Course 31/Lecture/Lecture 0.pdf").exists()
    assert (root / "UIT_lms/Semester 5/CST-3201 Course 32/Lecture/Lecture 2.pdf").exists()
    assert (root / "Archive/Semester 1/CST-1101 Course 11/Lecture/Lecture 0.pdf").exists()
    assert (root / "Archive/Semester 4/CST-2402 Course 18/Lecture/Lecture 1.pdf").exists()
    db = open_db(root)
    try:
        terms = load_terms(db)
        assert len(terms) == 10 and terms["lms:CST-3115"][1:] == (5, "time")
        assert db.execute("SELECT course FROM assignments WHERE cmid=310").fetchone()[0] == \
            "UIT_lms/Semester 5/CST-3115 Course 31"
        cat = db.execute("SELECT category, rel_path FROM files WHERE key LIKE 'mod:3100:%'").fetchone()
        assert cat[0] == "Lectures"                      # stored category name unchanged
        assert db.execute("SELECT COUNT(*) FROM courses").fetchone()[0] == 10
    finally:
        db.close()
    for site in run.sites.values():                      # every course read once
        calls = site.contents_calls()
        assert sorted(calls) == sorted(set(calls)) and set(calls) == set(site.courses)


def test_current_semester_setting_numbers_first_batch(run):
    run.cfg["current_semester"] = 6
    run()
    assert (run.root / "UIT_lms/Semester 6/CST-3115 Course 31/Lecture/Lecture 0.pdf").exists()
    assert (run.root / "Archive/Semester 2/CST-1101 Course 11/Lecture/Lecture 0.pdf").exists()


def test_new_course_later_joins_its_term_and_old_ones_stay(run):
    run()
    lms = run.sites["lms"]
    lms.courses[33] = ("CST-3301", T0 + 20 * DAY)        # added to the LMS this term
    lms.courses[31] = ("CST-3115", T0 + 300 * DAY)       # teacher re-used the page much later
    run()
    db = open_db(run.root)
    try:
        terms = load_terms(db)
    finally:
        db.close()
    assert terms["lms:CST-3301"][1] == 5
    assert terms["lms:CST-3115"][1] == 5                 # kept: never renumbered
    assert (run.root / "UIT_lms/Semester 5/CST-3301 Course 33/Lecture/Lecture 0.pdf").exists()


def test_semester_filter_uses_worked_out_semesters(run):
    run.cfg["semesters"] = [5]
    run()
    assert (run.root / "UIT_lms/Semester 5/CST-3115 Course 31").exists()
    assert not (run.root / "Archive").exists()           # Semesters 1-4 not synced
    assert run.cfg["semesters_seen"] == {"lms": [5], "archive": [1, 2, 3, 4]}
    assert set(run.sites["archive"].contents_calls()) == set(run.sites["archive"].courses)


def test_course_that_cannot_be_read_is_tried_again(run):
    run.sites["lms"].broken.add(32)
    run()
    db = open_db(run.root)
    try:
        assert "lms:CST-3201" not in load_terms(db)
        assert "lms:CST-3115" in load_terms(db)
    finally:
        db.close()
    run.sites["lms"].broken.clear()
    run()
    db = open_db(run.root)
    try:
        assert load_terms(db)["lms:CST-3201"][1] == 5
    finally:
        db.close()


def test_semesters_logged(run):
    logs = run()
    assert any(m.strip() == "Semester 5: CST-3115, CST-3201" for m in logs)


def _lms_only(run, monkeypatch, **site):
    lms = FakeSite("lms", LMS, **site)
    monkeypatch.setattr(syncmod, "connect", lambda s, log: (lms, {"userid": 7}))
    Syncer(run.cfg, log=lambda m: None).run(sites=["lms"])
    return lms


def test_year_term_tag_places_a_new_lms_student(run, monkeypatch):
    _lms_only(run, monkeypatch, prefix="2026-2027-T1-Y3-KE-")
    assert (run.root / "UIT_lms/Semester 5/CST-3115 Course 31/Lecture/Lecture 0.pdf").exists()


def test_account_start_places_a_new_lms_student(run, monkeypatch):
    lms = _lms_only(run, monkeypatch, firstaccess=ts(2024, 10, 28))
    assert (run.root / "UIT_lms/Semester 5/CST-3115 Course 31/Lecture/Lecture 0.pdf").exists()
    assert ("core_user_get_users_by_field", None) in lms.calls
    db = open_db(run.root)
    try:
        assert [tuple(r) for r in db.execute("SELECT site, firstaccess FROM accounts")] == \
            [("lms", ts(2024, 10, 28))]
    finally:
        db.close()


def test_without_any_clue_a_new_lms_student_starts_at_semester_1(run, monkeypatch):
    _lms_only(run, monkeypatch)
    assert (run.root / "UIT_lms/Semester 1/CST-3115 Course 31/Lecture/Lecture 0.pdf").exists()


def test_course_folders_carry_the_course_name(run):
    run()
    assert (run.root / "UIT_lms/Semester 5/CST-3115 Course 31/Lecture/Lecture 0.pdf").exists()
    assert (run.root / "Archive/Semester 1/CST-1101 Course 11/Lecture/Lecture 0.pdf").exists()
    db = open_db(run.root)
    try:
        assert db.execute("SELECT course FROM assignments WHERE cmid=310").fetchone()[0] == \
            "UIT_lms/Semester 5/CST-3115 Course 31"
    finally:
        db.close()


def test_course_folder_name_is_kept_when_the_teacher_renames_the_course(run):
    run()
    real = run.sites["lms"].call

    def renamed(fn, **kw):
        out = real(fn, **kw)
        if fn == "core_enrol_get_users_courses":
            for c in out:
                c["fullname"] = c["fullname"].replace("Course", "Renamed")
        return out
    run.sites["lms"].call = renamed
    run()
    assert not (run.root / "UIT_lms/Semester 5/CST-3115 Renamed 31").exists()


def test_code_only_folders_get_the_course_name(run, monkeypatch):
    """Folders an earlier version named with the code alone are renamed on the next sync."""
    real = syncmod.course_title
    code_only = lambda db, ck, *texts, **kw: semesters.course_name(ck)      # noqa: E731
    monkeypatch.setattr(syncmod, "course_title", code_only)
    monkeypatch.setattr(reorg, "course_title", code_only)
    run()
    old = run.root / "UIT_lms/Semester 5/CST-3115"
    assert (old / "Lecture/Lecture 0.pdf").exists()
    stray = run.root / "Semester 4/CST-2402 Networking/Lecture/old.pdf"   # not reorganized yet
    stray.parent.mkdir(parents=True)
    stray.write_bytes(b"x")
    db = open_db(run.root)
    db.execute("INSERT INTO files(site, key, course, category, week, filename, rel_path, status) "
               "VALUES('archive', 'old', 'Semester 4/CST-2402 Networking', 'Lectures', "
               "'00 General', 'old.pdf', 'Semester 4/CST-2402 Networking/Lecture/old.pdf', 'new')")
    db.commit()
    db.close()

    monkeypatch.setattr(syncmod, "course_title", real)
    monkeypatch.setattr(reorg, "course_title", real)
    logs = run()
    new = run.root / "UIT_lms/Semester 5/CST-3115 Course 31"
    assert [p.name for p in sorted((new / "Lecture").iterdir())] == \
        ["Lecture 0.pdf", "Lecture 1.pdf", "Lecture 2.pdf"]
    assert not old.exists()
    assert stray.exists()                                # old-layout files are never moved here
    assert any("0 new" in m for m in logs)               # renamed, not downloaded again
    db = open_db(run.root)
    try:
        assert db.execute("SELECT course FROM assignments WHERE cmid=310").fetchone()[0] == \
            "UIT_lms/Semester 5/CST-3115 Course 31"
        rels = [r[0] for r in db.execute("SELECT rel_path FROM files WHERE site='lms'")]
        assert rels and all(" Course " in r for r in rels)
    finally:
        db.close()
