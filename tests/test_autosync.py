"""The daily check: when it's due, how it waits for the LMS, when it stops."""

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

import uitlms.autosync as autosync
import uitlms.cli as cli
import uitlms.runs as runs
from uitlms.autosync import check_due, last_due, run_daily, wait_time
from uitlms.config import DEFAULT_CONFIG
from uitlms.db import open_db
from uitlms.lock import SyncBusy
from uitlms.runs import all_runs, record_run

HOUR = 3600


def at(text) -> int:
    return int(datetime.strptime(text, "%d %b %Y %H:%M:%S").timestamp())


class Laptop:
    """A clock that moves only while the app waits or works, and an LMS that's up or down."""

    def __init__(self, root):
        self.now = at("30 Dec 2026 08:00:05")
        self.root = root
        self.cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        self.cfg.update(root=str(root), auto_sync=True, auto_time="08:00")
        self.up = lambda: True          # does the LMS answer right now?
        self.results = []               # problem kind of each sync, None (or nothing left) = good
        self.on_sleep = lambda: None
        self.logs, self.probes, self.syncs, self.toasts = [], [], [], []

    def sleep(self, seconds):
        self.now += seconds
        self.on_sleep()

    def reachable(self, site):
        self.probes.append(self.now)
        up = self.up()
        self.now += 1 if up else 9      # a site that doesn't answer takes a while to give up on
        return up

    def record(self, kind=None, missed=None):
        db = open_db(self.root)
        try:
            record_run(db, self.now, {"unchanged": 0 if kind else 900}, ok=not kind,
                       problems=[["lms", kind, "why"]] if kind else
                       [["archive", missed, "why"]] if missed else [])
        finally:
            db.close()

    def runs(self):
        db = open_db(self.root)
        try:
            return all_runs(db)
        finally:
            db.close()

    def daily(self) -> int:
        self.logs.clear()
        return run_daily(self.logs.append)


@pytest.fixture
def laptop(tmp_path, monkeypatch):
    w = Laptop(tmp_path / "UIT-LMS")

    class FakeSyncer:
        def __init__(self, cfg, log):
            assert cfg["root"] == str(w.root)

        def run(self):
            w.syncs.append(w.now)
            kind = w.results.pop(0) if w.results else None
            if kind == "busy":
                raise SyncBusy("taken")
            w.now += 5
            if not w.up():
                kind = "offline"        # the connection dropped during the sync
            self.ok, self.problems = not kind, [["lms", kind, "why"]] if kind else []
            w.record(kind)
    monkeypatch.setattr(runs, "clock", lambda: w.now)
    monkeypatch.setattr(autosync, "sleep", w.sleep)
    monkeypatch.setattr(autosync, "reachable", w.reachable)
    monkeypatch.setattr(autosync, "Syncer", FakeSyncer)
    monkeypatch.setattr(autosync, "load_config", lambda: json.loads(json.dumps(w.cfg)))
    monkeypatch.setattr(autosync, "has_login", lambda site: site == "lms")
    monkeypatch.setattr(autosync, "notify", lambda *text: w.toasts.append(text))
    return w


# ------------------------------------------------------------------ when is it due
def test_wait_times():
    assert [wait_time(n) for n in range(12)] == [15] * 12
    assert [wait_time(n) for n in (12, 13, 14, 15, 16, 999)] == [60, 120, 300, 600, 600, 600]


@pytest.mark.parametrize("hhmm, now, due", [
    ("08:00", "30 Dec 2026 08:00:05", "30 Dec 2026 08:00:00"),
    ("08:00", "30 Dec 2026 07:59:59", "29 Dec 2026 08:00:00"),
    ("20:00", "01 Jan 2027 00:10:00", "31 Dec 2026 20:00:00"),
    ("25:99", "30 Dec 2026 21:00:00", "30 Dec 2026 20:00:00"),     # nonsense: the default time
    (None, "30 Dec 2026 21:00:00", "30 Dec 2026 20:00:00"),
])
def test_last_due(hhmm, now, due):
    assert last_due(hhmm, at(now)) == at(due)


def test_check_due_when_the_app_opens(laptop):
    w = laptop

    def due(**kw):
        return check_due(w.root, w.cfg, **kw)
    assert not due()                                          # never synced: the student starts
    w.record("offline")
    assert not due()                                          # still no first sync
    w.record()
    w.now += 10 * 60
    assert not due()                                          # checked 10 minutes ago
    w.now += HOUR
    assert due()
    w.record("offline")
    assert due()                                              # couldn't be read: look again
    w.cfg["sync_on_open"] = False
    assert not due() and not due(just_logged_in=True)
    w.record("login")
    assert not due() and due(just_logged_in=True)             # logging in fixes it
    w.record(missed="login")
    assert not due() and due(just_logged_in=True)             # LMS Archive alone wanted it
    w.cfg["sync_on_open"] = True
    w.record()
    w.now -= 5 * HOUR                                         # the clock was wrong before
    assert due()


# ------------------------------------------------------------------ waiting for the LMS
def test_waits_until_it_answers(laptop):
    w, start = laptop, laptop.now
    w.up = lambda: w.now >= start + 61
    assert w.daily() == 0
    assert len(w.syncs) == 1 and w.syncs[0] - start < 61 + 25
    assert [r.why for r in w.runs()] == [None, "offline"]     # the failure is remembered once
    assert len([line for line in w.logs if "Couldn't reach UIT LMS" in line]) == 1
    assert w.toasts == []                                     # no nagging about the internet


@pytest.mark.parametrize("change", [lambda exe: exe.write_bytes(b"version 2"), lambda exe: exe.unlink()])
def test_ends_when_its_exe_was_updated_or_moved(laptop, monkeypatch, tmp_path, change):
    """It would load the rest of its code from the wrong file. The new version takes over."""
    w, start, exe = laptop, laptop.now, tmp_path / "app.exe"
    exe.write_bytes(b"1")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))

    def up():
        if exe.exists() and exe.read_bytes() == b"1" and w.now >= start + 40:
            change(exe)
        return w.now >= start + 50
    w.up = up
    assert w.daily() == 0
    assert w.syncs == [] and w.now < start + 120
    assert "updated or moved" in w.logs[-1]


@pytest.mark.parametrize("started, online", [                 # seconds after waking up
    (12, [(17, 36), (47, 163)]),                              # 25 Dec 2026
    (9, [(17, 36), (62, 127)]),                               # 26 Dec
    (10, [(17, 39), (55, 93)]),                               # 29 Dec
    (5, [(61, 83), (140, 185)]),                              # 30 Dec
])
def test_replays_the_failed_mornings(laptop, started, online):
    w, woke = laptop, laptop.now - started
    w.up = lambda: any(a <= w.now - woke < b for a, b in online)
    assert w.daily() == 0
    assert w.runs()[0].ok and w.now - woke < 190


def test_tries_again_after_losing_the_connection(laptop):
    laptop.results = ["offline", "offline", None]
    assert laptop.daily() == 0
    assert len(laptop.syncs) == 3 and laptop.runs()[0].ok


def test_waking_up_tries_at_once(laptop):
    w, woke = laptop, []
    w.up = lambda: bool(woke) and w.now >= woke[0] + 40       # the Wi-Fi needs a moment

    def sleep_once():
        if len(w.probes) == 20 and not woke:                  # in a 10-minute wait: lid closed
            w.now += 9 * HOUR
            woke.append(w.now)
    w.on_sleep = sleep_once
    assert w.daily() == 0
    assert w.syncs[0] - woke[0] < 40 + 25                     # short waits again, not 10 minutes


def test_turned_off_while_waiting(laptop):
    w = laptop
    w.up = lambda: False
    w.on_sleep = lambda: w.cfg.update(auto_sync=len(w.probes) < 5)
    assert w.daily() == 0
    assert w.syncs == [] and len(w.probes) == 5


def test_gives_up_after_22_hours_awake(laptop):
    w, start, slept = laptop, laptop.now, []

    def sleep_once():
        if len(w.probes) == 30 and not slept:
            w.now += 40 * HOUR
            slept.append(1)
    w.up, w.on_sleep = lambda: False, sleep_once
    assert w.daily() == 1
    assert 22 * HOUR <= w.now - start - 40 * HOUR <= 23 * HOUR
    assert len(w.probes) < 180 and len(w.runs()) == 1


# ------------------------------------------------------------------ once a day is enough
def test_nothing_to_do_leaves_no_trace(laptop):
    w = laptop
    w.record()                                                # e.g. the student opened the app
    w.now += 4 * HOUR
    assert w.daily() == 0
    assert w.logs == w.probes == w.syncs == []
    w.now += 20 * HOUR                                        # the next morning
    assert w.daily() == 0 and len(w.syncs) == 1


def test_a_check_before_the_set_time_doesnt_count(laptop):
    laptop.now -= HOUR
    laptop.record()
    laptop.now += HOUR
    assert laptop.daily() == 0 and len(laptop.syncs) == 1


def test_expired_login_tells_once_a_day(laptop):
    w = laptop
    w.results = ["login", "login"]
    assert w.daily() == 1
    assert len(w.toasts) == 1 and "UIT LMS" in w.toasts[0][0] and "log in" in w.toasts[0][0]
    w.now += 4 * HOUR                                         # the task repeats every 4 hours
    assert w.daily() == 0 and len(w.toasts) == 1
    w.now += 20 * HOUR
    w.cfg["notify"] = False
    assert w.daily() == 1 and len(w.syncs) == 2 and len(w.toasts) == 1


def test_by_hand_always_checks(laptop):
    w = laptop
    w.cfg["auto_sync"] = False
    w.record()
    assert w.daily() == 0 and len(w.syncs) == 1


def test_another_check_running(laptop):
    w = laptop
    w.results = ["busy"]
    w.on_sleep = lambda: w.record() if not w.runs() else None     # the window's sync finishes
    assert w.daily() == 0
    assert len(w.syncs) == 1 and len(w.runs()) == 1               # seen as done, not repeated


def test_not_logged_in(laptop, monkeypatch):
    monkeypatch.setattr(autosync, "has_login", lambda site: False)
    assert laptop.daily() == 1
    assert laptop.logs == ["Not logged in to any site yet."] and laptop.probes == []


# ------------------------------------------------------------------ the command line
def test_auto_writes_its_log_only_when_something_happens(tmp_path, monkeypatch):
    monkeypatch.setenv("UITLMS_HOME", str(tmp_path / "home"))
    log = tmp_path / "home" / "auto-sync.log"
    monkeypatch.setattr(cli, "run_daily", lambda log: 0)
    assert cli.main(["--auto"]) == 0 and not log.exists()

    def busy_day(log):
        log("one")
        log("two")
        raise OSError("disk full")
    monkeypatch.setattr(cli, "run_daily", busy_day)
    assert cli.main(["--auto"]) == 1
    lines = log.read_text(encoding="utf-8").split("\n")
    assert lines[1].startswith("--- ") and lines[2:] == ["one", "two", "Error: disk full", ""]


def test_sync_says_if_it_failed(monkeypatch, capsys):
    class FakeSyncer:
        ok = False

        def __init__(self, cfg, log):
            self.log = log

        def run(self, on_wait):
            on_wait()
    monkeypatch.setattr(cli, "Syncer", FakeSyncer)
    assert cli.main(["--sync"]) == 1
    assert "Waiting" in capsys.readouterr().out
    monkeypatch.setattr(FakeSyncer, "ok", True)
    assert cli.main(["--sync"]) == 0


def test_auto_never_loads_tkinter():
    src = str(Path(autosync.__file__).resolve().parents[1])
    code = f"import sys; sys.path.insert(0, {src!r}); import uitlms.cli; print('tkinter' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == "False", out.stderr
