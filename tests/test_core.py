import time

from uitlms.db import open_db
from uitlms.index_page import write_index
from uitlms.moodle import clean_url
from uitlms.notifications import notification_texts
from uitlms.paths import LAUNCHER, resource_dir
from uitlms.pending import list_waiting, set_decisions

NOW = 1765500000


def test_clean_url_strips_token():
    url = "https://lms.uit.edu.mm/pluginfile.php/1/a.pdf?token=SECRET&forcedownload=1"
    assert clean_url(url) == "https://lms.uit.edu.mm/pluginfile.php/1/a.pdf?forcedownload=1"


def test_notification_texts_groups_tutorials():
    news = [("Tutorials", "CST-4105 Java", "t1.pdf", "new"),
            ("Tutorials", "CST-4105 Java", "t2.pdf", "updated"),
            ("Tutorials", "CS-1024 X", "t3.pdf", "new"),
            ("Lectures", "CST-4105 Java", "a.pdf", "new")]
    toasts = notification_texts(news, [], 0)
    assert toasts[0] == ("New tutorials on UIT LMS (3)", "CST-4105 Java: t1.pdf",
                         "CST-4105 Java: t2.pdf (updated)  +1 more")
    assert "1 lecture" in toasts[1][1]


def test_notification_names_the_course():
    news = [("Lectures", "UIT_lms/Semester 5/CST-3115 Linear Algebra", "a.pdf", "new")]
    assert notification_texts(news, [], 0)[0][2] == "CST-3115 Linear Algebra: a.pdf"
    long = "UIT_lms/Semester 5/CST-3115 " + "Very Long Course Name " * 4
    assert len(notification_texts([("Lectures", long, "a.pdf", "new")], [], 0)[0][2]) < 60


def _seed(root):
    db = open_db(root)
    db.execute("INSERT INTO files VALUES('lms','k1','CST-4105 Java','Lectures','Week 01','Intro',"
               "'a.pdf','CST-4105 Java/Lectures/Week 01/a.pdf',1234,'h1',?,?,'done',NULL,?,?,"
               "'https://lms.uit.edu.mm/x')", (NOW,) * 4)
    db.execute("INSERT INTO files VALUES('lms','k2','CST-4105 Java','Reference Books','Week 01',"
               "'Books','b.pdf','',99999999,NULL,?,?,'pending',NULL,?,?,'https://lms.uit.edu.mm/y')",
               (NOW,) * 4)
    db.execute("INSERT INTO asks VALUES('lms','k2','reference book',NULL,NULL)")
    db.commit()
    return db


def test_write_index_lists_files(tmp_path, monkeypatch):
    db = _seed(tmp_path)
    monkeypatch.setattr(time, "time", lambda: NOW + 3600)
    page = write_index(tmp_path, db).read_text(encoding="utf-8")
    db.close()
    assert "a.pdf" in page and "CST-4105 Java" in page


def test_pending_decisions_round_trip(tmp_path):
    _seed(tmp_path).close()
    waiting = list_waiting(tmp_path)
    assert [w["key"] for w in waiting] == ["k2"]
    assert set_decisions(tmp_path, [("lms", "k2", "yes")]) == 1
    assert list_waiting(tmp_path)[0]["decision"] == "yes"


def test_bundled_assets_and_launcher_exist():
    assert (resource_dir() / "app_icon.png").is_file()
    assert LAUNCHER.is_file()
