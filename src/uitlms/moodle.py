"""Moodle web-service client: login, API calls, file URLs."""

import hashlib
import json
import sys
from pathlib import Path
from urllib.parse import parse_qsl
from urllib.parse import urlencode
from urllib.parse import urlsplit
from urllib.parse import urlunsplit

from .config import site_url
from .constants import SITES
from .credentials import (
    _secret_file,
    delete_password,
    load_login,
    load_password,
    save_login,
)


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


USER_AGENT = "UIT-LMS-Downloader/1.0 (personal use)"
MAINTENANCE = ("sitemaintenance", "upgraderunning")


class SiteUnreachable(RuntimeError):
    """The site can't be used right now: no connection, no answer, down or in maintenance.
    Nothing is wrong with the login or the files, so it's worth trying again later."""


def _net_error(base: str, ex: Exception) -> Exception:
    """What went wrong, without the address: a file's address carries the login token."""
    host = urlsplit(base).hostname
    if isinstance(ex, requests.exceptions.SSLError):
        hint = ("" if TRUSTSTORE else
                " Install the fix with:  pip install truststore  (or rebuild the .exe).")
        return SiteUnreachable(f"Couldn't verify the security certificate of {host}." + hint +
                               " If it still fails, open https://" + str(host) +
                               " in Edge once, then try again.")
    if isinstance(ex, (requests.exceptions.ConnectionError, requests.exceptions.Timeout,
                       requests.exceptions.ChunkedEncodingError)):
        return SiteUnreachable(f"Can't reach {host}. Check your internet connection or try later.")
    return RuntimeError(f"Couldn't read from {host} ({type(ex).__name__}).")


def _check_status(base: str, r):
    host = urlsplit(base).hostname
    if r.status_code >= 500:
        raise SiteUnreachable(f"{host} has a problem right now (HTTP {r.status_code}). "
                              "Try again later.")
    if r.status_code >= 400:
        raise RuntimeError(f"{host} refused the request (HTTP {r.status_code}).")


def _read_json(base: str, r):
    """The LMS's answer, once it's clear that the LMS itself gave one."""
    _check_status(base, r)
    host = urlsplit(base).hostname
    try:
        j = r.json()
    except ValueError:
        raise SiteUnreachable(f"{host} sent a web page instead of data. Try again later.") from None
    if isinstance(j, dict) and j.get("errorcode") in MAINTENANCE:
        raise SiteUnreachable(f"{host} is down for maintenance. Try again later.")
    return j


def reachable(site: str) -> bool:
    """One short request: does the site answer at all? Nothing is logged in or downloaded."""
    try:
        r = requests.get(f"{site_url(site)}/login/token.php", timeout=(5, 10),
                         headers={"User-Agent": USER_AGENT})
        return r.status_code < 500
    except requests.exceptions.RequestException:
        return False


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
    j = _read_json(base, r)
    if "token" in j:
        return j["token"]
    code = j.get("errorcode", "")
    if code == "invalidlogin":
        raise MoodleError(code, "Wrong LMS username or password.")
    if code in ("enablewsdescription", "servicenotavailable"):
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
        self.s.headers["User-Agent"] = USER_AGENT

    def call(self, fn: str, **params):
        data = {"wstoken": self.token, "wsfunction": fn, "moodlewsrestformat": "json"}
        _flatten("", params, data)
        try:
            r = self.s.post(f"{self.base}/webservice/rest/server.php", data=data, timeout=60)
        except requests.exceptions.RequestException as ex:
            raise _net_error(self.base, ex) from None
        j = _read_json(self.base, r)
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
        try:
            return self._stream(self.file_url(fileurl), dest)
        except requests.exceptions.RequestException as ex:
            raise _net_error(self.base, ex) from None

    def _stream(self, url: str, dest: Path) -> str:
        h = hashlib.sha256()
        with self.s.get(url, stream=True, timeout=120) as r:
            if r.status_code in (401, 403):
                raise MoodleError("forbidden", f"No permission (HTTP {r.status_code})")
            _check_status(self.base, r)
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
