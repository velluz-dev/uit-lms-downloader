import json

import pytest

import uitlms.runs as runs
from uitlms.db import open_db
from uitlms.index_page import write_index
from uitlms.runs import all_runs, last_good, last_run, record_run

NOTHING = {"new": 0, "updated": 0, "duplicate": 0, "unchanged": 0, "waiting": 0, "skipped": 0,
           "failed": 0}
OFFLINE = ["lms", "offline", "Can't reach lms.uit.edu.mm."]


@pytest.fixture
def db(tmp_path, monkeypatch):
    t = iter(range(1000, 9000, 100))
    monkeypatch.setattr(runs, "clock", lambda: next(t))       # 100 s between runs
    db = open_db(tmp_path)
    yield db
    db.close()


def _old_row(db, finished, **counts):
    """As written by 1.0.8 and earlier, which stored a failed check as '0 new'."""
    db.execute("INSERT INTO runs(started, finished, summary) VALUES(?,?,?)",
               (finished - 5, finished, json.dumps({"counts": {**NOTHING, **counts}, "changes": []})))


def test_nothing_yet(db):
    assert last_run(db) is None and last_good(db) is None and all_runs(db) == []


def test_old_rows_that_read_nothing_are_ignored(db):
    _old_row(db, 100, new=2, unchanged=900)
    _old_row(db, 200)                                         # the LMS couldn't be reached
    assert last_run(db).finished == 100 and last_run(db).ok
    assert last_good(db).counts["new"] == 2


def test_failures_in_a_row_share_one_row(db):
    record_run(db, 990, {**NOTHING, "unchanged": 900})
    record_run(db, 1090, NOTHING, problems=[OFFLINE], ok=False)
    record_run(db, 1190, {}, problems=[OFFLINE], ok=False)
    assert db.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 2
    assert (last_run(db).finished, last_run(db).why) == (1200, "offline")
    record_run(db, 1290, {**NOTHING, "unchanged": 900})
    assert db.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 3
    assert last_run(db).ok and last_run(db).why is None


def test_a_failure_that_saved_files_keeps_its_row(db):
    lost = {**NOTHING, "new": 4}
    record_run(db, 990, lost, [("new", "a.pdf", "")], [OFFLINE], ok=False)
    record_run(db, 1090, NOTHING, problems=[OFFLINE], ok=False)
    assert [(r.counts["new"], len(r.changes)) for r in all_runs(db)] == [(0, 0), (4, 1)]


def test_last_good_skips_failures(db):
    archive = ["archive", "offline", "Can't reach lms-archive.uit.edu.mm."]
    record_run(db, 990, {**NOTHING, "new": 1}, problems=[archive])
    record_run(db, 1090, {**NOTHING, "new": 7}, problems=[OFFLINE], ok=False)
    assert last_good(db).counts["new"] == 1 and last_good(db).problems == [archive]
    assert last_good(db).why is None                          # the main site was read
    assert [r.finished for r in all_runs(db, since=1050)] == [1100]


def test_index_shows_the_last_good_check(db, tmp_path):
    record_run(db, 990, {**NOTHING, "new": 3, "unchanged": 5}, [("new", "a.pdf", "")])
    record_run(db, 1090, NOTHING, problems=[OFFLINE], ok=False)
    page = write_index(tmp_path, db).read_text(encoding="utf-8")
    assert ": 3 new, 0 updated" in page and "a.pdf" in page
