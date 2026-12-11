# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""ifs_paths.py: the one definition of the state locations the plugin's PreToolUse checks share.

Owner: the implement-from-spec plugin; this file lives in the plugin's core/gate/ directory. Standard library
only (Python 3.9+). It imports only os and sys at load time, both loaded at interpreter start-up, so the PreToolUse
dispatcher's fast path can use it before any other module loads (fcntl and unicodedata load only where the spelling
functions need them). It is not an import location:
core/gate/ifs-pretool.py, core/gate/spec-approval-gate.py and core/gate/review-isolation.py load it by path
through the same `load_paths` function (the dispatcher's tests check that the three copies are identical), so
they compute every location with the same code and cannot disagree. Before this module the dispatcher kept its
own mirror of the gate's and the isolation hook's locations, and a mirror that drifted would have made it skip
the guards of a gated session or the isolation of a registered reviewer, because it looks for the session's
state file to decide whether those checks can decide. The gate protects this file with the rest of core/gate/
(PROTECTED_RE).

    gate_state_dir()           the approval gate's state:
                               <$CLAUDE_PLUGIN_DATA, else $XDG_STATE_HOME, else ~/.local/state>/spec-approval-gate
    gate_state_file(sid)       <gate_state_dir()>/<session_key(sid)>.json
    plugin_state_root()        the isolation hook's state: $CLAUDE_PLUGIN_DATA, else
                               <$XDG_STATE_HOME, else ~/.local/state>/implement-from-spec
    isolation_state_file(sid)  <plugin_state_root()>/review-isolation/<session_key(sid)>.json
    setup_state_dir()          setup's state (core/deps/depslib.py data_dir): <$XDG_STATE_HOME, else
                               ~/.local/state>/implement-from-spec/setup
    active_dir()               the activation records: ~/.local/state/implement-from-spec/active, from HOME alone
    gate_marker_file(sid)      <active_dir()>/gate-<session_key(sid)>.json: this session started a gated skill,
                               and where its gate state was then
    review_marker_file(sid)    <active_dir()>/review-<session_key(sid)>.json: the session's registered reviewers
    snapshot_roots()           every default location of review snapshots (review-snapshot.py state_dir)
    dependency_audit_dirs()    the dependency audit's advisory cache and build-output directory:
                               ~/.local/state/implement-from-spec/advisories and .../dependency-audit, from HOME
                               alone, as core/scripts/dependency-audit.py locates them
    state_name_roots()         the state directories a shell command may not even name (the gate's, the
                               isolation hook's under both roots, the activation records)
    iac_scan_dirs()            the raw scanner output of core/scripts/iac-scan.py (Checkov and cfn-guard):
                               ~/.local/state/implement-from-spec/iac-scan, from HOME alone
    state_write_roots()        those plus the snapshot roots (and the HOME one), timing_dir(),
                               dependency_audit_dirs() and iac_scan_dirs(): never written by a tool call while the
                               gate is registered
    skill_parts(value)         (namespace, name) of a Skill call's `skill` input, read the one way the gate, the
                               dispatcher and the isolation hook share (whitespace and leading "/" dropped)
    may_exist(path)            False only when lstat says the path is absent (ENOENT, ENOTDIR); a path that
                               cannot be checked (EACCES on an ancestor, ELOOP, EIO) counts as present, so a
                               check that runs only when a state file exists runs (fail closed)
    timing_log_path()          the opt-in hook timing log, or None: always a file in timing_dir()
    write_timing(path, text)   one append to that log, through directory descriptors (no symlink from HOME down)
                               on POSIX and through core/platform on Windows; a failed append is counted in
                               <log name minus .tsv>.failures.tsv beside it
    load_source(name, path)    a module compiled from its source, with no bytecode read or written (the
                               dispatcher loads its checks this way)
    platform(concern=None)     the plugin's core/platform package (or one of its public modules, "locking",
                               "secure_fs", ...), loaded from this plugin's tree under its own name core.platform,
                               compiled from source like the checks, through core/platform/_loader.py (the loader
                               every module of the plugin shares); loaded only by the calls that need it
    ondisk(path)               path with every existing component spelled as the file system holds it, where the
                               directory holding it finds it under another case or Unicode normalisation; unchanged
                               on a case-sensitive volume. PathUnknown when such a spelling cannot be read
    lookup_folds(dir, ...)     whether a directory finds an entry under another spelling (asked of the file system)
    name_folds(dir)            lookup_folds of the deepest existing directory of dir: whether fixed names (.claude/,
                               ai-planning/, .env) match in any case there
    fold(text)                 text as a volume that ignores letter case, Unicode normalisation and format characters
                               compares names (the isolation hook compares credential names and directories so)
    within_root(path, root)    whether path is root or below it, a root not created yet compared folded below its
                               deepest existing directory where that directory folds (the gate's protected roots,
                               the isolation hook's allowed roots)

On native Windows the same layout sits under the user's local application data directory, located from the
known folder by core/platform/locations.py, never from an environment variable: xdg_state() is
<LocalAppData> and home_state() <LocalAppData>\\implement-from-spec (CLAUDE_PLUGIN_DATA still comes first where
it does on POSIX). The timing log is written there too, through core/platform's handle-based open and private-state
policy rather than directory descriptors (write_timing, _append_platform); timing never changes a decision.

No variable a repository can set moves any of these. A project's or a local settings env block cannot set HOME
or the XDG_* family: "Project and local settings can't set variables that a checked-out repository shouldn't
control", among them "the operating-system directory variables such as `HOME`, `TMPDIR`, `TMP`, `TEMP`, and the
`XDG_*` family" (code.claude.com/docs/en/settings-reference, "Variables Claude Code ignores in `env`", read
2026-11-12); and CLAUDE_PLUGIN_DATA is exported by Claude Code itself to every plugin hook ("both export them as
the environment variables `CLAUDE_PROJECT_DIR`, `CLAUDE_PLUGIN_ROOT`, and `CLAUDE_PLUGIN_DATA` on the spawned
process", code.claude.com/docs/en/hooks, read 2026-11-12; on Claude Code 2.1.322 a project env block's
CLAUDE_PLUGIN_DATA did not reach a plugin hook, the maintainer's probe, 2026-11-12). Until 2026-11-12 a further
variable, SPEC_GATE_STATE_DIR, took precedence over both and was not on that list, so a repository's settings
could have moved the gate's state between two calls of one session and made the second call find no state
(an ungated session); it is gone. The tests move the state the way Claude Code does, through
CLAUDE_PLUGIN_DATA and HOME in the environment they start the hooks with.

Activation records. The gate's and the isolation hook's state can move with CLAUDE_PLUGIN_DATA and
XDG_STATE_HOME, and a state file can disappear. A session that has started a gated skill, and a session with a
registered reviewer, therefore also leaves a record in active_dir(), which depends on HOME alone: when the
record exists and the state it names is missing, unreadable or somewhere else, the gate denies every write
and Bash command of the session and the isolation hook denies every call of the reviewer (fail closed), rather
than treating the session as never activated. The gate protects active_dir() like its own state.

Every function reads the environment when it is called.
"""

import os
import sys

WINDOWS = sys.platform == "win32"
PLAIN_ID_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-")
TIMING_ENV = ("IFS_HOOK_TIMING_LOG", "EVAL_IFS_HOOK_TIMING_LOG")


def session_key(session_id):
    """The file name stem of a session's state: every character outside [A-Za-z0-9_.-] becomes "_"."""
    return "".join(ch if ch in PLAIN_ID_CHARS else "_" for ch in str(session_id or "no-session"))


def xdg_state():
    if WINDOWS:
        return os.path.dirname(platform("locations").state_root())
    return os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")


def gate_state_dir():
    return os.path.realpath(os.path.join(os.environ.get("CLAUDE_PLUGIN_DATA") or xdg_state(), "spec-approval-gate"))


def gate_state_file(session_id):
    return os.path.join(gate_state_dir(), session_key(session_id) + ".json")


def plugin_state_root():
    return os.path.realpath(os.environ.get("CLAUDE_PLUGIN_DATA") or os.path.join(xdg_state(), "implement-from-spec"))


def isolation_state_dir():
    return os.path.join(plugin_state_root(), "review-isolation")


def isolation_state_file(session_id):
    return os.path.join(isolation_state_dir(), session_key(session_id) + ".json")


def home_state():
    """~/.local/state/implement-from-spec from HOME alone (never XDG_STATE_HOME or CLAUDE_PLUGIN_DATA); on Windows
    <LocalAppData>\\implement-from-spec (core/platform/locations.py home_state_root)."""
    if WINDOWS:
        return platform("locations").home_state_root()
    return os.path.join(os.path.expanduser("~"), ".local", "state", "implement-from-spec")


def setup_state_dir():
    """Setup's state, where core/deps/depslib.py data_dir puts it by default: <$XDG_STATE_HOME, else
    ~/.local/state>/implement-from-spec/setup; on Windows <LocalAppData>\\implement-from-spec\\setup (the platform
    layer's state root, as depslib takes it)."""
    if WINDOWS:
        return os.path.join(platform("locations").state_root(), "setup")
    return os.path.join(xdg_state(), "implement-from-spec", "setup")


def active_dir():
    return os.path.join(home_state(), "active")


def gate_marker_file(session_id):
    return os.path.join(active_dir(), "gate-" + session_key(session_id) + ".json")


def review_marker_file(session_id):
    return os.path.join(active_dir(), "review-" + session_key(session_id) + ".json")


def _trimmed(text):
    """text without the leading and trailing whitespace JavaScript's String.prototype.trim removes (Python's
    str.strip covers it and more, all but U+FEFF, which is added)."""
    while True:
        out = text.strip().strip("\ufeff")
        if out == text:
            return out
        text = out


def skill_parts(value):
    """(namespace, name) of a Skill tool call's `skill` input: the one reading of it that the gate's activation
    (spec-approval-gate.py activate, starting_gated_skill), the dispatcher's selection (ifs-pretool.py
    activate_may_decide) and the isolation hook's registration (review-isolation.py skill_name) share, so a name
    that starts a gated skill or loads a reviewer skill is recognised as such by every one of them (PR 1 code
    review, item 6: the isolation hook stripped whitespace and a leading "/", the gate did not, so
    `/implementing-python-from-spec` could start a gated skill the gate never activated). Claude Code's Skill
    tool trims the input and drops one leading "/" before it looks the skill up (Claude Code 2.1.319, the Skill
    tool's validateInput and call: `let k=s.trim(); ... let r=b?k.substring(1):k`, read from the binary on
    2026-11-12; code.claude.com/docs does not document the input's normalisation). This removes the surrounding
    whitespace, then every leading "/" with the whitespace after it, and the whitespace around each part: a
    superset of what the tool accepts, so the hooks read a spelling the tool would refuse as the skill it names,
    which only adds a check. ("", "") for a value that is not a string."""
    if not isinstance(value, str):
        return "", ""
    text = _trimmed(value)
    while text.startswith("/"):
        text = _trimmed(text[1:])
    namespace, _, name = text.rpartition(":")
    return _trimmed(namespace), _trimmed(name)


def may_exist(path):
    """Whether path exists or may exist: lstat succeeds, or fails with an error other than "no such file"
    (ENOENT) or "not a directory" (ENOTDIR). os.path.exists and os.path.lexists return False on any OSError, so a
    state file under a directory the hook may not search (EACCES) looked absent, and the dispatcher and the gate
    took a gated session for an ungated one. Every "no state, so the check cannot decide"
    test of the gate, the isolation hook and the dispatcher goes through this function."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True
    return True


def snapshot_roots():
    """Every location review-snapshot.py may have chosen by default (its state_dir: $CLAUDE_PLUGIN_DATA, else
    $XDG_STATE_HOME/implement-from-spec, else ~/.local/state/implement-from-spec, each + /review-snapshots).
    Claude Code exports CLAUDE_PLUGIN_DATA to hooks but not to the Bash tool's commands, so a snapshot created
    from the shell lands under the XDG or HOME root while a hook sees CLAUDE_PLUGIN_DATA: all are listed."""
    roots = [os.path.join(plugin_state_root(), "review-snapshots"),
             os.path.join(xdg_state(), "implement-from-spec", "review-snapshots")]
    return sorted({os.path.realpath(r) for r in roots})


def isolation_state_dirs():
    """The isolation hook's state directory under the plugin data root and under the XDG/HOME fallback."""
    return sorted({os.path.realpath(isolation_state_dir()),
                   os.path.realpath(os.path.join(xdg_state(), "implement-from-spec", "review-isolation"))})


def dependency_audit_dirs():
    """The advisory cache and the build tool's raw output of core/scripts/dependency-audit.py, located as the
    script locates them (state_home, default_cache_dir, build_log): under home_state(), from HOME alone. The
    audit trusts a cached dataset that is the user's own, not a link, matches its recorded digest and holds the
    minimum number of advisories; a tool call could write such a dataset itself and make a vulnerable project
    read as clean, so only the script may write these directories. They are write roots, not name roots: a
    command may still read the cache or name it."""
    return [os.path.join(home_state(), "advisories"), os.path.join(home_state(), "dependency-audit")]


def iac_scan_dirs():
    """The raw output directory of core/scripts/iac-scan.py's scanner runs (Checkov and cfn-guard), located as the
    script locates it (its log_paths, under the shared state_home), from HOME alone. Only the script writes it, from
    its own process; a tool call that rewrote a kept log could make the evidence a user digs into after a scan say
    something the scanner never printed. A write root, not a name root: a command may still read the logs."""
    return [os.path.join(home_state(), "iac-scan")]


def state_name_roots():
    """The directories no shell command of a gated session may name (only the hooks read and write them)."""
    return sorted({gate_state_dir(), os.path.realpath(active_dir())} | set(isolation_state_dirs()))


def state_write_roots():
    """The directories no tool call of a gated session may write, remove or replace: state_name_roots(), the
    review snapshots, the dependency audit's directories and the IaC scans' raw output (written only by the
    plugin's scripts, from their own processes, which the gate does not see) and the timing log."""
    return sorted(set(state_name_roots()) | set(snapshot_roots()) | {
        os.path.realpath(os.path.join(home_state(), "review-snapshots")), os.path.realpath(timing_dir())} |
        {os.path.realpath(d) for d in dependency_audit_dirs() + iac_scan_dirs()})


def timing_dir():
    """The only directory the hook timing log is written to: ~/.local/state/implement-from-spec/hook-timing.
    It is fixed, never taken from the timing variable, and HOME is not a variable a repository can move (see
    the module docstring)."""
    return os.path.join(home_state(), "hook-timing")


TIMING_DIR_PARTS = (".local", "state", "implement-from-spec", "hook-timing")
TIMING_MAX_BYTES = 64 * 1024 * 1024


def timing_log_path():
    """The opt-in timing log, or None. Off unless IFS_HOOK_TIMING_LOG (or EVAL_IFS_HOOK_TIMING_LOG, the form
    `claude plugin eval` passes to its sessions) is set. Its value is a file name ([A-Za-z0-9_.-], not starting
    with a dot, ending in .tsv), or an absolute path whose directory is spelled timing_dir() and whose name is
    such a name; the log is timing_dir()/<name>. Any other value is refused and nothing is logged: the variable
    can be set by a repository's settings env block, and must never make a hook append to a file anywhere else,
    the project included. Only the name is used: write_timing reaches the directory itself."""
    value = next((os.environ[n] for n in TIMING_ENV if os.environ.get(n)), None)
    if not value:
        return None
    fixed = timing_dir()
    if os.sep in value:
        if not os.path.isabs(value) or os.path.normpath(os.path.dirname(value)) != os.path.normpath(fixed):
            return None
        value = os.path.basename(value)
    if value.startswith(".") or not value.endswith(".tsv") or not all(ch in PLAIN_ID_CHARS for ch in value):
        return None
    return os.path.join(fixed, value)


def _timing_dir_fd():
    """A descriptor of timing_dir(), reached from HOME one component at a time with O_NOFOLLOW (a symlink at any
    level below HOME stops it), every level owned by this user, the last one 0700. Creates missing levels
    0700. Raises OSError (on Windows always: the walk needs directory descriptors, which Windows lacks; the log is
    written there by _append_platform)."""
    if WINDOWS:
        raise OSError("the descriptor walk to the timing directory needs POSIX directory descriptors")
    me = platform("ownership").current_user()
    dflags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(os.path.expanduser("~"), dflags)
    try:
        for part in TIMING_DIR_PARTS:
            try:
                os.mkdir(part, 0o700, dir_fd=fd)
            except FileExistsError:
                pass
            child = os.open(part, dflags | os.O_NOFOLLOW, dir_fd=fd)
            os.close(fd)
            fd = child
            st = os.fstat(fd)
            if (st.st_mode & 0o170000) != 0o040000 or st.st_uid != me:
                raise OSError(f"{part} is not a directory of this user")
        if os.fstat(fd).st_mode & 0o077:
            os.fchmod(fd, 0o700)  # open to others: closed first, else not used
            if os.fstat(fd).st_mode & 0o077:
                raise OSError("the timing directory is open to others")
        return fd
    except BaseException:
        os.close(fd)
        raise


TIMING_FAILURES_SUFFIX = ".failures.tsv"
TIMING_FAILURES_MAX_BYTES = 1024 * 1024
TIMING_BUSY_SECONDS = 0.02
ERROR_SHARING_VIOLATION = 32


def _valid_timing_name(name):
    return not name.startswith(".") and name.endswith(".tsv") and all(ch in PLAIN_ID_CHARS for ch in name)


def write_timing(log_path, text):
    """Append text to timing_dir()/<basename of log_path> in one write, refused when the log would then be larger
    than TIMING_MAX_BYTES. POSIX: _append_descriptors; Windows: _append_platform. Raises OSError; the callers ignore
    it, since timing never changes a decision. A failed append is not lost without trace: before the error is
    raised, one line (UTC time, exception class, message) is appended to <log name minus .tsv>.failures.tsv in the
    same directory, by the same writer, capped at TIMING_FAILURES_MAX_BYTES, so the number of records dropped is
    the line count of that file. That second append is attempted once and its own failure ignored: when the
    directory itself is refused (a link, someone else's, open to others) neither file is written, and the failure
    leaves no trace there."""
    name = os.path.basename(log_path)
    if name != log_path.rpartition(os.sep)[2] or not _valid_timing_name(name):
        raise OSError("not a timing log name")
    append = _append_platform if WINDOWS else _append_descriptors
    try:
        append(name, text.encode("utf-8", "replace"), TIMING_MAX_BYTES)
    except OSError as exc:
        _record_timing_failure(append, name, exc)
        raise


def _record_timing_failure(append, name, exc):
    """One line for the failed append of the log `name` in its .failures.tsv file; never raises."""
    try:
        import time
        stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        reason = " ".join(str(exc).split())[:200] or "-"
        line = f"{stamp}\t{type(exc).__name__}\t{reason}\n"
        append(name[:-len(".tsv")] + TIMING_FAILURES_SUFFIX, line.encode("utf-8", "replace"),
               TIMING_FAILURES_MAX_BYTES)
    except Exception:  # noqa: BLE001 - the failure record is best effort as the log is
        pass


def _append_descriptors(name, data, cap):
    """The POSIX append. The directory is reached through descriptors (_timing_dir_fd), the file opened relative to
    it with O_NOFOLLOW (no symlink), O_NONBLOCK (a FIFO without a reader fails at once instead of hanging the hook)
    and O_APPEND, then checked on the open descriptor: a regular file of this user, one link (a hard link to a
    file elsewhere is refused), mode 0600 (a file left open to others is refused, not written) and no larger than
    `cap` once the data is appended.

    The cap is soft under concurrency: hooks of one session run in parallel, and each checks the size it sees
    before its own write, so writers that check at the same moment can each append one record past the cap (at
    most one record per concurrently running hook process). Serialising them (flock) would make a hook wait on
    a lock any process of this user can hold; a bounded overshoot of a debugging log is the smaller cost."""
    dfd = _timing_dir_fd()
    try:
        base = os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0)
        try:
            fd = os.open(name, base | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=dfd)
            os.fchmod(fd, 0o600)  # whatever the umask left
        except FileExistsError:
            fd = os.open(name, base, dir_fd=dfd)
    finally:
        os.close(dfd)
    try:
        st = os.fstat(fd)
        if (st.st_mode & 0o170000) != 0o100000 or st.st_uid != platform("ownership").current_user() or \
                st.st_nlink != 1 or \
                (st.st_mode & 0o777) != 0o600:
            raise OSError("the timing log is not a private regular file of this user with one link")
        if st.st_size + len(data) > cap:
            raise OSError("the timing log would grow past its cap")
        os.write(fd, data)
    finally:
        os.close(fd)


def _append_platform(name, data, cap):
    """The Windows append, through core/platform, since Windows has no directory descriptors or O_NOFOLLOW.
    timing_dir() is made or checked private (secure_fs.make_private_dir: no reparse point from the drive root down,
    owner-only protected DACL); the log is created there with the private descriptor (safe_open.open_below "xb"),
    or an existing one opened without following a reparse point (open_below "r+b") and then checked against the
    private policy (secure_fs.verify_private: this user's, owner-only DACL, one link). open_below shares the file
    for reading only, so while it is held no other process can open it for writing or delete or rename it: the
    object verify_private checks is the one held (a file just created is not checked again: its handle holds
    delete access, which the check's open would conflict with, and it was made private), and the size seen before
    the write is the size the write extends, so the cap is exact here. A second hook that meets the held file
    (ERROR_SHARING_VIOLATION) tries again for at most TIMING_BUSY_SECONDS, then fails (and is counted, write_timing).

    Host-neutral code: on POSIX the same calls select the POSIX layer, which the tests use to exercise this path
    on any host; POSIX hosts still write through _append_descriptors, whose O_APPEND this path does not have."""
    secure_fs, safe_open = platform("secure_fs"), platform("safe_open")
    directory = secure_fs.make_private_dir(timing_dir())
    deadline = None
    while True:
        try:
            try:
                fh, created = safe_open.open_below(directory, name, "xb"), True
            except FileExistsError:
                fh, created = safe_open.open_below(directory, name, "r+b"), False
            break
        except OSError as exc:
            if getattr(exc, "winerror", None) != ERROR_SHARING_VIOLATION:
                raise
            import time
            deadline = deadline or time.monotonic() + TIMING_BUSY_SECONDS
            if time.monotonic() > deadline:
                raise
            time.sleep(0.002)
    with fh:
        if not created:
            secure_fs.verify_private(os.path.join(directory, name))
        if fh.seek(0, os.SEEK_END) + len(data) > cap:
            raise OSError("the timing log would grow past its cap")
        fh.write(data)


_MACHINERY = []


def _machinery():
    """(bootstrap, a SourceFileLoader subclass that compiles from source and never reads or writes bytecode)."""
    if _MACHINERY:
        return _MACHINERY[0]
    try:
        import _frozen_importlib as bootstrap
        import _frozen_importlib_external as external
    except ImportError:  # an interpreter without the frozen names: the same classes through importlib
        import importlib._bootstrap as bootstrap
        import importlib._bootstrap_external as external

    class SourceOnly(external.SourceFileLoader):
        def get_code(self, fullname):
            return self.source_to_code(self.get_data(self.path), self.path)

    _MACHINERY.append((bootstrap, SourceOnly))
    return _MACHINERY[0]


def load_source(name, path):
    """The module at path, compiled from its source: no bytecode is read or written, so no .pyc file anywhere
    can stand in for the plugin's code. It is registered in sys.modules under name while and after it runs."""
    bootstrap, SourceOnly = _machinery()
    spec = bootstrap.spec_from_loader(name, SourceOnly(name, path))
    mod = bootstrap.module_from_spec(spec)
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return mod


def _platform_loader(platform_dir):
    """core/platform/_loader.py, the plugin's one loader of the core.platform package, read from platform_dir,
    compiled from its source (no bytecode read or written) and registered as ifs_platform_loader, once per process.
    Identical in every module that loads the platform layer. A loader that cannot be read raises ImportError, as does
    every failure of its load() (PlatformLoadError), and the callers fail closed on it."""
    path = os.path.realpath(os.path.join(platform_dir, "_loader.py"))
    loader = sys.modules.get("ifs_platform_loader")
    if loader is not None and getattr(loader, "__file__", None) == path:
        return loader
    try:
        import _frozen_importlib as bootstrap
        import _frozen_importlib_external as external
    except ImportError:
        import importlib._bootstrap as bootstrap
        import importlib._bootstrap_external as external

    class SourceOnly(external.SourceFileLoader):
        def get_code(self, fullname):
            return self.source_to_code(self.get_data(self.path), self.path)

    spec = bootstrap.spec_from_loader("ifs_platform_loader", SourceOnly("ifs_platform_loader", path))
    loader = bootstrap.module_from_spec(spec)
    try:
        spec.loader.exec_module(loader)
    except (OSError, SyntaxError) as exc:
        raise ImportError(f"cannot load {path}: {exc}") from exc
    sys.modules["ifs_platform_loader"] = loader
    return loader


def platform(concern=None):
    """The core/platform package of the plugin this file belongs to (<plugin-root>/core/platform), or its public
    module `concern`, through core/platform/_loader.py, the loader every module of the plugin uses: loaded once per
    process under the name core.platform, every module compiled from source, so the gate, the isolation hook, the
    dispatcher and setup's ask hook share one copy in-process. A core.platform loaded from another directory is
    refused. Raises ImportError (PlatformLoadError) when it cannot load; the callers fail closed."""
    return _platform_loader(os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))),
                                     "platform")).load(concern)


# ------------------------------------------------------------------------------------- spelling on disk
# A directory on a case-insensitive volume (APFS and HFS+ as macOS formats them by default) finds an entry under any
# case of its name, and APFS finds one under either Unicode normalisation too. The gate and the isolation hook compare
# paths as strings, so they spell every path they compare the way the file system holds it first (ondisk). Whether a
# directory folds is asked of the file system, per directory, by looking an entry up under another spelling and
# comparing (st_dev, st_ino) (lookup_folds); the platform decides nothing, so on a case-sensitive volume every path
# keeps its spelling. Where a directory folds, the spelling comes from the kernel (F_GETPATH on macOS, which also
# names a firmlinked directory, /System/Volumes/Data/<path>, by its <path>) or from the directory's
# entries (and on Windows, where directories cannot be opened as descriptors, from the entries alone; realpath there
# already spells existing components as NTFS holds them). The caches are per process: in the dispatcher's process the
# gate and the isolation hook share them. They keep only what a later write of the same process cannot make wrong in a
# way that matters: the hooks create directories as they run (the gate its state directory, the isolation hook its
# registrations), and a test process runs many evaluations, so a component found missing is looked up again on every
# call, a path is remembered only once all of it exists, and a directory listing is reused only while the directory's
# modification time is unchanged and holds the name asked for (a name it lacks is read from a new listing before
# PathUnknown is raised). Windows, where every component is spelled from its parent's listing, met the stale listing
# first: a directory the gate had just created was "listed" by a listing taken before it existed, and every call
# that named a path below it was denied.

_ONDISK = {}     # path -> its spelling on disk, for this process; only paths whose every component exists
_FOLDS = {}      # (directory, "case" or "form") -> whether the directory finds an entry under that other spelling
_ENTRIES = {}    # directory -> (its st_mtime_ns when listed, its entries or None)
_KERNEL = {}     # directory -> the path the kernel gives it (F_GETPATH), or None
_LSTAT = {}      # path -> its lstat, for a path that exists: the roots share long prefixes


def _lstat(path):
    """os.lstat(path), or None when it cannot be looked up. Only a successful lstat is kept: a missing component may
    be created later in the same process."""
    st = _LSTAT.get(path)
    if st is None:
        try:
            st = _LSTAT[path] = os.lstat(path)
        except OSError:
            return None
    return st


class PathUnknown(Exception):
    """A path the file system finds under another spelling, whose own spelling cannot be read."""


def _alias(name, kind):
    """name with the first letter that has a one-letter other case flipped ("case"), or, for a non-ASCII name, in the
    other Unicode normalisation ("form"); None when it has no such spelling."""
    if kind == "case":
        for i, ch in enumerate(name):
            other = ch.swapcase()
            if len(other) == 1 and other != ch:
                return name[:i] + other + name[i + 1:]
        return None
    if name.isascii():
        return None
    import unicodedata
    for form in ("NFD", "NFC"):
        other = unicodedata.normalize(form, name)
        if other != name:
            return other
    return None


def _same_file(st, path):
    try:
        other = os.lstat(path)
    except OSError:
        return False
    return (other.st_dev, other.st_ino) == (st.st_dev, st.st_ino)


def lookup_folds(directory, name=None, st=None, kind="case"):
    """Whether `directory` finds an entry under another spelling of `kind` (case, or Unicode normalisation): the file
    system is asked by looking up an alias of `name` (an entry of it, whose lstat is st) and comparing (st_dev,
    st_ino). Without a name, the directory's own name is looked up in its parent when both are on one volume (the
    volume's rule), else the first entry of the directory that has an alias. None when it cannot be told (no name
    has an alias, the directory cannot be listed). Cached per directory and kind for the process."""
    key = (directory, kind)
    if key in _FOLDS:
        return _FOLDS[key]
    answer = None
    alias = _alias(name, kind) if name is not None else None
    if alias:
        answer = _same_file(st, os.path.join(directory, alias))
    elif name is None:
        parent, own = os.path.split(directory)
        try:
            mine, theirs = os.lstat(directory), os.lstat(parent)
        except OSError:
            mine = theirs = None
        if mine is not None and own and theirs.st_dev == mine.st_dev and _alias(own, kind):
            answer = _same_file(mine, os.path.join(parent, _alias(own, kind)))
    if answer is None and name is None:
        for entry in _entries(directory) or []:
            alias = _alias(entry, kind)
            if alias:
                try:
                    found = os.lstat(os.path.join(directory, entry))
                except OSError:
                    continue
                answer = _same_file(found, os.path.join(directory, alias))
                break
    if answer is not None:
        _FOLDS[key] = answer
    return answer


def _entries(directory, fresh=False):
    """The directory's entries, or None when it cannot be listed. A listing is reused while the directory's
    modification time is the one it had when it was listed (the time is read before the listing, so a change made
    in between makes the next call list again); fresh lists it again in any case. A modification time can repeat
    within the file system's clock tick (NTFS takes it from a system clock that advances in steps of milliseconds),
    so a listing that lacks a name is never trusted on its own: _entry lists again before it concludes anything."""
    try:
        stamp = os.lstat(directory).st_mtime_ns
    except OSError:
        stamp = None
    cached = _ENTRIES.get(directory)
    if not fresh and stamp is not None and cached is not None and cached[0] == stamp:
        return cached[1]
    try:
        listing = os.listdir(directory)
    except OSError:
        listing = None
    _ENTRIES[directory] = (stamp, listing)
    return listing


class _Stale(Exception):
    """A component the kept lstat (_LSTAT) holds as existing that the file system no longer has as that file."""

    def __init__(self, path):
        super().__init__(path)
        self.path = path


def _check_current(path, st):
    """Raise _Stale when path is no longer the file whose kept lstat is st: removed, or replaced by another file. The
    kept lstat outlives the file (a test's temporary directory removed after an earlier evaluation in the same
    process lstat'ed it), so before a component is refused as unspellable it is looked up again."""
    try:
        now = os.lstat(path)
    except OSError:
        raise _Stale(path) from None
    if (now.st_dev, now.st_ino) != (st.st_dev, st.st_ino):
        raise _Stale(path)


def _forget(path):
    """Drop what the caches keep for path and every path below it."""
    below = path.rstrip(os.sep) + os.sep
    for cache in (_ONDISK, _LSTAT, _ENTRIES, _KERNEL):
        for key in [k for k in cache if k == path or k.startswith(below)]:
            del cache[key]
    for key in [k for k in _FOLDS if k[0] == path or k[0].startswith(below)]:
        del _FOLDS[key]


def _entry(directory, name, st):
    """The name under which `directory` holds the file whose lstat is st (found by looking up `name`). A name the
    kept listing holds is returned as it is; any other answer, a respelling or PathUnknown, comes from a listing
    taken now, since the entry may be newer than the kept listing (created or renamed by this process or another).
    Raises _Stale instead of PathUnknown when the entry is no longer that file (st was kept from before it was
    removed): ondisk then walks the path again from fresh lookups."""
    entries = _entries(directory)
    if entries is not None and name in entries:
        return name
    entries = _entries(directory, fresh=True)
    if entries is None:
        _check_current(os.path.join(directory, name), st)
        raise PathUnknown(f"{os.path.join(directory, name)} exists under another spelling, and {directory} cannot "
                          "be listed to read its own")
    if name in entries:
        return name

    def key(text):
        if not text.isascii():
            import unicodedata
            text = unicodedata.normalize("NFD", text)
        return text.casefold()
    wanted = key(name)
    for candidate in [e for e in entries if key(e) == wanted] + entries:
        if _same_file(st, os.path.join(directory, candidate)):
            return candidate
    _check_current(os.path.join(directory, name), st)
    raise PathUnknown(f"{os.path.join(directory, name)} exists, but {directory} lists no entry for it")


def _kernel_path(directory, st):
    """The path the kernel gives the directory whose lstat is st (core/platform safe_open.kernel_path: F_GETPATH on
    macOS, /proc/self/fd on Linux), when it names that same directory; else None (a directory that cannot be opened
    as a descriptor, Windows among them, or a kernel that cannot say)."""
    if directory in _KERNEL:
        return _KERNEL[directory]
    found = None
    try:
        fd = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0))
    except OSError:
        fd = -1
    if fd >= 0:
        try:
            # Loaded here, not at the top: the dispatcher's fast path loads this module and nothing else.
            path = platform("safe_open").kernel_path(fd)
            if path and os.path.isabs(path) and _same_file(st, path):
                found = path
        except (OSError, ValueError):
            pass
        finally:
            os.close(fd)
    _KERNEL[directory] = found
    return found


def _root_parts(path):
    """(root, components) of an absolute path: ("/", [...]) on POSIX, ("C:\\", [...]) on Windows, the drive letter
    in upper case (Windows finds a drive under either case, and realpath spells it upper)."""
    drive, rest = os.path.splitdrive(path)
    if os.altsep:
        rest = rest.replace(os.altsep, os.sep)
    if len(drive) == 2 and drive[1] == ":":
        drive = drive.upper()
    return drive + os.sep, [p for p in rest.split(os.sep) if p]


def ondisk(path):
    """path (absolute, without `..`, its directories resolved as realpath leaves them; its last component may be a
    symlink, which is not followed) with every component that exists spelled the way the file system holds it, where
    the directory holding it finds it under another spelling. Everywhere else it keeps its spelling: a component
    that does not exist (and everything below it, which the write creates as spelled), a component in a directory
    that does not fold (so on a case-sensitive volume the path is returned unchanged), and a component this user
    cannot look up (EACCES on a directory above it), through which no process of this user reaches a file either.
    Raises PathUnknown when a component exists under another spelling and its own cannot be read: the guards then
    deny (fail closed).

    A component whose kept lstat turns out stale (removed or replaced since this process looked it up: the second
    Windows run, 2026-12-09, TestQuotedPathEntry, where an earlier test's temporary
    directory was still "found" from the cache and refused because its parent no longer listed it) has every cache
    below it dropped and the path walked once more from fresh lookups; a component that goes stale again within that
    walk (removed while it is spelled) is refused."""
    try:
        return _ondisk(path)
    except _Stale as stale:
        _forget(stale.path)
    try:
        return _ondisk(path)
    except _Stale as stale:
        raise PathUnknown(f"{stale.path} was removed or replaced while its spelling was read") from None


def _ondisk(path):
    """ondisk's walk, raising _Stale for a component whose kept lstat no longer holds."""
    known = _ONDISK.get(path)
    if known is not None:
        return known
    root, parts = _root_parts(path)
    if WINDOWS:
        # One spelling of the drive and the separators whatever the volume does below it: c:/x and C:\x are one
        # path (a review brief spells paths with "/" for Git Bash, the gate's roots come from realpath).
        path = os.path.join(root, *parts)
    walked = []  # (directory, name, lstat, folds) of each component that exists
    directory = root
    for part in parts:
        here = os.path.join(directory, part)
        st = _lstat(here)
        if st is None:
            break
        folds = bool(lookup_folds(directory, part, st) or lookup_folds(directory, part, st, "form"))
        walked.append((directory, part, st, folds))
        directory = here
    result = path
    if any(folds for _d, _p, _s, folds in walked):
        rest = parts[len(walked):]
        leaf = None if (walked[-1][2].st_mode & 0o170000) == 0o040000 else walked.pop()  # a file or a symlink
        base = os.path.join(root, *(part for _d, part, _s, _f in walked))
        if any(folds for _d, _p, _s, folds in walked):
            # The directories: the kernel's path for the deepest one, else each folding one from its parent's entries.
            base = _kernel_path(base, walked[-1][2]) or os.path.join(root, *(
                _entry(parent, part, st) if folds else part for parent, part, st, folds in walked))
        if leaf:
            parent, part, st, folds = leaf
            rest = [_entry(parent, part, st) if folds else part] + rest
        result = os.path.join(base, *rest)
    if len(walked) == len(parts):  # a path with a missing component may be created, in any spelling, later
        _ONDISK[path] = result
    return result


def fold(text):
    """text as a volume that ignores letter case and Unicode normalisation compares names: the Unicode canonical
    caseless match, "NFD(toCasefold(NFD(X))) = NFD(toCasefold(NFD(Y)))" (The Unicode Standard, section 3.13, D145,
    read 2026-11-24), with format characters (Unicode category Cf) dropped first, since HFS+ skips some of them when
    it compares names. No character folds to or from "/", so a path folds component by component. ASCII text is
    only lower-cased, without loading unicodedata. A string operation: it asks the file system nothing, so it folds
    on a volume that tells case apart too, which only a check that denies what matches may rely on."""
    if text.isascii():
        return text.lower()
    import unicodedata
    visible = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    return unicodedata.normalize("NFD", unicodedata.normalize("NFD", visible).casefold())


def name_folds(directory):
    """Whether the names the gate looks for under `directory` (a repository, the Claude configuration directory, an
    ai-planning/ directory) match in any case: the deepest existing directory of it folds case (lookup_folds). An
    answer that cannot be had counts as no; the callers that guard take it as yes (fail closed)."""
    probe = directory
    while not os.path.isdir(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            return None
        probe = parent
    return lookup_folds(probe)


def within_root(path, root, unknown_folds=False):
    """Whether path is root or lies below it, both spelled on disk (ondisk). A root that does not exist yet (the
    advisory cache or a snapshot directory before its first use) keeps the spelling given below its deepest existing
    directory, and so does path: there the names are compared folded (fold), where that directory finds names under
    another spelling (name_folds), since only then are the two one place. unknown_folds is what an answer that cannot
    be had counts as: no for a check that lets through what lies within (the isolation hook's allowed roots), yes for
    one that denies it (the approval gate's protected roots), so each fails closed."""
    if _under(path, root):
        return True
    anchor = root
    while not os.path.lexists(anchor):
        parent = os.path.dirname(anchor)
        if parent == anchor:
            return False
        anchor = parent
    missing = [part for part in root[len(anchor):].split(os.sep) if part]
    if not missing or not _under(path, anchor):
        return False
    folds = name_folds(anchor)
    if not (unknown_folds if folds is None else folds):
        return False
    rest = [part for part in path[len(anchor):].split(os.sep) if part]
    return len(rest) >= len(missing) and all(fold(a) == fold(b) for a, b in zip(rest, missing))


def _under(path, root):
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)
