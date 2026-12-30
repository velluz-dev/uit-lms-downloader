"""Command line entry point: window, --sync, --auto."""

import argparse
import time

from .autosync import run_daily
from .config import app_home, load_config
from .constants import APP_NAME
from .naming import fmt_time
from .sync import Syncer


def _auto() -> int:
    """The scheduled task: silent, with a log that only grows when something happens."""
    logfile = app_home() / "auto-sync.log"
    logfile.parent.mkdir(parents=True, exist_ok=True)
    lines = 0

    def log(msg):
        nonlocal lines
        with open(logfile, "a", encoding="utf-8") as fh:
            if not lines:
                fh.write(f"\n--- {fmt_time(time.time())} ---\n")
            fh.write(msg + "\n")
        lines += 1
    try:
        return run_daily(log)
    except Exception as ex:
        log(f"Error: {ex}")
        return 1


def _sync() -> int:
    def log(msg):
        print(msg, flush=True)
    sy = Syncer(load_config(), log=log)
    try:
        sy.run(on_wait=lambda: log("Waiting for another sync to finish…"))
    except Exception as ex:
        log(f"Error: {ex}")
        return 1
    return 0 if sy.ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=APP_NAME)
    ap.add_argument("--sync", action="store_true", help="sync now in the console")
    ap.add_argument("--auto", action="store_true",
                    help="silent daily check for the scheduled task; waits for the internet")
    args = ap.parse_args(argv)
    if args.auto:
        return _auto()
    if args.sync:
        return _sync()

    from .gui.app import run_gui   # imported here so --auto never loads Tkinter
    run_gui()
    return 0
