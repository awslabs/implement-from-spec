# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""host.py: what the plugin runs on.

    detect(probe_python=False) -> Host     the record for this process's host, computed once per call
    Host fields: system ("macos", "linux", "windows" or sys.platform), version (kernel release on POSIX,
        "major.minor" on Windows), build (the Windows build number, else None), arch ("x64", "arm64", ...),
        wsl (a Linux kernel built for WSL), powershell (a tuple of (edition, path) found at their fixed install
        locations: "Desktop" for Windows PowerShell 5.1, "Core" for PowerShell 7), git_bash (path or None),
        python3 (the path PATH finds, the working directory never searched, or None), python3_alias (it is an App
        Execution Alias), python3_version ("3.13.1" when probed and working, else None), python3_status
        (python3_status() below)
    python3_status(path, alias, probed, version)   "missing", "unprobed", "working", "store-placeholder" (an alias
        that does not run an interpreter: the Microsoft Store stub) or "broken"
    git_bash_from_env(value)   CLAUDE_CODE_GIT_BASH_PATH as Claude Code honours it: only when it names an existing
        file called bash.exe, sh.exe, bash or sh (code.claude.com/docs/en/env-vars, CLAUDE_CODE_GIT_BASH_PATH,
        read 2026-12-02); any other value is ignored
    tool_powershell(powershell)   the (edition, path) of detect().powershell that Claude Code's PowerShell tool runs:
        PowerShell 7 when it is installed, else Windows PowerShell 5.1 ("auto-detects pwsh.exe for PowerShell 7+ with a
        fallback to powershell.exe for PowerShell 5.1", code.claude.com/docs/en/tools-reference, PowerShell tool, read
        2026-12-03), or None when neither is at its fixed location. The two parse different languages (7 accepts
        && and ||, which 5.1 rejects), so a caller that reads a command for the tool parses it with this engine
    find_on_path(name, path_value, suffixes)   the first absolute PATH entry (commands.path_entries) holding name
        (plus a suffix); relative entries are skipped, so the working directory is never searched (shutil.which on
        Windows searches it first); None for a name that is not bare (commands.bare_name_problem: a separator, or
        on Windows a drive-relative D:git), which would not stay in the directory it is joined to
    system_directory()   the Windows system directory (GetSystemDirectoryW, C:\\Windows\\System32 on a default
        install), read from the operating system, never from SystemRoot or another variable the caller's environment
        could set; None on any other host, which has none. process.batch_command takes cmd.exe from it
    pwsh_on_path(path_value)   the pwsh.exe (pwsh elsewhere) find_on_path finds: the PowerShell 7 a program started
        with this PATH runs for "pwsh", which the approval gate compares with the engine at its install location

A placeholder is told apart from a working alias by running the candidate (`-I -c`, a version print, a time limit),
not by its location. Nothing here decides the implementation the layer uses (that is sys.platform, in __init__).
"""

import collections
import os

from . import WINDOWS, implementation

Host = collections.namedtuple("Host", "system version build arch wsl powershell git_bash python3 python3_alias "
                                      "python3_version python3_status")
GIT_BASH_NAMES = ("bash.exe", "sh.exe", "bash", "sh")
VERSION_SCRIPT = "import sys; print('%d.%d.%d' % sys.version_info[:3])"
PROBE_SECONDS = 10
# The PowerShell editions in the order Claude Code's PowerShell tool prefers them (tool_powershell).
TOOL_POWERSHELL_ORDER = ("Core", "Desktop")


def git_bash_from_env(value):
    if not value or os.path.basename(value).lower() not in GIT_BASH_NAMES or not os.path.isfile(value):
        return None
    return value


def find_on_path(name, path_value, suffixes=("",)):
    from . import commands  # here, not at the top: importing host must not load the ownership implementation
    if commands.bare_name_problem(name):
        # A drive-relative D:git or a name with a separator would not stay in the PATH directory it is joined to.
        return None
    for entry in commands.path_entries(path_value)[0]:
        for suffix in suffixes:
            candidate = os.path.join(entry, name + suffix)
            if os.path.isfile(candidate):
                return candidate
    return None


def system_directory():
    if not WINDOWS:
        return None
    from . import _win32  # here, not at the top: importing host must load no Windows binding on another host
    return _win32.system_directory()


def pwsh_on_path(path_value):
    return find_on_path("pwsh", path_value, (".exe",) if WINDOWS else ("",))


def tool_powershell(powershell):
    for wanted in TOOL_POWERSHELL_ORDER:
        for edition, path in powershell or ():
            if edition == wanted and path:
                return edition, path
    return None


def python3_status(path, alias, probed, version):
    if path is None:
        return "missing"
    if not probed:
        return "unprobed"
    if version is not None:
        return "working"
    return "store-placeholder" if alias else "broken"


def probe_version(path):
    """The version the interpreter at path reports with -I, or None when it does not run or prints something else."""
    import subprocess
    try:
        # Argument list, an absolute interpreter path found outside the working directory, fixed arguments
        done = subprocess.run([path, "-I", "-c", VERSION_SCRIPT], stdin=subprocess.DEVNULL,  # nosec B603 - argument list, no shell  # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit
                              capture_output=True, timeout=PROBE_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    text = done.stdout.decode("ascii", "replace").strip()
    parts = text.split(".")
    if done.returncode != 0 or len(parts) != 3 or not all(p.isdigit() for p in parts):
        return None
    return text


def detect(probe_python=False):
    facts = implementation("host").facts()
    python3 = facts["python3"]
    version = probe_version(python3) if probe_python and python3 else None
    return Host(facts["system"], facts["version"], facts["build"], facts["arch"], facts["wsl"],
                tuple(facts["powershell"]), facts["git_bash"], python3, facts["python3_alias"], version,
                python3_status(python3, facts["python3_alias"], probe_python, version))
