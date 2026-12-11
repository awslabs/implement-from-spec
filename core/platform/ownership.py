# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""ownership.py: whose an object is, and whether anyone else can change it.

    current_user()      the effective uid (POSIX) or the SID string of the process token's user (Windows)
    owned_by_me(path)   the object itself (not a link's target) belongs to the current user
    trusted(path)       the object (after its links) belongs to the current user or an administrator (root; SYSTEM,
                        Administrators or TrustedInstaller) and no one else can write it: the rule for tool binaries
                        and interpreters the plugin runs
    trusted_file(path)  file_problem(path) is None
    file_problem(path)  None when trusted(path), trusted(the directory holding it) and every directory above that
                        one passes the ancestor rule, else the reason, naming the object that failed
    ancestors(directory, stop)  the directories above `directory`, nearest first, ending with the volume root or
                        with the first one in stop, which is included (pure)

The ancestor rule: no one but the current user and an administrator can move a directory on the way down to the
file out of the way so that another takes its name. POSIX: the directory belongs to the effective user or root and
is writable by no other user, except with the sticky bit (only an entry's owner, the directory's owner or root may
then rename or delete an entry, and every entry on the way down is the user's or root's) or as a directory of
macOS's admin group (_posix_ownership.trusted). Windows: _acl.ancestor_problem on the directory's descriptor. The
walk stops at the volume root, or on Windows at a known folder whose default descriptor already meets the rule
(Program Files, Program Files (x86), System32 and the user's profile folder), which is itself still checked. The
file is still checked by path and started by path afterwards, so the check does not bind the start.

Every answer that cannot be had (an object that cannot be opened or read) is False, or a reason: the callers refuse
what is not trusted. POSIX: _posix_ownership; Windows: _windows_ownership with the decisions in _acl.
"""

import os

from . import implementation

_impl = implementation("ownership")
current_user = _impl.current_user
owned_by_me = _impl.owned_by_me
trusted = _impl.trusted
# The path rules of this host; a module attribute so the Windows walk can be tested with ntpath on any host.
_path = os.path


def ancestors(directory, stop=frozenset(), dirname=None, normcase=None):
    dirname, normcase = dirname or _path.dirname, normcase or _path.normcase
    if normcase(directory) in stop:
        return
    current = directory
    while True:
        parent = dirname(current)
        if parent == current:
            return
        yield parent
        if normcase(parent) in stop:
            return
        current = parent


def file_problem(path):
    path = _path.abspath(path)
    if not trusted(path):
        return f"{path}: someone other than you or an administrator can change it"
    directory = _path.dirname(path)
    if not trusted(directory):
        return f"its directory {directory}: someone other than you or an administrator can change it"
    for ancestor in ancestors(directory, _impl.trusted_roots()):
        problem = _impl.ancestor_problem(ancestor)
        if problem:
            return f"the directory {ancestor} above it: {problem}"
    return None


def trusted_file(path):
    return file_problem(path) is None
