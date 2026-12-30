"""What a sync records and says when the LMS can't be read, or only partly."""

import json
import threading
import time
from types import SimpleNamespace

import pytest

import uitlms.moodle as moodle
import uitlms.sync as syncmod
from fake_lms import FakeLms
from uitlms.config import DEFAULT_CONFIG
from uitlms.db import load_terms, open_db
from uitlms.lock import SyncBusy, sync_lock
from uitlms.runs import last_good, last_run
from uitlms.sync import Syncer


@pytest.fixture
def world(lms, tmp_path, monkeypatch):
    """A student logged in to both (fake) sites, four PDFs on each."""
    archive = FakeLms({11: "CST-1101 Programming", 12: "CST-1201 Calculus"})
    monkeypatch.setenv("UITLMS_URL_ARCHIVE", archive.url)
    monkeypatch.setenv("UITLMS_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(moodle, "load_login", lambda s: {"token": "T"})
    monkeypatch.setattr(moodle, "load_password", lambda s: None)
    monkeypatch.setattr(syncmod, "save_config", lambda c: None)
    w = SimpleNamespace(lms=lms, archive=archive, root=tmp_path / "UIT-LMS", logs=[], toasts=[])
    monkeypatch.setattr(syncmod, "notify_summary", lambda sy: w.toasts.append(len(sy.news)))
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    cfg.update(root=str(w.root), layout=3)

    def sync(stop=None, **kw):
        w.logs.clear()
        w.toasts.clear()
        sy = Syncer(cfg, log=w.logs.append, stop_flag=stop)
        sy.run(**kw)
        return sy

    def ask(fn):
        db = open_db(w.root)
        try:
            return fn(db)
        finally:
            db.close()
    w.sync, w.ask = sync, ask
    w.files = lambda: {p.name for p in w.root.rglob("*.pdf")}
    yield w
    archive.close()


def test_good_check(world):
    sy = world.sync()
    assert sy.ok and sy.problems == []
    assert len(world.files()) == 8
    assert world.ask(last_good).counts["new"] == 8
    assert any(line.startswith("Done: 8 new") for line in world.logs)


def test_unreachable_is_not_zero_new(world):
    world.sync()
    before = (world.root / "index.html").read_bytes()
    world.lms.mode = world.archive.mode = "drop"
    sy = world.sync(on_wait=lambda: None)              # Sync now: it asks both sites
    assert not sy.ok and [p[:2] for p in sy.problems] == [["lms", "offline"], ["archive", "offline"]]
    assert world.logs[-1] == ("Couldn't check for new files. UIT LMS: Can't reach 127.0.0.1. "
                              "Check your internet connection or try later.")
    assert not [line for line in world.logs if "0 new" in line or "0 file" in line]
    assert (world.root / "index.html").read_bytes() == before
    assert world.ask(last_run).why == "offline" and world.ask(last_good).counts["new"] == 8


def test_expired_login(world):
    world.lms.expired = True
    sy = world.sync()
    assert not sy.ok and sy.problems[0][:2] == ["lms", "login"]
    assert world.ask(last_run).why == "login"
    assert len(world.files()) == 4                            # the other site is still synced
    world.archive.expired = True
    world.sync()
    assert world.logs[-1] == "Couldn't check for new files. UIT LMS: please log in again."


def test_archive_down_is_only_noted(world):
    world.archive.mode = "busy"
    sy = world.sync()
    assert sy.ok and [p[:2] for p in sy.problems] == [["archive", "offline"]]
    run = world.ask(last_good)
    assert run.counts["new"] == 4 and run.problems[0][0] == "archive"


def test_retries_leave_the_archive_alone(world):
    """While UIT LMS is away the app tries again and again: not a reason to read all of
    LMS Archive every time. When the student clicks Sync now, they get what there is."""
    world.lms.mode = "maintenance"
    sy = world.sync()
    assert not sy.ok and [p[:2] for p in sy.problems] == [["lms", "offline"]]
    assert world.archive.seen == [] and world.files() == set()
    sy = world.sync(on_wait=lambda: None)
    assert not sy.ok and len(world.files()) == 4
    world.lms.mode = "up"
    assert world.sync().ok and len(world.files()) == 8


def test_connection_lost_halfway(world):
    world.lms.drop_at = "31-Lecture 2.pdf"
    sy = world.sync()
    assert not sy.ok and sy.problems[0][:2] == ["lms", "offline"]
    assert "31-Lecture 1.pdf" in world.files() and "31-Lecture 2.pdf" not in world.files()
    assert sy.counts["failed"] == 0 and sy.counts["new"] == 5   # one here, four from the archive
    assert world.toasts == [5]                                  # what was saved is announced
    assert any(line.startswith("Not finished: 5 new") for line in world.logs)
    assert not list(world.root.rglob("*.part"))
    history = (world.root / ".uitlms" / "sync-log.txt").read_text(encoding="utf-8")
    assert "UIT LMS: Can't reach 127.0.0.1" in history
    world.lms.mode = "up"
    sy = world.sync()
    assert sy.ok and sy.counts["new"] == 3 and len(world.files()) == 8


def test_one_bad_file_or_course_stops_nothing(world):
    world.sync()
    world.lms.lectures.update({31: 4, 32: 4})
    world.lms.bad_files.add("31-Lecture 3.pdf")
    world.lms.broken.add(32)
    sy = world.sync()
    assert sy.ok and sy.problems == []
    assert (sy.counts["new"], sy.counts["failed"]) == (1, 1)
    assert "31-Lecture 4.pdf" in world.files()
    assert any("CST-3201: can't read course" in line for line in world.logs)


def test_lost_while_numbering_semesters_saves_none(world):
    """All courses get their semester together; half of them could number them wrong for good."""
    world.archive.drop_at = "core_course_get_contents"
    sy = world.sync()
    assert not sy.ok and [p[:2] for p in sy.problems] == [["archive", "offline"]]
    assert world.ask(load_terms) == {} and world.files() == set()
    world.archive.mode = "up"
    assert world.sync().ok and len(world.files()) == 8


def test_error_is_recorded_and_raised(world, monkeypatch):
    def full(self, db):
        db.execute("INSERT INTO assignments(site, cmid, name) VALUES('lms', 1, 'half read')")
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(Syncer, "_build_hash_index", full)
    with pytest.raises(OSError):
        world.sync()
    run = world.ask(last_run)
    assert run.why == "error" and "No space left" in run.problems[0][2]
    assert world.ask(lambda db: db.execute("SELECT COUNT(*) FROM assignments").fetchone()[0]) == 0


def test_an_error_without_words_is_named(world, monkeypatch):
    def no_words(*a, **k):
        raise MemoryError()                       # str() of it is empty
    monkeypatch.setattr(syncmod.Syncer, "_plan_terms", no_words)
    with pytest.raises(MemoryError):
        world.sync()
    assert world.ask(last_run).problems == [["lms", "error", "MemoryError"]]


def test_the_error_itself_is_reported_when_it_cant_be_recorded(world, monkeypatch):
    def fail(message):
        def f(*a, **k):
            raise RuntimeError(message)
        return f
    monkeypatch.setattr(Syncer, "_build_hash_index", fail("the disk is full"))
    monkeypatch.setattr(syncmod, "record_run", fail("can't write either"))
    with pytest.raises(RuntimeError, match="the disk is full"):
        world.sync()


def test_second_sync_steps_aside_or_waits(world):
    said = []
    with sync_lock(world.root):
        with pytest.raises(SyncBusy):
            world.sync()
        t = threading.Thread(target=lambda: world.sync(on_wait=lambda: said.append(1)))
        t.start()
        end = time.time() + 10
        while not said and time.time() < end:
            time.sleep(0.02)
        assert said == [1] and world.ask(last_run) is None     # nothing happened meanwhile
    t.join(30)
    assert world.ask(last_good).counts["new"] == 8


def test_stopped_sync_is_complete(world):
    """The student stopped it on purpose, so nothing starts it again behind their back."""
    stop = threading.Event()
    stop.set()
    sy = world.sync(stop=stop)
    assert sy.ok and world.ask(last_run).ok
    assert "Stopped." in world.logs
