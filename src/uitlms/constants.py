"""App-wide constants: name, version, colours, sites, file types."""

import os
import subprocess


APP_NAME = "UIT LMS Downloader"
APP_VERSION = "1.0.8"
PUBLISHER = "Hein Thu Aung"
PUBLISHER_ROLE = "UIT Student"
UIT_TEAL = "#0e7c86"          # colours from the UIT logo
UIT_TEAL_LIGHT = "#3fb3ba"    # teal for dark mode
UIT_SILVER = "#e8e8e8"

KEYRING_SERVICE = "uitlms-downloader"
TASK_NAME = os.environ.get("UITLMS_TASK", "UIT LMS Daily Sync")   # another name only for testing
STATE_DIR = ".uitlms"          # hidden state folder inside the download folder
INDEX_FILES = {"index.html"}

SITES = {
    "lms": {"label": "UIT LMS", "url": "https://lms.uit.edu.mm", "folder": ""},
    "archive": {"label": "LMS Archive", "url": "https://lms-archive.uit.edu.mm",
                "folder": "LMS Archive"},
}

# Order in which categories are tried; the first that matches wins.
CATEGORY_ORDER = ["Assignments", "Tests", "Tutorials", "Reference Books", "Lectures"]

# Files that can run code on your PC: never downloaded without asking.
EXEC_EXTS = {".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".ps1", ".vbs", ".vbe",
             ".js", ".jse", ".wsf", ".hta", ".jar", ".apk", ".dll", ".lnk", ".reg",
             ".appx", ".msix", ".iso", ".img"}
ARCHIVE_EXTS = {".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz"}

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)   # no console flash on Windows
