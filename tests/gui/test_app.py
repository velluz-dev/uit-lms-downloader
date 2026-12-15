import json
import time
import tkinter as tk

import pytest

from uitlms.config import DEFAULT_CONFIG
import uitlms.gui.app as appmod
from uitlms.updater import RELEASES_PAGE, Release, UpdateError


@pytest.fixture
def app(host, tmp_path, monkeypatch):
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    cfg["root"] = str(tmp_path / "UIT-LMS")
    cfg["theme"] = "light"
    monkeypatch.setenv("UITLMS_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(appmod, "load_config", lambda: cfg)
    monkeypatch.setattr(appmod, "save_config", lambda c: None)
    monkeypatch.setattr(appmod, "has_login", lambda s: False)
    monkeypatch.setattr(appmod, "load_login", lambda s: None)
    monkeypatch.setattr(appmod, "load_password", lambda s: None)
    a = appmod.App(autostart=False, root=host)
    host.update()
    yield a
    a.close()


def test_app_builds_without_logins(app):
    for key in ("home", "courses", "queue", "settings"):
        app.select_tab(key)
        app.win.update()
        assert app.state["tab"] == key
    assert app.account_text() == "Not logged in"


def test_theme_switch_keeps_busy_state(app):
    app.set_busy(True)
    app.set_theme("dark")
    app.win.update()
    home = app.pages["home"]
    assert app.theme.mode == "dark"
    assert not home.btn_sync.enabled
    assert home.btn_stop.enabled
    app.set_busy(False)
    assert app.pages["home"].btn_sync.enabled


def _dash(now):
    rec = dict(site="lms", category="Lectures", course="CST-4105 Java", week="Week 01",
               rel_path="CST-4105 Java/Lectures/Week 01/a.pdf", size=10, time_created=now,
               time_modified=now)
    return {"week": {"Lectures": 3, "Tutorials": 1}, "semesters": {4},
            "recent": [dict(rec, key="k1", filename="a.pdf", status="done"),
                       dict(rec, key="k2", filename="b.pdf", status="pending", rel_path=None)],
            "deadlines": [{"course": "CST-4105 Java", "name": "Assignment 1", "t": now + 86400,
                           "url": "https://lms.uit.edu.mm/a", "kind": "Assignment"}],
            "last": (now - 60, {"new": 2, "updated": 0}), "waiting": 48}


def test_recent_uploads_share_room_between_course_and_file(app):
    """In a narrow card the course name gives way too, so file names stay readable."""
    th = app.theme
    widths = app.pages["home"].recent._widths(th.px(480))
    assert widths[2] >= th.px(140)                           # file
    assert widths[1] >= th.px(100)                           # course: code and a bit of name
    wide = app.pages["home"].recent._widths(th.px(900))
    assert wide[1] > th.px(150) and wide[2] > th.px(220)     # extra room goes to both


def test_home_apply_renders_counts_and_rows(app):
    import time
    now = int(time.time())
    app.apply_dashboard(_dash(now))
    app.win.update()
    home = app.pages["home"]
    assert home.metric_vars["Lectures"].get() == "3"
    assert home.metric_vars["Tests"].get() == "0"
    assert len(home.recent.rows) == 2
    assert home.recent.rows[1]["file"][1] == "Queued"
    assert len(home.deadlines.rows) == 1
    assert home.banner_var.get().startswith("48 files")
    assert home.banner.winfo_manager() == "pack"
    assert app.tabs._tabs["queue"][0].cget("text") == "Queue (48)"

    app.apply_dashboard({"week": {}, "recent": [], "deadlines": [], "last": None, "waiting": 0,
                         "semesters": set()})
    app.win.update()
    assert home.recent.rows == [] and home.deadlines.rows == []
    assert home.banner.winfo_manager() == ""
    assert app.tabs._tabs["queue"][0].cget("text") == "Queue"



def test_courses_new_semester_ticked(app):
    app.cfg["semesters"] = [4]
    app.cfg["semesters_seen"] = {"lms": [4]}
    page = app.pages["courses"]
    page.set_courses([("lms", {"id": 3, "shortname": "CST-4105", "fullname": "CST-4105 Java"}),
                      ("lms", {"id": 9, "shortname": "CST-5101", "fullname": "CST-5101 Compilers"})])
    app.win.update()
    assert page.sem_vars[5].get() is True
    assert 5 in app.cfg["semesters"]
    assert not {r["id"]: r for r in page.table.rows}["lms:9"].get("muted")

def test_courses_skipped_and_search(app):
    app.cfg["semesters"] = [1]
    app.cfg["excluded_courses"] = {"lms": ["2"], "archive": []}
    courses = [("lms", {"id": 1, "shortname": "CST-1201-D", "fullname": "CST-1201 Calculus"}),
               ("lms", {"id": 2, "shortname": "CST-1301-D", "fullname": "CST-1301 Business"}),
               ("lms", {"id": 3, "shortname": "CST-4105", "fullname": "CST-4105 Java"})]
    page = app.pages["courses"]
    page.set_courses(courses)
    app.win.update()
    rows = {r["id"]: r for r in page.table.rows}
    assert not rows["lms:1"].get("muted") and rows["lms:1"]["name"][1] is None
    assert rows["lms:2"]["muted"] and rows["lms:2"]["name"][1] == "Skipped"
    assert rows["lms:3"]["muted"] and rows["lms:3"]["name"][1] == "Skipped"
    labels = {k: cb.label.cget("text") for k, cb in page.sem_checks.items()}
    assert labels[1] == "Semester 1 · 2" and labels[4] == "Semester 4 · 1"

    page.search_var.set("4105")
    app.win.update()
    assert [r["id"] for r in page.table.rows] == ["lms:3"]
    page.search_var.set("")

    assert page.table.on_cell_click("lms:1", "sync") is True
    assert "1" in app.cfg["excluded_courses"]["lms"]


def _waiting(i, decision=None):
    return {"site": "lms", "key": f"k{i}", "course": "CST-1301-D/CST-1301 Business",
            "category": "Reference Books", "week": "Week 01", "module": "Books",
            "filename": f"book{i}.pdf", "size": 1024 * 1024 * (i + 1), "time_created": 1765500000,
            "time_modified": 1765500000, "reason": "reference book", "decision": decision}


def test_queue_choose_applies_to_selection_or_all(app):
    page = app.pages["queue"]
    page.apply([_waiting(0), _waiting(1), _waiting(2)])
    app.win.update()
    page.choose("yes")
    assert [r["choice"][0] for r in page.table.rows] == ["Download"] * 3
    page.table.selection.click(1)
    page.choose("no")
    assert [r["choice"][0] for r in page.table.rows] == ["Download", "Skip", "Download"]
    assert page.choices() == [("lms", "k0", "yes"), ("lms", "k1", "no"), ("lms", "k2", "yes")]
    page.apply([])
    page.choose("yes")
    assert page.table.rows == [] and page.choices() == []


def test_short_reason_drops_size():
    from uitlms.gui.pages.queue import short_reason
    assert short_reason("reference book (23.0 MB)") == "Reference book"
    assert short_reason("program file") == "Program file"
    assert short_reason("") == ""
    assert short_reason("program file (.exe) that can run on your PC") == "Program file (.exe)"
    assert short_reason("large zip file (45.0 MB)") == "Large zip file"


def test_queue_buttons_say_which_rows_they_change(app):
    page = app.pages["queue"]
    page.apply([_waiting(0), _waiting(1), _waiting(2)])
    app.win.update()
    assert [b.text for b in page.bulk] == ["Download all 3", "Skip all 3", "Ask later for all 3"]
    page.table.selection.click(1)
    page.table.on_select()
    assert [b.text for b in page.bulk] == ["Download selected (1)", "Skip selected (1)",
                                           "Ask later for selected (1)"]


def test_queue_click_choice_changes_one_row_and_marks_unsaved(app):
    page = app.pages["queue"]
    page.apply([_waiting(0), _waiting(1, "no")])
    app.win.update()
    rows = page.table.rows
    assert [r["choice"][0] for r in rows] == ["Ask later", "Skip"]
    assert rows[1]["file"][1] is None                       # saved before: no marker
    assert not page.btn_save.enabled and page.unsaved.cget("text") == ""
    assert page.table.on_cell_click(0, "choice") is True    # one click on the pill
    assert rows[0]["choice"][0] == "Download" and rows[0]["file"][1] == "Not saved"
    assert page.btn_save.enabled and page.unsaved.cget("text") == "1 change not saved"
    for _ in range(2):                                      # Download -> Skip -> Ask later
        page.table.on_cell_click(0, "choice")
    assert rows[0]["choice"][0] == "Ask later" and rows[0]["file"][1] is None
    assert not page.btn_save.enabled


def test_queue_save_asks_for_confirmation(app, monkeypatch):
    import uitlms.gui.pages.queue as queuemod
    page = app.pages["queue"]
    page.apply([_waiting(0), _waiting(1), _waiting(2)])
    page.table.on_cell_click(0, "choice")                   # Download
    page.table.on_cell_click(1, "choice")
    page.table.on_cell_click(1, "choice")                   # Skip
    asked, saved = [], []
    monkeypatch.setattr(app, "save_decisions", lambda ch: saved.append(ch))
    monkeypatch.setattr(queuemod.messagebox, "askyesno", lambda title, msg, **k: asked.append(msg) or False)
    page.save()
    assert saved == []                                      # said no: nothing saved
    msg = asked[-1]
    assert "Download 1 file now (1.0 MB)" in msg
    assert "Skip 1 file" in msg and "1 file stays in the queue" in msg
    monkeypatch.setattr(queuemod.messagebox, "askyesno", lambda title, msg, **k: True)
    page.save()
    assert saved == [[("lms", "k0", "yes"), ("lms", "k1", "no"), ("lms", "k2", None)]]


def _all_widgets(w):
    yield w
    for ch in w.winfo_children():
        yield from _all_widgets(ch)


@pytest.mark.parametrize("dpi", [96.0, 192.0])
def test_settings_buttons_not_clipped(host, tmp_path, monkeypatch, dpi):
    from uitlms.gui.widgets import Button, _DropBase
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    cfg["root"] = str(tmp_path / "UIT-LMS")
    cfg["theme"] = "light"
    monkeypatch.setattr(appmod, "load_config", lambda: cfg)
    monkeypatch.setattr(appmod, "save_config", lambda c: None)
    monkeypatch.setattr(appmod, "has_login", lambda s: False)
    monkeypatch.setattr(appmod, "load_login",
                        lambda s: {"username": "b12-heinthuaung-with-a-long-name"})
    monkeypatch.setattr(appmod, "load_password", lambda s: ("u", "p"))
    monkeypatch.setattr(host, "winfo_fpixels", lambda v: dpi)
    a = appmod.App(autostart=False, root=host)
    try:
        a.refresh_accounts()
        a.select_tab("settings")
        host.deiconify()
        host.geometry(f"{a.theme.px(1000)}x{a.theme.px(700)}")
        for _ in range(5):
            host.update()
        found = [w for w in _all_widgets(a.frame) if isinstance(w, (Button, _DropBase))
                 and w.winfo_ismapped()]
        assert len(found) >= 8
        for w in found:
            assert w.winfo_width() >= w.winfo_reqwidth(), getattr(w, "text", w)
            assert w.winfo_rootx() + w.winfo_width() <= host.winfo_rootx() + host.winfo_width()
    finally:
        host.withdraw()
        a.close()


def test_login_dialog_validates_empty(app):
    from uitlms.gui.login import LoginDialog
    dlg = LoginDialog(app, "lms")
    try:
        dlg.user_var.set("")
        dlg.go()
        assert dlg.err_var.get() == "Enter your username and password."
        assert dlg.btn_go.enabled
    finally:
        dlg.destroy()


def _pump_until(app, cond, seconds=30.0):
    """Run the window until cond() holds. Returns as soon as it does; the long limit is
    for slow machines (CI runners scanning every new file), not a wait."""
    import time
    end = time.time() + seconds
    while time.time() < end and not cond():
        app.win.update()
        time.sleep(0.02)
    return cond()


def test_start_loads_home_dashboard(app, monkeypatch):
    calls = []

    def fake_dash(root, sem):
        calls.append(sem)
        return {"week": {}, "recent": [], "deadlines": [], "last": None, "waiting": 3,
                "semesters": {4}}
    monkeypatch.setattr(appmod, "dashboard_data", fake_dash)
    monkeypatch.setattr(app, "open_login", lambda site="lms": None)
    app.start()
    assert _pump_until(app, lambda: app.last_dash is not None)
    assert calls == [None]
    assert app.tabs._tabs["queue"][0].cget("text") == "Queue (3)"


def test_busy_stays_on_while_any_job_runs(app):
    app.q.put(("busy", True))      # a sync starts
    app.q.put(("busy", True))      # course reload after logging in mid-sync
    app.q.put(("busy", False))     # the course reload finishes
    app.pump()
    assert app.state["busy"] is True
    assert app.pages["home"].btn_stop.enabled
    assert not app.pages["home"].btn_sync.enabled
    app.q.put(("busy", False))     # the sync finishes
    app.pump()
    assert app.state["busy"] is False
    assert app.pages["home"].btn_sync.enabled


def test_queue_choose_all_redraws_table_once(app, monkeypatch):
    page = app.pages["queue"]
    page.apply([_waiting(i) for i in range(50)])
    app.win.update()
    draws = []
    monkeypatch.setattr(page.table, "redraw", lambda: draws.append(1))
    page.choose("no")
    assert len(draws) == 1
    assert all(r["choice"][0] == "Skip" for r in page.table.rows)
    assert all(d == "no" for _, _, d in page.choices())


@pytest.mark.parametrize("dpi", [96.0, 192.0])
def test_settings_scrolls_to_about_at_min_height(host, tmp_path, monkeypatch, dpi):
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    cfg["root"] = str(tmp_path / "UIT-LMS")
    cfg["theme"] = "light"
    monkeypatch.setattr(appmod, "load_config", lambda: cfg)
    monkeypatch.setattr(appmod, "save_config", lambda c: None)
    monkeypatch.setattr(appmod, "has_login", lambda s: False)
    monkeypatch.setattr(appmod, "load_login", lambda s: None)
    monkeypatch.setattr(appmod, "load_password", lambda s: None)
    monkeypatch.setattr(host, "winfo_fpixels", lambda v: dpi)
    a = appmod.App(autostart=False, root=host)
    try:
        th = a.theme
        assert host.minsize()[1] <= th.px(620)
        a.select_tab("settings")
        host.deiconify()
        host.geometry(f"{th.px(1000)}x{th.px(620)}")
        for _ in range(5):
            host.update()
        page = a.pages["settings"]
        page.scroll.yview_moveto(1.0)
        for _ in range(3):
            host.update()
        card = page.about_card
        bottom = card.winfo_rooty() + card.winfo_height()
        assert bottom <= page.winfo_rooty() + page.winfo_height()
        assert card.winfo_rooty() >= page.winfo_rooty()
    finally:
        host.withdraw()
        a.close()


@pytest.mark.parametrize("dpi", [96.0, 192.0])
def test_home_tables_keep_three_rows_at_min_height(host, tmp_path, monkeypatch, dpi):
    import time
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    cfg["root"] = str(tmp_path / "UIT-LMS")
    cfg["theme"] = "light"
    monkeypatch.setattr(appmod, "load_config", lambda: cfg)
    monkeypatch.setattr(appmod, "save_config", lambda c: None)
    monkeypatch.setattr(appmod, "has_login", lambda s: False)
    monkeypatch.setattr(appmod, "load_login", lambda s: None)
    monkeypatch.setattr(appmod, "load_password", lambda s: None)
    monkeypatch.setattr(host, "winfo_fpixels", lambda v: dpi)
    a = appmod.App(autostart=False, root=host)
    try:
        th = a.theme
        a.apply_dashboard(_dash(int(time.time())))          # banner shown
        a.select_tab("home")
        home = a.pages["home"]
        home.toggle_log()                                   # activity log open
        host.deiconify()
        host.geometry(f"{th.px(1000)}x{th.px(620)}")
        for _ in range(5):
            host.update()
        for t in (home.recent, home.deadlines):
            assert t.body.winfo_height() >= t.rh * 3
        home.scroll.yview_moveto(1.0)
        for _ in range(3):
            host.update()
        foot = home.log_link
        assert foot.winfo_rooty() + foot.winfo_height() <= home.winfo_rooty() + home.winfo_height()

        host.geometry(f"{th.px(1180)}x{th.px(820)}")       # roomy window: tables grow, no scroll
        home.toggle_log()
        for _ in range(5):
            host.update()
        if host.winfo_height() >= th.px(820):              # the screen may cap it at 200%
            assert home.recent.body.winfo_height() > home.recent.rh * 3
            assert home.scroll._fits()
    finally:
        host.withdraw()
        a.close()


def test_layout_banner_shows_and_runs(app, monkeypatch):
    monkeypatch.setattr(appmod, "needs_reorganize", lambda root, cfg: 5)
    calls = []
    monkeypatch.setattr(appmod, "plan_moves", lambda *a, **k: calls.append("plan") or [])
    monkeypatch.setattr(appmod, "apply_moves",
                        lambda *a, **k: calls.append("apply") or {"moved": 0, "unchanged": 0,
                                                                  "skipped": 0, "failed": 0})
    home = app.pages["home"]
    app.refresh_layout()
    assert _pump_until(app, lambda: home.layout_banner.winfo_manager() == "pack")
    assert home.layout_var.get() == ("New folder layout: move your 5 files into UIT_lms / Archive "
                                     "> Semester > course folders?")
    app.cfg.update(semesters=[4], semesters_seen={"lms": [4]})
    app.reorganize()
    assert _pump_until(app, lambda: app.cfg.get("layout") == 3 and not app.state["busy"])
    assert app.cfg["semesters"] == [] and app.cfg["semesters_seen"] == {}   # code digits meant something else
    assert calls == ["plan", "apply"]
    assert home.layout_banner.winfo_manager() == ""


def test_layout_banner_not_now(app, monkeypatch):
    monkeypatch.setattr(appmod, "needs_reorganize", lambda root, cfg: 5)
    home = app.pages["home"]
    app.refresh_layout()
    assert _pump_until(app, lambda: home.layout_banner.winfo_manager() == "pack")
    home.hide_layout_banner()
    assert home.layout_banner.winfo_manager() == ""
    assert app.cfg.get("layout", 1) == 1


def test_new_install_skips_banner(app, monkeypatch):
    monkeypatch.setattr(appmod, "needs_reorganize", lambda root, cfg: 0)
    app.refresh_layout()
    assert _pump_until(app, lambda: app.cfg.get("layout") == 3)
    assert app.pages["home"].layout_banner.winfo_manager() == ""


def test_right_click_menu_sets_type(app, monkeypatch):
    import time
    import uitlms.gui.pages.home as homemod
    app.cfg["layout"] = 2
    app.apply_dashboard(_dash(int(time.time())))
    shown = []
    monkeypatch.setattr(homemod, "popup_menu", lambda anchor, th, items, x, y: shown.append(items))
    picked = []
    monkeypatch.setattr(app, "set_type", lambda site, key, cat: picked.append((site, key, cat)))
    home = app.pages["home"]
    home.type_menu(0, 10, 10)
    items = shown[-1]
    labels = [it[0] for it in items if it]
    assert labels == ["Lectures", "Tutorials", "Assignments", "Tests", "Reference Books", "Others"]
    assert [it for it in items if it and it[2]][0][0] == "Lectures"        # current type ticked
    dict((it[0], it[1]) for it in items if it)["Tutorials"]()
    assert picked == [("lms", "k1", "Tutorials")]
    home.type_menu(1, 10, 10)                       # a queued file has no menu
    assert len(shown) == 1
    app.cfg["layout"] = 1
    home.type_menu(0, 10, 10)
    assert [it[0] for it in shown[-1]] == ["Reorganize your folder first"]


def test_set_type_moves_file_and_remembers(app):
    from uitlms.db import open_db
    root = app.root_dir()
    course = "Semester 4/CST-4104 Artificial Intelligence"
    old = f"{course}/Lectures/AI.pdf"
    (root / old).parent.mkdir(parents=True)
    (root / old).write_bytes(b"ai")
    db = open_db(root)
    db.execute("INSERT INTO files(site, key, course, category, week, module, filename, rel_path, status,"
               " sha256) VALUES('lms','k1',?,'Lectures','02 Tutorials','AI Note','AI.pdf',?,'new','h')",
               (course, old))
    db.execute("INSERT INTO sorting VALUES('lms','k1','Lectures','fallback',0,'h','[]')")
    db.commit()
    db.close()
    app.set_type("lms", "k1", "Tutorials")
    new = root / course / "Tutorials" / "AI.pdf"
    # The file moves first; the database, index page and emptied Lectures folder follow,
    # so wait for the last of them.
    assert _pump_until(app, lambda: new.exists() and not (root / course / "Lectures").exists())
    db = open_db(root)
    assert db.execute("SELECT rel_path, category FROM files").fetchone()[:] == \
        (f"{course}/Tutorials/AI.pdf", "Tutorials")
    assert db.execute("SELECT category, source FROM sorting").fetchone()[:] == ("Tutorials", "you")
    db.close()


def test_leftover_old_files_after_sync_show_banner_not_move(app, monkeypatch):
    app.cfg["layout"] = 3
    moved = []

    class FakeSyncer:
        layout, layout2 = 3, True
        new_pending = []

        def __init__(self, *a, **k):
            pass

        def run(self):
            return {}
    monkeypatch.setattr(appmod, "Syncer", FakeSyncer)
    monkeypatch.setattr(appmod, "has_login", lambda s: True)
    monkeypatch.setattr(appmod, "needs_reorganize", lambda root, cfg: 3)
    monkeypatch.setattr(app, "_move_files", lambda root: moved.append(root))
    app.sync_now()
    home = app.pages["home"]
    assert _pump_until(app, lambda: home.layout_banner.winfo_manager() == "pack")
    assert "3 files" in home.layout_var.get()
    assert moved == []


def _terms_world(app):
    """Layout 3 on disk: CST-3115 in Semester 5 (worked out), CST-2402 in Semester 4 (by hand)."""
    from uitlms.db import open_db, save_term
    app.cfg["layout"] = 3
    root = app.root_dir()
    db = open_db(root)
    for site, code, sem, src, t in (("lms", "CST-3115", 5, "time", 1_765_000_000),
                                    ("archive", "CST-2402", 4, "you", 1_750_000_000),
                                    ("archive", "CST-1101", 1, "time", 1_700_000_000)):
        course = f"{'UIT_lms' if site == 'lms' else 'Archive'}/Semester {sem}/{code}"
        rel = f"{course}/Lecture/{code}.pdf"
        (root / rel).parent.mkdir(parents=True)
        (root / rel).write_bytes(code.encode())
        db.execute("INSERT INTO files(site, key, course, category, week, module, filename, rel_path,"
                   " status, sha256, time_created) VALUES(?,?,?,'Lectures','00 General','',?,?,'new',?,?)",
                   (site, f"k-{code}", course, f"{code}.pdf", rel, code, t))
        db.execute("INSERT INTO sorting VALUES(?,?,'Lectures','name',1,?,'[]')", (site, f"k-{code}", code))
        save_term(db, f"{site}:{code}", t, sem, src)
    db.commit()
    db.close()
    return root


LMS_COURSES = [("lms", {"id": 3, "shortname": "CST-3115-Sec-D", "fullname": "CST-3115 Software Eng"}),
               ("archive", {"id": 4, "shortname": "CST-2402-D", "fullname": "CST-2402 Networking"}),
               ("lms", {"id": 9, "shortname": "CST-3999", "fullname": "CST-3999 Brand new"})]


def test_courses_tab_uses_worked_out_semesters(app):
    _terms_world(app)
    app.refresh_terms()
    assert _pump_until(app, lambda: app.terms)
    page = app.pages["courses"]
    page.set_courses(LMS_COURSES)
    app.win.update()
    rows = {r["id"]: r for r in page.table.rows}
    assert rows["lms:3"]["sem"] == "Semester 5"            # not 3 from the code
    assert rows["archive:4"]["sem"] == "Semester 4"
    assert rows["lms:9"]["sem"] == "Not sorted yet"         # sorted on the next sync
    labels = {k: cb.label.cget("text") for k, cb in page.sem_checks.items()}
    assert labels[5] == "Semester 5 · 1" and labels[4] == "Semester 4 · 1"
    assert "upload dates" in page.sem_hint.cget("text")


def test_course_menu_sets_semester(app, monkeypatch):
    import uitlms.gui.pages.courses as coursesmod
    root = _terms_world(app)
    app.refresh_terms()
    assert _pump_until(app, lambda: app.terms)
    page = app.pages["courses"]
    page.set_courses(LMS_COURSES)
    shown = []
    monkeypatch.setattr(coursesmod, "popup_menu", lambda anchor, th, items, x, y: shown.append(items))
    monkeypatch.setattr(page, "ask_semester", lambda name, current: 3)
    page.course_menu("lms:3", 10, 10)
    label, fn = shown[-1][0][:2]
    assert label == "Set semester…"
    fn()
    new = root / "UIT_lms/Semester 3/CST-3115/Lecture/CST-3115.pdf"
    assert _pump_until(app, lambda: new.exists() and app.terms["lms:CST-3115"][1:] == (3, "you"))
    assert not (root / "UIT_lms/Semester 5").exists()
    assert {r["id"]: r for r in page.table.rows}["lms:3"]["sem"] == "Semester 3"
    app.cfg["layout"] = 2
    page.course_menu("lms:3", 10, 10)
    assert [it[:2] for it in shown[-1]] == [("Reorganize your folder first", None)]


def test_current_semester_shifts_automatic_courses(app):
    root = _terms_world(app)
    app.set_current_semester(6)                              # was 5 (latest automatic course)
    assert _pump_until(app, lambda: (root / "UIT_lms/Semester 6/CST-3115/Lecture/CST-3115.pdf").exists()
                       and not app.state["busy"])
    assert (root / "Archive/Semester 2/CST-1101/Lecture/CST-1101.pdf").exists()
    assert (root / "Archive/Semester 4/CST-2402/Lecture/CST-2402.pdf").exists()   # set by hand: stays
    assert app.cfg["current_semester"] == 6


def test_settings_has_no_semester_list(app):
    _terms_world(app)
    app.refresh_terms()
    assert _pump_until(app, lambda: app.terms)
    texts, todo = [], [app.pages["settings"]]
    while todo:
        w = todo.pop()
        todo.extend(w.winfo_children())
        if isinstance(w, tk.Label):
            texts.append(w.cget("text"))
    assert "I'm in semester" in texts                        # the number box stays
    assert not [t for t in texts if t.startswith("Semester ") or "CST-" in t
                or "comes from when" in t]


def test_type_menu_waits_while_busy(app, monkeypatch):
    import time
    import uitlms.gui.pages.home as homemod
    app.cfg["layout"] = 2
    app.apply_dashboard(_dash(int(time.time())))
    shown = []
    monkeypatch.setattr(homemod, "popup_menu", lambda anchor, th, items, x, y: shown.append(items))
    app.state["busy"] = True
    app.pages["home"].type_menu(0, 10, 10)
    assert [it[:2] for it in shown[-1]] == [("Wait until the sync finishes", None)]
    app.state["busy"] = False


def _one_file(app):
    from uitlms.db import open_db
    root = app.root_dir()
    course = "Semester 4/CST-4104 Artificial Intelligence"
    old = f"{course}/Lectures/AI.pdf"
    (root / old).parent.mkdir(parents=True)
    (root / old).write_bytes(b"ai")
    db = open_db(root)
    db.execute("INSERT INTO files(site, key, course, category, week, module, filename, rel_path, status,"
               " sha256) VALUES('lms','k1',?,'Lectures','02 Tutorials','AI Note','AI.pdf',?,'new','h')",
               (course, old))
    db.commit()
    db.close()
    return root, course, old


def test_set_type_refuses_while_busy(app):
    root, course, old = _one_file(app)
    app.state["busy"] = True
    app.set_type("lms", "k1", "Tutorials")
    _pump_until(app, lambda: False, seconds=0.3)
    app.state["busy"] = False
    assert (root / old).exists()


def test_set_type_db_failure_moves_file_back(app, monkeypatch):
    import sqlite3
    root, course, old = _one_file(app)
    real = appmod.open_db

    class Locked:
        def __init__(self, db):
            self.db = db

        def execute(self, sql, params=()):
            if sql.startswith("INSERT OR REPLACE INTO sorting"):
                raise sqlite3.OperationalError("database is locked")
            return self.db.execute(sql, params)

        def __getattr__(self, name):
            return getattr(self.db, name)
    monkeypatch.setattr(appmod, "open_db", lambda r: Locked(real(r)))
    errors = []
    monkeypatch.setattr(appmod.messagebox, "showerror", lambda *a, **k: errors.append(a))
    app.set_type("lms", "k1", "Tutorials")
    assert _pump_until(app, lambda: errors)
    assert (root / old).exists()
    assert not (root / course / "Tutorials").exists()


# ---------------------------------------------------------------- updates
REL = Release("9.9.9", "https://github.com/x/releases/tag/v9.9.9", "exe-url", "sums-url")


@pytest.fixture
def exe_app(app, monkeypatch, tmp_path):
    """The app as if it were running from the exe at tmp_path/'UIT LMS Downloader.exe'."""
    exe = tmp_path / "UIT LMS Downloader.exe"
    exe.write_bytes(b"old")
    monkeypatch.setattr(appmod, "FROZEN", True)
    monkeypatch.setattr(appmod, "_exe", lambda: exe)
    app.exe = exe
    return app


def _update_shown(app):
    return app.pages["home"].update_banner.winfo_manager() == "pack"


def test_start_checks_once_a_day_and_shows_banner(exe_app, monkeypatch):
    app, calls = exe_app, []
    monkeypatch.setattr(appmod, "latest_release", lambda: calls.append(1) or REL)
    app.start_updates()
    assert _pump_until(app, lambda: _update_shown(app))
    assert app.cfg["update_latest"] == "9.9.9" and app.cfg["update_checked"] > 0
    assert "9.9.9" in app.pages["home"].update_var.get()
    app.start_updates()                                   # same day: no second request
    app.win.update()
    assert calls == [1]


def test_saved_newer_version_shows_without_checking(exe_app, monkeypatch):
    app = exe_app
    app.cfg.update(update_latest="9.9.9", update_checked=int(time.time()))
    monkeypatch.setattr(appmod, "latest_release", lambda: pytest.fail("checked"))
    app.start_updates()
    app.win.update()
    assert _update_shown(app)


def test_start_removes_leftover_old_exe(exe_app, monkeypatch):
    app = exe_app
    old = app.exe.with_name(app.exe.name + ".old")
    old.write_bytes(b"older")
    monkeypatch.setattr(appmod, "latest_release", lambda: None)
    app.start_updates()
    assert not old.exists()


def test_no_check_when_running_from_python(app, monkeypatch):
    monkeypatch.setattr(appmod, "FROZEN", False)
    monkeypatch.setattr(appmod, "latest_release", lambda: pytest.fail("checked"))
    app.start_updates()
    app.win.update()
    assert not _update_shown(app)


def test_no_check_when_turned_off(exe_app, monkeypatch):
    app = exe_app
    app.cfg["check_updates"] = False
    app.cfg["update_latest"] = "9.9.9"
    monkeypatch.setattr(appmod, "latest_release", lambda: pytest.fail("checked"))
    app.start_updates()
    app.win.update()
    assert not _update_shown(app)


def test_failed_check_is_silent_and_waits_a_day(exe_app, monkeypatch):
    app = exe_app
    monkeypatch.setattr(appmod, "latest_release", lambda: None)
    app.start_updates()
    assert _pump_until(app, lambda: app.cfg["update_checked"] > 0)
    app.win.update()
    assert not _update_shown(app) and app.cfg["update_latest"] == ""


def test_same_version_shows_nothing(exe_app, monkeypatch):
    app = exe_app
    monkeypatch.setattr(appmod, "latest_release",
                        lambda: Release(appmod.APP_VERSION, "p", "e", "s"))
    app.start_updates()
    assert _pump_until(app, lambda: app.cfg["update_latest"] == appmod.APP_VERSION)
    assert not _update_shown(app)


def test_later_hides_banner_for_a_day(exe_app):
    app = exe_app
    app.cfg["update_latest"] = "9.9.9"
    app._show_update_if_due()
    app.win.update()
    assert _update_shown(app)
    app.update_later()
    app.win.update()
    assert not _update_shown(app)
    assert app.cfg["update_snooze"] >= time.time() + 86000
    app._show_update_if_due()                             # e.g. after a restart: still hidden
    assert not _update_shown(app)


def test_update_now_waits_for_sync(exe_app, monkeypatch):
    app = exe_app
    app.state["busy"] = True
    monkeypatch.setattr(appmod, "download_update", lambda *a, **k: pytest.fail("downloaded"))
    app.update_now()
    app.win.update()
    app.state["busy"] = False


def test_update_now_opens_page_when_folder_is_read_only(exe_app, monkeypatch):
    app, opened = exe_app, []
    monkeypatch.setattr(appmod, "folder_writable", lambda p: False)
    monkeypatch.setattr(appmod.webbrowser, "open", opened.append)
    monkeypatch.setattr(appmod, "download_update", lambda *a, **k: pytest.fail("downloaded"))
    app.update_now()
    assert opened == [RELEASES_PAGE]


def test_update_now_downloads_swaps_and_relaunches(exe_app, monkeypatch):
    app, swapped, relaunched, closed = exe_app, [], [], []
    new = app.exe.with_name(app.exe.name + ".new")
    monkeypatch.setattr(appmod, "download_update",
                        lambda rel, exe, progress=None: (rel, exe) == (REL, app.exe) and new)
    monkeypatch.setattr(appmod, "swap_in", lambda exe, n: swapped.append((exe, n)))
    monkeypatch.setattr(appmod, "relaunch", lambda exe: relaunched.append(exe))
    app.update_release = REL
    app.close = lambda: closed.append(1)
    try:
        app.update_now()
        assert _pump_until(app, lambda: closed)
    finally:
        del app.close
    assert swapped == [(app.exe, new)] and relaunched == [app.exe]


def test_update_now_fetches_release_when_none_kept(exe_app, monkeypatch):
    app, got = exe_app, []
    monkeypatch.setattr(appmod, "latest_release", lambda: REL)
    monkeypatch.setattr(appmod, "download_update",
                        lambda rel, exe, progress=None: got.append(rel) or (_ for _ in ()).throw(
                            UpdateError("stop here")))
    monkeypatch.setattr(appmod.messagebox, "showinfo", lambda *a, **k: None)
    app.update_now()
    assert _pump_until(app, lambda: got and not app.state["busy"])
    assert got == [REL]


def test_failed_download_keeps_banner_and_explains(exe_app, monkeypatch):
    app, shown = exe_app, []
    app.cfg["update_latest"] = "9.9.9"
    app._show_update_if_due()
    app.update_release = REL

    def fail(rel, exe, progress=None):
        raise UpdateError("The download didn't match the published file, so nothing was changed.")
    monkeypatch.setattr(appmod, "download_update", fail)
    monkeypatch.setattr(appmod, "relaunch", lambda exe: pytest.fail("relaunched"))
    monkeypatch.setattr(appmod.messagebox, "showinfo", lambda title, msg, **k: shown.append(msg))
    app.update_now()
    assert _pump_until(app, lambda: shown)
    assert "didn't match" in shown[0]
    assert _update_shown(app) and app.exe.read_bytes() == b"old"


def _label_texts(widget):
    texts, todo = [], [widget]
    while todo:
        w = todo.pop()
        todo.extend(w.winfo_children())
        if isinstance(w, tk.Label):
            texts.append(w.cget("text"))
    return texts


def test_settings_can_turn_off_update_checks(exe_app):
    app = exe_app
    app.cfg["update_latest"] = "9.9.9"
    app._show_update_if_due()
    page = app.pages["settings"]
    assert page.updates_var.get() is True
    page.updates_var.set(False)
    page._updates_changed()
    assert app.cfg["check_updates"] is False
    assert not _update_shown(app)                         # turning it off hides the banner
    page.updates_var.set(True)
    page.commit()
    assert app.cfg["check_updates"] is True


def test_about_says_github_is_contacted(app):
    assert ("Runs only on this PC. Talks only to lms.uit.edu.mm, lms-archive.uit.edu.mm, "
            "and GitHub to check for updates." in _label_texts(app.pages["settings"]))
