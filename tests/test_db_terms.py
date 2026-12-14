import sqlite3

from uitlms.db import assign_terms_from_db, load_terms, open_db, save_term
from uitlms.semesters import DAY

T0 = 1_700_000_000


def test_old_database_gets_startdate_column(tmp_path):
    root = tmp_path / "UIT-LMS"
    (root / ".uitlms").mkdir(parents=True)
    old = sqlite3.connect(root / ".uitlms" / "state.db")
    old.execute("CREATE TABLE courses(site TEXT, id INTEGER, folder TEXT, shortname TEXT, "
                "fullname TEXT, PRIMARY KEY(site, id))")
    old.execute("INSERT INTO courses VALUES('lms', 1, 'f', 'CST-3115', 'CST-3115 SE')")
    old.commit()
    old.close()
    db = open_db(root)
    cols = [r[1] for r in db.execute("PRAGMA table_info(courses)")]
    assert cols[-1] == "startdate"
    assert db.execute("SELECT startdate FROM courses").fetchone()[0] is None
    db.close()
    open_db(root).close()                    # opening again is fine


def _file(db, site, course, key, t):
    db.execute("INSERT INTO files(site, key, course, time_created, time_modified, status) "
               "VALUES(?,?,?,?,?, 'new')", (site, key, course, t, t))


def test_assign_terms_from_db(tmp_path):
    db = open_db(tmp_path / "UIT-LMS")
    arch = "LMS Archive/CST-2402-SEM-II-D - CST-2402 Networking Fundamentals"
    db.execute("INSERT INTO courses(site, id, folder, shortname, fullname, startdate) VALUES"
               "('archive', 4, ?, 'CST-2402-SEM-II-D', 'CST-2402 Networking Fundamentals', NULL)",
               (arch,))
    for i in range(4):
        _file(db, "archive", arch, f"a{i}", T0 - 182 * DAY + i * DAY)
        _file(db, "lms", "CST-3115 - CST-3115 Software Engineering", f"b{i}", T0 + i * DAY)
    db.execute("INSERT INTO links(site, cmid, course) VALUES('lms', 1, 'Semester 3/CST-3301 Old')")
    db.commit()
    keys, terms = assign_terms_from_db(db, now=T0 + 10 * DAY)
    assert keys[("archive", arch)] == "archive:CST-2402"
    assert keys[("lms", "CST-3115 - CST-3115 Software Engineering")] == "lms:CST-3115"
    assert terms["archive:CST-2402"][1:] == (1, "time")
    assert terms["lms:CST-3115"][1:] == (2, "time")
    assert terms["lms:CST-3301"][1] == 2               # only a link, no dates: put next to "now"
    assert load_terms(db) == terms

    # Stable: later uploads don't renumber a course that already has a semester.
    _file(db, "archive", arch, "late", T0 + 400 * DAY)
    db.commit()
    assert assign_terms_from_db(db, now=T0 + 500 * DAY)[1] == terms


def test_manual_semester_kept(tmp_path):
    db = open_db(tmp_path / "UIT-LMS")
    save_term(db, "lms:CST-3115", T0, 4, "you")
    _file(db, "lms", "UIT_lms/Semester 4/CST-3115", "k", T0)
    db.commit()
    keys, terms = assign_terms_from_db(db, now=T0)
    assert keys[("lms", "UIT_lms/Semester 4/CST-3115")] == "lms:CST-3115"
    assert terms == {"lms:CST-3115": (T0, 4, "you")}
