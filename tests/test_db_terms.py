import sqlite3
from datetime import datetime

from uitlms.db import account_start, assign_terms_from_db, load_terms, open_db, save_account, save_term
from uitlms.semesters import DAY


def ts(y, m, d=15):
    return int(datetime(y, m, d, 12).timestamp())


T0 = ts(2025, 1, 10)                     # Semester 1: Nov 2024 - Mar 2025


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
        _file(db, "archive", arch, f"a{i}", T0 + i * DAY)
        _file(db, "lms", "CST-3115 - CST-3115 Software Engineering", f"b{i}", ts(2025, 7, 1 + i))
    db.execute("INSERT INTO links(site, cmid, course) VALUES('lms', 1, 'Semester 3/CST-3301 Old')")
    db.commit()
    keys, terms = assign_terms_from_db(db, now=ts(2025, 8, 1))
    assert keys[("archive", arch)] == "archive:CST-2402"
    assert keys[("lms", "CST-3115 - CST-3115 Software Engineering")] == "lms:CST-3115"
    assert terms["archive:CST-2402"][1:] == (1, "time")
    assert terms["lms:CST-3115"][1:] == (2, "time")    # the June term after
    assert terms["lms:CST-3301"][1] == 2               # only a link, no dates: the term we're in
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


def test_year_term_tag_in_a_course_name(tmp_path):
    db = open_db(tmp_path / "UIT-LMS")
    db.execute("INSERT INTO courses(site, id, folder, shortname, fullname) VALUES"
               "('lms', 7, 'x', '2026-2027-T1-Y3-KE-CS-3115', 'CS-3115 Analysis of Algorithms')")
    _file(db, "lms", "x", "k", ts(2026, 12, 1))
    db.commit()
    _, terms = assign_terms_from_db(db, now=ts(2026, 12, 14))
    assert terms["lms:CS-3115"][1] == 5


def test_account_start_from_the_database(tmp_path):
    db = open_db(tmp_path / "UIT-LMS")
    assert account_start(db) is None
    save_account(db, "lms", ts(2025, 11, 20))
    save_account(db, "archive", ts(2024, 10, 28))
    save_account(db, "x", 0)                           # Moodle's "never": ignored
    assert account_start(db) == ts(2024, 10, 28)
    _file(db, "lms", "CST-3115 - CST-3115 SE", "k", ts(2026, 12, 1))
    db.commit()
    _, terms = assign_terms_from_db(db, now=ts(2026, 12, 14))
    assert terms["lms:CST-3115"][1] == 5               # Nov 2024 was Semester 1
