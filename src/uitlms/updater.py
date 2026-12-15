"""Updating the .exe from GitHub releases: check, verified download, swap, restart.

Only the exe uses this (running from Python never checks). Nothing about the student is
sent: one request for the latest release, then the exe and its checksum file. The new exe
must match the release's SHA256SUMS.txt, or nothing is replaced. The running exe is renamed
to "<name>.old" (Windows allows renaming a running exe) and the new one takes its name, so
the daily scheduled sync, which points at that path, keeps working.
"""

import hashlib
import os
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .constants import APP_VERSION
from .moodle import requests            # imported through moodle: uses the OS certificate store

REPO = "velluz-dev/uit-lms-downloader"
API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
ASSET = "UIT-LMS-Downloader.exe"
SUMS = "SHA256SUMS.txt"
HEADERS = {"User-Agent": f"uit-lms-downloader/{APP_VERSION}",
           "Accept": "application/vnd.github+json"}


class UpdateError(Exception):
    """An update that didn't happen; the message is shown to the student."""


@dataclass(frozen=True)
class Release:
    version: str        # "1.0.7"
    page_url: str
    exe_url: str
    sums_url: str


def parse_version(text: str):
    """(1, 0, 10) from 'v1.0.10'; None for anything that isn't a version."""
    m = re.fullmatch(r"v?(\d+(?:\.\d+)*)", (text or "").strip())
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


def is_newer(latest: str, current: str) -> bool:
    a, b = parse_version(latest), parse_version(current)
    if not a or not b:
        return False
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def latest_release(get=requests.get, timeout: float = 10):
    """The newest published release, or None (offline, refused, or not usable)."""
    try:
        r = get(API_URL, headers=HEADERS, timeout=timeout)
        if r.status_code != 200:
            return None
        data = r.json()
        version = parse_version(data.get("tag_name", ""))
        urls = {a.get("name"): a.get("browser_download_url") for a in data.get("assets") or []}
        if not version or not urls.get(ASSET) or not urls.get(SUMS):
            return None
        return Release(".".join(map(str, version)), data.get("html_url") or RELEASES_PAGE,
                       urls[ASSET], urls[SUMS])
    except Exception:
        return None


def expected_sha256(sums_text: str, name: str):
    """The checksum listed for name in a sha256sum file, lower case, or None."""
    for line in (sums_text or "").splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == name:
            return parts[0].lower()
    return None


def download_update(release: Release, exe: Path, get=requests.get, progress=None) -> Path:
    """Download the release's exe next to exe as '<name>.new' and check it against the
    release's checksum file. Returns the .new path; on any problem it is removed."""
    exe = Path(exe)
    new = exe.with_name(exe.name + ".new")
    digest = hashlib.sha256()
    try:
        with get(release.exe_url, headers=HEADERS, stream=True, timeout=30) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length") or 0)
            done = 0
            with open(new, "wb") as f:
                for chunk in r.iter_content(chunk_size=1 << 16):
                    if chunk:
                        f.write(chunk)
                        digest.update(chunk)
                        done += len(chunk)
                        if progress:
                            progress(done, total)
        s = get(release.sums_url, headers=HEADERS, timeout=30)
        s.raise_for_status()
        want = expected_sha256(s.text, ASSET)
    except Exception as e:
        new.unlink(missing_ok=True)
        raise UpdateError(f"Couldn't download the update ({e}). Nothing was changed.") from e
    if not want or digest.hexdigest() != want:
        new.unlink(missing_ok=True)
        raise UpdateError("The download didn't match the published file, so nothing was changed.")
    return new


def swap_in(exe: Path, new: Path) -> None:
    """Rename the running exe to '<name>.old' and put new in its place."""
    exe, new = Path(exe), Path(new)
    old = exe.with_name(exe.name + ".old")
    try:
        old.unlink(missing_ok=True)
    except OSError:
        pass
    try:
        os.replace(exe, old)
    except OSError as e:
        raise UpdateError(f"Couldn't replace the app ({e}). Nothing was changed.") from e
    try:
        os.replace(new, exe)
    except OSError as e:
        os.replace(old, exe)
        raise UpdateError(f"Couldn't replace the app ({e}). Nothing was changed.") from e


def cleanup_old(exe: Path) -> None:
    """Delete '<name>.old' left by an update; if it's still in use, try next time."""
    exe = Path(exe)
    try:
        exe.with_name(exe.name + ".old").unlink(missing_ok=True)
    except OSError:
        pass


def folder_writable(folder: Path) -> bool:
    try:
        with tempfile.NamedTemporaryFile(dir=folder):
            return True
    except OSError:
        return False


def relaunch(exe: Path, popen=subprocess.Popen) -> None:
    """Start the (new) exe as its own process. PYINSTALLER_RESET_ENVIRONMENT keeps it from
    reusing this process's unpacked files, which go away when this one exits."""
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    popen([str(exe)], env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"), close_fds=True,
          creationflags=flags)
