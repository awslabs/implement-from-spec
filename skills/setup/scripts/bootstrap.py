#!/usr/bin/env python3
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""bootstrap.py: the setup skill's first step on every platform. Checks that the python3 running it is new
enough (3.9 or later; 3.13 or later on native Windows, the platform layer's minimum), then hands every argument
to core/deps/doctor.py, run isolated (-I) with the same interpreter. A python3 that is too old gets the command
that installs a current one on this platform and exit 69; the script never installs anything itself.

Usage:
  python3 -I <plugin-root>/skills/setup/scripts/bootstrap.py --stack cdk --json
  python3 -I <plugin-root>/skills/setup/scripts/bootstrap.py --check     only the python3 check, no doctor
  py -3 -I <plugin-root>/skills/setup/scripts/bootstrap.py --link-python3   native Windows, your own terminal

--link-python3 (native Windows only) makes `python3` resolve on PATH to the installed interpreter running this
script, by creating python3.exe as a hard link beside its python.exe (core/deps/depslib.py, "python3 on Windows",
says why there and why a hard link). The python.org full installer provides python.exe and py.exe but no python3,
and every hook and skill command starts `python3`; a hook that cannot start blocks every tool call, so this runs
from the user's own terminal with any interpreter that does start (py -3 or python), never from a hook. The verdict
is depslib.python3_link_offer's, the one the doctor reports. It refuses an interpreter inside the working
directory's project (it or an ancestor below the user's home holding .git or .claude) or under the plugin, a virtual
environment, a directory not on PATH, a python3 earlier on PATH (python3 with any of the suffixes the plugin's own
search tries, or none), and an existing python3.exe that is another file, and it never elevates. Exit 0 when
python3.exe is (now) that interpreter, 69 when it is not, 2 on POSIX.

The options are those of bootstrap.sh, which it replaces as the skill's entry point: --check as the first
argument, every other argument passed to the doctor unchanged, and the same exit codes (69 for a missing or old
python3, 1 for an incomplete plugin, otherwise the doctor's own). It cannot catch what bootstrap.sh caught before
any Python ran: on macOS, /usr/bin/python3 without the Command Line Tools opens Apple's install dialog instead of
starting, and on Windows the Microsoft Store placeholder opens the Store; in both cases this script never runs and
the skill shows the shell's message.

Written for the oldest interpreter that may run it (no f-strings or annotations), so a python3 that is too old
still prints the guidance instead of a syntax error. Imports only os and sys at module level; after the version
check, importlib.util and importlib.machinery load core/deps/doctor.py (on Windows) and, for --link-python3,
core/deps/depslib.py by path, compiled from source with no bytecode read or written.
"""
import os
import sys

MIN_POSIX = (3, 9)       # docs/design-notes.md, "Python minimum": the python3 macOS ships by default
MIN_WINDOWS = (3, 13)    # core/platform: the Windows implementation's minimum
EX_UNAVAILABLE = 69      # the core scripts' exit code for a missing prerequisite
EX_USAGE = 2
# Whether os.execv replaces this process in place. On Windows it starts a new process and ends this one, so the
# caller sees the exit before the doctor's output.
EXEC_REPLACES = sys.platform != "win32"

GUIDANCE = {
    "darwin": ("Install Apple's Command Line Tools, which provide python3 (3.9) and git:\n"
               "  xcode-select --install\n"
               "or install Python from https://www.python.org/downloads/macos/ (needs administrator rights).\n"),
    "debian": "Install python3 with your package manager (needs sudo):\n  sudo apt-get install -y python3\n",
    "rpm": ("Install python3 with your package manager (needs sudo):\n"
            "  sudo dnf install -y python3    (sudo yum install -y python3 on Amazon Linux 2)\n"),
    "win32": ("Install Python 3.13 or later for your user (no administrator rights needed):\n"
              "  winget install --id Python.Python.3.13 -e --scope user\n"
              "or the installer from https://www.python.org/downloads/windows/ with \"Add python.exe to PATH\".\n"
              "Then open a new terminal, and turn off the python3 App Execution Alias in Settings if it still opens\n"
              "the Microsoft Store.\n"),
}


def minimum():
    return MIN_WINDOWS if sys.platform == "win32" else MIN_POSIX


def family():
    """Which guidance applies: the platform, and on Linux the distribution family from /etc/os-release."""
    if sys.platform in ("darwin", "win32"):
        return sys.platform
    try:
        with open("/etc/os-release", encoding="utf-8") as fh:
            text = fh.read().lower()
    except OSError:
        text = ""
    for line in text.splitlines():
        if line.startswith(("id=", "id_like=")) and ("debian" in line or "ubuntu" in line):
            return "debian"
    return "rpm"


def version_text(version):
    return "Python %d.%d.%d" % tuple(version[:3])


def plugin_root(script):
    """The plugin root, three levels above this file's resolved directory (skills/setup/scripts)."""
    here = os.path.dirname(os.path.realpath(script))
    return os.path.dirname(os.path.dirname(os.path.dirname(here)))


def run_doctor(doctor, args):
    """The doctor with this interpreter. POSIX replaces this process with `python3 -I doctor.py`, as
    bootstrap.sh's exec did, so the doctor's exit code and output are the skill's directly. Windows has no exec
    that replaces the process (EXEC_REPLACES), and a child process would add a subprocess call site, so the doctor
    is loaded by path and run in this process; it is then as isolated as this interpreter, which the skill starts
    with -I."""
    sys.stdout.flush()
    sys.stderr.flush()
    if EXEC_REPLACES:
        os.execv(sys.executable, [sys.executable, "-I", doctor] + list(args))  # the running interpreter, fixed flags, no shell  # nosemgrep: python.lang.security.audit.dangerous-os-exec-audit
    return load_source("implement_from_spec_doctor", doctor).main(list(args))


def load_source(name, path):
    """The module at path, registered as `name`, compiled from its source: no bytecode is read or written, so no
    .pyc file can stand in for the plugin's code and no __pycache__ is written into the plugin's tree (the shape
    core/deps' _depslib bootstrap uses). A file that cannot be read or compiled raises, and `name` is removed
    from sys.modules again. Imported here, not at module level, so only an interpreter that passed the version check
    reaches the import machinery; the public importlib APIs, not its private bootstrap modules."""
    import importlib.machinery
    import importlib.util

    class SourceOnly(importlib.machinery.SourceFileLoader):
        def get_code(self, fullname):
            return self.source_to_code(self.get_data(self.path), self.path)

    spec = importlib.util.spec_from_loader(name, SourceOnly(name, path))
    module = sys.modules[name] = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


def load_depslib(root):
    """core/deps/depslib.py by file path, compiled from source, adding nothing to sys.path (the doctor's own
    loader does the same)."""
    return load_source("depslib", os.path.join(root, "core", "deps", "depslib.py"))


def link_python3(root, windows=None, environ=None, cwd=None, interpreter=None, user_home=None):
    """--link-python3: the plan of depslib.python3_link_offer (the doctor's own, so both compute the plugin root
    from depslib's resolved location and give one verdict), then the link; returns the exit code. root locates
    depslib. windows, environ, cwd, interpreter and user_home default to this process's; a test passes others."""
    if not (sys.platform == "win32" if windows is None else windows):
        sys.stderr.write("bootstrap: --link-python3 is for native Windows; on macOS, Linux and WSL python3 is the "
                         "interpreter's own name\n")
        return EX_USAGE
    dl = load_depslib(root)
    environ = os.environ if environ is None else environ
    plan = dl.python3_link_offer(environ.get("PATH", ""), interpreter=interpreter, cwd=cwd, user_home=user_home)
    ok, message = dl.make_python3_link(plan)
    (sys.stdout if ok else sys.stderr).write(("python3: " if ok else "bootstrap: python3 not linked: ")
                                             + message + "\n")
    return 0 if ok else EX_UNAVAILABLE


def main(argv=None, script=__file__, version=None):
    """version: the interpreter's version_info; a test passes an older one."""
    args = list(sys.argv[1:] if argv is None else argv)
    version = tuple(sys.version_info if version is None else version)
    need = minimum()
    if version[:2] < need:
        sys.stderr.write("bootstrap: python3 is %s; %d.%d or later is required.\n"
                         % (version_text(version), need[0], need[1]))
        sys.stderr.write(GUIDANCE[family()])
        return EX_UNAVAILABLE
    if args[:1] == ["--check"]:
        sys.stdout.write("python3 ok: %s (%s)\n" % (version_text(version), sys.executable))
        return 0
    root = plugin_root(script)
    if args[:1] == ["--link-python3"]:
        if len(args) > 1:
            sys.stderr.write("bootstrap: --link-python3 takes no other argument\n")
            return EX_USAGE
        return link_python3(root)
    doctor = os.path.join(root, "core", "deps", "doctor.py")
    if not os.path.isfile(doctor):
        sys.stderr.write("bootstrap: core/deps/doctor.py not found under %s; the plugin is incomplete\n" % root)
        return 1
    return run_doctor(doctor, args)


if __name__ == "__main__":
    sys.exit(main())
