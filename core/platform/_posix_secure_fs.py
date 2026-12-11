# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""_posix_secure_fs.py: the POSIX implementation of secure_fs.py, mode bits and the effective user id.

The private rule: a directory or regular file (never a link, lstat), owned by the effective user, with no group or
other permission bit, and a file has one link (a second name is a way in that this path's checks do not see). The
checks are the advisory cache's check_stat and the timing log's descriptor checks; new objects are created 0700 and
0600 and set so after creation, whatever the umask left. Atomic replace is mkstemp in the same directory (0600,
O_EXCL), write, fsync, os.replace. A read-only tree is mode 0400 for its files and 0500 for its directories, set
through descriptors opened without following a link after an lstat pass that refuses links and hard links.
"""

import contextlib
import errno
import os
import stat
import tempfile

from . import Refused

NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
TEMP_PREFIX = ".tmp-"


def check_stat(st, path, directory):
    kind_ok = stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)
    if not kind_ok:
        raise Refused(f"{path} is a link or not a {'directory' if directory else 'regular file'}")
    if st.st_uid != os.geteuid():
        raise Refused(f"{path} belongs to another user")
    if st.st_mode & 0o077:
        raise Refused(f"{path} is open to other users (mode {stat.S_IMODE(st.st_mode):04o})")
    if not directory and st.st_nlink != 1:
        raise Refused(f"{path} has another name (a hard link)")


def verify_private(path, directory=False):
    check_stat(os.lstat(path), path, directory)


def _tighten(path):
    """An existing directory of the effective user's own that no one else can write (no group or other write bit)
    but others can read or enter, narrowed to 0700 through a descriptor opened without following a link, so the
    object changed is the one checked. Anything else is left as it is, for verify_private to refuse."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | NOFOLLOW | getattr(os, "O_CLOEXEC", 0))
    except OSError:
        return
    try:
        st = os.fstat(fd)
        if stat.S_ISDIR(st.st_mode) and st.st_uid == os.geteuid() and not st.st_mode & 0o022 and \
                st.st_mode & 0o077:
            os.fchmod(fd, 0o700)
    finally:
        os.close(fd)


def make_private_dir(path, tighten=False):
    created = False
    try:
        os.mkdir(path, 0o700)
        created = True
    except FileExistsError:
        pass
    except FileNotFoundError:
        os.makedirs(os.path.dirname(path), 0o700, exist_ok=True)
        with contextlib.suppress(FileExistsError):
            os.mkdir(path, 0o700)
            created = True
    if created:
        os.chmod(path, 0o700)  # whatever the umask left; verify_private below checks the result with lstat
    elif tighten:
        _tighten(path)
    verify_private(path, directory=True)
    return path


def create_private_file(path, deny_execute=False):
    # deny_execute needs nothing more here: 0600 has no executable bit.
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | NOFOLLOW | getattr(os, "O_CLOEXEC", 0), 0o600)
    try:
        os.fchmod(fd, 0o600)
        return os.fdopen(fd, "wb")
    except BaseException:
        os.close(fd)
        raise


def write_private_atomic(path, data):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=TEMP_PREFIX)  # 0600, O_EXCL, a new name
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def read_private(path, limit=None):
    try:
        fd = os.open(path, os.O_RDONLY | NOFOLLOW | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0))
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise Refused(f"{path} is a symbolic link") from exc
        raise
    with os.fdopen(fd, "rb") as fh:
        check_stat(os.fstat(fh.fileno()), path, False)
        return fh.read() if limit is None else fh.read(limit)


def remove_leftovers(directory, prefix=TEMP_PREFIX):
    removed = 0
    for entry in os.scandir(directory):
        if entry.name.startswith(prefix) and entry.is_file(follow_symlinks=False):
            with contextlib.suppress(FileNotFoundError):
                os.unlink(entry.path)
                removed += 1
    return removed


def link_or_copy(pointer, place, root, dir_fd=None):
    """A symbolic link at place pointing at pointer (relative, as git records it), place relative to the directory
    descriptor dir_fd when one is given; "link"."""
    os.symlink(pointer, place, dir_fd=dir_fd)
    return "link"


DIR_OPEN = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
FILE_OPEN = os.O_RDONLY | NOFOLLOW | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
LINK_ERRNOS = (errno.ELOOP, errno.ENOTDIR, errno.EMLINK)


def _tree_problem(st, path):
    """Why the entry `path` (its lstat) refuses the read-only tree (secure_fs.py), or None."""
    if stat.S_ISLNK(st.st_mode):
        return f"{path} is a link: the tree cannot be made read-only"
    if stat.S_ISDIR(st.st_mode):
        return None
    if not stat.S_ISREG(st.st_mode):
        return f"{path} is not a regular file or directory: the tree cannot be made read-only"
    if st.st_nlink != 1:
        return f"{path} has another name (a hard link): the tree cannot be made read-only"
    return None


def _preflight(root):
    """Every entry of the tree read with lstat before anything is changed: a link, a hard-linked file or an entry
    that is neither a regular file nor a directory raises Refused, and so does a root that is not a directory."""
    st = os.lstat(root)
    if not stat.S_ISDIR(st.st_mode):
        raise Refused(f"{root} is a link or not a directory: the tree cannot be made read-only")
    pending = [root]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                st = entry.stat(follow_symlinks=False)
                problem = _tree_problem(st, entry.path)
                if problem:
                    raise Refused(problem)
                if stat.S_ISDIR(st.st_mode):
                    pending.append(entry.path)


def _open_entry(name, dir_fd, path, directory):
    """The entry `name` of the directory dir_fd opened without following a link, checked on the descriptor (the
    kind expected, one link for a file), so the object changed is the one checked even if it was swapped since the
    preflight."""
    try:
        fd = os.open(name, DIR_OPEN if directory else FILE_OPEN, dir_fd=dir_fd)
    except OSError as exc:
        if exc.errno in LINK_ERRNOS:
            raise Refused(f"{path} is a link: the tree cannot be made read-only") from exc
        raise
    try:
        st = os.fstat(fd)
        problem = _tree_problem(st, path)
        if problem is None and stat.S_ISDIR(st.st_mode) != directory:
            problem = f"{path} changed kind while the tree was made read-only"
        if problem:
            raise Refused(problem)
    except BaseException:
        os.close(fd)
        raise
    return fd


def _seal(dir_fd, path):
    """Files 0400, then each subdirectory sealed the same way and set 0500, through descriptors."""
    with os.scandir(dir_fd) as entries:
        listing = [(entry.name, entry.is_dir(follow_symlinks=False)) for entry in entries]
    for name, directory in listing:
        child = os.path.join(path, name)
        fd = _open_entry(name, dir_fd, child, directory)
        try:
            if directory:
                _seal(fd, child)
                os.fchmod(fd, 0o500)
            else:
                os.fchmod(fd, 0o400)
        finally:
            os.close(fd)


def make_read_only_tree(root):
    """Files 0400, then their directory 0500, from the bottom up, so every directory is still writable while its
    entries change. The contract (secure_fs.py) refuses links: the tree is first read with lstat (_preflight), so a
    link or a hard-linked file refuses it before anything is changed, and the changes then go through descriptors
    opened without following a link (O_NOFOLLOW, fchmod), never os.chmod by path, which follows a symbolic link to
    whatever it names."""
    _preflight(root)
    fd = os.open(root, DIR_OPEN)
    try:
        _seal(fd, root)
        os.fchmod(fd, 0o500)
    finally:
        os.close(fd)


def _release(dir_fd):
    with contextlib.suppress(OSError):
        os.fchmod(dir_fd, 0o700)
    try:
        with os.scandir(dir_fd) as entries:
            names = [entry.name for entry in entries if entry.is_dir(follow_symlinks=False)]
    except OSError:
        return
    for name in names:
        try:
            fd = os.open(name, DIR_OPEN, dir_fd=dir_fd)
        except OSError:
            continue
        try:
            _release(fd)
        finally:
            os.close(fd)


def release_read_only_tree(root):
    """Every directory 0700 again, from the top down, so each one can be listed and emptied; a file needs no
    change, since removing it is a right on its directory. Through descriptors opened without following a link, as
    make_read_only_tree, so a link in the tree, or a root that is one, changes nothing outside it; best effort."""
    try:
        fd = os.open(root, DIR_OPEN)
    except OSError:
        return
    try:
        _release(fd)
    finally:
        os.close(fd)
