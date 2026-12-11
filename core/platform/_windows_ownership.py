# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""_windows_ownership.py: the Windows implementation of ownership.py, SIDs and DACLs read from the open handle.

SIDs are compared, never account names, so localised group names do not matter. trusted() follows links as the
POSIX os.stat does: the path is resolved (os.path.realpath) and admitted (_winpath), then opened with backup
semantics and without FILE_FLAG_OPEN_REPARSE_POINT; an App Execution Alias or any other reparse point that cannot be
opened that way is not trusted (fail closed). The descriptor must meet the trusted-resource policy (_acl).

A reparse point on the way is itself checked (reparse_problem). A normal open follows a junction or symbolic link,
and FILE_FLAG_OPEN_REPARSE_POINT applies to the last component only, so checking the target's descriptor says
nothing about the link object that decides where the name leads: whoever can change that object's reparse data
(write data or attributes on it), its DACL or its owner can redirect a later start without touching the trusted
target. So trusted() first opens the path as named with FILE_FLAG_OPEN_REPARSE_POINT and, when it is a reparse
point, requires its own descriptor to meet the trusted-resource policy (owned by the user, SYSTEM, Administrators or
TrustedInstaller, no write-class right for anyone else), and ancestor_problem() does the same for a directory
above, before the target is checked as before. The rule is the one every other object on the way meets, not
"system-owned links only": a link of the user's own (Scoop's `current` junction, WinGet's Links) is a change only
the user can make (same-user tampering, TM-34), while the well-known profile and ProgramData junctions are owned by
SYSTEM and grant others no write right, so both pass, and a junction another account owns or can rewrite is refused.

ancestor_problem() opens a directory above a trusted file's directory the same way and applies
_acl.ancestor_problem; a directory that cannot be opened or read is refused with the error. Its answers are kept
for the life of the process, keyed by the path in normalised case under the Windows rules (ntpath); an error is not
kept. The check runs on every tool resolution, two paths per candidate (the path found and its target), and each
directory costs a handle and a GetSecurityInfo call, while the plugin's processes are short-lived hook and script
runs. A directory changed
after its answer was kept is not seen again by that process, which is the same window the check by path already
leaves between the check and the start (ownership.py). trusted_roots() are the known folders where the walk
stops: Program Files, Program Files (x86), System32 and the user's profile folder, each as SHGetKnownFolderPath
returns it (no environment variable is read); a folder that cannot be resolved is not a stop, so the walk goes on
to the volume root.
"""

import functools
import ntpath
import os

from . import _acl, _winpath
from . import _win32 as w

OPEN_ACCESS = w.FILE_READ_ATTRIBUTES | w.READ_CONTROL | w.SYNCHRONIZE
SHARE = w.FILE_SHARE_READ | w.FILE_SHARE_WRITE


def current_user():
    return w.current_user_sid()


def _descriptor(path, follow):
    flags = w.FILE_FLAG_BACKUP_SEMANTICS | (0 if follow else w.FILE_FLAG_OPEN_REPARSE_POINT)
    handle = w.create_file(_winpath.extended(_winpath.admit(path)), OPEN_ACCESS, SHARE, w.OPEN_EXISTING, flags)
    try:
        attributes, _tag = w.attribute_tag(handle)
        return attributes, w.security(handle)
    finally:
        w.close(handle)


def owned_by_me(path):
    try:
        attributes, (owner, _protected, _aces) = _descriptor(path, follow=False)
    except OSError:
        return False
    return not attributes & w.FILE_ATTRIBUTE_REPARSE_POINT and owner == w.current_user_sid()


def _unfollowed(path):
    """(reparse problem or None, the object's own descriptor, whether it is a reparse point), the object at `path`
    opened without following a reparse point (module docstring). OSError when it cannot be opened or read."""
    attributes, descriptor = _descriptor(path, follow=False)
    if not attributes & w.FILE_ATTRIBUTE_REPARSE_POINT:
        return None, descriptor, False
    owner, _protected, aces = descriptor
    problem = _acl.trusted_problem(owner, aces, w.current_user_sid())
    return (f"it is a link or junction that someone else can change: {problem}" if problem else None), descriptor, True


def reparse_problem(path):
    """Why the object at `path` itself, when it is a reparse point, lets someone else redirect the name, or None."""
    return _unfollowed(path)[0]


def trusted(path):
    try:
        if reparse_problem(path):
            return False
        _attributes, (owner, _protected, aces) = _descriptor(os.path.realpath(path), follow=True)
    except OSError:
        return False
    return _acl.trusted_problem(owner, aces, w.current_user_sid()) is None


_ANCESTORS = {}
ROOT_FOLDERS = ("FOLDERID_ProgramFiles", "FOLDERID_ProgramFilesX86", "FOLDERID_System", "FOLDERID_Profile")


@functools.lru_cache(maxsize=1)
def trusted_roots():
    roots = set()
    for name in ROOT_FOLDERS:
        try:
            roots.add(ntpath.normcase(ntpath.normpath(w.known_folder(getattr(w, name)))))
        except OSError:
            continue
    return frozenset(roots)


def ancestor_problem(path):
    key = ntpath.normcase(ntpath.normpath(path))
    if key in _ANCESTORS:
        return _ANCESTORS[key]
    try:
        problem, (owner, _protected, aces), reparse = _unfollowed(path)
        if problem is None:
            if reparse:  # the junction itself passed; the directory it leads to is judged as any ancestor
                _attributes, (owner, _protected, aces) = _descriptor(path, follow=True)
            problem = _acl.ancestor_problem(owner, aces, w.current_user_sid())
    except OSError as exc:
        return f"it cannot be read ({exc})"
    _ANCESTORS[key] = problem
    return problem
