"""The daily sync in Windows Task Scheduler.

The task is made from XML, because `schtasks /SC DAILY` can't set what a laptop needs: start
and keep running on battery, start late when the time was missed, and start again a few hours
later in case the laptop was restarted while the check was waiting for the internet (a check
that's already done ends at once, see autosync.py). A normal account may do all of this."""

import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from .constants import NO_WINDOW, TASK_NAME
from .paths import LAUNCHER

RECIPE = 1         # raise when the settings below change: the exe then remakes the task once

_TASK = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Looks for new files on the UIT LMS once a day. Made by UIT LMS Downloader: change it there, under Settings.</Description>
  </RegistrationInfo>
  <Triggers>
    <CalendarTrigger>
      <Repetition>
        <Interval>PT4H</Interval>
        <Duration>PT16H</Duration>
      </Repetition>
      <StartBoundary>{start}</StartBoundary>
      <ScheduleByDay>
        <DaysInterval>1</DaysInterval>
      </ScheduleByDay>
    </CalendarTrigger>
  </Triggers>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <WakeToRun>false</WakeToRun>
  </Settings>
  <Actions>
    <Exec>
      <Command>{command}</Command>
      <Arguments>{arguments}</Arguments>
    </Exec>
  </Actions>
</Task>
"""


def _pythonw() -> str:
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return str(w if w.exists() else exe)


def _program() -> tuple:
    """(command, arguments, the file it depends on) for the way the app is running now."""
    if getattr(sys, "frozen", False):          # running as the .exe
        return sys.executable, "--auto", sys.executable
    return _pythonw(), f'"{LAUNCHER}" --auto', str(LAUNCHER)


def _today() -> datetime:
    return datetime.now()


def valid_time(hhmm: str) -> bool:
    return bool(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", hhmm))


def task_xml(command: str, arguments: str, hhmm: str, day: datetime) -> str:
    return _TASK.format(start=f"{day:%Y-%m-%d}T{hhmm}:00", command=escape(command),
                        arguments=escape(arguments))


def schedule_daily(hhmm: str) -> str:
    if not valid_time(hhmm):
        raise ValueError("Time must be HH:MM, e.g. 20:00")
    command, arguments, _ = _program()
    if os.name != "nt":
        h, mnt = hhmm.split(":")
        return ("Automatic scheduling is set up for Windows only. Add this line with 'crontab -e':\n"
                f"{int(mnt)} {int(h)} * * * {command} {arguments}")
    fd, name = tempfile.mkstemp(prefix="uitlms-task-", suffix=".xml")
    os.close(fd)
    try:
        Path(name).write_text(task_xml(command, arguments, hhmm, _today()), encoding="utf-16")
        r = subprocess.run(["schtasks", "/Create", "/F", "/TN", TASK_NAME, "/XML", name],
                           capture_output=True, text=True, errors="replace",
                           creationflags=NO_WINDOW)
    finally:
        Path(name).unlink(missing_ok=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or r.stdout.strip())
    return f"Daily sync scheduled at {hhmm} (Task Scheduler: '{TASK_NAME}')."


def unschedule_daily() -> str:
    if os.name == "nt":
        subprocess.run(["schtasks", "/Delete", "/F", "/TN", TASK_NAME], capture_output=True,
                       creationflags=NO_WINDOW)
        return "Daily sync turned off."
    return "Remove the uitlms line with 'crontab -e'."


def task_mark() -> dict:
    """What to remember (setting `auto_task`) after making the task."""
    return {"recipe": RECIPE, "program": _program()[2]}


def task_outdated(cfg: dict) -> bool:
    """Should this copy of the app remake the task? Yes if an older version made it, or if the
    program it starts is gone (moved or renamed). Not if it starts another copy that still
    exists, so an exe opened from a USB stick can't take the task over."""
    have, want = cfg.get("auto_task") or {}, task_mark()
    program = have.get("program")
    if program and program != want["program"] and Path(program).exists():
        return False
    return have != want
