# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""_windows_childenv.py: the Windows minimal environment.

SystemRoot is always set: "If you need to launch an application with a specified environment on Windows, you
must include a valid SystemRoot" (docs.python.org/3/library/subprocess.html, Popen env, read 2026-12-02). With it:
SystemDrive, ComSpec (System32\\cmd.exe, which runs the .cmd and .bat wrappers), a fixed PATHEXT, PATH (the tool's
directories, then System32 and the Windows directory), a private TEMP and TMP, and, when the tool needs a home,
USERPROFILE, APPDATA and LOCALAPPDATA inside that private home. NoDefaultCurrentDirectoryInExePath is set, so a
cmd.exe launcher (a tool's .cmd or .bat wrapper) that starts a helper by bare name does not search the working
directory, often the repository, before PATH: "If this function returns TRUE, cmd.exe uses the path ".;%PATH%" for
the executable search", and the variable's "existence ... is checked, and not its value"
(NeedCurrentDirectoryForExePathW,
learn.microsoft.com/en-us/windows/win32/api/processenv/nf-processenv-needcurrentdirectoryforexepathw, read
2026-12-08), and CreateProcess consults the same function for a relative name ("it will automatically search for
the executable, calling this function to determine the search path", same page). The directory a program was
loaded from, which CreateProcess searches first, is not affected; it is the tool's own trusted directory. The
Windows directory comes from GetSystemWindowsDirectoryW, never from the parent's SystemRoot variable. Pure apart
from that one lookup, which a caller (and the tests) can supply as system_root.
"""

PATHEXT = ".COM;.EXE;.BAT;.CMD"


def base(tool_dirs, temp_dir, home=None, system_root=None):
    if system_root is None:
        from . import _win32
        system_root = _win32.windows_directory()
    system32 = system_root.rstrip("\\") + "\\System32"
    env = {"SystemRoot": system_root, "SystemDrive": system_root[:2], "ComSpec": system32 + "\\cmd.exe",
           "PATHEXT": PATHEXT, "PATH": ";".join(dict.fromkeys(list(tool_dirs) + [system32, system_root])),
           "TEMP": temp_dir, "TMP": temp_dir, "NoDefaultCurrentDirectoryInExePath": "1"}
    if home is not None:
        home = home.rstrip("\\")
        env.update(USERPROFILE=home, APPDATA=home + "\\AppData\\Roaming", LOCALAPPDATA=home + "\\AppData\\Local")
    return env
