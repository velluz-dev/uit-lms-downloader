"""One sync, or one move of files, at a time per download folder.

The window, the daily check and `--sync` can all run at once, and would delete each other's
unfinished downloads. Whoever works in the folder holds a lock on .uitlms/sync.lock. The
operating system frees it when the program ends, even after a crash."""

import errno
import os
import time
from contextlib import contextmanager
from pathlib import Path

from .constants import STATE_DIR

STEP = 0.5                    # seconds between looks while waiting
TAKEN = (errno.EACCES, errno.EAGAIN, errno.EDEADLK)


class SyncBusy(RuntimeError):
    """Something else is syncing or moving files in this folder."""


if os.name == "nt":
    import msvcrt

    def _lock(fd):
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

    def _unlock(fd):
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _lock(fd):
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(fd):
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextmanager
def sync_lock(root, on_wait=None, stop=None):
    """Hold the folder's lock. If it's taken: raise SyncBusy at once, or with on_wait call it
    once and wait for our turn (SyncBusy only if the stop event is set meanwhile)."""
    path = Path(root) / STATE_DIR / "sync.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT)
    try:
        held = _take(fd, on_wait, stop)
        try:
            yield
        finally:
            if held:
                _unlock(fd)
    finally:
        os.close(fd)


def _take(fd, on_wait, stop) -> bool:
    told = False
    while True:
        try:
            _lock(fd)
            return True
        except OSError as e:
            if e.errno not in TAKEN:
                return False          # this drive can't lock files: work without, as before
        if on_wait is None or (stop is not None and stop.is_set()):
            raise SyncBusy("Something else is syncing or moving files in this folder right now.")
        if not told:
            told = True
            on_wait()
        time.sleep(STEP)
