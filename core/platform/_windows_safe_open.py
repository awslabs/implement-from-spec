# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""_windows_safe_open.py: the Windows implementation of safe_open.py, and the handle-based walk that
_windows_secure_fs.py and _windows_locking.py build on.

Windows' os.open has neither dir_fd nor O_NOFOLLOW, and comparing a path after an open proves neither identity nor
the absence of side effects, so this module works on handles:

- Path admission first, before any open (_winpath.admit): absolute with a drive letter, no UNC, no device or
  extended namespace from input, no alternate data stream, no reserved name, no 8.3 short-name component, no
  trailing dot or space
- Walk with retained handles (Walk): every directory from the drive root down is opened with CreateFileW,
  FILE_FLAG_OPEN_REPARSE_POINT (a link is opened, not followed) and FILE_FLAG_BACKUP_SEMANTICS (needed to open a
  directory), with traverse access and a share mode that excludes delete, so a held component cannot be renamed or
  replaced, and its attributes are read from the handle: a reparse point of any kind (symbolic link, junction,
  mount point, cloud placeholder) refuses the walk, and so does a directory with per-directory case sensitivity
  enabled, because the layer compares names without case. GetFinalPathNameByHandleW of each handle must spell the
  path that was asked for (letter case aside), which also refuses a short name the admission heuristic missed and a
  substituted drive. The handles are held until the operation completes
- The final object is opened the same way, never with a truncating or creating disposition before it is validated:
  creation is CREATE_NEW with the private descriptor supplied at creation. Its type, its link count (one, for private
  state: a hard link is refused), its owner and DACL (from the handle, GetSecurityInfo; _acl) and its final path
  are checked on the handle, and its volume serial and file index are returned as its identity
- Reads and writes go through a Python file object built on the validated handle (msvcrt.open_osfhandle), never by
  reopening the path
- Every Win32 call gets the "\\\\?\\" form, so a path longer than 260 characters needs no LongPathsEnabled setting

Policies of the final object: "private" (gate state, locks, review records, caches: _acl.private_problem on the
object, _acl.parent_problem on the directory holding it), "trusted" (_acl.trusted_problem) or None (no descriptor
check: a repository file read below a root).

Limit (the threat model's): a hook validates a path; it cannot bind a later shell command to the object it
validated, and owner-only protection does not isolate the plugin from other processes running as the same user.
"""

import os
import time

from . import Refused, _acl, _winpath
from . import _win32 as w

# FILE_TRAVERSE (w.FILE_EXECUTE on a directory) is what makes the share mode bind: the I/O manager records an open
# for sharing only when it asks for read, write, execute or delete access, so a handle with attribute and
# READ_CONTROL access alone, whatever its share mode, does not stop another process from renaming the directory.
# Traverse is the least such right, and every directory on a usable path grants it to its user.
WALK_ACCESS = w.FILE_EXECUTE | w.FILE_READ_ATTRIBUTES | w.READ_CONTROL | w.SYNCHRONIZE
SHARE_NO_DELETE = w.FILE_SHARE_READ | w.FILE_SHARE_WRITE
WALK_FLAGS = w.FILE_FLAG_BACKUP_SEMANTICS | w.FILE_FLAG_OPEN_REPARSE_POINT
MISSING = (w.ERROR_FILE_NOT_FOUND, w.ERROR_PATH_NOT_FOUND)
EXISTS = (w.ERROR_FILE_EXISTS, w.ERROR_ALREADY_EXISTS)
CREATION_WAIT_SECONDS = 2.0


def _final_matches(handle, path):
    final = _winpath.plain(w.final_path(handle))
    if not _winpath.same_path(final, path):
        raise Refused(f"{path} resolves to {final}: a short name, substituted drive or other redirection")


class Walk:
    """Handles of every directory of an admitted path, the drive root first; `create` makes a missing directory
    with the private descriptor (as os.makedirs with mode 0700 would). close() releases them; a Walk is also a
    context manager."""

    def __init__(self, path, create=False):
        self.path = _winpath.admit(path)
        self.handles, self.paths = [], []
        drive, comps = _winpath.parts(self.path)
        try:
            self._open(drive + "\\", False)
            for i in range(len(comps)):
                self._open(_winpath.join(drive, comps[:i + 1]), create)
        except BaseException:
            self.close()
            raise

    def _open(self, path, create):
        ext = _winpath.extended(path)
        try:
            handle = w.create_file(ext, WALK_ACCESS, SHARE_NO_DELETE, w.OPEN_EXISTING, WALK_FLAGS)
        except OSError as exc:
            if not (create and getattr(exc, "winerror", None) in MISSING):
                raise
            with w.private_security(w.current_user_sid(), True) as sa:
                try:
                    w.create_directory(ext, sa)
                except OSError as exc2:
                    if getattr(exc2, "winerror", None) not in EXISTS:
                        raise
            handle = w.create_file(ext, WALK_ACCESS, SHARE_NO_DELETE, w.OPEN_EXISTING, WALK_FLAGS)
        self.handles.append(handle)
        self.paths.append(path)
        attributes, _tag = w.attribute_tag(handle)
        if attributes & w.FILE_ATTRIBUTE_REPARSE_POINT:
            raise Refused(f"{path} is a reparse point (a link, junction or mount point)")
        if not attributes & w.FILE_ATTRIBUTE_DIRECTORY:
            raise Refused(f"{path} is not a directory")
        if w.case_sensitive(handle):
            raise Refused(f"{path} has per-directory case sensitivity enabled")
        _final_matches(handle, path)

    @property
    def last(self):
        return self.handles[-1]

    def close(self):
        handles, self.handles = self.handles, []
        for handle in reversed(handles):
            w.close(handle)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def check_descriptor(handle, policy, parent_handle=None, path=None):
    """Raises Refused when the open object does not meet `policy` ("private", "trusted" or None); the refusal names
    `path` when given, so a caller that reports it under another name (the program a run was starting, when the
    refused object is one of its log files) still shows which object was refused."""
    if policy is None:
        return
    me = w.current_user_sid()
    owner, protected, aces = w.security(handle)
    why = _acl.private_problem(owner, protected, aces, me) if policy == "private" else \
        _acl.trusted_problem(owner, aces, me)
    if why is None and policy == "private" and parent_handle is not None:
        parent_owner, _protected, parent_aces = w.security(parent_handle)
        why = _acl.parent_problem(parent_owner, parent_aces, me)
    if why:
        raise Refused(f"{path} refused: {why}" if path else f"refused: {why}")


def validate_file(handle, path, policy, parent_handle):
    """Checks an open file handle (module docstring); its (volume serial, file index)."""
    attributes, _tag = w.attribute_tag(handle)
    if attributes & w.FILE_ATTRIBUTE_REPARSE_POINT:
        raise Refused(f"{path} is a reparse point (a link)")
    if attributes & w.FILE_ATTRIBUTE_DIRECTORY:
        raise Refused(f"{path} is a directory")
    volume, index, links, _attrs = w.file_identity(handle)
    if policy == "private" and links != 1:
        raise Refused(f"{path} has another name (a hard link)")
    _final_matches(handle, path)
    check_descriptor(handle, policy, parent_handle, path)
    return volume, index


def open_handle(path, mode, policy, share=w.FILE_SHARE_READ, walk=None, deny_execute=False):
    """(handle, identity) of the validated file `path`, the directories above it held by `walk` (a Walk of its
    parent, opened here when None and closed before returning). mode "rb" opens for reading, "r+b" for reading and
    writing without truncation, "xb" creates a new file (CREATE_NEW, private descriptor, DELETE access so it can be
    renamed or removed through the handle); deny_execute, with "xb" only, adds the private descriptor's deny entry
    for execute (_win32.private_sddl)."""
    if deny_execute and mode != "xb":
        raise ValueError("deny_execute applies to a file being created")
    path = _winpath.admit(path)
    own = walk is None
    if own:
        walk = Walk(path.rsplit("\\", 1)[0] if path.count("\\") > 1 else path[:3])
    try:
        flags = w.FILE_FLAG_OPEN_REPARSE_POINT | w.FILE_ATTRIBUTE_NORMAL
        if mode == "xb":
            with w.private_security(w.current_user_sid(), False, deny_execute) as sa:
                handle = w.create_file(_winpath.extended(path), w.GENERIC_READ | w.GENERIC_WRITE | w.READ_CONTROL |
                                       w.DELETE, share, w.CREATE_NEW, flags, sa)
        else:
            access = w.GENERIC_READ | w.READ_CONTROL | (w.GENERIC_WRITE if mode == "r+b" else 0)
            handle = w.create_file(_winpath.extended(path), access, share, w.OPEN_EXISTING, flags)
        try:
            return handle, validate_file(handle, path, policy, walk.last)
        except BaseException:
            # The validation error is the one raised: a created file that cannot be marked for deletion stays (an
            # empty private file), and the handle is closed whatever that marking does.
            try:
                if mode == "xb":
                    w.delete_on_close(handle)
            except OSError:
                pass
            finally:
                w.close(handle)
            raise
    finally:
        if own:
            walk.close()


def descriptor(handle, mode):
    """A CRT file descriptor that owns `handle` (closing it closes the handle); the handle is closed when the
    conversion fails, so it is owned by exactly one of the two on every path."""
    import msvcrt
    try:
        return msvcrt.open_osfhandle(handle, w.open_flags_for(mode))
    except BaseException:
        w.close(handle)
        raise


def file_object(handle, mode):
    """A Python file object that owns `handle` (closing it closes the handle). Ownership passes once: to the
    descriptor (descriptor), then to the file object; when os.fdopen fails, the descriptor is closed, which closes
    the handle with it, and the handle is never closed a second time."""
    fd = descriptor(handle, mode)
    try:
        return os.fdopen(fd, "wb" if mode == "xb" else mode)
    except BaseException:
        os.close(fd)
        raise


def open_path(path, mode, policy=None, share=w.FILE_SHARE_READ):
    handle, _identity = open_handle(path, mode, policy, share)
    return file_object(handle, mode)


def open_below(root, components, mode, create_dirs=False):
    path = _winpath.admit(_winpath.admit(root).rstrip("\\") + "\\" + "\\".join(components))
    parent = path.rsplit("\\", 1)[0]
    with Walk(parent if len(parent) > 2 else parent + "\\", create=create_dirs) as walk:
        handle, _identity = open_handle(path, mode, "private" if mode == "xb" else None, walk=walk)
    return file_object(handle, mode)


def open_lock_file(path):
    """The permanent lock file `path`: created exclusively with the private descriptor on first use, then opened
    and checked against the private policy. Other participants open it concurrently, so it is shared for reading
    and writing (never for delete). The creating handle is closed before the file is opened for use: it holds
    DELETE access (open_handle "xb"), which every other open conflicts with while it lasts, since none shares
    delete. A participant that meets that moment (ERROR_SHARING_VIOLATION) opens again, for at most
    CREATION_WAIT_SECONDS: the creator closes the handle as soon as the file is validated."""
    try:
        handle, _identity = open_handle(path, "xb", "private", share=SHARE_NO_DELETE)
        w.close(handle)
    except OSError as exc:
        if getattr(exc, "winerror", None) not in EXISTS:
            raise
    limit = time.monotonic() + CREATION_WAIT_SECONDS
    while True:
        try:
            handle, _identity = open_handle(path, "r+b", "private", share=SHARE_NO_DELETE)
            return file_object(handle, "r+b")
        except OSError as exc:
            if getattr(exc, "winerror", None) != w.ERROR_SHARING_VIOLATION or time.monotonic() > limit:
                raise
            time.sleep(0.01)


def identity(fileobj):
    """(st_dev, st_ino) of the open file as os.fstat reports them, so the pair compares equal to os.stat and
    os.lstat of the same file: Python reads the 64-bit volume serial and the 128-bit file id (FILE_ID_INFO) there,
    which on a volume with a 64-bit serial differ from the 32-bit serial and 64-bit index of
    GetFileInformationByHandle."""
    st = os.fstat(fileobj.fileno())
    return st.st_dev, st.st_ino


def kernel_path(fd):
    import msvcrt
    try:
        return _winpath.plain(w.final_path(msvcrt.get_osfhandle(fd)))
    except OSError:
        return None
