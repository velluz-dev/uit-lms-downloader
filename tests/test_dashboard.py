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
