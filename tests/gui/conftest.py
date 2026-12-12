"""One Tk interpreter for all GUI tests.

Creating many Tk() instances in a row occasionally fails on Windows while the
Tcl library files are being read ("Can't find a usable init.tcl"), so the root
is created once, with retries, and each test gets its own Toplevel.
"""

import time
import tkinter as tk

import pytest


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
