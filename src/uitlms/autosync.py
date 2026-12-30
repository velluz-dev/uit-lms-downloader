"""The daily check (`--auto`, started by the scheduled task), and when a check is due.

A laptop that has just woken up is often offline for a minute, and its connection may drop
again right after. So the daily check doesn't give up: it looks often at first and then every
10 minutes until the LMS answers, and then syncs once. While it waits it only asks whether
the site answers."""

import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import runs
from .config import DEFAULT_CONFIG, load_config
from .constants import SITES, STATE_DIR
from .db import open_db
from .lock import SyncBusy
from .moodle import has_login, reachable
from .naming import fmt_time
from .notifications import notify
from .sync import Syncer

sleep = time.sleep

HOUR = 3600
WAITS = (15,) * 12 + (60, 120, 300, 600)     # seconds between tries; the last one repeats
GIVE_UP = 22 * HOUR                          # of waiting; time asleep doesn't count
NAP = 5                                      # wait in short naps, to notice waking up


def wait_time(tries: int) -> int:
    """Seconds to wait after this many tries."""
    return WAITS[min(tries, len(WAITS) - 1)]


def last_due(hhmm, now: float) -> int:
    """The latest moment up to now that the daily check was set for."""
    try:
        t = datetime.strptime(str(hhmm), "%H:%M")
    except ValueError:
        t = datetime.strptime(DEFAULT_CONFIG["auto_time"], "%H:%M")
    d = datetime.fromtimestamp(now).replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
    if d.timestamp() > now:
        d -= timedelta(days=1)
    return int(d.timestamp())


def _ask(root, query):
    """query(db) on the folder's database, or None if there isn't one yet."""
    root = Path(root)
    if not (root / STATE_DIR / "state.db").exists():
        return None
    db = open_db(root)
    try:
        return query(db)
    finally:
        db.close()


def check_done(root, due: float) -> bool:
    """Has a check finished since then? One that couldn't reach the site doesn't count."""
    return any(r.why != "offline" for r in _ask(root, lambda db: runs.all_runs(db, due)) or [])


def check_due(root, cfg: dict, just_logged_in=False) -> bool:
    """Should the window look for new files by itself? Never for a student who hasn't had one
    good sync yet: the first one is theirs to start."""
    good, last = _ask(root, lambda db: (runs.last_good(db), runs.last_run(db))) or (None, None)
    if not good:
        return False
    if just_logged_in and any(kind == "login" for _, kind, _ in last.problems):
        return True
    if not cfg.get("sync_on_open", True):
        return False
    return last.why in ("offline", "login") or not 0 <= runs.clock() - last.finished < HOUR


def note_offline(root, site: str) -> str:
    """The site doesn't answer: remember it, so that Home can tell the student. Returns the text."""
    text = f"Couldn't reach {SITES[site]['label']}."
    db = open_db(Path(root))
    try:
        runs.record_run(db, int(runs.clock()), {}, problems=[(site, "offline", text)], ok=False)
    finally:
        db.close()
    return text


def _wait(seconds: int) -> bool:
    """Wait. True if the laptop slept meanwhile: then it's worth trying again at once."""
    while seconds > 0:
        nap, before = min(NAP, seconds), runs.clock()
        sleep(nap)
        if runs.clock() - before > 60:
            return True
        seconds -= nap
    return False


def _own_exe():
    """Changes when the exe this check runs from is updated, moved or deleted."""
    if not getattr(sys, "frozen", False):
        return None
    try:
        st = os.stat(sys.executable)
    except OSError:
        return None
    return st.st_mtime_ns, st.st_size


def _ask_to_log_in(cfg, site, log):
    if not cfg.get("notify", True):
        return
    try:
        notify(f"{SITES[site]['label']} needs you to log in again",
               "New files aren't downloading until you do.",
               "Open UIT LMS Downloader and click Log in.")
    except Exception as ex:
        log(f"(Couldn't show notification: {ex})")


def run_daily(log) -> int:
    """Wait for the LMS, then sync once. Returns the exit code. With the daily sync turned on,
    it does nothing (and logs nothing) when the check that's due has been done already."""
    scheduled = bool(load_config().get("auto_sync"))
    exe = _own_exe()
    tries = waited = 0
    told = False
    while True:
        cfg = load_config()                         # the student may change settings meanwhile
        root = Path(cfg["root"]).expanduser()
        if scheduled and (not cfg.get("auto_sync")
                          or check_done(root, last_due(cfg.get("auto_time"), runs.clock()))):
            return 0
        sites = [s for s in SITES if has_login(s)]
        if not sites:
            log("Not logged in to any site yet.")
            return 1
        if reachable(sites[0]):
            if told:
                log(f"{fmt_time(runs.clock())}: {SITES[sites[0]]['label']} answers.")
            sy = Syncer(cfg, log=log)
            try:
                sy.run()
            except SyncBusy:                        # the window is syncing: look again soon
                pass
            else:
                if sy.ok:
                    return 0
                site, kind, _ = sy.problems[0]
                if kind == "login":
                    _ask_to_log_in(cfg, site, log)
                if kind != "offline":
                    return 1
        elif not told:
            told = True
            log(note_offline(root, sites[0]) + " Trying again until it answers.")
        if waited >= GIVE_UP:
            log(f"{fmt_time(runs.clock())}: still no answer. The next check starts by itself.")
            return 1
        seconds = wait_time(tries)
        if _wait(seconds):
            tries = 0
        else:
            tries, waited = tries + 1, waited + seconds
        if _own_exe() != exe:       # the exe loads some of its code late, from its own file
            log("The app was updated or moved, so this check ends here. "
                "The next one starts by itself.")
            return 0
