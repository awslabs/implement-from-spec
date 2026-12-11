# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""safe_open.py: opening a file below a trusted root without passing through a link.

    open_below(root, rel, mode="rb", create_dirs=False)
        a file object for root/rel. rel is relative, "/"-separated, as git and the plugin's records spell paths;
        Refused for an absolute rel, an empty, "." or ".." component, a backslash or a NUL. Every directory between
        the root and the file, and the file itself, is opened without following a link, and the file must be a
        regular file. mode "rb" reads, "r+b" reads and writes without truncating, "xb" creates a new private file
        (never an existing one). create_dirs makes missing directories (private)
    split_relative(rel)   the components of rel, or Refused (the check open_below applies)
    identity(fileobj)     (st_dev, st_ino) of an open file, the pair os.stat reports for the same file
    kernel_path(fd)       the path the operating system gives an open descriptor, or None where it cannot say:
                          F_GETPATH on macOS, /proc/self/fd on Linux, GetFinalPathNameByHandleW on Windows

POSIX: descriptors opened relative to their parent with O_NOFOLLOW (_posix_safe_open). Windows: path admission,
then handles held from the drive root down, opened without following reparse points, refusing any reparse point,
case-sensitive directory or final path that differs from the one asked for (_windows_safe_open).
"""

from . import Refused, implementation

_impl = implementation("safe_open")
MODES = ("rb", "r+b", "xb")


def split_relative(rel):
    if not isinstance(rel, str) or not rel or rel.startswith("/") or "\\" in rel or "\0" in rel:
        raise Refused(f"{rel!r} is not a relative path with '/' separators")
    parts = rel.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise Refused(f"{rel!r} has an empty, '.' or '..' component")
    return parts


def open_below(root, rel, mode="rb", create_dirs=False):
    if mode not in MODES:
        raise ValueError(f"mode must be one of {', '.join(MODES)}")
    return _impl.open_below(root, split_relative(rel), mode, create_dirs)


identity = _impl.identity
kernel_path = _impl.kernel_path
