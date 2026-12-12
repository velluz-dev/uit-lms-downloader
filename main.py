#!/usr/bin/env python3
"""Launcher for UIT LMS Downloader. The app's code lives in src/uitlms/.

    python main.py            -> desktop app
    python main.py --sync     -> sync now in the console (uses saved logins)
    python main.py --auto     -> silent sync (used by the daily scheduled task)

Keep this file here: the daily scheduled task runs it when the app runs from
Python, and it is the entry point PyInstaller builds the .exe from.
(It isn't called uitlms.py so it can't be mistaken for the uitlms package.)
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from uitlms.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
