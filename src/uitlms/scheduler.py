"""Daily auto-sync through Windows Task Scheduler."""

import os
import re
import subprocess
import sys
from pathlib import Path

from .constants import NO_WINDOW, TASK_NAME
from .paths import LAUNCHER


def _pythonw() -> str:
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return str(w if w.exists() else exe)


def schedule_daily(hhmm: str) -> str:
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", hhmm):
        raise ValueError("Time must be HH:MM, e.g. 20:00")
    script = str(LAUNCHER)
    if getattr(sys, "frozen", False):          # running as the .exe
        launch = f'"{sys.executable}" --auto'
    else:
        launch = f'"{_pythonw()}" "{script}" --auto'
    if os.name == "nt":
        cmd = ["schtasks", "/Create", "/F", "/SC", "DAILY", "/TN", TASK_NAME,
               "/ST", hhmm, "/TR", launch]
        r = subprocess.run(cmd, capture_output=True, text=True, creationflags=NO_WINDOW)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or r.stdout.strip())
        return f"Daily sync scheduled at {hhmm} (Task Scheduler: '{TASK_NAME}')."
    h, mnt = hhmm.split(":")
    return ("Automatic scheduling is set up for Windows only. Add this line with 'crontab -e':\n"
            f"{int(mnt)} {int(h)} * * * {sys.executable} {script} --auto")


def unschedule_daily() -> str:
    if os.name == "nt":
        subprocess.run(["schtasks", "/Delete", "/F", "/TN", TASK_NAME], capture_output=True,
                       creationflags=NO_WINDOW)
        return "Daily sync turned off."
    return "Remove the uitlms line with 'crontab -e'."
