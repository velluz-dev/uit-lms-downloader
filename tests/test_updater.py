"""The update check, verified download and exe swap (no network: get is faked)."""

import hashlib
import os
from pathlib import Path

import pytest
import requests

from uitlms.constants import APP_VERSION
from uitlms.updater import (
    API_URL,
    Release,
    UpdateError,
    cleanup_old,
    download_update,
    expected_sha256,
    folder_writable,
    is_newer,
    latest_release,
    parse_version,
    relaunch,
    swap_in,
)

EXE_URL = "https://github.com/velluz-dev/uit-lms-downloader/releases/download/v1.0.7/UIT-LMS-Downloader.exe"
SUMS_URL = "https://github.com/velluz-dev/uit-lms-downloader/releases/download/v1.0.7/SHA256SUMS.txt"
PAGE = "https://github.com/velluz-dev/uit-lms-downloader/releases/tag/v1.0.7"
REL = Release("1.0.7", PAGE, EXE_URL, SUMS_URL)
NEW = b"new exe"


class Resp:
    def __init__(self, status=200, data=None, body=b"", drop=False):
        self.status_code, self._data, self._body, self._drop = status, data, body, drop
        self.headers = {"content-length": str(len(body))}

    @property
    def text(self):
        return self._body.decode()

    def json(self):
        if isinstance(self._data, Exception):
            raise self._data
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def iter_content(self, chunk_size=1):
        yield self._body[:3]
        if self._drop:
            raise requests.ConnectionError("connection reset")
        yield self._body[3:]

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeGet:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, url, **kw):
        self.calls.append((url, kw.get("headers") or {}))
        r = self.routes[url]
        if isinstance(r, Exception):
            raise r
        return r


def release_json(assets=("UIT-LMS-Downloader.exe", "SHA256SUMS.txt")):
    urls = {"UIT-LMS-Downloader.exe": EXE_URL, "SHA256SUMS.txt": SUMS_URL}
    return {"tag_name": "v1.0.7", "html_url": PAGE, "draft": False, "prerelease": False,
            "assets": [{"name": n, "browser_download_url": urls[n]} for n in assets]}


def sums(data=NEW):
    return f"{hashlib.sha256(data).hexdigest()}  UIT-LMS-Downloader.exe\nabc  uitlms-1.0.7.tar.gz\n".encode()


def downloads(exe=NEW, sum_body=None, drop=False):
    return FakeGet({EXE_URL: Resp(body=exe, drop=drop), SUMS_URL: Resp(body=sum_body or sums())})


@pytest.fixture
def exe(tmp_path):
    p = tmp_path / "UIT LMS Downloader.exe"
    p.write_bytes(b"old")
    return p


def test_version_comparison():
    assert parse_version("v1.0.10") == (1, 0, 10)
    assert parse_version("nightly") is None
    assert is_newer("1.0.10", "1.0.9") and is_newer("v1.1", "1.0.9")
    assert not is_newer("1.0.6", "1.0.6") and not is_newer("1.0.5", "1.0.6")
    assert not is_newer("nightly", "1.0.6") and not is_newer("", "1.0.6")


def test_latest_release_reads_github():
    get = FakeGet({API_URL: Resp(data=release_json())})
    assert latest_release(get=get) == REL
    url, headers = get.calls[0]
    assert url == API_URL
    assert headers["User-Agent"] == f"uit-lms-downloader/{APP_VERSION}"


def test_latest_release_ignores_bad_answers():
    answers = [Resp(status=403, data={"message": "rate limit"}), Resp(status=404, data={}),
               Resp(data=ValueError("not json")), Resp(data=release_json(assets=("SHA256SUMS.txt",))),
               Resp(data={"tag_name": "nightly", "assets": []}), requests.ConnectionError("offline")]
    for answer in answers:
        assert latest_release(get=FakeGet({API_URL: answer})) is None


def test_expected_sha256():
    text = "aa11  uitlms-1.0.7.tar.gz\nBB22  UIT-LMS-Downloader.exe\n"
    assert expected_sha256(text, "UIT-LMS-Downloader.exe") == "bb22"
    assert expected_sha256("BB22 *UIT-LMS-Downloader.exe\n", "UIT-LMS-Downloader.exe") == "bb22"
    assert expected_sha256(text, "missing.exe") is None


def test_download_verifies_and_returns_new_file(exe):
    seen = []
    new = download_update(REL, exe, get=downloads(), progress=lambda d, t: seen.append((d, t)))
    assert new == exe.with_name("UIT LMS Downloader.exe.new")
    assert new.read_bytes() == NEW and exe.read_bytes() == b"old"
    assert seen[-1] == (len(NEW), len(NEW))


def test_download_rejects_wrong_checksum(exe):
    with pytest.raises(UpdateError):
        download_update(REL, exe, get=downloads(sum_body=sums(b"something else")))
    assert not exe.with_name(exe.name + ".new").exists() and exe.read_bytes() == b"old"


def test_download_without_checksum_line_is_rejected(exe):
    with pytest.raises(UpdateError):
        download_update(REL, exe, get=downloads(sum_body=b"abc  other.whl\n"))
    assert not exe.with_name(exe.name + ".new").exists()


def test_download_failure_leaves_nothing_behind(exe):
    with pytest.raises(UpdateError):
        download_update(REL, exe, get=downloads(drop=True))
    assert not exe.with_name(exe.name + ".new").exists() and exe.read_bytes() == b"old"


def test_download_overwrites_stale_new_file(exe):
    exe.with_name(exe.name + ".new").write_bytes(b"junk from last time")
    assert download_update(REL, exe, get=downloads()).read_bytes() == NEW


def test_swap_in_replaces_and_keeps_old(exe):
    new = exe.with_name(exe.name + ".new")
    new.write_bytes(NEW)
    swap_in(exe, new)
    assert exe.read_bytes() == NEW and exe.with_name(exe.name + ".old").read_bytes() == b"old"
    assert not new.exists()


def test_swap_in_replaces_a_leftover_old(exe):
    exe.with_name(exe.name + ".old").write_bytes(b"older")
    new = exe.with_name(exe.name + ".new")
    new.write_bytes(NEW)
    swap_in(exe, new)
    assert exe.read_bytes() == NEW and exe.with_name(exe.name + ".old").read_bytes() == b"old"


def test_swap_in_puts_old_back_when_second_rename_fails(exe, monkeypatch):
    new = exe.with_name(exe.name + ".new")
    new.write_bytes(NEW)
    real = os.replace

    def flaky(src, dst):
        if Path(src) == new:
            raise PermissionError("in use")
        return real(src, dst)
    monkeypatch.setattr(os, "replace", flaky)
    with pytest.raises(UpdateError):
        swap_in(exe, new)
    assert exe.read_bytes() == b"old"


def test_cleanup_old_removes_leftover(exe):
    old = exe.with_name(exe.name + ".old")
    old.write_bytes(b"old")
    cleanup_old(exe)
    assert not old.exists()
    cleanup_old(exe)                                   # nothing there: fine


def test_cleanup_old_ignores_locked_file(exe, monkeypatch):
    exe.with_name(exe.name + ".old").write_bytes(b"old")

    def locked(self, missing_ok=False):
        raise PermissionError("still running")
    monkeypatch.setattr(Path, "unlink", locked)
    cleanup_old(exe)


def test_relaunch_resets_pyinstaller_environment(exe):
    seen = {}
    relaunch(exe, popen=lambda args, **kw: seen.update(args=args, **kw))
    assert seen["args"] == [str(exe)]
    assert seen["env"]["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


def test_folder_writable(tmp_path):
    assert folder_writable(tmp_path)
    assert not folder_writable(tmp_path / "missing")
