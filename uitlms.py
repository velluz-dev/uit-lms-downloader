#!/usr/bin/env python3
"""
UIT LMS Downloader
==================
Publisher: Hein Thu Aung (), UIT Student
Downloads your course files from the UIT Moodle LMS (lms.uit.edu.mm and
lms-archive.uit.edu.mm) and arranges them as

    <Download folder>/<Course>/<Lectures|Tutorials|Assignments|Others>/<Week>/<file>

* Runs only on your own computer. Your password is sent only to the UIT LMS
  (over HTTPS) to get a Moodle app token, and is never written anywhere.
  Only the token is saved, inside Windows Credential Manager (or the macOS /
  Linux keychain) through the `keyring` library.
* Skips exact duplicates (same content, even with a different name), including
  files you already downloaded by hand into the download folder.
* Builds index.html in the download folder: every file with its upload time,
  plus assignment open/due dates.
* Optional daily auto-sync through Windows Task Scheduler.

Run without arguments to open the window.
    python uitlms.py            -> desktop app
    python uitlms.py --sync     -> sync now in the console (uses saved logins)
    python uitlms.py --auto     -> silent sync (used by the daily scheduled task)
"""

import argparse
import hashlib
import html
import json
import os
import queue
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit, parse_qsl, urlencode

# Use the operating system's certificate store (same as Edge/Chrome) instead of
# Python's own list. Fixes "CERTIFICATE_VERIFY_FAILED ... unable to get local
# issuer certificate" on sites like lms-archive.uit.edu.mm whose server doesn't
# send its full certificate chain. Verification stays ON.
try:
    import truststore
    truststore.inject_into_ssl()
    TRUSTSTORE = True
except Exception:
    TRUSTSTORE = False

try:
    import requests
except ImportError:  # pragma: no cover
    sys.exit("Missing package. Run:  pip install requests keyring truststore")

try:
    import keyring
except ImportError:  # pragma: no cover
    keyring = None

APP_NAME = "UIT LMS Downloader"
APP_VERSION = "1.0.0"
PUBLISHER = "Hein Thu Aung ()"
PUBLISHER_ROLE = "UIT Student"
UIT_TEAL = "#0e7c86"          # colours from the UIT logo
UIT_TEAL_LIGHT = "#3fb3ba"    # teal for dark mode
UIT_SILVER = "#e8e8e8"


def resource_dir() -> Path:
    """Folder with bundled files (theme, icon), also inside the PyInstaller .exe."""
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
KEYRING_SERVICE = "uitlms-downloader"
TASK_NAME = "UIT LMS Daily Sync"
STATE_DIR = ".uitlms"          # hidden state folder inside the download folder
INDEX_FILES = {"index.html"}

SITES = {
    "lms": {"label": "UIT LMS", "url": "https://lms.uit.edu.mm", "folder": ""},
    "archive": {"label": "LMS Archive", "url": "https://lms-archive.uit.edu.mm",
                "folder": "LMS Archive"},
}

DEFAULT_CONFIG = {
    "root": str(Path.home() / "Documents" / "UIT-LMS"),
    "excluded_courses": {"lms": [], "archive": []},
    # Semesters to sync, e.g. [4, 5]. Empty list = all semesters.
    # "other" = courses whose code isn't CST/CT/CS-xxxx.
    "semesters": [],
    "max_file_mb": 300,        # ask before downloading any file bigger than this
    "ask_zip_mb": 30,          # ask before downloading zip/rar/7z bigger than this
    "notify": True,            # Windows notification when new files appear
    "auto_sync": False,
    "auto_time": "20:00",
    # Keywords are matched against the file name first, then the activity
    # name, then the week/section name. First category (in CATEGORY_ORDER)
    # that matches wins.
    "categories": {
        "Assignments": ["assignment", "assign", "homework", "hw", "project",
                        "submission", "submit"],
        "Tests": ["test", "tests", "quiz", "exam", "midterm", "mid-term", "mid term",
                  "final exam", "mock", "past paper", "question paper", "moodle test"],
        "Tutorials": ["tutorial", "tuto", "tut", "lab", "exercise", "exercises",
                      "practical", "worksheet", "practice", "problem set"],
        "Reference Books": ["reference", "references", "ref book", "textbook",
                            "text book", "ebook", "e-book", "book", "books"],
        "Lectures": ["lecture", "lec", "chapter", "ch", "slide", "slides",
                     "note", "notes", "lesson", "unit", "topic", "week"],
    },
}

CATEGORY_ORDER = ["Assignments", "Tests", "Tutorials", "Reference Books", "Lectures"]

# Files that can run code on your PC: never downloaded without asking.
EXEC_EXTS = {".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".ps1", ".vbs", ".vbe",
             ".js", ".jse", ".wsf", ".hta", ".jar", ".apk", ".dll", ".lnk", ".reg",
             ".appx", ".msix", ".iso", ".img"}
ARCHIVE_EXTS = {".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".xz"}


# --------------------------------------------------------------------------
# Config & secrets
# --------------------------------------------------------------------------

def app_home() -> Path:
    base = os.environ.get("UITLMS_HOME")
    if base:
        return Path(base)
    if os.name == "nt" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "uitlms"
    return Path.home() / ".uitlms"


def config_path() -> Path:
    return app_home() / "config.json"


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    p = config_path()
    if p.exists():
        try:
            saved = json.loads(p.read_text(encoding="utf-8"))
            for k, v in saved.items():
                if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                    cfg[k].update(v)
                else:
                    cfg[k] = v
        except Exception:
            pass
    return cfg


def save_config(cfg: dict) -> None:
    p = config_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def site_url(site: str) -> str:
    # Override only for testing against a local mock server.
    return os.environ.get(f"UITLMS_URL_{site.upper()}", SITES[site]["url"]).rstrip("/")


def keyring_ok() -> bool:
    if keyring is None:
        return False
    try:
        from keyring.backends import fail
        if isinstance(keyring.get_keyring(), fail.Keyring) and os.name == "nt":
            # Inside a PyInstaller .exe the backend auto-discovery can miss;
            # use Windows Credential Manager directly.
            from keyring.backends import Windows as _win
            keyring.set_keyring(_win.WinVaultKeyring())
        return not isinstance(keyring.get_keyring(), fail.Keyring)
    except Exception:
        return True


def load_login(site: str):
    """Return {'token':..., 'username':..., 'fullname':...} or None."""
    if not keyring_ok():
        return None
    try:
        raw = keyring.get_password(KEYRING_SERVICE, site_url(site))
        return json.loads(raw) if raw else None
    except Exception:
        return None


def save_login(site: str, data: dict) -> None:
    if not keyring_ok():
        raise RuntimeError(
            "No secure keychain found on this computer, so the login can't be saved.\n"
            "On Windows, Credential Manager should work out of the box; "
            "try: pip install --upgrade keyring")
    keyring.set_password(KEYRING_SERVICE, site_url(site), json.dumps(data))


def delete_login(site: str) -> None:
    if keyring_ok():
        try:
            keyring.delete_password(KEYRING_SERVICE, site_url(site))
        except Exception:
            pass


# ---- Optional "Remember password" (Windows DPAPI, this PC + this Windows user only)
#
# The password is encrypted with Windows' Data Protection API (the same thing
# Edge/Chrome use for saved passwords). The key is tied to your Windows login
# on this PC, so the file is useless on another computer or another account.
# It's stored in %LOCALAPPDATA% (never synced/roamed) and only used to log in
# again automatically when the LMS token expires.

_DPAPI_ENTROPY = b"uitlms-downloader/v1/local-only"


def password_store_supported() -> bool:
    return os.name == "nt"


def _secret_dir() -> Path:
    base = os.environ.get("UITLMS_SECRET_DIR") or (
        Path(os.environ["LOCALAPPDATA"]) / "uitlms" if os.environ.get("LOCALAPPDATA")
        else app_home())
    return Path(base)


def _secret_file(site: str) -> Path:
    return _secret_dir() / f"password-{site}.dpapi"


def _dpapi(data: bytes, encrypt: bool) -> bytes:  # pragma: no cover (Windows only)
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def blob(b):
        buf = ctypes.create_string_buffer(b, len(b))
        return BLOB(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    fn = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(BLOB), ctypes.c_void_p, ctypes.POINTER(BLOB), ctypes.c_void_p,
                   ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(BLOB)]
    fn.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    inp, _keep1 = blob(data)
    ent, _keep2 = blob(_DPAPI_ENTROPY)
    out = BLOB()
    CRYPTPROTECT_UI_FORBIDDEN = 0x01
    if not fn(ctypes.byref(inp), None, ctypes.byref(ent), None, None,
              CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out)):
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def save_password(site: str, username: str, password: str) -> None:
    if not password_store_supported():
        raise RuntimeError("Remembering the password is only available on Windows.")
    d = _secret_dir()
    d.mkdir(parents=True, exist_ok=True)
    blob = _dpapi(json.dumps({"u": username, "p": password}).encode("utf-8"), True)
    tmp = _secret_file(site).with_suffix(".tmp")
    tmp.write_bytes(blob)
    os.replace(tmp, _secret_file(site))


def load_password(site: str):
    """Return (username, password) or None."""
    f = _secret_file(site)
    if not password_store_supported() or not f.exists():
        return None
    try:
        j = json.loads(_dpapi(f.read_bytes(), False).decode("utf-8"))
        return j["u"], j["p"]
    except Exception:
        return None


def delete_password(site: str) -> None:
    try:
        _secret_file(site).unlink()
    except FileNotFoundError:
        pass


# --------------------------------------------------------------------------
# Moodle web-service client
# --------------------------------------------------------------------------

def _net_error(base: str, ex: Exception) -> Exception:
    host = urlsplit(base).hostname
    if isinstance(ex, requests.exceptions.SSLError):
        hint = ("" if TRUSTSTORE else
                " Install the fix with:  pip install truststore  (or rebuild the .exe).")
        return RuntimeError(f"Couldn't verify the security certificate of {host}." + hint +
                            " If it still fails, open https://" + str(host) +
                            " in Edge once, then try again.")
    if isinstance(ex, (requests.exceptions.ConnectionError, requests.exceptions.Timeout)):
        return RuntimeError(f"Can't reach {host}. Check your internet connection or try later.")
    return ex


class MoodleError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code or ""


def _flatten(prefix, value, out):
    if isinstance(value, dict):
        for k, v in value.items():
            _flatten(f"{prefix}[{k}]" if prefix else k, v, out)
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            _flatten(f"{prefix}[{i}]", v, out)
    else:
        out[prefix] = value


def _check_https(base: str):
    host = urlsplit(base).hostname or ""
    if not base.startswith("https://") and host not in ("localhost", "127.0.0.1"):
        raise RuntimeError(f"Refusing to send credentials over plain HTTP: {base}")


def fetch_token(base: str, username: str, password: str) -> str:
    """Exchange username/password for a Moodle mobile-app token."""
    _check_https(base)
    try:
        r = requests.post(f"{base}/login/token.php",
                          data={"username": username, "password": password,
                                "service": "moodle_mobile_app"}, timeout=30)
    except requests.exceptions.RequestException as ex:
        raise _net_error(base, ex) from None
    r.raise_for_status()
    j = r.json()
    if "token" in j:
        return j["token"]
    code = j.get("errorcode", "")
    if code == "invalidlogin":
        raise MoodleError(code, "Wrong LMS username or password.")
    if code in ("enablewsdescription", "servicenotavailable", "sitemaintenance"):
        raise MoodleError(code, "The LMS refused app logins (" + code + "). "
                          "Use 'Use token instead' with a key from your LMS "
                          "profile > Preferences > Security keys, if available.")
    raise MoodleError(code, j.get("error") or "Login failed.")


class Moodle:
    def __init__(self, base: str, token: str):
        _check_https(base)
        self.base = base.rstrip("/")
        self.token = token
        self.s = requests.Session()
        self.s.headers["User-Agent"] = "UIT-LMS-Downloader/1.0 (personal use)"

    def call(self, fn: str, **params):
        data = {"wstoken": self.token, "wsfunction": fn, "moodlewsrestformat": "json"}
        _flatten("", params, data)
        try:
            r = self.s.post(f"{self.base}/webservice/rest/server.php", data=data, timeout=60)
        except requests.exceptions.RequestException as ex:
            raise _net_error(self.base, ex) from None
        r.raise_for_status()
        j = r.json()
        if isinstance(j, dict) and "exception" in j:
            raise MoodleError(j.get("errorcode"), j.get("message", "Moodle error"))
        return j

    def file_url(self, fileurl: str) -> str:
        """Add the token to a pluginfile URL (never log the result)."""
        if "/webservice/pluginfile.php" not in fileurl:
            fileurl = fileurl.replace("/pluginfile.php", "/webservice/pluginfile.php", 1)
        parts = urlsplit(fileurl)
        q = [(k, v) for k, v in parse_qsl(parts.query) if k != "token"]
        q.append(("token", self.token))
        return urlunsplit(parts._replace(query=urlencode(q)))

    def download(self, fileurl: str, dest: Path) -> str:
        """Stream a file to dest, return its sha256."""
        h = hashlib.sha256()
        with self.s.get(self.file_url(fileurl), stream=True, timeout=120) as r:
            if r.status_code in (401, 403):
                raise MoodleError("forbidden", f"No permission (HTTP {r.status_code})")
            r.raise_for_status()
            ctype = r.headers.get("content-type", "")
            first = True
            with open(dest, "wb") as f:
                for chunk in r.iter_content(1 << 16):
                    if first and ctype.startswith("application/json") and chunk[:1] == b"{":
                        try:
                            j = json.loads(chunk.decode("utf-8", "ignore"))
                            if "errorcode" in j or "exception" in j or "error" in j:
                                raise MoodleError(j.get("errorcode"), j.get("message")
                                                  or j.get("error") or "Download refused")
                        except ValueError:
                            pass
                    first = False
                    f.write(chunk)
                    h.update(chunk)
        return h.hexdigest()


def connect(site: str, log=print):
    """Return (Moodle, site_info) for a site, or None.
    Uses the saved token; if it has expired and a password is remembered,
    logs in again automatically and saves the new token."""
    label = SITES[site]["label"]
    base = site_url(site)
    login = load_login(site)
    if login:
        m = Moodle(base, login["token"])
        try:
            return m, m.call("core_webservice_get_site_info")
        except MoodleError as e:
            if e.code not in ("invalidtoken", "accessexception"):
                raise
            log(f"{label}: login expired.")
    saved = load_password(site)
    if not saved:
        if login:
            log(f"{label}: please log in again.")
        return None
    username, password = saved
    log(f"{label}: logging in again with your remembered password…")
    try:
        tok = fetch_token(base, username, password)
    except MoodleError as e:
        if e.code == "invalidlogin":
            # Don't keep retrying a wrong password (could lock the account).
            delete_password(site)
            log(f"{label}: the remembered password no longer works (did you change it?). "
                "It was deleted. Please log in again.")
            return None
        raise
    finally:
        password = None
    m = Moodle(base, tok)
    info = m.call("core_webservice_get_site_info")
    save_login(site, {"token": tok, "username": info.get("username") or username,
                      "fullname": info.get("fullname", "")})
    return m, info


def has_login(site: str) -> bool:
    return bool(load_login(site) or _secret_file(site).exists())


def clean_url(u: str) -> str:
    """URL without token (safe to store / show)."""
    parts = urlsplit(u)
    q = [(k, v) for k, v in parse_qsl(parts.query) if k != "token"]
    return urlunsplit(parts._replace(query=urlencode(q)))


# --------------------------------------------------------------------------
# Naming helpers
# --------------------------------------------------------------------------

_RESERVED = {"CON", "PRN", "AUX", "NUL", *[f"COM{i}" for i in range(1, 10)],
             *[f"LPT{i}" for i in range(1, 10)]}


def safe_name(name, maxlen=90) -> str:
    name = html.unescape(str(name or ""))
    name = re.sub(r"<[^>]+>", "", name)
    name = re.sub(r"\s*:\s*", " - ", name)
    name = re.sub(r'[<>"/\\|?*\x00-\x1f]', "_", name)
    name = re.sub(r"\s+", " ", name).strip().strip(".").strip()
    if not name:
        name = "_"
    if name.split(".")[0].upper() in _RESERVED:
        name = "_" + name
    if len(name) > maxlen:
        stem, dot, ext = name.rpartition(".")
        if dot and 0 < len(ext) <= 8:
            name = stem[: maxlen - len(ext) - 1].rstrip() + "." + ext
        else:
            name = name[:maxlen].rstrip()
    return name


# UIT course codes: the first digit is the semester, e.g. CST-1401 -> Semester 1,
# CS-1024 -> Semester 1, CST-4105 -> Semester 4.
_SEM_RE = re.compile(r"(?<![A-Za-z])(?:CST|CT|CS)\s*[-_ ]?\s*(\d)\d{2,3}(?!\d)", re.I)


def semester_of(*texts):
    """Return the semester number from a course code/name, or None."""
    for t in texts:
        m = _SEM_RE.search(t or "")
        if m and m.group(1) != "0":
            return int(m.group(1))
    return None


def course_semester(course: dict):
    return semester_of(course.get("shortname"), course.get("fullname"))


def semester_allowed(cfg: dict, sem) -> bool:
    allowed = cfg.get("semesters") or []
    if not allowed:
        return True
    return (sem in allowed) if sem is not None else ("other" in allowed)


def course_folder(course: dict) -> str:
    short = (course.get("shortname") or "").strip()
    full = (course.get("fullname") or "").strip()
    if not short or short == full:
        return safe_name(full or short or f"Course {course.get('id')}", 80)
    if short.lower() in full.lower():
        return safe_name(full, 80)
    return safe_name(f"{short} - {full}", 80)


def week_folder(section: dict) -> str:
    num = int(section.get("section") or 0)
    name = html.unescape(section.get("name") or "").strip()
    if num == 0:
        return "00 General"
    if not name or re.fullmatch(r"(topic|week|section)\s*\d+", name, re.I):
        return f"Week {num:02d}"
    return safe_name(f"{num:02d} {name}", 60)


def categorize(cfg: dict, *texts) -> str:
    cats = cfg["categories"]
    order = [c for c in CATEGORY_ORDER if c in cats]
    order += [c for c in cats if c not in order]
    for text in texts:
        t = (text or "").lower()
        if not t:
            continue
        for cat in order:
            for kw in cats[cat]:
                if re.search(r"(?<![a-z])" + re.escape(kw.lower()) + r"(?![a-z])", t):
                    return cat
    return "Others"


def unique_path(p: Path) -> Path:
    if not p.exists():
        return p
    i = 2
    while True:
        q = p.with_name(f"{p.stem} ({i}){p.suffix}")
        if not q.exists():
            return q
        i += 1


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fmt_time(ts) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else ""


def fmt_size(n) -> str:
    n = n or 0
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


# --------------------------------------------------------------------------
# Local state (SQLite inside <root>/.uitlms/)
# --------------------------------------------------------------------------

SCHEMA = """
CREATE TABLE IF NOT EXISTS files(
  site TEXT, key TEXT, course TEXT, category TEXT, week TEXT, module TEXT,
  filename TEXT, rel_path TEXT, size INTEGER, sha256 TEXT,
  time_created INTEGER, time_modified INTEGER, status TEXT, dup_of TEXT,
  first_seen INTEGER, last_change INTEGER, url TEXT,
  PRIMARY KEY(site, key));
CREATE TABLE IF NOT EXISTS local_hashes(
  rel_path TEXT PRIMARY KEY, sha256 TEXT, size INTEGER, mtime REAL);
CREATE TABLE IF NOT EXISTS assignments(
  site TEXT, cmid INTEGER, course TEXT, name TEXT, opens INTEGER, due INTEGER,
  cutoff INTEGER, url TEXT, PRIMARY KEY(site, cmid));
CREATE TABLE IF NOT EXISTS tests(
  site TEXT, cmid INTEGER, course TEXT, name TEXT, opens INTEGER, closes INTEGER,
  timelimit INTEGER, url TEXT, PRIMARY KEY(site, cmid));
CREATE TABLE IF NOT EXISTS links(
  site TEXT, cmid INTEGER, course TEXT, week TEXT, name TEXT, category TEXT,
  url TEXT, time_modified INTEGER, PRIMARY KEY(site, cmid));
CREATE TABLE IF NOT EXISTS asks(
  site TEXT, key TEXT, reason TEXT, decision TEXT, decided_at INTEGER,
  PRIMARY KEY(site, key));
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, started INTEGER, finished INTEGER,
  summary TEXT);
"""


NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)   # no console flash on Windows
_DB_READY = set()
_DB_LOCK = threading.Lock()


def open_db(root: Path) -> sqlite3.Connection:
    """Open the state database. Setup (folder, hiding it, schema) runs only once
    per folder per run; opening it later is just a cheap sqlite connect."""
    d = root / STATE_DIR
    key = str(d)
    first = key not in _DB_READY
    if first:
        with _DB_LOCK:
            new = not d.exists()
            d.mkdir(parents=True, exist_ok=True)
            if os.name == "nt" and new:
                try:
                    subprocess.run(["attrib", "+h", key], capture_output=True, creationflags=NO_WINDOW)
                except Exception:
                    pass
    db = sqlite3.connect(d / "state.db", timeout=15)
    db.row_factory = sqlite3.Row
    if first:
        db.executescript(SCHEMA)
        _DB_READY.add(key)
    return db


# --------------------------------------------------------------------------
# Sync engine
# --------------------------------------------------------------------------

class Syncer:
    def __init__(self, cfg: dict, log=print, progress=None, stop_flag=None):
        self.cfg = cfg
        self.log = log
        self.progress = progress or (lambda done, total: None)
        self.stop_flag = stop_flag or threading.Event()
        self.root = Path(cfg["root"]).expanduser()
        self.changes = []       # (kind, rel_path, note)
        self.counts = {"new": 0, "updated": 0, "duplicate": 0, "unchanged": 0,
                       "waiting": 0, "skipped": 0, "failed": 0}
        self.news = []          # (category, course, filename, "new"/"updated")
        self.events = []        # (kind, course, name, when) new assignments/tests/links
        self.new_pending = []   # files that newly need the user's OK

    # ---- duplicate index -------------------------------------------------
    def _build_hash_index(self, db):
        self.hash_index = {}
        managed = set()
        for r in db.execute("SELECT rel_path, sha256 FROM files WHERE rel_path IS NOT NULL"):
            managed.add(r["rel_path"])
            if r["sha256"] and (self.root / r["rel_path"]).exists():
                self.hash_index.setdefault(r["sha256"], r["rel_path"])
        # Files already in the folder that this app didn't download
        # (e.g. downloaded by hand earlier).
        scanned = 0
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if d != STATE_DIR]
            for fn in filenames:
                p = Path(dirpath) / fn
                rel = p.relative_to(self.root).as_posix()
                if rel in managed or rel in INDEX_FILES:
                    continue
                try:
                    st = p.stat()
                except OSError:
                    continue
                row = db.execute("SELECT sha256, size, mtime FROM local_hashes WHERE rel_path=?",
                                 (rel,)).fetchone()
                if row and row["size"] == st.st_size and abs(row["mtime"] - st.st_mtime) < 1:
                    h = row["sha256"]
                else:
                    h = sha256_file(p)
                    db.execute("INSERT OR REPLACE INTO local_hashes VALUES(?,?,?,?)",
                               (rel, h, st.st_size, st.st_mtime))
                    scanned += 1
                self.hash_index.setdefault(h, rel)
        db.commit()
        if scanned:
            self.log(f"Checked {scanned} file(s) already in your folder for duplicates.")

    # ---- collecting items from Moodle -----------------------------------
    def _collect(self, m: Moodle, site: str, courses: list, db) -> list:
        items = []
        prefix = SITES[site]["folder"]
        cm_week = {}
        course_dir_by_id = {}
        for c in courses:
            if self.stop_flag.is_set():
                break
            cdir = course_folder(c)
            if prefix:
                cdir = f"{prefix}/{cdir}"
            course_dir_by_id[c["id"]] = cdir
            try:
                sections = m.call("core_course_get_contents", courseid=c["id"])
            except MoodleError as e:
                self.log(f"  ! {c.get('shortname')}: can't read course ({e})")
                continue
            n_before = len(items)
            for sec in sections:
                week = week_folder(sec)
                for mod in sec.get("modules", []) or []:
                    cm_week[mod.get("id")] = (week, sec.get("name") or "")
                    modname = mod.get("modname")
                    modtitle = html.unescape(mod.get("name") or "")
                    if modname == "url":
                        self._save_link(db, site, cdir, week, sec, mod, modtitle)
                        continue
                    if modname in ("assign", "label", "page", "book", "forum", "quiz",
                                   "lti", "h5pactivity", "scorm"):
                        continue
                    for f in mod.get("contents") or []:
                        if f.get("type") != "file" or not f.get("fileurl"):
                            continue
                        fname = f.get("filename") or "file"
                        fpath = (f.get("filepath") or "/").strip("/")
                        sub = []
                        if modname == "folder":
                            sub.append(safe_name(modtitle, 60))
                            sub += [safe_name(x, 60) for x in fpath.split("/") if x]
                        cat = categorize(self.cfg, fname, modtitle, sec.get("name"))
                        items.append({
                            "site": site,
                            "key": f"mod:{mod.get('id')}:{fpath}/{fname}",
                            "course": cdir, "category": cat, "week": week,
                            "sub": sub, "module": modtitle, "filename": fname,
                            "url": f["fileurl"], "size": f.get("filesize") or 0,
                            "tc": f.get("timecreated") or 0,
                            "tm": f.get("timemodified") or 0,
                        })
            self.log(f"  {c.get('shortname') or c.get('fullname')}: "
                     f"{len(items) - n_before} file(s) found")

        # Assignments: attachments + open/due dates
        ids = list(course_dir_by_id)
        if ids and not self.stop_flag.is_set():
            try:
                res = m.call("mod_assign_get_assignments", courseids=ids)
                for c in res.get("courses", []):
                    cdir = course_dir_by_id.get(c.get("id"), "Course")
                    for a in c.get("assignments", []):
                        cmid = a.get("cmid")
                        aname = html.unescape(a.get("name") or "Assignment")
                        week, secname = cm_week.get(cmid, ("00 General", ""))
                        if not db.execute("SELECT 1 FROM assignments WHERE site=? AND cmid=?",
                                          (site, cmid)).fetchone():
                            self.events.append(("Assignments", cdir, aname, a.get("duedate") or 0))
                        db.execute(
                            "INSERT OR REPLACE INTO assignments VALUES(?,?,?,?,?,?,?,?)",
                            (site, cmid, cdir, aname, a.get("allowsubmissionsfromdate") or 0,
                             a.get("duedate") or 0, a.get("cutoffdate") or 0,
                             f"{m.base}/mod/assign/view.php?id={cmid}"))
                        for f in a.get("introattachments", []) or []:
                            fname = f.get("filename") or "file"
                            fpath = (f.get("filepath") or "/").strip("/")
                            items.append({
                                "site": site,
                                "key": f"assign:{cmid}:{fpath}/{fname}",
                                "course": cdir, "category": "Assignments", "week": week,
                                "sub": [safe_name(aname, 60)], "module": aname,
                                "filename": fname, "url": f.get("fileurl", ""),
                                "size": f.get("filesize") or 0,
                                "tc": f.get("timecreated") or 0,
                                "tm": f.get("timemodified") or 0,
                            })
                db.commit()
            except MoodleError as e:
                self.log(f"  ! Couldn't read assignments ({e})")
            # Tests / quizzes: open and close times
            try:
                res = m.call("mod_quiz_get_quizzes_by_courses", courseids=ids)
                for qz in res.get("quizzes", []):
                    cmid = qz.get("coursemodule")
                    cdir = course_dir_by_id.get(qz.get("course"), "Course")
                    qname = html.unescape(qz.get("name") or "Quiz")
                    if not db.execute("SELECT 1 FROM tests WHERE site=? AND cmid=?",
                                      (site, cmid)).fetchone():
                        self.events.append(("Tests", cdir, qname, qz.get("timeclose") or 0))
                    db.execute("INSERT OR REPLACE INTO tests VALUES(?,?,?,?,?,?,?,?)",
                               (site, cmid, cdir, qname, qz.get("timeopen") or 0,
                                qz.get("timeclose") or 0, qz.get("timelimit") or 0,
                                f"{m.base}/mod/quiz/view.php?id={cmid}"))
                db.commit()
            except MoodleError as e:
                self.log(f"  ! Couldn't read tests/quizzes ({e})")
        return items

    def _save_link(self, db, site, cdir, week, sec, mod, modtitle):
        """Web links (often reference books): remember where they came from."""
        contents = mod.get("contents") or [{}]
        url = contents[0].get("fileurl") or mod.get("url") or ""
        if not url:
            return
        cat = categorize(self.cfg, modtitle, url.rsplit("/", 1)[-1], sec.get("name"))
        cmid = mod.get("id")
        if cat == "Reference Books" and not db.execute(
                "SELECT 1 FROM links WHERE site=? AND cmid=?", (site, cmid)).fetchone():
            self.events.append(("Reference Books", cdir, modtitle, 0))
        db.execute("INSERT OR REPLACE INTO links VALUES(?,?,?,?,?,?,?,?)",
                   (site, cmid, cdir, week, modtitle, cat, clean_url(url),
                    contents[0].get("timemodified") or 0))

    # ---- processing one file --------------------------------------------
    # Windows can't handle paths longer than 260 characters (Explorer, Office,
    # os.replace...). Keep every path under this, leaving room for " (2)".
    MAX_PATH_LEN = 235

    def _target(self, it) -> Path:
        course = it["course"].split("/")
        cat, week, sub = it["category"], it["week"], list(it["sub"])
        fname = safe_name(it["filename"], 120)

        def build(c, w, s, f):
            return self.root.joinpath(*c, cat, w, *s) / f

        p = build(course, week, sub, fname)
        if len(str(p)) <= self.MAX_PATH_LEN:
            return p                     # normal case: names unchanged
        # Too long: shorten step by step, keeping it readable.
        for lim in (45, 35, 25, 18):
            w = safe_name(week, lim)
            s = [safe_name(x, lim) for x in sub]
            c = course[:-1] + [safe_name(course[-1], max(lim, 30))]
            p = build(c, w, s, fname)
            if len(str(p)) <= self.MAX_PATH_LEN:
                return p
        if len(s) > 1:                   # collapse nested sub-folders into one
            s = [safe_name(" - ".join(sub), 25)]
            p = build(c, w, s, fname)
        over = len(str(p)) - self.MAX_PATH_LEN
        if over > 0:                     # finally, shorten the file name
            fname = safe_name(fname, max(len(fname) - over, 24))
            p = build(c, w, s, fname)
        return p

    def _process(self, m: Moodle, db, it, tmpdir: Path):
        row = db.execute("SELECT * FROM files WHERE site=? AND key=?",
                         (it["site"], it["key"])).fetchone()
        now = int(time.time())
        same_remote = row and row["time_modified"] == it["tm"] and row["size"] == it["size"]

        if same_remote:
            if row["status"] == "duplicate" and row["dup_of"] and (self.root / row["dup_of"]).exists():
                self.counts["unchanged"] += 1
                return
            if row["rel_path"] and (self.root / row["rel_path"]).exists():
                self.counts["unchanged"] += 1
                return

        reason = self._ask_reason(it)
        if reason:
            a = db.execute("SELECT decision FROM asks WHERE site=? AND key=?",
                           (it["site"], it["key"])).fetchone()
            decision = a["decision"] if a else None
            if decision == "no":
                if not row or row["status"] != "declined":
                    self._save(db, it, None, None, "declined", None, row, now)
                self.counts["skipped"] += 1
                return
            if decision != "yes":
                db.execute("INSERT OR REPLACE INTO asks VALUES(?,?,?,?,?)",
                           (it["site"], it["key"], reason, None, None))
                if not row or row["status"] != "pending":
                    self._save(db, it, None, None, "pending", None, row, now)
                    self.new_pending.append(it)
                    self.log(f"  ? needs your OK ({reason}): {it['filename']}")
                self.counts["waiting"] += 1
                return

        tmp = tmpdir / f"dl_{os.getpid()}_{threading.get_ident()}.part"
        try:
            digest = m.download(it["url"], tmp)
        except Exception as e:
            tmp.unlink(missing_ok=True)
            self.counts["failed"] += 1
            self.log(f"  ! failed: {it['filename']} ({e})")
            return

        # Teacher replaced a file we already have -> overwrite in place.
        if row and row["rel_path"] and (self.root / row["rel_path"]).exists():
            old = self.root / row["rel_path"]
            if digest == row["sha256"]:
                tmp.unlink(missing_ok=True)
                self._touch(old, it)
                self._save(db, it, row["rel_path"], digest, row["status"], None, row, now,
                           changed=False)
                self.counts["unchanged"] += 1
                return
            os.replace(tmp, old)
            self._touch(old, it)
            if self.hash_index.get(row["sha256"]) == row["rel_path"]:
                del self.hash_index[row["sha256"]]
            self.hash_index.setdefault(digest, row["rel_path"])
            self._save(db, it, row["rel_path"], digest, "updated", None, row, now)
            self.counts["updated"] += 1
            self.changes.append(("updated", row["rel_path"], "teacher uploaded a new version"))
            self.news.append((it["category"], it["course"], it["filename"], "updated"))
            self.log(f"  ~ updated: {row['rel_path']}")
            return

        # Exact duplicate of something already in the folder?
        existing = self.hash_index.get(digest)
        if existing and (self.root / existing).exists():
            tmp.unlink(missing_ok=True)
            self._save(db, it, None, digest, "duplicate", existing, row, now)
            self.counts["duplicate"] += 1
            target_rel = self._target(it).relative_to(self.root).as_posix()
            self.changes.append(("duplicate", target_rel, f"same as {existing}"))
            self.log(f"  = duplicate skipped: {it['filename']}  (same as {existing})")
            return

        target = unique_path(self._target(it))
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(tmp, target)
        self._touch(target, it)
        rel = target.relative_to(self.root).as_posix()
        self.hash_index[digest] = rel
        self._save(db, it, rel, digest, "new", None, row, now)
        self.counts["new"] += 1
        self.changes.append(("new", rel, ""))
        self.news.append((it["category"], it["course"], it["filename"], "new"))
        self.log(f"  + {rel}")

    def _ask_reason(self, it):
        """Return why this file needs the user's OK before downloading, or None."""
        ext = Path(it["filename"]).suffix.lower()
        size = it["size"] or 0
        mb = 1024 * 1024
        if ext in EXEC_EXTS:
            return f"program file ({ext}) that can run on your PC"
        if it["category"] == "Reference Books":
            return f"reference book ({fmt_size(size)})"
        zip_mb = self.cfg.get("ask_zip_mb")
        if ext in ARCHIVE_EXTS and zip_mb is not None and size > float(zip_mb) * mb:
            return f"large {ext[1:]} file ({fmt_size(size)})"
        big = float(self.cfg.get("max_file_mb") or 0)
        if big and size > big * mb:
            return f"large file ({fmt_size(size)})"
        return None

    @staticmethod
    def _touch(p: Path, it):
        ts = it["tm"] or it["tc"]
        if ts:
            try:
                os.utime(p, (ts, ts))  # Explorer's "Date modified" = LMS upload time
            except OSError:
                pass

    @staticmethod
    def _save(db, it, rel, digest, status, dup_of, row, now, changed=True):
        first_seen = row["first_seen"] if row else now
        last_change = now if (changed or not row) else row["last_change"]
        db.execute("INSERT OR REPLACE INTO files VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (it["site"], it["key"], it["course"], it["category"], it["week"],
                    it["module"], it["filename"], rel, it["size"], digest, it["tc"],
                    it["tm"], status, dup_of, first_seen, last_change, clean_url(it["url"])))
        db.commit()

    # ---- main entry ------------------------------------------------------
    def run(self, sites=None) -> dict:
        started = int(time.time())
        self.root.mkdir(parents=True, exist_ok=True)
        db = open_db(self.root)
        tmpdir = self.root / STATE_DIR / "tmp"
        tmpdir.mkdir(parents=True, exist_ok=True)
        try:
            self._build_hash_index(db)
            all_items = []
            sites = sites or [s for s in SITES if has_login(s)]
            if not sites:
                self.log("Not logged in to any site yet.")
                return {"error": "not logged in"}
            for site in sites:
                self.log(f"{SITES[site]['label']}: reading your courses…")
                try:
                    conn = connect(site, self.log)
                    if not conn:
                        continue
                    m, info = conn
                    courses = m.call("core_enrol_get_users_courses", userid=info["userid"])
                except Exception as e:
                    self.log(f"{SITES[site]['label']}: error: {e}")
                    continue
                excluded = set(map(str, self.cfg["excluded_courses"].get(site, [])))
                n_all = len(courses)
                courses = [c for c in courses if str(c["id"]) not in excluded
                           and semester_allowed(self.cfg, course_semester(c))]
                if self.cfg.get("semesters"):
                    sems = ", ".join(str(x).title() for x in self.cfg["semesters"])
                    self.log(f"  Semester filter ({sems}): syncing {len(courses)} of {n_all} course(s).")
                all_items += [(m, it) for it in self._collect(m, site, courses, db)]

            total = len(all_items)
            self.log(f"Checking {total} file(s)…")
            for i, (m, it) in enumerate(all_items, 1):
                if self.stop_flag.is_set():
                    self.log("Stopped.")
                    break
                try:
                    self._process(m, db, it, tmpdir)
                except Exception as ex:   # one bad file must not stop the sync
                    self.counts["failed"] += 1
                    self.log(f"  ! failed: {it['filename']} ({ex})")
                    for t in tmpdir.glob("*.part"):
                        t.unlink(missing_ok=True)
                self.progress(i, total)

            summary = dict(self.counts)
            db.execute("INSERT INTO runs(started, finished, summary) VALUES(?,?,?)",
                       (started, int(time.time()),
                        json.dumps({"counts": summary, "changes": self.changes[:500]})))
            db.commit()
            write_index(self.root, db)
            c = self.counts
            self.log(f"Done: {c['new']} new, {c['updated']} updated, "
                     f"{c['duplicate']} duplicates skipped, {c['unchanged']} unchanged, "
                     f"{c['waiting']} waiting for your OK, {c['skipped']} skipped by you, "
                     f"{c['failed']} failed.")
            self._append_log(started)
            if self.cfg.get("notify", True):
                try:
                    notify_summary(self)
                except Exception as ex:
                    self.log(f"(Couldn't show notification: {ex})")
            return summary
        finally:
            db.close()
            shutil.rmtree(tmpdir, ignore_errors=True)

    def _append_log(self, started):
        try:
            with open(self.root / STATE_DIR / "sync-log.txt", "a", encoding="utf-8") as f:
                f.write(f"\n=== {fmt_time(started)} ===\n")
                f.write(json.dumps(self.counts) + "\n")
                for kind, rel, note in self.changes:
                    f.write(f"{kind:9} {rel}" + (f"  ({note})" if note else "") + "\n")
        except OSError:
            pass


# --------------------------------------------------------------------------
# Windows notifications
# --------------------------------------------------------------------------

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


def _short_course(course: str) -> str:
    last = course.split("/")[-1]
    m = re.match(r"[A-Za-z]{2,5}-?\d{3,5}", last)
    return m.group(0) if m else last[:24]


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


# --------------------------------------------------------------------------
# Files waiting for the user's OK
# --------------------------------------------------------------------------

def list_waiting(root: Path) -> list:
    if not (root / STATE_DIR / "state.db").exists():
        return []
    db = open_db(root)
    try:
        return [dict(r) for r in db.execute(
            "SELECT f.site, f.key, f.course, f.category, f.week, f.module, f.filename, "
            "f.size, f.time_created, f.time_modified, a.reason, a.decision "
            "FROM asks a JOIN files f ON f.site=a.site AND f.key=a.key "
            "WHERE f.status IN ('pending','declined') "
            "ORDER BY a.decision IS NOT NULL, f.course, f.category, f.filename")]
    finally:
        db.close()


def set_decisions(root: Path, choices: list) -> int:
    """choices: [(site, key, 'yes'|'no'|None)]. Returns how many were approved."""
    db = open_db(root)
    now = int(time.time())
    try:
        for site, key, d in choices:
            db.execute("UPDATE asks SET decision=?, decided_at=? WHERE site=? AND key=?",
                       (d, now if d else None, site, key))
            db.execute("UPDATE files SET status=? WHERE site=? AND key=?",
                       ("declined" if d == "no" else "pending", site, key))
        db.commit()
        write_index(root, db)
    finally:
        db.close()
    return sum(1 for c in choices if c[2] == "yes")


# --------------------------------------------------------------------------
# index.html
# --------------------------------------------------------------------------

def write_index(root: Path, db) -> Path:
    e = html.escape
    now = int(time.time())
    files = db.execute("SELECT * FROM files ORDER BY course, category, week, filename").fetchall()
    assigns = db.execute("SELECT * FROM assignments ORDER BY due=0, due, course").fetchall()
    tests = db.execute("SELECT * FROM tests ORDER BY closes=0, closes, course").fetchall()
    links = db.execute("SELECT * FROM links ORDER BY category!='Reference Books', course, week").fetchall()
    asks = {(r["site"], r["key"]): r for r in db.execute("SELECT * FROM asks")}
    last = db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()

    def link(rel, text):
        return f'<a href="{e(quote(rel))}">{e(text)}</a>' if rel else e(text)

    rows = []
    for r in files:
        if r["status"] == "duplicate":
            note = f"Duplicate: same as {link(r['dup_of'], r['dup_of'])}"
            name = e(r["filename"])
        elif r["status"] in ("pending", "too_large"):
            a = asks.get((r["site"], r["key"]))
            why = a["reason"] if a else "large file"
            note, name = f"<b>Waiting for your OK</b>: {e(why)}", e(r["filename"])
        elif r["status"] == "declined":
            note, name = "Skipped (you chose not to download)", e(r["filename"])
        else:
            note = "Updated by teacher" if r["status"] == "updated" else ""
            name = link(r["rel_path"], r["filename"])
            if r["rel_path"] and not (root / r["rel_path"]).exists():
                note = "Missing locally (re-downloads on next sync)"
        up = r["time_created"] or r["time_modified"]
        rows.append(
            f'<tr data-site="{e(r["site"])}"><td>{e(r["course"])}</td>'
            f'<td><span class="tag {e(r["category"].lower().replace(" ", "-"))}">{e(r["category"])}</span></td>'
            f'<td>{e(r["week"])}<div class="mut">{e(r["module"] or "")}</div></td><td>{name}</td>'
            f'<td data-v="{up or 0}">{fmt_time(up)}</td>'
            f'<td data-v="{r["time_modified"] or 0}">{fmt_time(r["time_modified"])}</td>'
            f'<td data-v="{r["size"] or 0}">{fmt_size(r["size"])}</td>'
            f'<td>{note}</td></tr>')

    arows = []
    for a in assigns:
        if a["due"] and a["due"] < now:
            state, cls = "Closed", "closed"
        elif a["due"] and a["due"] - now < 3 * 86400:
            state, cls = "Due soon", "soon"
        elif a["opens"] and a["opens"] > now:
            state, cls = "Not open yet", "later"
        else:
            state, cls = "Open", "open"
        arows.append(
            f'<tr><td>{e(a["course"])}</td><td><a href="{e(a["url"])}">{e(a["name"])}</a></td>'
            f'<td data-v="{a["opens"] or 0}">{fmt_time(a["opens"])}</td>'
            f'<td data-v="{a["due"] or 0}">{fmt_time(a["due"]) or "No due date"}</td>'
            f'<td><span class="st {cls}">{state}</span></td></tr>')

    trows = []
    for t in tests:
        if t["closes"] and t["closes"] < now:
            state, cls = "Closed", "closed"
        elif t["opens"] and t["opens"] > now:
            state, cls = ("Opens soon", "soon") if t["opens"] - now < 3 * 86400 else ("Not open yet", "later")
        elif t["closes"] and t["closes"] - now < 3 * 86400:
            state, cls = "Closes soon", "soon"
        else:
            state, cls = "Open", "open"
        limit = f'{t["timelimit"] // 60} min' if t["timelimit"] else ""
        trows.append(
            f'<tr><td>{e(t["course"])}</td><td><a href="{e(t["url"])}">{e(t["name"])}</a></td>'
            f'<td data-v="{t["opens"] or 0}">{fmt_time(t["opens"])}</td>'
            f'<td data-v="{t["closes"] or 0}">{fmt_time(t["closes"]) or "No close date"}</td>'
            f'<td>{limit}</td><td><span class="st {cls}">{state}</span></td></tr>')

    lrows = []
    for l in links:
        lrows.append(
            f'<tr><td>{e(l["course"])}</td><td>{e(l["week"])}</td>'
            f'<td><span class="tag {e(l["category"].lower().replace(" ", "-"))}">{e(l["category"])}</span></td>'
            f'<td><a href="{e(l["url"])}">{e(l["name"])}</a><div class="mut">{e(l["url"])}</div></td></tr>')

    wrows = []
    for r in files:
        if r["status"] in ("pending", "too_large"):
            a = asks.get((r["site"], r["key"]))
            wrows.append(
                f'<tr><td>{e(r["filename"])}</td><td>{e(a["reason"] if a else "large file")}</td>'
                f'<td>{e(r["course"])} › {e(r["week"])} › {e(r["module"] or "")}</td>'
                f'<td data-v="{r["time_created"] or r["time_modified"] or 0}">'
                f'{fmt_time(r["time_created"] or r["time_modified"])}</td>'
                f'<td data-v="{r["size"] or 0}">{fmt_size(r["size"])}</td></tr>')
    waiting = ""
    if wrows:
        waiting = ("<h2 class='warn'>Waiting for your OK</h2><p class='mut'>Open UIT LMS Downloader "
                   "and open the <b>Queue</b> tab to download or skip these.</p>"
                   "<table><thead><tr><th>File</th><th>Why it asks</th><th>Source (course › week › activity)</th>"
                   "<th>Uploaded</th><th>Size</th></tr></thead><tbody>" + "".join(wrows) + "</tbody></table>")

    latest = ""
    if last:
        s = json.loads(last["summary"])
        c = s["counts"]
        items = "".join(
            f"<li><b>{e(k)}</b> {link(rel, rel) if k != 'duplicate' else e(rel)}"
            f"{' — ' + e(n) if n else ''}</li>"
            for k, rel, n in s["changes"] if k in ("new", "updated", "duplicate"))
        latest = (f"<p>Last sync {fmt_time(last['finished'])}: {c.get('new', 0)} new, "
                  f"{c.get('updated', 0)} updated, {c.get('duplicate', 0)} duplicates skipped, "
                  f"{c.get('waiting', 0)} waiting for your OK, {c.get('failed', 0)} failed.</p>" + (f"<ul class='chg'>{items}</ul>" if items else ""))

    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>UIT LMS files</title>
<style>
:root{{--bg:#fafaf8;--fg:#1d1d1b;--mut:#6b6b66;--line:#e4e3de;--acc:#1f5fbf}}
@media (prefers-color-scheme:dark){{:root{{--bg:#191918;--fg:#ecebe6;--mut:#9c9b95;--line:#33322f;--acc:#7aa7ff}}}}
body{{font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--bg);color:var(--fg);margin:0;padding:24px 28px}}
h1{{font-size:20px;margin:0 0 4px}} h2{{font-size:16px;margin:28px 0 8px}}
.mut{{color:var(--mut)}} a{{color:var(--acc);text-decoration:none}} a:hover{{text-decoration:underline}}
input{{font:inherit;padding:6px 10px;border:1px solid var(--line);border-radius:6px;background:transparent;color:inherit;width:280px}}
select{{font:inherit;padding:6px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:inherit}}
table{{border-collapse:collapse;width:100%;margin-top:8px}}
th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}}
th{{cursor:pointer;user-select:none;font-weight:600;white-space:nowrap}} th:hover{{color:var(--acc)}}
td:nth-child(5),td:nth-child(6){{white-space:nowrap;font-variant-numeric:tabular-nums}}
.tag,.st{{font-size:12px;padding:1px 7px;border-radius:10px;border:1px solid var(--line)}}
.lectures{{color:#2b6cb0}} .tutorials{{color:#2f855a}} .assignments{{color:#b7791f}}
.tests{{color:#9b2c9b}} .reference-books{{color:#8a5a2b}} .warn{{color:#c05621}}
.closed{{color:var(--mut)}} .soon{{color:#c53030;font-weight:600}} .open{{color:#2f855a}}
.chg{{max-height:180px;overflow:auto;margin:4px 0;padding-left:20px}}
</style></head><body>
<h1>UIT LMS files</h1>
<div class="mut">Generated {fmt_time(now)} by UIT LMS Downloader {APP_VERSION} · {len(files)} files tracked</div>
{latest}
{waiting}
<h2>Assignments</h2>
<table id="at"><thead><tr><th>Course</th><th>Assignment</th><th>Opens</th><th>Due</th><th>Status</th></tr></thead>
<tbody>{''.join(arows) or '<tr><td colspan=5 class=mut>No assignments yet</td></tr>'}</tbody></table>
<h2>Tests &amp; quizzes</h2>
<table id="tt"><thead><tr><th>Course</th><th>Test / quiz</th><th>Opens</th><th>Closes</th><th>Time limit</th><th>Status</th></tr></thead>
<tbody>{''.join(trows) or '<tr><td colspan=6 class=mut>No tests or quizzes yet</td></tr>'}</tbody></table>
<h2>Files</h2>
<input id="q" placeholder="Search course, file, week…">
<select id="cat"><option value="">All types</option><option>Lectures</option><option>Tutorials</option>
<option>Assignments</option><option>Tests</option><option>Reference Books</option><option>Others</option></select>
<table id="ft"><thead><tr><th>Course</th><th>Type</th><th>Week</th><th>File</th>
<th>Uploaded</th><th>Last changed</th><th>Size</th><th>Note</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<h2>Reference books &amp; links</h2>
<table id="lt"><thead><tr><th>Course</th><th>Week</th><th>Type</th><th>Link (source)</th></tr></thead>
<tbody>{''.join(lrows) or '<tr><td colspan=4 class=mut>No links yet</td></tr>'}</tbody></table>
<script>
function filt(){{var q=document.getElementById('q').value.toLowerCase(),c=document.getElementById('cat').value;
document.querySelectorAll('#ft tbody tr').forEach(function(r){{var t=r.textContent.toLowerCase();
r.style.display=(t.indexOf(q)>=0&&(!c||r.children[1].textContent===c))?'':'none';}});}}
document.getElementById('q').oninput=filt;document.getElementById('cat').onchange=filt;
document.querySelectorAll('table').forEach(function(tb){{tb.querySelectorAll('th').forEach(function(th,i){{
var asc=true;th.onclick=function(){{var b=tb.tBodies[0],rs=[].slice.call(b.rows);
rs.sort(function(x,y){{var a=x.children[i],c=y.children[i];if(!a||!c)return 0;
var va=a.dataset.v,vb=c.dataset.v;var r=(va!==undefined)?(va-vb):a.textContent.localeCompare(c.textContent);
return asc?r:-r;}});asc=!asc;rs.forEach(function(r){{b.appendChild(r);}});}};}});}});
</script>
<p class="mut" style="margin-top:32px">UIT LMS Downloader {APP_VERSION} · Published by {e(PUBLISHER)}, {e(PUBLISHER_ROLE)}</p>
</body></html>"""
    out = root / "index.html"
    out.write_text(page, encoding="utf-8")
    return out


# --------------------------------------------------------------------------
# Daily auto-sync (Windows Task Scheduler)
# --------------------------------------------------------------------------

def _pythonw() -> str:
    exe = Path(sys.executable)
    w = exe.with_name("pythonw.exe")
    return str(w if w.exists() else exe)


def schedule_daily(hhmm: str) -> str:
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", hhmm):
        raise ValueError("Time must be HH:MM, e.g. 20:00")
    script = str(Path(__file__).resolve())
    if getattr(sys, "frozen", False):          # running as the .exe
        launch = f'"{sys.executable}" --auto'
    else:
        launch = f'"{_pythonw()}" "{script}" --auto'
    if os.name == "nt":
        cmd = ["schtasks", "/Create", "/F", "/SC", "DAILY", "/TN", TASK_NAME,
               "/ST", hhmm, "/TR", launch]
        r = subprocess.run(cmd, capture_output=True, text=True, creationflags=NO_WINDOW)
        if r.returncode != 0:
            raise RuntimeError(r.stderr.strip() or r.stdout.strip())
        return f"Daily sync scheduled at {hhmm} (Task Scheduler: '{TASK_NAME}')."
    h, mnt = hhmm.split(":")
    return ("Automatic scheduling is set up for Windows only. Add this line with 'crontab -e':\n"
            f"{int(mnt)} {int(h)} * * * {sys.executable} {script} --auto")


def unschedule_daily() -> str:
    if os.name == "nt":
        subprocess.run(["schtasks", "/Delete", "/F", "/TN", TASK_NAME], capture_output=True,
                       creationflags=NO_WINDOW)
        return "Daily sync turned off."
    return "Remove the uitlms line with 'crontab -e'."


# --------------------------------------------------------------------------
# Desktop window
# --------------------------------------------------------------------------

def _system_theme() -> str:
    if os.name == "nt":
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                               r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
            v, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
            return "light" if v else "dark"
        except Exception:
            pass
    return "light"


def _upload_time(r):
    return r["time_created"] or r["time_modified"] or 0


def dashboard_data(root: Path, semester=None) -> dict:
    """semester: None = all, an int, or "other"."""
    out = {"week": {}, "recent": [], "deadlines": [], "last": None, "waiting": 0, "semesters": set()}
    if not (root / STATE_DIR / "state.db").exists():
        return out
    db = open_db(root)

    def ok(course):
        sem = semester_of(course)
        out["semesters"].add(sem if sem is not None else "other")
        if semester is None:
            return True
        return sem == semester if semester != "other" else sem is None

    try:
        now = int(time.time())
        for r in db.execute(
                "SELECT category, course FROM files "
                "WHERE COALESCE(NULLIF(time_created, 0), time_modified) >= ? "
                "AND status != 'duplicate'", (now - 7 * 86400,)):
            if ok(r["course"]):
                out["week"][r["category"]] = out["week"].get(r["category"], 0) + 1
        for r in db.execute(
                "SELECT site, key, category, course, week, filename, rel_path, status, size, "
                "time_created, time_modified FROM files WHERE status NOT IN ('duplicate', 'declined') "
                "ORDER BY COALESCE(NULLIF(time_created, 0), time_modified) DESC"):
            if ok(r["course"]) and len(out["recent"]) < 80:
                out["recent"].append(dict(r))
        dl = []
        for r in db.execute("SELECT course, name, due AS t, url FROM assignments WHERE due >= ?",
                            (now - 86400,)):
            if ok(r["course"]):
                dl.append(dict(r, kind="Assignment"))
        for r in db.execute("SELECT course, name, closes AS t, url FROM tests WHERE closes >= ?",
                            (now - 86400,)):
            if ok(r["course"]):
                dl.append(dict(r, kind="Test"))
        out["deadlines"] = sorted(dl, key=lambda x: x["t"])[:30]
        last = db.execute("SELECT finished, summary FROM runs ORDER BY id DESC LIMIT 1").fetchone()
        if last:
            out["last"] = (last["finished"], json.loads(last["summary"]).get("counts", {}))
        out["waiting"] = db.execute(
            "SELECT COUNT(*) FROM asks a JOIN files f ON f.site=a.site AND f.key=a.key "
            "WHERE f.status='pending' AND a.decision IS NULL").fetchone()[0]
    finally:
        db.close()
    return out


def friendly_when(ts: int) -> str:
    if not ts:
        return ""
    now = datetime.now()
    d = datetime.fromtimestamp(ts)
    days = (d.date() - now.date()).days
    hm = d.strftime("%H:%M")
    if ts < time.time():
        return f"Closed ({d:%d %b} {hm})"
    if days == 0:
        return f"Today {hm}"
    if days == 1:
        return f"Tomorrow {hm}"
    if days < 7:
        return f"{d:%a} {hm}  (in {days} days)"
    return f"{d:%d %b} {hm}"


def friendly_date(ts: int) -> str:
    if not ts:
        return ""
    d = datetime.fromtimestamp(ts)
    days = (datetime.now().date() - d.date()).days
    if days == 0:
        return f"Today {d:%H:%M}"
    if days == 1:
        return f"Yesterday {d:%H:%M}"
    return d.strftime("%d %b %Y")


def run_gui():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox, simpledialog
    import tkinter.font as tkfont
    import webbrowser

    cfg = load_config()
    q = queue.Queue()
    stop = threading.Event()
    state = {"busy": False, "filter": None, "waiting_rows": {}, "sem_view": None, "courses": [],
             "tab": "home", "dash_dirty": True, "wait_dirty": True, "mode": "light"}

    win = tk.Tk()
    win.title(APP_NAME)
    win.geometry("1180x820")
    win.minsize(1000, 700)

    # ------------------------------------------------------------ theme
    def resolve_mode():
        m = cfg.get("theme", "system")
        return _system_theme() if m == "system" else m

    def apply_theme():
        """UIT-teal copy of the Sun Valley (Windows 11) theme, bundled in uit_theme/."""
        state["mode"] = resolve_mode()
        try:
            if not getattr(win, "_uit_theme", False):
                win.tk.call("source", str(resource_dir() / "uit_theme" / "sv.tcl"))
                win._uit_theme = True
            ttk.Style().theme_use(f"sun-valley-{state['mode']}")
            return True
        except Exception:
            try:
                ttk.Style().theme_use("vista" if os.name == "nt" else "clam")
            except tk.TclError:
                pass
            return False

    def dark_title_bar(w):
        """Windows 10/11: make the title bar match dark mode."""
        if os.name != "nt":
            return
        try:
            import ctypes
            w.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(w.winfo_id())
            val = ctypes.c_int(1 if state["mode"] == "dark" else 0)
            for attr in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (new, old)
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val),
                                                              ctypes.sizeof(val)) == 0:
                    break
        except Exception:
            pass

    has_sv = apply_theme()
    fams = set(tkfont.families())
    family = "Segoe UI" if "Segoe UI" in fams else tkfont.nametofont("TkDefaultFont").actual("family")
    semibold = "Segoe UI Semibold" if "Segoe UI Semibold" in fams else family
    ICON_FONT = next((f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in fams), None)
    ICONS = {"open": "", "folder": "", "calendar": "", "doc": "",
             "warn": ""} if ICON_FONT else \
            {"open": "↗", "folder": "▤", "calendar": "▦", "doc": "▢", "warn": "!"}
    CAT_DARK = {"Lectures": "#4c9aff", "Tutorials": "#3fb950", "Assignments": "#f0883e",
                "Tests": "#bc8cff", "Reference Books": "#d4a72c", "Others": "#9a9a9a"}
    CAT_LIGHT = {"Lectures": "#0b5cad", "Tutorials": "#1a7f37", "Assignments": "#bc4c00",
                 "Tests": "#8250df", "Reference Books": "#8a6100", "Others": "#6e6e6e"}

    def cat_colors():
        return CAT_DARK if state["mode"] == "dark" else CAT_LIGHT

    stl = ttk.Style()

    def palette():
        dark = state["mode"] == "dark"
        return {"bg": "#1c1c1c" if dark else "#fafafa",
                "fg": "#fafafa" if dark else "#1c1c1c",
                "muted": "#9d9d9d" if dark else "#6e6e6e",
                "accent": UIT_TEAL_LIGHT if dark else UIT_TEAL,
                "warn": "#f0a04b" if dark else "#c05621",
                "red": "#ff7b72" if dark else "#cf222e"}

    def define_styles():
        P = palette()
        stl.configure("Title.TLabel", font=(semibold, 20))
        stl.configure("H2.TLabel", font=(semibold, 12))
        stl.configure("Muted.TLabel", foreground=P["muted"])
        stl.configure("Small.TLabel", foreground=P["muted"], font=(family, 9))
        stl.configure("Num.TLabel", font=(semibold, 26))
        stl.configure("Tab.TLabel", font=(family, 11), foreground=P["muted"])
        stl.configure("TabSel.TLabel", font=(semibold, 11), foreground=P["fg"])
        stl.configure("Link.TLabel", foreground=P["accent"])
        stl.configure("Warn.TLabel", foreground=P["warn"], font=(semibold, 10))
        stl.configure("Err.TLabel", foreground=P["red"])
        stl.configure("Empty.TLabel", font=(semibold, 12))
        stl.configure("Icon.TLabel", font=(ICON_FONT or family, 12))
        stl.configure("BigIcon.TLabel", font=(ICON_FONT or family, 30), foreground=P["muted"])
        stl.configure("Treeview", rowheight=31)

    define_styles()
    # Sun Valley ignores foreground colours set on derived label styles, so labels
    # are coloured individually from their style name (and again on theme change).
    ROLE = {"Muted.TLabel": "muted", "Small.TLabel": "muted", "Tab.TLabel": "muted",
            "TabSel.TLabel": "fg", "Link.TLabel": "accent", "Warn.TLabel": "warn",
            "Err.TLabel": "red", "BigIcon.TLabel": "muted"}

    def recolor(w=None):
        P = palette()
        for ch in (w or win).winfo_children():
            if isinstance(ch, ttk.Label):
                role = ROLE.get(str(ch.cget("style")))
                if role:
                    ch.configure(foreground=P[role])
            recolor(ch)

    ACCENT = "Accent.TButton" if has_sv else "TButton"
    CARD = "Card.TFrame" if has_sv else "TFrame"

    def root_dir() -> Path:
        return Path(cfg["root"]).expanduser()

    def open_path(p):
        p = Path(p)
        if not p.exists():
            messagebox.showinfo(APP_NAME, "Nothing there yet. Click Sync now first.")
            return
        if os.name == "nt":
            os.startfile(str(p))  # noqa
        elif sys.platform == "darwin":
            subprocess.run(["open", str(p)])
        else:
            subprocess.run(["xdg-open", str(p)])

    def link(parent, text, cmd, icon=None, style="TLabel"):
        f = ttk.Frame(parent, cursor="hand2")
        parts = []
        if icon:
            parts.append(ttk.Label(f, text=ICONS[icon], style="Icon.TLabel", cursor="hand2"))
        parts.append(ttk.Label(f, text=text, style=style, cursor="hand2"))
        for i, w in enumerate(parts):
            w.pack(side="left", padx=(0, 7) if i == 0 and icon else 0)
        for w in [f] + parts:
            w.bind("<Button-1>", lambda e: cmd())
        return f

    # ------------------------------------------------------------ header
    header = ttk.Frame(win, padding=(32, 22, 32, 6))
    header.pack(fill="x")
    mark = tk.Canvas(header, width=30, height=30, highlightthickness=0, bd=0)
    mark.pack(side="left", padx=(0, 12))
    mark.create_polygon(15, 1, 29, 15, 15, 29, 1, 15, fill=UIT_TEAL, outline="")
    mark.create_rectangle(13, 7, 17, 16, fill=UIT_SILVER, outline="")
    mark.create_polygon(9, 15, 21, 15, 15, 21, fill=UIT_SILVER, outline="")
    ttk.Label(header, text=APP_NAME, style="Title.TLabel").pack(side="left")
    acct_menu = tk.Menu(win, tearoff=False)
    btn_acct = ttk.Menubutton(header, text="Accounts", menu=acct_menu)
    btn_acct.pack(side="right", ipadx=6, ipady=3)
    acct_var = tk.StringVar()
    ttk.Label(header, textvariable=acct_var).pack(side="right", padx=16)

    # ------------------------------------------------------------ tab bar
    tabrow = ttk.Frame(win, padding=(32, 4, 32, 0))
    tabrow.pack(fill="x")
    tabbar = ttk.Frame(tabrow)
    tabbar.pack(side="left")
    sem_view_var = tk.StringVar(value="All semesters")
    sem_view = ttk.Combobox(tabrow, textvariable=sem_view_var, state="readonly", width=16,
                            values=["All semesters"])
    sem_view.pack(side="right")
    ttk.Label(tabrow, text="Semester", style="Muted.TLabel").pack(side="right", padx=8)

    content = ttk.Frame(win, padding=(32, 14, 32, 18))
    content.pack(fill="both", expand=True)
    pages, tabs = {}, {}

    def add_tab(key, text):
        pages[key] = ttk.Frame(content)
        col = ttk.Frame(tabbar)
        col.pack(side="left", padx=(0, 4))
        lbl = ttk.Label(col, text=text, style="Tab.TLabel", padding=(14, 6, 14, 8), cursor="hand2")
        lbl.pack()
        bar = tk.Frame(col, height=3, bd=0, highlightthickness=0)
        bar.pack(fill="x", padx=10)
        lbl.bind("<Button-1>", lambda e: select_tab(key))
        tabs[key] = (lbl, bar)
        return pages[key]

    def paint_tabs():
        P = palette()
        for k, (lbl, bar) in tabs.items():
            sel = k == state["tab"]
            lbl.configure(style="TabSel.TLabel" if sel else "Tab.TLabel",
                          foreground=P["fg"] if sel else P["muted"])
            bar.configure(bg=P["accent"] if sel else P["bg"])

    def select_tab(key):
        for f in pages.values():
            f.pack_forget()
        pages[key].pack(fill="both", expand=True)
        state["tab"] = key
        paint_tabs()
        if key == "home" and state["dash_dirty"]:
            refresh_dashboard()
        elif key == "queue" and state["wait_dirty"]:
            reload_waiting()

    home = add_tab("home", "Home")
    tab_courses = add_tab("courses", "Courses")
    tab_queue = add_tab("queue", "Queue")
    tab_set = add_tab("settings", "Settings")

    # ================================================================ HOME
    sync_card = ttk.Frame(home, style=CARD, padding=(26, 22, 26, 22))
    sync_card.pack(fill="x")
    sync_card.columnconfigure(2, weight=1)
    btn_sync = ttk.Button(sync_card, text="Sync now", style=ACCENT, width=12)
    btn_sync.grid(row=0, column=0, sticky="w", ipady=9)
    btn_stop = ttk.Button(sync_card, text="Stop", width=8)
    btn_stop.grid(row=0, column=1, padx=(10, 0), sticky="w", ipady=9)
    btn_stop.state(["disabled"])
    sinfo = ttk.Frame(sync_card)
    sinfo.grid(row=0, column=2, sticky="we", padx=(22, 10))
    status_var = tk.StringVar(value="Ready")
    last_var = tk.StringVar()
    status_lbl = ttk.Label(sinfo, textvariable=status_var)
    status_lbl.pack(anchor="w")
    ttk.Label(sinfo, textvariable=last_var, style="Muted.TLabel").pack(anchor="w", pady=(3, 0))
    link(sync_card, "Open in browser", lambda: open_path(root_dir() / "index.html"),
         icon="open").grid(row=0, column=3, padx=(10, 22))
    link(sync_card, "Open folder", lambda: open_path(root_dir()), icon="folder").grid(row=0, column=4)
    prog = ttk.Progressbar(sync_card, mode="determinate")
    prog.grid(row=1, column=0, columnspan=3, sticky="we", pady=(18, 0))

    def _shorten_status(_e=None):
        status_lbl.configure(wraplength=max(200, sinfo.winfo_width() - 10))
    sinfo.bind("<Configure>", _shorten_status)

    banner = ttk.Frame(home, style=CARD, padding=(20, 12))
    banner_var = tk.StringVar()
    ttk.Label(banner, text=ICONS["warn"], style="Icon.TLabel", foreground="#f0a04b").pack(side="left", padx=(0, 10))
    ttk.Label(banner, textvariable=banner_var, style="Warn.TLabel").pack(side="left")
    link(banner, "Review in Queue", lambda: select_tab("queue"), style="Link.TLabel").pack(side="right")

    cards = ttk.Frame(home)
    cards.pack(fill="x", pady=(14, 14))
    card_vars, num_labels = {}, {}

    def set_filter(cat):
        state["filter"] = None if state["filter"] == cat else cat
        refresh_dashboard()

    for i, cat in enumerate(["Lectures", "Tutorials", "Assignments", "Tests"]):
        f = ttk.Frame(cards, style=CARD, padding=(26, 20, 26, 18))
        f.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 14, 0))
        cards.columnconfigure(i, weight=1)
        v = tk.StringVar(value="0")
        n = ttk.Label(f, textvariable=v, style="Num.TLabel")
        num_labels[cat] = n
        n.pack(anchor="w")
        t = ttk.Label(f, text=cat)
        t.pack(anchor="w", pady=(2, 6))
        sub = ttk.Label(f, text="Last 7 days", style="Small.TLabel")
        sub.pack(anchor="w")
        for w in (f, n, t, sub):
            w.bind("<Button-1>", lambda e, c=cat: set_filter(c))
            w.configure(cursor="hand2")
        card_vars[cat] = v

    foot = ttk.Frame(home)
    foot.pack(side="bottom", fill="x", pady=(10, 0))
    log_link_var = tk.StringVar(value="Show activity log")
    ttk.Label(foot, text="Double-click a file to open it  •  Double-click a deadline to open it on the LMS",
              style="Muted.TLabel").pack(side="right")
    loglink = ttk.Label(foot, textvariable=log_link_var, style="Link.TLabel", cursor="hand2")
    loglink.pack(side="left")
    logcard = ttk.Frame(home, style=CARD, padding=10)
    logbox = tk.Text(logcard, height=7, wrap="word", relief="flat", borderwidth=0,
                     font=("Consolas", 9) if os.name == "nt" else None)
    lsb = ttk.Scrollbar(logcard, orient="vertical", command=logbox.yview)
    logbox.configure(yscrollcommand=lsb.set)
    logbox.pack(side="left", fill="both", expand=True)
    lsb.pack(side="left", fill="y")

    def toggle_log(_e=None):
        if logcard.winfo_ismapped():
            logcard.pack_forget()
            log_link_var.set("Show activity log")
        else:
            logcard.pack(side="bottom", fill="x", pady=(10, 0), after=foot)
            log_link_var.set("Hide activity log")
    loglink.bind("<Button-1>", toggle_log)

    lower = ttk.Frame(home)
    lower.pack(fill="both", expand=True)
    lower.columnconfigure(0, weight=1, uniform="half")
    lower.columnconfigure(1, weight=1, uniform="half")
    lower.rowconfigure(0, weight=1)

    rcard = ttk.Frame(lower, style=CARD, padding=(22, 18, 22, 16))
    rcard.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
    dcard = ttk.Frame(lower, style=CARD, padding=(22, 18, 22, 16))
    dcard.grid(row=0, column=1, sticky="nsew", padx=(7, 0))

    recent_title = tk.StringVar(value="Recent uploads")
    rhead = ttk.Frame(rcard)
    rhead.pack(fill="x", pady=(0, 8))
    ttk.Label(rhead, textvariable=recent_title, style="H2.TLabel").pack(side="left")
    clear_filter = link(rhead, "Show all types", lambda: set_filter(state["filter"]), style="Link.TLabel")
    link(rcard, "View all uploads", lambda: open_path(root_dir() / "index.html"),
         style="Link.TLabel").pack(side="bottom", anchor="w", pady=(10, 0))
    rbox = ttk.Frame(rcard)
    rbox.pack(fill="both", expand=True)
    rt = ttk.Treeview(rbox, columns=("type", "course", "file", "up"), show="headings", selectmode="browse")
    for c, w, t in (("type", 105, "Type"), ("course", 85, "Course"), ("file", 200, "File"),
                    ("up", 100, "Uploaded")):
        rt.heading(c, text=t, anchor="w")
        rt.column(c, width=w, anchor="w", stretch=(c == "file"))
    rsb = ttk.Scrollbar(rbox, orient="vertical", command=rt.yview)
    rt.configure(yscrollcommand=rsb.set)
    rt.pack(side="left", fill="both", expand=True)
    rsb.pack(side="left", fill="y")

    ttk.Label(dcard, text="Upcoming deadlines", style="H2.TLabel").pack(anchor="w", pady=(0, 8))
    dbox = ttk.Frame(dcard)
    dbox.pack(fill="both", expand=True)
    dt = ttk.Treeview(dbox, columns=("when", "what"), show="headings", selectmode="browse")
    dt.heading("when", text="When", anchor="w")
    dt.heading("what", text="What", anchor="w")
    dt.column("when", width=150, anchor="w", stretch=False)
    dt.column("what", width=220, anchor="w")
    dsb = ttk.Scrollbar(dbox, orient="vertical", command=dt.yview)
    dt.configure(yscrollcommand=dsb.set)
    dt.pack(side="left", fill="both", expand=True)
    dsb.pack(side="left", fill="y")

    def empty_state(parent, icon, title, subtitle):
        f = ttk.Frame(parent)
        ttk.Label(f, text=ICONS[icon], style="BigIcon.TLabel").pack(pady=(0, 10))
        ttk.Label(f, text=title, style="Empty.TLabel").pack()
        ttk.Label(f, text=subtitle, style="Muted.TLabel").pack(pady=(4, 0))
        return f

    d_empty = empty_state(dbox, "calendar", "No upcoming deadlines", "You're all caught up!")
    r_empty = empty_state(rbox, "doc", "No files yet", "Click Sync now to download your courses.")

    def paint_tags():
        P = palette()
        for cat, col in cat_colors().items():
            rt.tag_configure(cat, foreground=col)
            if cat in num_labels:
                num_labels[cat].configure(foreground=col)
        rt.tag_configure("pending", foreground=P["warn"])
        dt.tag_configure("soon", foreground=P["red"])
        dt.tag_configure("closed", foreground=P["muted"])
    paint_tags()

    recent_keys, deadline_urls = {}, {}

    # ---- background DB reads so the window never freezes
    def bg(query, apply):
        def run():
            try:
                res = query()
            except Exception as ex:
                res = ex
            q.put(("call", lambda: apply(res)))
        threading.Thread(target=run, daemon=True).start()

    def refresh_dashboard():
        state["dash_dirty"] = False
        root, sem = root_dir(), state["sem_view"]
        bg(lambda: dashboard_data(root, sem), apply_dashboard)

    def apply_dashboard(d):
        if isinstance(d, Exception):
            status_var.set(f"Couldn't read the download folder: {d}")
            return
        for cat, v in card_vars.items():
            v.set(str(d["week"].get(cat, 0)))
        sems = sorted(x for x in d["semesters"] if x != "other")
        sem_view.configure(values=["All semesters"] + [f"Semester {x}" for x in sems]
                           + (["Other courses"] if "other" in d["semesters"] else []))
        flt = state["filter"]
        recent_title.set(f"Recent uploads · {flt}" if flt else "Recent uploads")
        if flt:
            clear_filter.pack(side="right")
        else:
            clear_filter.pack_forget()
        rt.delete(*rt.get_children())
        recent_keys.clear()
        for r in d["recent"]:
            if flt and r["category"] != flt:
                continue
            name = r["filename"] + ("   (waiting in Queue)" if r["status"] == "pending" else "")
            iid = rt.insert("", "end", values=(r["category"], _short_course(r["course"]), name,
                                               friendly_date(_upload_time(r))),
                            tags=("pending" if r["status"] == "pending" else r["category"],))
            recent_keys[iid] = r
        if rt.get_children():
            r_empty.place_forget()
        else:
            r_empty.place(relx=0.5, rely=0.55, anchor="center")
        dt.delete(*dt.get_children())
        deadline_urls.clear()
        now = time.time()
        for x in d["deadlines"]:
            tag = "closed" if x["t"] < now else ("soon" if x["t"] - now < 3 * 86400 else "")
            iid = dt.insert("", "end", values=(friendly_when(x["t"]),
                                               f'{x["kind"]}: {_short_course(x["course"])} · {x["name"]}'),
                            tags=(tag,))
            deadline_urls[iid] = x["url"]
        if dt.get_children():
            d_empty.place_forget()
        else:
            d_empty.place(relx=0.5, rely=0.55, anchor="center")
        if d["last"]:
            when, c = d["last"]
            last_var.set(f"Last sync {friendly_date(when)}  ·  {c.get('new', 0)} new, "
                         f"{c.get('updated', 0)} updated"
                         + (f"  ·  auto-sync daily at {cfg.get('auto_time')}" if cfg.get("auto_sync") else ""))
        else:
            last_var.set("Not synced yet")
        n = d["waiting"]
        tabs["queue"][0].configure(text=f"Queue ({n})" if n else "Queue")
        if n:
            banner_var.set(f"{_plural(n, 'file')} waiting for your OK (exe, reference book or big zip)")
            banner.pack(fill="x", pady=(14, 0), after=sync_card)
        else:
            banner.pack_forget()

    def on_sem_view(_e=None):
        v = sem_view_var.get()
        state["sem_view"] = None if v == "All semesters" else ("other" if v == "Other courses"
                                                               else int(v.split()[-1]))
        refresh_dashboard()
    sem_view.bind("<<ComboboxSelected>>", on_sem_view)

    def open_recent(_e=None):
        sel = rt.selection()
        r = recent_keys.get(sel[0]) if sel else None
        if not r:
            return
        if r["status"] == "pending":
            select_tab("queue")
        elif r["rel_path"]:
            open_path(root_dir() / r["rel_path"])

    def open_deadline(_e=None):
        sel = dt.selection()
        if sel and deadline_urls.get(sel[0]):
            webbrowser.open(deadline_urls[sel[0]])

    rt.bind("<Double-1>", open_recent)
    rt.bind("<Return>", open_recent)
    dt.bind("<Double-1>", open_deadline)

    # ================================================================ COURSES
    ccard = ttk.Frame(tab_courses, style=CARD, padding=(24, 20))
    ccard.pack(fill="both", expand=True)
    ttk.Label(ccard, text="Courses to sync", style="H2.TLabel").pack(anchor="w")
    ttk.Label(ccard, style="Muted.TLabel",
              text="Tick the semesters you want. Click a row's box to include or exclude a single course. "
                   "New courses are included automatically.").pack(anchor="w", pady=(3, 12))
    semf = ttk.Frame(ccard)
    semf.pack(fill="x", pady=(0, 12))
    ttk.Label(semf, text="Semesters:").pack(side="left")
    sem_boxes = ttk.Frame(semf)
    sem_boxes.pack(side="left", padx=10)
    ttk.Label(semf, style="Muted.TLabel", text="(1st digit of the code: CST-4105 = Sem 4)").pack(side="left")
    sem_vars = {}

    cbar = ttk.Frame(ccard)
    cbar.pack(fill="x", pady=(0, 10))
    btn_reload = ttk.Button(cbar, text="Reload courses")
    btn_reload.pack(side="left")
    ctree = ttk.Treeview(ccard, columns=("sync", "sem", "site", "code", "name"), show="headings")
    for c, w, t in (("sync", 60, "Sync"), ("sem", 100, "Semester"), ("site", 110, "Site"),
                    ("code", 150, "Code"), ("name", 480, "Course")):
        ctree.heading(c, text=t, anchor="center" if c == "sync" else "w")
        ctree.column(c, width=w, anchor="center" if c == "sync" else "w", stretch=(c == "name"))
    ctree.pack(fill="both", expand=True)
    ctree.tag_configure("semoff", foreground="#8a8a8a")
    ttk.Label(ccard, style="Muted.TLabel",
              text="Grey rows belong to a semester you unticked; they're skipped.").pack(anchor="w", pady=(8, 0))
    ON, OFF = "☑", "☐"

    def paint_courses():
        ctree.delete(*ctree.get_children())
        for site, c in sorted(state["courses"], key=lambda sc: (course_semester(sc[1]) or 99,
                                                                sc[1].get("shortname", ""))):
            ex = set(map(str, cfg["excluded_courses"].get(site, [])))
            sem = course_semester(c)
            ctree.insert("", "end", iid=f"{site}:{c['id']}", values=(
                OFF if str(c["id"]) in ex else ON, f"Semester {sem}" if sem else "Other",
                SITES[site]["label"], c.get("shortname", ""), html.unescape(c.get("fullname", ""))),
                tags=(() if semester_allowed(cfg, sem) else ("semoff",)))

    def save_semesters():
        chosen = [k for k, v in sem_vars.items() if v.get()]
        cfg["semesters"] = [] if len(chosen) == len(sem_vars) else chosen
        save_config(cfg)
        paint_courses()

    def build_semester_boxes():
        for w in sem_boxes.winfo_children():
            w.destroy()
        sem_vars.clear()
        found = {course_semester(c) for _, c in state["courses"]}
        keys = sorted(x for x in found if x is not None) + (["other"] if None in found else [])
        for k in keys:
            v = tk.BooleanVar(value=semester_allowed(cfg, None if k == "other" else k))
            sem_vars[k] = v
            ttk.Checkbutton(sem_boxes, text=("Other" if k == "other" else f"Semester {k}"),
                            variable=v, command=save_semesters).pack(side="left", padx=(0, 12))

    def set_course(iid, include):
        site, cid = iid.split(":", 1)
        ex = set(map(str, cfg["excluded_courses"].setdefault(site, [])))
        ex.discard(cid) if include else ex.add(cid)
        cfg["excluded_courses"][site] = sorted(ex)
        ctree.set(iid, "sync", ON if include else OFF)

    def toggle_course(iid):
        if iid:
            set_course(iid, ctree.set(iid, "sync") != ON)
            save_config(cfg)

    def on_course_click(e):
        iid = ctree.identify_row(e.y)
        if iid and ctree.identify_column(e.x) == "#1":
            toggle_course(iid)
            return "break"

    def all_courses(flag):
        for iid in ctree.get_children():
            set_course(iid, flag)
        save_config(cfg)

    ctree.bind("<Button-1>", on_course_click)
    ctree.bind("<Double-1>", lambda e: toggle_course(ctree.identify_row(e.y)))
    ctree.bind("<space>", lambda e: [toggle_course(i) for i in ctree.selection()])
    ttk.Button(cbar, text="Include all", command=lambda: all_courses(True)).pack(side="left", padx=8)
    ttk.Button(cbar, text="Exclude all", command=lambda: all_courses(False)).pack(side="left")

    # ================================================================ QUEUE
    qcard = ttk.Frame(tab_queue, style=CARD, padding=(24, 20))
    qcard.pack(fill="both", expand=True)
    ttk.Label(qcard, text="Files waiting for your OK", style="H2.TLabel").pack(anchor="w")
    ttk.Label(qcard, style="Muted.TLabel", wraplength=1000, justify="left",
              text="Program files (.exe…), reference books, big zips and very large files aren't downloaded "
                   "automatically. Select rows, choose Download or Skip, then Save. Your choice is remembered."
              ).pack(anchor="w", pady=(3, 12))
    wbar = ttk.Frame(qcard)
    wbar.pack(side="bottom", fill="x", pady=(12, 0))
    wbox = ttk.Frame(qcard)
    wbox.pack(fill="both", expand=True)
    wtree = ttk.Treeview(wbox, columns=("choice", "file", "reason", "source", "up", "size"),
                         show="headings", selectmode="extended")
    for c, w, t in (("choice", 95, "Choice"), ("file", 220, "File"), ("reason", 230, "Why it asks"),
                    ("source", 320, "Source (course › week › activity)"), ("up", 110, "Uploaded"),
                    ("size", 75, "Size")):
        wtree.heading(c, text=t, anchor="w")
        wtree.column(c, width=w, anchor="w", stretch=(c in ("file", "source")))
    wtree.pack(fill="both", expand=True)
    wtree.tag_configure("yes", foreground="#3fb950")
    wtree.tag_configure("no", foreground="#8a8a8a")
    w_empty = empty_state(wbox, "doc", "Nothing waiting", "Files that need your OK will show up here.")
    LABEL = {None: "Ask later", "yes": "Download", "no": "Skip"}

    def reload_waiting():
        state["wait_dirty"] = False
        root = root_dir()
        bg(lambda: list_waiting(root), apply_waiting)

    def apply_waiting(rows):
        if isinstance(rows, Exception):
            return
        wtree.delete(*wtree.get_children())
        state["waiting_rows"].clear()
        for r in rows:
            src = " › ".join(x for x in (r["course"].split("/")[-1], r["week"], r["module"]) if x)
            iid = wtree.insert("", "end", values=(
                LABEL[r["decision"]], r["filename"], r["reason"], src,
                friendly_date(r["time_created"] or r["time_modified"]), fmt_size(r["size"])),
                tags=(r["decision"] or "",))
            state["waiting_rows"][iid] = [r["site"], r["key"], r["decision"]]
        if rows:
            w_empty.place_forget()
        else:
            w_empty.place(relx=0.5, rely=0.5, anchor="center")

    def choose(d):
        for iid in (wtree.selection() or wtree.get_children()):
            state["waiting_rows"][iid][2] = d
            wtree.set(iid, "choice", LABEL[d])
            wtree.item(iid, tags=(d or "",))

    def cycle_choice(e):
        iid = wtree.identify_row(e.y)
        if iid:
            wtree.selection_set(iid)
            choose({None: "yes", "yes": "no", "no": None}[state["waiting_rows"][iid][2]])

    wtree.bind("<Double-1>", cycle_choice)
    ttk.Button(wbar, text="Download", command=lambda: choose("yes")).pack(side="left")
    ttk.Button(wbar, text="Skip", command=lambda: choose("no")).pack(side="left", padx=8)
    ttk.Button(wbar, text="Ask later", command=lambda: choose(None)).pack(side="left")
    ttk.Label(wbar, text="Applies to the selected rows (or all rows if none are selected)",
              style="Muted.TLabel").pack(side="left", padx=12)
    btn_wsave = ttk.Button(wbar, text="Save & download", style=ACCENT)
    btn_wsave.pack(side="right", ipady=4)

    def save_waiting():
        if not state["waiting_rows"]:
            return
        root, choices = root_dir(), [tuple(v) for v in state["waiting_rows"].values()]

        def done(n_yes):
            state["wait_dirty"] = state["dash_dirty"] = True
            reload_waiting()
            if isinstance(n_yes, int) and n_yes:
                select_tab("home")
                sync_now(note=f"Downloading {n_yes} approved file(s)…")
            else:
                refresh_dashboard()
        bg(lambda: set_decisions(root, choices), done)

    btn_wsave["command"] = save_waiting

    # ================================================================ SETTINGS
    sgrid = ttk.Frame(tab_set)
    sgrid.pack(fill="both", expand=True)
    sgrid.columnconfigure(0, weight=1, uniform="s")
    sgrid.columnconfigure(1, weight=1, uniform="s")

    def section(r, c, title, colspan=1):
        f = ttk.Frame(sgrid, style=CARD, padding=(22, 16))
        f.grid(row=r, column=c, columnspan=colspan, sticky="nsew",
               padx=(0 if c == 0 else 7, 0 if c + colspan == 2 else 7), pady=(0, 14))
        ttk.Label(f, text=title, style="H2.TLabel").pack(anchor="w", pady=(0, 10))
        return f

    acc_box = section(0, 0, "Accounts")
    acc_rows = {}
    for s in SITES:
        row = ttk.Frame(acc_box)
        row.pack(fill="x", pady=3)
        ttk.Label(row, text=SITES[s]["label"], width=13).pack(side="left")
        v = tk.StringVar()
        ttk.Label(row, textvariable=v, style="Muted.TLabel").pack(side="left", fill="x", expand=True)
        b = ttk.Button(row, width=9)
        b.pack(side="right")
        acc_rows[s] = (v, b)

    fbox = section(0, 1, "Download folder")
    root_var = tk.StringVar(value=cfg["root"])
    ttk.Entry(fbox, textvariable=root_var).pack(fill="x")
    fb = ttk.Frame(fbox)
    fb.pack(fill="x", pady=(8, 0))

    def browse():
        d = filedialog.askdirectory(initialdir=root_var.get() or str(Path.home()))
        if d:
            root_var.set(str(Path(d)))
            cfg["root"] = root_var.get()
            save_config(cfg)
            state["dash_dirty"] = state["wait_dirty"] = True
            refresh_dashboard()

    ttk.Button(fb, text="Change…", command=browse).pack(side="left")
    ttk.Button(fb, text="Open", command=lambda: open_path(root_dir())).pack(side="left", padx=8)

    sbox = section(1, 0, "Automatic sync")
    auto_var = tk.BooleanVar(value=cfg.get("auto_sync", False))
    time_var = tk.StringVar(value=cfg.get("auto_time", "20:00"))
    sr = ttk.Frame(sbox)
    sr.pack(fill="x")
    ttk.Checkbutton(sr, text="Sync every day at", variable=auto_var).pack(side="left")
    ttk.Entry(sr, textvariable=time_var, width=7).pack(side="left", padx=6)
    ttk.Label(sr, text="(24-hour)", style="Muted.TLabel").pack(side="left")
    btn_apply = ttk.Button(sbox, text="Save schedule")
    btn_apply.pack(anchor="w", pady=(10, 0))

    nbox = section(1, 1, "Notifications")
    notify_var = tk.BooleanVar(value=cfg.get("notify", True))
    zip_var = tk.StringVar(value=f'{cfg.get("ask_zip_mb", 30):g}')
    big_var = tk.StringVar(value=f'{cfg.get("max_file_mb", 300):g}')

    def save_settings(*_):
        cfg["notify"] = bool(notify_var.get())
        for key, var in (("ask_zip_mb", zip_var), ("max_file_mb", big_var)):
            try:
                cfg[key] = max(0.0, float(var.get()))
            except ValueError:
                pass
        cfg["root"] = root_var.get().strip() or DEFAULT_CONFIG["root"]
        save_config(cfg)

    ttk.Checkbutton(nbox, text="Notify me about new lectures, tutorials, assignments and tests",
                    variable=notify_var, command=save_settings).pack(anchor="w")
    btn_test = ttk.Button(nbox, text="Send test notification")
    btn_test.pack(anchor="w", pady=(10, 0))

    abox = section(2, 0, "Ask before downloading")
    ag = ttk.Frame(abox)
    ag.pack(fill="x")
    ttk.Label(ag, text="Zip / rar files bigger than").grid(row=0, column=0, sticky="w")
    e1 = ttk.Entry(ag, textvariable=zip_var, width=7)
    e1.grid(row=0, column=1, padx=6)
    ttk.Label(ag, text="MB").grid(row=0, column=2, sticky="w")
    ttk.Label(ag, text="Any file bigger than").grid(row=1, column=0, sticky="w", pady=(6, 0))
    e2 = ttk.Entry(ag, textvariable=big_var, width=7)
    e2.grid(row=1, column=1, padx=6, pady=(6, 0))
    ttk.Label(ag, text="MB").grid(row=1, column=2, sticky="w", pady=(6, 0))
    ttk.Label(abox, text="Program files (.exe, .msi, .bat…) and reference books always ask.",
              style="Muted.TLabel").pack(anchor="w", pady=(8, 0))
    for ent in (e1, e2):
        ent.bind("<FocusOut>", save_settings)
        ent.bind("<Return>", save_settings)

    tbox = section(2, 1, "Appearance")
    theme_var = tk.StringVar(value={"system": "Same as Windows", "light": "Light", "dark": "Dark"}
                             .get(cfg.get("theme", "system"), "Same as Windows"))
    tcombo = ttk.Combobox(tbox, textvariable=theme_var, state="readonly", width=18,
                          values=["Same as Windows", "Light", "Dark"])
    tcombo.pack(anchor="w")

    about = section(3, 0, "About", colspan=2)
    ttk.Label(about, text=f"{APP_NAME} {APP_VERSION}  ·  Publisher: {PUBLISHER}, {PUBLISHER_ROLE}").pack(anchor="w")
    ttk.Label(about, style="Muted.TLabel",
              text="Runs only on this PC. Talks only to lms.uit.edu.mm and lms-archive.uit.edu.mm.").pack(anchor="w", pady=(3, 0))

    def style_text():
        P = palette()
        logbox.configure(bg=P["bg"], fg=P["fg"], insertbackground=P["fg"])
        mark.configure(bg=P["bg"])

    def change_theme(_e=None):
        cfg["theme"] = {"Same as Windows": "system", "Light": "light", "Dark": "dark"}[theme_var.get()]
        save_config(cfg)
        apply_theme()
        define_styles()
        paint_tabs()
        paint_tags()
        style_text()
        recolor()
        dark_title_bar(win)

    tcombo.bind("<<ComboboxSelected>>", change_theme)

    # ================================================================ queue & threads
    def log(msg):
        q.put(("log", msg))

    def set_busy(on):
        state["busy"] = on
        for b in (btn_sync, btn_reload, btn_wsave):
            b.state(["disabled"] if on else ["!disabled"])
        for _, b in acc_rows.values():
            b.state(["disabled"] if on else ["!disabled"])
        btn_stop.state(["!disabled"] if on else ["disabled"])
        if not on:
            prog["value"] = 0

    def pump():
        n = 0
        try:
            while n < 400:                  # stay responsive even when the log is busy
                kind, val = q.get_nowait()
                n += 1
                if kind == "log":
                    logbox.insert("end", val + "\n")
                    if int(logbox.index("end-1c").split(".")[0]) > 3000:
                        logbox.delete("1.0", "1000.0")
                    logbox.see("end")
                    line = val.strip()
                    if line:
                        status_var.set(line[2:].strip() if line[:2] in ("+ ", "~ ", "= ", "? ", "! ", "- ")
                                       else line)
                elif kind == "prog":
                    done, total = val
                    prog["maximum"] = max(total, 1)
                    prog["value"] = done
                elif kind == "busy":
                    set_busy(val)
                elif kind == "courses":
                    state["courses"] = val
                    build_semester_boxes()
                    paint_courses()
                elif kind == "call":
                    val()
        except queue.Empty:
            pass
        win.after(80, pump)

    def in_thread(fn):
        def wrapper():
            q.put(("busy", True))
            try:
                fn()
            except Exception as ex:
                log(f"Error: {ex}")
                if os.environ.get("UITLMS_DEBUG"):
                    log(traceback.format_exc())
            finally:
                q.put(("busy", False))
        threading.Thread(target=wrapper, daemon=True).start()

    # ================================================================ accounts
    def refresh_accounts():
        names = []
        acct_menu.delete(0, "end")
        for s, (v, b) in acc_rows.items():
            lg = load_login(s)
            remembered = load_password(s) is not None
            if lg or remembered:
                who = (lg or {}).get("username") or "saved login"
                v.set(f"Logged in as {who}" + ("  ·  password remembered" if remembered else ""))
                b.configure(text="Log out", command=lambda s=s: logout(s))
                acct_menu.add_command(label=f"{SITES[s]['label']}: log out ({who})",
                                      command=lambda s=s: logout(s))
                names.append((who, SITES[s]["label"]))
            else:
                v.set("Not logged in")
                b.configure(text="Log in", command=lambda s=s: open_login(s))
                acct_menu.add_command(label=f"{SITES[s]['label']}: log in…",
                                      command=lambda s=s: open_login(s))
        acct_menu.add_separator()
        acct_menu.add_command(label="Settings", command=lambda: select_tab("settings"))
        if names:
            who, site = names[0]
            acct_var.set(f"{who}  •  {site}" + (f" (+{len(names) - 1})" if len(names) > 1 else ""))
        else:
            acct_var.set("Not logged in")

    def logout(site):
        if not messagebox.askyesno(APP_NAME, f"Log out of {SITES[site]['label']}?\n\n"
                                   "This deletes the saved token and remembered password."):
            return
        delete_login(site)
        delete_password(site)
        log(f"Logged out of {SITES[site]['label']}.")
        refresh_accounts()
        in_thread(load_courses)

    def open_login(site="lms"):
        dlg = tk.Toplevel(win)
        dlg.title("Log in")
        dlg.transient(win)
        dlg.resizable(False, False)
        frm = ttk.Frame(dlg, padding=28)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="Log in to UIT LMS", style="Title.TLabel").grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Label(frm, text="Use the same username and password as on lms.uit.edu.mm",
                  style="Muted.TLabel").grid(row=1, column=0, columnspan=3, sticky="w", pady=(2, 16))
        site_var = tk.StringVar(value=site)
        sf = ttk.Frame(frm)
        sf.grid(row=2, column=0, columnspan=3, sticky="w", pady=(0, 12))
        ttk.Radiobutton(sf, text="UIT LMS (this year)", value="lms", variable=site_var).pack(side="left")
        ttk.Radiobutton(sf, text="LMS Archive (old semesters)", value="archive",
                        variable=site_var).pack(side="left", padx=14)
        ttk.Label(frm, text="Username").grid(row=3, column=0, sticky="w")
        user_var = tk.StringVar(value=(load_login(site) or {}).get("username", ""))
        ue = ttk.Entry(frm, textvariable=user_var, width=38)
        ue.grid(row=4, column=0, columnspan=3, sticky="we", pady=(3, 12))
        ttk.Label(frm, text="Password").grid(row=5, column=0, sticky="w")
        pe = ttk.Entry(frm, show="•", width=30)
        pe.grid(row=6, column=0, columnspan=2, sticky="we", pady=(3, 12))
        show = tk.BooleanVar(value=False)
        ttk.Checkbutton(frm, text="Show", variable=show,
                        command=lambda: pe.configure(show="" if show.get() else "•")).grid(
            row=6, column=2, sticky="w", padx=(8, 0))
        remember_var = tk.BooleanVar(value=password_store_supported())
        cb = ttk.Checkbutton(frm, text="Remember password on this PC (encrypted)", variable=remember_var)
        cb.grid(row=7, column=0, columnspan=3, sticky="w")
        if not password_store_supported():
            cb.state(["disabled"])
        ttk.Label(frm, style="Muted.TLabel", wraplength=400, justify="left",
                  text="Encrypted with Windows DPAPI: only your Windows account on this PC can read it. "
                       "Lets daily sync log in again when the session expires.").grid(
            row=8, column=0, columnspan=3, sticky="w", pady=(3, 10))
        err_var = tk.StringVar()
        ttk.Label(frm, textvariable=err_var, style="Err.TLabel", wraplength=400).grid(
            row=9, column=0, columnspan=3, sticky="w")
        bf = ttk.Frame(frm)
        bf.grid(row=10, column=0, columnspan=3, sticky="we", pady=(14, 0))
        btn_tok = ttk.Button(bf, text="Use a token instead")
        btn_tok.pack(side="left")
        btn_go = ttk.Button(bf, text="Log in", style=ACCENT, width=12)
        btn_go.pack(side="right", ipady=3)
        ttk.Button(bf, text="Cancel", command=dlg.destroy).pack(side="right", padx=8)

        def finish(s, info):
            if dlg.winfo_exists():
                dlg.destroy()
            log(f"Logged in to {SITES[s]['label']} as {info.get('fullname') or info.get('username')}.")
            refresh_accounts()
            in_thread(load_courses)

        def fail(msg):
            if dlg.winfo_exists():
                err_var.set(msg)
                btn_go.state(["!disabled"])
                btn_tok.state(["!disabled"])

        def go(token=None):
            s = site_var.get()
            username = user_var.get().strip()
            password = pe.get()
            pe.delete(0, "end")
            if token is None and (not username or not password):
                err_var.set("Enter your username and password.")
                return
            remember = bool(remember_var.get()) and token is None
            err_var.set("Logging in…")
            btn_go.state(["disabled"])
            btn_tok.state(["disabled"])

            def work():
                nonlocal password
                try:
                    base = site_url(s)
                    try:
                        tok = token or fetch_token(base, username, password)
                        if remember:
                            save_password(s, username, password)
                        elif token is None:
                            delete_password(s)
                    finally:
                        password = None
                    info = Moodle(base, tok).call("core_webservice_get_site_info")
                    save_login(s, {"token": tok, "username": info.get("username") or username,
                                   "fullname": info.get("fullname", "")})
                    q.put(("call", lambda: finish(s, info)))
                except Exception as ex:
                    q.put(("call", lambda m=str(ex): fail(m)))
            threading.Thread(target=work, daemon=True).start()

        def use_token():
            tok = simpledialog.askstring(APP_NAME, "Paste your Moodle mobile web-service token:",
                                         show="•", parent=dlg)
            if tok and tok.strip():
                go(token=tok.strip())

        btn_go["command"] = go
        btn_tok["command"] = use_token
        pe.bind("<Return>", lambda e: go())
        ue.bind("<Return>", lambda e: pe.focus_set())
        dlg.update_idletasks()
        x = win.winfo_rootx() + (win.winfo_width() - dlg.winfo_width()) // 2
        y = win.winfo_rooty() + (win.winfo_height() - dlg.winfo_height()) // 3
        dlg.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        recolor(dlg)
        dark_title_bar(dlg)
        dlg.grab_set()
        (pe if user_var.get() else ue).focus_set()

    # ================================================================ actions
    def load_courses():
        rows = []
        for s in SITES:
            if not has_login(s):
                continue
            try:
                conn = connect(s, log)
                if not conn:
                    continue
                m, info = conn
                cs = m.call("core_enrol_get_users_courses", userid=info["userid"])
                rows += [(s, c) for c in cs]
                log(f"{SITES[s]['label']}: {len(cs)} course(s).")
            except Exception as e:
                log(f"{SITES[s]['label']}: {e}")
        q.put(("courses", rows))
        q.put(("call", refresh_accounts))

    def sync_now(note=None):
        if state["busy"]:
            return
        if not any(has_login(s) for s in SITES):
            open_login("lms")
            return
        save_settings()
        stop.clear()
        if note:
            log(note)

        def work():
            sy = Syncer(cfg, log=log, progress=lambda d, t: q.put(("prog", (d, t))), stop_flag=stop)
            sy.run()

            def after():
                state["dash_dirty"] = state["wait_dirty"] = True
                refresh_dashboard()
                refresh_accounts()
                if sy.new_pending:
                    select_tab("queue")
                elif state["tab"] == "queue":
                    reload_waiting()
            q.put(("call", after))
        in_thread(work)

    def apply_auto():
        try:
            cfg["auto_time"] = time_var.get().strip()
            if auto_var.get():
                msg = schedule_daily(cfg["auto_time"])
                cfg["auto_sync"] = True
            else:
                msg = unschedule_daily()
                cfg["auto_sync"] = False
            save_settings()
            log(msg)
            messagebox.showinfo(APP_NAME, msg)
            state["dash_dirty"] = True
        except Exception as ex:
            messagebox.showerror(APP_NAME, str(ex))

    def test_notification():
        save_settings()
        try:
            if notify("UIT LMS Downloader", "Notifications are working.",
                      "You'll see one like this when new tutorials are uploaded."):
                messagebox.showinfo(APP_NAME, "Test notification sent.\n\nIf nothing appeared, check Windows "
                                    "Settings › System › Notifications (and Do not disturb).")
            else:
                messagebox.showinfo(APP_NAME, "Notifications are only available on Windows.")
        except Exception as ex:
            messagebox.showerror(APP_NAME, f"Couldn't show a notification:\n{ex}")

    btn_sync["command"] = sync_now
    btn_stop["command"] = stop.set
    btn_reload["command"] = lambda: in_thread(load_courses)
    btn_apply["command"] = apply_auto
    btn_test["command"] = test_notification

    # ================================================================ start
    try:
        _icon = tk.PhotoImage(file=str(resource_dir() / "app_icon.png"))
        win.iconphoto(True, _icon)
        win._icon = _icon
    except Exception:
        pass
    style_text()
    recolor()
    dark_title_bar(win)
    if not keyring_ok():
        log("Warning: no secure keychain available, logins can't be saved.")
    refresh_accounts()
    select_tab("home")
    reload_waiting()
    if any(has_login(s) for s in SITES):
        in_thread(load_courses)
    else:
        win.after(400, lambda: open_login("lms"))
    win.after(80, pump)
    win.mainloop()


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------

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

    run_gui()
    return 0


if __name__ == "__main__":
    sys.exit(main())
