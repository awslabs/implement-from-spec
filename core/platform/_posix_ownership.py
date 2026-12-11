# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""_posix_ownership.py: the POSIX implementation of ownership.py, uid and mode bits.

trusted() is the IaC scan's launcher check: the object (after its links, os.stat) belongs to the effective user or
to root, no other user can write it, and a group-writable entry is accepted only for a directory of macOS's admin
group (gid 80): Homebrew's prefix is writable by that group by design, and its members are administrators who can
change any file through sudo already.

ancestor_problem() is the rule for a directory above a trusted file's directory (ownership.py): it belongs to the
effective user or root, and no other user can write it, unless the sticky bit is set (then only an entry's owner,
the directory's owner or root can rename or delete the entry) or it is a directory of macOS's admin group, as for
trusted(). The walk goes up to /, with no stop: os.stat per directory is the whole cost.
"""

import os
import stat
import sys

MACOS_ADMIN_GID = 80


def current_user():
    return os.geteuid()


def owned_by_me(path):
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return not stat.S_ISLNK(st.st_mode) and st.st_uid == os.geteuid()


def admin_group(st):
    return sys.platform == "darwin" and st.st_gid == MACOS_ADMIN_GID and stat.S_ISDIR(st.st_mode)


def trusted(path):
    try:
        st = os.stat(path)
    except OSError:
        return False
    if st.st_uid not in (0, os.geteuid()) or st.st_mode & 0o002:
        return False
    return not (st.st_mode & 0o020 and not admin_group(st))


def trusted_roots():
    return frozenset()


def ancestor_problem(path):
    """None when the directory meets the ancestor rule (module docstring), else the reason."""
    try:
        st = os.stat(path)
    except OSError as exc:
        return f"it cannot be read ({exc.strerror})"
    if st.st_uid not in (0, os.geteuid()):
        return f"it is owned by uid {st.st_uid}, who can rename or replace what it holds"
    if st.st_mode & stat.S_ISVTX:
        return None
    if st.st_mode & 0o002:
        return "every user can write it, and it has no sticky bit, so anyone can rename or replace what it holds"
    if st.st_mode & 0o020 and not admin_group(st):
        return f"group {st.st_gid} can write it, and it has no sticky bit, so that group can rename or replace " \
               "what it holds"
    return None
