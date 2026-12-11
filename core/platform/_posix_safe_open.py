# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""_posix_safe_open.py: the POSIX implementation of safe_open.py, a walk through directory descriptors.

Every component below the root is opened relative to the descriptor of the one before it and never followed when it
is a link (O_NOFOLLOW, O_DIRECTORY), so the object reached lies under the root whatever a concurrent writer swaps
in between a check and the open (the IaC scan's open_dirs and read_inside, the timing log's descriptor walk). The
file itself is opened without following a link and without blocking (a FIFO swapped in fails at once), and fstat
on the open descriptor must show a regular file. A link anywhere is ELOOP or ENOTDIR from the kernel, raised here
as Refused.

kernel_path(fd) is the path the kernel gives an open descriptor: fcntl F_GETPATH on macOS (which also names a
firmlinked /System/Volumes/Data/<path> by its <path>), the /proc/self/fd/<fd> link on Linux, None elsewhere.
"""

import contextlib
import errno
import os
import stat
import sys

from . import Refused

DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
LINK_ERRNOS = (errno.ELOOP, errno.ENOTDIR, errno.EMLINK)


def open_dirs(directory, parts, create=False):
    """A descriptor of directory/parts[0]/.../parts[-1], each component opened relative to the one before it and
    never followed when it is a link. `create` makes a missing component (0700). Refused when a component is a link
    or not a directory; OSError otherwise."""
    fd = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0))
    try:
        for part in parts:
            if create:
                with contextlib.suppress(FileExistsError):
                    os.mkdir(part, 0o700, dir_fd=fd)
            try:
                nxt = os.open(part, DIR_FLAGS, dir_fd=fd)
            except OSError as exc:
                if exc.errno in LINK_ERRNOS:
                    raise Refused(f"{part} below {directory} is a link or not a directory") from exc
                raise
            os.close(fd)
            fd = nxt
    except BaseException:
        os.close(fd)
        raise
    return fd


def open_below(root, components, mode, create_dirs=False):
    parent = open_dirs(root, components[:-1], create=create_dirs)
    leaf = components[-1]
    nofollow = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        try:
            if mode == "xb":
                fd = os.open(leaf, os.O_RDWR | os.O_CREAT | os.O_EXCL | nofollow, 0o600, dir_fd=parent)
            else:
                access = os.O_RDONLY if mode == "rb" else os.O_RDWR
                fd = os.open(leaf, access | nofollow | getattr(os, "O_NONBLOCK", 0), dir_fd=parent)
        except OSError as exc:
            if exc.errno in LINK_ERRNOS:
                raise Refused(f"{os.path.join(root, *components)} is a link") from exc
            raise
    finally:
        os.close(parent)
    # From here the descriptor is owned by this block until a file object takes it: every failure closes it.
    try:
        if mode == "xb":
            os.fchmod(fd, 0o600)  # whatever the umask left
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Refused(f"{os.path.join(root, *components)} is not a regular file")
        return os.fdopen(fd, "wb" if mode == "xb" else mode)
    except BaseException:
        os.close(fd)
        raise


def identity(fileobj):
    st = os.fstat(fileobj.fileno())
    return st.st_dev, st.st_ino


def kernel_path(fd):
    """The path the kernel gives the open descriptor, or None where it cannot say."""
    if sys.platform == "darwin":
        import fcntl  # here, not at the top: only this function needs it
        if not hasattr(fcntl, "F_GETPATH"):
            return None
        try:
            raw = fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024))  # MAXPATHLEN
        except (OSError, ValueError):
            return None
        path = os.fsdecode(raw.split(b"\0", 1)[0])
        return path if os.path.isabs(path) else None
    if sys.platform.startswith("linux"):
        try:
            path = os.readlink(f"/proc/self/fd/{fd}")
        except OSError:
            return None
        # A deleted file reads "<path> (deleted)", a socket or pipe "socket:[...]": neither names a path.
        return path if os.path.isabs(path) and not path.endswith(" (deleted)") else None
    return None
