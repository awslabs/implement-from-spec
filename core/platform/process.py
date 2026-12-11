# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""process.py: running a child with limits, and ending its whole tree.

    run(argv, cwd, env, timeout, output_limit=OUTPUT_LIMIT, memory_bytes=None, cpu_seconds=None,
        max_processes=None, stdout_path=None, stderr_path=None, file_size_limit=True, stdin_path=None)
        -> Outcome(status, returncode, stdout, stderr, leftover)

status is "exited", "time limit" or "output limit"; returncode is the child's exit status (on POSIX a negative
number for a signal; None on Windows when the child could not be reaped within the teardown wait); stdout and
stderr are bytes, each at most output_limit long. An output that reaches the limit is an "output limit" outcome,
since it may have been cut there. leftover is None when the whole tree was ended, else a readable sentence saying
what could not be ended or checked (Windows: a failed TerminateJobObject or TerminateProcess, a job still not empty
after the bounded wait, _windows_process.end_job); POSIX gives None. Outcome is a named tuple whose leftover
defaults to None, so a caller that builds or compares the four older fields is unaffected. When run raises instead
(an interrupt, a launch that fails after the child was created), the Windows leftover is attached to the exception
that propagates, as its `leftover` attribute and as a note (_windows_process.attach_leftover), the exception's type
unchanged.

    batch_command(argv, system_dir=None) -> (executable, args)

How the Windows implementation starts argv: for a .cmd or .bat argv[0], cmd.exe named by its absolute path in the
system directory and the command line `"<cmd.exe>" /d /s /c "<argv as one command line>"` (TM-101; the reasons are
in _windows_process's docstring), else (None, argv) unchanged. Pure, so the rule is tested on every host: system_dir
defaults to host.system_directory() on Windows and must be given elsewhere (ValueError otherwise). run applies it
itself; a caller needs it only to show or check the command line a launch would use.

    leftover_warning(tool, outcome) -> str | None

The one wording every caller shows for a leftover: "<tool>: not every process of the run could be ended or
checked: <leftover>", tool being the name the caller shows for the program (a file name, not a path), or None when
the outcome, or the exception run raised, has no leftover. A caller reports it as a warning beside the run's own
result and never as a result of its own, so a leftover cannot turn a pass into a failure, and keeps it out of any
output it parses (a version).

    report_leftover(script, warnings, tool, outcome, write=None) -> str | None

The one reporter of the scripts that collect leftovers over a run and show each as it happens (iac-scan.py,
dependency-audit.py, spec-external-review.py): leftover_warning's sentence appended to the caller's `warnings`
list as it is, and the line "<script>: warning: <sentence>" written, one line with every control, separator and
bidirectional character as \\uNNNN, to standard error (or given to write). The sentence itself, or None when there
is no leftover (nothing is appended or written then). tf-scratch.py, whose JSON on stdout is its only output,
collects the sentence without writing a line.

argv is a list of strings whose first item is an absolute path (commands.resolve gives one): never a string, never
a shell. env is the child's whole environment (childenv.build), required, so nothing is inherited by accident.
Standard input is the null device unless stdin_path names a file the child reads instead (a reviewer that takes its
prompt on standard input): an existing regular file, opened read-only through the same safe path as a caller's log
(_open_input; on POSIX O_NOFOLLOW and a regular-file check on the descriptor, on Windows the handle walk with the
private policy, its share mode allowing other readers only, so nothing can change it while the child reads), never a
pipe this process would have to feed or a surviving grandchild could keep open. The caller creates it private first
(secure_fs.create_private_file) and removes it afterwards. The outputs go to two files, never to pipes a surviving
grandchild could hold open: stdout_path and stderr_path when the caller keeps the logs, else two private files in a
fresh private directory under locations.temp_root(), removed afterwards. A caller's log is an existing file, opened
for writing without truncation (_open_output): on POSIX with O_NOFOLLOW, so a link in its place is refused; on
Windows, whose os.open has no O_NOFOLLOW (getattr gives 0) and would follow a symbolic link, a junction on the way
or an alternate data stream, through the handle walk of _windows_safe_open (path admission, no reparse point on the
way or at the file, the private policy checked on the handle: owner, protected DACL, one link), the validated handle
then made the descriptor the child's output goes to, so the path is never reopened. Every caller creates its logs
private first (secure_fs.create_private_file), so the private policy is what they already meet.

Removal of that directory is retried (REMOVE_ATTEMPTS, REMOVE_PAUSE_SECONDS apart): on Windows a process of the
ended tree can still hold an output file open for a moment, and an open file cannot be deleted there. A directory
that still cannot be removed is left, and every run that makes a new one first removes the run directories under
temp_root() older than STALE_SECONDS (named run-<16 hex digits>, real directories only, never a link or junction),
so leftovers do not accumulate. The age is far beyond any run's time limit; should a concurrent run still be
using such a directory, POSIX keeps its open, unlinked outputs readable through the descriptors, and Windows
refuses to delete a file that is open, so the sweep cannot take a live run's output from it.

What ends with the run differs by host. POSIX kills the child's process group at a limit and what the child left
in it afterwards (_posix_process): that is the tree only as far as it stays in the group, since a descendant that
calls setsid() or setpgid(), as a daemonizing tool does, leaves the group and is not ended, and a crashed parent
leaves the group running (POSIX has no portable containment that survives a session change; a residual). Windows
runs the child in a Job object created suspended, assigned, then resumed, and terminates the job, which holds every
descendant whatever its process group, at a limit, after the run and, through kill-on-close, when this process
dies (_windows_process; its docstring names the window between creation and assignment). Limits: memory and CPU
are enforced where the host supports them (POSIX resource limits; job limits on Windows); max_processes on Windows
only.

file_size_limit: on POSIX the output limit is also the size limit of every file the child writes (RLIMIT_FSIZE), so
an output cannot grow past it between two checks; that bounds the scanners, which write nothing else of size.
file_size_limit=False leaves the file-size limit as the caller's process has it, for a child that legitimately
writes large files of its own (a build tool filling its local repository with archives); its outputs are then
bounded by the checks and by reading at most output_limit, as on Windows, which has no file-size limit for a job
and ignores the flag.
"""

import collections
import contextlib
import errno
import os
import re
import secrets
import shutil
import stat
import sys
import time

from . import WINDOWS, Refused, implementation

_impl = implementation("process")
Outcome = collections.namedtuple("Outcome", "status returncode stdout stderr leftover", defaults=(None,))
OUTPUT_LIMIT = 64 * 1024 * 1024
REMOVE_ATTEMPTS = 10
REMOVE_PAUSE_SECONDS = 0.1
STALE_SECONDS = 24 * 60 * 60
RUN_DIR_RE = re.compile(r"run-[0-9a-f]{16}\Z")
# What report_leftover never writes as itself: C0 and C1 controls, DEL, the line and paragraph separators and the
# bidirectional marks and overrides (the scripts' own UNSAFE_RE).
UNSAFE_RE = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069\u200e\u200f\u061c]")


def leftover_warning(tool, outcome):
    """The warning sentence for what outcome's process teardown left, or None when it left nothing (module
    docstring). One definition, so the scripts, setup and the SessionStart notice word it alike."""
    leftover = getattr(outcome, "leftover", None)  # an Outcome, or an exception run raised (module docstring)
    if not leftover:
        return None
    return f"{tool}: not every process of the run could be ended or checked: {leftover}"


def report_leftover(script, warnings, tool, outcome, write=None):
    """leftover_warning(tool, outcome) appended to `warnings` and written as one "<script>: warning: ..." line
    (module docstring). The line keeps the dependency audit's one_line form, every UNSAFE_RE character as
    \\uNNNN and nothing else changed, rather than spec-external-review.py's escaped() form, which also doubles
    backslashes: a leftover names Windows processes and paths, which stay readable as they are, and the line is a
    notice for a reader, never a record parsed back, so only what could break the line or the terminal is
    escaped. write defaults to a flushed print to the standard error of the moment (sys.stderr looked up per call,
    so a redirected stream gets it)."""
    message = leftover_warning(tool, outcome)
    if not message:
        return None
    warnings.append(message)
    line = UNSAFE_RE.sub(lambda m: "\\u%04x" % ord(m.group(0)), f"{script}: warning: {message}")
    if write is None:
        print(line, file=sys.stderr, flush=True)
    else:
        write(line)
    return message


def check_argv(argv, isabs=os.path.isabs):
    if not isinstance(argv, (list, tuple)) or not argv or not all(isinstance(a, str) for a in argv):
        raise Refused("the command must be a non-empty list of strings")
    if any("\0" in a for a in argv):
        raise Refused("an argument holds a NUL character")
    if not isabs(argv[0]):
        raise Refused(f"{argv[0]} is not an absolute path; resolve the tool first (commands.resolve)")
    return list(argv)


def check_env(env):
    if not isinstance(env, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in env.items()):
        raise Refused("the environment must be a dict of strings (childenv.build)")
    return dict(env)


def remove_run_dir(path, attempts=REMOVE_ATTEMPTS, pause=REMOVE_PAUSE_SECONDS, sleep=time.sleep):
    """Removes a run directory, retrying while something is left (module docstring); whether it is gone."""
    for attempt in range(attempts):
        shutil.rmtree(path, ignore_errors=True)
        if not os.path.lexists(path):
            return True
        if attempt + 1 < attempts:
            sleep(pause)
    return False


def sweep_stale(root, now=None, max_age=STALE_SECONDS):
    """Removes the run directories under root last modified more than max_age seconds ago (module docstring); the
    names removed. Best effort: an entry that cannot be read or removed is left for a later run."""
    now = time.time() if now is None else now
    removed = []
    try:
        entries = list(os.scandir(root))
    except OSError:
        return removed
    for entry in entries:
        if not RUN_DIR_RE.match(entry.name):
            continue
        try:
            st = entry.stat(follow_symlinks=False)
            junction = getattr(entry, "is_junction", lambda: False)()
        except OSError:
            continue
        if not stat.S_ISDIR(st.st_mode) or junction or now - st.st_mtime <= max_age:
            continue
        shutil.rmtree(entry.path, ignore_errors=True)
        if not os.path.lexists(entry.path):
            removed.append(entry.name)
    return removed


def batch_command(argv, system_dir=None):
    if system_dir is None:
        if not WINDOWS:
            raise ValueError("give the system directory: this host has none")
        from . import host
        system_dir = host.system_directory()
    # Imported here: the rule is pure, and importing process must load no Windows module on another host. ntpath:
    # the command is a Windows one whatever host checks it.
    import ntpath
    from . import _windows_process
    return _windows_process.batch_command(check_argv(argv, isabs=ntpath.isabs), system_dir)


def _open_input(path):
    """A read-only descriptor of the caller's existing input file `path` (module docstring)."""
    if WINDOWS:
        safe = implementation("safe_open")
        handle, _identity = safe.open_handle(path, "rb", "private")
        return safe.descriptor(handle, "rb")
    # O_NONBLOCK: a FIFO put in its place fails the check below instead of blocking the open; on a regular file the
    # flag has no effect, and it is cleared before the child inherits the descriptor.
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise Refused(f"{path} is a symbolic link") from exc
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Refused(f"{path} is not a regular file")
        os.set_blocking(fd, True)
    except BaseException:
        os.close(fd)
        raise
    return fd


@contextlib.contextmanager
def _input(stdin_path):
    """The child's standard input: None (the implementations give the null device) or the descriptor of stdin_path,
    closed when the run ends."""
    if not stdin_path:
        yield None
        return
    fd = _open_input(stdin_path)
    try:
        yield fd
    finally:
        os.close(fd)


def _open_output(path):
    """A descriptor of the caller's existing log `path`, open for reading and writing (module docstring)."""
    if WINDOWS:
        safe = implementation("safe_open")
        handle, _identity = safe.open_handle(path, "r+b", "private", share=safe.SHARE_NO_DELETE)
        return safe.descriptor(handle, "r+b")
    flags = os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    return os.open(path, flags)


@contextlib.contextmanager
def _outputs(stdout_path, stderr_path):
    if stdout_path and stderr_path:
        out_fd = _open_output(stdout_path)
        try:
            err_fd = _open_output(stderr_path)
        except BaseException:
            os.close(out_fd)
            raise
        try:
            yield out_fd, err_fd
        finally:
            os.close(out_fd)
            os.close(err_fd)
        return
    from . import locations, secure_fs
    # A new private directory (64 random bits in its name), made by secure_fs so that on Windows it carries the
    # private descriptor itself rather than entries inherited from its parent.
    temp_root = locations.temp_root(create=True)
    sweep_stale(temp_root)
    work = secure_fs.make_private_dir(os.path.join(temp_root, "run-" + secrets.token_hex(8)))
    try:
        out = secure_fs.create_private_file(os.path.join(work, "stdout"))
        try:
            err = secure_fs.create_private_file(os.path.join(work, "stderr"))
            try:
                yield out.fileno(), err.fileno()
            finally:
                err.close()
        finally:
            out.close()
    finally:
        remove_run_dir(work)


def _read(fd, limit):
    os.lseek(fd, 0, os.SEEK_SET)
    chunks, left = [], limit
    while left > 0:
        chunk = os.read(fd, min(left, 1024 * 1024))
        if not chunk:
            break
        chunks.append(chunk)
        left -= len(chunk)
    return b"".join(chunks)


def run(argv, cwd, env, timeout, output_limit=OUTPUT_LIMIT, memory_bytes=None, cpu_seconds=None,
        max_processes=None, stdout_path=None, stderr_path=None, file_size_limit=True, stdin_path=None):
    argv, env = check_argv(argv), check_env(env)
    if not timeout or timeout <= 0 or output_limit <= 0:
        raise ValueError("timeout and output_limit must be positive")
    if bool(stdout_path) != bool(stderr_path):
        raise ValueError("give both stdout_path and stderr_path, or neither")
    # The input is opened first, so a refused input file starts nothing and leaves no output directory.
    with _input(stdin_path) as in_fd, _outputs(stdout_path, stderr_path) as (out_fd, err_fd):
        # (status, returncode) from the POSIX implementation, (status, returncode, leftover) from the Windows one.
        result = _impl.run(argv, cwd, env, timeout, out_fd, err_fd, output_limit, memory_bytes, cpu_seconds,
                           max_processes, file_size_limit, stdin_fd=in_fd)
        status, code = result[:2]
        leftover = result[2] if len(result) > 2 else None
        out, err = _read(out_fd, output_limit), _read(err_fd, output_limit)
        if status == "exited" and max(os.fstat(out_fd).st_size, os.fstat(err_fd).st_size) >= output_limit:
            status = "output limit"  # written faster than the checks ran, and read only in part
    return Outcome(status, code, out, err, leftover)
