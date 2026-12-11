# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""_windows_secure_fs.py: the Windows implementation of secure_fs.py, security descriptors instead of mode bits.

Python's os.chmod on Windows sets only the read-only flag ("All other bits are ignored", docs.python.org/3/library/
os.html, os.chmod, read 2026-12-02), so a mode would leave state readable and writable by other local users. Here
every new directory and file gets the private descriptor at creation (CreateDirectoryW and CreateFileW with a
SECURITY_ATTRIBUTES, never applied afterwards), and every check reads the descriptor from the open handle
(_windows_safe_open, _acl). Atomic replace writes an exclusively created sibling, flushes it, then renames it through
its full path while the walk still holds every directory above it (FILE_RENAME_INFO with RootDirectory NULL, see
_win32.rename_info for why not a directory handle), and the final path of the renamed handle must then be the target.
Microsoft does not document atomicity for that rename, so correctness rests on the lock and on strict validation of
every record read, never on atomic publication; an interrupted write leaves a ".tmp-" sibling that remove_leftovers
deletes under the lock. The replacing rename fails with ERROR_ACCESS_DENIED while any process holds the target open
without delete sharing, which is how every reader opens it (the layer's readers on purpose, so a record cannot be
swapped under a read, and Python's open() always): a writer under the lock then meets a lock-free reader of the same
record. The rename is retried for at most RENAME_WAIT_SECONDS on that error and on ERROR_SHARING_VIOLATION, then the
error is raised; a reader holds the record only for one read, so the wait is short, and a target that stays held
(another user's process, a lasting denial) still fails rather than hangs.

A read-only tree gets, on every directory and file, a protected DACL with one allow entry for the user's SID
(_win32.read_only_sddl), set through a handle opened without following a reparse point (SetSecurityInfo); it is
undone by putting the private descriptor back the same way.
"""

import contextlib
import os
import secrets
import time

from . import Refused, _acl, _winpath
from . import _win32 as w
from . import _windows_safe_open as safe

TEMP_PREFIX = ".tmp-"
RENAME_WAIT_SECONDS = 5.0
RENAME_BUSY = (w.ERROR_ACCESS_DENIED, w.ERROR_SHARING_VIOLATION)


def _check_private_dir(walk):
    me = w.current_user_sid()
    owner, protected, aces = w.security(walk.last)
    why = _acl.private_problem(owner, protected, aces, me)
    if why is None and len(walk.handles) > 1:
        parent_owner, _protected, parent_aces = w.security(walk.handles[-2])
        why = _acl.parent_problem(parent_owner, parent_aces, me)
    if why:
        raise Refused(f"{walk.path}: {why}")


def make_private_dir(path, tighten=False):
    # tighten changes nothing here: an existing directory that is not private is refused (secure_fs.py).
    with safe.Walk(path, create=True) as walk:
        _check_private_dir(walk)
        return walk.path


def verify_private(path, directory=False):
    if directory:
        with safe.Walk(path) as walk:
            _check_private_dir(walk)
        return
    handle, _identity = safe.open_handle(path, "rb", "private", share=safe.SHARE_NO_DELETE)
    w.close(handle)


def create_private_file(path, deny_execute=False):
    handle, _identity = safe.open_handle(path, "xb", "private", deny_execute=deny_execute)
    return safe.file_object(handle, "xb")


def _rename_replacing(handle, target):
    """Renames the open sibling over `target`, waiting out a reader that holds the target (module docstring)."""
    limit, pause = time.monotonic() + RENAME_WAIT_SECONDS, 0.005
    while True:
        try:
            w.rename(handle, _winpath.extended(target), replace=True)
            return
        except OSError as exc:
            if getattr(exc, "winerror", None) not in RENAME_BUSY or time.monotonic() > limit:
                raise
        time.sleep(pause)
        pause = min(pause * 2, 0.1)


def write_private_atomic(path, data):
    path = _winpath.admit(path)
    parent, leaf = path.rsplit("\\", 1)
    with safe.Walk(parent if len(parent) > 2 else parent + "\\") as walk:
        _check_private_dir(walk)
        base = walk.path.rstrip("\\")
        tmp = f"{base}\\{TEMP_PREFIX}{secrets.token_hex(8)}"
        target = f"{base}\\{leaf}"
        handle, _identity = safe.open_handle(tmp, "xb", "private", walk=walk)
        import msvcrt
        try:
            # The data goes through the handle's descriptor, not a file object, which would close the handle
            # before the rename.
            fd = msvcrt.open_osfhandle(handle, w.open_flags_for("xb"))
        except BaseException:
            with contextlib.suppress(OSError):
                w.delete_on_close(handle)
            w.close(handle)
            raise
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view):]
            w.flush(handle)
            _rename_replacing(handle, target)
            moved = _winpath.plain(w.final_path(handle))
            if not _winpath.same_path(moved, target):
                raise Refused(f"{target}: the replacement was renamed to {moved}")
        except BaseException:
            with contextlib.suppress(OSError):
                w.delete_on_close(handle)  # the sibling goes when the handle closes; the old content stays
            raise
        finally:
            os.close(fd)  # closes the handle


def read_private(path, limit=None):
    handle, _identity = safe.open_handle(path, "rb", "private", share=safe.SHARE_NO_DELETE)
    with safe.file_object(handle, "rb") as fh:
        return fh.read() if limit is None else fh.read(limit)


def remove_leftovers(directory, prefix=TEMP_PREFIX):
    removed = 0
    for entry in os.scandir(directory):
        if entry.name.startswith(prefix) and entry.is_file(follow_symlinks=False) and not entry.is_symlink():
            with contextlib.suppress(FileNotFoundError):
                os.unlink(entry.path)
                removed += 1
    return removed


def link_or_copy(pointer, place, root, dir_fd=None):
    """os.symlink needs Developer Mode or an elevated process on Windows, so the file a link would point at is
    copied instead: its target, resolved from place and required to lie inside root, is read through the
    handle-based open (no link or reparse point on the way), written to a new private file at place, and the copy
    is read back and compared by size and SHA-256; a mismatch removes it and refuses. A link to a directory, or
    one whose target leaves root or does not exist, is refused (Unsupported): it cannot be expressed as a copy of
    one file. "copy"."""
    import hashlib

    from . import Unsupported, commands
    if dir_fd is not None:
        raise Unsupported("Windows has no descriptor-relative open: give place as a path")
    target = os.path.normpath(os.path.join(os.path.dirname(place), pointer.replace("/", "\\")))
    if os.path.isabs(pointer) or not commands.inside(target, root, fold=True) or not os.path.isfile(target):
        raise Unsupported(f"{place}: the link target {pointer} is not a file inside {root}")
    with safe.open_path(target, "rb") as fh:
        data = fh.read()
    with create_private_file(place) as out:
        out.write(data)
    copy = read_private(place)
    if len(copy) != len(data) or hashlib.sha256(copy).digest() != hashlib.sha256(data).digest():
        with contextlib.suppress(OSError):
            os.unlink(place)
        raise Refused(f"{place}: the copy of {pointer} does not match its source")
    return "copy"


TREE_ACCESS = w.READ_CONTROL | w.WRITE_DAC | w.FILE_READ_ATTRIBUTES | w.SYNCHRONIZE


def _tree(root, strict):
    """(directories from the top down, files) of root and everything below it, read without following a link or a
    junction. strict: such an entry, or one that is neither a directory nor a regular file, raises Refused before
    anything is changed; otherwise it is left out."""
    root = _winpath.admit(root)
    dirs, files, pending = [root], [], [root]
    while pending:
        with os.scandir(pending.pop(0)) as entries:
            for entry in entries:
                if entry.is_symlink() or entry.is_junction():
                    if strict:
                        raise Refused(f"{entry.path} is a link or junction: the tree cannot be made read-only")
                elif entry.is_dir(follow_symlinks=False):
                    dirs.append(entry.path)
                    pending.append(entry.path)
                elif entry.is_file(follow_symlinks=False):
                    files.append(entry.path)
                elif strict:
                    raise Refused(f"{entry.path} is not a regular file or directory")
    return dirs, files


def _set_dacl(path, sddl, directory):
    """sddl's DACL on the object at path, opened without following a reparse point and refused when it is one; a
    file with a second name is refused too, since its descriptor is shared with a name outside the tree."""
    handle = w.create_file(_winpath.extended(_winpath.admit(path)), TREE_ACCESS, safe.SHARE_NO_DELETE,
                           w.OPEN_EXISTING, safe.WALK_FLAGS)
    try:
        attributes, _tag = w.attribute_tag(handle)
        if attributes & w.FILE_ATTRIBUTE_REPARSE_POINT:
            raise Refused(f"{path} is a reparse point (a link, junction or mount point)")
        if not directory and w.file_identity(handle)[2] != 1:
            raise Refused(f"{path} has another name (a hard link)")
        w.set_dacl(handle, sddl)
    finally:
        w.close(handle)


def make_read_only_tree(root):
    """Files first, then directories from the bottom up (secure_fs.py)."""
    me = w.current_user_sid()
    dirs, files = _tree(root, strict=True)
    for path in files:
        _set_dacl(path, w.read_only_sddl(me, False), False)
    for path in reversed(dirs):
        _set_dacl(path, w.read_only_sddl(me, True), True)


def release_read_only_tree(root):
    """Directories from the top down, then files, each given the private descriptor again; an object that cannot be
    changed is left for the removal to report."""
    me = w.current_user_sid()
    try:
        dirs, files = _tree(root, strict=False)
    except OSError:
        return
    for path, directory in [(d, True) for d in dirs] + [(f, False) for f in files]:
        with contextlib.suppress(OSError):
            _set_dacl(path, w.private_sddl(me, directory), directory)
