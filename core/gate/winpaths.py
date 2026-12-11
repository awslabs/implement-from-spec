# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""winpaths.py: how a path named in a Windows tool call reaches the file it names, in four separate steps.

Owner: the implement-from-spec plugin; this file lives in the plugin's core/gate/ directory. Standard library only
(Python 3.9+). Pure string logic apart from `existing_ancestor`, which is given its lstat-like function by the
caller, so every rule is tested on every host. The approval gate (core/gate/spec-approval-gate.py) and the
PowerShell analysis (core/gate/ps_analysis.py) load it by path (ifs_paths.load_source), never by import.

On Windows a payload's `file_path` and `cwd` arrive with backslashes (also when the hook runs under Git Bash),
Git Bash shows the same directory as /c/..., and a PowerShell or native argument may use either separator. The
gate therefore never compares two spellings directly; every path goes through:

  1. Word formation: the shell's own parsing (quoting, escapes, expansion). For Bash that is the gate's existing
     analysis; for PowerShell it is PowerShell's parser (ps-ast.ps1). Not in this module.
  2. MSYS argument conversion: Git for Windows' runtime rewrites POSIX-looking arguments it passes to a native
     (non-MSYS) executable; arguments to Bash builtins and to MSYS programs (those under the Git installation's
     usr\\bin) are not converted, and those programs resolve POSIX paths through the mount table themselves. The
     gate resolves such a path through the mount table either way (step 3), which is where both forms land.
     MSYS_NO_PATHCONV or MSYS2_ARG_CONV_EXCL set in the command or its environment changes the conversion in ways
     this model does not follow, so such a command is unanalysable (conversion_disabled).
  3. File-system resolution (to_windows): the text a program receives becomes an absolute drive path: "C:\\x",
     "C:/x" and (for an MSYS program or the shell) "/c/x" all give C:\\x, other POSIX paths go through the mount
     table (Mounts: "/" is the Git installation, "/tmp" the user's temporary directory), a relative path joins
     the working directory. What cannot be resolved with confidence raises Unresolvable: a UNC path, a device or
     extended namespace (\\\\?\\, \\\\.\\), a drive-relative "C:x" or bare "C:", a path rooted on the current drive
     ("\\x"), a "//x" path, an alternate data stream, a reserved device name, a component ending in a dot or a
     space, and, in the text the command or payload gave (not the working directory or a mount it is joined to), a
     component that looks like an 8.3 short name ("SETTIN~1.JSO", the heuristic core/platform applies before every
     open).
     check_spelling applies the same rules to a drive or relative path that is then resolved by realpath.
     existing_ancestor splits a path for a new file into its deepest existing directory and the rest, so the
     caller resolves links in the part that exists.
  4. Containment (contained, same): by path component, letter case ignored (NTFS compares names without case;
     a directory with per-directory case sensitivity is refused by core/platform before any open), after
     canonical(): drive letter upper case, backslash separators, "." and ".." folded lexically.

Commands that name C:\\..., C:/... and /c/... reach the same canonical path (test_paths_equal_backslash_forward_
and_msys). An argument that looks like a path the mount table cannot resolve is reported as unanalysable by the
caller rather than guessed.
"""

import ntpath
import re

DRIVE_ABS_RE = re.compile(r"^([A-Za-z]):[\\/]")
DRIVE_ONLY_RE = re.compile(r"^[A-Za-z]:$")
MSYS_DRIVE_RE = re.compile(r"^/([A-Za-z])(?=/|$)")
RESERVED_NAMES = frozenset({"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} |
                           {f"{p}{d}" for p in ("COM", "LPT") for d in "123456789\u00b9\u00b2\u00b3"})
BAD_CHARS = frozenset('<>"|?*') | frozenset(chr(c) for c in range(32))
# A component that may be an 8.3 short name ("PROGRA~1"): a heuristic that can refuse a real long name holding
# "~<digit>", which is the fail-closed side (core/platform/_winpath.py applies the same rule before an open).
SHORT_NAME_RE = re.compile(r"~[0-9]")
CONVERSION_VARIABLES = ("MSYS_NO_PATHCONV", "MSYS2_ARG_CONV_EXCL", "MSYS2_ENV_CONV_EXCL")


class Unresolvable(ValueError):
    """A path the model cannot turn into one absolute drive path with confidence; the caller fails closed."""


class Mounts:
    """The MSYS mount table as Git for Windows sets it up: "/" is the installation directory (git_root), /tmp the
    user's temporary directory, and /<letter> each drive. Both are absolute drive paths."""

    def __init__(self, git_root, temp):
        self.git_root = canonical(git_root) if git_root else None
        self.temp = canonical(temp) if temp else None


def git_root_of(bash):
    """The Git for Windows installation directory holding the bash.exe at `bash` (<root>\\bin\\bash.exe or
    <root>\\usr\\bin\\bash.exe), or None for any other path."""
    if not bash or not is_drive_path(bash):
        return None
    parts = canonical(bash).split("\\")
    if len(parts) < 3 or parts[-1].lower() not in ("bash.exe", "sh.exe", "bash", "sh"):
        return None
    tail = [p.lower() for p in parts[:-1]]
    if len(tail) >= 3 and tail[-2:] == ["usr", "bin"]:
        return _root("\\".join(parts[:-3]))
    if tail[-1] == "bin":
        return _root("\\".join(parts[:-2]))
    return None


def _root(path):
    """An installation directory, with the separator a drive's root needs (C: alone names a current directory)."""
    return (path + "\\" if DRIVE_ONLY_RE.match(path) else path) or None


# ------------------------------------------------------------------------------------------- step 2

def conversion_disabled(names):
    """Whether any of `names` (variables a command assigns or exports, or the environment holds) turns MSYS
    argument conversion off or excludes arguments from it, which this model does not follow."""
    return any(str(name).upper() in CONVERSION_VARIABLES for name in names)


# ------------------------------------------------------------------------------------------- step 3

def _check_components(parts, original):
    for part in parts:
        if part in ("", ".", ".."):
            continue
        if ":" in part:
            raise Unresolvable(f"{original} names an alternate data stream or holds ':' after the drive")
        if BAD_CHARS.intersection(part):
            raise Unresolvable(f"{original} holds a character Windows does not allow in a name")
        if part[-1] in ". ":
            raise Unresolvable(f"{original} has a component ending in a dot or a space: {part!r}")
        if part.partition(".")[0].rstrip(" ").upper() in RESERVED_NAMES:
            raise Unresolvable(f"{original} names a reserved device: {part}")


def _check_given(text):
    """The component rules (ADS, reserved characters and names, trailing dot or space) and the short-name rule for
    every component of path text a command or payload gave, before any "." or ".." is folded."""
    parts = [p for p in re.split(r"[\\/]", text[2:] if DRIVE_ABS_RE.match(text) else text)]
    _check_components(parts, text)
    for part in parts:
        if SHORT_NAME_RE.search(part):
            raise Unresolvable(f"{text} has a component that may be an 8.3 short name: {part}")


def check_spelling(text):
    """Unresolvable for a drive or relative path that to_windows would refuse (a UNC, device-namespace, rooted or
    drive-relative path, an alternate data stream, a reserved name, a trailing dot or space, a short name); the
    text otherwise, unchanged, for a caller that resolves it itself (the gate's realpath). A "/x" path is not
    handled here: it needs the mount table (to_windows with native=False)."""
    if not isinstance(text, str) or not text or "\0" in text:
        raise Unresolvable("an empty path")
    if text.startswith(("\\\\", "//")):
        raise Unresolvable(f"{text} is a UNC or device-namespace path")
    if not DRIVE_ABS_RE.match(text):
        if re.match(r"^[A-Za-z]:", text):
            raise Unresolvable(f"{text} is relative to the current directory of drive {text[0].upper()}:")
        if text.startswith(("\\", "/")):
            raise Unresolvable(f"{text} is rooted on the current drive")
    _check_given(text)
    return text


def canonical(path):
    """An absolute drive path in canonical form: drive letter upper case, backslashes, "." and ".." folded
    lexically (they do not cross the drive root), no trailing separator except after the drive. Unresolvable for
    anything that is not an absolute drive path, a bare "C:" included: Windows reads it as the current directory of
    drive C:, not its root."""
    text = str(path).replace("/", "\\")
    if not DRIVE_ABS_RE.match(text):
        raise Unresolvable(f"{path} is not an absolute path with a drive letter")
    drive, rest = text[0].upper() + ":", text[2:]
    parts = []
    for part in rest.split("\\"):
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part)
    _check_components(parts, path)
    return drive + "\\" + "\\".join(parts)


def to_windows(text, cwd, mounts, native):
    """Step 3: the absolute drive path the text a program received names. `cwd` is the working directory (an
    absolute drive path, or None when a relative path is not expected); `native` says whether the program is a
    native executable (which reads "/x" as the root of the current drive, a form refused here) or the shell or
    an MSYS program (which reads it through the mount table). Raises Unresolvable (module docstring)."""
    if not isinstance(text, str) or not text or "\0" in text:
        raise Unresolvable("an empty path")
    raw = text
    if raw.startswith(("\\\\", "//")) or raw.startswith(("\\\\?\\", "\\\\.\\")):
        raise Unresolvable(f"{text} is a UNC or device-namespace path")
    if DRIVE_ABS_RE.match(raw):
        _check_given(raw)
        return canonical(raw)
    if re.match(r"^[A-Za-z]:", raw):
        raise Unresolvable(f"{text} is relative to the current directory of drive {raw[0].upper()}:")
    if raw.startswith("\\"):
        raise Unresolvable(f"{text} is rooted on the current drive")
    if raw.startswith("/"):
        if native:
            raise Unresolvable(f"{text} reaches a native program unconverted, which reads it from the current drive")
        _check_given(raw)
        drive = MSYS_DRIVE_RE.match(raw)
        if drive:
            return canonical(drive.group(1).upper() + ":\\" + raw[drive.end():])
        if mounts is None:
            raise Unresolvable(f"{text} needs the MSYS mount table, which is not known")
        if (raw == "/tmp" or raw.startswith("/tmp/")) and mounts.temp:
            return canonical(mounts.temp + "\\" + raw[len("/tmp"):])
        if mounts.git_root:
            return canonical(mounts.git_root + "\\" + raw)
        raise Unresolvable(f"{text} needs the Git for Windows installation directory, which is not known")
    if cwd is None:
        raise Unresolvable(f"{text} is relative and no working directory is known")
    _check_given(raw)
    return canonical(canonical(cwd) + "\\" + raw)


def existing_ancestor(path, exists):
    """(the deepest existing directory of a canonical path, the components below it). `exists(path)` answers
    whether a path exists (the caller's lstat); a new file is resolved through the directories that exist."""
    path = canonical(path)
    drive, rest = path[:2], [p for p in path[3:].split("\\") if p]
    for k in range(len(rest), -1, -1):
        probe = drive + "\\" + "\\".join(rest[:k])
        if exists(probe):
            return probe, rest[k:]
    return drive + "\\", rest


# ------------------------------------------------------------------------------------------- step 4

def key(path):
    """The comparison form of a canonical path: letter case folded (NTFS's default)."""
    return canonical(path).casefold()


def same(a, b):
    return key(a) == key(b)


def contained(path, root):
    """Whether path is root or lies below it, compared by component without letter case."""
    p, r = key(path).split("\\"), key(root).split("\\")
    p, r = [x for x in p if x], [x for x in r if x]
    return len(p) >= len(r) and p[:len(r)] == r


def is_drive_path(text):
    """Whether text is an absolute drive path ("C:\\x", "C:/x"); a bare "C:" is drive-relative and is not."""
    return bool(DRIVE_ABS_RE.match(text or ""))


def basename(path):
    return ntpath.basename(path)
