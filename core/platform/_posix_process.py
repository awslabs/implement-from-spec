# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""_posix_process.py: the POSIX implementation of process.py, the IaC scan's run_child generalised.

The child gets the argument list and no shell, closed standard input, its own session and process group
(start_new_session), and resource limits set between fork and exec (preexec_fn, where no thread runs):
RLIMIT_FSIZE at the output limit, so neither output file grows past it between two checks (unless the caller
opts out with file_size_limit=False, process.py); RLIMIT_DATA at the
memory limit where the platform accepts it (Linux enforces it; macOS refuses to lower it, so there the time and
output limits are the only bounds, a documented residual); RLIMIT_CPU at the CPU limit. It writes to two files,
never to a pipe a surviving grandchild could hold open. At the time limit, or when either output reaches the
output limit, the whole group is killed (SIGKILL) while the child is not yet reaped, so the group id still belongs to
it. When the child ends on its own, what it left running in its group is killed as well: before the child is reaped
where waitid with WNOWAIT exists, and right after the reap where it is missing (macOS before Python 3.13), which run()
explains to be safe at that kill. A process-count limit has no per-tree equivalent here (RLIMIT_NPROC counts all of
the user's processes) and is not applied; the time and output limits bound a fork bomb's run.
"""

import contextlib
import os
import time

from . import PlatformError

HAS_WAITID = hasattr(os, "waitid") and hasattr(os, "WNOWAIT")
POLL_SECONDS = 0.1


def child_state(proc):
    """"running", "unreaped" (ended, its process id, also its group's id, still reserved) or "reaped"."""
    if HAS_WAITID:
        try:
            done = os.waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOWAIT | os.WNOHANG) is not None
        except ChildProcessError:
            return "reaped"
        return "unreaped" if done else "running"
    return "running" if proc.poll() is None else "reaped"


def _killpg(pid):
    """SIGKILL to process group `pid`. ESRCH (no such group) means nothing is left; it and any other refusal are
    quiet, since this ends what remains and its failure is not an outcome of the run."""
    import signal
    with contextlib.suppress(OSError):
        os.killpg(pid, signal.SIGKILL)


def run(argv, cwd, env, timeout, out_fd, err_fd, output_limit, memory_bytes, cpu_seconds, max_processes,
        file_size_limit=True, stdin_fd=None):
    """(status, returncode): status "exited", "time limit" or "output limit". stdin_fd is the child's standard
    input (process.run's stdin_path), the null device when None."""
    import resource  # here, not at the top: importing the package must load nothing platform-specific
    import subprocess  # here too: on POSIX it loads fcntl

    def bounded():  # in the child, between fork and exec
        if file_size_limit:
            _soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
            cap = output_limit if hard == resource.RLIM_INFINITY else min(output_limit, hard)
            resource.setrlimit(resource.RLIMIT_FSIZE, (cap, hard))
        if memory_bytes is not None:
            try:
                _soft, hard = resource.getrlimit(resource.RLIMIT_DATA)
                cap = memory_bytes if hard == resource.RLIM_INFINITY else min(memory_bytes, hard)
                resource.setrlimit(resource.RLIMIT_DATA, (cap, hard))
            except (ValueError, OSError):
                pass  # macOS refuses; see the module docstring
        if cpu_seconds is not None:
            _soft, hard = resource.getrlimit(resource.RLIMIT_CPU)
            cap = int(cpu_seconds) if hard == resource.RLIM_INFINITY else min(int(cpu_seconds), hard)
            resource.setrlimit(resource.RLIMIT_CPU, (max(cap, 1), hard))

    stdin = subprocess.DEVNULL if stdin_fd is None else stdin_fd
    try:
        # Argument list with an absolute executable (process.run checks it), no shell, a built environment
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit
        proc = subprocess.Popen(  # nosec B603 - argument list, absolute executable, no shell
            argv, cwd=cwd, stdin=stdin, stdout=out_fd, stderr=err_fd, env=env,
            start_new_session=True, preexec_fn=bounded)
    except (OSError, subprocess.SubprocessError) as exc:
        raise PlatformError(f"{argv[0]} did not start: {exc}") from exc
    deadline, status, state = time.monotonic() + timeout, None, "running"
    try:
        while True:
            state = child_state(proc)
            if state != "running":
                break
            over = "output limit" if max(os.fstat(out_fd).st_size, os.fstat(err_fd).st_size) >= output_limit \
                else "time limit" if time.monotonic() > deadline else None
            if over:
                _killpg(proc.pid)  # not yet reaped, so its id is still its group's
                proc.wait()
                status = over
                break
            time.sleep(POLL_SECONDS)
    except BaseException:
        _killpg(proc.pid)  # unreaped or reaped: the reasoning at the kill below holds for both
        with contextlib.suppress(OSError):
            proc.wait()
        raise
    if status is None:
        # The child has ended; what it left running is still in its group, whose id is the child's process id
        # (start_new_session made it the leader). Unreaped ("unreaped", waitid present), that id is reserved to the
        # child, so the kill reaches only the group. Reaped ("reaped", proc.poll() where waitid is missing), POSIX
        # still never hands out a process id while a process group of that id exists (Base Definitions, "Process ID
        # Reuse"), and no process outside the child's session can join the group (setpgid stays within one session),
        # so while anything the child left lives, the group is exactly that. Once the group is empty the id is free
        # and the kill fails with ESRCH (nothing left), unless in the instant since the reap the kernel has given the
        # same id to a new process that also made itself a group leader. Linux and macOS give out process ids in
        # increasing order and wrap, so that needs the whole id range used up in that instant: not a practical risk.
        # The waitid path has no such window.
        _killpg(proc.pid)
        proc.wait()
        status = "exited"
    return status, proc.returncode
