# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""commands.py: the executables the plugin starts, resolved to trusted absolute paths, and the arguments they get.

    resolve(name, search_dirs, repo=None, cwd=None) -> Tool(path, kind)
        name must be a bare file name (bare_name_problem): no separator and, on Windows, no ":" (D:git.exe is a path
        relative to drive D's current directory, which os.path.join would not keep inside a search directory, and a:b
        names a stream); Refused otherwise. The first candidate in search_dirs (absolute directories only, in order,
        each read through path_entry; a relative entry is skipped) that is a regular, executable file whose path and
        target both lie outside the repository and the working directory, and that ownership.trusted_file accepts for
        both the candidate and its target. On Windows the candidates are name plus each of BATCH_AND_EXE_SUFFIXES (a
        fixed list, not PATHEXT, which a repository's settings could set) unless the name already ends in one. kind is
        "batch" for a .cmd or .bat file on Windows, else "executable". PlatformError naming every refused candidate
        and why, or "not found"
    argv(tool, args) -> list
        [tool.path, *args]; Refused for an argument that is not a string or holds NUL, and, for a batch wrapper,
        for any argument check_batch_args refuses
    check_batch_args(args)
        Refused for an argument to a .cmd or .bat wrapper holding a character cmd.exe interprets (BATCH_UNSAFE) or a
        control character. Windows runs a batch file through cmd.exe whatever the caller asks, and cmd.exe parses
        the command line again; only a conservative character set reaches it. Where the vendor ships a real
        executable or a module entry point (node with the CDK CLI script, java with the Gradle wrapper jar), the
        caller uses that form instead
    inside(path, root)  whether path is root or below it, compared without letter case on Windows
    path_entry(entry)   a PATH entry as every search here reads it: surrounding white space removed, then one pair of
        surrounding double quotes. Windows accepts a quoted entry (an installer quotes a directory that holds the
        separator, and cmd.exe searches it unquoted); read literally it would be a relative name and never searched,
        so one program would report a tool found that another reports missing. A POSIX entry is never quoted in
        practice; the same rule applies there so host.find_on_path keeps the reading it always had
    path_entries(path_value, absolute=True, sep=os.pathsep, isabs=os.path.isabs, quoted_separators=None)
            -> (entries, skipped)
        PATH split on sep, each entry through path_entry, empty entries dropped, in order. With quoted_separators
        the split is quote-aware, as TM-107 describes for Windows: a separator between double quotes belongs to the
        entry, and the quotes are then removed from it, so "C:\\Tools;SDK";C:\\bin is the two entries C:\\Tools;SDK
        and C:\\bin; an entry whose quote is never closed is malformed and goes to skipped, never searched. The default
        (None) is quote-aware for a tool search under the Windows rules (sep ";", absolute=True), the reading of
        cmd.exe, which searches a quoted directory holding ";"; it is the plain split for absolute=False, whose
        caller repeats PowerShell's command search, which splits PATH on every separator ("_pathCacheKey.Split(
        Path.PathSeparator, StringSplitOptions.RemoveEmptyEntries)", CommandDiscovery.GetLookupDirectoryPaths,
        github.com/PowerShell/PowerShell, src/System.Management.Automation/engine/CommandDiscovery.cs, read
        2026-12-08), and for POSIX PATH (sep ":"), which has no quoting. With absolute=True (what
        resolve and find_on_path search) an entry that is not absolute is moved to skipped, so a caller can name
        the narrowed PATH in its error; absolute=False keeps relative entries for a caller that resolves them the
        way its shell does (PowerShell's command search resolves them against the current location). sep and isabs
        let the Windows rules be tested on any host
    first_match(names, search_dirs) -> path or None
        the file a shell's PATH search reaches: the first directory of search_dirs (absolute, in order, each read
        through path_entry) holding any of names, and in it the first of names, in the order given. The caller
        builds names and the directory list the way its shell does (the approval gate does PowerShell's: relative
        entries resolved, .ps1, then PATHEXT); nothing is skipped for being untrusted, so a refused file is never
        passed over for a later one
    trust_problem(path, repo=None, cwd=None) -> reason or None
        why a found file cannot be relied on: it (or its target) lies inside the repository or the working
        directory, or ownership.file_problem refuses it (the file, its directory or a directory above), with the
        reason it gives; resolve() applies the same test

The check runs on every host, so a configuration that would be refused on Windows is refused on macOS and Linux too
(pure logic, tested everywhere).
"""

import collections
import os

from . import WINDOWS, PlatformError, Refused, ownership

Tool = collections.namedtuple("Tool", "path kind")
BATCH_SUFFIXES = (".cmd", ".bat")
BATCH_AND_EXE_SUFFIXES = (".exe", ".com", ".cmd", ".bat")
# cmd.exe's metacharacters: variable expansion (% and, where delayed expansion is enabled, !), escape (^), command
# separators and pipes (& |), redirections (< >) and quoting ("); control characters end or split a line. Parentheses
# are left out: inside the quotes subprocess puts around an argument with a space they are literal, and
# "Program Files (x86)" holds them.
BATCH_UNSAFE = frozenset('%!^&|<>"') | frozenset(chr(c) for c in range(32)) | {"\x7f"}


def _norm(path, fold):
    path = os.path.normpath(path)
    return path.upper() if fold else path


def inside(path, root, fold=None):
    fold = WINDOWS if fold is None else fold
    p, r = _norm(path, fold), _norm(root, fold)
    return p == r or p.startswith(r.rstrip("\\/") + os.sep)


def batch_kind(path, windows=None):
    windows = WINDOWS if windows is None else windows
    return "batch" if windows and path.lower().endswith(BATCH_SUFFIXES) else "executable"


def check_batch_args(args):
    for arg in args:
        if not isinstance(arg, str):
            raise Refused(f"{arg!r} is not a string")
        bad = sorted(set(arg) & BATCH_UNSAFE)
        if bad:
            shown = ", ".join(repr(ch) for ch in bad)
            raise Refused(f"the argument {arg!r} holds {shown}, which cmd.exe would interpret; a batch wrapper gets "
                          "only plain arguments")


def candidates(name, windows=None):
    windows = WINDOWS if windows is None else windows
    if not windows or name.lower().endswith(BATCH_AND_EXE_SUFFIXES):
        return [name]
    return [name + suffix for suffix in BATCH_AND_EXE_SUFFIXES]


def _runnable(candidate):
    return os.path.isfile(candidate) and (WINDOWS or os.access(candidate, os.X_OK))


def trust_problem(path, repo=None, cwd=None):
    real = os.path.realpath(path)
    excluded = [os.path.realpath(d) for d in (repo, cwd) if d]
    if any(inside(p, root) for root in excluded for p in (os.path.abspath(path), real)):
        return "inside the repository or the working directory"
    for checked in (real, os.path.abspath(path)):
        problem = ownership.file_problem(checked)
        if problem:
            return problem
    return None


def bare_name_problem(name, windows=None):
    """Why `name` is not a bare tool name that a search can join to a directory and stay in it, or None: not a
    non-empty string, a path separator, or on Windows a ":" (a drive-relative path or a stream)."""
    windows = WINDOWS if windows is None else windows
    if not isinstance(name, str) or not name or "\0" in name:
        return f"{name!r} is not a bare tool name"
    separators = ("\\", "/") if windows else (os.sep,) + ((os.altsep,) if os.altsep else ())
    if any(sep in name for sep in separators):
        return f"{name!r} is not a bare tool name: it holds a path separator"
    if windows and ":" in name:
        return f"{name!r} is not a bare tool name: a ':' makes it drive-relative or a stream on Windows"
    return None


def _split_quoted(path_value, sep):
    """(entries, malformed) of a Windows PATH: split on sep outside double quotes, the quotes removed from each
    entry; text after a quote that is never closed is malformed."""
    entries, current, quoted = [], [], False
    for ch in path_value:
        if ch == '"':
            quoted = not quoted
            current.append(ch)
        elif ch == sep and not quoted:
            entries.append("".join(current))
            current = []
        else:
            current.append(ch)
    malformed = []
    if quoted:
        malformed.append("".join(current))
    else:
        entries.append("".join(current))
    # Every quote goes, as cmd.exe's split reads them; path_entry, the reading where no quote-aware split ran,
    # removes only one surrounding pair.
    return [entry.strip().replace('"', "") for entry in entries], [m.strip() for m in malformed if m.strip()]


def path_entry(entry):
    # One surrounding pair only (module docstring); _split_quoted, the quote-aware split, removes every quote instead.
    entry = entry.strip()
    if len(entry) >= 2 and entry[0] == entry[-1] == '"':
        entry = entry[1:-1]
    return entry


def path_entries(path_value, absolute=True, sep=os.pathsep, isabs=os.path.isabs, quoted_separators=None):
    entries, skipped = [], []
    if quoted_separators is None:
        quoted_separators = sep == ";" and absolute
    if quoted_separators:
        # cmd.exe's reading (module docstring): quotes are removed per entry, after a split outside quotes only.
        raw, skipped = _split_quoted(path_value or "", sep)
    else:
        raw = [path_entry(entry) for entry in (path_value or "").split(sep)]
    for entry in raw:
        if entry:
            (skipped if absolute and not isabs(entry) else entries).append(entry)
    return entries, skipped


def _runnable_candidates(names, search_dirs):
    """Every runnable file the search reaches, in search order: each absolute directory of search_dirs, and in it
    each of names. resolve and first_match differ only in what they do with a candidate."""
    for directory in search_dirs:
        if not isinstance(directory, str):
            continue
        directory = path_entry(directory)
        if not directory or not os.path.isabs(directory):
            continue
        for candidate_name in names:
            candidate = os.path.join(directory, candidate_name)
            if _runnable(candidate):
                yield candidate


def first_match(names, search_dirs):
    for candidate in _runnable_candidates(names, search_dirs):
        return os.path.abspath(candidate)
    return None


def resolve(name, search_dirs, repo=None, cwd=None):
    problem = bare_name_problem(name)
    if problem:
        raise Refused(problem)
    refused = []
    for candidate in _runnable_candidates(candidates(name), search_dirs):
        problem = trust_problem(candidate, repo, cwd)
        if problem:
            refused.append(f"{candidate} ({problem})")
        else:
            return Tool(os.path.abspath(candidate), batch_kind(candidate))
    if refused:
        raise PlatformError(f"{name} refused: {'; '.join(refused)}")
    raise PlatformError(f"{name} not found")


def argv(tool, args):
    args = list(args)
    for arg in args:
        if not isinstance(arg, str) or "\0" in arg:
            raise Refused(f"{arg!r} is not a string without NUL")
    if tool.kind == "batch":
        check_batch_args(args)
        check_batch_args([tool.path])
    return [tool.path, *args]
