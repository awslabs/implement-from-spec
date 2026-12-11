# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""secure_fs.py: directories and files only the current user can use (the private-state policy).

    make_private_dir(path, tighten=False)
                                    creates path (and missing parents) private, or checks an existing one; its
                                    path. Refused when an existing directory is a link, someone else's, or open to
                                    others (it is refused, never silently used or repaired). tighten=True (the
                                    plugin's own roots, locations.py) first narrows, on POSIX, an existing directory
                                    of the user's own that no one else can write but others can read or enter (the
                                    0755 that os.makedirs gives the parents it creates, which older releases left on
                                    the state root) to 0700; one that others can write stays refused, since they
                                    could have put entries in it. Windows refuses as without it: no earlier release
                                    wrote these directories there
    create_private_file(path, deny_execute=False)
                                    a new file (exclusive creation, never through a link), open for writing.
                                    deny_execute: it cannot be started as a program, for copies of repository files
                                    a tool must read but never run. POSIX already gives it no executable bit (0600);
                                    Windows, where mode bits do not restrict execution, adds a deny entry for
                                    execute to the user's SID in its descriptor
    write_private_atomic(path, b)   b written to a private sibling in the same directory, flushed, then put in
                                    place by a replace; on failure the old content stays and the sibling is removed
    read_private(path, limit)       the bytes of a private file, checked on the descriptor that is read
    verify_private(path, directory) Refused unless the existing object meets the policy
    remove_leftovers(directory)     deletes the temporary siblings an interrupted write left (call it holding the
                                    lock that guards the directory); how many were removed
    link_or_copy(pointer, place, root, dir_fd=None)
                                    what a tree that held a symbolic link gets: the link itself on POSIX
                                    ("link"), created relative to the directory descriptor dir_fd when one is given
                                    (place is then the entry's name in it); on Windows, where creating one needs
                                    Developer Mode or elevation, a private copy of the file it points at inside
                                    root, verified by size and SHA-256 ("copy"); a link to a directory or out of
                                    root is refused there (Unsupported), and so is dir_fd, which Windows lacks
    make_read_only_tree(root)       root and everything below it made read-only for the user, so a tool run on it
                                    (a scanner that would download modules into it) cannot write, add or delete
                                    anything there: POSIX files 0400 and directories 0500; Windows a protected DACL
                                    with one allow entry for the user's SID, read for a file, read and traverse for
                                    a directory (inherited below it); a link, junction or other non-regular entry
                                    refuses the tree before anything is changed, a file with a second name when it
                                    is reached. Against mistakes, not against the user: an owner can always restore
                                    its own rights (chmod; WRITE_DAC)
    release_read_only_tree(root)    undoes it before the tree is removed: POSIX directories 0700 again; Windows the
                                    private descriptor on every directory and file. Best effort for every object
                                    (the removal that follows reports what is left)
    is_link_or_reparse(path)        the entry at path itself (lstat, never its target) is a symbolic link or, on
                                    Windows, a reparse point (a junction, a mount point, a symbolic link): the one
                                    "never followed" rule of the scripts that walk or write below a root; False for
                                    an entry that cannot be read, as os.path.islink answers
    stat_is_link_or_reparse(st)     the same rule on a stat result the caller already holds (os.lstat,
                                    DirEntry.stat(follow_symlinks=False)), so the check and a later use read one stat
The policy, per host: POSIX, owned by the effective user, no group or other mode bit, a file with one link
(_posix_secure_fs). Windows, owned by the current user's SID, a protected DACL whose allow entries all name that
SID, one of them full control, a file with one link, and a directory holding it in which no other SID (SYSTEM,
Administrators and TrustedInstaller aside) may delete or replace entries (_windows_secure_fs, _acl).
"""

import os
import stat

from . import implementation

_impl = implementation("secure_fs")
make_private_dir = _impl.make_private_dir
create_private_file = _impl.create_private_file
write_private_atomic = _impl.write_private_atomic
read_private = _impl.read_private
verify_private = _impl.verify_private
remove_leftovers = _impl.remove_leftovers
link_or_copy = _impl.link_or_copy
make_read_only_tree = _impl.make_read_only_tree
release_read_only_tree = _impl.release_read_only_tree
TEMP_PREFIX = _impl.TEMP_PREFIX


def stat_is_link_or_reparse(st):
    # Pure and the same on every host: st_file_attributes exists only in a Windows stat result, so on POSIX the
    # rule is S_ISLNK alone (os.path.islink), and a test can model a Windows entry with any object carrying both
    # fields. FILE_ATTRIBUTE_REPARSE_POINT covers every tag os.lstat does not resolve (since Python 3.8 it opens
    # name surrogates: symbolic links, junctions, mount points), a superset of os.path.islink plus
    # os.path.isjunction (Python 3.12+, always present on Windows, where setup requires 3.13).
    return stat.S_ISLNK(st.st_mode) or bool(getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def is_link_or_reparse(path):
    # OSError and ValueError (an embedded NUL) answer False, as os.path.islink does: a caller that must refuse an
    # unreadable entry opens or lists it next and fails closed there.
    try:
        st = os.lstat(path)
    except (OSError, ValueError):
        return False
    return stat_is_link_or_reparse(st)
