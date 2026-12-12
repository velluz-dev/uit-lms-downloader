"""Where bundled files live, in source checkouts and inside the PyInstaller .exe."""

import sys
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent

# Top-level main.py launcher. The daily scheduled task runs this file when the
# app runs from Python (not the .exe), so its location must stay stable.
LAUNCHER = PACKAGE_DIR.parents[1] / "main.py"


def resource_dir() -> Path:
    """Folder with bundled files (theme, icon), also inside the PyInstaller .exe."""
    frozen = getattr(sys, "_MEIPASS", None)
    return Path(frozen) / "assets" if frozen else PACKAGE_DIR / "assets"
