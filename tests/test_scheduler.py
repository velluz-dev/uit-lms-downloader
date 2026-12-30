import os
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

import uitlms.scheduler as scheduler
from uitlms.scheduler import (RECIPE, schedule_daily, task_mark, task_outdated, task_xml,
                              unschedule_daily)

NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
ODD = r"C:\Users\မောင် & co\UIT LMS (1)\UIT LMS Downloader.exe"


def _get(xml, path):
    e = ET.fromstring(xml).find("/".join("t:" + p for p in path.split("/")), NS)
    return None if e is None else e.text


@pytest.fixture
def exe(tmp_path, monkeypatch):
    """The app as if it ran from the exe."""
    path = tmp_path / "UIT LMS Downloader.exe"
    path.write_bytes(b"exe")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(path))
    return path


@pytest.fixture
def windows(monkeypatch):
    """schtasks, without touching the real Task Scheduler."""
    w = SimpleNamespace(calls=[], xml=None, file=None, code=0, err="")

    def run(cmd, **kw):
        assert cmd[0] == "schtasks"
        w.calls.append(cmd[1:])
        if "/XML" in cmd:
            w.file = Path(cmd[cmd.index("/XML") + 1])
            w.xml = w.file.read_bytes()
        return SimpleNamespace(returncode=w.code, stdout="", stderr=w.err)
    monkeypatch.setattr(scheduler.os, "name", "nt")
    monkeypatch.setattr(scheduler.subprocess, "run", run)
    return w


def test_task_settings():
    xml = task_xml("app.exe", "--auto", "08:00", datetime(2026, 12, 31))
    trigger = "Triggers/CalendarTrigger/"
    assert _get(xml, trigger + "StartBoundary") == "2026-12-31T08:00:00"
    assert _get(xml, trigger + "ScheduleByDay/DaysInterval") == "1"
    assert _get(xml, trigger + "Repetition/Interval") == "PT4H"
    assert _get(xml, trigger + "Repetition/Duration") == "PT16H"
    settings = {k: _get(xml, "Settings/" + k) for k in (
        "DisallowStartIfOnBatteries", "StopIfGoingOnBatteries", "StartWhenAvailable",
        "MultipleInstancesPolicy", "WakeToRun", "RunOnlyIfNetworkAvailable")}
    assert settings == {"DisallowStartIfOnBatteries": "false", "StopIfGoingOnBatteries": "false",
                        "StartWhenAvailable": "true", "MultipleInstancesPolicy": "IgnoreNew",
                        "WakeToRun": "false", "RunOnlyIfNetworkAvailable": "false"}


def test_odd_paths_survive():
    xml = task_xml(ODD, '"D:\\a & b\\main.py" --auto', "20:30", datetime(2026, 12, 31))
    assert _get(xml, "Actions/Exec/Command") == ODD
    assert _get(xml, "Actions/Exec/Arguments") == '"D:\\a & b\\main.py" --auto'


def test_schedule_hands_windows_a_file_and_removes_it(exe, windows):
    msg = schedule_daily("08:00")
    assert "08:00" in msg
    (call,) = windows.calls
    assert call[:4] == ["/Create", "/F", "/TN", scheduler.TASK_NAME]
    assert windows.xml[:2] in (b"\xff\xfe", b"\xfe\xff")      # UTF-16, or Windows refuses it
    xml = windows.xml.decode("utf-16")
    assert _get(xml.split("?>", 1)[1], "Actions/Exec/Command") == str(exe)
    assert _get(xml.split("?>", 1)[1], "Actions/Exec/Arguments") == "--auto"
    assert not windows.file.exists()


def test_from_python_the_task_starts_main_py(windows, monkeypatch):
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    schedule_daily("08:00")
    xml = windows.xml.decode("utf-16").split("?>", 1)[1]
    assert "python" in Path(_get(xml, "Actions/Exec/Command")).name
    assert _get(xml, "Actions/Exec/Arguments") == f'"{scheduler.LAUNCHER}" --auto'


def test_refused_task_says_why(exe, windows):
    windows.code, windows.err = 1, "ERROR: Access is denied.\n"
    with pytest.raises(RuntimeError, match="Access is denied"):
        schedule_daily("08:00")
    assert not windows.file.exists()


@pytest.mark.parametrize("hhmm", ["25:00", "8:00", "", "08:60", "eight"])
def test_bad_time_is_refused(windows, hhmm):
    with pytest.raises(ValueError, match="HH:MM"):
        schedule_daily(hhmm)
    assert windows.calls == []


def test_turning_it_off_removes_the_task(windows):
    unschedule_daily()
    assert windows.calls == [["/Delete", "/F", "/TN", scheduler.TASK_NAME]]


def test_when_the_task_is_outdated(exe, tmp_path):
    assert task_outdated({})                                  # made by 1.0.8 or earlier
    assert task_outdated({"auto_task": {}})
    mark = task_mark()
    assert mark == {"recipe": RECIPE, "program": str(exe)}
    assert not task_outdated({"auto_task": mark})
    assert task_outdated({"auto_task": {**mark, "recipe": 0}})
    gone = str(tmp_path / "old place" / "UIT LMS Downloader.exe")
    assert task_outdated({"auto_task": {**mark, "program": gone}})         # the exe was moved
    other = tmp_path / "copy.exe"
    other.write_bytes(b"exe")
    for recipe in (RECIPE, 0):                                # another copy has it: leave it
        assert not task_outdated({"auto_task": {"recipe": recipe, "program": str(other)}})


@pytest.mark.skipif(os.name != "nt" or bool(os.environ.get("CI")),
                    reason="makes a real task (and deletes it) on the developer's Windows")
def test_windows_accepts_the_task(monkeypatch):
    """The real schtasks, under a name of its own and starting in 2099."""
    name = f"UIT LMS test {os.getpid()} (safe to delete)"
    monkeypatch.setattr(scheduler, "TASK_NAME", name)
    monkeypatch.setattr(scheduler, "_today", lambda: datetime(2099, 1, 1))
    monkeypatch.setattr(scheduler, "_program", lambda: (ODD, "--auto", ODD))
    try:
        schedule_daily("08:00")
        out = subprocess.run(["schtasks", "/Query", "/TN", name, "/XML"], capture_output=True)
        xml = out.stdout.decode("mbcs", "replace").split("?>", 1)[1].strip()
        assert _get(xml, "Settings/StartWhenAvailable") == "true"
        assert _get(xml, "Settings/DisallowStartIfOnBatteries") == "false"
        assert _get(xml, "Triggers/CalendarTrigger/Repetition/Interval") == "PT4H"
        assert _get(xml, "Actions/Exec/Command").endswith("UIT LMS (1)\\UIT LMS Downloader.exe")
        assert "2099-01-01T08:00:00" in xml
    finally:
        unschedule_daily()
    assert subprocess.run(["schtasks", "/Query", "/TN", name], capture_output=True).returncode
