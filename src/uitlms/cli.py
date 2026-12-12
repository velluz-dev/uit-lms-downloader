"""Command line entry point: window, --sync, --auto."""

import argparse
import time

from .config import app_home, load_config
from .constants import APP_NAME
from .naming import fmt_time
from .sync import Syncer


def main(argv=None):
    ap = argparse.ArgumentParser(description=APP_NAME)
    ap.add_argument("--sync", action="store_true", help="sync now in the console")
    ap.add_argument("--auto", action="store_true", help="silent sync for the scheduled task")
    args = ap.parse_args(argv)

    if args.sync or args.auto:
        cfg = load_config()
        if args.auto:
            logfile = app_home() / "auto-sync.log"
            logfile.parent.mkdir(parents=True, exist_ok=True)
            fh = open(logfile, "a", encoding="utf-8")
            fh.write(f"\n--- {fmt_time(time.time())} ---\n")

            def log(msg):
                fh.write(msg + "\n")
                fh.flush()
        else:
            def log(msg):
                print(msg, flush=True)
        try:
            Syncer(cfg, log=log).run()
        except Exception as ex:
            log(f"Error: {ex}")
            return 1
        return 0

    from .gui.app import run_gui   # imported here so --auto never loads Tkinter
    run_gui()
    return 0
