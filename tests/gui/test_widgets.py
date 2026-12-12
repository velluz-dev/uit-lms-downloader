import tkinter as tk

import pytest

from uitlms.gui.theme import Theme
from uitlms.gui.widgets import (
    Banner,
    Button,
    Card,
    Checkbox,
    Dropdown,
    EmptyState,
    Link,
    MenuButton,
    Pill,
    ProgressBar,
    Tabs,
    TextInput,
    Tooltip,
    ellipsize,
    format_tag,
)


def measure(s):
    return len(s) * 7


def test_ellipsize_fits_unchanged():
    assert ellipsize("hello", measure, 100) == "hello"


def test_ellipsize_truncates_within_width():
    out = ellipsize("a" * 50, measure, 70)
    assert out.endswith("…")
    assert measure(out) <= 70


def test_ellipsize_tiny_width_returns_empty():
    assert ellipsize("abcdef", measure, 3) == ""


def test_ellipsize_myanmar_text():
    out = ellipsize("မြန်မာစာ" * 20, measure, 50)
    assert out.endswith("…")
    assert measure(out) <= 50


@pytest.mark.parametrize("name, tag", [
    ("a.pdf", "PDF"), ("x.tar.gz", "GZ"), ("README", ""), ("y.docx", "DOCX"),
    ("z.jpeg2000", "JPEG"),
])
def test_format_tag(name, tag):
    assert format_tag(name) == tag


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    r.withdraw()
    yield r
    r.destroy()


@pytest.mark.parametrize("scale", [1.0, 2.0])
def test_widgets_build_and_toggle(root, scale):
    th = Theme("light", scale, {"Segoe UI"})
    root.configure(bg=th.c["bg"])
    card = Card(root, th)
    card.pack(fill="both", expand=True)
    b = Button(card.body, th, "Sync now", variant="primary", icon="sync")
    b.pack()
    b.set_enabled(False)
    b.set_text("Syncing…")
    Link(card.body, th, "Open folder", lambda: None, icon="folder").pack()
    v = tk.BooleanVar(value=True)
    cb = Checkbox(card.body, th, "Semester 1", v)
    cb.pack()
    Pill(card.body, th, "Download", "success").pack()
    sv = tk.StringVar(value="48 files waiting")
    Banner(root, th, sv, "Review in Queue", lambda: None).pack(fill="x")
    pb = ProgressBar(card.body, th)
    pb.pack(fill="x")
    pb.set(3, 10)
    pb.reset()
    TextInput(card.body, th, tk.StringVar(), icon="search", placeholder="Search").pack()
    dv = tk.StringVar(value="All semesters")
    dd = Dropdown(root, th, dv, ["All semesters", "Semester 1"])
    dd.pack()
    dd.set_values(["All semesters", "Semester 1", "Semester 2"])
    MenuButton(root, th, "Accounts", lambda: [("Log out", lambda: None), None]).pack()
    tabs = Tabs(root, th, lambda k: None)
    tabs.add("home", "Home")
    tabs.add("queue", "Queue")
    tabs.pack()
    tabs.select("queue")
    tabs.set_text("queue", "Queue (48)")
    EmptyState(card.body, th, "calendar", "No upcoming deadlines", "You're all caught up!").pack()
    tip = Tooltip(root, th)
    tip.show(10, 10, "full text")
    tip.hide()
    root.update()
    assert not b.enabled
    assert tabs.current == "queue"
