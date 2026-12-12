import json

import pytest

from uitlms.config import DEFAULT_CONFIG
import uitlms.gui.app as appmod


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
