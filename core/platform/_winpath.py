# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""_winpath.py: path admission for the Windows implementations, before any file is opened. Pure string logic,
no operating-system call, so it is tested on every host.

    admit(path)            the path with "\\" separators when every rule holds, else Refused naming the rule
    parts(path)            ("C:", [component, ...]) of an admitted path
    extended(path)         the "\\\\?\\" form the layer passes to every Win32 call, so long paths need no
                           LongPathsEnabled setting
    plain(final)           a GetFinalPathNameByHandleW result without its "\\\\?\\" prefix; Refused for a UNC or
                           volume-GUID result
    same_path(a, b)        whether two admitted paths name the same spelling, compared without letter case (NTFS
                           compares names without case unless a directory has case sensitivity enabled, and
                           the layer refuses such directories)
    reserved_name(name)    whether a component is reserved

The rules (refused, each with its reason): a path that is not absolute with a drive letter (drive-relative "C:foo",
rooted "\\foo"), a UNC path ("\\\\server\\share"), a device or extended namespace given as input ("\\\\?\\",
"\\\\.\\", which the layer adds itself and never accepts from a caller), an empty, "." or ".." component, an
alternate data stream or any other ":" after the drive, a reserved character or control character, a component
ending in a dot or a space, a reserved device name with or without an extension (CON, PRN, AUX, NUL, COM1-COM9,
LPT1-LPT9 and their superscript-digit forms, CONIN$, CONOUT$), and a component that looks like an 8.3 short name
("PROGRA~1"). Microsoft's rules: learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file ("Do not use the
following reserved names for the name of a file", "Do not end a file or directory name with a space or a period"),
read 2026-12-02. The reserved-name rule follows CPython's ntpath.isreserved (Python 3.13), which errs towards
reserving ("nul .txt" is reserved). The short-name rule is a heuristic that can refuse a real long name holding
"~<digit>"; that refusal is the fail-closed side, and the final-path comparison after the open
(GetFinalPathNameByHandleW returns long names) catches a short name the heuristic misses.
"""

import re

from . import Refused

RESERVED_NAMES = frozenset({"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} |
                           {f"{prefix}{digit}" for prefix in ("COM", "LPT") for digit in "123456789¹²³"})
RESERVED_CHARS = frozenset('<>:"|?*/\\') | frozenset(chr(c) for c in range(32))
SHORT_NAME_RE = re.compile(r"~[0-9]")
DRIVE_RE = re.compile(r"^[A-Za-z]:\\")
EXTENDED_PREFIX = "\\\\?\\"


def reserved_name(name):
    """Whether `name` (one component) is reserved on Windows: trailing dot or space, a reserved or control
    character, or a device name before the first dot with trailing spaces removed (ntpath.isreserved)."""
    if name[-1:] in (".", " "):
        return name not in (".", "..")
    if RESERVED_CHARS.intersection(name):
        return True
    return name.partition(".")[0].rstrip(" ").upper() in RESERVED_NAMES


def admit(path):
    """`path` with "/" turned into "\\" when it passes every admission rule (module docstring); Refused otherwise.
    The path is not normalised: a "." or ".." component is refused, not resolved, so the path admitted is the path
    opened."""
    if not isinstance(path, str) or not path:
        raise Refused("an empty path")
    if "\0" in path:
        raise Refused(f"{path!r} holds a NUL character")
    text = path.replace("/", "\\")
    if text.startswith("\\\\"):
        raise Refused(f"{path} is a UNC or device-namespace path")
    if not DRIVE_RE.match(text):
        raise Refused(f"{path} is not an absolute path with a drive letter")
    rest = text[3:]
    if rest.endswith("\\"):
        rest = rest[:-1]
    for part in rest.split("\\") if rest else []:
        if part in ("", ".", ".."):
            raise Refused(f"{path} has an empty, '.' or '..' component")
        if ":" in part:
            raise Refused(f"{path} names an alternate data stream or holds ':' after the drive")
        if reserved_name(part):
            raise Refused(f"{path} has a reserved component: {part}")
        if SHORT_NAME_RE.search(part):
            raise Refused(f"{path} has a component that may be an 8.3 short name: {part}")
    return text[0].upper() + ":\\" + rest


def parts(path):
    """("C:", [components]) of a path admit() returned."""
    drive, rest = path[:2], path[3:]
    return drive, [p for p in rest.split("\\") if p]


def join(drive, components):
    return drive + "\\" + "\\".join(components)


def extended(path):
    """The "\\\\?\\" form of an admitted path: Win32 calls given it skip path normalisation and the MAX_PATH
    limit (naming-a-file, "Maximum Path Length Limitation")."""
    return EXTENDED_PREFIX + path


def plain(final):
    """A GetFinalPathNameByHandleW (VOLUME_NAME_DOS) result without its "\\\\?\\" prefix. Refused for a UNC
    result ("\\\\?\\UNC\\") or anything that is not a drive path."""
    text = final[len(EXTENDED_PREFIX):] if final.startswith(EXTENDED_PREFIX) else final
    if not DRIVE_RE.match(text + ("\\" if len(text) == 2 else "")):
        raise Refused(f"the object resolves to {final}, which is not a drive path")
    return text


def same_path(a, b):
    """Whether two drive paths are the same spelling apart from letter case (and a trailing separator)."""
    return a.rstrip("\\").upper() == b.rstrip("\\").upper()
