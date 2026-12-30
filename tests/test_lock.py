import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import uitlms.lock as lockmod
from uitlms.lock import SyncBusy, sync_lock

SRC = str(Path(lockmod.__file__).resolve().parents[1])


def test_second_one_is_refused_and_freed_after(tmp_path):
    with sync_lock(tmp_path):
        with pytest.raises(SyncBusy):
            with sync_lock(tmp_path):
                pytest.fail("two at once")
    with pytest.raises(ValueError):
        with sync_lock(tmp_path):                          # free again, also after an error
            raise ValueError
    with sync_lock(tmp_path):
        pass


def test_lock_of_a_killed_process_is_free(tmp_path):
    code = ("import sys, time; sys.path.insert(0, sys.argv[1])\n"
            "from pathlib import Path; from uitlms.lock import sync_lock\n"
            "with sync_lock(Path(sys.argv[2])):\n"
            "    print('locked', flush=True); time.sleep(60)\n")
    p = subprocess.Popen([sys.executable, "-c", code, SRC, str(tmp_path)],
                         stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "locked"
        with pytest.raises(SyncBusy):
            with sync_lock(tmp_path):
                pytest.fail("two at once")
    finally:
        p.kill()
        p.communicate()
    with sync_lock(tmp_path, on_wait=lambda: None):        # Windows may take a moment to free it
        pass


def test_waits_its_turn(tmp_path, monkeypatch):
    monkeypatch.setattr(lockmod, "STEP", 0.01)
    said, order = [], []
    held, release = threading.Event(), threading.Event()

    def first():
        with sync_lock(tmp_path):
            held.set()
            release.wait(10)
            order.append("first")
    t = threading.Thread(target=first)
    t.start()
    held.wait(10)
    threading.Timer(0.1, release.set).start()
    with sync_lock(tmp_path, on_wait=lambda: said.append("waiting")):
        order.append("second")
    t.join()
    assert order == ["first", "second"] and said == ["waiting"]     # told once


def test_stop_ends_the_wait(tmp_path):
    stop = threading.Event()
    with sync_lock(tmp_path):
        t0 = time.time()
        with pytest.raises(SyncBusy):
            with sync_lock(tmp_path, on_wait=stop.set, stop=stop):
                pytest.fail("two at once")
        assert time.time() - t0 < 2


def test_drive_without_locks(tmp_path, monkeypatch):
    """Some network and cloud drives can't lock files: sync there as before, without a lock."""
    def refuse(*a):
        raise OSError(22, "Invalid argument")
    monkeypatch.setattr(lockmod, "_lock", refuse)
    with sync_lock(tmp_path):
        pass
