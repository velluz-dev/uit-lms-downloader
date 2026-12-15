"""Windows toast notifications after a sync."""

import os
import subprocess

from .naming import fmt_time


_TOAST_PS = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$e = [Security.SecurityElement]
$xml = '<toast><visual><binding template="ToastGeneric"><text>' + $e::Escape($env:UITLMS_T0) +
       '</text><text>' + $e::Escape($env:UITLMS_T1) + '</text><text>' + $e::Escape($env:UITLMS_T2) +
       '</text></binding></visual></toast>'
$d = New-Object Windows.Data.Xml.Dom.XmlDocument
$d.LoadXml($xml)
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show(
    [Windows.UI.Notifications.ToastNotification]::new($d))
"""


def notify(title: str, line1: str = "", line2: str = "") -> bool:
    """Show a Windows toast notification. Text goes through environment
    variables and is XML-escaped, so file names can't break the script."""
    if os.name != "nt":
        return False
    env = dict(os.environ, UITLMS_T0=title[:120], UITLMS_T1=line1[:200], UITLMS_T2=line2[:200])
    r = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
         "-Command", _TOAST_PS],
        env=env, capture_output=True, text=True, timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip()[:300])
    return True


def _short_course(course: str, cap: int = 40) -> str:
    """'CST-3115 Linear Algebra' from a course folder string, cut at a word to fit cap."""
    last = course.split("/")[-1].strip()
    if len(last) > cap:
        last = last[:cap + 1].rsplit(" ", 1)[0].rstrip(" -") + "…"
    return last


def _plural(n, word):
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def notification_texts(news, events, pending_count):
    """Build the toast texts. Tutorials get their own toast."""
    toasts = []
    tuts = [n for n in news if n[0] == "Tutorials"]
    if tuts:
        lines = [f"{_short_course(c)}: {f}" + (" (updated)" if k == "updated" else "")
                 for _, c, f, k in tuts[:2]]
        if len(tuts) > 2:
            lines[1] += f"  +{len(tuts) - 2} more"
        toasts.append((f"New tutorial{'s' if len(tuts) > 1 else ''} on UIT LMS ({len(tuts)})",
                       lines[0], lines[1] if len(lines) > 1 else ""))

    words = {"Lectures": "lecture", "Assignments": "assignment file", "Tests": "test file",
             "Reference Books": "reference book"}
    parts = []
    for cat, word in words.items():
        n = sum(1 for x in news if x[0] == cat)
        if n:
            parts.append(_plural(n, word))
    new_assign = [ev for ev in events if ev[0] == "Assignments"]
    new_tests = [ev for ev in events if ev[0] == "Tests"]
    if new_assign:
        parts.append(_plural(len(new_assign), "new assignment"))
    if new_tests:
        parts.append(_plural(len(new_tests), "new test/quiz"))
    detail = ""
    first = (new_assign + new_tests)[:1]
    if first:
        kind, c, name, when = first[0]
        detail = f"{_short_course(c)}: {name}" + (f" (due {fmt_time(when)})" if when else "")
    elif news:
        lec = [x for x in news if x[0] != "Tutorials"]
        if lec:
            detail = f"{_short_course(lec[0][1])}: {lec[0][2]}"
    if pending_count:
        ask = f"{_plural(pending_count, 'file')} waiting for your OK (exe, reference book or big zip)"
        if parts:
            toasts.append(("New on UIT LMS", " · ".join(parts), ask))
        else:
            toasts.append(("UIT LMS: files need your OK", ask, "Open UIT LMS Downloader to choose."))
    elif parts:
        toasts.append(("New on UIT LMS", " · ".join(parts), detail))
    return toasts


def notify_summary(syncer) -> None:
    for t in notification_texts(syncer.news, syncer.events, len(syncer.new_pending)):
        if not notify(*t):
            syncer.log("Notification: " + " | ".join(x for x in t if x))
