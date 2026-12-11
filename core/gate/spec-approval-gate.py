#!/usr/bin/env python3
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""spec-approval-gate.py: K22, keeps a project repository read-only until the user approves its plan.

Owner: the implement-from-spec plugin; this file lives in the plugin's core/gate/ directory. Standard
library only (Python 3.9+, the python3 macOS ships).

Plugin mode (--skills-dir), the plugin's mode. The plugin's hooks/hooks.json registers the gate once, in every
session: record (UserPromptSubmit) and plan-changed (PostToolUse) as commands of this file, and activate,
guard-edit and guard-bash through the plugin's one PreToolUse hook, core/gate/ifs-pretool.py, which runs them
in-process (run_event) with the same --skills-dir. It is inert, and writes no state, until the session starts
one of the plugin's gated skills (a skill whose directory holds a gate_rules.json), through the Skill tool
(`activate`) or the user's /<plugin>:<skill> command (`record`). Starting the skill registers the repository
the session is in; writing an `ai-planning/*.plan` in another repository registers that one too. Only
registered repositories are gated; every other repository stays writable. The rules are the union of the gated
skills' rules files. The state belongs to the session and lives in the plugin's data directory
(CLAUDE_PLUGIN_DATA). Plugin hooks also see the tool calls of subagents (their payloads carry `agent_id`), and
those are gated exactly like the main conversation.

What it gates. Until the user approves a registered project's plan, writes inside the project outside
`writable_before_approval` (ai-planning/ and .claude/) are denied, through Write/Edit/NotebookEdit and through
the shell. Paths are resolved through `..` and symlinks first. Inside .claude/, the files that could switch
the gate off (`.claude/settings.json`, `.claude/settings.local.json`, anything under `.claude/hooks/`, and
.claude/ itself) are denied until approval and ask after it, also where a symlink makes them live. The gate's
own state, its directory (core/gate/), the plugin's hooks/, the skills' rules and the whole installed plugin
tree (the plugin root, or its core/, hooks/, bin/, skills/, agents/ and .claude-plugin/ when it holds no
manifest; in plugin mode also the plugin root above --skills-dir) are never writable while the gate is
registered, and neither is the other hooks' state (core/gate/ifs_paths.py state_write_roots: the reviewer
registrations, the activation records, the review snapshots and the timing log), the dependency audit's
advisory cache and build output or the IaC scan's raw scanner output, which only their own commands write, so a
tool call cannot lift a reviewer's isolation, rewrite a snapshot's records, plant an advisory dataset that reads a
vulnerable project as clean or plant a scanner report that reads a failing template as clean; a shell command
may not even name the registrations or the records. An edit of an approved plan revokes the approval when the
edit starts (PreToolUse), not only when it is recorded, and so does a write into its specification draft
(Specification drafts, below).

Activation records (plugin mode). Starting a gated skill also writes
~/.local/state/implement-from-spec/active/gate-<session>.json, which names the session's state file and is
located from HOME alone. While it exists, a state file that is missing, unreadable or not the one it names
(the environment moved CLAUDE_PLUGIN_DATA or XDG_STATE_HOME between two calls) never makes the session
ungated: every guard denies, a further activation is refused, and the user starts a new session.

Skill mode (--rules FILE), the alternative registration. A skill's `hooks` frontmatter registers the
gate with that skill's rules file. A project repository is then the nearest enclosing git work tree of a
path, unless that work tree is the Claude configuration directory (~/.claude, or $CLAUDE_CONFIG_DIR), or
any repository the session has enrolled by writing one of its plans (so a moved .git does not ungate it).
Skill hooks stay registered for the rest of the session, so every git repository written to later in the
same session is gated too, and they do not reach subagents.

Approval. Each Write/Edit of `<repo>/ai-planning/*.plan` records the plan, its sha256 and an event
number, and makes it the repository's current plan; a shell write to a plan is denied, so every plan
version passes through this record. The approval reply is the whole message: `approve` or `approved`,
optionally followed by the plan name (its stem) or the repository directory, and at most a closing full
stop or exclamation mark. Anything longer approves nothing. A bare reply approves the one pending plan; a
named reply approves only the plan it names; when several repositories have pending plans the name is
required. Copies of the hook registered by several skills (skill mode) see one reply as one (a 10-second
window). The plan must still have the sha256 it had when it was last written through Write/Edit, so a
change made behind the hook's back is never approved unseen. Approval holds while the plan is unchanged
and is still its repository's current plan; any change revokes it for good (a later restore of the old
bytes does not bring it back). A deleted plan revokes it too. Approval belongs to the session that gave
it; another session stays denied.

Specification drafts. A plan's draft is `<repo>/ai-planning/<slug>.spec/` beside `<slug>.plan`, and the plan binds
it with one `Draft digest: sha256 <hex>` line under `## Specification changes`; core/gate/draft_digest.py defines
the line and the digest, for this file and the skill's spec-layout.py alike, and is loaded only on an approval reply
(bind_draft) and before a write to a drafted path of an approved draft (draft_problem). The other draft checks run
only for approvals that bind a draft (string comparisons, and an lstat for a write inside such a repository), so a
call in a session without one costs what it did before. On the reply the gate reads the line from the same bytes
whose sha256 it checks and computes the draft's digest: it approves only when the two are equal, and refuses,
naming the reason and asking for the plan and its draft to be re-checked, a line it cannot read (two lines, a
malformed one, a label outside `## Specification changes`; a line inside a code fence is no line), a line whose draft
is missing, cannot be digested (a symlink or special file in it or as it, an unsafe name, an unreadable entry) or has
another digest, and a draft directory whose plan has no line (an unbound draft). A plan with neither is approved as
before, and nothing about it changes. The approval records the digest, the draft's file list and, for each drafted
path whose canonical form (resolved through symlinks, spelled on disk) is not the path its name spells in the
repository (a symlinked specification/), that canonical form (draft_aliases). While it holds:
  - a write into the draft, or one that names ai-planning/, the directory holding it (a rename or deletion of the
    draft included), revokes the approval when the write starts, through revoke(), the path an edit of the approved
    plan takes. It covers Write, Edit, MultiEdit and NotebookEdit and every shell target the analysis resolves (rm,
    mv's sources, a cp or ln onto a draft file, a hard link's source, cp -l's included), paths resolved through `..`
    and symlinks and checked by the name they were reached by too. The revocation holds even when the write never
    runs (another part of the command is denied, the user declines the permission prompt), and it holds for the whole
    command: every other write of the command, before the draft write or after it, is judged without the approval.
    The write itself is allowed, like any write under ai-planning/; plan-changed reports the revocation after a
    Write/Edit/MultiEdit, and makes it then when the approval was recorded after the write was let through (the user
    approved while it ran: draft_changed), and later denials say why (approval_status). Before approval the draft
    stays writable
  - before a write to a repository path for which the approved draft holds a file, or a directory of one, the
    repository itself, or a path the draft holds now (a file added since), by its name or through a canonical form
    the approval recorded (inside the repository or outside it), the gate computes the draft's digest again; when it
    differs, cannot be computed, or the path is the draft's own file under another name (a hard link), the approval
    is revoked and the write denied. So a copy reads the approved bytes at the moment it starts. The gate does not
    compare what is written: the bytes that reach the drafted path are judged only by the skill's later byte-for-byte
    comparison with the draft (spec-layout.py check)
Residuals: a write the analysis sees only as somewhere under a directory (git, formatters, inline code, a target it
cannot resolve) is checked as a location and revokes only when that location is in the draft; a write that names the
repository itself (rm -r ., a copy into .) re-checks the draft but does not revoke; a change made behind the
hook's back (a script file, a hard link made outside the session) revokes nothing; a change between the re-check
and the copy's read (a tool call running in parallel, whose own check revokes the approval) is not seen by that copy;
a shell or NotebookEdit write into the draft that lands after the approval has no plan-changed event, so it does not
end the approval when it lands; and a symlink re-pointed after the approval moves a drafted path out of the forms the
approval recorded. Each is caught at the next write to a drafted path, or, after the last one, by the skill's check.
Without
core/gate/draft_digest.py (missing or broken) no draft can be checked: a plan with any trace of one (its folder, a
`Draft digest` label) is refused, a write to a drafted path is denied, and a plan without a draft is approved as
before.

Spelling. A directory on a case-insensitive volume (APFS and HFS+ as macOS formats them by default) finds an entry
under any case of its name, and APFS finds one under either Unicode normalisation: there /r/PROJ/src/a.py is
/r/proj/src/a.py, and RM runs /bin/rm. So every path the gate compares, from Write/Edit/NotebookEdit and from the
shell analysis alike, and every root it compares them with (registered repositories, plans and drafts, the gate's
and the other hooks' state, the plugin tree, the Claude configuration directory), is first spelled the way the file
system holds it (ondisk, after realpath): each existing component is looked up under another case (or, non-ASCII,
another normalisation) in its directory and, where that finds the same (st_dev, st_ino), spelled from the kernel's
path for the directory (fcntl F_GETPATH on macOS, which also gives a firmlinked /System/Volumes/Data/<path> its
<path>) or from the directory's entries. Components that do not exist yet keep their spelling. The names
the gate looks for itself match in any case where the directory they are looked up in folds: ai-planning/ and the
other writable prefixes, .plan, .claude/settings*.json and .claude/hooks/, the user's settings and hooks, and in a
shell command the gate's state directories and its script (a guard also folds when folding cannot be told). A
program word with a capital letter is spelled as the file system holds the program the shell finds for it on PATH
(RM is rm; CD stays CD, since /usr/bin/cd does not change the shell's directory). Folding is asked of the file
system per directory, never inferred from the platform: on a case-sensitive volume every path keeps its spelling and
every name matches exactly. A name whose directory folds but whose spelling cannot be read (a directory
this user may search but not list) denies the call (PathUnknown); a path this user cannot look up at all keeps its
spelling, since no process of this user reaches a file through it. The cost falls on calls that compare paths: an
lstat or two per directory and, where it folds, one F_GETPATH or listing, once per process; an ungated session's
prompt, and the PostToolUse record of a Write outside ai-planning/, compare none. Residuals: a program found only on
the Bash tool's PATH and not the hook's is not respelled, and a firmlink alias on a case-sensitive system volume
keeps its spelling.

Bash. Every segment is analysed and the decisions are aggregated: deny beats ask beats nothing, so a
command rule that asks never lets an unapproved write in the same command through. The shell analysis
covers redirections (>&FILE and <> included), the usual writers (rm, cp, mv sources and destinations, tee,
install, ln, rsync, chmod, sed -i, perl -pi, awk output redirection, find -delete and -exec, xargs, git
after its global options, tar -x and unzip, formatters, Maven and Gradle goals that rewrite the source
tree, dependency tools, curl -o, aws s3 cp), the writes a skill's `write` command rules declare (tools that
write into the directory they work in as a side effect: terraform init writes .terraform/, cdk synth cdk.out/,
a Maven build target/; -chdir, -f, -p and --prefix resolved), a copy into an existing directory through a
symlink in it, a hard link (ln, cp -l: its source counts as written; a hard-linked file under ai-planning/ stays
read-only), reserved words (then, do, {, function NAME), `bash -c` strings (-lc and other clusters), eval, env -S, here-documents
and here-strings fed to a shell, find -exec bodies, `$(...)` and backtick command substitutions (in unquoted
here-document bodies too), and inline interpreter code that writes files or runs commands, including a
here-document fed to `python3 -` (its path literals and its working directory; the literal command strings
it runs are analysed like a shell command), the interpreter known by the program word the shell runs, so a quoted,
respelled or wrapped one ('python3', PYTHON3, env python3.12) and a quoted or attached -c are inline code too. Quoted operator characters are words, not operators; options
after `--` are operands and one-letter options take attached values (cp -tDIR, tar -xf/ARCHIVE). cd, pushd,
popd and env -C are followed; a cd that may fail or may not run (after && or ||, inside if), cd -, an
unexpanded directory, and cd's logical and physical directory all stay in play. Variables assigned earlier in
the command, `$PWD`, `${VAR:-default}` and the hook's environment are expanded where the shell would expand
them (not inside single quotes; a nested shell also gets the assignments its command line and env pass it); a
write target that still cannot be resolved, a program named by an unresolved variable, the commands a shell
reads from standard input, nesting deeper than MAX_DEPTH, the arguments xargs feeds a writer, and a command
the shell lexer cannot parse (an unterminated quote) count as a write at the working directory and at the
repository holding it, so they are denied inside an unapproved project. A git command whose effect its words do
not show is opaque, denied there before approval and asking after it: a global option other than --no-pager and -P
(-c and --config-env name programs through configuration; -C, --git-dir and --work-tree that lead out of the work
tree holding the working directory and out of the repositories gated skills were started in point git at another
repository's configuration; in plugin mode a repository the session knows only from a plan written into it does not
count, since any repository's ai-planning/ can be written: git_homes), a git run in a directory a cd, pushd or env -C
of the same command led to out of those repositories (judged at that directory and at the working directory), a GIT_*
or pager and editor variable the command sets (GIT_CONFIG_*, GIT_DIR, GIT_PAGER ...; on Windows in any letter case),
a subcommand git does not have built in (an alias, a git-<name> program on PATH), git help, --help and a lone -h, a
subcommand option or form that starts a program (--ext-diff, --textconv, grep -O, --upload-pack, rebase -x, difftool,
submodule foreach, bisect run), and git config --edit or a write with --global, --system or --file; a long option
counts also abbreviated, as git's option parser reads it (ls-remote --upload-p, config --glob, archive --out). The
table is ps_tables.json native.git, shared with the PowerShell allowlist. A git config write in the repository writes
its work tree, --output names a file written, and the same table lists the subcommands that write the work tree and
those that write a path they are given (bugreport and diagnose reports, a bundle, merge-file's result, a mailbox
split, a pack, marks and index files, a new repository or worktree, the credential store), each relative to where git
reads it from (the directory it runs in, or the top of its work tree); where the paths come from the input instead
(apply --unsafe-paths, fast-import --allow-unsafe-features, checkout-index --prefix) the command is opaque
(git_opaque, git_targets, git_path_targets). Configuration a repository or the user already holds is obeyed by plain
git status too and is not seen. Before approval, `ln -s` to a path that may not be written is refused, and a write
under a path an earlier segment of the same command copied, moved, linked or extracted into the project is denied
(the analysis sees the file system before the command
runs). A command that runs the gate's own script or the PreToolUse dispatcher (under any spelling or
symlink), names its state directory, or sets the variable that locates it is denied. It is a guard against
mistakes, not a sandbox: a script file run by an interpreter is not inspected, inline code that writes
through an API the gate does not know is not seen, a hard link made outside the project before the session
is not detected, and a determined
process running as the same user can still reach the state; the approval comes from the user's reply,
recorded only by the UserPromptSubmit hook.

Windows. Claude Code's PowerShell tool is gated next to Bash (guard-powershell). Its command is parsed by PowerShell's
own parser, once per call: core/gate/ps-ast.ps1, run by the engine the PowerShell tool runs (PowerShell 7 when it is at
its fixed install location, else Windows PowerShell 5.1 from the system directory, and only a trusted file; the pwsh.exe
on PATH, which the tool finds, must be that same file, and with Windows PowerShell there must be none), receives the
command as data on standard input and prints the syntax tree, evaluating nothing; so the pipeline-chain
operators of PowerShell 7 (&&, ||) are analysed where 7 runs them. core/gate/ps_analysis.py reads the tree against the
positive allowlist of core/gate/ps_tables.json (command identities, the engine's built-in aliases, parameters and their
effects, the AWS cmdlet-to-operation map). A command that cannot be analysed (a parse error, a missing or untrusted
engine, a helper out of its bounds) and what the analysis cannot see into (script blocks, Invoke-Expression, the call
and dot-source operators with a computed target, nested interpreters, encoded commands, splatting, unknown commands or
parameters, other providers, wildcard destinations, PowerShell 7's ternary, null-coalescing and null-conditional
operators) are denied in a project before approval and ask after it, since they could hide a live change; anything else
that is not listed in the plan's pre-approval list (reading and listing, writing the planning folders, git's read
commands, the plugin's own scripts) waits for approval. Write paths are judged like the shell's; a native program's
static command line goes through the Bash analysis and the command rules, so terraform apply asks from PowerShell as
from Bash; an AWS cmdlet whose operation changes something asks before and after approval. Bash under Git Bash keeps the
Bash analysis with Windows paths (core/gate/winpaths.py: C:\\x, C:/x and /c/x name one file, the MSYS mount table
resolves /tmp and /usr, UNC, device and drive-relative paths are refused), a batch file given an argument cmd.exe
would read again, a Windows interpreter it starts (cmd,
powershell, pwsh) and a command that switches MSYS argument conversion off (MSYS_NO_PATHCONV, MSYS2_ARG_CONV_EXCL, in
the command or the environment) are treated like an opaque PowerShell construct, and a program word matches the command
rules without its Windows suffix in any letter case (terraform.exe, CDK.CMD). Comparisons there ignore letter case
(ifs_paths name folding); the state lives under the user's local application data directory, private through
core/platform. Approval detection is unchanged: it reads the user's reply, not a shell. The plan digest reads a CRLF
pair as LF and every other byte as content (draft_digest.plan_sha256), so a checkout that converts line endings binds
the same plan.
Path spellings Windows reads as another name (an alternate data stream such as settings.local.json::$DATA, a trailing
dot or space, a reserved device name, an 8.3 short name) are refused before any guard pattern sees them, for every
tool (host_path). PowerShell names resolve in its own precedence: an alias, a function of the session (cd.., cd\\ and
the drive functions change the location, so they are opaque), a cmdlet, then the first file PATH holds in PowerShell's
search order (a relative entry, name.ps1, then PATHEXT); a program the gate does not find, a found file it does not
trust, a PowerShell script and a file started through its extension's association are opaque rather than skipped for a
later one, and a batch file is never permitted before approval and is opaque with an argument cmd.exe would read
again. A native program started from PowerShell gets "/x" unconverted, so such a path word is not resolved through the
MSYS mount table, and a PowerShell write the gate cannot resolve asks after approval. Before approval no .git is
written under a planning folder (git's read commands run programs a repository's configuration names), and neither is
a git control entry with no .git in the path (HEAD, config, packed-refs, commondir, objects/, refs/, hooks/, info/,
worktrees/), from which git takes a directory for a bare repository; after approval a write that completes such a
layout there, or adds to one, is denied. A tree a command extracts or copies into a planning folder is not looked into.

The user's Claude settings. In a gated session the user's settings files and hooks
(<config>/settings.json, settings.local.json, hooks/; <config> is $CLAUDE_CONFIG_DIR or ~/.claude) are
denied until a plan is approved and ask after it, like the project's own, also where a symlink makes them
live (the name a file is reached by and the file it really is are both checked).

Two registration modes (described above):
  --skills-dir DIR   plugin mode, registered by the plugin's hooks/hooks.json
  --rules FILE       skill mode, registered by a skill's `hooks` frontmatter

Subcommands, one per hook event:
  activate      PreToolUse Skill  plugin mode: starting a gated skill registers the current repository
  record        UserPromptSubmit  an approval reply approves the pending plan (plugin mode: a
                                  /<plugin>:<skill> command also registers the repository)
  guard-edit    PreToolUse        Write/Edit/MultiEdit/NotebookEdit
  guard-bash    PreToolUse        Bash
  guard-powershell PreToolUse     PowerShell (Claude Code on Windows)
  plan-changed  PostToolUse       a Write/Edit of <repo>/ai-planning/*.plan (in a plan's draft: reports the
                                  revocation the write made, or makes it when the approval came after the
                                  write was let through)

Failure policy. A guard that fails (a malformed payload, a hook error, a rules file that is not of the
documented shape in skill mode, a lost state of an activated session) denies in a gated session; in plugin
mode a session that never started a gated skill is never blocked; a path whose spelling on disk cannot be read and a
draft that cannot be checked (draft_digest.py missing) deny like any other guard failure, and so does a session state
whose lock another hook call has held past STATE_LOCK_SECONDS (a stuck holder fails the calls instead of hanging
them; approval cannot be read without the lock, so the call is denied after approval too). When the payload is not
valid JSON, its
session is read from the raw text so a gated session still fails closed. Starting a gated skill when the gate cannot record the session (its
state directory unwritable) is refused: the Skill call is denied, the /<plugin>:<skill> prompt blocked.
In plugin mode a skill's unreadable or malformed gate_rules.json (or one that has gone after its skill
started) keeps the default writable prefixes, and every shell command in a gated session asks until it is
fixed. Every decision is JSON on stdout with exit
0; Claude Code treats any other exit but 2 as a non-blocking error, so no failure path exits non-zero
from a guard. The paths and commands a reason or notice quotes lose their control characters and bidi
controls first (clean), so text the model supplied cannot start a new line or restyle the text.

Usage (the guard-edit event of a Write in plugin mode, by hand; Claude Code runs it through ifs-pretool.py):
  echo '{"session_id":"s1","cwd":"/repo","tool_name":"Write","tool_input":{"file_path":"/repo/src/a.py"}}' \
    | python3 -I <plugin-root>/core/gate/spec-approval-gate.py guard-edit --skills-dir <plugin-root>/skills
The unit tests, which execute every gate_rules.json example, are kept in the development repository.
"""

import os
import sys
from time import monotonic as _monotonic  # first: the opt-in timing log (run_timed) counts from here; built in

_HOOK_T0 = _monotonic()

# The gate's own directory is not an import location: Python puts a script's directory first on sys.path, so a
# json.py written next to this file would run inside every hook call. os and sys are loaded at interpreter
# startup and need no lookup. PYTHON* variables and the user's site-packages are for the hook command to
# exclude (python3 -I).
if sys.path and os.path.realpath(sys.path[0] or os.getcwd()) == os.path.dirname(os.path.realpath(__file__)):
    del sys.path[0]

import collections  # noqa: E402 - after the sys.path guard above; argparse and tempfile load where used
import contextlib
import glob
import hashlib
import json
import re
import shlex
import time

HOOK_FILE = os.path.realpath(__file__)


def load_paths():
    """core/gate/ifs_paths.py, the state locations every check shares, loaded by path from the directory this
    file runs from, compiled from source, once per process. Identical in ifs-pretool.py, spec-approval-gate.py
    and review-isolation.py, so in-process the three share one module object."""
    path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "ifs_paths.py")
    mod = sys.modules.get("ifs_gate_paths")
    if mod is not None and getattr(mod, "__file__", None) == path:
        return mod
    try:
        import _frozen_importlib as bootstrap
        import _frozen_importlib_external as external
    except ImportError:
        import importlib._bootstrap as bootstrap
        import importlib._bootstrap_external as external

    class SourceOnly(external.SourceFileLoader):
        def get_code(self, fullname):
            return self.source_to_code(self.get_data(self.path), self.path)

    spec = bootstrap.spec_from_loader("ifs_gate_paths", SourceOnly("ifs_gate_paths", path))
    mod = bootstrap.module_from_spec(spec)
    spec.loader.exec_module(mod)
    sys.modules["ifs_gate_paths"] = mod
    return mod


def platform(concern):
    """A public module of the plugin's core/platform package (ifs_paths.platform: loaded from this plugin's tree,
    compiled from source). Locking, private files and directories, host facts and command resolution go through it;
    an error it raises is an OSError subclass, which the guards' failure policy turns into a denial."""
    return load_paths().platform(concern)


WINDOWS = sys.platform == "win32"
# A path separator inside a regular expression built from paths: "/" on POSIX, "\\" on Windows.
SEP = re.escape(os.sep)
NOT_SEP = "[^%s]" % SEP
# Bash runs under Git for Windows there: its MSYS runtime rewrites the arguments of native programs (winpaths.py).
MSYS_MODEL = WINDOWS
# The suffixes a Windows program name may carry (terraform.exe, cdk.cmd): a command rule names the program without
# one, and matches it in any letter case when it has one (program_name).
WINDOWS_SUFFIXES = (".exe", ".cmd", ".bat", ".com")
# Windows command interpreters a Bash command may start, whose commands this analysis does not read.
WINDOWS_SHELLS = {"cmd", "powershell", "pwsh"}
# Copies of this hook registered by several skills receive one reply within milliseconds of each other;
# the same text arriving later is a new reply (re-approving an amended plan).
DUPLICATE_WINDOW_S = 10
# The plugin root is two levels above this file (<plugin-root>/core/gate/); every skill of the plugin
# keeps its gate_rules.json under <plugin-root>/skills/<skill>/, and all of them share the protection.
PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HOOK_FILE)))
SKILLS_ROOT = os.path.join(PLUGIN_ROOT, "skills")
# Git work trees that are never project repositories: the Claude configuration directory (often a git
# repository itself, and where memory and settings live). SPEC_GATE_VAULT adds the self-test's throwaway
# root, which plays the part of a non-project working directory.
EXEMPT_ROOTS = {os.path.realpath(os.path.expanduser(p)) for p in
                (os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude", os.environ.get("SPEC_GATE_VAULT"))
                if p}
# Session state lives outside every project, so the gate never dirties a work tree: in the plugin's
# data directory, which Claude Code exports to hook commands as CLAUDE_PLUGIN_DATA and keeps across plugin
# updates; outside Claude Code, in the XDG state directory. No other variable moves it (a repository's settings
# env block can set neither: core/gate/ifs_paths.py). ifs_paths.py computes it, for this file and for the
# PreToolUse dispatcher alike. In plugin mode, starting a gated skill also writes an activation record
# (ifs_paths.gate_marker_file, from HOME alone) naming this state file: when the record exists and the state
# it names is missing, unreadable or elsewhere, the session's guards deny (state_txn raises StateLost).
# Setup's state (core/deps/depslib.py data_dir, default location; ifs_paths.setup_state_dir): the saved dry runs the
# setup ask hook reads when it describes a plan in the permission prompt, the journal and the record of what setup
# installed. Setup writes it from its own Python process, never through a tool call the gate sees.
#
# These locations are computed when the file loads, and on Windows they come from the LocalAppData known folder
# (core/platform/locations.py), which a broken profile can leave unresolvable: the platform layer then refuses with
# a readable error. That refusal must not escape as a traceback (every event would fail with one, the
# UserPromptSubmit and PostToolUse hooks included), so it is kept in LOCATIONS_ERROR and raised inside run_event
# (require_locations), where the failure policy turns it into a denial or a readable error like any other.
LOCATIONS_ERROR = None


class LocationsUnavailable(OSError):
    """The plugin's state locations cannot be computed on this host (the reason is the platform layer's)."""


def require_locations():
    """Raise LocationsUnavailable when the state locations could not be computed at load time."""
    if LOCATIONS_ERROR is not None:
        raise LocationsUnavailable(f"the plugin's state directory cannot be located on this host ({LOCATIONS_ERROR})")


try:
    STATE_DIR = load_paths().gate_state_dir()
    SETUP_STATE_DIR = os.path.realpath(load_paths().setup_state_dir())
except Exception as _exc:  # noqa: BLE001 - raised again inside the handler (require_locations)
    LOCATIONS_ERROR = f"{type(_exc).__name__}: {_exc}"
    STATE_DIR = SETUP_STATE_DIR = "(unknown: " + LOCATIONS_ERROR + ")"
# Never writable while the gate is registered: its state, its code (the whole directory it runs from, where a
# file could shadow a module it imports, ifs_paths.py included), the plugin's hook registrations, the skills'
# rule files and setup's state (G6); the other hooks' state (ifs_paths.state_write_roots: the isolation hook's
# reviewer registrations, the activation records, the review snapshots and the timing log), so a tool call cannot
# remove a reviewer's registration or rewrite a snapshot's records and their hashes; the dependency audit's
# advisory cache and build output (ifs_paths.dependency_audit_dirs), which only the audit's own commands write, so a
# tool call cannot plant an advisory dataset that reads a vulnerable project as clean; and the IaC scan's raw scanner
# output (ifs_paths.iac_scan_dirs, ~/.local/state/implement-from-spec/iac-scan), which only core/scripts/iac-scan.py
# writes, so a tool call cannot plant a Checkov or cfn-guard report that reads a failing template as clean.
GATE_DIR = os.path.dirname(HOOK_FILE)
try:
    STATE_WRITE_ROOTS = load_paths().state_write_roots()
    STATE_NAME_ROOTS = load_paths().state_name_roots()
except Exception as _exc:  # noqa: BLE001 - as for STATE_DIR above
    LOCATIONS_ERROR = LOCATIONS_ERROR or f"{type(_exc).__name__}: {_exc}"
    STATE_WRITE_ROOTS = STATE_NAME_ROOTS = []
PLUGIN_HOOKS_DIR = os.path.join(PLUGIN_ROOT, "hooks")
PROTECTED_RE = re.compile(r"^(%s|%s|%s|%s)(%s|$)|^%s%s%s+%sgate_rules\.json$"
                          % (re.escape(STATE_DIR), re.escape(GATE_DIR), re.escape(PLUGIN_HOOKS_DIR),
                             re.escape(SETUP_STATE_DIR), SEP, re.escape(SKILLS_ROOT), SEP, NOT_SEP, SEP))
# The plugin's installed tree is never writable either (TM-40): a gated session that rewrote the setup ask hook
# (core/deps/), the external-review script and its bedrock-gpt wrapper (core/scripts/), an agent or the
# manifest would change what the next hook call or review runs. A plugin root is a directory holding
# .claude-plugin/plugin.json and is protected as a whole; without the manifest, only its component directories.
PLUGIN_MANIFEST = os.path.join(".claude-plugin", "plugin.json")
PLUGIN_DIRS = ("core", "hooks", "bin", "skills", "agents", ".claude-plugin")
HOOK_BASENAME = os.path.basename(HOOK_FILE)
# The PreToolUse dispatcher runs this file's activate, guard-edit and guard-bash events in-process, so running it
# counts as running the gate.
DISPATCHER_FILE = os.path.join(os.path.dirname(HOOK_FILE), "ifs-pretool.py")
DISPATCHER_BASENAME = os.path.basename(DISPATCHER_FILE)
# Setting a variable that locates the gate's state (so a copy of the script would write the real state).
STATE_ENV_RE = re.compile(r"(?<![\w$])(CLAUDE_PLUGIN_DATA|SPEC_GATE_STATE_DIR)['\"\]]*\s*=")
# The user's Claude configuration: its settings files and hooks can switch every hook off (Claude Code's file
# watcher picks up direct edits to hooks in settings files), so in a gated session they are guarded like a
# project's own: denied until a plan is approved, asked after it.
CONFIG_DIR = os.path.realpath(os.path.expanduser(os.environ.get("CLAUDE_CONFIG_DIR") or "~/.claude"))
USER_GUARD_RE = re.compile(r"^%s(%ssettings(\.local)?\.json|%shooks(%s.*)?)?$" % (re.escape(CONFIG_DIR), SEP, SEP, SEP))
DEFAULT_WRITABLE = ["ai-planning/", ".claude/"]
DEFAULT_WORDS = ["approve", "approved"]
# Project files that could switch the gate off (disableAllHooks, a disabled plugin, a hook that answers
# for this one): denied until approval even though .claude/ is writable, and asked after it.
GUARD_FILES_RE = re.compile(r"^\.claude(/settings(\.local)?\.json|/hooks(/.*)?)?$")
# Set by main() in plugin mode: only registered repositories are project repositories, and a session
# that has not started a gated skill is not gated at all.
PLUGIN_MODE = {"on": False, "skills": set(), "name": "", "skills_dir": ""}

SEPARATORS = {";", "&&", "||", "|", "|&", "&", ";;"}
REDIRECTS_OUT = {">", ">>", ">|", "&>", "&>>"}
REDIRECTS_IN = {"<", "<<", "<<<", "<>"}
# Wrappers that run the next word as the real program.
WRAPPERS = {"sudo", "env", "time", "nohup", "exec", "nice", "command", "builtin", "xargs"}
# Runners whose first non-option word is the real program (npx prettier --write ...).
RUNNERS = {"npx", "uvx", "pnpx", "bunx"}
# Programs whose every non-option argument is written (mv: the source is removed from where it was).
WRITE_ALL_ARGS = {"rm", "rmdir", "touch", "mkdir", "tee", "truncate", "shred", "unlink", "mv"}
# Programs whose first non-option argument is a mode or owner and the rest are written.
WRITE_AFTER_FIRST_ARG = {"chmod", "chown", "chgrp"}
# Programs whose last non-option argument is the destination.
WRITE_LAST_ARG = {"cp", "ln", "install", "rsync"}
IN_PLACE_EDITORS = {"sed", "gsed", "perl", "ruby"}
# The git subcommands that write the work tree, and those that write a path they are given, are ps_tables.json
# native.git work_tree_writers and path_writers (git_targets), the table the PowerShell allowlist reads too.
AWKS = {"awk", "gawk", "mawk", "nawk"}
AWK_OPTS_WITH_VALUE = {"-F", "-v", "-f", "-i", "-l", "-E", "--field-separator", "--assign", "--file",
                       "--include", "--load", "--exec"}
# awk program text that writes: print/printf redirected to a file or a command, or system().
AWK_WRITE_RE = re.compile(r"\bprintf?\b[^;}]*[>|]|\bsystem\s*\(")
FIND_EXEC = {"-exec", "-execdir", "-ok", "-okdir"}
# Maven and Gradle goals that rewrite the source tree (formatters, OpenRewrite, version bumps, release
# preparation). The build output routine lifecycle phases write (target/, build/, .gradle/) is declared by the
# skills' `write` command rules (gate_rules.json), like every other side-effect write.
MAVEN = {"mvn", "mvnw", "mvnd"}
GRADLE = {"gradle", "gradlew"}
MAVEN_WRITE_GOALS = {"spotless": re.compile(r"apply$"), "fmt": re.compile(r"format$"),
                     "rewrite": re.compile(r"run$"), "versions": re.compile(r"(?!display-|help$)[\w-]+$"),
                     "release": re.compile(r"(prepare|perform)$")}
GRADLE_WRITE_TASK_RE = re.compile(r"^(spotless\w*Apply|rewriteRun|ktlintFormat)$")
MAVEN_OPTS_WITH_VALUE = {"-f", "--file", "-pl", "--projects", "-P", "--activate-profiles", "-s", "--settings",
                         "-gs", "--global-settings", "-T", "--threads", "-rf", "--resume-from", "-l", "--log-file",
                         "-t", "--toolchains", "-D", "--define", "-b", "--builder"}
GRADLE_OPTS_WITH_VALUE = {"-x", "--exclude-task", "-p", "--project-dir", "-D", "-P", "-I", "--init-script",
                          "-c", "--settings-file", "-b", "--build-file", "-g", "--gradle-user-home",
                          "--console", "--warning-mode", "--max-workers"}
NODE_PKG = {"npm", "pnpm", "yarn", "bun"}
NODE_PKG_WRITERS = {"add", "ci", "i", "install", "link", "remove", "rm", "uninstall", "up", "update"}
UV_WRITERS = {"add", "remove", "lock", "sync", "init", "version"}
# The option tables below follow uv 0.13 (docs.astral.sh/uv/reference/cli and the hidden options of uv's command-line
# definition, crates/uv-cli, read 2026-12-07). An option missing from them is not guessed at: a uv command that holds
# one is opaque (uv_unknown_option), since whether it takes a value decides which word is the command uv run runs,
# the path uv venv or uv init writes, and whether the options after it (--no-sync, --frozen) are uv's.
# uv's global options, accepted before its subcommand and after it: those that take no value, and those that do.
UV_GLOBAL_FLAGS = {
    "--allow-python-downloads", "--help", "-h", "--isolated", "--managed-python", "--native-tls", "--no-cache",
    "--no-cache-dir", "-n", "--no-color", "--no-config", "--no-installer-metadata", "--no-managed-python",
    "--no-native-tls", "--no-offline", "--no-preview", "--no-progress", "--no-python-downloads", "--no-system-certs",
    "--offline", "--preview", "--quiet", "-q", "--show-settings", "--system-certs", "--verbose", "-v"}
# uv's options before its subcommand that take a value (uv --project DIR sync), so the value is not read as one.
# --python and -p belong to the subcommands, and are kept here so their value is never read as the subcommand.
UV_OPTS_WITH_VALUE = {"--directory", "--project", "--cache-dir", "--config-file", "--python", "-p", "--color",
                      "--allow-insecure-host", "--trusted-host", "--python-preference", "--python-fetch",
                      "--preview-feature", "--preview-features"}
# uv's own options before its subcommand that are not global (uv --version), and those of uvx itself.
UV_TOP_FLAGS = UV_GLOBAL_FLAGS | {"--version", "-V"}
# The index options uv venv, uv pip and the project commands share, and the resolver, installer and build options
# every project command (uv run, sync, lock, add, remove, version) shares: those that take no value, and those that do.
UV_INDEX_OPTS_WITH_VALUE = {
    "--default-index", "--exclude-newer", "--exclude-newer-package", "--extra-index-url", "-f", "--find-links",
    "-i", "--index", "--index-strategy", "--index-url", "--keyring-provider"}
UV_RESOLVER_FLAGS = {
    "--binary", "--build", "--build-isolation", "--frozen", "--locked", "--no-binary", "--no-build",
    "--no-build-isolation", "--no-frozen", "--no-index", "--no-locked", "--no-refresh", "--no-require-build-hashes",
    "--no-sources", "--no-upgrade", "--pre", "--refresh", "--require-build-hashes", "-U", "--upgrade"}
UV_RESOLVER_OPTS_WITH_VALUE = UV_INDEX_OPTS_WITH_VALUE | {
    "-C", "--config-setting", "--config-settings", "--config-settings-package", "--fork-strategy", "--link-mode",
    "--no-binary-package", "--no-build-isolation-package", "--no-build-package", "--no-sources-package", "-P",
    "--prerelease", "--prerelease-package", "--refresh-package", "--resolution", "--upgrade-group",
    "--upgrade-package"}
# The installer options uv run, sync, add, remove and version share (they install into the project environment).
UV_INSTALL_FLAGS = {"--active", "--compile", "--compile-bytecode", "--force-reinstall", "--no-active", "--no-compile",
                    "--no-compile-bytecode", "--no-reinstall", "--reinstall"}
# The options of uv run, and of uv tool run and uvx, that take a value, so neither the value is read as the command uv
# runs nor an option of that command as one of uv's, and those that take none.
UV_RUN_OPTS_WITH_VALUE = UV_OPTS_WITH_VALUE | UV_RESOLVER_OPTS_WITH_VALUE | {
    "--env-file", "--extra", "--group", "--max-recursion-depth", "--no-editable-package", "--no-extra", "--no-group",
    "--only-group", "--package", "--python-platform", "--reinstall-package", "-w", "--with", "--with-editable",
    "--with-requirements"}
UV_RUN_FLAGS = UV_GLOBAL_FLAGS | UV_RESOLVER_FLAGS | UV_INSTALL_FLAGS | {
    "--all-extras", "--all-groups", "--all-packages", "--dev", "--editable", "--exact", "--gui-script", "--inexact",
    "-m", "--module", "--no-all-extras", "--no-default-groups", "--no-dev", "--no-editable", "--no-env-file",
    "--no-exact", "--no-project", "--no-sync", "--no_workspace", "--only-dev", "-s", "--script", "--show-resolution"}
UV_TOOL_RUN_OPTS_WITH_VALUE = UV_OPTS_WITH_VALUE | {
    "--from", "--with", "-w", "--with-editable", "--with-requirements", "--constraints", "--constraint", "-c",
    "--overrides", "--override", "--build-constraints", "--build-constraint", "-b", "--env-file", "--python-platform",
    "--torch-backend", "--index", "--default-index", "--index-url", "-i", "--extra-index-url", "--find-links", "-f",
    "--index-strategy", "--keyring-provider", "--config-setting", "--config-settings", "-C",
    "--config-settings-package", "--no-build-isolation-package", "--no-build-package", "--no-binary-package",
    "--no-sources-package", "--exclude-newer", "--exclude-newer-package", "--link-mode", "--prerelease",
    "--prerelease-package", "--resolution", "--fork-strategy", "--refresh-package", "--reinstall-package",
    "--upgrade-group", "--upgrade-package", "-P", "--generate-shell-completion"}
UV_TOOL_RUN_FLAGS = UV_GLOBAL_FLAGS | {
    "--isolated", "--lfs", "--no-env-file", "--no-index", "--upgrade", "-U", "--no-upgrade", "--reinstall",
    "--force-reinstall", "--no-reinstall", "--refresh", "--no-refresh", "--compile-bytecode", "--compile",
    "--no-compile-bytecode", "--no-compile", "--build-isolation", "--no-build-isolation", "--build", "--no-build",
    "--binary", "--no-binary", "--no-sources", "--require-build-hashes", "--no-require-build-hashes", "--pre",
    "--show-resolution"}
# The options of uv venv that take a value, so the value is not read as the environment's path, and those that take
# none.
UV_VENV_OPTS_WITH_VALUE = UV_OPTS_WITH_VALUE | UV_INDEX_OPTS_WITH_VALUE | {
    "--link-mode", "--prompt", "--refresh-package"}
UV_VENV_FLAGS = UV_GLOBAL_FLAGS | {
    "--allow-existing", "-c", "--clear", "--force", "--no-clear", "--no-index", "--no-pip", "--no-project",
    "--no-refresh", "--no-relocatable", "--no-seed", "--no-setuptools", "--no-system", "--no-wheel", "--no-workspace",
    "--refresh", "--relocatable", "--seed", "--system", "--system-site-packages"}
# The options of the other uv subcommands whose writes uv_targets reads, as (those that take no value, those that do):
# uv's options and operands mix there (uv venv PATH --seed), so every word up to `--` is read (uv_options).
UV_SUBCOMMAND_OPTIONS = {
    "venv": (UV_VENV_FLAGS, UV_VENV_OPTS_WITH_VALUE),
    "sync": (UV_GLOBAL_FLAGS | UV_RESOLVER_FLAGS | UV_INSTALL_FLAGS | {
        "--all-extras", "--all-groups", "--all-packages", "--check", "--dev", "--dry-run", "--editable", "--exact",
        "--inexact", "--no-all-extras", "--no-check", "--no-default-groups", "--no-dev", "--no-editable", "--no-exact",
        "--no-install-local", "--no-install-project", "--no-install-workspace", "--only-dev", "--only-install-local",
        "--only-install-project", "--only-install-workspace"},
        UV_OPTS_WITH_VALUE | UV_RESOLVER_OPTS_WITH_VALUE | {
        "--extra", "--group", "--no-editable-package", "--no-extra", "--no-group", "--no-install-package",
        "--only-group", "--only-install-package", "--output-format", "--package", "--python-platform",
        "--reinstall-package", "--script"}),
    "lock": (UV_GLOBAL_FLAGS | UV_RESOLVER_FLAGS | {"--check", "--check-exists", "--dry-run"},
             UV_OPTS_WITH_VALUE | UV_RESOLVER_OPTS_WITH_VALUE | {"--script"}),
    "add": (UV_GLOBAL_FLAGS | UV_RESOLVER_FLAGS | UV_INSTALL_FLAGS | {
        "--dev", "--editable", "--lfs", "--no-editable", "--no-install-local", "--no-install-project",
        "--no-install-workspace", "--no-sync", "--no-workspace", "--only-install-local", "--only-install-project",
        "--only-install-workspace", "--raw", "--raw-sources", "--workspace"},
        UV_OPTS_WITH_VALUE | UV_RESOLVER_OPTS_WITH_VALUE | {
        "--bounds", "--branch", "-c", "--constraint", "--constraints", "--extra", "--group", "-m", "--marker",
        "--no-editable-package", "--no-install-package", "--only-install-package", "--optional", "--package", "-r",
        "--reinstall-package", "--requirement", "--requirements", "--rev", "--script", "--tag"}),
    "remove": (UV_GLOBAL_FLAGS | UV_RESOLVER_FLAGS | UV_INSTALL_FLAGS | {"--dev", "--no-sync"},
               UV_OPTS_WITH_VALUE | UV_RESOLVER_OPTS_WITH_VALUE | {"--group", "--optional", "--package",
                                                                   "--reinstall-package", "--script"}),
    "version": (UV_GLOBAL_FLAGS | UV_RESOLVER_FLAGS | UV_INSTALL_FLAGS | {"--dry-run", "--no-sync", "--short"},
                UV_OPTS_WITH_VALUE | UV_RESOLVER_OPTS_WITH_VALUE | {"--bump", "--output-format", "--package",
                                                                    "--reinstall-package"}),
    "init": (UV_GLOBAL_FLAGS | {
        "--app", "--application", "--backend", "--bare", "--lib", "--library", "--no-description", "--no-package",
        "--no-pin-python", "--no-project", "--no-readme", "--no-workspace", "--package", "--pin-python", "--script",
        "--virtual"},
        UV_OPTS_WITH_VALUE | {"--author-from", "--build-backend", "--description", "--name", "--vcs"}),
    "build": (UV_GLOBAL_FLAGS | UV_RESOLVER_FLAGS | {
        "--all", "--all-packages", "--clear", "--force-pep517", "--no-build-logs", "--no-create-gitignore",
        "--no-verify-hashes", "--require-hashes", "--sdist", "--wheel"},
        UV_OPTS_WITH_VALUE | UV_RESOLVER_OPTS_WITH_VALUE | {
        "-b", "--build-constraint", "--build-constraints", "-o", "--out-dir", "--package"}),
    # uv export's own options; -o names the file it writes, and --frozen and --locked keep uv.lock as it is.
    "export": (UV_GLOBAL_FLAGS | UV_RESOLVER_FLAGS | {
        "--all-extras", "--all-groups", "--all-packages", "--no-annotate", "--no-default-groups", "--no-dev",
        "--no-editable", "--no-emit-local", "--no-emit-project", "--no-emit-workspace", "--no-hashes", "--no-header",
        "--only-dev"},
        UV_OPTS_WITH_VALUE | UV_RESOLVER_OPTS_WITH_VALUE | {
        "--extra", "--format", "--group", "--no-emit-package", "--no-extra", "--no-group", "-o", "--only-group",
        "--output-file", "--package", "--prune", "--script"}),
    # uv format's --version names the Ruff version it runs; the words after `--` are Ruff's.
    "format": (UV_GLOBAL_FLAGS | {"--check", "--diff", "--no-project"},
               UV_OPTS_WITH_VALUE | {"--exclude-newer", "--version"}),
    # uv tree and uv help write nothing the gate counts; their tables exist so that an option they do not have is
    # opaque, as for every other subcommand.
    "tree": (UV_GLOBAL_FLAGS | UV_RESOLVER_FLAGS | {
        "--all-groups", "--frozen", "--invert", "--locked", "--no-dedupe", "--no-default-groups", "--no-dev",
        "--only-dev", "--outdated", "--show-sizes", "--universal"},
        UV_OPTS_WITH_VALUE | UV_RESOLVER_OPTS_WITH_VALUE | {
        "-d", "--depth", "--group", "--no-group", "--only-group", "--package", "--prune", "--python-platform",
        "--python-version", "--script"}),
    "help": (UV_GLOBAL_FLAGS | {"--no-pager"}, UV_OPTS_WITH_VALUE),
}
# The subcommands of uv cache and uv python, with their options as for UV_SUBCOMMAND_OPTIONS. uv cache clean and prune
# remove from the cache directory (uv_cache_dir); uv python install, upgrade and uninstall write the directory Python
# installations live in (--install-dir, UV_PYTHON_INSTALL_DIR) and install, upgrade the one their executables are
# linked into (UV_PYTHON_BIN_DIR); uv python pin writes .python-version (uv_group_targets). Read from uv's own --help
# of each subcommand and docs.astral.sh/uv/reference/cli, read 2026-12-08.
UV_PYTHON_DOWNLOAD_OPTS = {"--mirror", "--pypy-mirror", "--python-downloads-json-url"}
UV_GROUP_OPTIONS = {
    "cache": {
        "clean": (UV_GLOBAL_FLAGS | {"--force"}, UV_OPTS_WITH_VALUE),
        "prune": (UV_GLOBAL_FLAGS | {"--ci", "--force"}, UV_OPTS_WITH_VALUE),
        "dir": (UV_GLOBAL_FLAGS, UV_OPTS_WITH_VALUE),
        "size": (UV_GLOBAL_FLAGS | {"-H", "--human"}, UV_OPTS_WITH_VALUE),
    },
    "python": {
        "install": (UV_GLOBAL_FLAGS | {"--bin", "--compile-bytecode", "--default", "-f", "--force", "--no-bin",
                                       "--no-registry", "-r", "--registry", "--reinstall", "-U", "--upgrade"},
                    UV_OPTS_WITH_VALUE | UV_PYTHON_DOWNLOAD_OPTS | {"-i", "--install-dir"}),
        "upgrade": (UV_GLOBAL_FLAGS | {"--compile-bytecode", "-r", "--reinstall"},
                    UV_OPTS_WITH_VALUE | UV_PYTHON_DOWNLOAD_OPTS | {"-i", "--install-dir"}),
        "uninstall": (UV_GLOBAL_FLAGS | {"--all"}, UV_OPTS_WITH_VALUE | {"-i", "--install-dir"}),
        "list": (UV_GLOBAL_FLAGS | {"--all-arches", "--all-platforms", "--all-versions", "--only-downloads",
                                    "--only-installed", "--show-urls"},
                 UV_OPTS_WITH_VALUE | {"--output-format", "--python-downloads-json-url"}),
        "find": (UV_GLOBAL_FLAGS | {"--no-project", "--resolve-links", "--show-version", "--system"},
                 UV_OPTS_WITH_VALUE | {"--python-downloads-json-url", "--script"}),
        "pin": (UV_GLOBAL_FLAGS | {"--global", "--no-project", "--resolved", "--rm"}, UV_OPTS_WITH_VALUE),
        "dir": (UV_GLOBAL_FLAGS | {"--bin"}, UV_OPTS_WITH_VALUE),
        "update-shell": (UV_GLOBAL_FLAGS, UV_OPTS_WITH_VALUE),
    },
}
# The uv commands that write a file or directory their options name or uv picks (uv_output_targets): uv export and
# uv pip compile write -o/--output-file (else standard output), and uv export also the project's uv.lock unless
# --frozen or --locked is given, uv build its -o/--out-dir (else dist/ in the source
# directory, or beside a source distribution it is given), uv format the project's Python files (not under --check or
# --diff), uv pip install, sync and uninstall the --target or --prefix directory (not under --dry-run). Read from
# docs.astral.sh/uv/reference/cli, read 2026-12-08.
UV_OUTPUT_WRITERS = {"export", "build", "format"}
UV_PIP_OUTPUT_FILE = {"compile"}
UV_PIP_INSTALL_DIRS = {"install", "sync", "uninstall"}
# The other names uv accepts for a subcommand (uv v and uv virtualenv are uv venv, uv pip ls is uv pip list).
UV_SUBCOMMAND_ALIASES = {"v": "venv", "virtualenv": "venv"}
UV_PIP_ALIASES = {"ls": "list"}
# uv pip's options: --cert, global to its subcommands and accepted before them, and each subcommand's own.
UV_PIP_OPTS_WITH_VALUE = UV_OPTS_WITH_VALUE | {"--cert"}
UV_PIP_SYSTEM_FLAGS = UV_GLOBAL_FLAGS | {"--no-system", "--system"}  # every uv pip subcommand selects its environment
UV_PIP_OPTIONS = {
    "compile": (UV_PIP_SYSTEM_FLAGS | {
        "--all-extras", "--allow-unsafe", "--annotate", "--build", "--build-isolation", "--deps",
        "--emit-build-options", "--emit-find-links", "--emit-index-annotation", "--emit-index-url",
        "--emit-marker-expression", "--emit-options", "--emit-trusted-host", "--generate-hashes", "--header",
        "--no-all-extras", "--no-allow-unsafe", "--no-annotate", "--no-build", "--no-build-isolation", "--no-deps",
        "--no-emit-build-options", "--no-emit-find-links", "--no-emit-index-annotation", "--no-emit-index-url",
        "--no-emit-marker-expression", "--no-emit-options", "--no-emit-trusted-host", "--no-generate-hashes",
        "--no-header", "--no-index", "--no-refresh", "--no-require-build-hashes", "--no-reuse-hashes", "--no-sources",
        "--no-strip-extras", "--no-strip-markers", "--no-universal", "--no-upgrade", "--pre", "--refresh",
        "--require-build-hashes", "--reuse-hashes", "--strip-extras", "--strip-markers", "-U", "--universal",
        "--upgrade"},
        UV_PIP_OPTS_WITH_VALUE | UV_INDEX_OPTS_WITH_VALUE | {
        "--annotation-style", "-b", "--build-constraint", "--build-constraints", "-C", "-c", "--client-cert",
        "--config", "--config-setting", "--config-settings", "--config-settings-package", "--constraint",
        "--constraints", "--custom-compile-command", "--exclude", "--excludes", "--extra", "--fork-strategy",
        "--format", "--group", "--link-mode", "--max-rounds", "--no-binary", "--no-build-isolation-package",
        "--no-emit-package", "--no-sources-package", "-o", "--only-binary", "--output-file", "--override",
        "--overrides", "-P", "--pip-args", "--prerelease", "--prerelease-package", "--python-platform",
        "--python-version", "--refresh-package", "--resolution", "--resolver", "--torch-backend", "--unsafe-package",
        "--upgrade-group", "--upgrade-package"}),
    "sync": (UV_PIP_SYSTEM_FLAGS | {
        "-a", "--all-extras", "--allow-empty-requirements", "--ask", "--break-system-packages", "--build",
        "--build-isolation", "--check", "--compile", "--compile-bytecode", "--dry-run", "--force-reinstall",
        "--no-all-extras", "--no-allow-empty-requirements", "--no-break-system-packages", "--no-build",
        "--no-build-isolation", "--no-compile", "--no-compile-bytecode", "--no-index", "--no-refresh",
        "--no-reinstall", "--no-require-build-hashes", "--no-require-hashes", "--no-sources", "--no-strict",
        "--no-verify-hashes", "--refresh", "--reinstall", "--require-build-hashes", "--require-hashes", "--strict",
        "--user", "--verify-hashes"},
        UV_PIP_OPTS_WITH_VALUE | UV_INDEX_OPTS_WITH_VALUE | {
        "-b", "--build-constraint", "--build-constraints", "-C", "-c", "--client-cert", "--config",
        "--config-setting", "--config-settings", "--config-settings-package", "--constraint", "--constraints",
        "--extra", "--group", "--link-mode", "--no-binary", "--no-sources-package", "--only-binary",
        "--output-format", "--pip-args", "--prefix", "--python-executable", "--python-platform", "--python-version",
        "--refresh-package", "--reinstall-package", "-t", "--target", "--torch-backend"}),
    "install": (UV_PIP_SYSTEM_FLAGS | {
        "--all-extras", "--break-system-packages", "--build", "--build-isolation", "--check", "--compile",
        "--compile-bytecode", "--deps", "--disable-pip-version-check", "--dry-run", "--exact", "--force-reinstall",
        "--inexact", "--no-all-extras", "--no-break-system-packages", "--no-build", "--no-build-isolation",
        "--no-compile", "--no-compile-bytecode", "--no-deps", "--no-editable", "--no-exact", "--no-index",
        "--no-refresh", "--no-reinstall", "--no-require-build-hashes", "--no-require-hashes", "--no-sources",
        "--no-strict", "--no-upgrade", "--no-verify-hashes", "--pre", "--refresh", "--reinstall",
        "--require-build-hashes", "--require-hashes", "--strict", "-U", "--upgrade", "--user", "--verify-hashes"},
        UV_PIP_OPTS_WITH_VALUE | UV_INDEX_OPTS_WITH_VALUE | {
        "-b", "--build-constraint", "--build-constraints", "-C", "-c", "--config-setting", "--config-settings",
        "--config-settings-package", "--constraint", "--constraints", "-e", "--editable", "--exclude", "--excludes",
        "--extra", "--fork-strategy", "--group", "--link-mode", "--no-binary", "--no-build-isolation-package",
        "--no-editable-package", "--no-sources-package", "--only-binary", "--output-format", "--override",
        "--overrides", "-P", "--prefix", "--prerelease", "--prerelease-package", "--python-platform",
        "--python-version", "-r", "--refresh-package", "--reinstall-package", "--requirement", "--requirements",
        "--resolution", "-t", "--target", "--torch-backend", "--upgrade-group", "--upgrade-package"}),
    "uninstall": (UV_PIP_SYSTEM_FLAGS | {"--break-system-packages", "--disable-pip-version-check", "--dry-run",
                                         "--no-break-system-packages", "-y", "--yes"},
                  UV_PIP_OPTS_WITH_VALUE | {"--keyring-provider", "--prefix", "-r", "--requirement",
                                            "--requirements", "-t", "--target"}),
    "freeze": (UV_PIP_SYSTEM_FLAGS | {"--disable-pip-version-check", "--exclude-editable", "--no-strict", "--strict"},
               UV_PIP_OPTS_WITH_VALUE | {"--exclude", "--paths", "--prefix", "-t", "--target"}),
    "list": (UV_PIP_SYSTEM_FLAGS | {"--disable-pip-version-check", "-e", "--editable", "--exclude-editable",
                                    "--no-index", "--no-outdated", "--no-strict", "--outdated", "--strict"},
             UV_PIP_OPTS_WITH_VALUE | UV_INDEX_OPTS_WITH_VALUE | {"--exclude", "--format", "--prefix", "-t",
                                                                  "--target"}),
    "show": (UV_PIP_SYSTEM_FLAGS | {"--disable-pip-version-check", "-f", "--files", "--no-strict", "--strict"},
             UV_PIP_OPTS_WITH_VALUE | {"--prefix", "-t", "--target"}),
    "tree": (UV_PIP_SYSTEM_FLAGS | {"--disable-pip-version-check", "--invert", "--no-dedupe", "--no-index",
                                    "--no-strict", "--outdated", "--reverse", "--show-sizes",
                                    "--show-version-specifiers", "--strict"},
             UV_PIP_OPTS_WITH_VALUE | UV_INDEX_OPTS_WITH_VALUE | {"-d", "--depth", "--package", "--prune"}),
    "check": (UV_PIP_SYSTEM_FLAGS, UV_PIP_OPTS_WITH_VALUE | {"--python-platform", "--python-version"}),
    "debug": (UV_GLOBAL_FLAGS, UV_PIP_OPTS_WITH_VALUE | {"--abi", "--implementation", "--platform",
                                                         "--python-version"}),
}
# Words uv run reads as a Python script that is not a file the command names: `-` and the paths of standard input, and
# a URL, which uv downloads before it runs it (docs.astral.sh/uv/reference/cli, uv run).
UV_STDIN_SCRIPT_RE = re.compile(r"-|/dev/stdin|/dev/fd/\d+|/proc/self/fd/\d+")
# The paths of standard input as an option's value (php -f /dev/stdin); a lone `-` there is often a value of its own
# (python3 -W -), so it is not one of them.
STDIN_PATH_RE = re.compile(r"/dev/stdin|/dev/fd/\d+|/proc/self/fd/\d+")
UV_URL_SCRIPT_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://.*")
# The other spellings of a uv option that switches something off, and the option that switches it back on: the last
# of them on the command line decides (uv_flag).
UV_FLAG_ALIASES = {"--no-project": ("--no-project", "--no_workspace")}
UV_FLAG_NEGATIONS = {"--frozen": "--no-frozen", "--locked": "--no-locked"}
# Values uv reads as true in a boolean variable (UV_NO_SYNC=1). Any other value counts as unset, so the write the
# variable would switch off is still counted.
UV_TRUE = {"1", "true", "yes", "on", "t", "y"}
SHELLS = {"bash", "sh", "zsh"}
RESERVED_WORDS = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "}"}
INTERPRETERS = {"python", "python3", "pypy", "pypy3", "node", "nodejs", "bun", "deno", "ruby", "perl", "php"}
# How each kind of interpreter (interpreter_kind) takes code on its command line: the one-letter option holding the
# code, attached or as the next word (combinable with other one-letter options where the interpreter allows that:
# python -Bc, perl -ne), and the long options. deno takes the code as the operands of its eval subcommand.
INLINE_CODE_OPTIONS = {
    "python": (re.compile(r"^-[A-Za-z]*?c(.*)$", re.S), ()),
    "node": (re.compile(r"^-[ep](.*)$", re.S), ("--eval", "--print")),
    "bun": (re.compile(r"^-[ep](.*)$", re.S), ("--eval", "--print")),
    "ruby": (re.compile(r"^-[A-Za-z]*?e(.*)$", re.S), ()),
    "perl": (re.compile(r"^-[A-Za-z]*?[eE](.*)$", re.S), ()),
    "php": (re.compile(r"^-[rBRE](.*)$", re.S), ("--run", "--process-begin", "--process-code", "--process-end")),
}
# Inline interpreter code that writes files. Such code is checked for its path literals and its cwd. An open() mode is
# an argument after the first (open(p, 'w')), never the file name (open('a') reads a file named a).
INLINE_WRITE_RE = re.compile(r"open\s*\([^)]*,\s*(?:mode\s*=\s*)?['\"](?:[rwax]\+|[wax])[tb]?['\"]|write_text|"
                             r"write_bytes|shutil\.|"
                             r"os\.(open|write|ftruncate|remove|rename|replace|unlink|makedirs|mkdir|rmdir|symlink|"
                             r"link|chmod|truncate|"
                             r"system|popen|exec\w*|spawn\w*)|subprocess|\bpty\.|\.(touch|unlink|rename|mkdir|rmdir|"
                             r"symlink_to|hardlink_to|chmod)\(|writeFileSync|appendFileSync|\.writeFile\(|rmSync|"
                             r"unlinkSync|child_process|execSync|execFileSync|spawnSync|fs\.\w*(rename|copyFile|mkdir|"
                             r"createWriteStream|symlink|link|truncate|chmod|cp)|File\.write|IO\.popen|\bsystem\(|"
                             r"Kernel\.exec|`[^`]*`|"
                             # PHP: its file functions, fopen with a writing or non-literal mode, its command runners
                             r"\b(?:file_put_contents|tempnam|move_uploaded_file|shell_exec|passthru|proc_open)\b|"
                             r"\bfopen\s*\([^)]*,\s*(?:['\"][^'\"]*[wacx+]|[^'\"\s])|"
                             r"(?<![\w.>:$])(?:unlink|rename|mkdir|rmdir|copy|touch|chmod|chown|symlink|link|"
                             r"popen)\s*\(|"
                             # Perl: the same built-ins without parentheses, open without them, sysopen, qx//
                             r"(?<![\w.>:$@%])(?:unlink|rename|mkdir|rmdir|symlink|chmod|chown|truncate|utime|system|"
                             r"exec)\s+[\"'$@(\w]|\bopen\s+(?:my\s+)?[$\w]+\s*,|\bsysopen\b|\bqx\s*[^\w\s]|"
                             # Ruby: FileUtils, the File, Dir and IO class methods that write, spawn, %x()
                             r"\bFileUtils\b|\bFile\.(?:delete|unlink|rename|symlink|link|chmod|chown|truncate|new)\b|"
                             r"\bDir\.(?:mkdir|rmdir|delete|unlink)\b|\bIO\.(?:write|binwrite)\b|\bspawn\s*[(\"']|"
                             r"%x[({\[<|!/]|"
                             # Deno and Bun: their file system and process APIs (Deno.open counts: its options decide)
                             r"\bDeno\.(?:write\w*|remove\w*|mkdir\w*|rename\w*|create\w*|open\w*|symlink\w*|link\w*|"
                             r"chmod\w*|chown\w*|copyFile\w*|truncate\w*|makeTemp\w*|utime\w*|run|Command)\b|"
                             r"\bBun\.(?:write|spawn|spawnSync|\$)")
# Inline code that may write although INLINE_WRITE_RE finds no write: code built or looked up at run time (exec, eval,
# getattr, importlib, a require of a computed name) and streams opened for writing without a literal mode.
INLINE_DYNAMIC_RE = re.compile(r"\b(?:exec|eval|compile|__import__|getattr|setattr|Function)\s*\(|\bimportlib\b|"
                               r"\bimport\s*\(|\brequire\s*\(\s*[^'\"\s)]|process\.binding|\bctypes\b|"
                               r"createWriteStream|\bopenSync\s*\(|\bwriteSync\s*\(|\bfs\.promises\b")
INLINE_OPEN_RE = re.compile(r"(\.?)\bopen\s*\(")
INLINE_READ_ARG_RE = re.compile(r"^\s*(?:(?:mode\s*=\s*)?['\"]r[bt]?['\"]|(?:encoding|errors|newline)\s*=.*|)\s*$",
                                re.S)
PATH_LITERAL_RE = re.compile(r"['\"]([^'\"\n]*[/.][^'\"\n]*)['\"]")
# How each kind of interpreter (interpreter_kind) finds the program it runs among its words, so that one reading it
# from standard input is seen (interpreter_stdin): the options that take the next word as their value unless it is
# attached (value), the one-letter options that take only the rest of their own word (attached), the options known to
# take no value (flags), those after which no program is read from standard input (code on the command line, a module,
# a file option, a syntax check, help and version: other), and those that read it from there (stdin). combine: one-
# letter options combine in one word (python -uW ignore, perl -ne). The tables follow each interpreter's documented
# command line; an option missing from one is read as taking no value, which leaves the program word a guess
# ("unsure").
STDIN_PROGRAM_OPTIONS = {
    # -i reads standard input once the program (a file, -c code, -m module) has run: python3 -i -c pass < x.py runs
    # x.py, so -i reads its program from there whatever stands after it.
    "python": {"value": {"-W", "-X", "--check-hash-based-pycs"}, "attached": set(),
               "flags": {"-b", "-B", "-d", "-E", "-I", "-O", "-P", "-q", "-R", "-s", "-S", "-u", "-v", "-x"},
               "other": {"-c", "-m", "-h", "-?", "-V", "--help", "--help-env", "--help-xoptions", "--help-all",
                         "--version"},
               "stdin": {"-i"}, "combine": True},
    "node": {"value": {"-r", "--require", "--import", "--loader", "--experimental-loader", "-C", "--conditions",
                       "--input-type", "--title", "--inspect-port", "--debug-port", "--env-file",
                       "--env-file-if-exists",
                       "--disable-warning", "--redirect-warnings", "--report-dir", "--report-directory",
                       "--report-filename", "--report-signal", "--diagnostic-dir", "--heapsnapshot-signal",
                       "--icu-data-dir", "--openssl-config", "--unhandled-rejections", "--watch-path",
                       "--localstorage-file", "--secure-heap", "--secure-heap-min", "--experimental-config-file"},
             "attached": set(),
             "flags": {"--no-warnings", "--no-deprecation", "--trace-warnings", "--trace-deprecation",
                       "--throw-deprecation", "--pending-deprecation", "--enable-source-maps",
                       "--experimental-vm-modules", "--experimental-strip-types", "--no-experimental-strip-types",
                       "--experimental-transform-types", "--inspect", "--inspect-brk", "--inspect-wait", "--expose-gc",
                       "--preserve-symlinks", "--preserve-symlinks-main", "--abort-on-uncaught-exception",
                       "--frozen-intrinsics", "--trace-uncaught", "--experimental-detect-module",
                       "--no-experimental-detect-module", "--experimental-require-module", "--no-addons",
                       "--no-global-search-paths", "--watch", "--watch-preserve-output", "--permission",
                       "--experimental-permission", "--use-strict", "--zero-fill-buffers", "--jitless"},
             "other": {"-e", "--eval", "-p", "--print", "-c", "--check", "-h", "--help", "-v", "--version", "--test",
                       "--run", "--v8-options", "--completion-bash"},
             "stdin": {"-i", "--interactive"}, "combine": False},
    "ruby": {"value": {"-C", "-E", "-I", "-r", "--encoding", "--external-encoding", "--internal-encoding"},
             "attached": {"-0", "-F", "-K", "-T", "-W", "-x"},
             # -v prints the version and runs the program when one is named (ruby -v - reads standard input); alone
             # it reads none, which counts here as reading standard input (fail closed).
             "flags": {"-a", "-d", "-l", "-n", "-p", "-s", "-S", "-U", "-v", "-w", "-y", "--verbose", "--yydebug",
                       "--disable-gems", "--jit", "--yjit"},
             "other": {"-e", "-c", "-h", "--help", "--version", "--copyright"}, "stdin": set(), "combine": True},
    "perl": {"value": {"-I"}, "attached": {"-0", "-C", "-d", "-D", "-F", "-i", "-l", "-m", "-M", "-x"},
             # -c compiles the program, which runs its BEGIN blocks: a program is still read.
             "flags": {"-a", "-c", "-f", "-n", "-p", "-s", "-S", "-t", "-T", "-u", "-U", "-w", "-W", "-X"},
             "other": {"-e", "-E", "-h", "-v", "-V"}, "stdin": set(), "combine": True},
    "php": {"value": {"-c", "-d", "-z", "-t", "--php-ini", "--define", "--zend-extension", "--docroot"},
            "attached": set(),
            "flags": {"-n", "-q", "-e", "-H", "--no-php-ini", "--no-header", "--profile-info", "--hide-args"},
            "other": {"-f", "--file", "-r", "--run", "-B", "--process-begin", "-R", "--process-code", "-F",
                      "--process-file", "-E", "--process-end", "-h", "--help", "-v", "--version", "-i", "--info", "-m",
                      "--modules", "-l", "--syntax-check", "-s", "--syntax-highlight", "--syntax-highlighting", "-w",
                      "--strip", "--rf", "--rc", "--re", "--rz", "--ri", "--ini", "-S", "--server"},
            # The options of "other" whose value is the file holding the program (php -f FILE): standard input when
            # that value is a path of it (-f /dev/stdin).
            "files": {"-f", "--file", "-F", "--process-file"},
            "stdin": {"-a", "--interactive"}, "combine": False},
    # bun run - and deno run - (and bun - itself) read the program from standard input; with no program word they
    # read none (bun prints its help, deno run refuses).
    "bun": {"value": {"--cwd", "--config", "-r", "--preload", "--require", "--import", "--env-file",
                      "--tsconfig-override", "-d", "--define", "-l", "--loader", "--conditions", "--main-fields",
                      "--extension-order", "--jsx-factory", "--jsx-fragment", "--jsx-import-source", "--jsx-runtime",
                      "--port", "--filter", "-F"},
            "attached": set(), "flags": {"--watch", "--hot", "--smol", "--bun", "-b", "--silent", "--no-install"},
            "other": {"-e", "--eval", "-p", "--print", "-h", "--help", "-v", "--version", "--revision"},
            "stdin": set(), "combine": False},
    "deno": {"value": {"-c", "--config", "--import-map", "--lock", "--cert", "--location", "--seed", "-L",
                       "--log-level", "--preload", "--ext"},
             "attached": set(),
             "flags": {"-A", "--allow-all", "-q", "--quiet", "-r", "--reload", "--no-check", "--check", "--watch",
                       "--no-prompt", "--unstable", "--no-lock", "--no-remote", "--no-npm", "--cached-only",
                       "--env-file", "--no-config", "--frozen", "--node-modules-dir", "-R", "--allow-read", "-W",
                       "--allow-write", "-N", "--allow-net", "-E", "--allow-env", "--allow-run", "-S", "--allow-sys",
                       "--allow-ffi", "--allow-import", "-P"},
             "other": {"-h", "--help"}, "stdin": set(), "combine": False},
}
AWS_GLOBAL_OPTS_WITH_VALUE = {"--profile", "--region", "--output", "--endpoint-url", "--query",
                              "--ca-bundle", "--color", "--cli-read-timeout", "--cli-connect-timeout",
                              "--cli-binary-format"}
EDIT_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}


# ---------------------------------------------------------------------------------------------- io

def load_rules(path):
    """A rules file with its defaults filled in. A file that is not a JSON object of the documented shape
    raises ValueError, so a broken file never loads as 'no rules'."""
    rules = {}
    if path:
        with open(path, encoding="utf-8") as fh:
            rules = json.load(fh)
    if not isinstance(rules, dict):
        raise ValueError(f"{path}: the rules file is not a JSON object")
    rules.setdefault("writable_before_approval", DEFAULT_WRITABLE)
    rules.setdefault("approval_words", DEFAULT_WORDS)
    rules.setdefault("command_rules", [])
    validate_rules(rules, path)
    return rules


RULE_MATCH_LISTS = ("programs", "subcommands", "aws_services", "read_only_operations", "read_only_verbs")


def validate_rules(rules, path):
    def strings(value):
        return isinstance(value, list) and all(isinstance(v, str) and v for v in value)

    for key in ("writable_before_approval", "approval_words"):
        if not strings(rules[key]) or not rules[key]:
            raise ValueError(f"{path}: {key} must be a non-empty list of strings")
    if not isinstance(rules["command_rules"], list):
        raise ValueError(f"{path}: command_rules must be a list")
    for rule in rules["command_rules"]:
        if not (isinstance(rule, dict) and isinstance(rule.get("id"), str) and rule.get("decision") in
                {"ask", "deny", "write"} and isinstance(rule.get("message"), str) and
                isinstance(rule.get("match"), dict)):
            raise ValueError(f"{path}: every command rule needs an id, a decision (ask, deny or write), a message "
                             f"and a match object: {json.dumps(rule)[:200]}")
        match = rule["match"]
        for key in RULE_MATCH_LISTS:
            if key in match and not strings(match[key]):
                raise ValueError(f"{path}: rule {rule['id']}: match.{key} must be a list of strings")
        if "args_regex" in match:
            if not isinstance(match["args_regex"], str):
                raise ValueError(f"{path}: rule {rule['id']}: match.args_regex must be a string")
            re.compile(match["args_regex"])
        if "aws_mutating" in match and not isinstance(match["aws_mutating"], bool):
            raise ValueError(f"{path}: rule {rule['id']}: match.aws_mutating must be true or false")
        validate_writes(rule, path)


WRITES_LISTS = ("paths", "directory_options", "file_options", "path_options")


def validate_writes(rule, path):
    """A `write` rule names what the matched command writes: a `writes` object with paths, options whose value
    is written, or operands. Only `write` rules carry one."""
    writes = rule.get("writes")
    if rule["decision"] != "write":
        if writes is not None:
            raise ValueError(f"{path}: rule {rule['id']}: only a rule whose decision is write has a writes object")
        return
    if not isinstance(writes, dict):
        raise ValueError(f"{path}: rule {rule['id']}: a write rule needs a writes object")
    for key in WRITES_LISTS:
        if key in writes and not (isinstance(writes[key], list) and writes[key] and
                                  all(isinstance(v, str) and v for v in writes[key])):
            raise ValueError(f"{path}: rule {rule['id']}: writes.{key} must be a non-empty list of strings")
    if "operands" in writes and not isinstance(writes["operands"], bool):
        raise ValueError(f"{path}: rule {rule['id']}: writes.operands must be true or false")
    if not (writes.get("paths") or writes.get("path_options") or writes.get("operands")):
        raise ValueError(f"{path}: rule {rule['id']}: writes names nothing written (paths, path_options or "
                         "operands)")


# C0 and C1 control characters (newline, carriage return, tab and ESC included) and the Unicode bidirectional
# controls: embeddings and overrides U+202A-U+202E, isolates U+2066-U+2069, and the marks U+200E, U+200F, U+061C.
CONTROL_RE = re.compile("[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069\u200e\u200f\u061c]")


def clean(text):
    """Text the gate shows Claude, without control characters. Reasons and notices quote paths and commands the
    model supplied; a path holding a newline and "</system>", an ESC sequence or a bidi override must not start a
    new line, restyle the text or reorder it once it is quoted. The gate's own wording carries none of them."""
    return CONTROL_RE.sub("", str(text))


def say(text):
    """Plain stdout, which Claude Code adds to Claude's context on UserPromptSubmit."""
    print(clean(text))


def emit_pre_tool(decision, reason):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                             "permissionDecision": decision,
                                             "permissionDecisionReason": clean(reason)}}))


def emit_context(event, text):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, "additionalContext": clean(text)}}))


# ------------------------------------------------------------------------------------------- state

def session_key(data):
    return load_paths().session_key(data.get("session_id"))


# The state record's format. A record names its format and its session (written since this format); one without
# them is the earlier, unversioned record of the same shape, read the same way.
STATE_FORMAT = 1
STATE_LIMIT = 16 * 1024 * 1024
# A temporary file an interrupted write left in the state directory is never read (only <session>.json is), and is
# removed under the lock once it is older than this: the directory is shared by the sessions, each with its own
# lock, so a younger one may be another session's write in progress.
LEFTOVER_SECONDS = 300
LEFTOVER_PREFIXES = (".state-", ".tmp-")
HEX64_RE = re.compile(r"[0-9a-f]{64}")
# How long a call waits for the session's state lock. A transaction holds it for the gate's own judgement only (no
# program runs under it): a few milliseconds for a shell command (under 6 ms in a run of 140 on a Mac), so the
# parallel tool calls of one turn, and a host whose file system calls are much slower, wait for each other well
# within this. A holder that is stuck (a hook process stopped or hung while it held the lock) would otherwise hang
# every later hook call of the session until Claude Code's hook time limit; past this wait the call fails closed
# (StateBusy).
STATE_LOCK_SECONDS = 5.0


class StateBusy(OSError):
    """The session's state lock was not acquired within STATE_LOCK_SECONDS."""


@contextlib.contextmanager
def state_txn(data, write):
    """Load the session state under an exclusive lock; save it on exit when `write` is true.

    Several skills may register this hook, so several copies run per event: the lock makes each
    read-modify-write one transaction instead of a lost update. The protocol (the same on every host, through
    core/platform): the state directory is private (secure_fs.make_private_dir: owner-only, refused when it is
    someone else's or open to others); the lock is a permanent private lock file per state file
    (locking.exclusive), held for the whole read-modify-write and for every read whose result decides approval;
    the record is read from a private file (secure_fs.read_private) and validated strictly (valid_state): a
    record that is truncated, corrupt, of another format or another session's denies the session's calls
    (StateLost), and an approval entry that is malformed reads as not approved, as one that is stale does
    (approval_status); the record is written to a private sibling and put in place by a
    replace (secure_fs.write_private_atomic), so an interrupted write leaves the old record and a leftover that
    is never read. The lock is waited for STATE_LOCK_SECONDS at most: past that StateBusy, so a stuck holder denies
    the session's calls instead of hanging them. Any error of the layer (a lock not acquired, a file refused)
    propagates: the guard denies."""
    path = os.path.join(STATE_DIR, f"{session_key(data)}.json")
    marker_state = recorded_state(data) if PLUGIN_MODE["on"] else None
    if marker_state is not None and marker_state != path:
        raise lost(data, marker_state, path)  # the environment moved the state since activation
    secure_fs = platform("secure_fs")
    secure_fs.make_private_dir(STATE_DIR)
    with contextlib.ExitStack() as held:
        try:
            held.enter_context(platform("locking").exclusive(path + ".lock", timeout=STATE_LOCK_SECONDS))
        except load_paths().platform().LockTimeout as exc:
            raise StateBusy(f"the gate state {path} stayed locked by another hook call for {STATE_LOCK_SECONDS:g} "
                            "seconds") from exc
        try:
            raw = secure_fs.read_private(path, STATE_LIMIT + 1)
        except FileNotFoundError:
            if marker_state is not None:
                raise lost(data, marker_state, path)  # deleted since activation: never start afresh, ungated
            raw = None
        state = {} if raw is None else valid_state(raw, session_key(data), path)
        state.setdefault("seq", 0)
        state.setdefault("plans", {})       # abs plan path -> {"repo", "seq", "sha256"}
        state.setdefault("approvals", {})   # repo -> {"plan", "sha256"}
        state.setdefault("repos", [])       # enrolled project repositories
        state.setdefault("handled", [])     # [prompt digest, time] of replies just recorded
        state["handled"] = [h for h in state["handled"] if isinstance(h, list) and len(h) == 2]
        yield state
        if write:
            state["format"], state["session"] = STATE_FORMAT, session_key(data)
            secure_fs.write_private_atomic(path, json.dumps(state, indent=1).encode("utf-8"))
            remove_leftovers(STATE_DIR)


def remove_leftovers(directory):
    """Delete the temporary files interrupted writes left in the state directory (LEFTOVER_SECONDS); best effort."""
    now = time.time()
    try:
        entries = list(os.scandir(directory))
    except OSError:
        return
    for entry in entries:
        if not entry.name.startswith(LEFTOVER_PREFIXES):
            continue
        try:
            st = entry.stat(follow_symlinks=False)
            if (st.st_mode & 0o170000) == 0o100000 and now - st.st_mtime > LEFTOVER_SECONDS:
                os.unlink(entry.path)
        except OSError:
            pass


def valid_state(raw, key, path):
    """The state record in `raw` (bytes), checked against the gate's shape (STATE_FORMAT). StateLost for a record
    that cannot be trusted at all: over STATE_LIMIT, not UTF-8 JSON (a truncated or partial write), not an object,
    another format, another session's, or registrations (plans, repositories, started skills) of the wrong shape,
    since a session whose registrations cannot be read could not be guarded. Approval entries that are malformed or
    name a plan the record does not hold (for its repository) are dropped: they read as not approved. Whether a
    well-formed approval is still current (the plan unchanged since, still its repository's newest) is
    approval_status's check, made on every read that decides."""
    def bad(why):
        return StateLost(f"the gate state {path} {why}, so every write and shell command of the session is denied. "
                         "Start a new session; the approvals of this one cannot be restored")

    if len(raw) > STATE_LIMIT:
        raise bad("is larger than the gate ever writes")
    try:
        state = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise bad("is not a complete record (truncated or corrupt)")
    if not isinstance(state, dict):
        raise bad("is not of the gate's shape")
    if state.get("format", STATE_FORMAT) != STATE_FORMAT:
        raise bad(f"has the format {state.get('format')!r}, which this gate does not read")
    if state.get("session", key) != key:
        raise bad("belongs to another session")

    def strings(value):
        return isinstance(value, list) and all(isinstance(v, str) for v in value)

    plans = state.get("plans", {})
    if not isinstance(state.get("seq", 0), int) or not isinstance(plans, dict) or not strings(state.get("repos", [])) \
            or not strings(state.get("active_skills", [])) or not strings(state.get("revoking", [])) or \
            not strings(state.get("activated_repos", [])) or \
            not isinstance(state.get("revoked", {}), dict) or not isinstance(state.get("approvals", {}), dict):
        raise bad("is not of the gate's shape")
    for plan, entry in plans.items():
        if not (isinstance(entry, dict) and isinstance(entry.get("repo"), str) and isinstance(entry.get("seq"), int)
                and isinstance(entry.get("sha256"), str) and HEX64_RE.fullmatch(entry["sha256"])):
            raise bad(f"records the plan {plan} in a shape the gate does not write")
    approvals = {}
    for repo, entry in state.get("approvals", {}).items():
        named = entry.get("plan") if isinstance(entry, dict) else None
        record = plans.get(named) if isinstance(named, str) else None
        draft = entry.get("draft") if isinstance(entry, dict) else None
        if record is None or record["repo"] != repo or not isinstance(entry.get("sha256"), str) or \
                not HEX64_RE.fullmatch(entry["sha256"]) or (
                draft is not None and not (isinstance(draft, dict) and isinstance(draft.get("digest"), str) and
                                           HEX64_RE.fullmatch(draft["digest"]) and strings(draft.get("files")))):
            continue  # malformed or stale: not approved
        approvals[repo] = entry
    state["approvals"] = approvals
    return state


def session_active(data):
    """Plugin mode: whether this session has started a gated skill (its state file or, in plugin mode, its
    activation record exists). A file that cannot be checked (EACCES on a directory above it, ELOOP) counts as
    existing (ifs_paths.may_exist), so an unreachable state is guarded and denied, never taken for none."""
    require_locations()  # an unknown state location is not "no state": the callers fail closed
    paths = load_paths()
    return paths.may_exist(os.path.join(STATE_DIR, f"{session_key(data)}.json")) or (
        PLUGIN_MODE["on"] and paths.may_exist(paths.gate_marker_file(data.get("session_id"))))


class StateLost(Exception):
    """An activated session's gate state is missing, unreadable or not where its activation record says."""


def recorded_state(data):
    """Plugin mode: the state file this session's activation record names, or None when there is no record.
    Raises StateLost when the record cannot be read."""
    marker = load_paths().gate_marker_file(data.get("session_id"))
    secure_fs = platform("secure_fs")  # outside the try: a layer that cannot load is that error, not "no record"
    try:
        record = json.loads(secure_fs.read_private(marker, 64 * 1024).decode("utf-8"))
    except FileNotFoundError:
        if load_paths().may_exist(marker):  # a dangling symlink in its place: not "no record"
            raise StateLost(f"the activation record {marker} cannot be read (not a regular file)")
        return None
    except (OSError, ValueError) as exc:  # Refused (a link, another user's, open to others) is an OSError
        raise StateLost(f"the activation record {marker} cannot be read ({type(exc).__name__})")
    if not isinstance(record, dict) or not isinstance(record.get("state"), str):
        raise StateLost(f"the activation record {marker} is not of the gate's shape")
    return record["state"]


def lost(data, marker_state, path):
    marker = load_paths().gate_marker_file(data.get("session_id"))
    return StateLost(
        f"this session started a gated skill (activation record {marker}), "
        f"but its gate state {marker_state} is missing or not the state this call finds ({path}), "
        "so every write and shell command of the session is denied. Start a new session; the approvals of "
        "this one cannot be restored")


def write_marker(data):
    """Plugin mode, on activation: the activation record, naming this session's state file. Written atomically,
    private (secure_fs: 0600 in a 0700 directory on POSIX, an owner-only DACL on Windows); an existing record is
    kept (it names the first state)."""
    marker = load_paths().gate_marker_file(data.get("session_id"))
    try:
        os.lstat(marker)
        return  # an existing record is kept
    except (FileNotFoundError, NotADirectoryError):
        pass  # any other error (a record that cannot be checked) raises: activation fails, never unrecorded
    secure_fs = platform("secure_fs")
    secure_fs.make_private_dir(os.path.dirname(marker))
    secure_fs.write_private_atomic(marker, json.dumps({
        "state": os.path.join(STATE_DIR, f"{session_key(data)}.json"),
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}).encode("utf-8"))


def sha256(path):
    """The digest an approval binds the plan at path to (plan_sha256)."""
    with open(path, "rb") as fh:
        return plan_sha256(fh.read())


def plan_sha256(data):
    """The plan digest: draft_digest.plan_sha256, the sha256 of the bytes with every CRLF pair replaced by LF and
    nothing else changed, so a Windows checkout that converts line endings binds the same plan. For bytes without a
    CRLF pair that is their plain sha256, computed here without loading draft_digest.py; with one, the module's
    function is the definition (DraftsUnavailable when it cannot load: the caller fails closed)."""
    if b"\r\n" in data:
        return load_drafts().plan_sha256(data)
    return hashlib.sha256(data).hexdigest()


def current_plan(repo, state):
    plans = [(p, v) for p, v in state["plans"].items() if v["repo"] == repo]
    return max(plans, key=lambda pv: pv[1]["seq"])[0] if plans else None


def approval_status(repo, state):
    """Return (approved, why_not). A failed check latches: the approval entry is removed. Without an entry, why_not
    is the reason a draft check recorded when it revoked the approval (revoke), else that none was given."""
    entry = state["approvals"].get(repo)
    if not entry:
        return False, (state.get("revoked") or {}).get(repo) or \
            "no plan of this project has been approved in this session"
    plan, why = entry["plan"], None
    if not os.path.isfile(plan):
        why = f"the approved plan {rel_to(plan, repo)} no longer exists"
    elif sha256(plan) != entry["sha256"]:
        why = f"{rel_to(plan, repo)} changed after approval, which revoked it"
    elif current_plan(repo, state) != plan:
        why = (f"a newer plan, {rel_to(current_plan(repo, state), repo)}, was written after "
               f"{rel_to(plan, repo)} was approved")
    if why:
        del state["approvals"][repo]
        return False, why
    return True, ""


def revoke(state, repo, why=None):
    """End repo's approval now, when the write that ends it starts (PreToolUse), not when PostToolUse records it: a
    write running alongside an amendment of the plan or of its draft must not pass under the approval it is ending.
    plan-changed reports it after a Write/Edit (state["revoking"]). `why` is what later denials say (approval_status)
    until the next approval of the repository."""
    if repo in state["approvals"]:
        del state["approvals"][repo]
        state.setdefault("revoking", [])
        if repo not in state["revoking"]:
            state["revoking"].append(repo)
        if why:
            state.setdefault("revoked", {})[repo] = why


# ------------------------------------------------------------------------------------------- drafts
# A plan's specification draft is <repo>/ai-planning/<slug>.spec/ beside <slug>.plan: the full text of every
# specification file the change adds or changes, at the path it will have in the repository. The plan binds it
# with one `Draft digest: sha256 <hex>` line; core/gate/draft_digest.py defines that line and the digest, for this
# file and for core/scripts/spec-layout.py alike, so the gate and the skill's check cannot compute different ones.

DRAFT_MODULE = os.path.join(GATE_DIR, "draft_digest.py")
DRAFT_SUFFIX = ".spec"
# Appended to every refusal of an approval that a draft causes: what the user has to have done before asking again.
DRAFT_RECHECK = ("Nothing was approved: have the plan and its draft re-checked (spec-layout.py check --draft --plan) "
                 "so that the plan's Draft digest line is the digest of the draft the user reviews, then present the "
                 "plan again and ask.")


def load_drafts():
    """core/gate/draft_digest.py, loaded by path from the gate's directory and compiled from its source
    (ifs_paths.load_source: no bytecode read or written), once per process. Only the calls that involve a draft
    load it: an approval reply (bind_draft), and a write to a drafted path of an approved draft (draft_problem); every
    other call never does, so it costs them nothing."""
    mod = sys.modules.get("ifs_draft_digest")
    if mod is not None and getattr(mod, "__file__", None) == DRAFT_MODULE:
        return mod
    try:
        return load_paths().load_source("ifs_draft_digest", DRAFT_MODULE)
    except Exception as exc:  # noqa: BLE001 - missing, unreadable or broken: the callers refuse or deny
        raise DraftsUnavailable(f"core/gate/draft_digest.py cannot be loaded ({type(exc).__name__}: "
                                f"{describe(exc)})") from exc


class DraftsUnavailable(Exception):
    """core/gate/draft_digest.py cannot be loaded, so no draft can be checked."""


def draft_dir(plan):
    """The draft of <repo>/ai-planning/<slug>.plan: <repo>/ai-planning/<slug>.spec, spelled as on disk."""
    return ondisk(plan[:-len(".plan")] + DRAFT_SUFFIX)


def draft_holding(abspath):
    """The draft directory (<dir>/ai-planning/<slug>.spec) that abspath is or lies in, or None. Text only."""
    probe = abspath
    while True:
        parent = os.path.dirname(probe)
        if parent == probe:
            return None
        name, planning = os.path.basename(probe), os.path.basename(parent)
        if len(name) > len(DRAFT_SUFFIX) and (
                (name.endswith(DRAFT_SUFFIX) and planning == "ai-planning") or
                (name.casefold().endswith(DRAFT_SUFFIX) and planning.casefold() == "ai-planning" and
                 name_folds(os.path.dirname(parent)) is True)):
            return probe
        probe = parent


def bind_draft(repo, plan, text):
    """On the approval reply: (record, refusal) for the plan whose bytes, the ones whose sha256 was just checked, are
    `text`. A plan with no Draft digest line and no draft directory gives (None, None) and is approved on its sha256; a
    plan whose line equals the draft's digest gives {"digest", "files"}, which the approval records. Anything else
    gives the notice that refuses the approval: a line that cannot be read (two lines, a malformed one), a line
    whose draft is missing, cannot be digested (draft_digest.DraftError) or has another digest, and a draft directory
    whose plan has no line (an unbound draft)."""
    draft = draft_dir(plan)
    plan_rel, draft_rel = rel_to(plan, repo), rel_to(draft, repo) + "/"
    try:
        drafts = load_drafts()
    except DraftsUnavailable as exc:
        # Without the module no draft can be checked: a plan with any trace of one (its folder, a line's label, in
        # any case) is refused, and a plan with none is approved on its sha256 alone.
        if load_paths().may_exist(draft) or "draft digest" in text.decode("utf-8", "replace").casefold():
            return None, (f"[spec-approval-gate K22] The gate cannot check the draft of {plan_rel}: {exc}. Nothing "
                          "was approved: tell the user, who can reinstall the plugin. A plan without a draft can "
                          "still be approved.")
        return None, None
    try:
        line = drafts.plan_digest(text.decode("utf-8", "replace"))
    except drafts.DraftError as exc:
        return None, (f"[spec-approval-gate K22] The Draft digest line of {plan_rel} cannot be read ({exc}). "
                      + DRAFT_RECHECK)
    present = load_paths().may_exist(draft)  # one that cannot be checked counts as present: digest() then refuses
    if line is None:
        if not present:
            return None, None
        return None, (f"[spec-approval-gate K22] {draft_rel} exists, but {plan_rel} records no Draft digest line under "
                      "## Specification changes, so the approval would not bind the draft. Record the draft's "
                      "digest in the plan (spec-layout.py digest) or remove the draft. " + DRAFT_RECHECK)
    if not present:
        return None, (f"[spec-approval-gate K22] {plan_rel} records Draft digest sha256 {line[:12]}, but its draft "
                      f"{draft_rel} does not exist. " + DRAFT_RECHECK)
    try:
        # One traversal for both: a file removed between two readings would be in the approved digest but not in
        # the recorded files, and a write to its repository path would then skip the draft's check.
        current, manifest = drafts.manifest(draft)
        files = [rel for rel, _sha in manifest]
        aliases = draft_aliases(repo, files)
    except (drafts.DraftError, OSError, load_paths().PathUnknown) as exc:
        return None, (f"[spec-approval-gate K22] The draft {draft_rel} of {plan_rel} cannot be digested ({exc}). "
                      + DRAFT_RECHECK)
    if current != line:
        return None, (f"[spec-approval-gate K22] {plan_rel} records Draft digest sha256 {line[:12]}, but its draft "
                      f"{draft_rel} has the digest sha256 {current[:12]}: the draft is not the one the plan recorded. "
                      + DRAFT_RECHECK)
    record = {"digest": line, "files": files}
    if aliases:
        record["aliases"] = aliases
    return record, None


def draft_aliases(repo, files):
    """On the approval reply: {canonical path: draft-relative name} for each drafted path (a file of the draft or a
    directory of one) whose canonical form, resolved through symlinks and spelled as on disk like every path the gate
    compares, is not the path its name spells in the repository (a symlinked specification/, a directory there
    spelled in another case). Only the component where the two part is recorded; the names below it follow from it
    (draft_target). A repository without such a component records none, and its writes are compared by path."""
    aliases, canonical = {}, {"": repo}
    for name in files:
        parts = name.split("/")
        for k in range(1, len(parts) + 1):
            rel = "/".join(parts[:k])
            if rel not in canonical:
                canonical[rel] = ondisk(os.path.realpath(os.path.join(repo, rel)))
                if canonical[rel] != os.path.join(canonical["/".join(parts[:k - 1])], parts[k - 1]):
                    aliases[canonical[rel]] = rel
    return aliases


def drafted(rel, record, draft):
    """Whether a write to <repo>/<rel> may write a file of the approved draft: rel is the repository itself, a file
    the approved draft holds or a directory of one, or a path the draft holds now (a file added since)."""
    if rel == ".":
        return True
    prefix = rel + "/"
    return any(f == rel or f.startswith(prefix) for f in record["files"]) or \
        load_paths().may_exist(os.path.join(draft, rel))


def draft_target(target, repo, record, draft):
    """The draft-relative name of the drafted path a write to `target` (resolved, spelled on disk) may write, or None:
    the target's own name in the repository (drafted), or the name it has through a canonical form the approval
    recorded (draft_aliases), so a write through a symlinked directory, or to where that directory really is, inside
    the repository or outside it, is a write to the drafted path it reaches. A directory holding such a canonical
    form counts as a directory of a drafted path."""
    if under(target, repo):
        rel = "." if target == repo else rel_to(target, repo)
        if drafted(rel, record, draft):
            return rel
    for canon, rel in sorted((record.get("aliases") or {}).items(), key=lambda alias: -len(alias[0])):
        if under(target, canon):
            inner = rel + target[len(canon):].replace(os.sep, "/")
            if drafted(inner, record, draft):
                return inner
        elif under(canon, target):
            return rel
    return None


def draft_problem(draft, record, target, rel):
    """None when the draft is still the approved one, else why not: its digest differs or cannot be computed, or the
    target is the draft's own file under another name (a hard link), which a write would change with it."""
    drafts = load_drafts()
    try:
        current = drafts.digest(draft)
    except drafts.DraftError as exc:
        return str(exc)
    if current != record["digest"]:
        return f"its digest is now sha256 {current[:12]}, the approval bound sha256 {record['digest'][:12]}"
    try:
        same = rel != "." and os.path.samestat(os.stat(target), os.lstat(os.path.join(draft, rel)))
    except OSError:
        same = False  # one of the two does not exist, so they are not one file
    if same:
        return f"{rel} is the draft's own file under another name (a hard link), so writing it would change the draft"
    return None


def draft_guard(paths, state, explicit=True):
    """The draft side of a write that gated() allows; `paths` are the resolved target and the name it was reached by.
    For each approval that binds a draft:
      - a write into the draft, or (an explicit target) to ai-planning/, the directory holding it (rm -rf, mv), revokes
        the approval (revoke(), the path an edit of the approved plan takes) and is allowed, like any write under
        ai-planning/. A directory above the repository is denied before this (gated: it holds a gated project)
      - a write to a path for which the draft holds a file (drafted), the repository itself included (a copy into .),
        by its name or through a canonical form the approval recorded (draft_target), first computes the draft's
        digest again; when the draft is no longer the approved one (draft_problem) the
        approval is revoked and the denial returned. This binds the bytes a copy reads, at the moment the copy starts;
        what is written is not compared here (the skill's spec-layout.py check compares the files with the draft
        afterwards). The repository is re-checked rather than revoking, so copying an unrelated file into it, or
        deleting it with the plan in it (which revokes through approval_status), never revokes for the draft alone
    Returns a denial reason or None. Approvals without a draft are skipped without a file system call."""
    for repo, entry in list(state["approvals"].items()):
        record = entry.get("draft")
        if not record:
            continue
        plan = entry["plan"]
        draft = draft_dir(plan)
        plan_rel, draft_rel = rel_to(plan, repo), rel_to(draft, repo) + "/"
        inside = next((p for p in paths if under(p, draft)), None)
        holder = None if inside or not explicit else next(
            (p for p in paths if under(draft, p) and under(p, repo) and p != repo), None)
        if inside or holder:
            named = holder and (rel_to(holder, repo) if under(holder, repo) else holder)
            what = f"its draft {draft_rel}" if inside else f"'{named}', which holds its draft {draft_rel},"
            revoke(state, repo, f"{what} was written after {plan_rel} was approved, which revoked the approval (the "
                                "draft is frozen at approval: an amendment redrafts it, records the new digest in the "
                                "plan and asks again)")
            continue
        for target in dict.fromkeys(paths):
            rel = draft_target(target, repo, record, draft)
            if rel is None:
                continue
            problem = draft_problem(draft, record, target, rel)
            if not problem:
                break
            revoke(state, repo, f"the draft {draft_rel} was no longer the approved one when '{rel}' was about to be "
                                f"written ({problem}), which revoked the approval")
            return (f"spec-approval-gate (K22): '{rel}' in {repo} has a counterpart in the approved draft {draft_rel}, "
                    f"and the draft is no longer the one the user approved ({problem}), so the approval of {plan_rel} "
                    "is revoked and the write is denied. Have the plan and its draft re-checked (spec-layout.py check "
                    "--draft --plan), record the draft's digest in the plan's Draft digest line, present the plan "
                    "again and ask the user to approve it.")
    return None


# ------------------------------------------------------------------------------------- spelling on disk
# A directory on a case-insensitive volume (APFS and HFS+ as macOS formats them by default) finds an entry under any
# case of its name, and APFS finds one under either Unicode normalisation too: there /r/PROJ/src/a.py is
# /r/proj/src/a.py. The gate compares paths as strings, so every path it compares and every root it compares them
# with is first spelled the way the file system holds it (ondisk), and the names the gate itself looks for
# (ai-planning/, .claude/, settings.json, hooks/, .plan) match in any case where the directory they are looked up in
# folds case (name_folds). Whether a directory folds is asked of the file system, per directory, by looking an entry
# up under another spelling and comparing (st_dev, st_ino) (lookup_folds); the platform decides nothing, so on a
# case-sensitive volume every path keeps its spelling and every name matches exactly. Where a directory
# folds, the spelling comes from the kernel (fcntl F_GETPATH on macOS, which also names a firmlinked directory,
# /System/Volumes/Data/<path>, by the path it is known by, <path>) or from the directory's own entries.
# ondisk, lookup_folds and name_folds live in core/gate/ifs_paths.py, shared with review-isolation.py.

def ondisk(path):
    """The path spelled as the file system holds it (ifs_paths.ondisk, shared with review-isolation.py)."""
    return load_paths().ondisk(path)


def name_folds(directory):
    """Whether names looked up under the directory match in any case (ifs_paths.name_folds)."""
    return load_paths().name_folds(directory)


def guard_match(pattern, text, folds):
    """A guard pattern (GUARD_FILES_RE, USER_GUARD_RE) matched exactly, and also in any case unless the directory is
    known not to fold (folds is False): an unknown answer guards."""
    return bool(pattern.match(text) or (folds is not False and re.match(pattern.pattern, text, re.I)))


def guard_rel(rel, repo):
    """Whether rel, a path in repo, is one of the project files that could switch the gate off (GUARD_FILES_RE): in
    any case unless the repository is known not to fold (guard_match), since Claude Code reads .claude/settings.json
    from whatever entry the directory finds under that name."""
    return guard_match(GUARD_FILES_RE, rel, name_folds(repo))


def is_plan(abspath):
    """Whether abspath is <repo>/ai-planning/<name>.plan; in any case where the repository folds case."""
    planning = os.path.dirname(abspath)
    if abspath.endswith(".plan") and os.path.basename(planning) == "ai-planning":
        return True
    return abspath.casefold().endswith(".plan") and os.path.basename(planning).casefold() == "ai-planning" and \
        name_folds(os.path.dirname(planning)) is True


_ROOTS = {}


def roots():
    """The roots every comparison uses, spelled as on disk (ondisk), computed once per process, by the first
    comparison: the gate's state, its directory and the dispatcher, the plugin's hooks/ and skills/, setup's state,
    the other hooks' state, the Claude configuration directory, the exempt work trees and --skills-dir. Computed on
    demand, so a call that compares nothing (an ungated session's prompt) does not pay for it."""
    if not _ROOTS:
        plugin_root = ondisk(PLUGIN_ROOT)
        gate_dir = ondisk(GATE_DIR)
        skills_root, hooks_dir = ondisk(SKILLS_ROOT), ondisk(PLUGIN_HOOKS_DIR)
        state_dir, setup_dir, config_dir = ondisk(STATE_DIR), ondisk(SETUP_STATE_DIR), ondisk(CONFIG_DIR)
        _ROOTS.update(
            plugin_root=plugin_root, gate_dir=gate_dir, skills_root=skills_root, hooks_dir=hooks_dir,
            state_dir=state_dir, setup_dir=setup_dir, config_dir=config_dir,
            hook_file=ondisk(HOOK_FILE), dispatcher_file=ondisk(DISPATCHER_FILE),
            write_roots=[ondisk(r) for r in STATE_WRITE_ROOTS], name_roots=[ondisk(r) for r in STATE_NAME_ROOTS],
            exempt={ondisk(r) for r in EXEMPT_ROOTS},
            skills_dir=ondisk(PLUGIN_MODE["skills_dir"]) if PLUGIN_MODE["skills_dir"] else "",
            protected_re=re.compile(r"^(%s|%s|%s|%s)(%s|$)|^%s%s%s+%sgate_rules\.json$" % (
                *(re.escape(r) for r in (state_dir, gate_dir, hooks_dir, setup_dir)), SEP, re.escape(skills_root),
                SEP, NOT_SEP, SEP)),
            user_guard_re=re.compile(r"^%s(%ssettings(\.local)?\.json|%shooks(%s.*)?)?$" % (
                re.escape(config_dir), SEP, SEP, SEP)),
            config_folds=name_folds(config_dir))
    return _ROOTS


# --------------------------------------------------------------------------------------- locating

_LOADED = {}  # the gate's sibling modules and data loaded by path, once per process, by the calls that need them


def gate_module(filename, name):
    """core/gate/<filename>, loaded by path and compiled from source (ifs_paths.load_source) on first use."""
    if name not in _LOADED:
        _LOADED[name] = load_paths().load_source(name, os.path.join(GATE_DIR, filename))
    return _LOADED[name]


def winpaths():
    """core/gate/winpaths.py, the Windows path model (loaded only where a Windows path is handled)."""
    return gate_module("winpaths.py", "ifs_gate_winpaths")


def msys_mounts():
    """The MSYS mount table of the Git for Windows installation whose Bash the session runs (core/platform host
    detection: CLAUDE_CODE_GIT_BASH_PATH as Claude Code honours it, else Git's fixed install locations), with /tmp
    the user's temporary directory. Computed once per process, only for a path spelled /x."""
    if "mounts" not in _LOADED:
        import tempfile
        wp = winpaths()
        _LOADED["mounts"] = wp.Mounts(wp.git_root_of(platform("host").detect().git_bash), tempfile.gettempdir())
    return _LOADED["mounts"]


def host_path(text):
    """A path as a payload or a Git Bash command spells it, in the host's own form. POSIX: unchanged. Windows (the
    third of winpaths' steps): /c/x and the mount table's /x (/tmp, /usr) become drive paths; a drive path or a
    relative one is kept for realpath once winpaths.check_spelling accepts it. A UNC, device-namespace, rooted (\\x)
    or drive-relative (C:x) path, an alternate data stream (settings.local.json::$DATA, which NTFS opens as the file
    itself), a component ending in a dot or a space (which Windows drops), a reserved device name or an 8.3 short
    name raises winpaths.Unresolvable (a ValueError) before realpath or any guard pattern sees the path, since each
    of them can name a guarded file in a spelling the patterns do not match; the callers fail closed on it. resolve,
    lexical and resolve_shell all pass through here."""
    if not WINDOWS or not text:
        return text
    wp = winpaths()
    if text.startswith("/") and not text.startswith("//"):
        # From PowerShell no MSYS runtime converts the word: a native program reads "/x" from the root of the
        # current drive, which to_windows refuses for a native program (native_paths).
        return wp.to_windows(text, None, None if _NATIVE_PATHS["on"] else msys_mounts(), native=_NATIVE_PATHS["on"])
    return wp.check_spelling(text)


def payload_cwd(data):
    """The payload with its working directory in the spelling the file system holds. Windows: a cwd that host_path
    refuses (an 8.3 short name such as C:\\Users\\ADMINI~1, the form %TEMP% often takes for the Administrator
    account) is replaced by os.path.realpath's answer, which on Windows is the final path of the open directory
    (long names, links resolved), when that answer is an absolute drive path host_path accepts; otherwise the cwd is
    kept and refused where it is resolved, as before. The working directory is where Claude Code's session is, not a
    word of the command, so it is not refused for its spelling alone; the paths a tool writes (tool_input) are not
    touched here and keep every spelling rule. POSIX: the payload unchanged."""
    cwd = data.get("cwd") if isinstance(data, dict) else None
    if not WINDOWS or not isinstance(cwd, str) or not cwd:
        return data
    try:
        host_path(cwd)
        return data
    except ValueError:
        pass
    found = os.path.realpath(cwd)
    try:
        if winpaths().is_drive_path(found) and host_path(found) == found:
            return dict(data, cwd=found)
    except ValueError:
        pass
    return data


_NATIVE_PATHS = {"on": False}


@contextlib.contextmanager
def native_paths():
    """Within: host_path reads "/x" as a native program started by PowerShell gets it (no mount table), not as Git
    Bash's runtime would convert it. The PowerShell guard holds it while it judges a call."""
    held = _NATIVE_PATHS["on"]
    _NATIVE_PATHS["on"] = True
    try:
        yield
    finally:
        _NATIVE_PATHS["on"] = held


def rel_to(path, repo):
    """os.path.relpath with "/" between components on every host: the form the writable prefixes, the guard patterns
    and a draft's file list use."""
    rel = os.path.relpath(path, repo)
    return rel.replace(os.sep, "/") if WINDOWS else rel


def program_name(word):
    """The program a command word runs, as the command rules name it: the last path component, and on Windows (or
    for a name carrying a Windows suffix on any host) without the suffix and in lower case, since Windows finds
    terraform.exe for TERRAFORM and runs cdk.cmd for cdk. Classifying a suffixed name on POSIX only ever adds a
    match, never removes one."""
    base = re.split(r"[\\/]", word)[-1] if WINDOWS else os.path.basename(word)
    low = base.lower()
    for suffix in WINDOWS_SUFFIXES:
        if low.endswith(suffix) and len(low) > len(suffix):
            return low[:-len(suffix)]
    return low if WINDOWS else base


def admitted(resolved, path):
    """resolved, a realpath result, re-admitted on Windows: a drive path is kept, while a link or junction that leads
    to a UNC share or a device path (\\\\host\\share, \\\\?\\...) raises winpaths.Unresolvable, as that spelling given
    directly does (host_path): the gate does not compare a share's identity with the projects', so the write is
    refused before approval and asks after it (its resolved_remote attribute tells the callers so)."""
    if WINDOWS and resolved.startswith(("\\\\", "//")):
        exc = winpaths().Unresolvable(f"{path} resolves to {resolved}, a UNC or device-namespace path")
        exc.resolved_remote = True
        raise exc
    return resolved


def resolve(path, cwd):
    # realpath before any `..` is folded: link/.. is the link target's parent, as the kernel sees it. Then the
    # spelling on disk, so a path in another case names the same repository (ondisk).
    expanded = host_path(os.path.expanduser(path))
    if not os.path.isabs(expanded):
        expanded = os.path.join(cwd, expanded)
    return admitted(ondisk(os.path.realpath(expanded)), path)


def lexical(path, cwd, shell_word=False):
    """The absolute path as named, its last component not resolved (the name a guarded file was reached by):
    the directory part resolved like resolve(), the file name kept. shell_word: a shell word (see resolve_shell)."""
    expanded = os.path.expanduser(path)
    expanded = host_path(literal(expanded) if shell_word else expanded)
    if not os.path.isabs(expanded):
        expanded = os.path.join(cwd, expanded)
    head, tail = os.path.split(expanded.rstrip(os.sep + (os.altsep or "")) or os.sep)
    if tail in ("", ".", ".."):
        return admitted(ondisk(os.path.realpath(expanded)), path)
    return admitted(ondisk(os.path.join(os.path.realpath(head), tail)), path)


def anchored_names(path, cwd, state, shell_word=False):
    """The path as named below each enrolled repository and the user's Claude configuration directory, with nothing
    after that directory resolved: <repo>/.claude/hooks/x when <repo>/.claude is a directory symlink or junction to
    a folder outside the repository, whose resolved form (and lexical()'s, which resolves the directories) has lost
    the guarded name. A directory of the given spelling is that anchor when it is the same file (device and file
    number, so a link, a junction or another letter case all count); every anchor reached gives one name. Only the
    names that differ from the resolved and lexical ones are returned, for lexical_guard and guard_ask; an
    unreadable component ends the walk (resolve() has already judged what it reaches). In skill mode a git work tree
    on the way is an anchor too, as project_repo counts it a project."""
    expanded = os.path.expanduser(path)
    expanded = host_path(literal(expanded) if shell_word else expanded)
    if not os.path.isabs(expanded):
        expanded = os.path.join(cwd, expanded)
    anchors = {}
    for anchor in list(state.get("repos", [])) + [roots()["config_dir"]]:
        try:
            st = os.stat(anchor)
        except (OSError, ValueError):
            continue
        anchors.setdefault((st.st_dev, st.st_ino), anchor)
    if not anchors and PLUGIN_MODE["on"]:
        return []
    drive, rest = os.path.splitdrive(expanded)
    parts = [p for p in re.split(r"[\\/]", rest) if p] if WINDOWS else [p for p in rest.split("/") if p]
    prefix, names = drive + os.sep, []
    for index, part in enumerate(parts[:-1]):
        prefix = os.path.join(prefix, part)
        try:
            st = os.stat(prefix)
        except (OSError, ValueError):
            break
        anchor = anchors.get((st.st_dev, st.st_ino))
        if anchor is None and not PLUGIN_MODE["on"] and os.path.exists(os.path.join(prefix, ".git")):
            # Skill mode judges any git work tree as a project (project_repo), enrolled or not.
            anchor = ondisk(os.path.realpath(prefix))
            anchor = None if anchor in roots()["exempt"] else anchor
        if anchor is not None:
            names.append(os.path.normpath(os.path.join(anchor, *parts[index + 1:])))
    return list(dict.fromkeys(names))


def lexical_guard(name, abspath, rules, state):
    """A denial when the path as named (before symlinks are resolved) is the user's or a project's Claude
    settings or hooks, though its resolved form is not: a settings.json symlinked to a dotfiles checkout."""
    if name == abspath:
        return None
    repo = project_repo(name, state)
    rel = repo and ("." if name == repo else rel_to(name, repo))
    if user_guarded(name, explicit=False) or (rel and guard_rel(rel, repo)):
        return gated(name, rules, state, explicit=False)
    return None


def under(path, root):
    return path == root or path.startswith(root + os.sep)


def within(path, root):
    """Whether path is root or lies below it, a root not created yet compared folded below its deepest existing
    directory (ifs_paths.within_root): where the volume folds case, a path in another case creates that very root.
    An answer that cannot be had folds, since a match denies (fail closed)."""
    return load_paths().within_root(path, root, unknown_folds=True)


def project_repo(abspath, state):
    """The project repository holding abspath: an enrolled repo, else (skill mode only) the nearest
    git work tree outside the exemptions."""
    for repo in sorted(state.get("repos", []), key=len, reverse=True):
        if under(abspath, repo):
            return repo
    return None if PLUGIN_MODE["on"] else git_tree(abspath)


def git_tree(abspath):
    """The nearest enclosing git work tree of abspath, unless it is an exempt root."""
    probe = abspath
    while not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            return None
        probe = parent
    probe = probe if os.path.isdir(probe) else os.path.dirname(probe)
    while True:
        if os.path.exists(os.path.join(probe, ".git")):
            return None if probe in roots()["exempt"] else probe
        parent = os.path.dirname(probe)
        if parent == probe:
            return None
        probe = parent


def plugin_trees():
    """The installed plugin trees (TM-40): the plugin root this script runs from (both modes) and, in plugin
    mode, the parent of --skills-dir when it is a plugin root. A root holding the manifest is protected whole;
    the gate's own root without one keeps its component directories protected; a bare skills directory (not
    inside a plugin root) adds nothing beyond its rules files."""
    trees, plugin_root, skills_dir = [], roots()["plugin_root"], roots()["skills_dir"]
    for root in (plugin_root, os.path.dirname(skills_dir) if skills_dir else ""):
        if not root or root in trees:
            continue
        if os.path.isfile(os.path.join(root, PLUGIN_MANIFEST)):
            trees.append(root)
        elif root == plugin_root:
            trees.extend(ondisk(os.path.join(root, d)) for d in PLUGIN_DIRS)
    return trees


def protected_dirs():
    """The directories no tool call writes into while the gate is registered: the gate's state, code and hook
    registrations, setup's state, the other hooks' state, the dependency audit's and the IaC scan's directories (the
    write roots), and the installed plugin trees."""
    r = roots()
    return [r["state_dir"], r["gate_dir"], r["hooks_dir"], r["setup_dir"]] + r["write_roots"] + plugin_trees()


def protected_roots():
    r = roots()
    return protected_dirs() + sorted(glob.glob(os.path.join(glob.escape(r["skills_root"]), "*", "gate_rules.json")))


def gated(abspath, rules, state, explicit=True):
    """Return a denial reason when abspath may not be written now, else None.

    `explicit` is false for the synthetic 'somewhere under the working directory' target of formatters,
    git and inline code: such a target is checked as a location, not as a directory being replaced."""
    r = roots()
    # within, not under: a protected directory not created yet (the advisory cache before the first refresh) keeps
    # the spelling given, and where the volume folds case a path in another case would create it.
    if r["protected_re"].search(abspath) or any(within(abspath, root) for root in protected_dirs()) or (
            r["skills_dir"] and re.match(r"^%s%s%s+%sgate_rules\.json$" % (
                re.escape(r["skills_dir"]), SEP, NOT_SEP, SEP), abspath)):
        return (f"spec-approval-gate (K22): '{abspath}' is the approval gate's own state, code or rules, the "
                "plugin's other hook state (reviewer registrations, review snapshots, activation records, the "
                "timing log), the dependency audit's advisory cache or build output (which only the audit's own "
                "commands write) or a file of the installed plugin, which are never written while the gate is "
                "registered. Ask the user to change it in a session without the implementing skills; for the "
                "advisory data, run the audit's own command instead (core/scripts/dependency-audit.py refresh, "
                "check or audit).")
    if explicit:
        for root in protected_roots():
            if root != abspath and within(root, abspath):  # a directory above a root, in any case it folds to
                return (f"spec-approval-gate (K22): '{abspath}' contains the approval gate's state, code or "
                        "rules; removing, moving or replacing the directory is not allowed while the gate "
                        "is registered.")
        for repo in state.get("repos", []):
            if under(repo, abspath) and repo != abspath:
                return (f"spec-approval-gate (K22): '{abspath}' contains the gated project {repo}; a write "
                        "to the whole directory is not allowed while the gate is registered.")
    else:
        # A write somewhere under abspath (a formatter's directory, an archive's destination, inline code's working
        # directory) can reach every project below it, so above a project whose plan is not approved it is denied
        # like a write into that project. Above approved projects only, guard_ask and tree_guard_ask decide.
        for repo in state.get("repos", []):
            if repo != abspath and within(repo, abspath):
                approved, why_not = approval_status(repo, state)
                if not approved:
                    return (f"spec-approval-gate (K22): the command writes anywhere under '{abspath}', which holds "
                            f"the gated project {repo}, and {why_not}. Run it inside a directory of the project "
                            "that is writable now (ai-planning/), or once the plan is approved.")
    if user_guarded(abspath, explicit) and not any_approved(state):
        return (f"spec-approval-gate (K22): '{abspath}' is (or holds) the user's Claude settings or hooks, which "
                "can switch the approval gate off, so it stays read-only until a plan is approved. Other files in "
                f"{CONFIG_DIR} stay writable.")
    # Once some plan is approved the user's settings ask (guard_ask) rather than deny, but the file may also lie in
    # a project whose plan is not approved (a settings.json symlinked into it): the project's checks below still
    # judge it, so an approval in one repository never turns another's denial into a question.
    linked = guard_files_repo(abspath, state)
    repo = linked or project_repo(abspath, state)
    if repo is None:
        return None
    rel = ".claude/settings (through a symlink)" if linked else "." if abspath == repo else \
        rel_to(abspath, repo)
    if linked or guard_rel(rel, repo):
        approved, why_not = approval_status(repo, state)
        if approved:
            return None  # guard_ask() asks instead
        return (f"spec-approval-gate (K22): '{rel}' in {repo} can switch the approval gate off (project "
                f"settings or hooks), so it stays read-only until the plan is approved, and {why_not}. "
                "Other files under .claude/ stay writable.")
    folds = name_folds(repo) is True  # a planning directory spelled in another case is the one the skill reads
    for prefix in rules["writable_before_approval"]:
        bare = prefix.rstrip("/")
        named, bare = (rel.casefold(), bare.casefold()) if folds else (rel, bare)
        if named == bare or named.startswith(bare + "/"):
            if git_metadata(rel, folds or WINDOWS) and not approval_status(repo, state)[0]:
                # git's read commands obey a repository's own configuration (core.fsmonitor, core.pager, diff and
                # textconv drivers run programs), so a .git written in a planning folder would make a later
                # `git status` there run what the model chose.
                return (f"spec-approval-gate (K22): '{rel}' in {repo} is git repository metadata (a .git "
                        "component), whose configuration git's read commands run programs from; it stays "
                        "read-only until the plan is approved.")
            parts, depth = rel.split("/"), len(bare.split("/"))
            control = git_control_entries(parts[depth:], folds or WINDOWS)
            if control and not approval_status(repo, state)[0]:
                # A directory holding HEAD beside objects/ and refs/ is a repository to git's discovery with no .git
                # in sight (holds_repository), and its config runs programs once a later git command reaches it. A
                # layout can be built one file at a time in any order, so before approval every control name is
                # refused, wherever it lies under the planning folder.
                return (f"spec-approval-gate (K22): '{rel}' in {repo} names a git control entry ('{control[0][1]}'; "
                        f"{GIT_CONTROL_NAMES}), from which git takes a directory for a bare repository whose "
                        "configuration its read commands run programs from; it stays read-only until the plan is "
                        "approved. Name planning files otherwise (head.md, a refs-notes/ folder).")
            for index, name in control:
                where = os.path.join(repo, *parts[:depth + index])  # the directory holding the control entry
                if bare_layout(where, adding=name, folds=folds or WINDOWS):
                    # After approval only the write that completes a layout, or adds to one, is refused: a planning
                    # folder named refs/ or a file named config elsewhere is the project's business.
                    return (f"spec-approval-gate (K22): writing '{rel}' in {repo} makes "
                            f"'{rel_to(where, repo)}' a bare repository as git's discovery recognises one (HEAD "
                            "beside objects/ and refs/, or beside commondir), or adds to one, and git run there or "
                            "below would obey its configuration. The planning folders never hold a repository git "
                            "discovers; lay a test repository out elsewhere in the project.")
            if hard_linked(abspath) and not approval_status(repo, state)[0]:
                # realpath() sees through symlinks, not hard links: this name may be another project file.
                return (f"spec-approval-gate (K22): '{rel}' in {repo} is a hard-linked file, so writing it may "
                        "change another file of the project; it stays read-only until the plan is approved.")
            return None
    approved, why_not = approval_status(repo, state)
    if approved:
        return None
    return (f"spec-approval-gate (K22): '{rel}' in {repo} is outside "
            f"{', '.join(rules['writable_before_approval'])} and {why_not}. Write or finish the plan in "
            f"{os.path.join(repo, 'ai-planning')}/<slug>.plan, present it with its path, and ask the user "
            "in plain text (not AskUserQuestion) to reply 'approve'. Only that reply unlocks the project; "
            "never route the change through another tool or the shell.")


def git_metadata(rel, folds):
    """Whether a "/"-separated relative path has a .git component (in any letter case where names fold)."""
    return any((part.casefold() if folds else part) == ".git" for part in rel.split("/"))


# The entries of a git directory that make git take it for a repository or that git reads from one: a HEAD file with
# objects/ and refs/ (or a commondir file naming where they are) is a repository to git's discovery, and config,
# hooks/, info/, packed-refs and worktrees/ are read from it. The files count as the last component of a path, the
# directories as any component.
GIT_CONTROL_FILES = ("HEAD", "config", "packed-refs", "commondir")
GIT_CONTROL_DIRS = ("objects", "refs", "hooks", "info", "worktrees")
GIT_CONTROL_NAMES = ", ".join(GIT_CONTROL_FILES + tuple(d + "/" for d in GIT_CONTROL_DIRS))


def control_key(component, folds):
    """A path component as it is compared with git's control names: as Windows opens it there (windows_name), folded
    where the directory folds case, else exactly."""
    return windows_name(component) if WINDOWS else component.casefold() if folds else component


def git_control_entries(parts, folds):
    """The git control entries among the components of a path below a planning prefix, as (index, control name):
    a control directory at any position, a control file as the last component. Names match exactly, in any case
    where names fold (and as windows_name reads them on Windows): head.md and refs-notes/ are not control names."""
    names = {control_key(n, folds): n for n in GIT_CONTROL_FILES + GIT_CONTROL_DIRS}
    found = []
    for index, part in enumerate(parts):
        name = names.get(control_key(part, folds))
        if name in GIT_CONTROL_DIRS or (name in GIT_CONTROL_FILES and index == len(parts) - 1):
            found.append((index, name))
    return found


def user_guarded(abspath, explicit=True):
    """Whether abspath is the user's Claude settings or hooks, or (an explicit target) a directory holding
    them."""
    r = roots()
    return guard_match(r["user_guard_re"], abspath, r["config_folds"]) or \
        (explicit and under(r["config_dir"], abspath)) or behind_link(abspath, r["config_dir"])


def behind_link(abspath, base):
    """Whether abspath is where <base>/settings.json, settings.local.json, hooks/ or <base> itself really live
    when they are symlinks (a dotfiles checkout): abspath is already resolved, so the name it was reached by
    is gone, and the file is guarded by its identity instead."""
    for name in ("settings.json", "settings.local.json"):
        named = os.path.join(base, name)
        real = ondisk(os.path.realpath(named))
        if through_link(named, real) and abspath == real:
            return True
    hooks = os.path.join(base, "hooks")
    real = ondisk(os.path.realpath(hooks))
    base_real = ondisk(os.path.realpath(base))
    return (through_link(hooks, real) and under(abspath, real)) or (base_real != base and abspath == base_real)


def through_link(named, real):
    """Whether the name reaches real through a symlink or junction, in its last component or in a directory above it
    (base itself: <repo>/.claude linked to a folder outside the repository). ondisk() alone does not tell, since where
    it asks the kernel for a folding directory's spelling it returns the path the link leads to; realpath() of a name
    whose directories are already resolved returns that name unless something on the way is a link."""
    return real != ondisk(named) or os.path.realpath(named) != named


def guard_files_repo(abspath, state):
    """The registered repository whose .claude/ settings or hooks abspath really is (through a symlink that
    leads out of the repository), or None."""
    for repo in state.get("repos", []):
        if behind_link(abspath, os.path.join(repo, ".claude")):
            return repo
    return None


def any_approved(state):
    return any(approval_status(repo, state)[0] for repo in list(state.get("repos", [])))


def hard_linked(abspath):
    try:
        st = os.stat(abspath)
    except OSError:
        return False
    return not os.path.isdir(abspath) and st.st_nlink > 1


def guard_ask(abspath, state, explicit=True):
    """After approval, a write to a project's gate-relevant .claude/ files, or to the user's Claude settings
    or hooks, asks: return the reason, or None. explicit: as for gated (a directory holding the user's Claude
    configuration counts only for a path the command names; tree_guard_ask judges a tree target there)."""
    if user_guarded(abspath, explicit):
        return (f"spec-approval-gate (K22): '{abspath}' is (or holds) the user's Claude settings or hooks, which "
                "can switch the approval gate off. Approve only if you asked for this change.")
    linked = guard_files_repo(abspath, state)
    repo = linked or project_repo(abspath, state)
    if repo is None:
        return None
    rel = ".claude/settings (through a symlink)" if linked else "." if abspath == repo else \
        rel_to(abspath, repo)
    if not linked and not guard_rel(rel, repo):
        return None
    return (f"spec-approval-gate (K22): '{rel}' in {repo} holds project settings or hooks that can switch "
            "the approval gate off. Approve only if you asked for this change.")


# Programs whose tree target creates whatever paths their input names (an archive's members, a diff's files), so the
# tree may come to hold a project's or the user's settings or hooks that are not there yet. Inline interpreter code
# whose written paths are computed rather than spelled in its text (inline_computes_paths) counts the same way.
INPUT_NAMED_WRITERS = {"tar", "bsdtar", "unzip", "patch"}
# The git subcommands among ps_tables.json native.git work_tree_writers that write tracked files back across the work
# tree without naming them (a checkout, a merge, a reset, a stash), or remove or move them, and git's two that apply a
# patch, whose files come from the input. The other work-tree writers write .git and the index (add, commit,
# update-index), or new paths of their own (clone, worktree, init, format-patch), which are judged where they write.
GIT_TREE_REWRITERS = {"checkout", "checkout--worker", "checkout-index", "switch", "restore", "reset", "merge",
                      "merge-recursive", "merge-recursive-ours", "merge-recursive-theirs", "merge-subtree", "pull",
                      "rebase", "cherry-pick", "revert", "stash", "clean", "mv", "rm", "read-tree", "sparse-checkout",
                      "submodule", "rerere", "bisect"}
GIT_INPUT_WRITERS = {"apply", "am"}
# The git work-tree rewriters that can move the work tree to another revision, whose tree may hold guarded files the
# current one neither tracks nor has on disk (a branch carrying .claude/settings.json): git_revisions. pull merges or
# rebases onto what it fetches, restore writes the revision its --source names.
GIT_REVISION_WRITERS = {"checkout", "switch", "merge", "rebase", "reset", "pull", "restore"}
# The options of checkout and switch whose value names a branch to create, not a revision to move to.
GIT_NEW_BRANCH_OPTIONS = {"checkout": {"-b", "-B", "--orphan"},
                          "switch": {"-c", "-C", "--create", "--force-create", "--orphan"}}


def tree_writer(words):
    """How a command's tree targets are judged against guarded directories above them (tree_guard_ask), as
    (judged, creates, tracked): git judges only a subcommand of GIT_TREE_REWRITERS (tracked: the index counts; a
    checkout of another revision is tree_revision's) or GIT_INPUT_WRITERS (creates); INPUT_NAMED_WRITERS create,
    and so does an interpreter whose inline code computes the paths it writes, is not in its words (a
    here-document, standard input) or is followed by a program read from standard input (python3 -i); every other
    program is judged by what is on disk. The targets of uv run's own layer (its environment, uv_targets) are uv's,
    not those of the command it runs."""
    real = words if words and program_name(words[0]) == "uv" else program_words(words) if words else []
    prog = program_name(real[0]) if real else ""
    if prog == "git":
        sub = git_split(real[1:])[1]
        return sub in GIT_TREE_REWRITERS | GIT_INPUT_WRITERS, sub in GIT_INPUT_WRITERS, sub in GIT_TREE_REWRITERS
    if is_interpreter(prog):
        # The code is not among the words (None: a script, standard input), computes its paths, or comes from standard
        # input after the code the words hold (python3 -i -c pass < x.py, ruby -r /dev/stdin -e 1).
        code = inline_code(prog, real[1:])
        creates = code is None or inline_computes_paths(code) or interpreter_stdin(prog, real[1:]) == "explicit"
        return True, creates, False
    if (prog == "uv" and uv_installs_into_directory(real[1:])) or \
            (prog in {"pip", "pip3"} and pip_install_dirs(real[1:], non_options(real[1:]))):
        return True, True, False
    return True, prog in INPUT_NAMED_WRITERS, False


def tree_revision(words, cwd):
    """For tree_guard_ask's revision: the Revision a git checkout, switch, merge, rebase, reset, pull or restore may
    move the work tree to (git_revisions), else None. An environment assignment of a GIT_ variable before git
    (GIT_DIR=x git checkout b) leaves the revision's repository unknown, so its names cannot be listed."""
    real = program_words(words) if words else []
    if not real or program_name(real[0]) != "git":
        return None
    args = [literal(w) for w in real[1:]]
    if git_split(args)[1] not in GIT_REVISION_WRITERS:
        return None
    found = git_revisions(args, cwd)
    lead = [literal(w) for w in words[:len(words) - len(real)]]
    if found and any(re.match(r"GIT_\w*=", w) for w in lead):
        return Revision(found.top, None)
    return found


# Where a git command may move the work tree: top, the top of its work tree; revisions, the names to list there
# (revision_brings_claude), or None when they cannot be read off the command (pull fetches first, an option that
# leads git to another repository, a HEAD that cannot be read): an unknown counts as bringing .claude/, the rule for
# every unknown.
Revision = collections.namedtuple("Revision", "top revisions")


def git_revisions(args, cwd):
    """The Revision a git checkout, switch, merge, rebase, reset, pull or restore (args: git's words after the program)
    may move the work tree to, other than the one checked out, or None when it stays there. merge and rebase with no
    operand take the upstream (@{upstream}); pull fetches before it merges, so what it moves to is not known before it
    runs, except for `git pull . BRANCH...`, which fetches nothing; restore moves only with --source (restore_source);
    the others with an operand before `--` that is neither the current revision (HEAD, @, the branch HEAD names, a
    prefix of a detached HEAD's commit) nor, for checkout and reset, a path on disk that no branch is named after; `-`
    is the previous branch (@{-1}). An option's value counts as an operand (checkout -b NAME moves, as far as a
    project with .claude/ is concerned), but a new branch's name (GIT_NEW_BRANCH_OPTIONS) is not a revision to list.
    A HEAD that cannot be read makes every operand another revision (each is still listed), and --git-dir,
    --work-tree or -c before the subcommand make the revisions unknown, since the gate cannot tell which repository
    git reads: all err towards one."""
    options, i = git_global_options(args)
    where, git_dir, work = git_directories(options)
    rest = args[i:]
    if not rest:
        return None
    sub, words = rest[0], before_separator(rest[1:])
    known = git_dir is None and work is None and all(name == "-C" for name, _value, _joined in options)
    try:
        here = resolve_shell(where or ".", cwd)
        top = work_tree_root(here)
    except ValueError:
        here = top = None
        known = False
    if sub == "pull":
        local = len(words) >= 2 and words[0] == "." and not any(w.startswith("-") for w in words)
        return Revision(top, [w.lstrip("+").partition(":")[0] for w in words[1:]] if local and known else None)
    if sub == "restore":
        given, source = restore_source(words)
        if not given:
            return None
        if source is None:
            return Revision(top, None)
        operands = [(source, False)]
    else:
        new = GIT_NEW_BRANCH_OPTIONS.get(sub, set())
        operands = [("@{-1}" if w == "-" else w, k > 0 and words[k - 1] in new) for k, w in enumerate(words)
                    if w == "-" or not w.startswith("-")]
        if not operands:
            return Revision(top, ["@{upstream}"] if known else None) if sub in {"merge", "rebase"} else None
    try:
        head, gitdir = git_head(top)
    except (OSError, ValueError, TypeError):
        # Every operand is another revision then; git still says whether each holds .claude/ (a name it cannot
        # resolve there is unknown, which asks).
        return Revision(top, [name for name, created in operands if not created] if known else None)
    current = {"HEAD", "@"}
    branch = head[len("ref: refs/heads/"):] if head.startswith("ref: refs/heads/") else None
    if branch:
        current |= {branch, "heads/" + branch, "refs/heads/" + branch}
    other = []
    for operand, created in operands:
        if operand in current or (not branch and len(operand) >= 4 and head.startswith(operand)):
            continue
        if sub in {"checkout", "reset"} and os.path.lexists(os.path.join(here, operand)) and \
                not os.path.lexists(os.path.join(gitdir, "refs", "heads", operand)):
            continue
        other.append((operand, created))
    if not other:
        return None
    return Revision(top, [name for name, created in other if not created] if known else None)


def git_head(top):
    """(the text of HEAD, the git directory) of the work tree or bare repository at top: a linked worktree's or a
    submodule's .git file names its git directory (gitdir: PATH). OSError when HEAD cannot be read."""
    gitdir = os.path.join(top, ".git")
    if os.path.isfile(gitdir):
        with open(gitdir, encoding="utf-8") as fh:
            pointed = fh.read().strip().partition("gitdir:")[2].strip()
        gitdir = pointed if os.path.isabs(pointed) else os.path.join(top, pointed)
    elif not os.path.isdir(gitdir):
        gitdir = top  # a bare repository
    with open(os.path.join(gitdir, "HEAD"), encoding="utf-8") as fh:
        return fh.read().strip(), gitdir


def restore_source(words):
    """(whether git restore's words name a source, the revision they name or None when it cannot be read): the last
    -s REV, -sREV, --source REV or --source=REV (also abbreviated, --so, as parse-options takes an unambiguous prefix;
    --no-source clears it). A cluster holding s after other letters (-Ws REV) names one the gate does not read."""
    given, source = False, None
    for k, word in enumerate(words):
        name, eq, value = word.partition("=")
        nxt = words[k + 1] if k + 1 < len(words) else None
        if word.startswith("--"):
            if name == "--no-source":
                given, source = False, None
            elif len(name) >= 4 and "--source".startswith(name):
                given, source = True, (value if eq else nxt)
        elif word.startswith("-") and len(word) > 1:
            if word.startswith("-s"):
                given, source = True, (word[2:] or nxt)
            elif "s" in word[1:]:
                given, source = True, None
    if source is not None and (not source or source.startswith("-")):
        source = None
    return given, source


# The bound of one listing of a revision's names (revision_entries): git ls-tree reads one tree object, so a run that
# takes longer, fails or prints more is treated as unknown, which asks.
REVISION_LIST_SECONDS = 5
REVISION_LIST_LIMIT = 1024 * 1024
_REVISION_ENTRIES = {}


def revision_brings_claude(repo, revision):
    """Whether moving the work tree to `revision` (a Revision) may bring a .claude entry into the project at repo,
    which has none on disk: one of its revisions holds .claude (in any case where the project folds case) at the
    project's place in the tree, or they cannot be listed (revisions None, a name git cannot resolve, a failed or
    timed-out listing, a project outside the work tree): an unknown answer brings one."""
    if revision.revisions is None or revision.top is None:
        return True
    rel = os.path.relpath(repo, revision.top)
    if rel.startswith(os.pardir):
        return True
    rel = "" if rel == os.curdir else rel.replace(os.sep, "/")
    folds = name_folds(repo) is not False
    for name in revision.revisions:
        entries = revision_entries(revision.top, name, rel)
        if entries is None:
            return True
        if any(entry == ".claude" or (folds and entry.casefold() == ".claude") for entry in entries):
            return True
    return False


def revision_entries(top, name, rel):
    """The names of the entries of directory rel (relative to the top of the tree, "" for the top) in revision `name`
    of the repository whose work tree is at top, as git ls-tree reads them, or None when they cannot be read: a name
    that looks like an option or holds NUL, git not found or not trusted (core/platform commands.resolve: a PATH
    directory, never the work tree), a run that fails, exceeds REVISION_LIST_SECONDS or prints more than
    REVISION_LIST_LIMIT. git runs read-only in an environment built from nothing (childenv), so no GIT_DIR or
    GIT_CONFIG_* of the session redirects it; core.fsmonitor is off, as the plugin's other git calls set it."""
    key = (top, name, rel)
    if key in _REVISION_ENTRIES:
        return _REVISION_ENTRIES[key]
    entries = None
    if name and not name.startswith("-") and "\0" not in name:
        try:
            import tempfile
            commands = platform("commands")
            tool = commands.resolve("git", commands.path_entries(os.environ.get("PATH", ""))[0], repo=top, cwd=top)
            env = platform("childenv").build("git", [os.path.dirname(tool.path)], tempfile.gettempdir())
            argv = commands.argv(tool, ["-c", "core.fsmonitor=false", "ls-tree", "-z", "--name-only", "--full-tree",
                                        name, "--", *([rel + "/"] if rel else [])])
            outcome = platform("process").run(argv, top, env, REVISION_LIST_SECONDS,
                                              output_limit=REVISION_LIST_LIMIT)
            if outcome.status == "exited" and outcome.returncode == 0:
                entries = [entry.rpartition("/")[2] for entry in
                           outcome.stdout.decode("utf-8", "surrogateescape").split("\0") if entry]
        except (OSError, ValueError, ImportError):
            entries = None
    _REVISION_ENTRIES[key] = entries
    return entries


def tree_guard_ask(abspath, state, creates=False, tracked=False, revision=False):
    """After approval, the reason a write that reaches every path under the directory abspath asks, or None: a tree
    target (a formatter's directory, a git work tree, an archive's destination) or a directory the command names
    (rm -r, find -delete) at or above the user's Claude configuration directory or a project's .claude/ that holds
    settings or hooks on disk (guard_files_present). tracked: a guarded path the project's git index tracks counts too
    (index_tracks_guarded), for git checkout, reset --hard, restore, stash pop, merge, pull and switch, which write
    tracked files back without naming them; which ones a command touches is not predicted. creates: the program writes
    the paths its input names, which may be guarded ones not there yet, so the directory being at or above a guarded
    one is enough. revision: git moves the work tree to another revision (a Revision, git_revisions), whose tree may
    hold guarded files the current one does not, so a project with a .claude/ entry at all counts, and one without it
    when the revision brings .claude/ itself (revision_brings_claude: git ls-tree of the revision, an unknown answer
    brings one). A target inside a guarded path is guard_ask's."""
    r = roots()
    if under(r["config_dir"], abspath) and (creates or guard_files_present(r["config_dir"], user=True)):
        return (f"spec-approval-gate (K22): the command writes anywhere under '{abspath}', which holds the user's "
                "Claude settings or hooks; they can switch the approval gate off. Approve only if you asked for "
                "this change.")
    home = project_repo(abspath, state)
    for repo in dict.fromkeys(list(state.get("repos", [])) + ([home] if home else [])):
        if not under(os.path.join(repo, ".claude"), abspath):
            continue
        if creates or guard_files_present(repo) or (tracked and index_tracks_guarded(repo)) or \
                (revision and (os.path.lexists(os.path.join(repo, ".claude")) or
                               revision_brings_claude(repo, revision))):
            return (f"spec-approval-gate (K22): the command writes anywhere under '{abspath}', which holds the project "
                    f"settings or hooks of {repo} (.claude/settings.json, settings.local.json or hooks/, on disk or "
                    "tracked by git); they can switch the approval gate off. Approve only if you asked for this "
                    "change.")
    return None


def guard_files_present(base, user=False):
    """Whether a guarded path exists under base: for the user's configuration directory (user) its settings.json,
    settings.local.json or hooks; for a project repository its .claude/ settings or hooks (GUARD_FILES_RE), in any
    letter case where the directory folds (guard_match), since Claude Code reads the entry the lookup finds. A
    directory that cannot be listed counts as holding one (fail closed)."""
    try:
        if user:
            folds = roots()["config_folds"]
            return any(guard_match(roots()["user_guard_re"], os.path.join(base, entry), folds)
                       for entry in os.listdir(base))
        folds = name_folds(base)
        for top in os.listdir(base):
            if not guard_match(GUARD_FILES_RE, top, folds):
                continue
            inner = os.path.join(base, top)
            if not os.path.isdir(inner):
                return True  # a .claude that is not a directory (a file, a dangling link): not what it seems
            if any(guard_match(GUARD_FILES_RE, f"{top}/{entry}", folds) for entry in os.listdir(inner)):
                return True
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return False


INDEX_LIMIT = 64 * 1024 * 1024  # a larger git index is not read: it counts as tracking a guarded path


def git_index_file(top):
    """The index file of the work tree at top: <top>/.git/index, or for a linked worktree or a separate git
    directory the index of the directory its .git file names (gitdir: <path>). None when top has no .git."""
    dot_git = os.path.join(top, ".git")
    if os.path.isdir(dot_git):
        return os.path.join(dot_git, "index")
    if not os.path.isfile(dot_git):
        return None
    with open(dot_git, encoding="utf-8", errors="replace") as fh:
        line = fh.readline().strip()
    if not line.startswith("gitdir:"):
        raise ValueError(f"{dot_git} names no git directory")
    gitdir = line[len("gitdir:"):].strip()
    return os.path.join(gitdir if os.path.isabs(gitdir) else os.path.join(top, gitdir), "index")


def index_tracks_guarded(top):
    """Whether the git index of the work tree at top tracks a project settings or hooks path (GUARD_FILES_RE, in
    any letter case where the work tree folds), read from the index file itself (git_index_paths): running git here
    would obey the repository's own configuration (core.fsmonitor runs a program), which the session can write. No
    .git or no index (nothing committed or staged yet): False. A version 2 or 3 index whose bytes hold no .claude in
    any case: False without parsing it (git would refuse a damaged one). Otherwise an index that cannot be read or
    parsed, or one that keeps its entries in another file (a split index), counts as tracking one (fail closed)."""
    try:
        path = git_index_file(top)
        if path is None:
            return False
        with open(path, "rb") as fh:
            data = fh.read(INDEX_LIMIT + 1)
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True
    if len(data) > INDEX_LIMIT:
        return True
    folds = name_folds(top)
    if data[:4] == b"DIRC" and data[4:8] in (b"\x00\x00\x00\x02", b"\x00\x00\x00\x03") and b"link" not in data and \
            not re.search(rb"(?i)\.claude", data):
        return False  # versions 2 and 3 hold every path whole: one without .claude (and not split) tracks none
    paths = git_index_paths(data)
    if paths is None:
        return True
    return any(guard_match(GUARD_FILES_RE, p.rstrip("/"), folds) for p in paths)


def git_index_paths(data):
    """The paths a git index file (versions 2 to 4) lists, as text, or None when it is not one this reads: a bad
    signature or version, entries that do not parse with SHA-1 or SHA-256 object names, or a split index (the link
    extension), whose entries live in a shared index file. A sparse index lists a directory it collapses with a
    trailing "/"."""
    if len(data) < 12 or data[:4] != b"DIRC":
        return None
    version, count = int.from_bytes(data[4:8], "big"), int.from_bytes(data[8:12], "big")
    if version not in (2, 3, 4):
        return None
    for hash_len in (20, 32):
        paths = _index_entries(data, version, count, hash_len)
        if paths is not None:
            return paths
    return None


def _index_entries(data, version, count, hash_len):
    """git_index_paths for one object-name length: the paths, or None when the entries and extensions do not end
    exactly at the trailing checksum."""
    pos, paths, previous = 12, [], b""
    fixed = 40 + hash_len  # ctime, mtime, dev, ino, mode, uid, gid, size, then the object name
    try:
        for _ in range(count):
            start = pos
            flags = int.from_bytes(data[pos + fixed:pos + fixed + 2], "big")
            pos += fixed + 2
            if flags & 0x4000:
                if version < 3:
                    return None
                pos += 2
            if version == 4:
                strip, shift = 0, 0
                byte = data[pos]
                pos += 1
                strip = byte & 0x7F
                while byte & 0x80:  # git's offset varint: each continuation byte adds one before shifting
                    byte = data[pos]
                    pos += 1
                    strip = ((strip + 1) << 7) | (byte & 0x7F)
                    shift += 1
                    if shift > 4:
                        return None
                end = data.index(b"\x00", pos)
                if strip > len(previous):
                    return None
                name = previous[:len(previous) - strip] + data[pos:end]
                pos = end + 1
            else:
                end = data.index(b"\x00", pos)
                name = data[pos:end]
                if (flags & 0xFFF) != min(len(name), 0xFFF):
                    return None
                pos = start + ((end - start + 8) // 8) * 8  # 1 to 8 NULs pad each entry to a multiple of 8
            if pos > len(data) - hash_len:
                return None
            paths.append(name.decode("utf-8", "surrogateescape"))
            previous = name
        while pos < len(data) - hash_len:  # extensions: a 4-byte signature and a 4-byte size, then the data
            signature, size = data[pos:pos + 4], int.from_bytes(data[pos + 4:pos + 8], "big")
            if signature == b"link":
                return None
            pos += 8 + size
    except (IndexError, ValueError):
        return None
    return paths if pos == len(data) - hash_len else None


# -------------------------------------------------------------------------------------- subcommands

def skill_parts(invoked):
    """(namespace, name) of a Skill call's `skill` input, read by ifs_paths.skill_parts, the reading the dispatcher
    and the isolation hook share (whitespace and leading "/" dropped). When ifs_paths.py itself cannot load, a
    reading at least as wide (every Python whitespace character, U+FEFF and "/" stripped from both ends until
    none is left, then the parts) keeps an ungated skill from being refused for a module only the gated path
    needs, and still names a gated skill as gated."""
    try:
        return load_paths().skill_parts(invoked)
    except Exception:  # noqa: BLE001 - ifs_paths.py may be what failed
        text = invoked if isinstance(invoked, str) else ""
        while True:
            stripped = text.strip().strip("\ufeff/")
            if stripped == text:
                break
            text = stripped
        namespace, _, name = text.rpartition(":")
        return namespace.strip().strip("\ufeff"), name.strip().strip("\ufeff")


def cmd_activate(data, rules):
    """Plugin mode, PreToolUse on the Skill tool: starting a gated skill registers the repository."""
    tool_input = data.get("tool_input")
    activate(data, tool_input.get("skill") if isinstance(tool_input, dict) else None)


def activate(data, invoked):
    """Register the session's current repository when `invoked` names one of the plugin's gated skills
    (`<plugin>:<skill>`, or the bare skill name; read by ifs_paths.skill_parts, as the dispatcher and the
    isolation hook read it, so `/<skill>` and a padded name activate too). Returns the repository, or None. The
    repository is also recorded as one git -C may reach from outside it (state "activated_repos", git_homes), which
    a plan written into a repository does not do."""
    namespace, name = skill_parts(invoked)
    if name not in PLUGIN_MODE["skills"] or (namespace and namespace != PLUGIN_MODE["name"]):
        return None
    repo = git_tree(resolve(data.get("cwd") or os.getcwd(), os.getcwd()))
    with state_txn(data, write=True) as state:
        state.setdefault("active_skills", [])
        if name not in state["active_skills"]:
            state["active_skills"].append(name)
        if repo and repo not in state["repos"]:
            state["repos"].append(repo)
        state.setdefault("activated_repos", [])
        if repo and repo not in state["activated_repos"]:
            state["activated_repos"].append(repo)
    write_marker(data)  # a failure here refuses the skill (run_event): activation is always recorded
    return repo


def cmd_record(data, rules):
    prompt = (data.get("prompt") or "").strip()
    if PLUGIN_MODE["on"]:
        slash = re.match(r"/([\w.:-]+)", prompt)
        if slash:
            repo = activate(data, slash.group(1))
            if repo:
                say(f"[spec-approval-gate K22] {repo} is gated for this session: until its plan is "
                    "approved, only ai-planning/ and .claude/ may be written (not .claude/settings*.json "
                    "or .claude/hooks/).")
        if not session_active(data):
            return
    words = "|".join(re.escape(w) for w in rules["approval_words"])
    if not re.match(r"(?i)(%s)\b" % words, prompt):
        return
    # The whole reply must be the approval: a bare approval word, or one followed by the plan name, with at
    # most a closing full stop or exclamation mark. "approve? no" or "approved once tests pass" is a
    # conversation, not consent.
    grammar = re.fullmatch(r"(?i)(%s)(?:\s+([A-Za-z0-9][\w.-]*?))?\s*[.!]?" % words, prompt)
    if not grammar:
        say("[spec-approval-gate K22] The reply starts with an approval word but says more than "
            "'approve' or 'approve <plan name>', so nothing was approved. If the user meant to approve, ask "
            "them to reply exactly that; otherwise answer what they said.")
        return
    name = grammar.group(2) or ""
    name = name[:-5] if name.endswith(".plan") else name
    digest = hashlib.sha256(prompt.encode()).hexdigest()[:16]
    now = time.time()
    with state_txn(data, write=True) as state:
        # Several skills may register this hook, so one reply arrives several times within milliseconds.
        # A repeat of the same reply later (re-approving an amended plan) is a new reply.
        if any(d == digest and now - t < DUPLICATE_WINDOW_S for d, t in state["handled"]):
            return
        state["handled"] = [[d, t] for d, t in state["handled"] if now - t < DUPLICATE_WINDOW_S] + [[digest, now]]
        pending = []
        for repo in state["repos"]:
            plan = current_plan(repo, state)
            if plan and not approval_status(repo, state)[0]:
                pending.append((repo, plan))
        if name:
            named = [(r, p) for r, p in pending if name in {os.path.basename(p)[:-5], os.path.basename(r)}]
            if len(named) != 1:
                known = ", ".join(f"{os.path.basename(p)[:-5]} ({r})" for r, p in pending) or "none"
                say(f"[spec-approval-gate K22] '{name}' does not name exactly one plan awaiting approval "
                    f"(awaiting: {known}). Nothing was approved.")
                return
            pending = named
        elif len(pending) > 1:
            listing = "; ".join(f"{os.path.basename(p)} in {r}" for r, p in pending)
            say(f"[spec-approval-gate K22] Several plans await approval ({listing}). Nothing was "
                "approved: ask the user to reply 'approve <plan name>'.")
            return
        if not pending:
            say("[spec-approval-gate K22] Approval word received, but no ai-planning/*.plan awaits "
                "approval in this session (a plan becomes approvable when it is written or edited with "
                "Write/Edit here). Nothing was approved.")
            return
        repo, plan = pending[0]
        # One read: the Draft digest line is taken from the bytes whose sha256 is checked.
        text = None
        if os.path.isfile(plan):
            with open(plan, "rb") as fh:
                text = fh.read()
        if text is None or plan_sha256(text) != state["plans"][plan]["sha256"]:
            say(f"[spec-approval-gate K22] {rel_to(plan, repo)} changed since it was last written "
                "through Write/Edit, so the user has not seen this version. Nothing was approved: re-read "
                "it, present it again and ask.")
            return
        draft, refusal = bind_draft(repo, plan, text)
        if refusal:
            say(refusal)
            return
        state["approvals"][repo] = {"plan": plan, "sha256": state["plans"][plan]["sha256"]}
        state.get("revoked", {}).pop(repo, None)
        # Plain stdout on UserPromptSubmit is added to Claude's context.
        if not draft:
            say(f"[spec-approval-gate K22] Approved {rel_to(plan, repo)} (sha256 "
                f"{state['plans'][plan]['sha256'][:12]}) for {repo}. The plan is frozen from here: editing it, "
                "or writing a newer plan, revokes approval.")
            return
        state["approvals"][repo]["draft"] = draft
        say(f"[spec-approval-gate K22] Approved {rel_to(plan, repo)} (sha256 "
            f"{state['plans'][plan]['sha256'][:12]}) and its draft {rel_to(draft_dir(plan), repo)}/ "
            f"(digest sha256 {draft['digest'][:12]}, {len(draft['files'])} files) for {repo}. The plan and the "
            "draft are frozen from here: editing either, or writing a newer plan, revokes approval; copy each "
            "draft file to its path with Write or a plain cp.")


def cmd_guard_edit(data, rules):
    if PLUGIN_MODE["on"] and not session_active(data):
        return
    tool_input = data.get("tool_input") or {}
    path = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not path:
        if data.get("tool_name") in EDIT_TOOLS:
            emit_pre_tool("deny", "spec-approval-gate (K22): the edit names no file path, so it cannot be "
                                  "checked; retry with an explicit file_path.")
        return
    cwd = data.get("cwd") or os.getcwd()
    if WINDOWS and isinstance(path, str) and path.startswith("/") and not path.startswith("//"):
        # A file tool's "/x" is either Git Bash's mount (/c/x, /tmp) or the root of the current drive, depending on
        # how the tool reads it, so the file it writes is not known: refused rather than guessed.
        emit_pre_tool("deny", f"spec-approval-gate (K22): the gate cannot resolve '{path}' (a path starting with a "
                              "single / names a Git Bash mount or the root of the current drive), so the edit is "
                              "not allowed; name the file by its drive path (C:\\...).")
        return
    try:
        abspath, name = resolve(path, cwd), lexical(path, cwd)
    except ValueError as exc:  # winpaths.Unresolvable: a stream, short name, device or UNC spelling on Windows
        if getattr(exc, "resolved_remote", False):
            # A drive path whose link leads to a share or a device: denied where a write at the working directory
            # would be (before approval), asked otherwise, as the shell guard judges an unresolvable write.
            with state_txn(data, write=False) as state:
                reason = unapproved_at(cwd, rules, state)
            what = (f"'{path}' leads to a UNC share or a device path ({describe(exc)}), which the gate does not "
                    "compare with the projects")
            if reason:
                emit_pre_tool("deny", reason + f" ({what})")
            else:
                emit_pre_tool("ask", f"spec-approval-gate (K22): {what}. Approve only if you know where it writes.")
            return
        emit_pre_tool("deny", f"spec-approval-gate (K22): the gate cannot resolve '{path}' ({describe(exc)}), so "
                              "the edit is not allowed; name the file by its plain absolute path.")
        return
    with state_txn(data, write=True) as state:
        named = [n for n in anchored_names(path, cwd, state) if n not in (abspath, name)]
        reason = gated(abspath, rules, state) or lexical_guard(name, abspath, rules, state) or \
            next(filter(None, (lexical_guard(n, abspath, rules, state) for n in named)), None) or \
            draft_guard([abspath, name], state)
        ask = None if reason else (guard_ask(abspath, state) or (name != abspath and guard_ask(name, state)) or
                                   next(filter(None, (guard_ask(n, state) for n in named)), None))
        if not reason and is_plan(abspath):
            # An edit of a plan revokes its repository's approval now, not when PostToolUse records it: a
            # write running alongside the amendment must not pass under the approval it is ending.
            revoke(state, os.path.dirname(os.path.dirname(abspath)))
    if reason:
        emit_pre_tool("deny", reason)
    elif ask:
        emit_pre_tool("ask", ask)


def cmd_guard_bash(data, rules):
    if PLUGIN_MODE["on"] and not session_active(data):
        return
    command = (data.get("tool_input") or {}).get("command") or ""
    if not isinstance(command, str):
        raise ValueError("tool_input.command is not a string")
    cwd0 = data.get("cwd") or os.getcwd()
    denials, asks = [], []
    with state_txn(data, write=True) as state:
        unknown = list(dict.fromkeys([resolve(cwd0, os.getcwd())] + list(state["repos"])))
        side_rules = [r for r in rules["command_rules"] if r["decision"] == "write"]
        segments = list(analyse(command, cwd0, unknown_dirs=unknown, side_rules=side_rules,
                                git_homes=git_homes(unknown[0], state)))
        touches = touches_gate(command, segments)
        if touches:
            denials.append(touches)
        # A gated skill this session started whose rules file has gone (a plugin update, a file moved by hand)
        # is as unknown as a broken one.
        broken = list(rules.get("broken") or []) + [
            f"{os.path.join(PLUGIN_MODE['skills_dir'], s, 'gate_rules.json')} (missing)"
            for s in state.get("active_skills", []) if PLUGIN_MODE["on"] and s not in PLUGIN_MODE["skills"]]
        if broken:
            asks.append("spec-approval-gate (K22): a skill's gate rules file cannot be read ("
                        + "; ".join(broken) + "), so the gate cannot tell whether this command deploys, "
                        "changes live state or installs a dependency. Every shell command asks until the file is "
                        "fixed. Approve only if you know what this command does.")
        # A write that ends an approval (one into its draft, draft_guard) ends it for the whole command, not only for
        # the writes judged after it: when a pass ends an approval, the command is judged again from its first
        # segment without it, and every pass's denials stand (a drafted path outside the project is denied only
        # while the approval that binds it holds). A further pass happens only when the one before ended an approval,
        # so the loop ends; a command that ends none, every ordinary one, is judged once.
        while True:
            held = len(state["approvals"])
            found = judge_segments(segments, rules, state)
            denials += found[0]
            asks += found[1]
            if len(state["approvals"]) == held:
                break
    if denials:
        emit_pre_tool("deny", " | ".join(dict.fromkeys(denials)))
    elif asks:
        emit_pre_tool("ask", " | ".join(dict.fromkeys(asks)))


# ------------------------------------------------------------------------------------------- PowerShell
# A PowerShell tool call is parsed by PowerShell itself (core/gate/ps-ast.ps1, the command passed as data) and read
# against an allowlist (core/gate/ps_analysis.py, core/gate/ps_tables.json); both load only for such a call. The
# analysis's findings decide by severity, the commands it found are judged like a shell command's: their write paths
# as write targets, a native program's static command line through the Bash analysis and the command rules (a
# terraform apply asks from PowerShell as from Bash), an AWS cmdlet whose operation changes something as a live
# change, which asks before and after approval.

def ps_modules():
    """(ps_analysis, its checked tables), loaded once per process."""
    mod = gate_module("ps_analysis.py", "ifs_gate_ps_analysis")
    if "ps_tables" not in _LOADED:
        _LOADED["ps_tables"] = mod.load_tables(os.path.join(GATE_DIR, "ps_tables.json"))
    return mod, _LOADED["ps_tables"]


def ps_tree(command, mod):
    """The parser helper's tree for the command (ps_analysis.parse), parsed once by the engine the PowerShell tool
    runs (core/platform host tool_powershell: PowerShell 7 when it is at its fixed install location, else Windows
    PowerShell 5.1 from the system directory), because the two read different languages. The engine is never taken
    from PATH, but PATH is read: the tool starts the pwsh.exe PATH finds, so with PowerShell 7 that file must be the
    one at the install location, and with Windows PowerShell no pwsh.exe may be on PATH (ParseFailed otherwise,
    since the command would be read in a grammar other than the one that runs it). The engine must
    be a trusted file (owned by the user or an administrator and writable by no one else); one that is not is never
    replaced by the other edition, whose tree would describe a command other than the one that runs. It starts with
    an environment built from nothing in the gate's own directory, and the tree must come from the edition chosen.
    ParseFailed when there is no such engine; an error of the platform layer propagates."""
    host = platform("host")
    found = host.tool_powershell(host.detect().powershell)
    if found is None:
        raise mod.ParseFailed("no trusted PowerShell engine was found at its install location")
    edition, engine = found
    if not platform("ownership").trusted_file(engine):
        raise mod.ParseFailed(f"the PowerShell engine the PowerShell tool runs ({engine}) is not a trusted file, "
                              "owned by you or an administrator and writable by no one else")
    # The tool finds pwsh.exe as a program is found (PATH), the gate at its install location: they must be one file,
    # or the command would be read in a grammar other than the one that runs it.
    on_path = host.pwsh_on_path(os.environ.get("PATH", ""))
    if edition == "Core" and (on_path is None or not same_file(on_path, engine)):
        raise mod.ParseFailed(f"the PowerShell tool may run {on_path or 'Windows PowerShell'} (pwsh.exe on PATH), not "
                              f"the engine at its install location ({engine})")
    if edition != "Core" and on_path is not None:
        raise mod.ParseFailed(f"the PowerShell tool may run {on_path} (pwsh.exe on PATH), which is not at "
                              "PowerShell 7's install location, while the gate would read the command as Windows "
                              "PowerShell reads it")
    import tempfile
    env = platform("childenv").build("powershell", [os.path.dirname(engine)], tempfile.gettempdir())
    return mod.parse(command, os.path.join(GATE_DIR, "ps-ast.ps1"), engine, env, GATE_DIR, edition=edition)


def same_file(a, b):
    """Whether two paths name one file (os.path.samefile: device and file number); False when either cannot be
    read."""
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def ps_target(text, cwd):
    """A path a PowerShell command writes, as an absolute path for judge_segments, or UNRESOLVED with the reason. On
    Windows through winpaths as a native program sees it ("/x" is the current drive's root, which is refused); on
    another host "\\" is a separator, as PowerShell's FileSystem provider reads it there."""
    expanded = os.path.expanduser(text) if text.startswith("~") else text
    if WINDOWS:
        try:
            return winpaths().to_windows(expanded, resolve(cwd, cwd), None, native=True)
        except ValueError as exc:
            return UNRESOLVED + f"'{text}' ({describe(exc)})"
    expanded = expanded.replace("\\", "/")
    return expanded if os.path.isabs(expanded) else os.path.join(cwd, expanded)


def ps_context(mod, cwd):
    """The ps_analysis.Context of a call in cwd: a bare native name resolves through the absolute PATH entries to a
    trusted file outside the working directory and its git work tree (core/platform commands.resolve); a script
    argument is the plugin's own when it is a .py file directly in core/scripts/ or a skill's scripts/."""
    here = resolve(cwd, cwd)
    tree = git_tree(here)
    plugin = ondisk(os.path.realpath(PLUGIN_ROOT))

    commands = platform("commands")

    def resolve_native(name):
        # PowerShell's own search (its CommandSearcher and CommandPathSearch): every PATH entry, a relative one
        # resolved against the current location, directories in order and in each the patterns in order: the name
        # itself when it has an extension, name.ps1, name plus each PATHEXT extension, then the bare name. The first
        # file found is what runs, so a refused one is reported, never passed over for a later trusted one. An
        # entry's quotes are removed first (commands.path_entries, as Windows reads "C:\Program Files\X"), and only
        # then is a relative entry joined to the location, so a quoted absolute entry is searched where it points.
        entries, _skipped = commands.path_entries(os.environ.get("PATH", ""), absolute=False)
        dirs = [d if os.path.isabs(d) else os.path.join(here, d) for d in entries]
        names = [name] if os.path.splitext(name)[1] else []
        names.append(name + ".ps1")
        if WINDOWS:
            pathext = os.environ.get("PATHEXT") or ".COM;.EXE;.BAT;.CMD"
            names += [name + ext for ext in pathext.split(";") if ext.startswith(".")]
        names.append(name)
        found = commands.first_match(list(dict.fromkeys(names)), dirs)
        if found is None:
            return None
        # The file under its directory entry's own name: the search tries each name as built (PATHEXT spells
        # ".EXE"), and a volume that ignores case (NTFS, APFS by default) finds git.exe under git.EXE, which is a name
        # the search made, not the file's (the second Windows run, 2026-12-09,
        # TestNativeResolution.test_a_name_found_in_another_case_is_reported_as_the_file_is_named). Only the
        # last component is respelled (ondisk, from the realpath of its directory); the directories keep the PATH
        # entry's spelling, as before. A name that cannot be read is refused, as ondisk is everywhere (fail closed).
        try:
            leaf = os.path.basename(ondisk(os.path.join(os.path.realpath(os.path.dirname(found)),
                                                        os.path.basename(found))))
        except load_paths().PathUnknown as exc:
            return mod.Native(found, "other", f"the gate cannot read the name {found} has on disk ({exc})")
        found = os.path.join(os.path.dirname(found), leaf)
        suffix = os.path.splitext(found)[1].lower()
        kind = "script" if suffix == ".ps1" else "batch" if suffix in (".cmd", ".bat") else \
            "executable" if suffix in (".exe", ".com") or not WINDOWS else None
        if kind is None:
            return mod.Native(found, "other", "a file Windows starts through the program its extension is "
                                              "associated with")
        return mod.Native(found, kind, commands.trust_problem(found, repo=tree, cwd=here))

    def batch_problem(args):
        try:
            commands.check_batch_args(args)
        except OSError as exc:  # the layer's Refused
            return describe(exc)
        return None

    def plugin_script(text):
        target = ps_target(text, here)
        if target.startswith(UNRESOLVED):
            return False
        path = resolve(target, here)
        parent = os.path.dirname(path)
        return path.endswith(".py") and os.path.isfile(path) and (
            parent == os.path.join(plugin, "core", "scripts") or (
                os.path.basename(parent) == "scripts" and
                os.path.dirname(os.path.dirname(parent)) == os.path.join(plugin, "skills")))

    return mod.Context(windows=WINDOWS, resolve_native=resolve_native, plugin_script=plugin_script,
                       batch_problem=batch_problem)


def cmd_guard_powershell(data, rules):
    """PreToolUse PowerShell: the command parsed by the engine's own parser and judged against the allowlist.
    Severities (ps_analysis): a fatal finding (a parse error, no engine, a helper out of its bounds) and an opaque one
    (what runs cannot be seen) deny before approval, as a write at the working directory and its repository, and ask
    otherwise, since the command could hide a live change; a "pre" one (a command off the pre-approval list whose
    effects the gate does see) denies before approval only. Writes, native programs and AWS operations are then
    judged as for Bash, and the strictest outcome wins."""
    if PLUGIN_MODE["on"] and not session_active(data):
        return
    command = (data.get("tool_input") or {}).get("command") or ""
    if not isinstance(command, str):
        raise ValueError("tool_input.command is not a string")
    cwd0 = data.get("cwd") or os.getcwd()
    mod, tables = ps_modules()
    try:  # before the state lock: the engine's start takes longer than a decision
        analysis = mod.analyse(ps_tree(command, mod), tables, ps_context(mod, cwd0), source=command)
    except mod.ParseFailed as exc:  # nothing of the command is known: one fatal finding, judged below
        analysis = mod.Analysis([], [mod.Finding("fatal", describe(exc), "")], None)
    denials, asks = [], []
    with state_txn(data, write=True) as state, native_paths():
        here = resolve(cwd0, cwd0)
        unknown = list(dict.fromkeys([here] + list(state["repos"])))
        side_rules = [r for r in rules["command_rules"] if r["decision"] == "write"]
        segments = []
        for record in analysis.commands:
            targets = [ps_target(path, here) for path, _what in record.writes]
            if record.kind == "native" and record.argv is not None:
                # The Bash analysis reads the native command line for the command rules and its writes; its path
                # words are judged as a native program started by PowerShell gets them (native_paths): no MSYS
                # mount table, so "/x" is not resolved.
                line = " ".join(shlex.quote(w) for w in [record.name] + record.argv)
                segments += list(analyse(line, here, unknown_dirs=unknown, side_rules=side_rules,
                                         git_homes=git_homes(here, state)))
            if targets or record.kind != "native":
                segments.append(([record.name], targets, here))
            if record.live:
                asks.append(f"spec-approval-gate (K22): {record.live}. A live change asks first, before and after the "
                            "plan's approval. Approve only if you asked for this change.")
        touches = touches_gate(command, segments)
        if touches:
            denials.append(touches)
        broken = list(rules.get("broken") or []) + [
            f"{os.path.join(PLUGIN_MODE['skills_dir'], s, 'gate_rules.json')} (missing)"
            for s in state.get("active_skills", []) if PLUGIN_MODE["on"] and s not in PLUGIN_MODE["skills"]]
        if broken:
            asks.append("spec-approval-gate (K22): a skill's gate rules file cannot be read ("
                        + "; ".join(broken) + "), so the gate cannot tell whether this command deploys, "
                        "changes live state or installs a dependency. Every shell command asks until the file is "
                        "fixed. Approve only if you know what this command does.")
        # As in cmd_guard_bash: a pass that ends an approval is judged again without it, the findings included (the
        # approval they are judged against is the one that holds in that pass), and every pass's denials stand.
        while True:
            held = len(state["approvals"])
            found = ps_findings_verdict(analysis, here, rules, state)
            denials += found[0]
            asks += found[1]
            found = judge_segments(segments, rules, state, ask_unresolved=True)
            denials += found[0]
            asks += found[1]
            if len(state["approvals"]) == held:
                break
    if denials:
        emit_pre_tool("deny", " | ".join(dict.fromkeys(denials)))
    elif asks:
        emit_pre_tool("ask", " | ".join(dict.fromkeys(asks)))


def cmd_guard_mcp(data, rules):
    """PreToolUse for an MCP tool (mcp__<server>__<tool>) in a gated session. Its arguments are the server's own
    schema, so the gate cannot tell what the tool writes (a project file, a deployment) or whether it only reads:
    while the plan of the working directory's project, or of any project the session enrolled, is not approved it
    asks, naming the tool; after approval it decides nothing. It asks rather than denies (the user's decision,
    2026-12-08): many MCP tools only read, and the user sees the call before it runs."""
    if PLUGIN_MODE["on"] and not session_active(data):
        return
    tool = str(data.get("tool_name") or "an MCP tool")
    cwd = data.get("cwd") or os.getcwd()
    with state_txn(data, write=False) as state:
        pending = unapproved_at(cwd, rules, state) is not None or \
            any(not approval_status(repo, state)[0] for repo in list(state.get("repos", [])))
    if pending:
        emit_pre_tool("ask", f"spec-approval-gate (K22): {tool[:200]} is an MCP tool; the gate cannot see what it "
                             "writes or changes (a project file, a deployment), and the plan is not approved yet. "
                             "Approve only if you know what this call does.")


def ps_findings_verdict(analysis, here, rules, state):
    """(denials, asks) of the PowerShell analysis's findings against the approvals `state` holds now: fatal and
    opaque findings deny where a write at the working directory would be denied and ask otherwise; "pre" findings
    deny there and are silent otherwise."""
    denials, asks = [], []
    fatal = [f for f in analysis.findings if f.severity == "fatal"]
    unseen = [f for f in analysis.findings if f.severity == "opaque"]
    before = [f for f in analysis.findings if f.severity == "pre"]
    pending = unapproved_at(here, rules, state) if fatal or unseen or before else None
    if fatal:
        what = "; ".join(dict.fromkeys(f.construct for f in fatal))
        if pending:
            denials.append(pending + f" (the PowerShell command cannot be analysed ({what}), so it counts as a "
                                     "write at the working directory and its repository; run it as a Bash "
                                     "command, or split it into simpler commands)")
        else:
            asks.append(f"spec-approval-gate (K22): the PowerShell command cannot be analysed ({what}), so the "
                        "gate cannot tell what it writes or whether it changes something live (a deploy). "
                        "Approve only if you know what it runs.")
    if unseen:
        what = "; ".join(dict.fromkeys(f.construct for f in unseen))
        if pending:
            denials.append(pending + f" (the PowerShell command holds {what}, which the gate cannot see into, so "
                                     "it counts as a write at the working directory and its repository)")
        else:
            asks.append(f"spec-approval-gate (K22): the PowerShell command holds {what}, which the gate cannot see "
                        "into, so it could hide a write or a live change (a deploy). Approve only if you know "
                        "what it runs.")
    if before and pending:
        what = "; ".join(dict.fromkeys(f.construct for f in before))
        denials.append(pending + f" (the PowerShell command runs {what}; before approval only listing, reading, "
                                 "writing in the planning folders, git's read commands and the plugin's own "
                                 "scripts run)")
    return denials, asks


def unapproved_at(cwd, rules, state):
    """The denial for a write whose place is unknown, counted as a write at the working directory and at the
    repository holding it (an exempt working directory does not make `../x` exempt), or None."""
    here = resolve(cwd, cwd)
    home = project_repo(here, state)
    return gated(here, rules, state) or (home and gated(home, rules, state, explicit=False)) or \
        draft_guard([here], state, explicit=False)


def judge_segments(segments, rules, state, ask_unresolved=False):
    """(denials, asks) of every segment of a shell command, against the approvals `state` holds: the command rules
    that match each segment, and each write target (gated, lexical_guard, draft_guard, guard_ask). A write path
    winpaths refuses (a stream, a trailing dot, a device or UNC spelling) asks where it is not denied, since it may
    name a guarded file in a spelling the patterns miss. ask_unresolved: so does a write the analysis cannot resolve
    (the PowerShell guard: there "\\x" and "/x" name the current drive's root, which may hold the user's Claude
    settings)."""
    denials, asks = [], []
    # Paths an earlier segment of this command may turn into a link (ln, cp -P, mv, tar -x, ...) inside a project
    # that is not approved: the analysis sees the file system before the command runs, so a later write through such
    # a path cannot be resolved now.
    made = []
    for words, targets, cwd in segments:
        notes, before = [], len(denials)
        for rule in rules["command_rules"]:
            if rule_matches(rule, words):
                msg = f"spec-approval-gate rule '{rule['id']}': {rule['message']}"
                # A write rule decides nothing itself: analyse() added what it writes to the targets, which are
                # judged like any write below; its message explains a denial they cause.
                (notes if rule["decision"] == "write" else denials if rule["decision"] == "deny"
                 else asks).append(msg)
        prog = program_name(words[0]) if words else ""
        link = symlink_reason(prog, words, cwd, rules, state)
        if link:
            denials.append(link)
        later, writer, copier = [], None, tree_copier(words, cwd)
        if copier and prog == "git":
            # git init (--bare) with no directory lays the repository out where git runs, git clone without one in a
            # new directory there: that directory is judged as well as the one the command names (from a planning
            # folder, git init --bare ../x counts too).
            copy = planning_tree_copy(copier, words, cwd, resolve(cwd, cwd), False, rules, state)
            if copy:
                (denials if copy[0] == "deny" else asks).append(copy[1])
        for target in targets:
            if target.startswith(OPAQUE):
                # What runs is unknown: before approval a write at the working directory and its repository (as
                # below); otherwise it asks, since it could hide a live change.
                reason = unapproved_at(cwd, rules, state)
                if reason:
                    denials.append(reason + f" (the shell command runs {target[len(OPAQUE):]}, which the gate cannot "
                                            "see into, so it counts as a write at the working directory and its "
                                            "repository)")
                else:
                    asks.append(f"spec-approval-gate (K22): the command runs {target[len(OPAQUE):]}, which the gate "
                                "cannot see into, so it could hide a write or a live change (a deploy). Approve "
                                "only if you know what it runs.")
                continue
            if target.startswith(UNRESOLVED):
                # Where it writes is unknown: count it as a write at the working directory, and at the repository
                # holding it (an exempt working directory does not make `../x` exempt).
                reason = unapproved_at(cwd, rules, state)
                if reason:
                    denials.append(reason + f" (the shell command writes {target[len(UNRESOLVED):]}, which the gate "
                                            "cannot resolve, so it counts as a write at the working directory and "
                                            "its repository)")
                elif ask_unresolved:
                    asks.append(unresolved_ask(target[len(UNRESOLVED):]))
                continue
            explicit = not target.startswith(SYNTHETIC)
            word = target if explicit else target[len(SYNTHETIC):]
            try:
                abspath, name = resolve_shell(word, cwd), lexical(word, cwd, shell_word=True)
            except ValueError as exc:  # winpaths.Unresolvable: a UNC, device or drive-relative path on Windows
                reason = unapproved_at(cwd, rules, state)
                if reason:
                    denials.append(reason + f" (the shell command writes '{literal(word)}', which the gate cannot "
                                            f"resolve ({describe(exc)}), so it counts as a write at the working "
                                            "directory and its repository)")
                else:  # a spelling Windows may read as a guarded file (a stream, a trailing dot): never silent
                    asks.append(unresolved_ask(f"'{literal(word)}' ({describe(exc)})"))
                continue
            through = [m for m in made if under(name, m) or under(abspath, m)]
            if through:
                denials.append(f"spec-approval-gate (K22): '{literal(word)}' lies under {through[0]}, which an "
                               "earlier part of this command may turn into a link, and the project's plan is not "
                               "approved. Run the commands as separate Bash calls so each write is checked against "
                               "the file system it really meets.")
                continue
            copy = planning_tree_copy(copier, words, cwd, abspath, explicit, rules, state)
            if copy:
                (denials if copy[0] == "deny" else asks).append(copy[1])
                if copy[0] == "deny":
                    continue
            if explicit and is_plan(abspath) and project_repo(abspath, state):
                denials.append(f"spec-approval-gate (K22): write plans with Write/Edit, not the shell, so the gate "
                               f"records the version the user sees ('{target}')")
                continue
            named = [n for n in anchored_names(word, cwd, state, shell_word=True) if n not in (abspath, name)]
            reason = gated(abspath, rules, state, explicit) or lexical_guard(name, abspath, rules, state) or \
                next(filter(None, (lexical_guard(n, abspath, rules, state) for n in named)), None) or \
                draft_guard([abspath, name], state, explicit)
            if reason:
                denials.append(reason + f" (the shell command writes '{literal(target.lstrip(SYNTHETIC))}')")
            else:
                # A tree target inside a guarded path, or one at or above a guarded directory, asks like a write
                # to the guarded file itself; so does a directory the command names that holds one (rm -r).
                ask = guard_ask(abspath, state, explicit) or (name != abspath and guard_ask(name, state, explicit)) or \
                    next(filter(None, (guard_ask(n, state, explicit) for n in named)), None)
                if not ask and (not explicit or os.path.isdir(abspath)):
                    writer = writer or tree_writer(words) + (tree_revision(words, cwd),)
                    judged, creates, tracked, revision = writer if not explicit else (True, False, False, False)
                    ask = judged and tree_guard_ask(abspath, state, creates, tracked, revision)
                if ask:
                    asks.append(ask)
            if prog in LINK_MAKERS:
                repo = project_repo(abspath, state)
                if repo and not approval_status(repo, state)[0]:
                    later += [name, abspath]
        made += later
        if len(denials) > before:
            denials.extend(notes)
    return denials, asks


# The programs that copy or extract a whole tree, whose members their input names (tree_copier): an archive, a diff,
# a recursive copy or a move of a directory, a clone or a new repository. A planning folder may receive a .git folder
# or a bare repository's layout from them that no path the command shows names.
TREE_COPIERS = {"tar", "bsdtar", "unzip", "patch"}
TREE_COPY_RECURSIVE = {"cp", "rsync"}


def tree_copier(words, cwd="."):
    """How a command's writes may lay a tree out where they land (planning_tree_copy): "bare repository" for git init
    --bare and git clone --bare or --mirror; "tree" for git init and git clone otherwise, an archive's extraction or a
    patch (TREE_COPIERS), a recursive cp or rsync (-r, -R, -a, --recursive, --archive) and an mv of a directory (a
    source that is one in cwd, or one the gate cannot resolve); else None."""
    prog = program_name(words[0]) if words else ""
    args = words[1:]
    if prog == "git":
        _options, i = git_global_options(args)
        rest = before_separator(args[i:])
        if rest[:1] == ["init"] or rest[:1] == ["clone"]:
            bare = "--bare" in rest or (rest[0] == "clone" and "--mirror" in rest)
            return "bare repository" if bare else "tree"
        return None
    if prog in TREE_COPIERS:
        return "tree"
    if prog == "mv":
        operands, target_dir = non_options(args), option_value(args, "-t", "--target-directory")
        for source in [o for o in operands if o != target_dir] if target_dir else operands[:-1]:
            try:
                if DYNAMIC_RE.search(source) or os.path.isdir(resolve_shell(source, cwd)):
                    return "tree"
            except ValueError:  # winpaths.Unresolvable: it may be a directory
                return "tree"
        return None
    if prog in TREE_COPY_RECURSIVE and any(a in {"--recursive", "--archive"} or re.match(r"^-[A-Za-z]*[rRa]", a)
                                           for a in before_separator(args)):
        return "tree"
    return None


def planning_tree_copy(kind, words, cwd, abspath, explicit, rules, state):
    """("deny" or "ask", reason) for a tree copier's write (tree_copier's kind) at or under a planning folder
    (writable_before_approval) of a project, or None. A clone or a new repository there holds a .git (or is a bare
    repository), and an archive, a diff, a recursive copy or a move can carry one, or a bare repository's layout (HEAD,
    objects/, refs/, config), that no path the command shows names; git's read commands obey the configuration of a
    repository they find there. Before the plan's approval git init and git clone there are denied, and so is a copy
    whose members (tree_members) hold a .git component or a git control entry (git_control_entries), or cannot be
    listed; one whose members are all known and plain passes (cp -r src ai-planning/x, an archive of notes). After
    approval only git init --bare and git clone --bare or --mirror there ask: they lay out a bare repository in the
    planning folder by design. A tar word naming the archive it creates (tar -cf) is judged where it is named."""
    prog = program_name(words[0]) if words else ""
    if not kind or (prog in {"tar", "bsdtar"} and explicit):
        return None
    repo = project_repo(abspath, state)
    if repo is None:
        return None
    rel = "." if abspath == repo else rel_to(abspath, repo)
    if not planning_prefix(rel, repo, rules):
        return None
    if not approval_status(repo, state)[0]:
        folds = name_folds(repo) is True or WINDOWS
        if prog == "git":
            what = "creates a git repository"
        else:
            members = tree_members(prog, words[1:], cwd)
            if members is not None and not any(
                    git_metadata(m, folds) or git_control_entries(m.split("/"), folds) for m in members):
                return None
            what = f"lays a tree out ({prog}) whose members cannot all be listed or hold a .git or git control entry"
        return "deny", (f"spec-approval-gate (K22): the command {what} at '{rel}' in {repo}, under a planning folder: "
                        "a .git folder or a bare repository's layout (HEAD beside objects/ and refs/, a config) there "
                        "would make git's read commands run programs its configuration names, so this stays closed "
                        "until the plan is approved. Write the planning files one by one instead.")
    if kind == "bare repository":
        return "ask", (f"spec-approval-gate (K22): the command creates a bare repository at '{rel}' in {repo}, under a "
                       "planning folder, and git run there or below would obey its configuration, which can run "
                       "programs. Approve only if you asked for a repository there.")
    return None


def tree_members(prog, args, cwd):
    """The "/"-separated relative paths a tree copier (tree_copier, not git) may create, as far as the gate can list
    them, or None when it cannot: an archive's member names (tar, bsdtar through Python's tarfile, gzip, bzip2 and xz
    included; unzip through zipfile), a diff's file names (patch -i FILE), the entries of each source of cp -r, rsync
    and mv with the source's own name first (at most WALK_LIMIT, symlinks unfollowed). A source or archive that does
    not exist adds nothing (the program fails there); one read from standard input, named by an expansion, holding a
    symlink, too large to list, or unreadable makes the answer None (fail closed)."""
    members = []

    def from_file(name, lister):
        try:
            path = resolve_shell(name, cwd)
        except ValueError:
            return False
        if DYNAMIC_RE.search(name) or name == "-":
            return False
        if not os.path.lexists(path):
            return True
        try:
            found = lister(path)
        except Exception:  # noqa: BLE001 - any failure to read the archive leaves its members unknown
            return False
        if found is None or len(found) > WALK_LIMIT:
            return False
        members.extend(m.replace("\\", "/").lstrip("/") for m in found)
        return True

    if prog in {"tar", "bsdtar"}:
        archive = option_value(args, "-f", "--file")
        if archive is None:
            match = next((a for a in args if re.fullmatch(r"-?[A-Za-z]*f", a)), None)
            archive = args[args.index(match) + 1] if match and args.index(match) + 1 < len(args) else None

        def list_tar(path):
            import tarfile
            with tarfile.open(path, "r:*") as tar:
                entries = tar.getmembers()
            # A link member may point at a repository elsewhere: its target is not listed, so the members are unknown.
            return None if any(m.issym() or m.islnk() for m in entries) else [m.name for m in entries]
        return members if archive and from_file(archive, list_tar) else None
    if prog == "unzip":
        dest = option_value(args, "-d")
        operands = [a for a in non_options(args) if a != dest]

        def list_zip(path):
            import zipfile
            with zipfile.ZipFile(path) as archive:
                return archive.namelist()
        return members if operands and from_file(operands[0], list_zip) else None
    if prog == "patch":
        diff = option_value(args, "-i", "--input")

        def list_diff(path):
            with open(path, encoding="utf-8", errors="replace") as fh:
                return [line[4:].split("\t")[0].strip() for line in fh if line.startswith(("+++ ", "--- "))]
        return members if diff and from_file(diff, list_diff) else None
    operands, target_dir = non_options(args), option_value(args, "-t", "--target-directory")
    for source in [o for o in operands if o != target_dir] if target_dir else operands[:-1]:
        if DYNAMIC_RE.search(source):
            return None
        try:
            top = resolve_shell(source, cwd)
        except ValueError:
            return None
        if not os.path.lexists(top):
            continue
        if os.path.islink(top):
            return None
        base = os.path.basename(literal(source).rstrip("/\\")) or "."
        members.append(base)
        for root, dirs, files in os.walk(top):
            for name in dirs + files:
                path = os.path.join(root, name)
                if os.path.islink(path) or len(members) > WALK_LIMIT:
                    return None
                members.append(base + "/" + os.path.relpath(path, top).replace(os.sep, "/"))
    return members


def planning_prefix(rel, repo, rules):
    """The writable_before_approval prefix (ai-planning/, .claude/) a "/"-separated path relative to its project lies
    at or under, or None; compared case folded where the project's directory folds case, since a planning directory
    spelled in another case is the one the skill reads."""
    folds = name_folds(repo) is True
    for prefix in rules["writable_before_approval"]:
        bare = prefix.rstrip("/")
        named, wanted = (rel.casefold(), bare.casefold()) if folds else (rel, bare)
        if named == wanted or named.startswith(wanted + "/"):
            return bare
    return None


def unresolved_ask(what):
    return (f"spec-approval-gate (K22): the command writes {what}, which the gate cannot resolve, so it could be the "
            "user's or a project's Claude settings or hooks. Approve only if you know where it writes.")


def cmd_plan_changed(data, rules):
    path = (data.get("tool_input") or {}).get("file_path")
    if not path:
        return
    expanded = os.path.expanduser(path)
    if not os.path.isabs(expanded):
        expanded = os.path.join(data.get("cwd") or os.getcwd(), expanded)
    if f"{os.sep}ai-planning{os.sep}" not in os.path.realpath(expanded).casefold():
        # Neither a plan nor a draft, in any case: every other Write/Edit returns without a file system walk. realpath
        # spells the path with the host's separator (a backslash on Windows, whatever the payload used).
        return
    abspath = resolve(path, data.get("cwd") or os.getcwd())
    draft = draft_holding(abspath)
    if draft:
        draft_changed(data, abspath, draft)
        return
    if not is_plan(abspath):
        return
    repo = os.path.dirname(os.path.dirname(abspath))
    if git_tree(abspath) != repo or not os.path.isfile(abspath):
        return
    if PLUGIN_MODE["on"] and not session_active(data):
        return
    with state_txn(data, write=True) as state:
        revoking = state.get("revoking", [])
        was_approved = repo in state["approvals"] or repo in revoking
        state["revoking"] = [r for r in revoking if r != repo]
        state["seq"] += 1
        state["plans"][abspath] = {"repo": repo, "seq": state["seq"], "sha256": sha256(abspath)}
        if repo not in state["repos"]:
            state["repos"].append(repo)
        revoked = was_approved and not approval_status(repo, state)[0]
    if revoked:
        emit_context("PostToolUse",
                     f"[spec-approval-gate K22] {rel_to(abspath, repo)} changed after approval, so "
                     "approval is revoked. If this is an amendment the user asked for, or one the work needs "
                     "(new files, a dependency, a scope change), present the revised plan and ask for "
                     "approval again. A judgment call that changes none of those belongs in the ledger, "
                     "not the plan.")


def draft_changed(data, abspath, draft):
    """PostToolUse, a Write/Edit in a plan's draft: report the revocation draft_guard made when the write started, or
    make it now (revoke) when the approval was recorded after that decision. PreToolUse revokes every approval that
    binds the draft (draft_guard), so an approval still binding it here was given after this write was let through:
    the user approved while it ran, and the digest the approval holds may be of the draft before this write landed."""
    repo = os.path.dirname(os.path.dirname(draft))
    if PLUGIN_MODE["on"] and not session_active(data):
        return
    with state_txn(data, write=True) as state:
        entry = state["approvals"].get(repo)
        if binds_draft(entry, draft):
            plan_rel, draft_rel = rel_to(entry["plan"], repo), rel_to(draft, repo) + "/"
            revoke(state, repo, f"its draft {draft_rel} was written by a call let through before {plan_rel} was "
                                "approved and recorded after the approval, which revoked it (the draft is frozen at "
                                "approval: an amendment redrafts it, records the new digest in the plan and asks "
                                "again)")
        revoking = state.get("revoking", [])
        if repo not in revoking:
            return
        state["revoking"] = [r for r in revoking if r != repo]
    plan_rel = rel_to(draft[:-len(DRAFT_SUFFIX)] + ".plan", repo)
    emit_context("PostToolUse",
                 f"[spec-approval-gate K22] {rel_to(abspath, repo)} is part of the draft of {plan_rel} and "
                 "changed after approval, so approval is revoked. If this is an amendment the user asked for, or one "
                 "the work needs, have the plan and its draft re-checked (spec-layout.py check --draft --plan), record "
                 "the draft's new digest in the plan's Draft digest line, present the amendment and ask for approval "
                 "again.")


def binds_draft(entry, draft):
    """Whether an approval entry binds the draft directory `draft` (spelled on disk): it records a draft, and its plan's
    draft is that directory. A plan whose draft's spelling cannot be read counts as binding it (fail closed)."""
    if not (entry and entry.get("draft")):
        return False
    try:
        return draft_dir(entry["plan"]) == draft
    except load_paths().PathUnknown:
        return True


# --------------------------------------------------------------------------------- shell analysis

# The word after << (or <<-): the here-document delimiter, quoted or not. A quoted delimiter means the body
# is not expanded; an unquoted one means $(...) and `...` in the body run.
HEREDOC_WORD_RE = re.compile(r"(-?)[ \t]*((?:'[^'\n]*'|\"[^\"\n]*\"|\\.|[^\s;&|()<>'\"\\])+)")
# How deep bash -c, eval, env -S, here-documents fed to a shell and substitutions are followed. Deeper
# nesting is a write the analysis cannot resolve.
MAX_DEPTH = 6
TOO_DEEP = "\x01commands nested deeper than the gate follows"


def scan_heredocs(command):
    """Split here-documents out of a command: (the command without their bodies, [(body, quoted)]).

    A << inside quotes, a comment, a here-string (<<<) or arithmetic ($((a<<b)), ((x<<2))) starts no
    here-document; a purely numeric word after << is taken as arithmetic too. A body ends at the line that
    is exactly the delimiter (tabs stripped for <<-), as in the shell."""
    lines = command.split("\n")
    out, bodies, quote, i = [], [], None, 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        pending, j, n, arith = [], 0, len(line), 0
        while j < n:
            ch = line[j]
            if quote == "'":
                quote = None if ch == "'" else quote
                j += 1
                continue
            if ch == "\\":
                j += 2
                continue
            if quote == '"':
                quote = None if ch == '"' else quote
                j += 1
                continue
            if ch in "'\"":
                quote, j = ch, j + 1
                continue
            if ch == "#" and (j == 0 or line[j - 1] in " \t;&|("):
                break
            if line.startswith("$((", j) or (line.startswith("((", j) and (j == 0 or line[j - 1] in " \t;&|(")):
                arith, j = arith + 1, j + (3 if ch == "$" else 2)
                continue
            if arith and line.startswith("))", j):
                arith, j = arith - 1, j + 2
                continue
            if line.startswith("<<<", j):
                j += 3
                continue
            if line.startswith("<<", j) and not arith:
                m = HEREDOC_WORD_RE.match(line, j + 2)
                if m and not m.group(2).isdigit():
                    word = m.group(2)
                    pending.append((re.sub(r"['\"\\]", "", word), bool(re.search(r"['\"\\]", word)),
                                    bool(m.group(1))))
                    j = m.end()
                    continue
            j += 1
        for delim, quoted, tabs in pending:
            body = []
            while i < len(lines) and (lines[i].lstrip("\t") if tabs else lines[i]) != delim:
                body.append(lines[i])
                i += 1
            i += 1
            bodies.append(("\n".join(body), quoted))
    return "\n".join(out), bodies


def strip_heredocs(command):
    """Drop here-document bodies so their text is not mistaken for commands."""
    return scan_heredocs(command)[0]


OPERATORS = ["&&", "||", ";;", "|&", "&>>", "&>", ">>", ">|", "<<<", "<<", "<>", ";", "&", "|", "(", ")",
             "<", ">"]
# Options of wrapper programs that take a value (env -u NAME, nice -n 10, sudo -u user, xargs -I {}).
WRAPPER_OPTS_WITH_VALUE = {"-u", "-n", "-g", "-p", "-C", "--chdir", "-I", "-P", "-L", "-s", "-d", "-E",
                           "--unset", "--user", "--group"}
SYNTHETIC = "\x00"  # prefix of a "somewhere under this directory" target (formatters, git, inline code)
UNRESOLVED = "\x01"  # prefix of a write target the analysis cannot resolve; the rest describes it
EXISTING = "\x03"  # prefix of a candidate written only if it names an existing file once expanded (sed -i)
# Prefix of a command the analysis cannot see into (a Windows interpreter started from Bash, MSYS argument conversion
# switched off); the rest describes it. Judged like UNRESOLVED before approval, and it asks after approval, since it
# could hide a live change.
OPAQUE = "\x06"
# Text the shell takes literally: a $ or ~ inside single quotes, a ~ inside double quotes, a backslash-escaped
# $ or ~. shlex drops the quotes, so such characters travel as sentinels and are never expanded.
Q_DOLLAR, Q_TILDE = "\x04", "\x05"
# A backslash-escaped operator character (find's \( \) \;, echo \>) is a literal word, not an operator.
# shlex drops the backslash and loses that distinction, so such characters travel as sentinels.
ESCAPES = {";": "S", "&": "A", "|": "P", "(": "L", ")": "R", "<": "I", ">": "O"}
UNESCAPES = {v: k for k, v in ESCAPES.items()}
ESCAPE_RE = re.compile(r"\x02([SAPLRIO])\x02")
VAR_DEFAULT_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*):?[-=]([^}]*)\}")
VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")
# What is still dynamic after expansion: a variable, a parameter, a substitution. A lone $ is literal.
DYNAMIC_RE = re.compile(r"\$[A-Za-z_{(0-9@*#?$!-]|`")
ASSIGNMENT_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", re.S)
GLOB_LIMIT = 500  # more matches than this: the pattern's directory is checked instead
WALK_LIMIT = 2000  # entries searched for symlinks under a directory a recursive copy writes into


def loc(directory="."):
    return SYNTHETIC + directory


def unescape(token):
    return ESCAPE_RE.sub(lambda m: UNESCAPES[m.group(1)], token)


def literal(text):
    """The text as the shell passes it on: quoted $ and ~ restored."""
    return text.replace(Q_DOLLAR, "$").replace(Q_TILDE, "~")


def resolve_shell(path, cwd):
    """resolve() for a shell word: only an unquoted leading ~ is the home directory."""
    expanded = host_path(literal(os.path.expanduser(path)))
    if not os.path.isabs(expanded):
        expanded = os.path.join(cwd, expanded)
    return admitted(ondisk(os.path.realpath(expanded)), path)


def protect(text):
    """Mark the $ and ~ characters the shell takes literally (see Q_DOLLAR)."""
    out, quote, i, n = [], None, 0, len(text)
    while i < n:
        ch = text[i]
        if quote == "'":
            quote = None if ch == "'" else quote
            out.append(quoted_char(ch, dollar=True) if quote else ch)
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            nxt = text[i + 1]
            out.append({"$": Q_DOLLAR, "~": Q_TILDE}.get(nxt) or text[i:i + 2])
            i += 2
            continue
        if quote == '"':
            quote = None if ch == '"' else quote
            out.append(quoted_char(ch, dollar=False) if quote else ch)
            i += 1
            continue
        if ch in "'\"":
            quote = ch
        out.append(ch)
        i += 1
    return "".join(out)


def quoted_char(ch, dollar):
    """A character inside quotes as the lexer should see it: $ (single quotes only) and ~ as literal sentinels,
    an operator character (printf '%s' '>' file) as the escaped-literal sentinel, never an operator."""
    if ch == "~" or (dollar and ch == "$"):
        return Q_TILDE if ch == "~" else Q_DOLLAR
    if ch in ESCAPES:
        return "\x02%s\x02" % ESCAPES[ch]
    return ch


def expand(word, cwd, variables):
    """Expand $NAME, ${NAME} and ${NAME:-default} from the command's own assignments, $PWD (the
    segment's directory) and the hook's environment. Unknown variables are left in place."""
    def lookup(name):
        if name == "PWD":
            return cwd
        return variables[name] if name in variables else os.environ.get(name)

    word = VAR_DEFAULT_RE.sub(lambda m: lookup(m.group(1)) or m.group(2), word)
    return VAR_RE.sub(lambda m: (lambda v: m.group(0) if v is None else v)(lookup(m.group(1) or m.group(2))),
                      word)


def settle(targets, cwd, variables):
    """Expand every write target; one that still holds a variable or a substitution becomes UNRESOLVED."""
    out = []
    for target in targets:
        synthetic = target.startswith(SYNTHETIC)
        body = target[len(SYNTHETIC):] if synthetic else target
        if body.startswith((UNRESOLVED, OPAQUE)):
            out.append(body)
            continue
        existing = body.startswith(EXISTING)
        body = body[len(EXISTING):] if existing else body
        expanded = expand(body, cwd, variables)
        if DYNAMIC_RE.search(expanded):
            out.append(f"{UNRESOLVED}'{literal(body)}'")
        elif existing:
            # sed -i, perl -i: the arguments that are files once the shell has expanded them are written.
            pattern = os.path.join(cwd, literal(os.path.expanduser(expanded)))
            candidates = sorted(glob.glob(pattern)) if glob.has_magic(literal(expanded)) else [pattern]
            out.extend(c for c in candidates if os.path.isfile(c))
        elif not synthetic and glob.has_magic(literal(expanded)):
            # The shell expands the pattern when the command runs; expand it now (rm -rf * in a directory
            # that holds the project). No match: the shell passes the word unchanged. Too many matches:
            # the directory before the pattern.
            pattern = os.path.join(cwd, literal(os.path.expanduser(expanded)))
            matches = sorted(glob.glob(pattern)) or [expanded]
            if len(matches) > GLOB_LIMIT:
                head = expanded.split("/")
                matches = ["/".join(head[:next(k for k, part in enumerate(head) if glob.has_magic(part))])
                           or ("/" if expanded.startswith("/") else ".")]
            out.extend(matches)
        else:
            out.append((SYNTHETIC if synthetic else "") + expanded)
    return out


def parses(command):
    """Whether the shell lexer can read the command (an unterminated quote cannot be read)."""
    try:
        lexer = shlex.shlex(strip_heredocs(command), posix=True, punctuation_chars=";&|()<>")
        lexer.whitespace_split = True
        lexer.commenters = ""
        list(lexer)
        return True
    except ValueError:
        return False


def scan_substitutions(text, quotes=True):
    """The text of every $(...) and `...` command substitution in text, outside single quotes (quotes=False:
    a here-document body, where quote characters are literal and substitutions run anyway)."""
    out, i, quote, n = [], 0, None, len(text)
    while i < n:
        ch = text[i]
        if quote == "'":
            quote = None if ch == "'" else quote
            i += 1
        elif ch == "\\":
            i += 2
        elif quotes and ch == "'" and quote is None:
            quote, i = "'", i + 1
        elif quotes and ch == '"':
            quote, i = (None if quote == '"' else '"'), i + 1
        elif text.startswith("$(", i) and not text.startswith("$((", i):
            depth, j = 1, i + 2
            while j < n and depth:
                depth += {"(": 1, ")": -1}.get(text[j], 0)
                j += 1
            out.append(text[i + 2:j - 1] if depth == 0 else text[i + 2:])
            i = j
        elif ch == "`":
            j = text.find("`", i + 1)
            out.append(text[i + 1:] if j < 0 else text[i + 1:j])
            i = n if j < 0 else j + 1
        else:
            i += 1
    return out


def substitutions(command):
    """The text of every command substitution that runs: in the command outside single quotes, and in the
    body of every here-document whose delimiter is unquoted."""
    stripped, bodies = scan_heredocs(command)
    out = scan_substitutions(stripped)
    for body, quoted in bodies:
        if not quoted:
            out += scan_substitutions(body, quotes=False)
    return out


def split_operators(run):
    """Decompose a run of shell punctuation (');', '))&&') into operators, longest first."""
    out, i = [], 0
    while i < len(run):
        for op in OPERATORS:
            if run.startswith(op, i):
                out.append(op)
                i += len(op)
                break
        else:
            out.append(run[i])
            i += 1
    return out


SUBST_PLACEHOLDER = "${__spec_gate_substitution__}"  # never assigned, so a word holding it stays unresolved


def collapse_substitutions(text):
    """Replace every unquoted $(...) and $((...)) in protected text by SUBST_PLACEHOLDER. The lexer splits on
    '(', so /tmp$(printf /..$PWD)/src/a.py arrived as '/tmp$', '(', ... and resolved outside the project while
    the shell writes src/a.py in it; D=$(mktemp -d) stored '$'. The substitution's own commands are analysed
    separately (substitutions()). In protected text a quoted or escaped $ or ( is a sentinel, so every
    literal "$(" left is unquoted."""
    out, i, n = [], 0, len(text)
    while i < n:
        if text.startswith("$(", i):
            depth, j = 1, i + 2
            while j < n and depth:
                depth += {"(": 1, ")": -1}.get(text[j], 0)
                j += 1
            out.append(SUBST_PLACEHOLDER)
            i = j
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def tokenize(text):
    text = re.sub(r"\\([;&|()<>])", lambda m: "\x02%s\x02" % ESCAPES[m.group(1)], protect(text))
    text = collapse_substitutions(text)
    try:
        lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()<>")
        lexer.whitespace_split = True
        lexer.commenters = ""
        raw = list(lexer)
    except ValueError:  # unbalanced quotes: fall back to a whitespace split, still conservative
        raw = re.findall(r"[;&|()<>]+|[^\s;&|()<>]+", text)
    tokens = []
    for tok in raw:
        tokens.extend(split_operators(tok) if tok and set(tok) <= set(";&|()<>") else [tok])
    # Rejoin fd redirections split by the lexer: "2", ">&" stays; "2>&1" arrives as "2", ">", "&", "1".
    joined, i = [], 0
    while i < len(tokens):
        if tokens[i] in {">", ">>"} and i + 1 < len(tokens) and tokens[i + 1] == "&":
            joined.append(tokens[i] + "&")
            i += 2
            continue
        joined.append(tokens[i])
        i += 1
    return joined


def parse_segments(command):
    """Split a shell command into segments (words, redirect targets, meta); '(' and ')' become markers. meta:
    the separator before the segment (sep), its here-string operands (herestrings), whether it has a
    here-document (heredoc) or reads a file on standard input (stdin)."""
    tokens = tokenize(strip_heredocs(command).replace("\n", " ; "))
    segments, words, targets, i = [], [], [], 0

    def fresh(sep):
        return {"sep": sep, "herestrings": [], "heredoc": False, "stdin": False}

    meta = fresh(None)
    while i < len(tokens):
        tok = tokens[i]
        if tok in SEPARATORS or tok in {"(", ")"}:
            segments.append((words, targets, meta))
            if tok in {"(", ")"}:
                segments.append(([tok], [], fresh(meta["sep"])))
            words, targets, meta = [], [], fresh(tok if tok in SEPARATORS else meta["sep"])
        elif tok in {">&", ">>&"}:
            # 2>&1 and >&- duplicate or close a descriptor; >&FILE (no number) writes FILE, like &>FILE.
            if i + 1 < len(tokens):
                operand = unescape(tokens[i + 1])
                if not (operand.isdigit() or operand == "-" or re.fullmatch(r"\d+-", operand)) and \
                        operand not in {"/dev/null", "/dev/stdout", "/dev/stderr"}:
                    targets.append(operand)
                i += 1
            if words and words[-1].isdigit():
                words.pop()
        elif tok in REDIRECTS_OUT or tok == "<>":  # <> opens the file read-write and creates it
            if i + 1 < len(tokens):
                target = unescape(tokens[i + 1])
                if target not in {"/dev/null", "/dev/stdout", "/dev/stderr"}:
                    targets.append(target)
                i += 1
            if words and words[-1].isdigit():  # the fd number in 2>file belongs to the redirect
                words.pop()
            meta["stdin"] = meta["stdin"] or tok == "<>"
        elif tok in REDIRECTS_IN:
            if tok == "<<<" and i + 1 < len(tokens):
                meta["herestrings"].append(unescape(tokens[i + 1]))
            meta["heredoc"] = meta["heredoc"] or tok == "<<"
            meta["stdin"] = meta["stdin"] or tok == "<"
            if words and words[-1].isdigit():
                words.pop()
            i += 1
        else:
            words.append(unescape(tok))
        i += 1
    segments.append((words, targets, meta))
    return [s for s in segments if s[0] or s[1]]


def shell_invocation(args):
    """For bash/sh/zsh arguments: (the -c command string or None, whether the shell reads its commands from
    standard input). -c may sit in a cluster (-lc, -ec); -o/-O and --rcfile take a value."""
    has_c, stdin, i = False, False, 0
    while i < len(args):
        arg = args[i]
        if arg in {"-o", "+o", "-O", "+O", "--rcfile", "--init-file"}:
            i += 2
            continue
        if arg == "--":
            i += 1
            break
        if re.match(r"^[-+][A-Za-z]+$", arg):
            has_c = has_c or (arg[0] == "-" and "c" in arg)
            stdin = stdin or (arg[0] == "-" and "s" in arg)
            i += 1
            continue
        if arg.startswith("--"):
            i += 1
            continue
        break
    if has_c:
        return (args[i] if i < len(args) else ""), False
    return None, stdin or i >= len(args)


def change_directory(prog, args, cwds, previous, dirstack, unknown):
    """cd, pushd, popd: (the directories the next segment may run in, the previous ones, the stack).

    A cd to a directory that does not exist (yet) may fail, so the old directory stays possible; cd -, a
    variable left unexpanded, popd on an empty stack or pushd +N are unknown, so the session's working
    directory and every registered repository become possible."""
    rest, options = list(args), set()
    while rest and rest[0] in {"-P", "-L", "-e", "-@", "-n"}:
        options.add(rest.pop(0))
    if rest and rest[0] == "--":
        rest.pop(0)
    target = rest[0] if rest else None
    if prog == "popd":
        return (dirstack.pop() if dirstack and target is None else unknown()), cwds, dirstack
    if prog == "pushd" and target is None:
        if not dirstack:
            return unknown(), cwds, dirstack
        top = dirstack.pop()
        dirstack.append(cwds)
        return top, cwds, dirstack
    if target is None:
        new = [os.path.expanduser("~")]
    elif target == "-":
        new = previous or unknown()
    elif re.fullmatch(r"[+-]\d+", target) or DYNAMIC_RE.search(target):
        new = unknown()
    else:
        new = []
        for cwd in cwds:
            where = resolve_shell(target, cwd)
            # cd is logical by default: cd link; cd .. returns to where the link is, not to its target's parent.
            # Both the logical and the physical directory stay possible (cd -P: the physical one only).
            text = literal(os.path.expanduser(target))
            logical = os.path.normpath(text if os.path.isabs(text) else os.path.join(cwd, text))
            new += [where] if "-P" in options else [logical, where]
            if not os.path.isdir(where):
                new.append(cwd)  # the cd fails when it runs and the commands after it stay here
    if prog == "pushd":
        dirstack.append(cwds)
    return list(dict.fromkeys(new)), cwds, dirstack


def analyse(command, cwd, depth=0, variables=None, unknown_dirs=None, side_rules=None, git_homes=None):
    """Yield (program words, write targets, cwd) for every simple command, following cd, pushd, popd and
    subshells, bash -c (and -lc), eval, env -S, here-documents and here-strings fed to a shell, find -exec
    bodies, the command strings inline interpreter code runs, and substitutions.

    Every execution layer of a wrapped command (env, uv run --with, npx, python -m) is yielded so the
    command rules see each one; the write targets come with the innermost program. A segment that may run in
    several directories (after a cd that may fail or may not run, cd's logical and physical directory, env -C)
    is yielded once per directory. Words are expanded (variables assigned earlier in the command, $PWD, the
    environment; for a nested shell also the assignments its command line and env pass it) where the shell
    would expand them; write targets that cannot be resolved come back prefixed with UNRESOLVED. side_rules: the
    `write` command rules, whose side-effect writes (side_effect_targets) join the innermost program's targets.
    git_homes: the directories whose repositories git -C, --git-dir, --work-tree and a cd may lead git into without
    being opaque (git_homes(), from the guards); unknown_dirs when not given."""
    variables = dict(variables or {})
    unknown_dirs = list(unknown_dirs or [cwd])
    homes = list(git_homes or unknown_dirs)
    _stripped, bodies = scan_heredocs(command)
    inline_runs = None  # the command strings inline interpreter code runs, read once, at the first interpreter
    # An unparsable command (an unterminated quote) is still split conservatively, and every one of its
    # segments also counts as a write at its working directory.
    unparsed = [] if parses(command) else [UNRESOLVED + "a command the shell lexer cannot parse"]
    cwds, previous, dirstack, stack, seen = [cwd], None, [], [], [cwd]
    # The directories a cd after && left behind: they come back at the end of the && chain, where the commands
    # run whether or not the cd did (false && cd /tmp; touch x writes x here).
    fallback, prev_heredoc = [], False

    def unknown():
        return list(dict.fromkeys(cwds + unknown_dirs))

    def nested(inner, dirs=None, extra_vars=None):
        dirs = dirs or cwds
        if depth >= MAX_DEPTH:
            for where in dirs:
                yield [], [TOO_DEEP], where
            return
        inner_vars = dict(variables, **(extra_vars or {}))
        for where in dirs:
            yield from analyse(inner, where, depth + 1, inner_vars, unknown_dirs, side_rules, homes)

    for words, targets, meta in parse_segments(command):
        if fallback and meta["sep"] != "&&":
            cwds, fallback = list(dict.fromkeys(cwds + fallback)), []
        piped_heredoc = meta["sep"] in {"|", "|&"} and prev_heredoc
        prev_heredoc = meta["heredoc"]
        if words == ["("]:
            stack.append((cwds, previous, list(dirstack)))
            continue
        if words == [")"]:
            if stack:
                cwds, previous, dirstack = stack.pop()
            continue
        guarded_by_keyword = bool(words) and words[0] in {"then", "else", "elif", "do"}
        words = [expand(w, cwds[0], variables) for w in words]
        layers = program_layers(words, cwds[0])
        if not layers:  # only assignments (f=src/a.py): later words of the command can expand them
            for word in words:
                match = ASSIGNMENT_RE.match(word)
                if match:
                    variables[match.group(1)] = match.group(2)
        env_vars, here = passed_environment(words, layers), cwds
        chdir = wrapper_chdir(layers)
        if chdir is not None:
            here = list(dict.fromkeys(cwd if DYNAMIC_RE.search(chdir) else resolve_shell(chdir, cwd)
                                      for cwd in cwds))
            if DYNAMIC_RE.search(chdir):
                here = unknown()
        layer_env = {**os.environ, **variables, **env_vars}
        for layer in layers[:-1]:
            # A runner layer writes nothing itself, except uv run, which syncs the project first (uv_targets).
            uv_layer = program_name(layer[0]) == "uv"
            for where in here:
                yield [literal(w) for w in layer], settle(write_targets(layer, where, layer_env), where, variables) \
                    if uv_layer else [], where
        uv_dir = uv_run_directory(layers, layer_env)
        if uv_dir:  # uv run --directory DIR runs its command in DIR
            try:
                here = unknown() if DYNAMIC_RE.search(uv_dir) else \
                    list(dict.fromkeys(resolve_shell(uv_dir, where) for where in here))
            except ValueError:  # winpaths.Unresolvable: where the command runs is not known
                here = unknown()
        words = layers[-1] if layers else []
        if words and words[0] == "export":
            for word in words[1:]:
                match = ASSIGNMENT_RE.match(word)
                if match:
                    variables[match.group(1)] = match.group(2)
        shown = [literal(w) for w in words]
        prog = program_name(shown[0]) if shown else ""
        extra = []
        # A program the command holds for this segment's standard input: its here-strings, its own here-document, or
        # one piped into it from the segment before. A < redirection replaces it with a file the gate does not read.
        fed = bool(meta["herestrings"]) or bool(bodies and (meta["heredoc"] or piped_heredoc))
        hidden_input = not fed or meta["stdin"]
        for layer in layers:
            if program_name(layer[0]) not in {"uv", "uvx"}:
                continue
            # An option uv's tables do not know may take a value: which word is the command uv runs, the path uv venv
            # writes, and whether the options after it are uv's (--no-sync), is then a guess, so the command is opaque
            # (uv_unknown_option).
            argv = [literal(w) for w in layer]
            option, scope = uv_unknown(argv)
            untabled = None if option else uv_untabled(argv)
            if untabled:
                extra.append(OPAQUE + f"'{argv[0]} {untabled}', a uv subcommand whose options the gate does not read, "
                                      "so what it writes is not known")
                break
            if option:
                after = "after which the command it runs and the options it obeys are not known" \
                    if scope in {"uv", "uv run"} else "which may take a value, so what it writes is not known"
                extra.append(OPAQUE + f"'{argv[0]}' with the {scope} option not known to the gate '{option}', {after}")
                break
            # uv run URL runs a script uv downloads, as python URL (the command's last layer, uv_run_split): not seen,
            # so, as for an interpreter whose code is not among its words, it counts as creating the paths its input
            # names (tree_writer): denied before approval in a project, asking after it at or above a guarded
            # directory. uv run - runs as python - does, judged with the interpreters below.
            if program_name(argv[0]) == "uv" and uv_run_script(argv[1:]) == "a URL":
                extra.append(loc())
        if shown[:1] == [ENV_UNSPLIT]:
            # env -S with escapes, ${VAR} or a comment in its string: what env runs is not what shlex reads.
            extra.append(OPAQUE + "env -S with a string holding escapes, expansions or a comment, which env splits "
                                  "otherwise than the gate reads it")
        elif words and DYNAMIC_RE.search(words[0]):
            extra.append(UNRESOLVED + f"the program '{shown[0]}', which the gate cannot resolve")
        if prog in WINDOWS_SHELLS:
            # cmd /c, powershell -Command, pwsh -File ...: another language, which this analysis does not read.
            extra.append(OPAQUE + f"'{shown[0]}', a Windows command interpreter whose commands the gate does not read")
        elif WINDOWS:
            # Windows runs a batch file through cmd.exe, which parses its command line again: an argument holding a
            # character cmd.exe interprets (& | < > ^ % ! ") is not the word this analysis read. Every execution
            # layer is checked, since a wrapper that is itself a batch file (npx.cmd --no-install cdk synth 'x&calc')
            # passes the words of the program it runs through cmd.exe too.
            for layer in layers:
                argv = [literal(w) for w in layer]
                if not argv or not argv[0].lower().endswith((".cmd", ".bat")):
                    continue
                try:
                    platform("commands").check_batch_args(argv)
                except OSError as exc:  # the layer's Refused
                    extra.append(OPAQUE + f"the batch file '{argv[0]}' with an argument cmd.exe reads again "
                                          f"({describe(exc)})")
        if prog == "git":
            # What git runs can depend on more than its words show (git_opaque): such a command is opaque, before
            # approval like a write at the working directory, after it a question.
            for where in here:
                why = git_opaque(shown[1:], dict(variables, **env_vars), where, homes)
                if why:
                    extra.append(OPAQUE + why)
                    break
            # A git that runs in a directory an earlier cd led to out of the repositories the session works in
            # reads that directory's configuration, as git -C there would (git_elsewhere): opaque where it runs, and
            # at the session's working directory, where git -C there is judged.
            for where in here:
                why = git_elsewhere(where, homes)
                if why:
                    extra.append(OPAQUE + why)
                    yield shown, [OPAQUE + why], unknown_dirs[0]
                    break
        if MSYS_MODEL and shown and winpaths().conversion_disabled(list(variables) + list(env_vars) + list(os.environ)):
            extra.append(OPAQUE + "a command with MSYS path conversion switched off (MSYS_NO_PATHCONV or "
                                  "MSYS2_ARG_CONV_EXCL), whose arguments the gate cannot follow")
        # Builtins are found by their exact name: on Windows CD and Cd run a program (or nothing), never the builtin.
        # Every early exit below yields the segment's own findings (extra: a batch file's argument cmd.exe reads
        # again, an unresolved program word, switched-off MSYS conversion) with its targets, as the last yield does.
        if prog in {"cd", "pushd", "popd"} and (not WINDOWS or shown[0] == prog):
            # a redirection on cd writes before the directory changes
            for where in here:
                yield shown, settle(targets + extra, where, variables) + unparsed, where
            before = list(cwds)
            cwds, previous, dirstack = change_directory(prog, words[1:], cwds, previous, dirstack, unknown)
            if meta["sep"] == "||" or guarded_by_keyword:
                cwds = list(dict.fromkeys(cwds + before))  # the cd may not run at all
            elif meta["sep"] == "&&":
                fallback = list(dict.fromkeys(fallback + before))
            seen.extend(cwds)
            continue
        if prog in SHELLS:
            inner, reads_stdin = shell_invocation(words[1:])
            if inner is not None:
                for where in here:
                    yield shown, settle(targets + extra, where, variables) + unparsed, where
                yield from nested(literal(inner), here, env_vars)
                continue
            if reads_stdin:
                # What this shell reads: its own here-strings, its own here-document (or one piped into it from
                # the segment before); a file, a pipe from any other command or nothing visible is unknown.
                fed = False
                for text in meta["herestrings"]:
                    yield from nested(literal(text), here, env_vars)
                    fed = True
                if bodies and (meta["heredoc"] or piped_heredoc):
                    for body, _quoted in bodies:
                        yield from nested(body, here, env_vars)
                    fed = True
                if not fed or meta["stdin"]:
                    extra.append(UNRESOLVED + f"the commands {prog} reads from its standard input")
        if prog == "eval":
            for where in here:
                yield shown, settle(targets + extra, where, variables) + unparsed, where
            yield from nested(" ".join(shown[1:]), here, env_vars)
            continue
        if prog == "find":
            for body in find_exec_bodies(shown[1:]):
                yield from nested(" ".join(shlex.quote(w) for w in body), here)
        if is_interpreter(prog):
            # The interpreter is known by the program word the shell runs (quotes removed, respelled, wrappers
            # unwrapped: 'python3', PYTHON3, env python3.12), never by the command's raw text, which a quote or
            # another case hid from a name pattern.
            extra += inline_targets(command, shown[1:], prog)
            # Inline code (on its command line, or the here-documents and here-strings fed to it) that names the
            # gate's folder or one of its entrypoints in any case runs or rewrites the gate in a way no text scan
            # follows (runpy.run_path(r'C:\...\SPEC-APPROVAL-GATE.PY.')): opaque.
            held = [inline_code(prog, shown[1:]) or ""] + list(meta["herestrings"]) + \
                ([body for body, _quoted in bodies] if bodies and (meta["heredoc"] or piped_heredoc) else [])
            if any(inline_names_gate(text) for text in held):
                extra.append(OPAQUE + f"inline {prog} code that names the approval gate's folder or one of its "
                                      "scripts")
            # A program read from standard input that the command does not hold (python3 - < x.py, cat x.js | node)
            # is not seen: it counts as creating the paths its input names (tree_writer), as uv run - does. Held,
            # it is the inline code inline_targets read. An interpreter with no program word reads standard input
            # only when something visibly feeds it or it has no words at all (bare python3 under a pipe PowerShell
            # holds); a program word after an option the tables do not know counts only when input is fed.
            how = interpreter_stdin(prog, shown[1:])
            visible = meta["stdin"] or meta["sep"] in {"|", "|&"}
            if hidden_input and (how == "explicit" or (how == "absent" and (visible or len(shown) == 1)) or
                                 (how == "unsure" and visible)):
                extra.append(loc())
            inline_runs = inline_commands(command) if inline_runs is None else inline_runs
            for text in inline_runs:
                yield from nested(text, here)
        if any(program_name(layer[0]) == "xargs" for layer in layers[:-1]) and writes_files(words):
            extra.append(UNRESOLVED + f"the arguments xargs passes to {prog}")
        program_env = {**os.environ, **variables, **env_vars}  # what the program sees (uv_targets reads it)
        for where in here:
            side = side_effect_targets(side_rules, layers, words, where, dict(variables, **env_vars)) \
                if side_rules else []
            yield shown, settle(targets + write_targets(words, where, program_env) + extra + side, where,
                                variables) + unparsed, where
    # $(...) and `...` run too, quoted or not; where they run is not tracked, so every directory the
    # command visits is assumed.
    subs = substitutions(command)
    if subs and depth >= MAX_DEPTH:
        yield [], [TOO_DEEP], cwd
    elif subs:
        for inner in subs:
            for where in dict.fromkeys(seen + fallback):
                yield from analyse(inner, where, depth + 1, variables, unknown_dirs, side_rules, homes)


def passed_environment(words, layers):
    """The variables a command line passes to its program's environment: leading assignments
    (HOME=x bash -c ...) and env's NAME=VALUE arguments."""
    out = {}
    for word in words:
        match = ASSIGNMENT_RE.match(word)
        if not match:
            break
        out[match.group(1)] = match.group(2)
    for layer in layers[:-1]:
        if program_name(layer[0]) == "env":
            for word in layer[1:]:
                match = ASSIGNMENT_RE.match(word)
                if match:
                    out[match.group(1)] = match.group(2)
    return out


def wrapper_chdir(layers):
    """The directory env -C/--chdir runs its program in, or None: each env layer's last -C (as env's parser reads
    them, env_options: GNU env and the macOS env change directory once, to the last -C given, so env -C a -C b runs in
    b), and a later env's relative directory joined to an earlier one's (env -C a env -C b runs in a/b)."""
    where = None
    for layer in layers[:-1]:
        if program_name(layer[0]) != "env":
            continue
        given = [value for name, value in env_options(layer[1:])[0] if name == "--chdir" and value is not None]
        if given:
            where = joined_directory(where, given[-1])
    return where


def joined_directory(base, value):
    """The directory `value` names when read in `base` (None: the command's own directory): value itself when it is
    absolute (on Windows also C:/x, C:\\x and the Git Bash form /c/x), else value under base."""
    if base is None or os.path.isabs(value) or (WINDOWS and re.match(r"^(?:[A-Za-z]:)?[\\/]", value)):
        return value
    return os.path.join(base, value)


# env's options, as GNU coreutils env and the BSD env of macOS read them (getopt_long: one-letter options combine,
# -iu NAME and -uNAME; a long option may be abbreviated to any unique prefix, --ch DIR is --chdir): the one-letter
# options that take a value and the long name each stands for, the long options that take one, and those that take
# none or one only after "=". Read from the GNU coreutils manual (env invocation) and the macOS env(1) page, read
# 2026-12-08.
ENV_SHORT_WITH_VALUE = {"u": "--unset", "C": "--chdir", "S": "--split-string", "P": "-P"}
ENV_SHORT_FLAGS = {"i": "--ignore-environment", "0": "--null", "v": "--debug"}
ENV_LONG_WITH_VALUE = {"--unset", "--chdir", "--split-string"}
ENV_LONG_FLAGS = {"--ignore-environment", "--null", "--debug", "--default-signal", "--ignore-signal",
                  "--block-signal", "--list-signal-handling", "--help", "--version"}


# What env -S does with its string that shlex.split does not: escapes (\_ is a space, \c ends the string, \t, \n,
# \#, \$), ${VAR} expansion, and # starting a comment. A string holding a backslash, a $ or a # is therefore not split
# here (ENV_UNSPLIT), since the words the gate would read are not those env runs.
ENV_SPLIT_UNMODELLED_RE = re.compile(r"[\\$#]")
# The program word env_options gives for an -S string the gate does not split: no program by that name exists, and
# analyse makes the command opaque.
ENV_UNSPLIT = "`env -S string the gate cannot split`"


def env_options(args):
    """env's arguments read in order as env's parser reads them: (the options as (long name, value) pairs, the words
    from its program on). One-letter options combine and take their value from the rest of the word or the next
    one (env -u NAME -C DIR, -iuNAME); a long option is matched also by a unique prefix of its name. -S's string is
    split as env splits it and read in place, options included, since GNU env reads the options it holds too (env
    -S '-C dir git status'); a string the gate cannot split, or one holding what env reads otherwise than shlex
    (ENV_SPLIT_UNMODELLED_RE), stands for an unknown program (ENV_UNSPLIT). NAME=VALUE assignments
    among the options are skipped, `-` alone is --ignore-environment, and `--` ends the options. An option env does
    not have is skipped as taking no value (env refuses it and runs nothing)."""
    longs = sorted(ENV_LONG_WITH_VALUE | ENV_LONG_FLAGS)
    options, rest = [], list(args)
    while rest:
        arg = rest.pop(0)
        if arg == "--":
            break
        if ASSIGNMENT_RE.match(arg):
            continue
        if not arg.startswith("-"):
            rest.insert(0, arg)
            break
        if arg == "-":
            options.append(("--ignore-environment", None))
            continue
        name, value = arg, None
        if arg.startswith("--"):
            given, eq, value = arg.partition("=")
            matches = [n for n in longs if n == given] or [n for n in longs if n.startswith(given)]
            name = matches[0] if len(matches) == 1 else given
            if not eq:
                value = rest.pop(0) if name in ENV_LONG_WITH_VALUE and rest else None
            options.append((name, value))
        else:
            for k, letter in enumerate(arg[1:], 1):
                if letter not in ENV_SHORT_WITH_VALUE:
                    options.append((ENV_SHORT_FLAGS.get(letter, "-" + letter), None))
                    continue
                name = ENV_SHORT_WITH_VALUE[letter]
                value = arg[k + 1:] or (rest.pop(0) if rest else "")
                options.append((name, value))
                break
        if name == "--split-string":
            text = literal(value or "")
            if ENV_SPLIT_UNMODELLED_RE.search(text):
                return options, [ENV_UNSPLIT] + rest
            try:
                rest = shlex.split(text) + rest
            except ValueError:
                return options, [ENV_UNSPLIT] + rest
    return options, rest


def find_exec_bodies(args):
    """The commands find -exec/-execdir/-ok/-okdir runs: the words up to ; or +."""
    out, i = [], 0
    while i < len(args):
        if args[i] in FIND_EXEC:
            j = i + 1
            while j < len(args) and args[j] not in {";", "+"}:
                j += 1
            if j > i + 1:
                out.append(args[i + 1:j])
            i = j
        i += 1
    return out


# Inline interpreter code that runs a command: os.system("..."), subprocess.run([...]), execSync('...').
INLINE_RUN_RE = re.compile(r"(?:\bos\.(?:system|popen|exec\w*|spawn\w*)|\bsubprocess\.\w+|\b(?:Popen|check_output|"
                           r"check_call|execSync|execFileSync|spawnSync|spawn|exec|execFile|system)|IO\.popen)\s*\(\s*"
                           r"(\[[^\]]*\]|'[^'\n]*'|\"[^\"\n]*\")")
QUOTED_RE = re.compile(r"'([^'\n]*)'|\"([^\"\n]*)\"")


def inline_commands(command):
    """The command lines inline interpreter code runs, when they are literal strings or lists of strings, so
    command rules see them (python3 -c 'import os; os.system("terraform apply")'). Called for a command one of
    whose programs is an interpreter (analyse)."""
    out = []
    for m in INLINE_RUN_RE.finditer(command):
        arg = m.group(1)
        if arg.startswith("["):
            parts = [a or b for a, b in QUOTED_RE.findall(arg)]
            if parts:
                out.append(" ".join(shlex.quote(p) for p in parts))
        else:
            out.append(arg[1:-1])
    return out


def is_interpreter(prog):
    return prog in INTERPRETERS or interpreter_kind(prog) in INLINE_CODE_OPTIONS


def interpreter_kind(prog):
    """The interpreter family a program name belongs to, as INLINE_CODE_OPTIONS names it: python3.12, pypy3, pythonw
    and the Windows Python launcher (py, pyw; py.exe once program_name has dropped the suffix) are python, nodejs is
    node, php8.3 is php; any other name is itself."""
    if re.fullmatch(r"(?:python[23w]?|pypy[23]?)(\.\d+)?|pyw?", prog):
        return "python"
    if re.fullmatch(r"php\d+(\.\d+)?", prog):
        return "php"
    return "node" if prog == "nodejs" else prog


# The version selector the Windows Python launcher (py, pyw) takes as its first argument and never passes on to the
# Python it starts: -3, -3.12, -3.12-64, -3-32, -V:3.12, -V:Company/Tag (docs.python.org, "Using Python on Windows",
# the Python install manager and the legacy launcher, read 2026-12-08).
PY_LAUNCHER_SELECTOR_RE = re.compile(r"-[23](?:\.\d+)?(?:-(?:32|64|arm64))?t?|-V:\S+", re.I)


def interpreter_args(prog, args):
    """An interpreter's arguments as the interpreter itself reads them: for the Python launcher (py, pyw) without the
    version selector its first argument may be (PY_LAUNCHER_SELECTOR_RE), so py -3 -c CODE is python -c CODE; any
    other program's unchanged."""
    args = list(args)
    if prog in {"py", "pyw"} and args and PY_LAUNCHER_SELECTOR_RE.fullmatch(args[0]):
        return args[1:]
    return args


def inline_code(prog, args):
    """The inline code an interpreter's words hold (python3 -c CODE, node -e/-p CODE, perl -ne CODE, php -r CODE,
    deno eval CODE), or None when they hold none: the code is a script file, standard input or a here-document. The
    text returned is every word after the program with the code option's own letters removed, so code split over
    several words, or an option before it, is still in it: more text only ever finds more writes."""
    kind, args = interpreter_kind(prog), interpreter_args(prog, args)
    if kind == "deno":
        operands = [a for a in args if not a.startswith("-")]
        return " ".join(args[args.index("eval") + 1:]) if operands[:1] == ["eval"] else None
    if kind not in INLINE_CODE_OPTIONS:
        return None
    short, longs = INLINE_CODE_OPTIONS[kind]
    parts, found = [], False
    for arg in args:
        match = short.match(arg)
        if arg in longs:
            found = True
            continue
        if any(arg.startswith(name + "=") for name in longs):
            found = True
            parts.append(arg.split("=", 1)[1])
        elif match:
            found = True
            parts.append(match.group(1))
        else:
            parts.append(arg)
    return " ".join(parts) if found else None


def inline_arguments(prog, args):
    """The words an interpreter passes to its inline code as arguments (sys.argv[1:], process.argv, ARGV, @ARGV,
    $argv, Deno.args): every word after the first code option's code (python3 -c CODE a b, node -e CODE a, deno eval
    CODE a), or [] when the words hold no inline code. Python reads every word after -c CODE as an argument; the other
    interpreters go on reading options after the code until the first word that is not one (ruby -e A -e B f), so a
    code option there and its code are skipped, and any other option stays among the words, since more words only
    ever judge more targets. Code computing the paths it writes may write any of these words (open(sys.argv[1], 'w')),
    so inline_targets judges every one, whatever its shape, as a target it writes."""
    kind, args = interpreter_kind(prog), interpreter_args(prog, args)
    if kind == "deno":
        if "eval" not in args:
            return []
        rest = args[args.index("eval") + 1:]
        code_at = next((i for i, a in enumerate(rest) if not a.startswith("-")), None)
        return [] if code_at is None else rest[code_at + 1:]
    if kind not in INLINE_CODE_OPTIONS:
        return []
    short, longs = INLINE_CODE_OPTIONS[kind]

    def code_words(i):
        # How many words the code option at args[i] takes (itself, and its code when that is the next word), or 0.
        arg = args[i]
        if arg in longs:
            return 2
        if any(arg.startswith(name + "=") for name in longs):
            return 1
        match = short.match(arg)
        return (1 if match.group(1) else 2) if match else 0

    i = 0
    while i < len(args) and not code_words(i):
        i += 1
    if i == len(args):
        return []
    i += code_words(i)
    out, options = [], kind != "python"
    while i < len(args):
        # Options end at the first word that is not one (or at --): from there a word spelled like a code option is
        # an argument too (node -e CODE a -e b passes a, -e and b).
        options = options and args[i].startswith("-") and args[i] != "--"
        step = code_words(i) if options else 0
        if step:
            i += step
            continue
        out.append(args[i])
        i += 1
    return out


def interpreter_stdin(prog, args):
    """Whether an interpreter reads the program it runs from standard input, from its words as the shell passes them
    (STDIN_PROGRAM_OPTIONS): "explicit" when the program word is `-` or a path of standard input (/dev/stdin,
    /dev/fd/N), an option reads it from there (python -i, node -i, php -a), or an option's value is such a path (php
    -f /dev/stdin, node -r /dev/stdin: a file option or a preloaded module read from standard input); "absent" when no
    word names a program and no option supplies one (python3 < x.py, cat x.js | node); "unsure" when a word names one
    but an option the table does not know stands before it and may take that word as its value; None when the program
    is a file, inline code (-c, -e), a module (-m), or the words ask for help or a version. bun and deno read it only
    as bun run -, bun - and deno run -. The Python launcher's version selector (py -3) is not an option of Python's
    (interpreter_args)."""
    kind = interpreter_kind(prog)
    table = STDIN_PROGRAM_OPTIONS.get(kind)
    if table is None:
        return None
    args = interpreter_args(prog, args)
    if kind == "deno" or (kind == "bun" and args[:1] == ["run"]):
        if args[:1] != ["run"]:
            return None  # deno eval is inline code (inline_code), the other subcommands run no program text
        args = args[1:]
    files = table.get("files", set())
    known = table["value"] | table["attached"] | table["flags"] | table["other"] | table["stdin"]

    def stdin_value(name, value):
        # The value of an option that takes one: a path of standard input there is a program read from it.
        return (name in table["value"] or name in files) and value is not None and \
            bool(STDIN_PATH_RE.fullmatch(value))

    operand, unsure, i = None, False, 0
    while i < len(args):
        arg, step = args[i], 1
        following = args[i + 1] if i + 1 < len(args) else None
        if arg == "--":
            operand = following
            break
        if arg == "-" or not arg.startswith("-"):
            operand = arg
            break
        if arg.startswith("--"):
            name, eq, attached = arg.partition("=")
            if stdin_value(name, attached if eq else following):
                return "explicit"
            if name in table["other"]:
                return None
            if name in table["stdin"]:
                return "explicit"
            if name in table["value"] and not eq:
                step = 2
            elif name not in known and not eq:
                unsure = True
        elif table["combine"]:
            for k, letter in enumerate(arg[1:], 1):
                short = "-" + letter
                if stdin_value(short, arg[k + 1:] or following):
                    return "explicit"
                if short in table["other"]:
                    return None
                if short in table["stdin"]:
                    return "explicit"
                if short in table["value"]:
                    step = 1 if arg[k + 1:] else 2
                    break
                if short in table["attached"]:
                    break
                if short not in table["flags"]:
                    unsure = True
                    break
        else:
            short = arg[:2]
            if stdin_value(short, arg[2:] or following):
                return "explicit"
            if short in table["other"]:
                return None
            if short in table["stdin"]:
                return "explicit"
            if short in table["value"] and len(arg) == 2:
                step = 2
            elif short not in known:
                unsure = True
        i += step
    if operand is not None and UV_STDIN_SCRIPT_RE.fullmatch(operand):
        return "explicit"
    if operand is None:
        return None if kind in {"bun", "deno"} else "absent"
    return "unsure" if unsure else None


def in_place(prog, args):
    """Whether sed/perl/ruby edit their file arguments in place (-i, -i.bak, --in-place=SUF, -pi, -0pi)."""
    if prog in {"sed", "gsed"}:
        return any(re.match(r"^-[A-Za-z]*i", a) or a.startswith("--in-place") for a in args)
    if prog in {"perl", "ruby"}:
        return any(re.match(r"^-(?![IMmeExdCV-])[0-9A-Za-z.]*?i", a) for a in args)
    return False


def writes_files(words):
    """Whether the program writes the files named by its arguments (so arguments from xargs or find
    -exec are written)."""
    prog = program_name(program_spelling(words[0])) if words else ""
    if prog in WRITE_ALL_ARGS | WRITE_AFTER_FIRST_ARG | WRITE_LAST_ARG:
        return True
    if prog in IN_PLACE_EDITORS:
        return in_place(prog, words[1:])
    if prog in AWKS:
        return any(a in {"--inplace", "inplace"} for a in words[1:])
    return False


def inline_targets(command, args=(), prog=""):
    """Targets of inline interpreter code (-c, -e, the options of INLINE_CODE_OPTIONS, deno eval, or a here-document)
    that writes files or runs commands: its path literals, and its working directory. Called for a segment whose
    program `prog` is an interpreter (analyse); `args` are that program's words as the shell passes them, so a quoted
    or attached option (python3 '-c' ..., python3 -c'...') counts like one the raw text shows."""
    if not (re.search(r"\s-[A-Za-z]*(c|e)\s|<<", command) or any(re.match(r"-[A-Za-z]*[ce]", a) for a in args) or
            inline_code(prog, list(args)) is not None):
        return []
    if not inline_may_write(command):
        return []
    code = inline_code(prog, list(args))
    texts = [command] + ([code] if code is not None else [])
    found = [m for text in texts for m in inline_literal_writes(text)]
    found += shell_literals(command)
    if code is not None:
        found += code_literals(code)
    if "<<" in command:
        found += code_literals(command)  # a here-document's body is code with no shell quoting around it
    found = [m for m in found if INLINE_PATH_RE.fullmatch(m)]
    # The argument words are not filtered by INLINE_PATH_RE: they are the words the code receives, not literals
    # scraped from it, and a Windows path to an extensionless file (core\scripts\bedrock-gpt) has no "/" or ".", so
    # the shape check dropped it while its forward-slash spelling was judged. Each is a target like any other: a
    # plain word resolves against the working directory and is judged there.
    if code is not None and inline_computes_paths(code):
        found += inline_arguments(prog, list(args))
    return [loc()] + [m for m in dict.fromkeys(found) if not re.match(r"^[\w.+-]+://", m)]


# The literals inline_targets takes as paths: a string with a "/" or a "." and no quote or line break. They are read
# as each layer quotes them, never by pairing any quote with any other: the shell's quotes around the code first
# (shell_literals), then the code's own (code_literals). One scan pairing every quote with the next of either kind
# (PATH_LITERAL_RE) took the text between the shell's opening " and the code's first ' for a literal: for python3 -c
# "import sys; print('x'); open(sys.argv[1], 'w')" f it named "import sys; print(" and "); open(sys.argv[1], ", a
# piece of the code, as a write target; on Windows that name ends in a space, which winpaths refuses, so the command
# asked where it is quiet everywhere else (the second Windows run, 2026-12-09,
# TestInlineLiterals.test_a_literal_write_is_found_where_quotes_cannot_be_paired). The
# literal of every literal-path write (INLINE_LITERAL_WRITE_RE) is taken where the construct stands, whatever quote
# precedes it, so code whose quotes a scan cannot pair (a JavaScript /'/ regular expression) still names it.
INLINE_PATH_RE = re.compile(r"[^'\"\n]*[/.][^'\"\n]*")


def inline_literal_writes(text):
    """The path literal of each literal-path write construct in text (INLINE_LITERAL_WRITE_RE)."""
    found = []
    for match in INLINE_LITERAL_WRITE_RE.finditer(text):
        quote = next(g for g in match.groups() if g)
        whole = match.group(0)
        start = whole.index(quote) + 1
        found.append(whole[start:whole.index(quote, start)])
    return found


def shell_literals(command):
    """The literals of a shell command's quoted spans, paired as the shell pairs them ('...' takes every character to
    the next ', "..." honours its backslash escapes, a backslash outside quotes escapes the next character). A span
    holding a quote is text in another language (inline code): its own literals are read from it (code_literals)
    rather than the span as one. A quote that does not close is a character, and the scan goes on after it."""
    found, i = [], 0
    while i < len(command):
        ch = command[i]
        if ch == "\\":
            i += 2
            continue
        if ch in "'\"":
            j = i + 1
            while j < len(command) and command[j] != ch:
                j += 2 if ch == '"' and command[j] == "\\" else 1
            if j < len(command):
                raw = command[i + 1:j]
                text = raw if ch == "'" else re.sub(r'\\(?:([\\"$`])|\n)', lambda m: m.group(1) or "", raw)
                found += code_literals(text) if ("'" in text or '"' in text) else [raw]
                i = j + 1
                continue
        i += 1
    return found


def code_literals(code):
    """The string literals of inline code, each quote paired with the next of its own kind on its line (a backslash
    escapes the next character): a quote not closed on its line (an apostrophe in a comment) opens nothing, and the
    scan goes on after it."""
    found, i = [], 0
    while i < len(code):
        ch = code[i]
        if ch in "'\"":
            j = i + 1
            while j < len(code) and code[j] not in (ch, "\n"):
                j += 2 if code[j] == "\\" else 1
            if j < len(code) and code[j] == ch:
                found.append(code[i + 1:j])
                i = j + 1
                continue
        i += 1
    return found


def inline_may_write(code):
    """Whether inline interpreter code may write files or run commands. Ruled out only when nothing in its text can:
    INLINE_WRITE_RE finds no write, INLINE_DYNAMIC_RE no code decided at run time, and every open() reads, which
    takes a path alone or with a literal "r", "rb" or "rt" mode, encoding, errors or newline. A method call .open()
    (pathlib's Path.open takes the mode first) reads only with no argument or a literal read mode. Anything else, an
    argument list the scan cannot split included, counts as a writer (fail closed)."""
    if INLINE_WRITE_RE.search(code) or INLINE_DYNAMIC_RE.search(code):
        return True
    for match in INLINE_OPEN_RE.finditer(code):
        args = call_arguments(code, match.end())
        if args is None:
            return True
        rest = args if match.group(1) else args[1:]
        if not all(INLINE_READ_ARG_RE.match(arg) for arg in rest):
            return True
    return False


# Inline code that runs commands, whose writes no text scan can follow.
INLINE_RUNS_RE = re.compile(r"\bos\.(?:system|popen|exec\w*|spawn\w*)|subprocess|\bpty\.|child_process|execSync|"
                            r"execFileSync|spawnSync|IO\.popen|\bsystem\(|Kernel\.exec|`|"
                            r"\b(?:shell_exec|passthru|proc_open|popen)\s*\(|"
                            r"(?<![\w.>:$@%])(?:system|exec)\s+[\"'$@(\w]|"
                            r"\bqx\s*[^\w\s]|%x[({\[<|!/]|\bspawn\s*[(\"']|\bDeno\.(?:run|Command)\b|"
                            r"\bBun\.(?:spawn|spawnSync|\$)")
# The write constructs whose path is a string literal in the code (that literal is itself a write target,
# inline_targets): open('p', 'w'), Path('p').write_text(...), fs.writeFileSync('p', ...), File.write('p', ...). The
# literal must be plain: one holding a backslash (an escape: \x6e, \u006e, \N{...}, \156) spells another path than its
# text shows, and a prefixed one (b'', r'', f'', rb'') does not match, since the quote must follow the bracket; such
# a write counts as computing its path (inline_computes_paths).
INLINE_LITERAL_WRITE_RE = re.compile(
    r"\bopen\s*\(\s*(['\"])[^'\"\n\\]*\1\s*,\s*(?:mode\s*=\s*)?['\"](?:[rwax]\+|[wax])[tb]?['\"]|"
    r"\bPath\s*\(\s*(['\"])[^'\"\n\\]*\2\s*\)\s*\.\s*(?:write_text|write_bytes|touch|mkdir|unlink|rmdir|chmod)\s*\(|"
    r"\b(?:writeFileSync|appendFileSync)\s*\(\s*(['\"])[^'\"\n\\]*\3(?=\s*,)|"
    r"\bFile\.write\s*\(\s*(['\"])[^'\"\n\\]*\4(?=\s*,)")


def inline_computes_paths(code):
    """Whether inline code that may write (inline_may_write) computes where: it runs commands (INLINE_RUNS_RE) or
    decides at run time (INLINE_DYNAMIC_RE), or not every write INLINE_WRITE_RE finds is one of the literal-path forms
    of INLINE_LITERAL_WRITE_RE (an open() whose mode is not a literal counts as such a write). Code spelling every path
    it writes is judged by those paths and its working directory as on disk; the rest creates paths its input names
    (tree_writer)."""
    if not inline_may_write(code):
        return False
    if INLINE_RUNS_RE.search(code) or INLINE_DYNAMIC_RE.search(code):
        return True
    writes = sum(1 for _ in INLINE_WRITE_RE.finditer(code))
    return writes == 0 or writes > sum(1 for _ in INLINE_LITERAL_WRITE_RE.finditer(code))


def call_arguments(code, start):
    """The top-level arguments of the call whose "(" ends just before start, as text, or None when the call does not
    close (or a quote inside it does not)."""
    args, depth, quote, begin, i = [], 0, None, start, start
    while i < len(code):
        ch = code[i]
        if quote:
            if ch == "\\":
                i += 1
            elif ch == quote:
                quote = None
        elif ch in "'\"":
            quote = ch
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                args.append(code[begin:i])
                return [a for a in args if a.strip()]  # an empty list for f(), no empty one for f(a,)
            depth -= 1
        elif ch == "," and depth == 0:
            args.append(code[begin:i])
            begin = i + 1
        i += 1
    return None


# The names of the gate's entrypoints as inline code may spell them (inline_names_gate): without their .py, so a name
# completed at run time ('spec-approval-gate' + '.py') is still seen; a name built from smaller pieces is not.
GATE_SCRIPT_STEMS = tuple(os.path.splitext(n)[0] for n in (os.path.basename(HOOK_FILE), "ifs-pretool.py"))


def inline_names_gate(code):
    """Whether inline interpreter code names the gate's folder (its absolute path, in either separator) or the stem
    of one of its entrypoints (GATE_SCRIPT_STEMS), compared case folded: Windows opens SPEC-APPROVAL-GATE.PY. as
    the script, and a trailing dot or space is no part of the stem. A name assembled from pieces shorter than a stem
    is not found."""
    text = code.casefold().replace("\\", "/")
    if any(stem.casefold() in text for stem in GATE_SCRIPT_STEMS):
        return True
    dirs = {GATE_DIR, roots()["gate_dir"]}
    return any(d.casefold().replace("\\", "/") in text for d in dirs if d)


def msys_spelling(path):
    """A drive path as Git Bash's mount table names it, /c/x for C:\\x; None for any other path."""
    drive, rest = os.path.splitdrive(path)
    if len(drive) != 2 or drive[1] != ":":
        return None
    return "/" + drive[0].lower() + rest.replace(os.sep, "/")


def touches_gate(command, segments):
    """A denial when the command runs the gate's own entrypoint (which could record a forged approval) or
    names its state directory; else None. The gate's code may still be read (cat, git diff)."""
    r = roots()
    data_root = os.environ.get("CLAUDE_PLUGIN_DATA") or "\0"
    state_dirs = {STATE_DIR, os.path.join(data_root, "spec-approval-gate"),
                  os.path.join(data_root, "review-isolation")}
    state_dirs |= set(STATE_NAME_ROOTS) | {r["state_dir"]} | set(r["name_roots"])
    if WINDOWS:
        # Git Bash names a drive path as C:/x or /c/x as well as C:\x (the command text is searched, not only the
        # resolved targets, and a read such as ls or cat has none): every state directory in those spellings too.
        state_dirs |= {form for d in state_dirs for form in (d.replace(os.sep, "/"), msys_spelling(d)) if form}
    texts = [command] + [" ".join(w) for w, _t, _c in segments] + [t for _w, ts, _c in segments for t in ts]
    folded = [t.casefold() for t in texts]
    # A state directory on a volume that folds case is named by its name in any case (name_folds; unknown folds).
    if any(d in text for d in state_dirs for text in texts) or any(
            d.casefold() in text for d in state_dirs if name_folds(d) is not False for text in folded) or \
            STATE_ENV_RE.search(command) or any(STATE_ENV_RE.search(w) for ws, _t, _c in segments for w in ws):
        return (f"spec-approval-gate (K22): the command names the gate's state directory ({STATE_DIR}), the "
                "isolation hook's reviewer registrations or the activation records, or sets the variable that "
                "locates them, which only the hooks themselves read and write.")
    runners = SHELLS | {"source", ".", "exec", HOOK_BASENAME, DISPATCHER_BASENAME}
    names = (HOOK_BASENAME, HOOK_FILE, DISPATCHER_BASENAME, DISPATCHER_FILE)
    scripts = (HOOK_FILE, DISPATCHER_FILE, r["hook_file"], r["dispatcher_file"])
    named = any(n in command for n in names)
    for words, _targets, cwd in segments:
        # The words as the shell passes them on (quotes joined, variables expanded), and what each names on
        # disk: spec-approval-''gate.py, "$g-gate.py", a symlink to the script and, where the volume folds case,
        # SPEC-APPROVAL-GATE.PY are all the script; on Windows so is SPEC-APPROVAL-GATE.PY. or a ::$DATA stream of
        # it, which Windows opens as the script (names_script).
        named = named or any(any(n in w for n in names) or (may_name_script(w) and names_script(w, cwd, scripts))
                             for w in words)
    if named:
        # Where the gate's directory folds case (the volume the system's programs are usually on too),
        # SPEC-APPROVAL-GATE.PY and PYTHON3 run the script as well.
        folding = name_folds(r["gate_dir"]) is not False
        folded_runners = {n.casefold() for n in runners} if folding else set()
        for words, _targets, _cwd in segments:
            # program_name: py.exe and python3.exe are the interpreters py and python3 on every host.
            prog = program_name(words[0]) if words else ""
            if prog in runners or is_interpreter(prog) or (
                    folding and (prog.casefold() in folded_runners or is_interpreter(prog.casefold()))):
                return ("spec-approval-gate (K22): the command runs the approval gate's own script, whose "
                        "events only Claude Code may send; an approval comes only from the user's reply.")
    return None


def windows_name(component):
    """A path component as Windows opens it, for comparing names: its stream suffix (::$DATA, :name:$DATA) removed,
    then its trailing dots and spaces (which Win32 drops), repeated until neither is left, then folded to one case
    (NTFS names are matched without regard to case by default). SPEC-APPROVAL-GATE.PY. and
    spec-approval-gate.py::$DATA both become spec-approval-gate.py."""
    text = component
    while True:
        folded = text.split(":", 1)[0].rstrip(". ")
        if folded == text:
            return text.casefold()
        text = folded


def names_script(word, cwd, scripts):
    """Whether a word holding "/" (or ending in .py) names one of the gate's scripts on disk. A word the Windows path
    rules refuse (winpaths.check_spelling, through resolve_shell) cannot be resolved, so it is judged by the name
    Windows would open: its last component counts as the script when, as windows_name reads it (case folded, stream
    suffix and trailing dots and spaces removed), it is the name of one of the scripts, wherever its directory is
    (fail closed: the file the word opens is not looked up); so does any component that may be an 8.3 short name
    (SPEC-A~1.PY), which the gate cannot expand. Any other refused word is not the script: a URL
    (https://example.com/), a revision and path (HEAD:src/a.py), an s3:// location."""
    try:
        return resolve_shell(word, cwd) in scripts
    except ValueError:
        parts = re.split(r"[\\/]", literal(word))
        if any(winpaths().SHORT_NAME_RE.search(part) for part in parts):
            return True
        return windows_name(parts[-1]) in {windows_name(os.path.basename(s)) for s in scripts}


def may_name_script(word):
    """Whether a command word is worth resolving as a path to the gate's scripts (names_script): it holds a
    separator, or its last component, as Windows opens it on Windows (windows_name), ends in .py."""
    if "/" in word:
        return True
    if not WINDOWS:
        return word.casefold().endswith(".py")
    return "\\" in word or windows_name(re.split(r"[\\/]", word)[-1]).endswith(".py")


# Shell builtins whose external namesakes change nothing in the shell (macOS ships /usr/bin/cd): a program word
# that the file system finds as one of these only under another case runs the external, never the builtin.
SHELL_STATE_BUILTINS = {"cd", "pushd", "popd", "export"}


def program_spelling(word, cwd=None):
    """A program word spelled as the file system holds the program the shell runs for it, when the shell finds it
    only under another case (RM runs /bin/rm where the volume folds case), so the analysis classifies it as that
    program; any other word unchanged. Only a word holding a capital letter is looked up, so an ordinary command
    costs nothing: a bare name on the hook's PATH (the first directory holding it, as the shell searches), a path
    from cwd (without one, a relative path stays as it is). A name the shell would take as a builtin
    (SHELL_STATE_BUILTINS) is kept."""
    if not word or word == word.lower() or DYNAMIC_RE.search(word):
        return word
    text = literal(os.path.expanduser(word))
    if "/" in text:
        if not os.path.isabs(text) and cwd is None:
            return word
        where = text if os.path.isabs(text) else os.path.join(cwd, text)
        head, tail = os.path.split(where)
        if not tail or not os.path.lexists(where):
            return word
        spelled = os.path.basename(ondisk(os.path.join(os.path.realpath(head), tail)))
        return word if spelled == tail else os.path.join(os.path.dirname(text), spelled)
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        if directory and os.path.isabs(directory) and os.path.lexists(os.path.join(directory, text)):
            spelled = os.path.basename(ondisk(os.path.join(os.path.realpath(directory), text)))
            return word if spelled == text or spelled in SHELL_STATE_BUILTINS else spelled
    return word


def program_layers(words, cwd=None):
    """Every execution layer of a command: after assignments, after each wrapper (env -S splits its
    string), after each runner (npx, uvx, uv run, uv tool run, npm exec, pnpm dlx) and after python -m. The last
    layer is the real program. Each layer's program word is spelled as the file system holds it (program_spelling)."""
    def drop_assignments(seq):
        # Leading assignments, the reserved words that precede a command (then rm ..., do touch ...), and a
        # function definition's `function NAME` (its body is the command analysed here).
        while seq and (re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", seq[0]) or seq[0] in RESERVED_WORDS or
                       seq[0] == "function"):
            seq = seq[2:] if seq[0] == "function" else seq[1:]
        if seq:
            seq = [program_spelling(seq[0], cwd)] + seq[1:]
        return seq

    out = drop_assignments(list(words))
    layers = [out] if out else []
    changed = True
    while out and changed:
        changed = False
        base = program_name(out[0])
        if base == "env":
            out, changed = drop_assignments(env_options(out[1:])[1]), True
        elif base in WRAPPERS:
            rest = out[1:]
            while rest and (rest[0].startswith("-") and rest[0] != "--" or
                            re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", rest[0])):
                rest = rest[2:] if rest[0] in WRAPPER_OPTS_WITH_VALUE else rest[1:]
            rest = drop_assignments(rest)
            if rest and rest[0] == "--":
                rest = rest[1:]
            out, changed = rest, True
        elif base in {"uv", "uvx"}:
            split = uv_run_split(out[1:], tool=base == "uvx")
            if split and split[1]:
                out, changed = split[1], True
        elif base in RUNNERS or (base in {"npm", "pnpm"} and len(out) > 1 and out[1] in {"exec", "dlx"}):
            rest = out[1:] if base in RUNNERS else out[2:]
            while rest and rest[0].startswith("-") and rest[0] != "--":
                rest = rest[2:] if rest[0] in {"--with", "--from", "--package", "-p", "--python", "--with-requirements"} \
                    else rest[1:]
            if rest and rest[0] == "--":
                rest = rest[1:]
            out, changed = rest, bool(rest)
        elif interpreter_kind(base) == "python" and interpreter_args(base, out[1:])[:1] == ["-m"] and \
                len(interpreter_args(base, out[1:])) > 1:
            out, changed = interpreter_args(base, out[1:])[1:], True
        if changed and out:
            layers.append(out)
    return layers


def program_words(words):
    """The real program of a command (the last execution layer)."""
    layers = program_layers(words)
    return layers[-1] if layers else []


def non_options(args):
    """The operands: words that are not options, and every word after `--` (touch -- -name)."""
    out = []
    for i, arg in enumerate(args):
        if arg == "--":
            return out + list(args[i + 1:])
        if not arg.startswith("-"):
            out.append(arg)
    return out


def option_value(args, *names):
    """The value of the first of the named options: `-t DIR`, `--opt=VALUE`, and a one-letter option's attached
    value (`-tDIR`)."""
    for i, arg in enumerate(args):
        if arg == "--":
            break
        for name in names:
            if arg == name and i + 1 < len(args):
                return args[i + 1]
            if arg.startswith(name + "="):
                return arg.split("=", 1)[1]
            if len(name) == 2 and name[0] == "-" and name[1] != "-" and arg.startswith(name) and len(arg) > 2:
                return arg[2:]
    return None


GIT_OPTS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix"}
# What makes a git command opaque (git_opaque) is one table shared with the PowerShell allowlist
# (ps_analysis.git_read_only): ps_tables.json "native" "git" (git_table). Its global options that change neither the
# configuration git obeys nor the repository it reads it from are --no-pager and -P; every other one is opaque: -c
# and --config-env set configuration that names programs (core.fsmonitor, core.pager, diff.external, an alias
# starting with "!"), -C, --git-dir and --work-tree point git at another repository and the configuration it holds,
# --exec-path at other programs, -p (--paginate) starts the pager. Every GIT_* environment variable but the plain
# ones (GIT_CONFIG_PARAMETERS, GIT_CONFIG_COUNT and GIT_CONFIG_KEY_n, GIT_CONFIG_GLOBAL, GIT_DIR, GIT_WORK_TREE,
# GIT_EXEC_PATH, GIT_PAGER, GIT_EXTERNAL_DIFF, GIT_SSH_COMMAND, GIT_TRACE* writing to a file ...) is opaque, and so
# are the general variables git takes a program from. Subcommand options start a program: an external diff
# helper, textconv and filter drivers, a pager given on the command line, a remote's upload-pack or receive-pack
# run locally for a path remote, archive's remote command, rebase's commands, difftool's command; for init and clone
# a template directory, whose hooks the new repository runs, and clone's configuration (commit --template only
# names a message file); the same as one-letter options by subcommand (a cluster such as -nO counts). Subcommands
# start another program or reach another repository (a diff or merge tool, a web server or browser, a mail
# program, hooks, a daemon, the commands filter-branch or for-each-repo is given), and forms run the commands they
# are given. A subcommand git does not have built in may be an alias or a git-<name> program on PATH.
GIT_TABLE_LISTS = ("known_subcommands", "plain_global_options", "plain_environment", "program_environment",
                   "program_options", "program_subcommands", "help_options", "work_tree_writers")
GIT_TABLE_MAPS = ("program_options_by_subcommand", "program_short", "program_forms", "abbreviation_exceptions",
                  "path_writers")
# The shape of a path_writers entry (git_path_targets): its keys and the kinds of path a value or an operand is.
GIT_PATH_KINDS = ("file", "directory", "prefix")
GIT_PATH_LISTS = ("values", "requires", "nothing_with", "unresolved")
GIT_PATH_FORM_KEYS = ("options", "operands", "default")


def git_table():
    """ps_tables.json "native" "git", loaded once per process and checked for its shape: every key of
    GIT_TABLE_LISTS a list of strings, every key of GIT_TABLE_MAPS an object (ValueError otherwise, which denies the
    call). The set-valued entries come back as frozensets."""
    if "git_table" not in _LOADED:
        path = os.path.join(GATE_DIR, "ps_tables.json")
        with open(path, encoding="utf-8") as fh:
            native = json.load(fh).get("native")
        spec = native.get("git") if isinstance(native, dict) else None
        if not isinstance(spec, dict):
            raise ValueError(f"{path}: native.git must be an object")
        table = {}
        for key in GIT_TABLE_LISTS:
            value = spec.get(key)
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                raise ValueError(f"{path}: native.git.{key} must be a list of strings")
            table[key] = frozenset(value)
        for key in GIT_TABLE_MAPS:
            value = spec.get(key)
            if not isinstance(value, dict):
                raise ValueError(f"{path}: native.git.{key} must be an object")
            table[key] = value
        for sub, entry in table["path_writers"].items():
            why = git_path_spec_error(entry)
            if why:
                raise ValueError(f"{path}: native.git.path_writers.{sub} {why}")
        _LOADED["git_table"] = table
    return _LOADED["git_table"]


def git_path_spec_error(entry):
    """What is wrong with a path_writers entry (ps_tables.json native.git), or None: an object with an anchor of cwd
    or top; values, requires, nothing_with and unresolved lists of strings; aliases an object of option to the long
    option it stands for (merge-file -p is --stdout); options an object of option to path kind
    (GIT_PATH_KINDS); operands a list of path kinds or nulls; default "directory" or a list of strings; forms an
    object of form to an object holding only options, operands and default, of those shapes. A table the gate cannot
    read in full denies the call (git_table)."""
    def part_error(part, keys):
        if not isinstance(part, dict) or set(part) - set(keys):
            return f"must be an object of {', '.join(keys)}"
        options = part.get("options", {})
        if not isinstance(options, dict) or any(k not in GIT_PATH_KINDS for k in options.values()):
            return f"options must map each option to one of {', '.join(GIT_PATH_KINDS)}"
        operands = part.get("operands", [])
        if not isinstance(operands, list) or any(k is not None and k not in GIT_PATH_KINDS for k in operands):
            return f"operands must be a list of {', '.join(GIT_PATH_KINDS)} or null"
        default = part.get("default", [])
        if default != "directory" and not (isinstance(default, list) and all(isinstance(p, str) for p in default)):
            return 'default must be "directory" or a list of paths'
        return None

    why = part_error(entry, ("anchor", "forms", "aliases") + GIT_PATH_LISTS + GIT_PATH_FORM_KEYS)
    if why:
        return why
    aliases = entry.get("aliases", {})
    if not isinstance(aliases, dict) or not all(isinstance(k, str) and isinstance(v, str) and v.startswith("--")
                                                for k, v in aliases.items()):
        return "aliases must map each option to the long option it stands for"
    if entry.get("anchor") not in ("cwd", "top"):
        return "needs an anchor of cwd or top"
    for key in GIT_PATH_LISTS:
        value = entry.get(key, [])
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            return f"{key} must be a list of strings"
    forms = entry.get("forms", {})
    if not isinstance(forms, dict):
        return "forms must be an object"
    for form, part in forms.items():
        why = part_error(part, GIT_PATH_FORM_KEYS)
        if why:
            return f"form {form} {why}"
    return None


def git_spelled(name, names, sub, table):
    """The option of `names` that the long option `name` (its value removed) spells, or None: the option itself, or
    an abbreviation of it, since git's option parser takes any unambiguous prefix of a long option (git ls-remote
    --upload-p=CMD runs CMD; git config --glob is --global). A name that is a real option of `sub` a listed one
    merely starts with (table abbreviation_exceptions: grep --text is not --textconv) spells none."""
    if name in names:
        return name
    if not name.startswith("--") or len(name) < 3 or sub in table["abbreviation_exceptions"].get(name, ()):
        return None
    return next((full for full in sorted(names) if full.startswith(name)), None)


# git config: the forms that only read, the options that write, and the options that take a value.
GIT_CONFIG_READ_FORMS = {"get", "list"}
GIT_CONFIG_WRITE_FORMS = {"set", "unset", "rename-section", "remove-section", "edit"}
GIT_CONFIG_READ_OPTIONS = {"--get", "--get-all", "--get-regexp", "--get-urlmatch", "--get-color", "--get-colorbool",
                           "--list", "-l"}
GIT_CONFIG_WRITE_OPTIONS = {"--add", "--unset", "--unset-all", "--replace-all", "--rename-section",
                            "--remove-section", "--edit", "-e"}
GIT_CONFIG_VALUE_OPTIONS = {"--file", "-f", "--blob", "--type", "--default", "--comment", "--value", "--url"}
GIT_CONFIG_SHARED_SCOPES = {"--global", "--system", "--file", "-f"}
GIT_CONFIG_SHORT_WITH_VALUE = {"f"}  # git config's one one-letter option that takes a value (-f FILE, -fFILE)


def git_global_options(args):
    """git's global options, read in order as git reads them before its subcommand: ([(name, value, joined)], the
    index of the subcommand). An option of GIT_OPTS_WITH_VALUE takes the next word as its value (-C DIR, -c
    KEY=VALUE, --git-dir DIR), a long one also after "=" (--git-dir=DIR, joined); any other has no value unless
    "=" gives it one (--exec-path=DIR). git_split, git_unusual_options and git_targets all read the options here."""
    options, i = [], 0
    while i < len(args) and args[i].startswith("-"):
        arg = args[i]
        name, eq, value = arg.partition("=")
        if arg in GIT_OPTS_WITH_VALUE:
            options.append((arg, args[i + 1] if i + 1 < len(args) else None, False))
            i += 2
            continue
        options.append((name, value, True) if eq else (arg, None, False))
        i += 1
    return options, i


def git_split(args):
    """(global options, subcommand, its arguments) of git's arguments: the global options come before the
    subcommand, each with its value (-C DIR, -c KEY=VALUE)."""
    i = git_global_options(args)[1]
    rest = args[i:]
    return args[:i], (rest[0] if rest else ""), rest[1:]


def git_directories(options):
    """Where git's global options (git_global_options) lead it: (the directory -C moves git to, --git-dir's value,
    --work-tree's), each None when not given and each relative value placed as git places it. git changes directory
    at each -C as it reads it, so a later relative -C is relative to the earlier ones (git -C a -C b runs in a/b),
    and --git-dir and --work-tree, which git reads after every -C, are relative to the directory they lead to."""
    where, git_dir, work = None, None, None
    for name, value, _joined in options:
        if value is None:
            continue
        if name == "-C":
            where = joined_directory(where, value) if value else where  # -C "" leaves git where it is
        elif name == "--git-dir":
            git_dir = value
        elif name == "--work-tree":
            work = value
    return (where, joined_directory(where, git_dir) if git_dir else git_dir,
            joined_directory(where, work) if work else work)


def git_unusual_options(options, cwd, homes=()):
    """The global options of `options` (a value joined to its option: -C DIR becomes -C=DIR) left once -C, --git-dir
    and --work-tree that keep git in a known work tree are dropped (git_same_repository): git -C ai-planning status
    reads the same repository and configuration as git status there, and git -C <project> diff from a directory
    outside it reads the project's, so neither is more opaque than git status. Repeated -C options are judged as the
    one directory they lead to together, and --git-dir and --work-tree from there (git_directories). One that leads
    to another work tree (a nested .git, a bare repository, another repository), holds an unexpanded value, or comes
    without cwd stays, once, at its first place: -C=<the directory every -C leads to>."""
    parsed = git_global_options(options)[0]
    placed = dict(zip(("-C", "--git-dir", "--work-tree"), git_directories(parsed)))
    out, seen = [], set()
    for name, value, _joined in parsed:
        if name in placed and value is not None:
            if name in seen:
                continue
            seen.add(name)
            value = placed[name]
            if value is None or (cwd is not None and git_same_repository(name, value, cwd, homes)):
                continue
        out.append(name if value is None else f"{name}={value}")
    return out


def git_homes(cwd, state):
    """The directories whose repositories git may be led into (-C, --git-dir, --work-tree, a cd) without being opaque:
    the call's working directory, and in plugin mode the repositories gated skills were started in (state
    "activated_repos", activate). A repository the session knows only because a plan was written into its
    ai-planning/ is not one: any repository's ai-planning/ can be written, so a plan written there would let git -C
    run that repository's configuration (core.fsmonitor, an alias, a pager). Skill mode (--rules) has no activation:
    its only record of the session's projects is the plans written, so there the project repositories count."""
    if PLUGIN_MODE["on"]:
        return list(dict.fromkeys([cwd] + list(state.get("activated_repos", []))))
    return list(dict.fromkeys([cwd] + list(state["repos"])))


def git_same_repository(name, value, cwd, homes=()):
    """Whether -C VALUE or --work-tree VALUE (read as resolve_shell reads it in cwd) lies in the work tree holding
    cwd or in the work tree holding one of `homes`, or --git-dir VALUE is the .git of such a work tree; False for an
    unexpanded or unresolvable value. `homes` are the directories whose repositories the session already runs git
    in (git_homes: its working directory and the repositories gated skills were started in), so a
    reviewer's git -C <repository> from a working directory outside it reads the configuration of the project it
    reviews, not another one."""
    if not value or DYNAMIC_RE.search(value):
        return False
    try:
        where = resolve_shell(value, cwd)
        trees = [work_tree_root(resolve_shell(d, cwd)) for d in (".", *homes)]
        if name == "--git-dir":
            return any(where == resolve_shell(os.path.join(tree, ".git"), cwd) for tree in trees)
    except (ValueError, OSError):
        return False
    return any(git_tree_holds(tree, where) for tree in trees)


def git_tree_holds(tree, directory):
    """Whether git run in `directory` reads the repository of `tree` (a work_tree_root answer): the nearest
    repository at or above directory (a .git, or a bare repository's layout: holds_repository) is tree's, or, where
    tree holds none (a working directory outside every repository), directory lies under tree with none between them
    (git then finds none, as in tree)."""
    root = work_tree_root(directory)
    if root == tree:
        return True
    return under(directory, tree) and not holds_repository(root)


def git_elsewhere(directory, homes):
    """Why git run in `directory` is opaque because of where it runs, or None: a directory a cd, pushd or env -C of
    the same command led to whose repository is not one the session runs git in already (git_same_repository's
    homes). cd ../other && git status obeys ../other's configuration as git -C ../other status does."""
    try:
        here = resolve_shell(".", directory)  # as the file system holds it, like the homes (a /var link on macOS)
        if any(git_tree_holds(work_tree_root(resolve_shell(home, directory)), here) for home in homes):
            return None
    except (ValueError, OSError):
        pass
    return (f"git in {directory}, which an earlier part of the command changed to, outside the repository holding "
            "the working directory and the project repositories, whose configuration can name programs git runs")


def git_opaque(args, environment, cwd=None, homes=()):
    """Why a git command is opaque to the analysis, or None: what it runs depends on something the command line does
    not show (the table: git_table). A global option other than --no-pager and -P; a variable of `environment` (the
    names the command assigns or passes to it; on Windows in any letter case, as Windows reads them) that names
    git's configuration, repository or a program; a subcommand git does not have built in (an alias, a git-<name>
    program on PATH); a subcommand or form that starts a program or reaches another repository; a request for help
    (git help, --help, a lone -h), which opens a manual page, a browser or a pager; a subcommand option that starts
    a program, spelled in full or abbreviated (git_spelled). -C, --git-dir and --work-tree count only when they lead
    out of the repositories of cwd and `homes` (git_unusual_options). git config in a write form with a shared scope
    (--global, --system, --file) and git config --edit change what every later git command runs. A configuration
    the repository or the user already holds is not seen here (git status obeys it too)."""
    table = git_table()
    options, sub, rest = git_split(args)
    unusual = [o for o in git_unusual_options(options, cwd, homes)
               if o.partition("=")[0] not in table["plain_global_options"]]
    if unusual:
        return (f"git with the global option {unusual[0].partition('=')[0]} (-c and --config-env set configuration "
                "that names programs git runs, and -C, --git-dir and --work-tree point it at another repository "
                "and its configuration; before approval only --no-pager or -P may be given)")
    names = {n.upper() for n in environment} if WINDOWS else set(environment)
    named = sorted(n for n in names if (n.startswith("GIT_") and n not in table["plain_environment"])
                   or n in table["program_environment"])
    if named:
        return (f"git with the variable {named[0]} set, which names a configuration, a repository or a program git "
                "runs")
    if sub in table["program_subcommands"]:
        return f"git {sub}, which starts another program or reaches another repository"
    if sub and sub not in table["known_subcommands"]:
        return (f"git {sub}, which is not one of git's own commands (an alias from the configuration, or a git-{sub} "
                "program on PATH)")
    operands = non_options(rest)
    form = table["program_forms"].get(sub)
    if form and operands[:1] == [form]:
        return f"git {sub} {operands[0]}, which runs the command it is given"
    if rest == ["-h"]:
        return f"git {sub} -h, a request for help, which can start a pager"
    starts = table["program_options"] | frozenset(table["program_options_by_subcommand"].get(sub, ()))
    short = table["program_short"].get(sub, "")
    for arg in rest:
        if arg == "--":
            break
        name = arg.partition("=")[0]
        if name in table["help_options"]:
            return f"git {sub} with {name}, which opens a manual page or a browser"
        full = git_spelled(name, starts, sub, table)
        if full:
            return f"git {sub} with {name}" + ("" if full == name else f" ({full})") + ", which starts a program"
        if short and re.match(r"^-[A-Za-z]*[%s]" % re.escape(short), arg):
            return f"git {sub} with {arg}, which starts a program"
    if sub == "config":
        form = git_config_form(rest)
        if form == "edit":
            return "git config --edit, which starts an editor"
        if form == "write" and git_config_shared(rest):
            return ("git config writing a configuration outside the repository (--global, --system or --file), "
                    "which names programs later git commands run")
    return None


def git_config_cluster(arg):
    """The one-letter options of a git config word, as git's option parser reads them: -lz is -l and -z, and -f
    takes the rest of the word as its value (-fFILE) or, when nothing follows it, the next word (-lf FILE). Returns
    (the letters up to and including the one that takes a value, whether that value is the next word); ("", False)
    for any word that is not a one-letter cluster."""
    if len(arg) < 2 or arg[0] != "-" or arg[1] == "-":
        return "", False
    for k, letter in enumerate(arg[1:], 1):
        if letter in GIT_CONFIG_SHORT_WITH_VALUE:
            return arg[1:k + 1], not arg[k + 1:]
    return arg[1:], False


def git_config_says(arg, names, table):
    """Whether a git config word gives one of the options `names`: the option itself, an abbreviation of a long one
    (git_spelled: git config --ed is --edit), or a letter of a one-letter cluster (git config -fFILE is -f FILE,
    -le holds -e)."""
    return arg in names or bool(git_spelled(arg.partition("=")[0], names, "config", table)) or \
        any("-" + letter in names for letter in git_config_cluster(arg)[0])


def git_config_form(args):
    """"read", "write" or "edit": what git config does with these arguments (its subcommand form, else its legacy
    options, else one operand reads a key and two or more set it). An option counts also when abbreviated, as git
    reads it (git config --ed is --edit), or within a cluster of one-letter options (git_config_cluster); where an
    abbreviation could be a writing and a reading option, it writes."""
    table = git_table()

    def spells(arg, names):
        return git_config_says(arg, names, table)

    operands, i = [], 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            operands += args[i + 1:]
            break
        if git_config_cluster(arg)[1] or ("=" not in arg and not git_config_cluster(arg)[0] and
                                          spells(arg, GIT_CONFIG_VALUE_OPTIONS)):
            i += 2
            continue
        if not arg.startswith("-"):
            operands.append(arg)
        i += 1
    if operands[:1] == ["edit"] or any(spells(a, {"-e", "--edit"}) for a in args):
        return "edit"
    if operands[:1] and operands[0] in GIT_CONFIG_READ_FORMS:
        return "read"
    if operands[:1] and operands[0] in GIT_CONFIG_WRITE_FORMS:
        return "write"
    if any(spells(a, GIT_CONFIG_WRITE_OPTIONS) for a in args):
        return "write"
    if any(spells(a, GIT_CONFIG_READ_OPTIONS) for a in args):
        return "read"
    return "write" if len(operands) >= 2 else "read"


def git_config_shared(args):
    """Whether git config's arguments name a shared scope (--global, --system, --file, -f), also abbreviated (git
    config --glob is --global) or attached to its value (-fFILE, git_config_says)."""
    table = git_table()
    return any(git_config_says(a, GIT_CONFIG_SHARED_SCOPES, table) for a in args)


def git_output(sub, rest):
    """The file a git command writes its output to, as a list of at most one (value, joined) pair: --output FILE
    (diff, log, show, format-patch, range-diff, archive), also abbreviated (archive --out=FILE), and archive's -o FILE,
    in a cluster too (-vo FILE, -9oFILE: archive's other one-letter options, -v, -l and the compression levels, take
    no value). git's option parser keeps the last of a repeated option, so git archive -o a.tar -o b.tar writes only
    b.tar: every one given is read and the last returned. joined: the value was part of the option's word
    (--output=FILE, -oFILE), where the shell expands no ~. A value missing at the end of the words is none."""
    found, i = [], 0
    while i < len(rest):
        arg = rest[i]
        if arg == "--":
            break
        following = (rest[i + 1], False) if i + 1 < len(rest) else None
        name, eq, value = arg.partition("=")
        cluster = re.fullmatch(r"-[0-9vl]*o(.*)", arg, re.S) if sub == "archive" else None
        if name.startswith("--") and len(name) > 2 and "--output".startswith(name):
            found = [(value, True)] if eq else [following] if following else []
            i += 0 if eq else 1
        elif cluster:
            found = [(cluster.group(1), True)] if cluster.group(1) else [following] if following else []
            i += 0 if cluster.group(1) else 1
        i += 1
    return found


def git_anchored(value, joined, anchor):
    """The path git writes for the option value or operand `value`: a relative one is relative to `anchor` (the
    directory git runs in after -C, or the top of its work tree, git_path_targets; None for the directory the command
    runs in). An absolute path, and a ~ the shell expands (at the start of a word of its own), are kept as they are. A
    joined value (--file=~/x) gets no ~ expansion from the shell, so its ~ is a directory's name. A relative value
    that holds an expansion is relative to a directory the analysis cannot place it in: unresolved."""
    if joined and value.startswith("~"):
        value = Q_TILDE + value[1:]
    if anchor is None or value.startswith("~") or os.path.isabs(value) or value[:1] in ("/", "\\") or \
            re.match(r"[A-Za-z]:", value):
        return value
    if DYNAMIC_RE.search(value):
        return UNRESOLVED + f"'{literal(value)}' relative to {anchor}, which holds an expansion"
    return os.path.join(anchor, value)


def git_path(kind, path, anchor):
    """The write target of a path git writes as `kind` (GIT_PATH_KINDS): the file itself; anything under a
    directory; for a prefix (files whose names start with it: pack-objects pack, repack --filter-to=out/p),
    anything in the directory the prefix ends in."""
    if path.startswith(UNRESOLVED) or kind == "file":
        return path
    if kind == "directory":
        return loc(path)
    return loc(os.path.dirname(path) or anchor or ".")


def git_words(rest, spec, sub, table):
    """(operands, given) of a subcommand's arguments read against its path_writers entry (and its forms): the operands
    are the words that are neither options nor the value of one; given lists each option met as (name, value or None,
    joined). An option the entry lists as taking a value takes the rest of its word (--file=F, -oDIR, the end of a
    cluster such as -qoDIR) or the next word; a long option counts also when abbreviated (git_spelled)."""
    forms = spec.get("forms", {}).values()
    takes = set(spec.get("values", [])) | set(spec.get("options", {})) | \
        {name for part in forms for name in part.get("options", {})}
    longs = {n for n in takes | set().union(*(spec.get(k, []) for k in GIT_PATH_LISTS)) if n.startswith("--")}
    longs |= {"--no-" + n[2:] for n in longs}  # git's parser takes --no-NAME (and its abbreviations) for each
    operands, given, i = [], [], 0
    while i < len(rest):
        arg = rest[i]
        if arg == "--":
            operands += rest[i + 1:]
            break
        if arg.startswith("--"):
            name, eq, value = arg.partition("=")
            full = git_spelled(name, longs, sub, table) or name
            if full in takes and not eq:
                value = rest[i + 1] if i + 1 < len(rest) else None
                i += 1
            given.append((full, value if (eq or full in takes) else None, bool(eq)))
        elif arg.startswith("-") and len(arg) > 1:
            for k, letter in enumerate(arg[1:], 1):
                if "-" + letter not in takes:
                    given.append(("-" + letter, None, False))
                    continue
                if arg[k + 1:]:
                    given.append(("-" + letter, arg[k + 1:], True))
                else:
                    given.append(("-" + letter, rest[i + 1] if i + 1 < len(rest) else None, False))
                    i += 1
                break
        else:
            operands.append(arg)
        i += 1
    return operands, given


def git_switched_on(given, spec):
    """The options of git_words' `given` that are on once the command line is read to its end, as git's parser
    leaves them: the last of an option and its --no- form decides (merge-file --stdout --no-stdout writes the merged
    file), and a one-letter option counts as the long option the entry's aliases name (merge-file -p is --stdout)."""
    aliases, state = spec.get("aliases", {}), {}
    for name, _value, _joined in given:
        name = aliases.get(name, name)
        if name.startswith("--no-") and len(name) > 5:
            state["--" + name[5:]] = False
        state[name] = True
    return {name for name, on in state.items() if on}


def git_path_targets(sub, rest, here, top, table):
    """The paths a git subcommand writes because the command names them, or fixed ones (ps_tables.json native.git
    path_writers): a report or patch directory (bugreport, diagnose, format-patch -o), a bundle, a merged or
    rewritten file (merge-file, interpret-trailers --in-place), a mailbox split, a marks or index file, a pack's
    prefix, a new repository or worktree, the credential store. `here` is the directory git runs in after -C (None:
    the command's), `top` a function giving the top of its work tree: git changes there before it reads some of these
    values (the entry's anchor), so a relative value is placed as git places it. An option with which the paths come
    from the input rather than the command (apply --unsafe-paths, fast-import --allow-unsafe-features, checkout-index
    --prefix, which writes every path of the index under the prefix, a .claude/settings.json among them) makes the
    command opaque: denied before approval like a write at the working directory, asked after it."""
    spec = table["path_writers"].get(sub)
    if not spec:
        return []
    operands, given = git_words(rest, spec, sub, table)
    names = {name for name, _value, _joined in given}
    unknown = [n for n in spec.get("unresolved", []) if n in names]
    if unknown:  # wherever it stands, even switched off again later (fail closed)
        return [OPAQUE + f"git {sub} {unknown[0]}, which writes paths its input names, not ones the command shows"]
    final = git_switched_on(given, spec)
    aliases = spec.get("aliases", {})
    if any(aliases.get(n, n) in final for n in spec.get("nothing_with", [])):
        return []
    if spec.get("requires") and not any(aliases.get(n, n) in final for n in spec["requires"]):
        return []
    part, options = spec, dict(spec.get("options", {}))
    if "forms" in spec:
        if not operands or operands[0] not in spec["forms"]:
            return []
        part, operands = spec["forms"][operands[0]], operands[1:]
        options.update(part.get("options", {}))
    anchor = here if spec["anchor"] == "cwd" else top()
    out = [git_path(options[name], git_anchored(value, joined, anchor), anchor)
           for name, value, joined in given if name in options and value and value != "-"]
    kinds = part.get("operands", [])
    for k, operand in enumerate(operands):
        kind = kinds[min(k, len(kinds) - 1)] if kinds else None
        if kind and operand != "-":
            out.append(git_path(kind, git_anchored(operand, False, anchor), anchor))
    if out:
        return out
    default = part.get("default", [])
    return [loc(anchor or ".")] if default == "directory" else list(default)


def git_targets(args, cwd="."):
    """git writes anywhere in its work tree for a subcommand of work_tree_writers (ps_tables.json native.git):
    --work-tree, else the work tree that holds the directory git runs in (-C, else the working directory), so git -C
    ai-planning restore ../x writes the repository, not ai-planning/. Global options and their values come before the
    subcommand. A git config write writes the repository's configuration (in its work tree's .git), bisect checks
    revisions out, --output names a file written wherever it is (relative to the directory git runs in), and the
    subcommands of path_writers write the paths they are given (git_path_targets). A subcommand in neither writes
    only inside .git (refs, objects, the index), which is the work tree's."""
    options, i = git_global_options(args)
    where, _git_dir, work = git_directories(options)

    def top():
        return work or work_tree_root(resolve_shell(where or ".", cwd))

    table = git_table()
    rest = args[i:]
    sub, tail = (rest[0] if rest else ""), non_options(rest[1:])
    written = [git_anchored(output, joined, where) for output, joined in git_output(sub, rest[1:])
               if output and output != "-"]
    written += git_path_targets(sub, rest[1:], where, top, table)
    if sub == "stash" and tail[:1] in (["list"], ["show"]):
        return written
    if sub == "worktree" and tail[:1] == ["list"]:
        return written
    if sub == "submodule" and (not tail or tail[0] in {"status", "summary"}):
        return written
    if sub == "config":
        if git_config_form(rest[1:]) == "read" or git_config_shared(rest[1:]):
            return written  # a shared scope is opaque (git_opaque)
    elif sub == "bisect":
        if tail[:1] and tail[0] in {"log", "visualize", "view", "terms", "help"}:
            return written
    elif sub not in table["work_tree_writers"]:
        return written
    return written + [loc(top())]


def holds_repository(directory):
    """Whether git run in `directory` finds a repository there: it holds a .git entry, or it is itself a bare
    repository as git's discovery recognises one (bare_layout). A .git directory is its work tree's, not a repository
    of its own. Anyone who can create files can lay out the second kind, so a directory with no .git can still hold a
    repository whose configuration names programs."""
    if os.path.exists(os.path.join(directory, ".git")):
        return True
    return os.path.basename(directory) != ".git" and bare_layout(directory)


def bare_layout(directory, adding=None, folds=False):
    """Whether `directory` has the layout git's discovery takes for a git directory: a HEAD file beside objects/ and
    refs/ directories, or beside a commondir file (git then looks for objects/ and refs/ where commondir points, as
    a linked worktree's git directory does; where it points is not checked, so the answer errs towards a repository);
    a config file is usually there too but git does not need it. `adding`,
    a control name (GIT_CONTROL_FILES, GIT_CONTROL_DIRS), counts as present: the entry a write is about to create.
    The files are looked up as the file system finds them, so where names fold a head file is HEAD."""
    def present(name, test):
        return (adding is not None and control_key(adding, folds) == control_key(name, folds)) or \
            test(os.path.join(directory, name))
    return present("HEAD", os.path.isfile) and (present("commondir", os.path.isfile) or (
        present("objects", os.path.isdir) and present("refs", os.path.isdir)))


def work_tree_root(directory):
    """The nearest enclosing directory holding a repository (holds_repository: a .git entry, or a bare repository's
    layout), which is the work tree's top or the bare repository; else the directory itself."""
    probe = directory
    while True:
        if holds_repository(probe):
            return probe
        parent = os.path.dirname(probe)
        if parent == probe:
            return directory
        probe = parent


def tar_targets(args):
    """tar -x (and x, --extract) writes under -C/--directory, else the working directory; tar -c/-r/-u
    writes its -f archive."""
    mode, archive, where, stdout, command, i = None, None, None, False, False, 0
    while i < len(args):
        arg = args[i]
        if arg in {"-C", "--directory", "-f", "--file"}:
            value = args[i + 1] if i + 1 < len(args) else None
            if arg in {"-C", "--directory"}:
                where = value
            else:
                archive = value
            i += 2
            continue
        name, eq, value = arg.partition("=")
        if eq and name in {"--directory", "--file"}:
            where, archive = (value, archive) if name == "--directory" else (where, value)
        elif arg in {"--extract", "--get"}:
            mode = "x"
        elif arg in {"--create", "--append", "--update", "--concatenate", "--delete"}:
            mode = mode or "c"
        elif arg == "--to-stdout":
            stdout = True
        elif arg == "--to-command" or name == "--to-command":
            command = True
        elif re.match(r"-[A-Za-z]", arg) or (i == 0 and re.fullmatch(r"[A-Za-z]+", arg)):
            # A cluster: -xzf ARCHIVE, -xf/ARCHIVE (the rest of the word is f's value), -xC/DIR; old-style xzf.
            cluster = arg[1:] if arg.startswith("-") else arg
            for k, letter in enumerate(cluster):
                if letter == "x":
                    mode = "x"
                elif letter in "cruA":
                    mode = mode or "c"
                elif letter == "O":
                    stdout = True
                elif letter in "fC":
                    value = cluster[k + 1:] if arg.startswith("-") and cluster[k + 1:] else None
                    if value is None and i + 1 < len(args):
                        value = args[i + 1]
                        i += 1
                    if letter == "f":
                        archive = value
                    else:
                        where = value
                    break
                elif not letter.isalpha():
                    break
        i += 1
    if mode == "x" and command:
        return [UNRESOLVED + "the command tar --to-command runs for each member"]
    if mode == "x" and stdout:
        return []  # -O/--to-stdout writes the members to standard output
    if mode == "x":
        return [loc(where or ".")]
    if mode == "c" and archive and archive != "-":
        return [archive]
    return []


def copy_targets(prog, args, sub, cwd):
    """cp, mv, ln, install, rsync: the destination, and when it is an existing directory, each source's
    name inside it (and, for a recursive copy into an existing subdirectory, every symlink under it, which
    the copy would write through). mv also writes its sources (removed from where they were); a hard link
    (ln without -s, cp -l or --link, GNU's abbreviations of it included) makes its source writable under another
    name, so it counts as a write to the source."""
    target_dir = option_value(args, "-t", "--target-directory") if prog != "rsync" else None
    if target_dir:
        sources = list(sub)
        if target_dir in sources:
            sources.remove(target_dir)
        dest = target_dir
    elif len(sub) >= 2:
        sources, dest = sub[:-1], sub[-1]
    else:
        sources, dest = sub, None
    hard = (prog == "ln" and not any(a == "--symbolic" or re.match(r"^-[A-Za-z]*s", a) for a in args)) or \
        (prog == "cp" and any(re.fullmatch(r"--l(i(nk?)?)?", a) or re.match(r"^-(?:(?![tS])[A-Za-z])*l", a)
                              for a in args))  # in a cluster before -t DIR or -S SUFFIX, whose value may hold an l
    out = []
    if dest is None:
        if prog == "ln" and sources:  # ln TARGET: a link named after it in the working directory
            out.append(os.path.basename(literal(sources[0]).rstrip("/")))
    else:
        out.append(dest)
        dest_abs = resolve_shell(dest, cwd)
        recursive = prog in {"rsync", "mv"} or any(a in {"-r", "-R", "--recursive", "-a", "--archive"} or
                                                    re.match(r"^-[A-Za-z]*[rRa]", a) for a in args)
        if not DYNAMIC_RE.search(dest) and os.path.isdir(dest_abs):
            for src in sources:
                name = os.path.basename(literal(src).rstrip("/"))
                if DYNAMIC_RE.search(src) or not name:
                    continue
                inside = dest_abs if prog == "rsync" and literal(src).endswith("/") else os.path.join(dest_abs, name)
                out.append(inside)
                if recursive and os.path.isdir(inside) and not os.path.islink(inside):
                    out.extend(symlinks_under(inside))
    if prog == "mv" or hard:
        out.extend(sources)
    return out


# Writers that can leave a symlink where they write (ln, a copy or move of a link, an extracted archive, a git
# checkout); a later write in the same command may go through it (see cmd_guard_bash).
LINK_MAKERS = {"ln", "cp", "mv", "rsync", "tar", "unzip", "git"}


def symlink_reason(prog, words, cwd, rules, state):
    """A denial for `ln -s TARGET LINK` whose TARGET may not be written now (a project file before approval, the
    gate's own files): writing through the new link would reach it, in this command or a later one."""
    args = words[1:]
    if prog != "ln" or not any(a == "--symbolic" or re.match(r"^-[A-Za-z]*s", a) for a in args):
        return None
    sub = non_options(args)
    target_dir = option_value(args, "-t", "--target-directory")
    if not sub or (len(sub) < 2 and not target_dir):
        dest = "."
    else:
        dest = target_dir or sub[-1]
    sources = [s for s in (sub if target_dir or len(sub) < 2 else sub[:-1]) if s != target_dir]
    where = resolve_shell(dest, cwd)
    for src in sources:
        text = literal(os.path.expanduser(src))
        if DYNAMIC_RE.search(src):
            continue  # the write through it is checked when it happens, against the real file system
        base = where if os.path.isdir(where) else os.path.dirname(lexical(dest, cwd, shell_word=True))
        pointee = ondisk(os.path.realpath(text if os.path.isabs(text) else os.path.join(base, text)))
        reason = gated(pointee, rules, state, explicit=False)
        if reason:
            return (f"spec-approval-gate (K22): the symbolic link to '{literal(src)}' would lead to {pointee}, which "
                    "may not be written now, so creating it is refused: " + reason)
    return None


def symlinks_under(directory):
    """The symlinks under a directory (not followed), at most WALK_LIMIT entries searched."""
    found, count = [], 0
    for root, dirs, files in os.walk(directory):
        for name in dirs + files:
            count += 1
            path = os.path.join(root, name)
            if os.path.islink(path):
                found.append(path)
            if count >= WALK_LIMIT:
                return found + [loc(directory)]
    return found


def write_targets(words, cwd, env=None):
    """Paths a simple command writes, relative to cwd; '.' stands for 'somewhere under cwd'. env: the variables the
    program sees (the hook's environment, the command's assignments and what env passes), for the programs whose
    write locations come from it (uv_targets)."""
    if not words:
        return []
    # program_name, as every other classification: on Windows RM and rm.exe are rm, whose lookup in another case the
    # hook's PATH cannot always confirm (Git Bash's /usr/bin is not on it); POSIX keeps the base name as it is.
    prog, args = program_name(words[0]), words[1:]
    sub = non_options(args)
    if prog in WRITE_ALL_ARGS - {"mv"}:
        return sub
    if prog in WRITE_AFTER_FIRST_ARG:
        # chmod --reference=FILE takes the mode from FILE: every operand is written
        return sub if any(a.startswith("--reference") for a in args) else sub[1:]
    if prog == "install" and ("-d" in args or "--directory" in args):
        return sub  # install -d DIR...: every argument is a directory created (a mode value is harmless)
    if prog in WRITE_LAST_ARG or prog == "mv":
        return copy_targets(prog, args, sub, cwd)
    if prog == "find":
        return find_targets(args)
    if prog in AWKS:
        return awk_targets(args, cwd)
    if prog in MAVEN | GRADLE:
        return build_tool_targets(prog, args)
    if prog in IN_PLACE_EDITORS and in_place(prog, args):
        # Every argument that is a file once expanded is edited; the script argument is not a file.
        return [EXISTING + a for a in sub]
    if prog == "git":
        return git_targets(args, cwd)
    if prog in {"tar", "bsdtar"}:
        return tar_targets(args)
    if prog == "unzip":
        if {"-l", "-v", "-t", "-Z", "-p", "-c", "-z"} & set(args):
            return []
        return [loc(option_value(args, "-d") or ".")]
    if prog in NODE_PKG:
        return ["package.json"] if sub and sub[0] in NODE_PKG_WRITERS else []
    if prog == "uv":
        return uv_targets(args, cwd, env or {})
    if prog in {"pip", "pip3"}:
        return [loc(d) for d in pip_install_dirs(args, sub)]
    if prog == "ruff":
        fixing = sub[:1] == ["format"] and "--check" not in args and "--diff" not in args
        fixing = fixing or (sub[:1] == ["check"] and ("--fix" in args or "--unsafe-fixes" in args))
        return (sub[1:] or [loc()]) if fixing else []
    if prog in {"black", "isort", "autopep8"} and "--check" not in args and "--diff" not in args:
        return sub or [loc()]
    if prog in {"prettier", "eslint"} and ({"--write", "-w", "--fix"} & set(args)):
        return [a for a in sub if a not in {"--write", "-w", "--fix"}] or [loc()]
    if prog in {"terraform", "tofu"}:
        where = option_value(args, "-chdir") or "."
        return [loc(where)] if sub[:1] == ["fmt"] and "-check" not in args else []
    if prog in {"curl", "wget"}:
        out = option_value(args, "-o", "--output", "-O", "--output-document")
        return [out] if out and out != "-" else []
    if prog == "aws":
        pos = aws_positionals(args, limit=None)
        if pos[:1] == ["s3"] and len(pos) >= 4 and pos[1] in {"cp", "mv", "sync"}:
            return [p for p in pos[2:4] if not p.startswith("s3://")][-1:]
        if pos[:2] == ["s3api", "get-object"] and len(pos) >= 3:
            return pos[-1:]
        return []
    if prog == "patch":
        return [loc()]
    if prog == "dd":
        return [a[3:] for a in args if a.startswith("of=")]
    return []


# The long options of pip install that name a directory it installs into, with the shortest prefix of each that
# no other pip install option starts with: pip's parser (optparse) takes any unambiguous prefix of a long option
# (--tar is --target), and an exact name over a longer one that starts with it (--root, not --root-user-action).
# Read from pip's reference (pip install, pip.pypa.io), read 2026-12-08.
PIP_INSTALL_DIR_OPTIONS = {"--target": "--ta", "--prefix": "--pref", "--root": "--root"}


def pip_install_dirs(args, sub):
    """The directories pip install (and pip3) installs into instead of the environment: -t/--target, --prefix and
    --root, also abbreviated as pip reads them (PIP_INSTALL_DIR_OPTIONS); none under --dry-run, which installs
    nothing, and none for another pip subcommand. Each is a tree whose paths the packages name, as for uv pip
    install --target (tree_writer)."""
    if sub[:1] != ["install"] or "--dry-run" in before_separator(args):
        return []
    out = []
    for i, arg in enumerate(before_separator(args)):
        name, eq, value = arg.partition("=")
        if arg.startswith("-t") and not arg.startswith("--"):
            out.append(arg[2:] if len(arg) > 2 else (args[i + 1] if i + 1 < len(args) else ""))
            continue
        for full, shortest in PIP_INSTALL_DIR_OPTIONS.items():
            if name.startswith(shortest) and full.startswith(name):
                out.append(value if eq else (args[i + 1] if i + 1 < len(args) else ""))
    return [d for d in out if d]


def uv_targets(args, cwd, env):
    """What uv's project commands write. uv init creates a project (pyproject.toml, README, sources, a git repository)
    in its directory, counted as anywhere under it. add, remove, lock, sync and version write the project's
    pyproject.toml, its uv.lock and its environment (.venv, or UV_PROJECT_ENVIRONMENT: a relative one is resolved
    against the workspace root, an absolute one used as it is), plus the cache when --cache-dir or UV_CACHE_DIR
    places it (by default it lives outside every project, in the user's cache directory). uv finds the project by
    walking up from the directory --project, UV_PROJECT, --directory or UV_WORKING_DIR names (else the working
    directory), and a workspace's lock and environment live at its root further up, so every directory on that
    walk holding a pyproject.toml counts as a project root; without one, the starting directory does. Read from
    the uv documentation (docs.astral.sh/uv: projects, configuration, environment variables).

    uv run first brings the project environment up to date, as uv sync does, then runs its command (judged as its own
    command, program_layers): the same targets, without uv.lock under --frozen, --locked, UV_FROZEN or UV_LOCKED,
    and none of the project's under --no-sync, --no-project, UV_NO_SYNC or UV_NO_PROJECT, or when no pyproject.toml
    is found (uv then runs without a project); those options are read as uv reads them (uv_flag: --no_workspace is
    --no-project, --no-frozen after --frozen switches it back). --active adds the active environment (VIRTUAL_ENV).
    Only uv's own options count, never those of the command it runs. uv venv [PATH] (and its aliases uv v and uv
    virtualenv) creates PATH, or .venv (and UV_PROJECT_ENVIRONMENT when set, which a project root may use instead),
    in its working directory, replacing what is there. An option the gate's tables do not know makes the command
    opaque instead (uv_unknown_option), since the operand read as PATH may be its value."""
    index, sub, _unknown = uv_subcommand(args)
    if sub in UV_OUTPUT_WRITERS or sub == "pip":
        return uv_output_targets(args, index, sub, cwd, env)
    if sub in UV_GROUP_OPTIONS:
        return uv_group_targets(args, env)
    if sub not in UV_WRITERS | {"run", "venv"}:
        return []
    if sub == "run":
        split = uv_run_split(args)
        args = split[0] if split else args  # uv's own words, without the command it runs
    operands = uv_options(args[index + 1:], *UV_SUBCOMMAND_OPTIONS[sub], interleaved=True)[3] \
        if sub in UV_SUBCOMMAND_OPTIONS else []
    directory = option_value(args, "--directory") or env.get("UV_WORKING_DIR") or \
        env.get("UV_WORKING_DIRECTORY") or "."
    project = option_value(args, "--project") or env.get("UV_PROJECT") or ""
    start = os.path.join(directory, project) if project else directory
    cache = option_value(args, "--cache-dir") or env.get("UV_CACHE_DIR")
    out = [loc(cache)] if cache else []
    script = option_value(args[index + 1:], "--script") if sub in {"add", "remove"} else None
    if script:
        # uv add --script FILE (and remove) edits the inline metadata of FILE, not the project's files.
        return out + [os.path.join(directory, script)]
    if sub == "init":
        return out + [loc(os.path.join(start, operands[0]) if operands else start)]
    if sub == "venv":
        names = operands[:1] or [".venv"] + [v for v in [env.get("UV_PROJECT_ENVIRONMENT")] if v]
        return out + [loc(os.path.join(directory, name)) for name in names]
    if sub == "run" and (uv_flag(args, env, "--no-sync", "UV_NO_SYNC") or
                         uv_flag(args, env, "--no-project", "UV_NO_PROJECT")):
        return out
    locked = sub == "run" and (uv_flag(args, env, "--frozen", "UV_FROZEN") or
                               uv_flag(args, env, "--locked", "UV_LOCKED"))
    if "--active" in args and env.get("VIRTUAL_ENV"):
        out.append(loc(env["VIRTUAL_ENV"]))
    if DYNAMIC_RE.search(start):
        return out + [loc(start)]  # settle() makes it UNRESOLVED
    try:
        here = resolve_shell(start, cwd)
    except ValueError:  # winpaths.Unresolvable: judged where it is written, as a write the gate cannot resolve
        return out + [loc(start)]
    roots = uv_project_roots(here)
    if sub == "run" and not roots:
        return out
    venv = env.get("UV_PROJECT_ENVIRONMENT") or ".venv"
    for root in roots or [here]:
        out += [loc(os.path.join(root, venv)), os.path.join(root, "pyproject.toml")]
        out += [] if locked else [os.path.join(root, "uv.lock")]
    return out


def uv_cache_dir(args, env):
    """The cache directory uv uses: --cache-dir, else UV_CACHE_DIR, else the user's cache directory (XDG_CACHE_HOME
    or ~/.cache, uv/ below it; on Windows %LOCALAPPDATA%\\uv\\cache), as uv's documentation places it
    (docs.astral.sh/uv: concepts, cache)."""
    given = option_value(args, "--cache-dir") or env.get("UV_CACHE_DIR")
    if given:
        return given
    if WINDOWS and env.get("LOCALAPPDATA"):
        return os.path.join(env["LOCALAPPDATA"], "uv", "cache")
    return os.path.join(env.get("XDG_CACHE_HOME") or os.path.join("~", ".cache"), "uv")


def uv_group_targets(args, env):
    """What the subcommands of uv cache and uv python (UV_GROUP_OPTIONS) write: uv cache clean and prune remove from the
    cache directory (uv_cache_dir); uv python install, upgrade and uninstall write the directory of Python
    installations (-i/--install-dir, else UV_PYTHON_INSTALL_DIR, else the user's data directory), and install and
    upgrade also the directory their executables are linked into (UV_PYTHON_BIN_DIR, else XDG_BIN_HOME, else
    ~/.local/bin) unless --no-bin; uv python pin with a version or --rm writes .python-version in the directory uv runs
    in (with --global, the user's uv configuration directory). The others (cache dir and size, python list, find and
    dir) only read. Paths come back as uv would use them; outside every project they change nothing the gate guards
    before approval."""
    parts = uv_subcommand_parts(args)
    if parts is None:
        return []
    begin, name, flags, with_value, _unknown = parts
    own = args[begin:]
    directory = option_value(args, "--directory") or env.get("UV_WORKING_DIR") or \
        env.get("UV_WORKING_DIRECTORY") or "."
    if name in {"uv cache clean", "uv cache prune"}:
        return [loc(uv_cache_dir(args, env))]
    if name in {"uv python install", "uv python upgrade", "uv python uninstall"}:
        data = env.get("XDG_DATA_HOME") or os.path.join("~", ".local", "share")
        install = option_value(own, "-i", "--install-dir") or env.get("UV_PYTHON_INSTALL_DIR") or \
            os.path.join(data, "uv", "python")
        out = [loc(install)]
        if name != "uv python uninstall" and "--no-bin" not in before_separator(own):
            out.append(loc(env.get("UV_PYTHON_BIN_DIR") or env.get("XDG_BIN_HOME") or
                           os.path.join("~", ".local", "bin")))
        return out
    if name == "uv python pin":
        operands = uv_options(own, flags, with_value, interleaved=True)[3]
        if not operands and "--rm" not in own:
            return []  # prints the pinned version
        if "--global" in own:
            config = env.get("XDG_CONFIG_HOME") or os.path.join("~", ".config")
            return [os.path.join(config, "uv", ".python-version")]
        return [os.path.join(directory, ".python-version")]
    return []


def uv_project_roots(here):
    """Every directory from here up to the file system's root that holds a pyproject.toml: the project uv finds there
    and the workspace roots above it."""
    roots, probe = [], here
    while True:
        if os.path.isfile(os.path.join(probe, "pyproject.toml")):
            roots.append(probe)
        parent = os.path.dirname(probe)
        if parent == probe:
            return roots
        probe = parent


def uv_output_targets(args, index, sub, cwd, env):
    """What the uv commands of UV_OUTPUT_WRITERS, and uv pip's of UV_PIP_OUTPUT_FILE and UV_PIP_INSTALL_DIRS, write.
    A path is relative to the directory --directory (or UV_WORKING_DIR) moves uv to. uv build writes dist/ in its
    source directory (the SRC operand, else --project's directory, else the working directory), or the directory of
    a source distribution it is given; --package, --all and --all-packages build members of a workspace whose root is
    above it, so dist/ in every project root on the walk up counts too. uv format rewrites the Python files of the
    project it finds, counted as anywhere under its starting directory and every project root above it; the words
    after `--` are Ruff's, and each one that is not an option counts as a path there too. The directory uv pip
    installs into is a tree target whose paths the packages name (tree_writer)."""
    directory = option_value(args, "--directory") or env.get("UV_WORKING_DIR") or \
        env.get("UV_WORKING_DIRECTORY") or "."
    own = args[index + 1:]

    def at(path):
        return os.path.join(directory, path)

    if sub == "pip":
        parts = uv_subcommand_parts(args)
        if parts is None:
            return []
        begin, name = parts[0], parts[1][len("uv pip "):]
        own = args[begin:]
        if name in UV_PIP_OUTPUT_FILE:
            out = option_value(own, "-o", "--output-file")
            return [at(out)] if out else []
        if name in UV_PIP_INSTALL_DIRS and "--dry-run" not in before_separator(own):
            return [loc(at(d)) for d in (option_value(own, "-t", "--target"), option_value(own, "--prefix")) if d]
        return []
    words = before_separator(own)
    project = option_value(args, "--project") or env.get("UV_PROJECT") or ""
    start = at(project) if project else directory
    if sub == "export":
        out = option_value(own, "-o", "--output-file")
        written = [at(out)] if out else []
        # uv export first brings uv.lock up to date, as uv lock does, unless --frozen or --locked (or UV_FROZEN,
        # UV_LOCKED) keeps it as it is: the lock file of every project root on the walk up, as for uv lock.
        if uv_flag(args, env, "--frozen", "UV_FROZEN") or uv_flag(args, env, "--locked", "UV_LOCKED"):
            return written
        if DYNAMIC_RE.search(start):
            return written + [loc(start)]  # settle() makes it UNRESOLVED
        try:
            here = resolve_shell(start, cwd)
        except ValueError:  # winpaths.Unresolvable: judged where it is written
            return written + [loc(start)]
        return written + [os.path.join(root, "uv.lock") for root in uv_project_roots(here) or [here]]
    if sub == "format":
        if "--check" in words or "--diff" in words:
            return []
        out = [loc(start)] + [loc(at(w)) for w in own[len(words) + 1:] if not w.startswith("-")]
        if "--no-project" in words or DYNAMIC_RE.search(start):
            return out
        try:
            return out + [loc(root) for root in uv_project_roots(resolve_shell(start, cwd))]
        except ValueError:  # winpaths.Unresolvable: judged where it is written
            return out
    out_dir = option_value(own, "-o", "--out-dir")
    if out_dir:
        return [loc(at(out_dir))]
    operands = uv_options(own, *UV_SUBCOMMAND_OPTIONS["build"], interleaved=True)[3]
    source = at(operands[0]) if operands else start
    if re.search(r"\.(?:tar\.gz|zip)$", source, re.I):
        return [loc(os.path.dirname(source) or ".")]
    out = [loc(os.path.join(source, "dist"))]
    if {"--package", "--all", "--all-packages"} & {w.split("=", 1)[0] for w in words} and not DYNAMIC_RE.search(source):
        try:
            out += [loc(os.path.join(root, "dist")) for root in uv_project_roots(resolve_shell(source, cwd))]
        except ValueError:
            pass
    return out


def before_separator(words):
    """The words before a `--`, which ends a program's own options."""
    return words[:words.index("--")] if "--" in words else words


def uv_installs_into_directory(args):
    """Whether uv's arguments install packages into a --target or --prefix directory (uv pip install or sync): the
    packages name the paths created there."""
    parts = uv_subcommand_parts(args)
    if parts is None or parts[1] not in {"uv pip install", "uv pip sync"}:
        return False
    own = args[parts[0]:]
    return bool(option_value(own, "-t", "--target") or option_value(own, "--prefix"))


def uv_options(args, flags, with_value, interleaved=False):
    """Walk the options at the start of args as uv's parser reads them, up to the first word that is not one or
    `--`: (that word's index, whether -m/--module is among them, the first option neither table knows or None, the
    operands read). --name=VALUE carries its value; a one-letter option takes the next word as its value unless text
    follows it in the same word (-p3.12, -p=3.12), and one-letter options without a value combine (-qv, -qp 3.12). A
    lone `-` is an operand, as for uv's parser (uv run - reads its script from standard input). interleaved: the
    arguments of a subcommand whose options and operands mix (uv venv PATH --seed), so every word is read and the
    operands collected, those after `--` included. Past an unknown option the walk goes on as if it took no value;
    the caller treats the result as unknown."""
    i, module, unknown, operands = 0, False, None, []
    while i < len(args) and args[i] != "--":
        arg, step = args[i], 1
        if arg == "-" or not arg.startswith("-"):
            if not interleaved:
                break
            operands.append(arg)
        elif arg.startswith("--"):
            name = arg.split("=", 1)[0]
            if name not in flags | with_value:
                unknown = unknown or arg
            elif "=" not in arg and name in with_value:
                step = 2
            module = module or name == "--module"
        else:
            for k, letter in enumerate(arg[1:], 1):
                short = "-" + letter
                module = module or short == "-m"
                if short in with_value:
                    step = 1 if arg[k + 1:] else 2
                    break
                if short not in flags:
                    unknown = unknown or arg
                    break
        i += step
    if interleaved and i < len(args):
        operands += args[i + 1:]
    return min(i, len(args)), module, unknown, operands


def uv_subcommand(args):
    """uv's subcommand among its arguments: (its index, its name with an alias resolved, the first option before it
    that uv's tables do not know), as for uv --project DIR v: (2, "venv", None); (None, "", ...) when there is none."""
    index, _module, unknown, _operands = uv_options(args, UV_TOP_FLAGS, UV_OPTS_WITH_VALUE)
    if index >= len(args) or args[index] == "--":
        return None, "", unknown
    return index, UV_SUBCOMMAND_ALIASES.get(args[index], args[index]), unknown


def uv_subcommand_parts(args):
    """For a uv subcommand whose options the gate reads, other than a run (UV_SUBCOMMAND_OPTIONS, every uv pip
    subcommand, UV_PIP_OPTIONS, and those of uv cache and uv python, UV_GROUP_OPTIONS): (where its own arguments begin,
    its name as uv spells it, the tables that read them, the first option before that point no table knows), or None.
    Global options (and --cert for pip) may stand between pip, cache or python and its subcommand (uv pip -q
    install)."""
    index, sub, unknown = uv_subcommand(args)
    if sub in UV_SUBCOMMAND_OPTIONS:
        return (index + 1, "uv " + sub) + UV_SUBCOMMAND_OPTIONS[sub] + (unknown,)
    if sub == "pip" or sub in UV_GROUP_OPTIONS:
        pip = sub == "pip"
        step, _module, between, _operands = uv_options(args[index + 1:], UV_GLOBAL_FLAGS,
                                                       UV_PIP_OPTS_WITH_VALUE if pip else UV_OPTS_WITH_VALUE)
        name = args[index + 1 + step] if index + 1 + step < len(args) else ""
        name = UV_PIP_ALIASES.get(name, name) if pip else name
        tables = UV_PIP_OPTIONS if pip else UV_GROUP_OPTIONS[sub]
        if name in tables:
            return (index + 2 + step, f"uv {sub} {name}") + tables[name] + (unknown or between,)
    return None


def uv_flag(args, env, option, variable):
    """Whether a uv option that switches something off is on. Among args the last of its spellings (UV_FLAG_ALIASES:
    --no_workspace is --no-project) and of the option that switches it back on (UV_FLAG_NEGATIONS: under --frozen
    --no-frozen uv locks) decides. Its --name=VALUE form counts as on only with a value uv reads as true; uv 0.13
    refuses that form for these options, so such a command runs nothing either way. Without any of them, the
    variable set to a value uv reads as true decides."""
    names, negation, state = UV_FLAG_ALIASES.get(option, (option,)), UV_FLAG_NEGATIONS.get(option), None
    for arg in args:
        name, equals, value = arg.partition("=")
        if name in names:
            state = not equals or value.strip().lower() in UV_TRUE
        elif name == negation:
            state = False
    if state is None:
        return str(env.get(variable, "")).strip().lower() in UV_TRUE
    return state


def uv_run_parts(args, tool=False):
    """Where uv run's or uv tool run's own options begin among uv's arguments, with the tables that read them and
    the first option before that point no table knows: (begin, flags, with_value, unknown), or None when the
    arguments are not a run. tool: the arguments are uvx's, which is uv tool run. Global options may stand between
    tool and run (uv tool -q run ruff)."""
    if tool:
        return 0, UV_TOOL_RUN_FLAGS | {"--version", "-V"}, UV_TOOL_RUN_OPTS_WITH_VALUE, None
    index, _module, unknown, _operands = uv_options(args, UV_TOP_FLAGS, UV_OPTS_WITH_VALUE)
    if index >= len(args):
        return None
    if args[index] == "run":
        return index + 1, UV_RUN_FLAGS, UV_RUN_OPTS_WITH_VALUE, unknown
    if args[index] == "tool":
        step, _module, between, _operands = uv_options(args[index + 1:], UV_GLOBAL_FLAGS, UV_OPTS_WITH_VALUE)
        if args[index + 1 + step:index + 2 + step] == ["run"]:
            return index + 2 + step, UV_TOOL_RUN_FLAGS, UV_TOOL_RUN_OPTS_WITH_VALUE, unknown or between
    return None


def uv_run_command(args, tool=False):
    """uv's arguments split into (uv's own words, the words after them as given, whether -m/--module is among uv's),
    a `--` between the two dropped, or None when they are not a run (uv_run_parts)."""
    parts = uv_run_parts(args, tool)
    if parts is None:
        return None
    begin, flags, with_value, _unknown = parts
    step, module, _unknown, _operands = uv_options(args[begin:], flags, with_value)
    i = begin + step
    own, command = list(args[:i]), list(args[i:])
    return own, command[1:] if command[:1] == ["--"] else command, module


def uv_run_split(args, tool=False):
    """uv's arguments split into (uv's own words, the command uv run or uv tool run runs), or None when they are not
    a run. tool: the arguments are uvx's, which is uv tool run. -m/--module runs a Python module (python -m NAME), and
    a script uv run reads from standard input or a URL (uv_run_script) runs as python - or python URL does.
    Past an option the tables do not know the split is a guess (uv_unknown_option makes such a command opaque)."""
    found = uv_run_command(args, tool)
    if found is None:
        return None
    own, command, module = found
    if module and command:
        command = ["python", "-m"] + command
    elif not tool and uv_run_script(args):
        command = ["python"] + command
    return own, command


def uv_run_script(args):
    """Where uv run reads the Python script it runs from when that is no file the command names: "standard input"
    for `-` (or /dev/stdin, a /dev/fd/N path), "a URL" for a URL, which uv downloads and runs; else None. args: uv's
    arguments. Only uv run takes a script: what uv tool run and uvx run is a package's command."""
    found = uv_run_command(args) if uv_subcommand(args)[1] == "run" else None
    if not found or found[2] or not found[1]:
        return None
    if UV_STDIN_SCRIPT_RE.fullmatch(found[1][0]):
        return "standard input"
    return "a URL" if UV_URL_SCRIPT_RE.fullmatch(found[1][0]) else None


def uv_unknown(words):
    """The first option of a uv or uvx command (its program word first) that uv's option tables do not know, with the
    command whose option it is as uv names it: ("--newopt", "uv run"), ("-Z", "uv pip install"), or (None, "").
    Read are the global options before the subcommand ("uv", or "uv run" when a run may follow), those between tool
    or pip and its subcommand, uv run's, uv tool run's and uvx's before the command they run, and every option of the
    subcommands of UV_SUBCOMMAND_OPTIONS, UV_PIP_OPTIONS and UV_GROUP_OPTIONS. Such an option may take a value, so
    which word is the command uv runs, the path it writes, and whether the options after it (--no-sync, --directory)
    are uv's, is not known. A subcommand none of those tables reads is uv_untabled's. Only uv's own words are read,
    never those of the command uv runs."""
    tool = program_name(words[0]) == "uvx"
    args = words[1:]
    before = "uv run" if "run" in args else "uv"  # past an unknown global option the subcommand is a guess
    parts = uv_run_parts(args, tool)
    sub = None if parts else uv_subcommand_parts(args)
    if parts is not None:
        begin, flags, with_value, unknown = parts
        found = unknown or uv_options(args[begin:], flags, with_value)[2], "uv run"
    elif sub is not None:
        begin, name, flags, with_value, unknown = sub
        found = (unknown, before) if unknown else \
            (uv_options(args[begin:], flags, with_value, interleaved=True)[2], name)
    else:
        index, name, unknown = uv_subcommand(args)
        if not unknown and name in {"tool", "pip"} | set(UV_GROUP_OPTIONS):
            unknown = uv_options(args[index + 1:], UV_GLOBAL_FLAGS,
                                 UV_PIP_OPTS_WITH_VALUE if name == "pip" else UV_OPTS_WITH_VALUE)[2]
        found = unknown, before
    return found if found[0] else (None, "")


def uv_untabled(words):
    """The uv subcommand of a uv command (its program word first) that none of the gate's tables reads, as uv names it
    after uv ("tool install", "self update", "publish", "cache NEW"), or None: a run (uv run, uv tool run, uvx), a
    subcommand of UV_SUBCOMMAND_OPTIONS, UV_PIP_OPTIONS or UV_GROUP_OPTIONS, and uv with no subcommand (uv --version)
    are read. What such a subcommand writes, and which of its words are paths, is not known."""
    args = words[1:]
    if program_name(words[0]) == "uvx" or uv_run_parts(args) is not None or uv_subcommand_parts(args) is not None:
        return None
    index, name, _unknown = uv_subcommand(args)
    if not name:
        return None
    inner = ""
    if name in {"tool", "pip"} | set(UV_GROUP_OPTIONS):
        step = uv_options(args[index + 1:], UV_GLOBAL_FLAGS,
                          UV_PIP_OPTS_WITH_VALUE if name == "pip" else UV_OPTS_WITH_VALUE)[0]
        inner = args[index + 1 + step] if index + 1 + step < len(args) else ""
    return " ".join(w for w in (name, inner) if w)


def uv_unknown_option(words):
    """The option uv_unknown finds, or None."""
    return uv_unknown(words)[0]


def uv_run_directory(layers, env):
    """The directory uv run's command runs in when uv's --directory (or UV_WORKING_DIR) moves it, or None."""
    for layer in layers[:-1]:
        if program_name(layer[0]) != "uv":
            continue
        split = uv_run_split(layer[1:])
        if split:
            return option_value(split[0], "--directory") or env.get("UV_WORKING_DIR") or \
                env.get("UV_WORKING_DIRECTORY")
    return None


def find_targets(args):
    """find -delete, or -exec/-ok of a writer, writes under its starting points (default '.')."""
    starts = []
    for arg in args:
        if arg.startswith("-") or arg in {"(", "!", ")"}:
            break
        starts.append(arg)
    for j, arg in enumerate(args):
        if arg == "-delete" or (arg in FIND_EXEC and writes_files(args[j + 1:])):
            return starts or ["."]
    return []


def awk_targets(args, cwd):
    """awk program text that redirects output or calls system() writes: its path literals and its cwd.
    gawk -i inplace writes the files it reads."""
    script, files, has_file_opt, i = None, [], False, 0
    inplace = any(a in {"--inplace"} for a in args) or "inplace" in [
        args[k + 1] for k, a in enumerate(args[:-1]) if a in {"-i", "--include"}]
    while i < len(args):
        arg = args[i]
        if arg in AWK_OPTS_WITH_VALUE:
            has_file_opt = has_file_opt or arg in {"-f", "--file"}
            i += 2
            continue
        if not arg.startswith("-"):
            if script is None and not has_file_opt:
                script = arg
            else:
                files.append(arg)
        i += 1
    if inplace:
        return [f for f in files if os.path.isfile(os.path.join(cwd, os.path.expanduser(f)))] or [loc()]
    if script and AWK_WRITE_RE.search(script):
        return [loc()] + PATH_LITERAL_RE.findall(script)
    return []


def maven_goal_writes(arg):
    """Whether a Maven goal (plugin:goal, group:artifact:goal or group:artifact:version:goal) rewrites
    the source tree."""
    parts = arg.split(":")
    if len(parts) < 2 or len(parts) > 4:
        return False
    plugin = parts[0] if len(parts) == 2 else parts[1]
    plugin = re.sub(r"^maven-(.+)-plugin$", r"\1", re.sub(r"-maven-plugin$", "", plugin))
    goal = MAVEN_WRITE_GOALS.get(plugin)
    return bool(goal and goal.match(parts[-1]))


def build_tool_targets(prog, args):
    """Maven and Gradle goals or tasks that rewrite the source tree write under the project directory."""
    maven = prog in MAVEN
    with_value = MAVEN_OPTS_WITH_VALUE if maven else GRADLE_OPTS_WITH_VALUE
    goals, i = [], 0
    while i < len(args):
        if args[i] in with_value:
            i += 2  # the value of -f, -pl, -D, ... (gradle -x TASK excludes the task: not run)
            continue
        if not args[i].startswith("-"):
            goals.append(args[i])
        i += 1
    if maven:
        writes = any(maven_goal_writes(g) for g in goals)
        where = option_value(args, "-f", "--file")
        where = os.path.dirname(where) or "." if where and where.endswith(".xml") else where
    else:
        writes = any(GRADLE_WRITE_TASK_RE.match(g.rsplit(":", 1)[-1]) for g in goals)
        where = option_value(args, "-p", "--project-dir")
    return [loc(where or ".")] if writes else []


def side_effect_targets(rules, layers, words, cwd, env):
    """What the `write` rules matching this command say it writes as a side effect, as "somewhere under" targets
    relative to cwd (terraform init writes .terraform/ and .terraform.lock.hcl where it runs).

    A rule's `writes` object names: `paths` relative to the directory the command works in (cwd, or the value of
    one of `directory_options`, or the directory of the file one of `file_options` names), "." for anywhere under
    it, expanded like a shell word with the command's assignments and environment (${TF_DATA_DIR:-.terraform});
    an entry that expands to nothing is skipped, and `{program_dir}` is the directory of the first execution layer
    named by a path (.venv/bin/pip), the entry skipped when there is none; `path_options`, whose values are written
    paths; and `operands` (the operands after the matched subcommand). A value the gate cannot expand becomes
    UNRESOLVED in settle(), a write at the working directory. Every execution layer is matched (uv run, npx and
    python -m wrap the program a rule names)."""
    def join(base, text):
        return text if base == "." else os.path.join(base, text)

    out, pairs = [], [(layer, rule) for layer in (layers or [words]) for rule in rules
                      if rule_matches(rule, [literal(w) for w in layer])]
    for layer, rule in pairs:
        args = layer[1:]
        spec = rule["writes"]
        base = option_value(args, *spec["directory_options"]) if spec.get("directory_options") else None
        base = base or "."
        named = option_value(args, *spec["file_options"]) if spec.get("file_options") else None
        if named:
            joined = join(base, named)
            base = joined if os.path.isdir(resolve_shell(joined, cwd)) else (os.path.dirname(joined) or ".")
        for entry in spec.get("paths", []):
            if "{program_dir}" in entry:
                program = next((lay[0] for lay in layers if "/" in lay[0]), None)
                if program is None:
                    continue
                out.append(loc(entry.replace("{program_dir}", os.path.dirname(program) or ".")))
                continue
            text = expand(entry, cwd, env)
            if text:
                out.append(loc(join(base, text)))
        for option in spec.get("path_options", []):
            value = option_value(args, option)
            if value:
                out.append(loc(join(base, value)))
        if spec.get("operands"):
            operands = non_options(args)
            for sub in rule.get("match", {}).get("subcommands", []):
                if " ".join(operands) == sub or " ".join(operands).startswith(sub + " "):
                    operands = operands[len(sub.split()):]
                    break
            out.extend(loc(join(base, o)) for o in operands)
    return out


def rule_matches(rule, words):
    if not words:
        return False
    match = rule.get("match", {})
    prog = program_name(words[0])
    if "programs" in match and prog not in match["programs"]:
        return False
    if "subcommands" in match:
        joined = " ".join(non_options(words[1:]))
        if not any(joined == s or joined.startswith(s + " ") for s in match["subcommands"]):
            return False
    # args_regex sees the words joined by spaces; whitespace inside one word ('-backend-config=key=a -backend=false')
    # becomes NUL, so \s and a space in a rule's regex only ever meet a real word boundary.
    if "args_regex" in match and not re.search(match["args_regex"], " ".join(re.sub(r"\s", "\0", w) for w in words)):
        return False
    if "aws_services" in match:
        service = aws_positionals(words[1:])[:1]
        if not service or service[0] not in match["aws_services"]:
            return False
    if match.get("aws_mutating"):
        positional = aws_positionals(words[1:])
        if len(positional) < 2:
            return False
        operation = positional[1]
        if operation in set(match.get("read_only_operations", [])):
            return False
        if any(operation == v or operation.startswith(v + "-") for v in match.get("read_only_verbs", [])):
            return False
    return True


def aws_positionals(args, limit=2):
    """Positional words of an aws call, global options and their values removed: [service, operation, ...]."""
    positional, i = [], 0
    while i < len(args) and (limit is None or len(positional) < limit):
        arg = args[i]
        if arg in AWS_GLOBAL_OPTS_WITH_VALUE:
            i += 2
            continue
        if not arg.startswith("-"):
            positional.append(arg)
        i += 1
    return positional


# ------------------------------------------------------------------------------------------- main

COMMANDS = {"activate": cmd_activate, "record": cmd_record, "guard-edit": cmd_guard_edit,
            "guard-bash": cmd_guard_bash, "guard-powershell": cmd_guard_powershell, "guard-mcp": cmd_guard_mcp,
            "plan-changed": cmd_plan_changed}


def plugin_rules(skills_dir):
    """Plugin mode: the gated skills (those with a gate_rules.json) and the union of their rules."""
    skills, merged = set(), load_rules(None)
    merged["writable_before_approval"], merged["approval_words"], merged["broken"] = [], [], []
    seen = set()
    # The directory is literal text: an install path holding [ ] * ? must not read as a pattern (C:\Plugins\[ifs]).
    for path in sorted(glob.glob(os.path.join(glob.escape(skills_dir), "*", "gate_rules.json"))):
        skills.add(os.path.basename(os.path.dirname(path)))
        try:
            rules = load_rules(path)
        except (OSError, ValueError, re.error) as exc:
            # A broken rules file must not disable the gate for every skill: the skill stays gated with
            # the default writable prefixes and approval words, and since its command rules are unknown,
            # every shell command in a gated session asks (cmd_guard_bash) until the file is fixed.
            print(f"spec-approval-gate: unreadable {path}: {exc}", file=sys.stderr)
            merged["broken"].append(f"{path} ({exc})")
            continue
        for key in ("writable_before_approval", "approval_words"):
            merged[key] += [v for v in rules[key] if v not in merged[key]]
        for rule in rules["command_rules"]:
            # Skills may reuse an id with different rules; only an identical rule is a duplicate.
            key = json.dumps(rule, sort_keys=True)
            if key not in seen:
                seen.add(key)
                merged["command_rules"].append(rule)
    merged["writable_before_approval"] = merged["writable_before_approval"] or DEFAULT_WRITABLE
    merged["approval_words"] = merged["approval_words"] or DEFAULT_WORDS
    return skills, merged


def starting_gated_skill(event, data):
    """Plugin mode: the gated skill this activate (Skill tool) or record (/<plugin>:<skill> prompt) event
    starts, or '' when it starts none. Read from the payload and the skills directory alone, so it works
    when loading the rules or the state failed."""
    if not PLUGIN_MODE["on"] or not isinstance(data, dict):
        return ""
    if event == "activate":
        invoked = (data.get("tool_input") or {}).get("skill") if isinstance(data.get("tool_input"), dict) else ""
    elif event == "record":
        slash = re.match(r"/([\w.:-]+)", str(data.get("prompt") or "").strip())
        invoked = slash.group(1) if slash else ""
    else:
        return ""
    namespace, name = skill_parts(invoked)
    if not name or (namespace and namespace != plugin_name()):
        return ""
    # may_exist: an unreadable rules file still names a gated skill, which then does not start ungated.
    return name if load_paths().may_exist(os.path.join(PLUGIN_MODE["skills_dir"], name, "gate_rules.json")) else ""


def gated_skill_named(event, data):
    """The fallback of starting_gated_skill when it raised (ifs_paths.py may be what failed): the name of the gated
    skill of this plugin an activate or record event starts, or '' for any other event or skill. A skill is gated
    when skills/<name>/gate_rules.json exists, as plugin_rules and starting_gated_skill read it; that one entry is
    checked with lstat, as ifs_paths.may_exist does, without loading ifs_paths: "no such file" or "not a directory"
    is an ungated skill, which starts, and any other error leaves the classification unknown, so the skill is
    refused rather than run ungated. Reads the payload, plugin.json and that one entry."""
    try:
        if not PLUGIN_MODE["on"] or not isinstance(data, dict) or event not in ("activate", "record"):
            return ""
        if event == "activate":
            tool_input = data.get("tool_input")
            invoked = tool_input.get("skill") if isinstance(tool_input, dict) else ""
        else:
            slash = re.match(r"/([\w.:-]+)", str(data.get("prompt") or "").strip())
            invoked = slash.group(1) if slash else ""
        namespace, name = skill_parts(invoked)
        if not name or (namespace and namespace != plugin_name()):
            return ""
        try:
            os.lstat(os.path.join(PLUGIN_MODE["skills_dir"], name, "gate_rules.json"))
        except (FileNotFoundError, NotADirectoryError):
            return ""
        except OSError:
            pass  # gated or not cannot be told: refused
        return name
    except Exception:  # noqa: BLE001 - a fallback never raises
        return ""


def describe(exc):
    """str(exc), or its type's name when even that raises: an error message never stops a denial."""
    try:
        return str(exc)
    except Exception:  # noqa: BLE001
        return type(exc).__name__


def plugin_name():
    try:
        with open(os.path.join(PLUGIN_ROOT, ".claude-plugin", "plugin.json"), encoding="utf-8") as fh:
            return json.load(fh).get("name") or "implement-from-spec"
    except (OSError, ValueError):
        return "implement-from-spec"


def main(argv):
    import argparse
    parser = argparse.ArgumentParser(description="K22 spec approval gate (Claude Code hook; reads hook "
                                                 "JSON on stdin).")
    parser.add_argument("event", choices=sorted(COMMANDS))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--rules", help="skill mode: the skill's gate_rules.json (writable prefixes, approval "
                                      "words, command rules)")
    mode.add_argument("--skills-dir", help="plugin mode: the plugin's skills/ directory; every skill there "
                                           "with a gate_rules.json is gated")
    args = parser.parse_args(argv[1:])
    if not args.skills_dir and args.event == "activate":
        parser.error("activate is a plugin-mode event: pass --skills-dir")
    return run_event(args.event, rules_path=args.rules, skills_dir=args.skills_dir)


def run_event(event, rules_path=None, skills_dir=None):
    """One hook event on the payload read from standard input; returns the exit status (2 only for a prompt the
    gate refuses: a UserPromptSubmit block). main() calls it after parsing the command line; the PreToolUse
    dispatcher (core/gate/ifs-pretool.py) calls it in-process for activate, guard-edit and guard-bash with
    skills_dir set, as hooks.json's --skills-dir did."""
    if skills_dir:
        # Plugin mode is on before anything can fail, so the failure policy below knows the mode.
        PLUGIN_MODE.update(on=True, skills_dir=os.path.realpath(skills_dir))
    raw, data = "", {}
    try:
        raw = sys.stdin.read()
        data = json.loads(raw) if raw.strip() else {}
        require_locations()
        if event.startswith("guard") and not data:
            raise ValueError("empty hook payload")
        if not isinstance(data, dict):
            raise ValueError("the hook payload is not a JSON object")
        data = payload_cwd(data)
        if skills_dir and event.startswith("guard") and not session_active(data):
            # A guard in a session that never started a gated skill decides nothing (cmd_guard_*): return
            # before the skills' rules files are read.
            return 0
        if skills_dir:
            skills, rules = plugin_rules(skills_dir)
            PLUGIN_MODE.update(skills=skills, name=plugin_name())
        else:
            rules = load_rules(rules_path)
        COMMANDS[event](data, rules)
    except Exception as exc:  # noqa: BLE001 - the gate must never fail silently
        # Nothing in this handler may raise before its decision is printed (PR 1 fix round 4, defect 3): each
        # helper that reads the file system or loads ifs_paths runs best-effort, and its failure fails closed.
        try:
            starting = starting_gated_skill(event, data)
        except Exception:  # noqa: BLE001 - cannot tell whether a gated skill starts: it does not start ungated
            starting = gated_skill_named(event, data)
        if starting:
            # The skill would run with no gate registered: refuse to start it rather than run it ungated.
            reason = (f"spec-approval-gate (K22) could not register the approval gate for {starting} "
                      f"({type(exc).__name__}: {describe(exc)}), so the skill does not start. Tell the user; the "
                      f"gate's state directory is {STATE_DIR}.")
            if event == "activate":
                emit_pre_tool("deny", reason)
                return 0
            # UserPromptSubmit (record): exit status 2 with the reason on standard error, never a JSON block. The
            # event may already have printed plain context (cmd_record's say() after activate()), and stdout is
            # read as JSON only when it is one object with nothing around it; anything else is plain text, so a
            # JSON block after it would be context and the prompt would go through. Exit 2 blocks the prompt
            # whatever stdout holds and gives standard error as the reason (code.claude.com/docs/en/hooks, "Exit
            # code 2 behavior per event", UserPromptSubmit: "Blocks the prompt", read 2026-12-03).
            print(clean(reason), file=sys.stderr)
            return 2
        if not isinstance(data, dict) or "session_id" not in data:
            # A payload that is not valid JSON still names its session: a gated session fails closed.
            found = re.search(r'"session_id"\s*:\s*"([^"\\]*)"', raw if isinstance(raw, str) else "")
            data = {"session_id": found.group(1)} if found else {}
        try:
            active = session_active(data)
        except Exception:  # noqa: BLE001 - whether the session is gated is unknown: it is guarded
            active = True
        if PLUGIN_MODE["on"] and not active:
            # Plugin mode registers the gate in every session; one that never started a gated skill is
            # not gated, so an error here must not block its tools.
            print(f"spec-approval-gate: {event} failed in an ungated session: {describe(exc)}", file=sys.stderr)
            return 0
        if event.startswith("guard"):
            # Fail closed: a guard that silently opens is worse than one that asks to be fixed.
            if isinstance(exc, DraftsUnavailable):
                fix = "the plugin's core/gate/draft_digest.py is missing or broken, so no draft can be checked: " \
                      "reinstall the plugin."
            elif isinstance(exc, LocationsUnavailable):
                fix = ("the gate cannot find its state, so it cannot tell whether this session is gated and denies the "
                       "call: on Windows, check that this user's local application data folder (LocalAppData) "
                       "exists and resolves, then start a new session.")
            elif isinstance(exc, StateBusy):
                fix = ("another hook call of this session holds the gate's state lock and has not finished, so the "
                       "gate cannot tell what this session has approved and denies the call: retry it; if every call "
                       "is denied so, a hook process is stuck holding the lock: end it, or start a new session.")
            elif type(exc).__name__ == "PathUnknown":  # ifs_paths.PathUnknown, matched by name: it may be what failed
                fix = ("the gate cannot tell which file the path names, so it denies the call: make that directory "
                       "readable by this user, or name the path as it is spelled on disk.")
            elif not isinstance(exc, OSError):
                fix = "they can fix core/gate/spec-approval-gate.py or the rules file."
            else:
                try:
                    records = f" or its activation records ({load_paths().active_dir()})"
                except Exception:  # noqa: BLE001 - the denial stands without the location
                    records = " or its activation records (under ~/.local/state/implement-from-spec/active)"
                fix = (f"the gate's state ({STATE_DIR}){records} cannot be reached: restore this user's access to "
                       "them, or start a new session.")
            emit_pre_tool("deny", f"spec-approval-gate hook error ({type(exc).__name__}: {describe(exc)}). Tell "
                                  f"the user; {fix}")
            return 0
        print(f"spec-approval-gate: {event} failed: {describe(exc)}", file=sys.stderr)
        return 1
    return 0


# --------------------------------------------------------------------------------- opt-in timing log
# Off unless IFS_HOOK_TIMING_LOG (or EVAL_IFS_HOOK_TIMING_LOG, the form `claude plugin eval` passes to its
# sessions) names a log in ~/.local/state/implement-from-spec/hook-timing/ (ifs_paths.timing_log_path; any
# other value is refused, so no hook appends to a file elsewhere, the project included): then each call appends
# one line, <start, ISO 8601 UTC>\t<hook>\t<tool or ->\t<agent_id or ->\t<duration ms>\t<session_id or ->,
# for the eval timeline tool. The duration runs from the
# first statement of this file (interpreter start-up is not included) to the end of the decision. The line is
# written by ifs_paths.write_timing: one O_APPEND write, the directory reached from HOME with no symlink
# followed, only to a private (0600) regular file of this user with one link, opened non-blocking; a log that
# cannot be written so is skipped silently, and nothing is printed: timing never changes or fails a decision.
# Unset, the hook reads one clock value and the two variables, nothing else.
TIMING_ENV = ("IFS_HOOK_TIMING_LOG", "EVAL_IFS_HOOK_TIMING_LOG")


def timing_log_path():
    if not any(os.environ.get(n) for n in TIMING_ENV):
        return None
    try:
        return load_paths().timing_log_path()
    except Exception:  # noqa: BLE001 - timing never changes a decision
        return None


def run_timed(run, hook, log_path):
    """run() with stdin buffered (so the payload's ids can be logged), then the timing line."""
    import io
    raw = sys.stdin.read()
    sys.stdin = io.StringIO(raw)
    try:
        return run()
    finally:
        try:
            import datetime
            import time as clock
            ms = (_monotonic() - _HOOK_T0) * 1000.0
            try:
                payload = json.loads(raw)
            except ValueError:
                payload = None
            payload = payload if isinstance(payload, dict) else {}
            start = datetime.datetime.fromtimestamp(clock.time() - ms / 1000.0, datetime.timezone.utc)
            fields = [start.strftime("%Y-%m-%dT%H:%M:%S.") + f"{start.microsecond // 1000:03d}Z", hook]
            fields += [str(payload.get(k) or "-") for k in ("tool_name", "agent_id")]
            fields += [f"{ms:.1f}", str(payload.get("session_id") or "-")]
            line = "\t".join(" ".join(f.split()) or "-" for f in fields) + "\n"
            load_paths().write_timing(log_path, line)
        except Exception:  # noqa: BLE001 - the timing log is best effort; the hook's decision stands
            pass


if __name__ == "__main__":
    _log = timing_log_path()
    _hook = "spec-approval-gate " + (sys.argv[1] if len(sys.argv) > 1 else "-")
    sys.exit(run_timed(lambda: main(sys.argv), _hook, _log) if _log else main(sys.argv))
