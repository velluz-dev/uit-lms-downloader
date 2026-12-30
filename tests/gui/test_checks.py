"""What the student sees when the LMS can't be used, and the checks the window does by itself."""

import time

import pytest

from uitlms.gui.dashboard import friendly_date
from uitlms.gui.widgets import measure

NOW = int(time.time())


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
