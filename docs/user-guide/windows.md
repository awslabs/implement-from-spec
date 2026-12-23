# Native Windows

The plugin runs in Claude Code on native Windows (x64), not only inside WSL2. The skills, the approval gate,
reviewer isolation, setup and the external reviewer have Windows implementations, and Claude Code's PowerShell
tool is gated next to its Bash tool. This page covers what you install, how the three shell configurations
differ, where the plugin keeps its state, what the gate does with PowerShell, and what does not work yet.

Native Windows is newer than the macOS and Linux support, and its test runs are not complete: see
[Test status](#test-status) before you rely on it. WSL2 is still the better choice when you want Claude Code's
sandbox, which native Windows does not have. The threat model's native Windows section,
[B9](../security/threat-model.md#b9--native-windows-the-platform-layer-the-powershell-tool-and-git-bash), lists
each threat Windows adds, its control and what stays open.

## Prerequisites

- **Claude Code** for Windows, installed as its documentation says, at the version the README's
  "Requirements" names. Claude Code's own requirement is Windows 10 1809 or later, or Windows Server 2019 or
  later; this plugin has been run only on Windows Server 2022 and 2025
- **Python 3.13 or later**, installed from python.org, with "Add python.exe to PATH" selected. On Windows the
  plugin's platform layer needs 3.13; macOS and Linux keep 3.9. Every script uses the standard library only
- **`python3` linked by setup.** Every hook and every command the skills give Claude starts `python3`. The
  python.org full installer provides `python.exe` and `py.exe` but no `python3`, and Claude Code offers no
  per-platform hook command, so in a new PowerShell window run, once:

      py -3 -I "<plugin root>\skills\setup\scripts\bootstrap.py" --link-python3

  It creates `python3.exe` beside the installed `python.exe` as a hard link: beside it, because Python on
  Windows finds its standard library from the executable's own directory; a hard link, because that needs no
  administrator rights or developer mode, takes no space and is undone by deleting the file. It never
  elevates and never replaces a file. It refuses, each time with the reason and what to do instead, an
  interpreter under the working directory or the plugin, a virtual environment or embeddable package, a
  Python directory that is not on PATH, another `python3.exe` earlier on PATH (such as the Microsoft Store's
  App Execution Alias) and an existing `python3.exe` that is a different file. For a Python installed for all
  users (under `Program Files`) your user cannot write the directory: the command says so and prints the
  `New-Item -ItemType HardLink` line to run in a PowerShell started as administrator. Installing Python for
  your user only (the installer's default "Install Now") avoids that
- **Alternatively, the Python install manager** (python.org's `py` manager) provides `python3` itself, so no
  link is needed. `--link-python3` refuses an interpreter that is an App Execution Alias, which cannot be
  linked
- **PowerShell 7, recommended**, installed with its MSI at the default location
  `C:\Program Files\PowerShell\7`. Claude Code's PowerShell tool runs PowerShell 7 when it finds it and Windows PowerShell 5.1 otherwise; the two parse different
  languages (7 accepts `&&`, `||`, the ternary and null-coalescing operators, which 5.1 rejects). The gate
  parses each command with the engine the tool runs, found at its fixed location: Windows PowerShell 5.1 in
  the system directory, PowerShell 7 under `Program Files\PowerShell\7`. It also looks up `pwsh.exe` on PATH,
  as the tool does, and parses only when the two agree: with PowerShell 7 installed, the first `pwsh.exe` on
  PATH must be that same file; with Windows PowerShell 5.1 only, there must be no `pwsh.exe` on PATH. With
  5.1 only, every command Claude writes with `&&` is a parse error, which the
  gate denies before approval and asks about after it. See [Which engine the tool runs](#which-engine-the-tool-runs)
- **git**, required: the gate finds a project by its git work tree, and the reviews, traceability and
  snapshots read git. On Windows it normally comes from [Git for Windows](https://git-scm.com/downloads/win),
  which ships `git.exe`. The dependency audit refuses a batch git (`git.cmd`, `git.bat`) that comes first on
  PATH, because `cmd.exe` would parse the repository path again; its error names the file and asks you to put
  `git.exe` first on PATH. When it finds no git at all, the error says how many PATH entries it searched and
  names the relative ones it skipped
- **Git for Windows, optional for Claude Code.** It provides Git Bash, which Claude Code's Bash tool needs.
  Without it Claude Code has only the PowerShell tool. The plugin does not need bash on native Windows: its
  hooks run in exec form, without a shell, and the external reviewer calls Bedrock without the bash wrapper
  there. The external review itself still needs Git Bash (see [External reviewer](#external-reviewer))
- **The stack tools**, through `/implement-from-spec:setup` as on any platform. winget is used only where it
  is on PATH; Windows Server does not ship it (App Installer is absent), and there setup offers each tool's
  vendor download instead. Many Windows install methods come from the vendors' documentation and have not
  yet run end to end in this plugin's tests: setup's plan says so for each one

Claude Code's [setup page](https://code.claude.com/docs/en/setup) (read 2026-12-07) says: "Installing Git for
Windows is optional. It provides Git Bash, which the Bash tool and the Monitor tool need."

A PATH entry in double quotes, as some installers write one for a directory that holds a `;`, is read without
its quotes by every program search of the plugin: the doctor's host report, the `pwsh.exe` comparison (below),
git and the other tools the scripts start, and the gate's model of PowerShell's own search. A relative PATH entry
is not searched by the scripts; the gate's PowerShell search reads it against the current location, as
PowerShell does, and a program it finds there inside the repository is not trusted (below).

### Line endings of a copy made without git

The plugin ships two `.gitattributes` files, `core/.gitattributes` and `skills/.gitattributes`, that keep its
scripts and the files it hashes LF in a git checkout, whatever `core.autocrlf` says. git applies them only when it
writes the files. A copy made without git (an archive unpacked by another tool, files copied from another
machine, an editor that saved them again) keeps whatever line ends it was given, so keep those files LF. With CRLF,
the bash scripts fail: the external-review wrapper `core/scripts/bedrock-gpt` and setup's `bootstrap.sh` stop with
`set: pipefail: invalid option name`, and a script started by its `#!` line fails before it runs. On native
Windows neither bash script is on the default path (setup runs `bootstrap.py`, and the external review calls
Bedrock from Python), so this matters most when the same copy is also used from WSL2, macOS or Linux. A plan
checked out with CRLF keeps its approval either way (see the end of
[The approval gate and PowerShell](#the-approval-gate-and-powershell)).

## The three shell configurations

Claude Code on native Windows runs in one of three configurations. The plugin works in each, with these
differences:

- **Git Bash**: Git for Windows installed, the PowerShell tool off. Claude uses the Bash tool, run by Git
  Bash. The gate keeps its Bash analysis, with Windows paths: `C:\x`, `C:/x` and `/c/x` name one file, the
  MSYS mount table resolves `/tmp` and `/usr`, and UNC, device and drive-relative paths are refused. A
  Windows interpreter started from Bash (`cmd`, `powershell`, `pwsh`) and a command that switches MSYS
  argument conversion off (`MSYS_NO_PATHCONV`, `MSYS2_ARG_CONV_EXCL`) are treated as commands the gate cannot
  see into: denied in a gated project before approval, asked about after it
- **PowerShell**: no Git for Windows. Claude Code registers the PowerShell tool and no Bash tool (and no
  Monitor tool). The gate parses every PowerShell command (below). Reviewers lose their shell: a reviewer
  subagent may use Read, Grep and Glob, but its PowerShell calls are denied, and the external review cannot
  run. The gate eval cases cannot be staged here (see [Known limits](#known-limits)). This configuration
  still needs a `git` on PATH; the plugin's tests ran it without one, so only the parts that need no git
  have been exercised there
- **Both**: Git for Windows installed and the PowerShell tool on. Claude Code turns the PowerShell tool on
  by default for claude.ai and Console accounts; on Amazon Bedrock, Google Cloud and Microsoft Foundry set
  `CLAUDE_CODE_USE_POWERSHELL_TOOL=1`. Each tool call is judged by the analysis for its own tool. With both
  tools, Claude often picks PowerShell for a plain shell command

If Claude Code does not find Git Bash, set `CLAUDE_CODE_GIT_BASH_PATH` in your Claude settings as its setup
page describes; the plugin finds Git Bash the same way (that variable, else `Program Files\Git\bin\bash.exe`,
else the `bin\bash.exe` beside the `git` on PATH).

## No sandbox on native Windows

Claude Code's sandbox runs on macOS, Linux and WSL2 only. Its
[sandboxing page](https://code.claude.com/docs/en/sandboxing) (read 2026-12-07) says: "On native Windows,
Claude Code runs commands unsandboxed. To use the sandbox on a Windows machine, run Claude Code inside a WSL2
distribution."

The approval gate was never a sandbox (README, "Security model"): it is a guard against mistakes. On macOS
and Linux the README points to Claude Code's sandbox for containment; on native Windows there is none, so
every allowed command runs with your user's full rights. Use WSL2, or a separate Windows user or machine,
when you need containment.

## Setup and recovery when hooks cannot start

`/implement-from-spec:setup` runs `python3 -I <plugin root>/skills/setup/scripts/bootstrap.py`, which checks
the interpreter (3.13 or later on Windows) and then runs the doctor. On Windows the doctor also reports the
host: its version and build, the PowerShell engines at their install locations, Git Bash, the `python3` that
PATH finds and whether it is setup's link, and the machine's long-path setting (reported, never changed). When
a Python is installed but `python3` does not name it, the doctor and `install.py` offer the link command
instead of installing a second Python.

A hook that cannot start blocks the call it guards: with `"onFailure": "block"` (Claude Code 2.1.295 or later)
a missing `python3` blocks every tool call of every session with the plugin enabled, Read included, and the
prompt hook stops every prompt. Nothing can be fixed from inside such a session. The fix runs in your own
terminal, with an interpreter that does start:

    py -3 -I "<plugin root>\skills\setup\scripts\bootstrap.py" --link-python3

then open a new terminal and a new Claude Code session. `<plugin root>` is the directory Claude Code reads the
plugin from: your copy of the repository for a marketplace added from a local path, otherwise the plugin's
directory under `%USERPROFILE%\.claude\plugins\`. If you cannot fix `python3` at once, turn the plugin off in
`enabledPlugins` of your Claude settings.

Situations the link does not cover:

- **Python upgraded.** A Python upgrade that replaces `python.exe` leaves the old `python3.exe` as a separate
  file. The doctor and the session-start notice warn about it; delete `python3.exe` and run the command again
- **Microsoft Store placeholder.** The `python3` App Execution Alias opens the Store and runs no
  interpreter. The bootstrap cannot catch it, because the placeholder starts no Python; the doctor and the
  session-start notice report it when another interpreter runs them. Turn the alias off in Settings, Apps,
  Advanced app settings, App execution aliases
- **Uninstall.** `install.py --uninstall` does not remove the link. Delete `python3.exe` yourself

### Job leftovers, absolute tools, and atomic installs

Ending a child's process tree on Windows is not always certain: a process that detached from the job or is
being debugged can survive the teardown. When that happens, the doctor, `install.py`, the dependency audit, the
IaC scan and `tf-scratch.py` each add a `Warning: <tool>: not every process of the run could be ended or
checked: <what>` line right before their final status line, and their JSON report gets a `warnings` list
(empty when nothing was left running); the same line goes to standard error as it happens. This never changes
a status, a gate result or an exit code: it is a warning beside the run's own result, not a result of its own.

When `install.py --uninstall` reaches a dependency setup only installed through a vendor instruction (a
Windows Installer or a vendor script, nothing setup itself ran or owns a path to remove), it reports that
dependency as `handed off`, not as removed, prints the instruction, and names it in a `handed_off` JSON field;
a later `--uninstall` does not hand off the same software again once you have removed it yourself.

Setup resolves a bare tool name against the PATH of the child it is about to start, not its own: a tool one
step installs into an extra directory (uv, placed there by pipx) is found by the next step's bare name,
excluding the step's own working directory and the directory setup started in. Before running an absolute
tool path, on every platform, setup trust-checks it as it already does a bare name on Windows: a file in a
folder someone other than you or an administrator can write, or inside the project, is refused as unusable
rather than run. A zip archive setup extracts is unpacked into a fresh private sibling directory first and
renamed into place only once every member is written, so a full disk, a bad checksum or an interrupted
extraction never leaves a partial install that a later run would refuse as an existing one it never recorded;
the partial directory is left where it is, named in the error, for you to remove.

## Where state lives

On Windows the plugin keeps its state under your local application data folder, which it reads from the
Windows known folder (`FOLDERID_LocalAppData`), never from the `LOCALAPPDATA` variable, so no settings file can
move it:

- `<LocalAppData>\implement-from-spec\`: setup's doctor result and install journal (`setup\`), the review
  snapshots, the activation records, the dependency audit's advisory data and build-tool output, the IaC
  scans' raw output, the hook timing log, and the private temporary directories the scripts make (`tmp\`)
- `<LocalAppData>\spec-external-review\`: saved external reviews, unless `SPEC_REVIEW_HOME` is set
- The gate state and the reviewer registrations stay in the plugin's data directory, which Claude Code sets
  (`%USERPROFILE%\.claude\plugins\data\<id>\`)

`<LocalAppData>` is normally `C:\Users\<you>\AppData\Local`. Each directory the plugin creates there is
private: owner-only access, inheritance off. A directory that already exists and is open to other users is
refused, never repaired, and so is one whose parent another user owns. The protection is against other
users; it does not isolate the plugin from other processes running as you.

The private directories under `tmp\` that hold a tool's output during a run are removed when the run ends. When
a process of the ended run still holds a file open, Windows refuses the delete; the removal is retried for about a
second, and a directory still left is removed by a later run once it is more than 24 hours old.

To remove the plugin's state after uninstalling, in PowerShell:

    Remove-Item -Recurse "$env:LOCALAPPDATA\implement-from-spec", "$env:LOCALAPPDATA\spec-external-review"

### The hook timing log

The hooks can log how long each of their checks takes. The log is off unless `IFS_HOOK_TIMING_LOG` is set to a
file name such as `hooks.tsv` (letters, digits, `_`, `.` and `-`, ending in `.tsv`); the log is then
`<LocalAppData>\implement-from-spec\hook-timing\hooks.tsv`, on Windows as on macOS and Linux
(`~/.local/state/implement-from-spec/hook-timing/` there). Any other value, a path elsewhere included, turns
nothing on. The directory and the file are private, as above.

Each line is tab-separated: the UTC start time, the check or hook, the tool name, the agent id, the duration in
milliseconds, the session id, and for a check the hook that ran it. The log stops growing at 64 MiB. An append
that fails (the cap reached, the file held by another hook for more than 20 ms, a file that is not private) is
not lost without trace: one line, with the UTC time, the error class and its message, is appended to
`hooks.failures.tsv` beside the log (capped at 1 MiB). The number of lines in that file is the number of appends
lost, each holding one hook call's lines:

    (Get-Content "$env:LOCALAPPDATA\implement-from-spec\hook-timing\hooks.failures.tsv").Count

When the directory itself is refused (open to other users, or owned by someone else), neither file is written and
the failure leaves no trace. The doctor and the session-start notice do not read either file. A program that holds
the log open without allowing others to write it makes the hooks' appends fail, so read it with a viewer that
does not lock it, or copy it first. Whether the timing log is on never changes a hook's decision.

### The state root on macOS and Linux

The same release changes one thing on macOS and Linux. Earlier releases created
`~/.local/state/implement-from-spec` and its parents with mode 0755, and the platform layer now refuses a
state directory that others can read. Instead of refusing that existing directory, the plugin narrows it to
0700 when it is your own and no other user can write it. A directory other users can write is still refused,
because they could have put entries in it, and the directory Claude Code chooses (`CLAUDE_PLUGIN_DATA`) is
never changed.

## The approval gate and PowerShell

The PowerShell tool is gated in every gated session, as the Bash tool is. The gate does nothing outside a
gated session.

The gate reads each command with PowerShell's own parser: a helper script, run by the engine the tool runs
(above), receives the command as data on standard input and prints its syntax tree; nothing is evaluated. The
engine must be a trusted file, owned by you or an administrator and writable by no one else. PowerShell 7
installed but untrusted is not replaced by 5.1, whose tree would describe a different command: the parse
fails. The tree is then checked against a positive allowlist of cmdlets by their full names, the engine's
built-in aliases (never your session's), parameters, native programs by name, and AWS Tools cmdlets by the
service operation they call.

Before approval, in a gated project:

- Allowed: reading and listing (`Get-ChildItem`, `Get-Content`, `Get-Item`, `Test-Path`, `Select-String`,
  `Resolve-Path`), writing with `Set-Content`, `Add-Content`, `Out-File` or `New-Item` inside the planning
  folders, git's read subcommands, and the plugin's own scripts
- Denied, as a write at the working directory and its repository: a command the parser rejects, a missing or
  untrusted engine, an engine that is not the `pwsh.exe` PATH finds (above), a helper that fails or exceeds its
  limits, and every construct the analysis cannot see into: script blocks, `Invoke-Expression`, the call and
  dot-source operators with a computed target, nested interpreters, encoded commands, subexpressions,
  splatting, assignments, functions, unknown commands or parameters, providers other than the file system,
  wildcard or computed destinations, and PowerShell 7's ternary, null-coalescing and null-conditional
  operators. For a command that cannot be parsed, the denial suggests a Bash command or simpler commands
- Also denied, for the same reason: the functions PowerShell defines in every session, which it finds before
  a cmdlet or program of the same name. `cd..`, `cd\`, `cd~` and the drive functions `A:` to `Z:` change the
  location that later relative paths in the command are read against; `mkdir`, `help`, `more` and the
  others run script code. A program the gate cannot be sure of is denied too: one it does not find on PATH,
  one it finds but does not trust (inside the repository or the working directory, or changeable by someone
  other than you or an administrator), a PowerShell script (`.ps1`) found on PATH (npm's launchers excepted, see
  [npm programs from PowerShell](#npm-programs-from-powershell)) or named by its path (`.\x.ps1`), a program
  named by a path without an `.exe`, `.com`, `.cmd` or `.bat` suffix, and a file Windows starts through its
  extension's association
- Waits for approval: anything else, such as a native program off the allowlist. A batch file (`.cmd`,
  `.bat`) is never permitted before approval, whatever its name: Windows runs it through `cmd.exe`, which
  parses its command line again. `git.cmd status` therefore waits, where `git status` with `git.exe` runs

After approval:

- Writes are judged as for Bash; a native program's command line goes through the same analysis and command
  rules as a Bash command, so `terraform apply` asks from PowerShell as it does from Bash
- A command that cannot be read, and an opaque construct, asks you, since it could hide a live change. So a
  command that changes the location with `cd..`, `cd\` or a drive function asks, and its later relative
  writes are not judged as if the location were unchanged
- A batch file given an argument that holds a character `cmd.exe` interprets (`%`, `!`, `^`, `&`, `|`, `<`,
  `>`, a double quote or a control character) is opaque and asks, since the program would not get the
  argument the gate read. The same rule applies to a batch file started from Git Bash
- A write the gate cannot resolve asks. A native program started from PowerShell gets a `/x` or `\x` path
  unconverted and reads it from the root of the current drive, so the gate never resolves such a word through
  Git Bash's mount table as it does for a Bash command; it counts as unresolved
- An AWS Tools cmdlet whose operation changes something asks before and after approval

The gate finds a program as PowerShell does: the PATH entries in order (a relative entry against the current
location), and in each directory the name itself when it has an extension, then `name.ps1`, then the name with
each `PATHEXT` extension. The first file found is the one judged; a refused first match is never passed over for
a later, trusted one. git's read commands, and `python3` running the plugin's own scripts, are permitted before
approval only when the file found is that program's own binary (`git.exe` or `git.com`; `python3.exe` for
`python3`): a `git.ps1` launcher, a `git.cmd` or a `python3.ps1` found first on PATH waits for approval like any
other program. git's read commands are permitted only without global options other than `--no-pager` and `-P`:
`git -C <dir>`, `--git-dir` and `--work-tree` point git at another repository, whose own configuration can name a
program for git to run, so from PowerShell they wait for approval.

### git commands the gate cannot see into

git runs programs its command line does not show: the repository's configuration can name a pager, an fsmonitor
hook, diff and textconv drivers and aliases; a variable can name another repository or program; some options
and subcommands start a program themselves. The gate therefore treats these git commands as opaque, from Bash
under Git Bash and from PowerShell alike, on Windows as on macOS and Linux. In a gated project they are denied
before approval, as a write at the working directory would be, and after approval they ask you:

- git run in another repository: `git -C <dir>`, `--git-dir` or `--work-tree` naming a repository other than the
  one holding the working directory, and a `cd`, `pushd` or `env -C` earlier in the same command that leads out of
  it (`cd ../other && git status`). A repository a gated skill was started in counts as its own, from Bash:
  `git -C <project> diff` from a directory outside the project does not ask. A repository the session knows only
  because a plan was written into its `ai-planning\` does not count when the plugin is installed as a plugin; with
  the skills installed without the plugin's hooks registration, which has no skill activation, it still does.
  Starting a gated skill through the Skill tool counts as starting it, in the repository that holds the working
  directory at that moment, so a `cd` into another repository just before adds that repository too. That repository's own configuration then runs, as it does for `git status`
  inside it. From PowerShell before approval every `-C`, `--git-dir` and `--work-tree` still waits
- A subcommand git does not have built in: an alias from the configuration (`git st`, `git lg`) or a `git-<name>`
  program on PATH. A subcommand that a git release newer than the gate's list adds asks too until the plugin
  lists it; if your git is newer than the plugin, a new built-in command may ask where you expect it to run
- A request for help: `git help`, `--help`, `--help-all` and a lone `-h`, which open a manual page, a browser or a
  pager
- A subcommand option that starts a program (`--ext-diff`, `--textconv`, `--filters`, `--upload-pack`, `--exec`,
  `grep -O`, `rebase -x` and others), the subcommands that always start one (`difftool`, `mergetool`, `hook`,
  `maintenance` and others), and `git config --edit` or a `git config` write with `--global`, `--system` or
  `--file`. git accepts any unambiguous prefix of a long option, so an abbreviation counts as the option:
  `git ls-remote --upload-p=...` is `--upload-pack`, `git config --glob` is `--global`. Real options that only
  share a prefix (`git grep --text`, `git rev-list --filter`) are not affected
- A `GIT_*` variable the command sets (other than a few that name no configuration, repository or program, such as
  `GIT_TERMINAL_PROMPT` or the author and committer names), or `PAGER`, `EDITOR`, `VISUAL` or `SSH_ASKPASS`. Windows
  reads variable names in any letter case, so `git_dir` counts as `GIT_DIR`. In PowerShell, `$env:GIT_DIR = ...`,
  or `Set-Item env:GIT_PAGER ...`, makes every later git of the same command opaque, and the question names the
  variable

Configuration your repository or your user account already holds (its `.git\config`, your global
`.gitconfig`) still runs when git runs, as it does for a plain `git status`; the gate does not read it.

### git commands that write files

Besides the commands that rewrite the work tree (`checkout`, `reset`, `merge`, `stash` and the others), the gate
counts as writes the git commands that write a path you give them: `git bugreport` and `git diagnose` reports,
`git bundle create`, `git merge-file`, `git mailsplit` and `git mailinfo`, `git format-patch -o`, `git clone`,
`git init`, `git worktree add`, `move`, `remove` and `repair`, `git credential-store`, the marks files of
`git fast-export` and `git fast-import`, `git read-tree --index-output`, the pack, index and commit-graph
commands given an output path, and `git interpret-trailers --in-place`. A relative path is placed where git puts
it: some commands read it from the directory git runs in, others from the top of the work tree. Before approval
each is denied when that path is in the project outside `ai-planning\`, and after approval it is judged like any
other write. Three forms write paths the input names, not the command line, so the gate cannot tell where they
write: `git apply --unsafe-paths`, `git fast-import --allow-unsafe-features` or `--relative-marks`, and
`git checkout-index --prefix`, which writes every file of the index under the prefix. In a gated project they are
denied before approval and ask after it. From PowerShell, before approval, none of these runs at all: the
read-only list holds no git command that writes. A git command that writes files and that the plugin's list
misses is read as writing only inside `.git`, so from Bash before approval it is not caught.

After approval, a command that can write anywhere under a directory asks when the directory holds your Claude
settings or hooks or a project's `.claude\settings.json`, `settings.local.json` or `.claude\hooks\`: a formatter
or a `git checkout` at the top of such a repository, `git clone` or `git worktree add` into `.claude\`, an
archive extracted there. `tar`, `unzip`, `patch`, `git apply` and `git am` ask at or above such a directory even
when nothing is there yet, since their input can create the files. A git command that writes tracked files back
(`checkout`, `switch`, `restore`, `reset`, `merge`, `pull`, `stash` and the others) also asks when the project's
index tracks one of those files though it is not on disk; the gate reads the index file itself rather than run
git. It does not predict what the revision you move to holds: a checkout of a branch that adds `.claude\`
settings neither the work tree nor the index has yet does not ask. A tree writer at the top of a repository with
settings asks at every run.

`checkout`, `switch`, `merge`, `rebase` and `reset` of another revision, and `pull` (any form) or
`restore --source` naming one, also ask after approval, on every platform, when the project holds a `.claude\`
entry: moving to another revision can bring in settings or hooks the work tree and the index do not have yet.
The current branch, `HEAD`, `@` and an on-disk path are not "another revision"; `checkout -` and `switch -`
read as the previous branch. In a project with no `.claude\` entry yet, such a command instead lists what the
revision would bring with a read-only `git ls-tree` (never the work tree): a `.claude` entry in any letter
case asks, and so does anything the gate cannot resolve into a plain listing — a name git cannot resolve, a
pull from a remote (only `git pull . BRANCH`, which never fetches, is listed), `git -c`, `--git-dir`,
`--work-tree`, or a `GIT_*` assignment before `git`. Checking out a new branch (`checkout -b`, `switch -c`,
`--orphan`) is not checked this way.

Before approval, `git init` and `git clone` into a planning folder (`ai-planning\`, `.claude\`), or run from
one, are denied, as any other write there would be outside those folders; so are `tar`, `unzip`, `patch -i`,
`cp -r`, `rsync -r`/`-a` and `mv` of a directory, when what they would place there holds a `.git` entry or a
git control file, or cannot be listed in advance (standard input, an expansion, a link or symlink member, a
tree too large to walk) — a plain tree, with nothing of the kind, is unaffected. After approval, `git init
--bare` and `git clone --bare` or `--mirror` into a planning folder still ask, since a bare repository has no
work tree for the gate to read before the next command runs in it.

### Formatters, archives, uv and inline code

A formatter, an archive extraction, `patch` and inline interpreter code (`python -c`, `node -e`, a here-document)
can write anywhere under the directory they run in. Before a project's plan is approved, such a command run in a
directory that holds the project is denied, from Bash and from PowerShell alike: `ruff format` or `tar -xf a.tar`
in the folder above your repository waits for the approval, as a write into the repository does. With the
plugin, a repository a gated skill was started in counts even before it has a plan. Once every project below is
approved, only the settings rules above apply.

`uv add`, `remove`, `lock`, `sync` and `version` are judged by what uv writes: `pyproject.toml`, `uv.lock` and the
environment (`.venv`, or `UV_PROJECT_ENVIRONMENT`) of each directory from where uv starts upward that holds a
`pyproject.toml`, and the cache when `--cache-dir` or `UV_CACHE_DIR` sets it. uv starts in the `--project`
directory, `UV_PROJECT`, the `--directory` directory, `UV_WORKING_DIR`, or else the working directory. So
`uv sync` run from `ai-planning\` is denied before approval, since it writes the project's lock and `.venv`, and
after approval `uv sync` beside `.claude\settings.json` does not ask, while `uv sync --project .claude\hooks`
does. `uv init` counts as writing anywhere under its directory.

`uv run` first brings the project environment up to date, as `uv sync` does, so it is judged by the same
targets: before approval `uv run pytest` in a repository with a `pyproject.toml` is denied, while
`uv run --no-sync pytest` (or `UV_NO_SYNC=1`, `--no-project`, `UV_NO_PROJECT=1`) is allowed; with `--frozen` or
`--locked` it does not count as writing `uv.lock`; outside a project it syncs nothing. The command `uv run`,
`uv tool run` or `uvx` runs is judged as a command of its own, after uv's own options, and in the directory
`--directory` names. `uv venv` (also spelled `uv v` or `uv virtualenv`) counts as writing the environment it
creates, `.venv` or the path you give it, under the working directory.

`uv export -o`, `uv pip compile -o` and `uv build` write the file or directory they are given, and
`uv build` without `-o` or `--out-dir` writes `dist\` in the source directory (beside a source distribution it
is given; with `--package`, `--all` or `--all-packages` also in every project root above it). `uv format`
rewrites the Python files of its project, so it counts as writing anywhere under its directory and every project
root above it; `--check` and `--diff` write nothing. `uv pip install`, `sync` and `uninstall` with `--target` or
`--prefix` write that directory (not under `--dry-run`), and an install there counts as creating whatever paths
the packages name. So before approval `uv build` in a project is denied; after approval `uv build -o out` does
not ask, while `uv export -o .claude\settings.json`, `uv format` beside `.claude\settings.json` and
`uv pip sync --target . requirements.txt` at the top of a project do.

`uv cache clean` and `prune` write the cache directory (`--cache-dir`, `UV_CACHE_DIR`, else the user cache);
`uv python install`, `upgrade` and `uninstall` write the install directory and, unless `--no-bin`, the bin
directory, and `uv python pin` writes `.python-version`. Every other `uv` subcommand this page does not name
(`uv tool install`, `self`, `publish`, `auth`, a new `uv cache` action) is read as writing anywhere under its
directory, the same as an unresolved option (above).

Every rule above that reads `python3` or `python` also reads the Windows Python launcher, `py` and `pyw`
(`py.exe` once its suffix is dropped), the same way: its version selector (`-3`, `-3.12`, `-3.12-64`, `-V:TAG`)
is read and dropped first, and the option, inline-code and standard-input rules apply to what follows it, so
`py -3 -c "..."` and `py -3 - < x.py` are judged as `python3 -c "..."` and `python3 - < x.py` are.

An interpreter that reads its program from standard input runs code the gate never sees: `python3 - < x.py`,
`cat x.js | node`, `python3 /dev/stdin`, `node -i`, `php -a`, `ruby -`, `perl -`, `bun run -`, `deno run -`, and
`uv run -`, which runs as `python -` does. An option whose value is `/dev/stdin`, `/dev/fd/N` or
`/proc/self/fd/N` (`php -f`, `node -r`, `ruby -r`) reads the program from there too, even together with `-c`
code. Such a command counts as creating whatever paths its input names:
denied before approval in a project, and after approval asking at or above your Claude settings or a project's
`.claude\` even when no settings are there yet; below those directories it does not ask. A program the command
itself holds (a here-document or a here-string) is read as inline code, below, unless a `<` redirection after
it replaces it with a file. An interpreter with no program word counts when its input is visibly fed (a `<` or
a pipe) and, failing closed, when it is started with no words at all: a bare `python3` or `node` asks after
approval at the top of a project. From PowerShell the gate does not see what a PowerShell pipeline feeds a
program, so `Get-Content x.py | python -u` is not counted, while `python -` and a bare `python` are.
`uv run <URL>` runs a script uv downloads, and counts the same way.

The gate reads uv's options from tables taken from uv's command-line reference: uv's global options, those of `uv
run`, `uv tool run` and `uvx`, and those of `uv venv`, `sync`, `lock`, `add`, `remove`, `init`, `version`,
`build`, `format` and every `uv pip` subcommand. An option those tables do not list may take a value, so the gate
cannot tell which word is the command or the path; such a command is denied before approval and asks after it.
`--no_workspace` counts as `--no-project`, and `--no-frozen` or `--no-locked` after `--frozen` or `--locked`
switches it back.

Inline code counts as writing unless the gate can see that it only reads: no write call it knows, no code built
at run time (`exec`, `eval`, `getattr`, `importlib`, a computed `require`), and every `open()` reading. The gate
reads the inline code of `python` and `pypy` (`-c`), `node` and `bun` (`-e`, `-p`, `--eval`, `--print`), `ruby`
(`-e`), `perl` (`-e`, `-E`), `php` (`-r`, `-B`, `-R`, `-E`) and `deno eval`. `open('a')` with no mode reads. Code that
runs commands or computes the paths it writes is treated like an archive extraction: after approval it asks when
its working directory is at or above your Claude settings or a project's `.claude\`, even when no settings are
there yet. Some code that only reads still asks, when the gate cannot tell.

### npm programs from PowerShell

npm installs a program such as `cdk` as three files side by side, `cdk`, `cdk.cmd` and `cdk.ps1`, and PowerShell
runs `cdk.ps1`; the Node.js installer puts `npm.ps1` and `npx.ps1` beside `node.exe`. The gate does not read
PowerShell scripts, but it recognises these launchers: a `.ps1` found on PATH whose text is exactly what npm
generates (CRLF line ends and a byte order mark accepted) is judged as the program it starts, with the words you
wrote. So after approval `cdk synth` runs and `cdk deploy` asks, as from Bash, and so does `cdk.ps1 deploy`: the
command rules name the program, so a name typed with its launcher's suffix meets them as the program. The `node`
the launcher would run must be the `node.exe` PATH finds, and the launcher and that `node.exe` must both be files
the gate trusts (as above). A launcher is never permitted before approval.

A launcher is a PowerShell script, so PowerShell hands it its arguments as a script's arguments, not as the
words a native program gets. Three forms therefore make the command opaque, asking after approval: a comma list
(`cdk deploy,Stack`, which reaches the launcher as an array), a parameter with an attached value (`-c:x`), and the
end-of-parameters token `--`, which PowerShell's parameter binder may remove. Plain words and switches
(`cdk synth --all Stack`) are read as written.

Any other case is a script the gate cannot read, and asks after approval: a launcher whose text differs in a single
character (edited, or written by an npm version whose template differs from the one the gate knows), a launcher
named by its path (`.\node_modules\.bin\cdk.ps1`), one whose target leaves its own directory, and one whose
`node.exe` beside it is not the one PATH finds. This is the current behaviour and may change; the launcher rule has
unit tests on macOS but has not yet run on Windows (see [Test status](#test-status)).

Comparisons ignore letter case on Windows, and a program word matches the command rules without one Windows
suffix: an executable's, a batch file's, a PowerShell script's or one listed in `PATHEXT` (`terraform.exe`,
`CDK.CMD`, `cdk.ps1`); only one suffix is dropped, so `cdk.ps1.exe` is not `cdk`. A plan that a checkout converts
to CRLF line endings keeps its approval: the plan digest reads a CRLF pair as LF.

Path forms the plugin's Windows file layer and the gate refuse, each with its reason: UNC paths, device and
extended namespaces given as input (`\\?\`, `\\.\`), drive-relative paths (a bare `C:` included, which names the
current directory of drive C:, not its root), alternate data streams, reserved device names (`CON`, `NUL`, `COM1`
and the others, with or without an extension), components ending in a dot or a space, and components that look like
8.3 short names (`PROGRA~1`). That last rule is a heuristic: a real long name holding `~` followed by a digit is
refused too.

In a gated session the gate applies the same rules to every path an edit, a Bash command or a PowerShell command
gives, before any of its guards looks at the path, because Windows opens several of these spellings as another
name: NTFS opens `settings.local.json::$DATA` as `settings.local.json`, and drops a trailing dot or space. An Edit
or Write to such a path is denied with the reason, before or after approval; name the file by its plain path. A
shell command that writes to one is denied before approval and asks after it. The short-name rule applies to
the path text the call gives, not to the working directory it is joined to.

The external reviewer's filter matches sensitive file names (`.env`, keys, credentials) in their `/` spelling, so
`.kube\config` is matched as `.kube/config`; other spellings of one name (a trailing dot, a stream, a short name)
are refused when the file is opened.

Before approval, no path with a `.git` component is written in the folders writable before approval
(`ai-planning/`, `.claude/`), by an edit or a shell command, on every platform: git's read commands follow a
repository's own configuration (`core.fsmonitor`, `core.pager`, diff drivers), which can run a program, so a `.git`
made there would let a later `git status` run what the model wrote. After approval such writes are judged like any
other.

### Which engine the tool runs

Claude Code finds `pwsh.exe` through PATH, while the gate parses with the engine at the fixed locations above.
When another `pwsh.exe` comes first on PATH (a Microsoft Store or per-user installation, a preview release, or a
file someone planted), or PowerShell 7 is installed but not on PATH, the two could read one command in different
grammars. The gate therefore compares them before it parses: the first `pwsh.exe` an absolute PATH entry holds
must be the same file as `Program Files\PowerShell\7\pwsh.exe`, and with Windows PowerShell only there must be
none. Otherwise every PowerShell command counts as one that cannot be parsed: denied before approval, asking after
it. Install PowerShell 7 with the MSI at its default location and keep no other `pwsh.exe` earlier on PATH.

A Microsoft Store, Scoop or other second `pwsh.exe` that comes first on PATH therefore makes every
PowerShell command of a gated session unusable, not only the ones that need PowerShell 7: the denial reads "the
PowerShell tool may run `<path>` (pwsh.exe on PATH), not the engine at its install location". The same happens
with Windows PowerShell 5.1 alone and any `pwsh.exe` on PATH. To fix it:

1. In a new PowerShell window, list every `pwsh.exe` PATH reaches, in order:
   `Get-Command pwsh.exe -All | Select-Object -ExpandProperty Source`
2. Make `C:\Program Files\PowerShell\7\pwsh.exe` the first line, or, with Windows PowerShell 5.1 only, make the
   list empty. Either install PowerShell 7 with its MSI and move `C:\Program Files\PowerShell\7\` before the other
   directory in your PATH (System Properties, Environment Variables), or remove the other `pwsh.exe` from PATH: for
   a Store installation turn its `pwsh.exe` alias off in Settings, Apps, Advanced app settings, App execution
   aliases, or uninstall it; for Scoop or a portable copy, remove its directory from PATH or uninstall it
3. Start a new Claude Code session from a new terminal, since a running session keeps the PATH it started with

Until then, Claude can still use the Bash tool when Git Bash is installed.

What remains: the comparison is the gate's own PATH search in the hook's environment, not Claude Code's lookup. A
lookup by Claude Code that differs from it (another search order, a relative PATH entry, an App Execution Alias)
would not be seen. How Claude Code finds `pwsh.exe` on Windows has not yet been checked on the test instances.

## External reviewer

The external review runs in a reviewer subagent through the Bash tool, and reviewers' PowerShell calls are
denied, because the reviewer allowlist is a POSIX-shell analysis. On native Windows the external review
therefore needs Git Bash (the Git Bash or both configuration). Without it the runner's call is denied and the
external stage does not run, which `external_review_policy` treats as for any reviewer that cannot run.

A reviewer's drive-relative paths are refused on Windows: a Read, Grep or Glob path, a Glob pattern or any Bash
word that starts with a drive letter and a colon not followed by a slash (`C:x`, a bare `C:`), because Windows
reads it from that drive's own current directory. This includes an unquoted `C:\Projects\x`, which Git Bash
hands over as `C:Projectsx`. Write `C:/Projects/x` or quote the backslash path. The rule looks only at the word's
first two characters, so a search pattern such as `a:b` is refused too.

- `aws-profile` works as on macOS: the AWS CLI v2, resolved to an absolute path, signs with your profile
- `api-key` does not use the bash wrapper `core/scripts/bedrock-gpt` on Windows: the review script makes the
  same request itself, with the key only in the request header, never on a command line, in a file or in a
  child's environment, redirects refused and certificates taken from the Windows certificate stores only.
  `curl` and `jq` are not needed
- `command`: `external_review_command` must be a JSON array of strings on Windows, such as
  `["C:\\Tools\\reviewer.exe", "--model", "x"]`. A shell-style line is refused there, because splitting it
  would read each backslash as an escape. macOS and Linux accept both forms. A `.cmd` or `.bat` reviewer is
  started through `cmd.exe` with only the arguments the batch rule accepts

Details: [external-review.md](external-review.md).

## Installs outside setup

Setup installs only through its `install.py`, after a dry run you saw, and its install command always asks,
whatever you have configured.

The scan for installs by **other** means is off by default and is the plugin option `install_scan`
(`install_scan = on` in `/config`, or `/plugin configure implement-from-spec@implement-from-spec`). It is a
lexical guess about commands that are not setup's, so it can ask about a command that installs nothing — a
`curl -o` into a file followed by `ls` or `grep` of that file did — and a question about work you did not ask
about teaches approving prompts unread. The option decides one prompt and nothing else: off, this plugin's
install scan asks nothing; on, it asks you to approve a command whose text it recognised. One exception, in
either direction only towards asking: if the check itself fails with an error, its fail-closed fallback asks
about an over-long command and about an install it still recognises, whatever the option is, because a broken
check should leave you a prompt to read rather than silence. Neither value
overrides another guard — setup's own `install.py --apply` asks whatever the option is, and in a gated project
the gate's own command rules and PowerShell analysis still apply, so a construct they treat as opaque (a `.ps1`
script, a computed program name) is denied before approval and asks after it, scan or no scan. Neither value
makes anything read a downloaded file's contents. With the scan on, a command that installs software on Windows
by other means asks, with what was recognised in the prompt: `winget install`, `add`, `upgrade`, `import` and
`configure`; `msiexec` with a
switch; `choco install` or `upgrade` and `cinst`; `scoop install` or `update`; the `Install-Package`,
`Install-Module`, `Install-Script`, `Install-PSResource` and `Install-WindowsFeature` cmdlets; `Add-AppxPackage`,
`Add-AppPackage`, `Add-AppxProvisionedPackage`, `Add-WindowsPackage`, `Add-WindowsCapability` and
`Enable-WindowsOptionalFeature`; `dism` with `/add-package`, `/add-capability` or `/enable-feature`; `wusa`; an
installer package (`.msi`, `.msix`, `.msixbundle`, `.appx`, `.appxbundle`, `.msp`, `.msu`, `.appinstaller`) run as
a command or given to `Start-Process` or `Invoke-Item`; a download run as code (`irm ... | iex` and its variants);
and a download saved to a file (`iwr -OutFile`, `curl -o`, `wget -O`, `Start-BitsTransfer`,
`WebClient.DownloadFile`) that the same command then **runs**: the saved file as the command word, with or
without the call or dot-source operator (`.\setup.exe`, `& .\i.ps1`, quotes around a path with a space in it or
not), given to `Start-Process` or `Invoke-Item`, handed to an interpreter (`node ws_main.js`,
`python installer.py`, `msiexec /i x.msi`), or fed to one through a pipe (`cat x.js | node`,
`type s.ps1 | powershell -`).
Naming the file is not running it, so `ls -la ws_main.js`, `grep ... ws_main.js` and `cat x.exe` after a
download are not matches, and neither is an interpreter's name read as another program's argument
(`grep python catalog.txt`). The file that is run is not compared to the one the download saved, so
`curl -o a.js && node b.js` asks too: a download and then an execution is the shape the scan asks about, and a
destination the command computes or a file renamed in between would defeat any comparison. A
PowerShell command whose call or dot-source operator runs a program named by an expression (`& $tool`,
`& ('win'+'get')`, `& $_`), with a comment between the operator and the target (`& <# c #> $t`) or a variable
anywhere later in a quoted or unquoted target word (`& "C:\Tools\$name.exe"`, `. "$dir\setup.ps1"`), asks as
well, since its program cannot be read from the text. The same class through a cmdlet asks too: `Start-Process`
(`start`, `saps`) or `Invoke-Item` (`ii`) given a computed path (a variable other than `$env:...`, an
expression, a subexpression, a splatted hash table, or `ii` fed from a pipe), and `Invoke-Expression` (`iex`)
given code that is not a plain literal (a variable, an expression, a script block, or no argument at all, so
the code comes from the pipeline; `iex 'Get-Date'` stays silent). A program named by its path is matched like
its bare name (`& C:\Tools\choco.exe install git`).

The match is lexical, on a copy of the command with letter case folded, continued lines joined and the quote and
escape characters the shells drop removed, so `w`inget`, `"winget"` and `w^inget` all ask. A match where nothing
is installed only asks once more. A command the check cannot read — longer than 64 KiB, or needing more work to
analyse than its length allows — asks as unchecked while the scan is on, and with the scan off gets no question
either, so a long pasted script or here-document is quiet by default. It cannot see a program name built by an
earlier command or inside a script
file, an alias or function defined earlier in the session, an environment variable (`& $env:T`,
`Start-Process $env:T`, read as path text by design), or an installer that a script or program the command runs
starts itself. In a gated session the gate's PowerShell analysis treats computed names and scripts as opaque;
outside a gated session these forms are not caught.

## Terraform plan and test

The Terraform skills run each repository-code step through `core/scripts/tf-scratch.py`, one call per step,
the same line from Bash and from PowerShell: the listings that decide whether Terraform may run in place, the
private scratch copy of the files git tracks, the run's own CLI configuration, and `init -backend=false`,
`validate`, `providers` and TFLint in that copy. On Windows the copied files get a deny-execute entry for your
user instead of a cleared executable bit.

What differs on Windows: `tf-scratch.py env-prefix`, which on macOS and Linux prints the cleared environment
under which `validate`, the targeted plan and `terraform test` run in the project, refuses on Windows,
because no single Windows command clears a child's environment in a form the gate can analyse. A Windows run
therefore goes on as when the repository holds something Terraform must not run: `fmt` runs in the
project, `validate` runs in the scratch copy, and **the targeted plan and `terraform test` are your step**.
`tf-scratch.py` itself never runs `plan`, `test` or `apply`.

On every platform, `tf-scratch.py` refuses a `.terraform` junction or other reparse point the same way it
refuses a symbolic link, wherever it checks one (the repository walk that finds `.terraform`, a parent
directory on the way to a file it copies, the scratch directory itself), and never descends into one. A
`.tflint.hcl` or `.tflint.json` the repository carries is read as data for the review's own generated
configuration; a plugin or rule block whose attribute name is not a valid HCL identifier is dropped as a
finding rather than written into that configuration, which closed a route to add blocks of its own. `clean`
now also checks that the directory it is asked to remove still passes the same privacy check a new scratch
directory does (absolute, yours alone, no link or reparse point anywhere on the path), not only that it holds
the marker file, so a repository that commits a `.tf-scratch` file of its own is never removed. `env-prefix
--proxies` refuses a proxy value that carries a user name or password (`user:password@`), since the prefix is
printed and run as text, and that credential would land in every record of it.

## Known limits

- **No sandbox** (above)
- **Gate evals cannot run on native Windows.** `claude plugin eval` refuses every case that grants a shell
  tool where it cannot sandbox it: "Sandbox required but unavailable: sandbox is enabled but the Windows
  sandbox is not active on this session (feature gate off) ... Refusing to start without a working sandbox".
  The maintainers' Windows test pass records this as unsupported by the host, quoting the refusal, not as a
  pass. Until Claude Code's sandbox runs on Windows, the gate's eval cases are checked on macOS and Linux only
- **Eval scaffolds are bash.** `claude plugin eval` runs a case's scaffold as bash, so the PowerShell-only
  configuration cannot run staged eval cases at all
- **winget is absent on Windows Server.** Setup offers each tool's vendor download there. Many Windows install
  methods are taken from the vendors' documentation and are marked in setup's plan as not yet run end to end
- **No Windows recipe** for Claude Code itself (install it as its documentation says), Homebrew or cargo; the
  Python tools (Checkov, cfn-lint, TaskCat) use the same uv or pipx recipe as on other platforms
- **Terraform plan and test** are not run by the skill on Windows (above)
- **External review** needs Git Bash (above)
- **Which engine the tool runs**: the gate compares its own PATH search with the engine it parses with; Claude
  Code's own lookup is not checked (above). A Store, Scoop or other second `pwsh.exe` first on PATH makes every
  PowerShell command unusable in a gated session until it is removed from PATH or the engine at
  `Program Files\PowerShell\7` comes first (above)
- **npm launchers**: only a launcher whose text is exactly npm's generated one is judged as the program it
  starts; any other `.ps1` asks after approval, and so does a launcher given a comma list, a parameter with an
  attached value or `--` (above)
- **Line endings**: a copy of the plugin made without git keeps the line ends it was given (above)
- **git**: git commands that run in another repository, an alias, a help request, an option that starts a
  program (abbreviated too) or a `GIT_*` variable the command sets ask after approval and are denied before it; a
  subcommand newer than the plugin's list asks until it is listed; a git subcommand that writes files and that the
  plugin's writer list misses is not caught from Bash before approval; a stopped rebase's intermediate commits are
  not listed when the gate checks what a revision brings (only the named revisions are); `cherry-pick` and `revert`
  of a commit that adds `.claude\` are not revision writers and are not checked this way; a `pull` from a remote
  always asks, even when what it fetches holds no `.claude\` entry; `HEAD~0` and other spellings of the current
  revision count as another revision (above)
- **Tree writers, uv and inline code**: with the skills installed without the plugin's hooks registration, a
  repository in which no plan has been written yet is not known to the gate, so a formatter or extraction in the
  folder above it is not denied; before any approval, such a command above your Claude configuration directory
  asks rather than being denied; `uv sync` and `uv add` build the project, and its build backend can write
  anywhere; inline code that spells every path it writes asks after approval only where settings or hooks are
  already there (above); an option of a uv command that the plugin's tables do not list (one a newer uv release
  adds) makes the command denied before approval and asking after it until the tables are updated; a program
  an interpreter reads from standard input (`python - < x.py`) is not read, as a script file is not: it counts
  as writing anywhere under its directory, and a bare `python3` with no words counts so too, which asks for a
  command that only starts an interpreter; from PowerShell, a program a PowerShell pipeline feeds to an
  interpreter that has options but no program word (`Get-Content x.py | python -u`) is not seen at all;
  `uv run --script`, `--isolated` and `--with` are judged as a full sync of the project, and a write word inside
  a string in inline code counts as a write, so some commands are denied or ask although they write nothing
  there; `uv tree`'s own lock update, and `uv python`'s install directory on Windows (the plugin reads uv's POSIX
  default there too), are not covered. This is the same on macOS and Linux
- **A stuck hook**: when another hook call of the session holds the gate's state for more than 5 seconds, the
  gate denies the call, before and after approval, and says the lock is held; an approval reply typed then is not
  recorded. Retry; if every call is denied so, end the stuck hook process or start a new session. The same holds
  for a reviewer subagent's calls and the review isolation's state. This is the same on macOS and Linux
- **`py -3` is the only recovery** when `python3` is missing: a hook cannot repair the interpreter that starts it

## Test status

The plugin's Windows tests run on Windows Server 2022 and 2025 hosts,
each in the three configurations: unit, contract and adversarial suites; the doctor and setup; the hook launch
and failure matrix; the gate's live sessions, the PowerShell differential suite (5.1 against 7) and the gate
eval cases; and end-to-end workflows. A release lists the passes in its notes. For this release:

- Tested on Windows Server 2022 and 2025, in all three configurations: the unit, contract and adversarial suites;
  the doctor and setup; the hook launch and failure matrix; the gate's live sessions and the PowerShell
  differential suite. Every one of these passed, with no failed test and no skipped security test
- Not run on Windows: the gate eval cases, which end "unsupported by host" because `claude plugin eval` refuses to
  start without Claude Code's Windows sandbox, which is not available (Known limits)
- Not run on Windows, with no Windows equivalent: 29 product tests whose case cannot arise there or has no
  Windows form. By kind: special files and FIFOs in a directory (Windows keeps its named pipes outside the file
  system's directories); file names NTFS cannot hold (control characters, undecodable bytes) and the escaping
  and collision checks built on them; a second name of the same repository (the macOS firmlinked data volume);
  a cap on the size of files a child writes (a Windows job limits memory, CPU time and processes instead); a
  host without the PowerShell engines; a gate-record reader without lock access; and the test harness's own
  tree staging, which runs only on the machine that drives the Windows hosts
- Not part of this release's Windows run: the opt-in end-to-end passes, and the real installs of the stack
  tools, which the test hosts (with no internet path) cannot download
- Unreadable files: the tests that make a file or directory unreadable use an access-denied entry in its access
  list on Windows instead of mode 000. Two cases have no Windows form, because Windows lets every user open a
  file by its path whatever the access lists of the folders above it: a reviewer's records below an unreadable
  folder, and a tracked file below one. A process that enables the backup privilege (administrators hold it)
  reads past such an entry, as root reads a mode-000 file
- The test configurations: the PowerShell-only configuration is provisioned with MinGit and Gpg4win, so `git` and
  `gpg` are there without Bash. The harness's own PowerShell
  scripts stay within Windows PowerShell 5.1 (checked by a pattern scan, not by the 5.1 parser), and the harness
  runs the suites on Python 3.15 or later only. That is the test interpreter; the plugin's own requirement on
  Windows stays Python 3.13 or later
- Not possible on native Windows: the gate eval cases (Known limits)
