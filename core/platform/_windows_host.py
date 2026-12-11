# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""_windows_host.py: the Windows facts of host.py.

The version is sys.getwindowsversion(); the architecture is the native one (GetNativeSystemInfo), not
PROCESSOR_ARCHITECTURE. PowerShell editions are looked for at fixed locations derived from the system directory
and the Program Files known folder, never from PATH: Windows PowerShell 5.1 at
System32\\WindowsPowerShell\\v1.0\\powershell.exe, PowerShell 7 at <Program Files>\\PowerShell\\7\\pwsh.exe. Git
Bash: CLAUDE_CODE_GIT_BASH_PATH as Claude Code honours it, else <Program Files>\\Git\\bin\\bash.exe, else derived
from the git.exe the PATH finds (<root>\\cmd\\git.exe or <root>\\bin\\git.exe, bash at <root>\\bin\\bash.exe).
python3 is looked up on PATH with .exe (the working directory is not searched); an App Execution Alias is
recognised by its reparse tag (IO_REPARSE_TAG_APPEXECLINK), whether it is a working install-manager alias or the
Store placeholder is settled by probing it (host.detect(probe_python=True)).
"""

import os
import sys

from . import _win32 as w
from . import host


def _git_bash(program_files):
    found = host.git_bash_from_env(os.environ.get("CLAUDE_CODE_GIT_BASH_PATH", ""))
    if found:
        return found
    fixed = os.path.join(program_files, "Git", "bin", "bash.exe")
    if os.path.isfile(fixed):
        return fixed
    git = host.find_on_path("git", os.environ.get("PATH", ""), (".exe",))
    if git:
        root = os.path.dirname(os.path.dirname(git))
        derived = os.path.join(root, "bin", "bash.exe")
        if os.path.isfile(derived):
            return derived
    return None


def _is_alias(path):
    try:
        return getattr(os.lstat(path), "st_reparse_tag", 0) == w.IO_REPARSE_TAG_APPEXECLINK
    except OSError:
        return False


def facts():
    ver = sys.getwindowsversion()
    system32 = w.system_directory()
    program_files = w.known_folder(w.FOLDERID_ProgramFiles)
    shells = [("Desktop", os.path.join(system32, "WindowsPowerShell", "v1.0", "powershell.exe")),
              ("Core", os.path.join(program_files, "PowerShell", "7", "pwsh.exe"))]
    python3 = host.find_on_path("python3", os.environ.get("PATH", ""), (".exe",))
    return {"system": "windows", "version": f"{ver.major}.{ver.minor}", "build": ver.build,
            "arch": w.native_architecture(), "wsl": False,
            "powershell": [(edition, path) for edition, path in shells if os.path.isfile(path)],
            "git_bash": _git_bash(program_files), "python3": python3,
            "python3_alias": bool(python3) and _is_alias(python3)}
