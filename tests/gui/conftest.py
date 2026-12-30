"""One Tk interpreter for all GUI tests.

Creating many Tk() instances in a row occasionally fails on Windows while the
Tcl library files are being read ("Can't find a usable init.tcl"), so the root
is created once, with retries, and each test gets its own Toplevel.
"""

import json
import time
import tkinter as tk

import pytest

import uitlms.gui.app as appmod
from uitlms.config import DEFAULT_CONFIG


@pytest.fixture(scope="session")
def tk_root():
    last = None
    for _ in range(5):
        try:
            root = tk.Tk()
            break
        except tk.TclError as e:
            last = e
            time.sleep(0.3)
    else:
        pytest.skip(f"no display: {last}")
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def host(tk_root):
    top = tk.Toplevel(tk_root)
    top.withdraw()
    yield top
    top.destroy()


def no_real_task(*a):
    raise RuntimeError("tests don't touch the Task Scheduler")


@pytest.fixture
def app(host, tmp_path, monkeypatch, request):
    """The window with an empty download folder and no login. For a sharper screen, give it a
    DPI: @pytest.mark.parametrize("app", [96.0, 192.0], indirect=True)."""
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    cfg["root"] = str(tmp_path / "UIT-LMS")
    cfg["theme"] = "light"
    monkeypatch.setenv("UITLMS_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(appmod, "load_config", lambda: cfg)
    monkeypatch.setattr(appmod, "save_config", lambda c: None)
    monkeypatch.setattr(appmod, "has_login", lambda s: False)
    monkeypatch.setattr(appmod, "load_login", lambda s: None)
    monkeypatch.setattr(appmod, "load_password", lambda s: None)
    monkeypatch.setattr(appmod, "reachable", lambda s: False)
    for name in ("schedule_daily", "unschedule_daily"):
        monkeypatch.setattr(appmod, name, no_real_task)
    if hasattr(request, "param"):
        monkeypatch.setattr(host, "winfo_fpixels", lambda v: request.param)
    a = appmod.App(autostart=False, root=host)
    host.update()
    yield a
    a.close()
