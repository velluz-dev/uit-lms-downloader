from uitlms.db import open_db
from uitlms.gui.dashboard import dashboard_data


def test_semester_dropdown_reads_layout3_folders(tmp_path):
    root = tmp_path / "UIT-LMS"
    db = open_db(root)
    for key, course in (("a", "UIT_lms/Semester 5/CST-3115"), ("b", "Archive/Semester 4/CST-2402"),
                        ("c", "Archive/Other/English")):
        db.execute("INSERT INTO files(site, key, course, category, filename, status, time_created) "
                   "VALUES('lms', ?, ?, 'Lectures', ?, 'new', 1)", (key, course, key))
    db.commit()
    db.close()
    assert dashboard_data(root)["semesters"] == {5, 4, "other"}     # not 3 and 2 from the codes
    assert [r["key"] for r in dashboard_data(root, 5)["recent"]] == ["a"]
    assert [r["key"] for r in dashboard_data(root, "other")["recent"]] == ["c"]


def test_dashboard_tells_last_good_from_last_problem(tmp_path, monkeypatch):
    import uitlms.runs as runs
    archive = ["archive", "offline", "Can't reach lms-archive.uit.edu.mm."]
    assert dashboard_data(tmp_path)["problem"] is None        # nothing on disk yet
    db = open_db(tmp_path)
    monkeypatch.setattr(runs, "clock", lambda: 1000)
    runs.record_run(db, 990, {"new": 3}, problems=[archive])
    d = dashboard_data(tmp_path)
    assert d["last"] == (1000, {"new": 3}) and d["missed"] == [archive]
    assert d["problem"] is None and d["stamp"] == (1, 1000)
    monkeypatch.setattr(runs, "clock", lambda: 2000)
    runs.record_run(db, 1990, {}, problems=[["lms", "login", "log in again"]], ok=False)
    d = dashboard_data(tmp_path)
    assert d["last"] == (1000, {"new": 3})
    assert d["problem"] == {"site": "lms", "kind": "login", "text": "log in again"}
    assert d["stamp"] == (2, 2000)
    db.close()
