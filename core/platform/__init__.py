# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""core/platform: every operation whose implementation differs between POSIX hosts and native Windows.

Owner: the implement-from-spec plugin; this package lives in the plugin's core/ directory. Standard library only
(Python 3.9+ on POSIX hosts, 3.13+ on Windows). One public module per concern, each a thin selector over a POSIX
and a Windows implementation module:

    host.py        detect()                         an immutable record of the host: system, version, architecture,
                                                    WSL, PowerShell editions, Git Bash, the python3 the PATH finds
    locations.py   state_root(), review_root(), ... the plugin's state, review, cache and temporary roots
    locking.py     exclusive(path, timeout)         an exclusive lock on a permanent lock file; LockTimeout
    secure_fs.py   make_private_dir, create_private_file, write_private_atomic, read_private, verify_private,
                   make_read_only_tree, release_read_only_tree, link_or_copy
    ownership.py   owned_by_me, trusted, trusted_file, file_problem   "mine or an administrator's, and writable by
                                                    no one else", for a tool also the directories above it
    safe_open.py   open_below(root, rel, mode)      open a file below a root, no link or reparse point on the way
    process.py     run(argv, cwd, env, timeout, ...)  a child with time, output, memory, CPU and process limits that
                                                    ends with its whole tree
    childenv.py    build(tool, tool_dirs, temp_dir, ...)  the minimal environment a tool child starts with
    commands.py    resolve(name, dirs, ...), argv(tool, args)  trusted absolute tool paths; batch-wrapper checks

The implementation is chosen once per process from sys.platform, never from an environment variable a repository's
settings could set: "win32" selects the _windows_* modules, every other value (macOS, Linux, WSL, Cygwin and MSYS
Pythons included, which report a POSIX os.name) the _posix_* modules. Implementation modules are imported only when
the public module that needs them is first imported, so importing this package loads nothing platform-specific and
the gate's start-up time grows on no host. Every ctypes binding lives in _win32.py; the Windows rules that need no
operating-system call (path admission, access-control decisions on parsed descriptors, batch-argument checks, the
minimal environment) live in pure modules (_winpath.py, _acl.py, _windows_childenv.py, commands.check_batch_args)
and are tested on every host.

The plugin's modules load it through core/platform/_loader.py (load(concern)), never by importing it themselves:
the gate, the dispatcher and the isolation hook through core/gate/ifs_paths.py, setup's scripts through
core/deps/depslib.py, the scripts under core/scripts/ directly or through review-snapshot.py. The loader registers
the package as core.platform, once per process, compiles every module of it from source (no bytecode is read or
written) and refuses a core.platform loaded from another directory; _loader.py's docstring holds the contract (the
test suites load the package by path under their own names). Never put core/ itself on sys.path: the package name
would then shadow the standard library's platform module.

No module outside this package imports fcntl, msvcrt, resource or ctypes, or calls os.getuid, os.geteuid,
os.killpg, os.setsid or os.symlink: the development repository's component check enforces that list.

Errors from the environment and from untrusted input are OSError subclasses, so a caller's existing OSError
handling, which fails closed, also covers them: PlatformError (the base), Refused (an object, path or argument a
protection rule refuses), LockTimeout (a lock not acquired in time) and Unsupported (an operation this host cannot
express safely; it is refused, never emulated). ValueError is reserved for a programming error in the caller's own
code — an argument combination the plugin's contract forbids outright, not a condition the environment or an
untrusted input can produce (process.run's bad timeout/output_limit or mismatched stdout_path/stderr_path,
safe_open.open_below's bad mode, _win32.private_sddl/private_security's deny_execute on a directory): it is not
meant to be caught, the same way a TypeError from a wrong argument type is not.
"""

import importlib
import sys

WINDOWS = sys.platform == "win32"


class PlatformError(OSError):
    """An operation of the platform layer failed; the caller fails closed."""


class Refused(PlatformError):
    """A path, object or argument that a protection rule refuses (a link, a reparse point, a foreign owner, an
    access-control entry for another user, a reserved name, an unsafe batch argument)."""


class LockTimeout(PlatformError):
    """The lock was not acquired within the timeout."""


class Unsupported(PlatformError):
    """The operation cannot be expressed safely on this host; it is refused, not emulated."""


def implementation(concern):
    """The implementation module of `concern` for this host (_windows_<concern> or _posix_<concern>)."""
    prefix = "_windows_" if WINDOWS else "_posix_"
    return importlib.import_module(f".{prefix}{concern}", __name__)
