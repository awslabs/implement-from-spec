# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""_windows_process.py: the Windows implementation of process.py, a Job object around the whole tree.

- The job is created first, with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE ("Causes all processes associated with the job
  to terminate when the last handle to the job is closed", JOBOBJECT_BASIC_LIMIT_INFORMATION, read 2026-12-02), no
  breakaway flag, and a handle that is not inheritable and held only by this process: if the plugin process dies,
  the handle closes and Windows ends the tree. This is stronger than the POSIX path, where a crashed parent leaves
  the group running
- The child is created suspended (CREATE_SUSPENDED, through subprocess.Popen's creationflags), assigned to the job,
  and only then resumed, so it cannot start a descendant outside the job. A failed assignment (including a failed
  nesting inside an enclosing job) or a failed resume terminates the suspended child and raises; a termination or a
  wait for it that fails is named in the raised error (leftover below)
- Residual, creation and assignment are two steps: if this process dies between CreateProcess and
  AssignProcessToJobObject (killed, crashed), the child stays suspended outside the job, which kill-on-close cannot
  reach. It runs no code of its own, but holds its output files and a process slot until someone ends it. Creating it
  inside the job atomically needs PROC_THREAD_ATTRIBUTE_JOB_LIST in a STARTUPINFOEX attribute list ("a list of job
  handles to be assigned to the child process", Windows 10 and Server 2016 or later, UpdateProcThreadAttribute,
  learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-updateprocthreadattribute,
  read 2026-12-08), and subprocess.Popen passes only one attribute, handle_list ("Supported attributes:
  handle_list", STARTUPINFO.lpAttributeList, docs.python.org/3/library/subprocess.html, read 2026-12-08); doing it
  would mean replacing Popen with a CreateProcessW binding of the layer's own (handles, waits, standard handles).
  Within Python the window is narrowed instead: Popen and the assignment are in one try block, so an exception or
  interrupt raised once Popen has returned still ends the child
- CREATE_NEW_PROCESS_GROUP is set so a console interrupt could be sent to the tree before termination
- Limits: CPU seconds as the per-process and per-job user-mode time limits, memory as the per-process and job
  commit limits, the process count as the active-process limit. There is no file-size limit in a job; the output
  is bounded by the size checks of the poll loop and by reading at most the output limit
- At the time limit, when an output reaches the output limit, on an interrupt, and after a normal exit (for what
  the child left running) the job is ended (end_job). TerminateJobObject only starts the end of the processes;
  each holds its open files until it has finished ending, and Windows cannot delete a file that is still open. So
  run waits, at most TEARDOWN_SECONDS, until the job reports no active process before it returns and process.py
  removes the output directory; a job that is still not empty then is left to kill-on-close, and the directory
  removal's own retries and the sweep of old run directories (process.py) cover what it still holds
- TerminateJobObject's result is checked. When it fails (an error such as access denied for a process the job
  holds), each process the job lists (JobObjectBasicProcessIdList) is ended through Job.terminate_member, which
  opens it, confirms with IsProcessInJob on that same handle that it is still the job's (an identifier from the list
  can have been reused by an unrelated process once the listed one ended), and only then terminates it; the same
  bounded wait follows. The child itself is then reaped with a bounded wait as well, so no path waits without a
  bound. What could not be ended, or could not be checked, is the run's leftover: a readable sentence that run
  returns as its third item and process.run puts in Outcome.leftover; None when the job emptied. When run ends
  with an exception instead (an interrupt, a failed size check, a failed launch), the leftover is attached to that
  exception (attach_leftover: its `leftover` attribute and a note), so it is not lost while the exception
  propagates. The job handle is closed on every path afterwards, which ends a leftover through kill-on-close when the
  handle is still valid
- A .cmd or .bat launcher is started through cmd.exe named by its absolute path in the system directory
  (GetSystemDirectoryW), as `cmd.exe /d /s /c "<command line>"`: CreateProcess given a batch file itself locates the
  interpreter from the calling process's own ComSpec, else SystemRoot, and fails with ERROR_DIRECTORY ("The
  directory name is invalid") when the caller has neither, whatever the child's environment and working directory,
  while a caller started with a minimal environment is a normal case here. /s makes cmd.exe remove exactly the outer
  quotes, so the command line inside runs as built; /d skips the AutoRun commands of the registry, which are not the
  tool's. The arguments are the caller's to keep free of what cmd.exe interprets (commands.argv's batch rule)
"""

import contextlib
import os
import time

from . import PlatformError
from . import _win32 as w

POLL_SECONDS = 0.1
BATCH_SUFFIXES = (".cmd", ".bat")
TEARDOWN_SECONDS = 5.0
TEARDOWN_POLL_SECONDS = 0.05
REAP_FLOOR_SECONDS = 0.1


def batch_command(argv, system_dir):
    """(executable, command line) that starts the batch launcher argv[0] with argv[1:] through cmd.exe (module
    docstring), or (None, argv) for any other program. Pure: system_dir is the system directory."""
    import subprocess
    if not argv[0].lower().endswith(BATCH_SUFFIXES):
        return None, argv
    cmd = system_dir.rstrip("\\") + "\\cmd.exe"
    return cmd, f'"{cmd}" /d /s /c "{subprocess.list2cmdline(argv)}"'  # quoting only, starts nothing  # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit


def end_job(job, proc, seconds=TEARDOWN_SECONDS, clock=None, sleep=None):
    """Ends every process of the job, waits at most `seconds` until it is empty, then reaps the child `proc` within
    what is left of that time (at least REAP_FLOOR_SECONDS); None when the job emptied, else the leftover as a
    readable sentence (module docstring). Never raises OSError: a teardown failure must not hide the run's own
    outcome, so it becomes the leftover."""
    import subprocess
    clock = clock or time.monotonic
    deadline = clock() + seconds
    problems = []
    try:
        job.terminate()
    except OSError as exc:
        problems.append(f"TerminateJobObject failed ({exc})")
        try:
            _count, pids = job.process_ids()
        except OSError as list_exc:
            problems.append(f"the job's processes could not be listed ({list_exc})")
            pids = []
        for pid in pids:
            try:
                problem = job.terminate_member(pid)
            except OSError as member_exc:
                problem = f"process {pid} could not be ended ({member_exc})"
            if problem:
                problems.append(problem)
    try:
        empty = wait_empty(job, max(0.0, deadline - clock()), clock=clock, sleep=sleep)
    except OSError as exc:
        problems.append(f"the job could not be queried ({exc})")
        empty = None
    try:
        proc.wait(timeout=max(REAP_FLOOR_SECONDS, deadline - clock()))
    except subprocess.TimeoutExpired:
        problems.append(f"process {proc.pid} had not ended after {seconds:g} s")
    except OSError as exc:
        problems.append(f"process {proc.pid} could not be waited for ({exc})")
    if empty:
        # The job is empty, so nothing it held is still running, whatever failed on the way there.
        return None
    if empty is False:
        try:
            left = job.active_processes()
        except OSError:
            left = None
        problems.insert(0, f"{'some' if left is None else left} process(es) of the job still running after "
                           f"{seconds:g} s, left to kill-on-close")
    return "; ".join(problems)


def wait_empty(job, seconds=TEARDOWN_SECONDS, poll=TEARDOWN_POLL_SECONDS, clock=None, sleep=None):
    """Waits until the terminated job has no active process, at most `seconds`; whether it emptied. A failed query
    raises OSError (the caller does not let it hide the run's own outcome). clock and sleep default to time's, read
    at the call."""
    clock, sleep = clock or time.monotonic, sleep or time.sleep
    deadline = clock() + seconds
    while job.active_processes() > 0:
        if clock() >= deadline:
            return False
        sleep(poll)
    return True


def attach_leftover(exc, leftover):
    """Records what teardown left on the exception that ends run (module docstring): exc.leftover, the sentence,
    and a note naming it, so a caller that reports the exception, or its traceback, still sees it. The exception
    itself, and so its type and the caller's handling of it, is unchanged."""
    if not leftover:
        return exc
    with contextlib.suppress(AttributeError, TypeError):
        exc.leftover = leftover
    exc.add_note(f"not every process of the run could be ended or checked: {leftover}")
    return exc


def end_unassigned(proc):
    """Ends the child that is suspended outside the job (or whose resume failed): TerminateProcess through its
    identifier, safe since the Popen object still holds its process handle, then a bounded wait; None when both
    worked, else what failed, as a readable sentence."""
    import subprocess
    problems = []
    if not w.terminate_process(proc.pid):
        problems.append(f"TerminateProcess did not succeed for process {proc.pid}")
    try:
        proc.wait(timeout=TEARDOWN_SECONDS)
    except subprocess.TimeoutExpired:
        problems.append(f"process {proc.pid} had not ended after {TEARDOWN_SECONDS:g} s")
    except OSError as exc:
        problems.append(f"process {proc.pid} could not be waited for ({exc})")
    return "; ".join(problems) or None


def run(argv, cwd, env, timeout, out_fd, err_fd, output_limit, memory_bytes, cpu_seconds, max_processes,
        file_size_limit=True, stdin_fd=None):
    # file_size_limit has nothing to switch here: a job has no file-size limit (module docstring). stdin_fd is the
    # child's standard input (process.run's stdin_path), the null device when None.
    import subprocess
    stdin = subprocess.DEVNULL if stdin_fd is None else stdin_fd
    job = w.Job(w.job_limits(cpu_seconds, memory_bytes, max_processes))
    try:
        proc = None
        try:
            try:
                executable, args = batch_command(argv, w.system_directory())
                # Argument list with an absolute executable (process.run checks it), no shell, a built environment
                # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit
                proc = subprocess.Popen(  # nosec B603 - absolute executable, no shell; a batch file via cmd.exe
                    args, executable=executable, cwd=cwd, stdin=stdin, stdout=out_fd, stderr=err_fd,
                    env=env, close_fds=True, creationflags=w.CREATE_SUSPENDED | w.CREATE_NEW_PROCESS_GROUP)
            except (OSError, subprocess.SubprocessError) as exc:
                raise PlatformError(f"{argv[0]} did not start: {exc}") from exc
            job.assign(proc.pid)
            if w.resume_process(proc.pid) < 1:
                raise PlatformError(f"{argv[0]} could not be resumed")
        except BaseException as exc:
            if proc is None:
                raise
            # The child is suspended and outside the job (or its resume failed): it is ended on its own, the wait
            # for it is bounded like every other, and what of that failed goes with the error raised.
            left = end_unassigned(proc)
            if isinstance(exc, OSError) and not isinstance(exc, PlatformError):
                error = PlatformError(f"{argv[0]} could not be placed in a job object: {exc}" +
                                      (f"; {left}" if left else ""))
                raise attach_leftover(error, left) from exc
            raise attach_leftover(exc, left)
        deadline, status = time.monotonic() + timeout, None
        try:
            while proc.poll() is None:
                over = "output limit" if max(os.fstat(out_fd).st_size, os.fstat(err_fd).st_size) >= output_limit \
                    else "time limit" if time.monotonic() > deadline else None
                if over:
                    status = over
                    break
                time.sleep(POLL_SECONDS)
        except BaseException as exc:
            # An interrupt or a failed size check: the job is ended and drained as on every other path, and the
            # leftover travels with the exception, which propagates after this.
            raise attach_leftover(exc, end_job(job, proc))
        # A limit, a normal exit and what the child left running: the job is ended and drained within
        # TEARDOWN_SECONDS, so the output files are closed before process.py removes them, and the child is reaped.
        return status or "exited", proc.returncode, end_job(job, proc)
    finally:
        job.close()
