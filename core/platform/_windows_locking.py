# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""_windows_locking.py: the Windows implementation of locking.py, msvcrt.locking on a permanent lock file.

The protocol (the same meaning as the POSIX flock):
- The lock file is created once, exclusively (CREATE_NEW), with the private-state descriptor applied at creation,
  and never deleted or replaced by the plugin; an existing one is opened through the handle-based walk and must meet
  the private policy (_windows_safe_open). Its descriptor is not inheritable (O_NOINHERIT)
- Every participant seeks to offset 0 and locks one byte. msvcrt.locking's blocking mode gives up after ten
  one-second retries, so the layer uses the non-blocking mode (LK_NBLCK) in its own wait loop with the caller's
  timeout; timeout None waits at most MAX_WAIT_SECONDS (below)
- The byte is unlocked before the file closes ("regions should be locked only briefly and should be unlocked
  before closing a file", docs.python.org/3/library/msvcrt.html, msvcrt.locking, read 2026-12-02)
- Only contention is waited on: a region another descriptor holds, which msvcrt.locking reports through the C
  runtime's errno as EACCES ("Locking violation (file already locked or unlocked)") or EDEADLOCK ("Locking
  violation", learn.microsoft.com/cpp/c-runtime-library/reference/locking, read 2026-12-07), and the Win32 lock
  and sharing violations (ERROR_LOCK_VIOLATION, ERROR_SHARING_VIOLATION) when an error carries a winerror. Any
  other error (EBADF, EINVAL, a volume that refuses byte-range locks) is raised at once, with or without a
  timeout. The C runtime also maps an access-denied error to EACCES, the value a held region gets, so such an
  error cannot be told from contention and is waited on as contention
- Every wait is bounded. timeout None, which on POSIX blocks until the holder releases (flock), waits here at most
  MAX_WAIT_SECONDS: an access-denied EACCES that never clears would otherwise be retried for ever. 30 seconds is
  far longer than any holder in the plugin keeps a lock (a state read-modify-write, one gate record, one attached
  file), so a live holder is waited out, and short enough that a permanent denial ends as a readable error inside
  a hook's run rather than a hang. A caller's own timeout is used as given
- A wait that ends unacquired raises LockTimeout naming the lock file, how long it waited and, for EACCES, that
  the C runtime reports a held lock and a denied access alike; the caller fails closed. A lock held by a process
  that ends is released by Windows when its handles close
"""

import contextlib
import errno
import os
import time

from . import LockTimeout
from . import _windows_safe_open as safe

POLL_SECONDS = 0.05
MAX_WAIT_SECONDS = 30.0
ERROR_SHARING_VIOLATION = 32
ERROR_LOCK_VIOLATION = 33
# The errno values msvcrt.locking sets for a region that is already locked. EDEADLOCK is the MSVC name (36, the
# value of EDEADLK there); hosts whose errno module lacks the name use EDEADLK, so the module imports everywhere.
CONTENTION_ERRNOS = frozenset({errno.EACCES, getattr(errno, "EDEADLOCK", errno.EDEADLK)})
CONTENTION_WINERRORS = frozenset({ERROR_SHARING_VIOLATION, ERROR_LOCK_VIOLATION})


def timeout_message(path, waited, exc):
    """The LockTimeout text for a wait of `waited` seconds that ended on `exc` (module docstring)."""
    text = f"{path}: the lock was not acquired within {waited:g} seconds"
    if getattr(exc, "winerror", None) is None and exc.errno == errno.EACCES:
        return text + ("; another process holds it, or access to the lock file is denied (the C runtime reports "
                       "both as EACCES)")
    return text + "; another process holds it"


def contention(exc):
    """Whether an OSError from msvcrt.locking means another holder has the region (retry), not a failure."""
    winerror = getattr(exc, "winerror", None)
    if winerror is not None:
        return winerror in CONTENTION_WINERRORS
    return exc.errno in CONTENTION_ERRNOS


@contextlib.contextmanager
def exclusive(path, timeout=None):
    import msvcrt
    fh = safe.open_lock_file(path)
    try:
        fd = fh.fileno()
        wait = MAX_WAIT_SECONDS if timeout is None else timeout
        limit = time.monotonic() + wait
        while True:
            os.lseek(fd, 0, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                break
            except OSError as exc:
                if not contention(exc):
                    raise
                if time.monotonic() > limit:
                    raise LockTimeout(timeout_message(path, wait, exc)) from exc
                time.sleep(POLL_SECONDS)
        try:
            yield
        finally:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    finally:
        fh.close()
