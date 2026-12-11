# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""_posix_locking.py: the POSIX implementation of locking.py, flock(2) on a permanent lock file.

The lock file is opened, created 0600 when missing, without following a link and without blocking (O_NOFOLLOW,
O_NONBLOCK: a FIFO swapped in fails instead of hanging), then checked on the descriptor: a regular file of this
user, writable by no one else, with one link (the advisory cache's lock check). The lock is taken with LOCK_NB in a
wait loop until the timeout, as the advisory cache's refresh lock waits, or blocking when timeout is None, as the
gate's and the isolation hook's state transactions wait. It is released before the descriptor closes.
"""

import contextlib
import errno
import os
import stat
import time

from . import LockTimeout, Refused

POLL_SECONDS = 0.05


def _checked_fd(path):
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | \
        getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(path, flags, 0o600)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise Refused(f"{path} is a symbolic link") from exc
        raise
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid() or st.st_mode & 0o022 or st.st_nlink != 1:
            raise Refused(f"{path} is not a regular lock file of this user with one link, writable by no one else")
    except BaseException:
        os.close(fd)
        raise
    return fd


@contextlib.contextmanager
def exclusive(path, timeout=None):
    import fcntl  # here, not at the top: importing the package must load nothing platform-specific
    fd = _checked_fd(path)
    try:
        if timeout is None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        else:
            limit = time.monotonic() + timeout
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError as exc:
                    if exc.errno not in (errno.EWOULDBLOCK, errno.EAGAIN, errno.EACCES):
                        raise
                    if time.monotonic() > limit:
                        raise LockTimeout(f"{path} is locked by another process") from exc
                    time.sleep(POLL_SECONDS)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
