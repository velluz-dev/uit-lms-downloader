"""What the student sees when the LMS can't be used, and the checks the window does by itself."""

import time

import pytest

import uitlms.gui.app as appmod
import uitlms.gui.pages.queue as queuemod
import uitlms.moodle as moodle
import uitlms.scheduler as scheduler
import uitlms.sync as syncmod
from helpers import ask_for, one_file, pump_until, record, terms_world
from uitlms.db import load_terms, open_db
from uitlms.gui.dashboard import friendly_date
from uitlms.gui.widgets import measure
from uitlms.lock import sync_lock
from uitlms.pending import list_waiting
from uitlms.scheduler import task_mark

NOW, DAY = int(time.time()), 86400


def dash(kind=None, text="Couldn't reach UIT LMS.", site="lms", last=True, missed=(), **counts):
    """What dashboard_data returns; kind: why the newest check failed, or None."""
    return {"week": {}, "recent": [], "deadlines": [], "waiting": 0, "semesters": set(),
            "last": (NOW - 60, {"new": 0, "updated": 0, **counts}) if last else None,
            "missed": list(missed), "stamp": (1, NOW),
            "problem": {"site": site, "kind": kind, "text": text} if kind else None}


def bar(app):
    """The yellow bar's text and the text of its link, or None when it isn't shown."""
    home = app.pages["home"]
    if home.problem_banner.winfo_manager() != "pack":
        return None
    return home.problem_var.get(), home.problem_banner.link.label.cget("text")


# ---------------------------------------------------------------- Home says what happened
def test_offline_bar(app, monkeypatch):
    synced = []
    monkeypatch.setattr(app, "sync_now", lambda: synced.append(1))
    app.apply_dashboard(dash("offline"))
    last = f"Couldn't reach UIT LMS. Last good check: {friendly_date(NOW - 60)}."
    assert bar(app) == (last + " The app keeps trying by itself.", "Try again  →")
    app.pages["home"].problem_banner.link.command()
    assert synced == [1]

    app.cfg["sync_on_open"] = False                  # then nothing tries by itself
    app.apply_dashboard(dash("offline"))
    assert bar(app) == (last, "Try again  →")

    app.cfg["sync_on_open"] = True                   # and never before the first good check
    app.apply_dashboard(dash("offline", last=False))
    assert bar(app) == ("Couldn't reach UIT LMS.", "Try again  →")


def test_login_bar_opens_login(app, monkeypatch):
    opened = []
    monkeypatch.setattr(app, "open_login", opened.append)
    monkeypatch.setattr(app, "sync_now", lambda: pytest.fail("it can't sync without a login"))
    app.apply_dashboard(dash("login", "please log in again.", site="archive"))
    assert bar(app) == ("LMS Archive needs you to log in again. New files aren't downloading "
                        "until you do.", "Log in  →")
    app.pages["home"].problem_banner.link.command()
    assert opened == ["archive"]


def test_error_bar_is_short(app):
    app.apply_dashboard(dash("error", "database is locked"))
    assert bar(app) == ("The last check stopped with an error: database is locked", "Try again  →")
    app.apply_dashboard(dash("error", "Expecting value:\n  line 1 " + "x" * 300))
    text = bar(app)[0]
    assert text.startswith("The last check stopped with an error: Expecting value: line 1 xxx")
    assert text.endswith("x…") and len(text) < 130 and "\n" not in text


def test_bar_goes_away(app):
    app.apply_dashboard(dash("offline"))
    assert bar(app)
    app.apply_dashboard(dash())
    assert bar(app) is None


def test_bar_comes_first(app):
    home = app.pages["home"]
    home.show_update_banner("9.9.9")
    app.apply_dashboard(dict(dash("offline"), waiting=3))
    for later in (lambda: None, lambda: home.show_layout_banner(5)):
        later()
        order = home.scroll.body.pack_slaves()
        assert order.index(home.problem_banner) == order.index(home._sync_card) + 1
        assert home.banner in order and home.update_banner in order


def test_bar_survives_a_theme_switch(app):
    app.apply_dashboard(dash("offline"))
    app.set_theme("dark")
    assert bar(app)


def test_last_sync_mentions_failed_files_and_archive(app):
    last = app.pages["home"].last
    app.apply_dashboard(dash(new=3))
    assert last.get() == f"Last sync {friendly_date(NOW - 60)}  ·  3 new, 0 updated"
    app.cfg.update(auto_sync=True, auto_time="08:00")
    for kind, says in (("offline", "LMS Archive didn't answer"),
                       ("login", "LMS Archive needs you to log in"),
                       ("error", "LMS Archive had a problem")):
        app.apply_dashboard(dash(missed=[["archive", kind, "why"]], new=3, failed=2))
        assert last.get() == (f"Last sync {friendly_date(NOW - 60)}  ·  3 new, 0 updated, 2 failed"
                              f"  ·  {says}  ·  auto-sync daily at 08:00")


@pytest.mark.parametrize("app", [96.0, 192.0], indirect=True)
def test_bar_fits_the_smallest_window(app):
    th, home, win = app.theme, app.pages["home"], app.win
    app.select_tab("home")
    win.deiconify()
    win.geometry(f"{th.px(1000)}x{th.px(620)}")
    try:
        for d in (dash("offline"), dash("login", site="archive"), dash("error", "Wide words " * 30)):
            app.apply_dashboard(d)
            for _ in range(3):
                win.update()
            b = home.problem_banner
            assert b.winfo_ismapped() and b.winfo_width() <= th.px(1000)
            shown, full = b.label.cget("text"), home.problem_var.get()
            assert shown == full or (d["problem"]["kind"] == "error" and shown.endswith("…"))
            assert measure(b.label, th.font("body_sb"), shown) <= b.label.winfo_width()
            assert b.link.winfo_width() >= b.link.winfo_reqwidth()
            assert (b.link.winfo_rootx() + b.link.winfo_width() <= b.winfo_rootx() + b.winfo_width())
            assert b.label.winfo_rootx() + b.label.winfo_width() <= b.link.winfo_rootx()
    finally:
        win.withdraw()


# ---------------------------------------------------------------- the window checks by itself
@pytest.fixture
def student(app, lms, monkeypatch):
    """A student logged in to UIT LMS (a fake one with four PDFs), last synced two days ago."""
    for mod in (appmod, syncmod):
        monkeypatch.setattr(mod, "has_login", lambda s: s == "lms")
    monkeypatch.setattr(moodle, "load_login", lambda s: {"token": "T"} if s == "lms" else None)
    monkeypatch.setattr(moodle, "load_password", lambda s: None)
    monkeypatch.setattr(syncmod, "notify_summary", lambda sy: None)
    monkeypatch.setattr(syncmod, "save_config", lambda c: None)
    monkeypatch.setattr(appmod, "reachable", moodle.reachable)
    monkeypatch.setattr(appmod, "wait_time", lambda tries: 0.05)
    app.cfg["layout"] = 3
    record(app, ago=2 * DAY, new=1)
    return app


def pdfs(app):
    return len(list(app.root_dir().rglob("*.pdf")))


def idle(app):
    """The window has finished what it was doing, and shows it."""
    return not app.state["busy"] and app.q.empty()


def waiting(app):
    return any("Waiting for the background check" in line for line in app.log_lines)


def test_opening_checks_when_due(student, lms):
    student.start()
    assert pump_until(student, lambda: pdfs(student) == 4 and idle(student))
    assert pump_until(student, lambda: student.last_dash["last"][1]["new"] == 4)
    assert len(student.state["courses"]) == 2
    assert "Checking for new files…" in student.log_lines    # says why it's busy
    lms.seen.clear()
    student.in_thread(student.open_check)                    # opened again a moment later
    assert pump_until(student, lambda: "core_enrol_get_users_courses" in lms.seen and idle(student))
    assert "core_course_get_contents" not in lms.seen        # only the course list was read


def test_first_sync_is_the_students(student, lms):
    db = open_db(student.root_dir())
    db.execute("DELETE FROM runs")
    db.commit()
    db.close()
    student.start()
    assert pump_until(student, lambda: student.state["courses"] and idle(student))
    assert pdfs(student) == 0


def test_opening_offline_retries_until_it_answers(student, lms):
    lms.mode = "drop"
    student.start()
    assert pump_until(student, lambda: bar(student) and lms.seen.count("/login/token.php") >= 4)
    assert "The app keeps trying by itself." in bar(student)[0]
    assert set(lms.seen) == {"/login/token.php"}             # it only asks whether the site answers
    assert pump_until(student, lambda: idle(student))
    assert student.pages["home"].btn_sync.enabled            # and the student can still do things
    lms.mode = "up"
    assert pump_until(student, lambda: pdfs(student) == 4 and bar(student) is None)
    assert student.state["courses"]
    assert pump_until(student, lambda: idle(student) and student._retry_job is None)


def test_maintenance_isnt_asked_every_15_seconds(student, lms, monkeypatch):
    asked = []
    monkeypatch.setattr(appmod, "wait_time", lambda tries: asked.append(tries) or 0.05)
    lms.mode = "maintenance"                                 # it answers, but nothing works
    student.start()
    assert pump_until(student, lambda: len(asked) >= 4)
    assert asked[:4] == [0, 1, 2, 3]                         # so the waits have to grow all the same


def test_refreshing_doesnt_put_off_the_next_try(student):
    student.apply_dashboard(dash("offline"))
    job = student._retry_job
    student.apply_dashboard(dash("offline"))
    assert job and student._retry_job == job
    student.apply_dashboard(dash())
    assert student._retry_job is None


def test_waking_up_starts_the_short_waits_again(student, monkeypatch):
    asked = []
    monkeypatch.setattr(appmod, "wait_time", lambda tries: asked.append(tries) or 600)
    student._tries = 15
    student.apply_dashboard(dash("offline"))
    student._watch()
    assert asked == [15]
    student._watched = time.time() - 3600                    # the laptop slept for an hour
    student._watch()
    assert asked == [15, 0]


def test_quiet_check_stays_on_the_tab(student, lms):
    student.pages["settings"].big_var.set("0.00001")         # every file has to be asked about
    student.save_settings()
    student.start()
    student.select_tab("courses")
    assert pump_until(student, lambda: student.tabs._tabs["queue"][0].cget("text") == "Queue (4)"
                      and idle(student) and len(student.waiting) == 4)
    assert student.state["tab"] == "courses"
    lms.lectures[31] = 3                                     # one more, and the student clicks Sync
    student.sync_now()
    assert pump_until(student, lambda: student.state["tab"] == "queue")


def test_quiet_check_steps_aside(student):
    with sync_lock(student.root_dir()):
        student.in_thread(student.open_check)
        assert pump_until(student, lambda: "Another sync is running already." in student.log_lines
                          and idle(student))
    assert pdfs(student) == 0 and not waiting(student)


def test_failed_sync_shows_why(student, monkeypatch):
    def full(self, db):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(syncmod.Syncer, "_build_hash_index", full)
    student.sync_now()
    assert pump_until(student, lambda: bar(student))
    assert "stopped with an error" in bar(student)[0] and "No space left" in bar(student)[0]


def test_logging_in_again_checks_at_once(student):
    record(student, problems=[("lms", "login", "please log in again.")])
    student.cfg["sync_on_open"] = False
    student.refresh_dashboard()
    assert pump_until(student, lambda: bar(student))
    student.on_logged_in("lms", {"username": "b12-student"})
    assert pump_until(student, lambda: pdfs(student) == 4 and bar(student) is None)


def test_finished_background_check_refreshes(student, monkeypatch):
    monkeypatch.setattr(appmod, "WATCH", 0.05)
    student.cfg["sync_on_open"] = False
    student.start()
    assert pump_until(student, lambda: idle(student) and student.last_dash)
    assert student.last_dash["last"][1] == {"new": 1}
    ask_for(student, "a.zip")
    record(student, new=5)
    assert pump_until(student, lambda: student.last_dash["last"][1] == {"new": 5}
                      and len(student.waiting) == 1)
    assert student.state["tab"] == "home"


# ---------------------------------------------------------------- one at a time, nothing lost
def test_unsaved_queue_choices_survive(app):
    page = app.pages["queue"]
    ask_for(app, "a.zip", "b.zip")
    app.reload_waiting()
    assert pump_until(app, lambda: len(app.waiting) == 2)
    page._set([0], "yes")
    page.table.select([1])

    def shown():
        return ([(r["filename"], r["decision"]) for r in app.waiting], page._changed(),
                page.table.selected_ids(), page.unsaved.cget("text"))
    before = shown()
    assert before == ([("a.zip", "yes"), ("b.zip", None)], [0], [1], "1 change not saved")
    app._apply_waiting(list_waiting(app.root_dir()))         # a check that found nothing
    assert shown() == before
    ask_for(app, "a first.zip")                              # and one that found another file
    app._apply_waiting(list_waiting(app.root_dir()))
    assert shown() == ([("a first.zip", None), ("a.zip", "yes"), ("b.zip", None)], [1], [2],
                       "1 change not saved")
    app.set_theme("dark")
    page = app.pages["queue"]
    assert page._changed() == [1] and page.unsaved.cget("text") == "1 change not saved"


def test_saved_choices_are_no_longer_unsaved(app, monkeypatch):
    page = app.pages["queue"]
    ask_for(app, "a.zip", "b.zip")
    app.reload_waiting()
    assert pump_until(app, lambda: len(app.waiting) == 2)
    page.table.select([0, 1])
    page.choose("no")
    monkeypatch.setattr(queuemod.messagebox, "askyesno", lambda *a, **k: True)
    page.save()
    assert pump_until(app, lambda: page._changed() == [])
    assert [r["decision"] for r in list_waiting(app.root_dir())] == ["no", "no"]
    assert page.table.selected_ids() == []


def test_sync_now_waits_for_the_background_check(student):
    with sync_lock(student.root_dir()):
        student.sync_now()
        assert pump_until(student, lambda: waiting(student))
        assert pdfs(student) == 0
    assert pump_until(student, lambda: pdfs(student) == 4 and idle(student))


def test_stop_ends_the_wait(student):
    with sync_lock(student.root_dir()):
        student.sync_now()
        assert pump_until(student, lambda: waiting(student))
        student.stop_sync()
        assert pump_until(student, lambda: idle(student))
        assert student.log_lines[-1] == "Stopped."
    assert pdfs(student) == 0


def test_approved_files_follow_a_running_check(student):
    student.q.put(("busy", True))                            # the window's own check is running
    student.pump()
    student.sync_now(note="Downloading 1 approved file(s)…")
    assert not student.log_lines
    student.q.put(("busy", False))
    assert pump_until(student, lambda: pdfs(student) == 4 and idle(student))
    assert student.log_lines[0] == "Downloading 1 approved file(s)…"


def test_stop_also_cancels_the_sync_that_would_follow(student):
    student.q.put(("busy", True))
    student.pump()
    student.sync_now(note="Downloading 1 approved file(s)…")
    student.stop_sync()
    student.q.put(("busy", False))
    student.pump()
    assert not student.state["busy"] and not student.log_lines
    assert pump_until(student, lambda: idle(student)) and pdfs(student) == 0


def test_changing_a_type_waits_for_the_background_check(app):
    root, course, old = one_file(app)
    app.stop.set()                                           # an earlier Stop doesn't matter
    with sync_lock(root):
        app.set_type("lms", "k1", "Tutorials")
        assert pump_until(app, lambda: waiting(app))
        assert (root / old).exists()
    assert pump_until(app, lambda: (root / course / "Tutorials" / "AI.pdf").exists())


def test_reorganizing_waits_and_can_be_stopped(app):
    root, _, old = one_file(app)
    with sync_lock(root):
        app.reorganize()
        assert pump_until(app, lambda: waiting(app))
        app.stop_sync()
        assert pump_until(app, lambda: any(x.startswith("Stopped.") for x in app.log_lines)
                          and idle(app))
        assert (root / old).exists() and app.cfg["layout"] == 1
    app.reorganize()
    assert pump_until(app, lambda: app.cfg["layout"] == 3 and not (root / old).exists())


def test_semester_change_waits_and_shifts_once(app):
    root = terms_world(app)
    with sync_lock(root):
        app.set_current_semester(6)                          # was 5
        app.set_current_semester(6)                          # a double click
        assert pump_until(app, lambda: waiting(app))
        assert app.cfg.get("current_semester") is None       # nothing half done meanwhile
        assert (root / "UIT_lms/Semester 5/CST-3115/Lecture/CST-3115.pdf").exists()
    assert pump_until(app, lambda: app.cfg.get("current_semester") == 6 and idle(app)
                      and app.terms)
    db = open_db(root)
    assert load_terms(db)["lms:CST-3115"][1] == 6            # not 7
    db.close()
    assert (root / "UIT_lms/Semester 6/CST-3115/Lecture/CST-3115.pdf").exists()


# ---------------------------------------------------------------- the daily task and its settings
def test_old_task_is_remade_once(app, monkeypatch):
    made = []
    monkeypatch.setattr(appmod, "schedule_daily", lambda t: made.append(t) or "Daily sync scheduled")
    app.cfg.update(auto_sync=True, auto_time="08:00")        # turned on with 1.0.8
    app.start_schedule()
    assert made == []                                        # running from Python: leave it alone
    monkeypatch.setattr(appmod, "FROZEN", True)
    app.start_schedule()
    assert pump_until(app, lambda: app.cfg["auto_task"] == task_mark())
    app.start_schedule()
    assert pump_until(app, lambda: idle(app)) and made == ["08:00"]
    app.cfg.update(auto_sync=False, auto_task={})
    app.start_schedule()
    assert made == ["08:00"]


def test_task_that_cant_be_remade_is_tried_next_time(app, monkeypatch):
    def refused(t):
        raise RuntimeError("Access is denied.")
    monkeypatch.setattr(appmod, "schedule_daily", refused)
    monkeypatch.setattr(appmod, "FROZEN", True)
    app.cfg.update(auto_sync=True)
    app.start_schedule()
    assert pump_until(app, lambda: any("Access is denied." in line for line in app.log_lines))
    assert app.cfg["auto_task"] == {}


def test_bad_time_is_not_saved(app, monkeypatch):
    errors, said = [], []
    monkeypatch.setattr(appmod.messagebox, "showerror", lambda title, msg, **k: errors.append(msg))
    monkeypatch.setattr(appmod.messagebox, "showinfo", lambda title, msg, **k: said.append(msg))
    monkeypatch.setattr(appmod, "schedule_daily", scheduler.schedule_daily)
    monkeypatch.setattr(scheduler.subprocess, "run", lambda *a, **k: pytest.fail("made a task"))
    app.apply_schedule(True, "8 o'clock")
    assert "HH:MM" in errors[0]
    assert app.cfg["auto_time"] == "20:00" and not app.cfg["auto_sync"]
    monkeypatch.setattr(appmod, "schedule_daily", lambda t: f"Daily sync scheduled at {t}")
    app.apply_schedule(True, " 08:00 ")
    assert app.cfg["auto_sync"] and app.cfg["auto_time"] == "08:00"
    assert app.cfg["auto_task"] == task_mark() and said == ["Daily sync scheduled at 08:00"]
    monkeypatch.setattr(appmod, "unschedule_daily", lambda: "Daily sync turned off.")
    app.apply_schedule(False, "half past")
    assert not app.cfg["auto_sync"] and app.cfg["auto_time"] == "08:00" and app.cfg["auto_task"] == {}


def test_open_check_setting_is_saved(app):
    page = app.pages["settings"]
    assert page.open_var.get() is True
    app.apply_dashboard(dash("offline"))
    assert "keeps trying" in bar(app)[0] and app._retry_job
    page.open_var.set(False)
    page._open_check_changed()
    assert app.cfg["sync_on_open"] is False
    assert "keeps trying" not in bar(app)[0] and app._retry_job is None
    page.open_var.set(True)
    page.commit()
    assert app.cfg["sync_on_open"] is True


def test_closing_ends_its_timers(host, app):
    app.apply_dashboard(dash("offline"))
    app._watch()
    jobs = {app._pump_job, app._watch_job, app._retry_job}
    assert None not in jobs and jobs <= set(host.tk.splitlist(host.tk.call("after", "info")))
    app.close()
    assert not jobs & set(host.tk.splitlist(host.tk.call("after", "info")))
