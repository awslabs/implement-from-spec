# Changelog

Versions follow semantic versioning: a major version changes the gate's approval grammar or the
specification input formats, a minor version adds a stack or a check, a patch fixes or updates facts.

## 0.6.1 — 2026-12-22

### Changed

- The check that asks before a software install outside setup is now the plugin option `install_scan`, **off by
  default**; `install_scan = on` in `/config` (or `/plugin configure implement-from-spec@implement-from-spec`)
  turns it on. It covers winget, `msiexec`, choco, scoop, `dism`, `wusa`, the `Install-*` and `Add-Appx*`
  cmdlets, an installer package run directly, a download run as code, a download the same command runs, a
  PowerShell command whose program is named by an expression, and a command too long or too complex for the
  check to read, so a long pasted script or here-document is quiet with the option off. The one exception is a
  bug in the check itself: its fail-closed fallback still asks about an over-long command and a recognised
  install whatever the option is, so that a broken check is a prompt you can read rather than silence. It is
  the one prompt the option governs: in a gated project the gate's own command rules and PowerShell analysis
  still restrict and ask whatever the option is. It is a lexical guess about commands that are not
  setup's, and a guess that asks about work which installs nothing teaches approving prompts unread, so it is
  now something you switch on. Setup's own install command, `install.py --apply`, asks whatever the option is,
  with the plan of the dry run you saw; the setup skill offers to turn the scan on and never sets it itself
  ([docs/user-guide/windows.md](docs/user-guide/windows.md#installs-outside-setup))

### Fixed

- "A download saved to a file and then run" asked when nothing was run: the rule only required a later statement
  to *name* a file with a runnable extension, so `curl -sS <url> -o x.js && ls -la x.js && grep ... x.js` asked
  about an install. It now requires the saved file to be executed — the command word of a later statement, with
  or without the call or dot-source operator, a path given to `Start-Process` or `Invoke-Item`, or a file handed
  to an interpreter — so `ls`, `grep` and `cat` of a downloaded file no longer match, while `./setup.sh`,
  `node x.js`, `& .\x.ps1`, `python installer.py` and `msiexec /i x.msi` after a download still do
- The narrowed rule gave up three shapes that do run the saved file, now recognised again: a quoted path with a
  space in it (`& ".\Example App.exe"`), and a downloaded script fed to an interpreter through a pipe
  (`cat x.js | node`, `type s.ps1 | powershell -`), including an interpreter that ends the statement. An
  interpreter's name read as another program's argument (`grep python catalog.txt`) no longer counts as running
  anything
- The setup permission prompt read `install.py` options out of a shell comment, so
  `install.py --apply # ... --confirm <digest>` described a plan the shell never applies, and a `--confirm`
  after a `#` replaced the one the call itself names. Everything from a `#` that starts a word is a comment to
  both shells and is now read as one; a `;` hidden behind a `#` still makes the prompt name no plan at all

## 0.6.0 — 2026-12-11

### Added

- Native Windows support (x64), next to macOS, Linux and WSL2; the guide is
  [docs/user-guide/windows.md](docs/user-guide/windows.md). A platform layer, `core/platform/`, holds every
  operation that differs between POSIX and Windows: owner-only access lists instead of mode bits, handle-based
  path checks that refuse UNC paths, device namespaces, drive-relative paths, alternate data streams, reserved
  device names and 8.3 short names, locks, child processes in a Job object with an environment built from
  nothing, and programs resolved to absolute paths outside the repository (a `.cmd` or `.bat` launcher runs
  through `cmd.exe /d /s /c`, with only arguments that `cmd.exe` cannot reinterpret)
- The PowerShell tool is gated: each command is parsed by PowerShell's own parser, with the engine the tool runs
  (PowerShell 7 at its install location, else Windows PowerShell 5.1, never through PATH), and checked against
  a positive allowlist. Before approval only reading and listing, writes in the planning folders, git's read
  commands and the plugin's own scripts run; a command that cannot be parsed or holds a construct the analysis
  cannot see into is denied before approval and asks after it; an AWS Tools cmdlet that changes something asks
  before and after. Reviewer subagents' PowerShell calls are denied
- Bash under Git Bash keeps the Bash analysis with Windows paths (`C:\x`, `C:/x` and `/c/x` name one file), and
  a Windows interpreter it starts, or a command that switches MSYS argument conversion off, counts as a command
  the gate cannot see into
- Setup on Windows: `skills/setup/scripts/bootstrap.py`, with `--link-python3`, which makes `python3` name the
  installed Python by a hard link `python3.exe` beside `python.exe` (the python.org full installer provides
  no `python3`, and every hook starts it). The doctor reports the Windows host (PowerShell engines, Git Bash,
  the `python3` link and whether it went stale after an upgrade, the long-path setting); install recipes for
  Windows, winget used only where it is on PATH, with vendor downloads otherwise; the session-start notice
  names the fix when `python3` is missing, a Store placeholder or stale
- The external reviewer on Windows: the AWS CLI resolved by absolute path, the `api-key` mode without the bash
  wrapper (the request made by the review script itself, the key only in its header), and state under
  `%LOCALAPPDATA%`
- `core/scripts/tf-scratch.py`: the Terraform skills' repository-code procedure (the listings, the private
  scratch copy, the run's own CLI configuration, `init`, `validate`, `fmt`, TFLint) as one script, the same
  call from Bash and PowerShell, replacing the shell pipelines the skills used to compose
- `core/.gitattributes` and `skills/.gitattributes` ship: `text eol=lf` for the scripts that start with a `#!`
  line, setup's bootstrap scripts, the plan and specification templates, the CloudFormation Guard rules and the
  IaC scan's check map, so a git checkout with `core.autocrlf` keeps them LF. A copy made without git keeps the
  line ends it was given
- The opt-in hook timing log is written on native Windows too, in
  `%LOCALAPPDATA%\implement-from-spec\hook-timing\`, with the same record format and 64 MiB cap
- From PowerShell, an npm launcher (`cdk.ps1`, `npm.ps1`, `npx.ps1`) found on PATH whose text is exactly the one
  npm generates is judged as the program it starts, so the command rules read `cdk synth` and `cdk deploy` as
  from Bash; any other PowerShell script stays opaque. Not yet run on Windows

### Changed

- Hooks run in exec form (`"command": "python3"` with `args`), with no shell, on every platform. The
  session-start hook's time limit is 20 seconds (was 10)
- The setup skill starts `bootstrap.py` (`python3 -I`) instead of `bootstrap.sh`, with the same options and
  exit codes. It cannot catch, before Python runs, the macOS `python3` placeholder without the Command Line
  Tools that `bootstrap.sh` caught; the shell then shows its own message
- `external_review_command` accepts a JSON array of strings on every host; on native Windows that is the only
  form. A shell-style line still works on macOS and Linux
- An existing `~/.local/state/implement-from-spec` of your own that others can read but not write (older
  releases created it 0755) is narrowed to 0700 instead of being refused; one others can write is still
  refused
- The plan digest reads a CRLF pair as LF, so a checkout that converts line endings keeps the approval; a plan
  with CRLF line endings now has a different digest than before
- The dependency audit appends the build tool's standard error after its standard output; the two are no
  longer interleaved in the log
- On macOS and Linux a PowerShell tool call in a gated session asks after approval
- A failed append to the hook timing log is counted, on every host: one line (UTC time, error class, message)
  in `<log name>.failures.tsv` beside the log, capped at 1 MiB, whose line count is the number of appends lost.
  When the timing directory itself is refused, neither file is written
- A PATH entry in double quotes is read without its quotes by every program search of the plugin (the doctor's
  host report, the `pwsh.exe` comparison, git and the other tools the scripts start, the gate's model of
  PowerShell's search), through one reader. Before, the Terraform runner and the IaC scan dropped such an entry,
  and the dependency audit's build-tool PATH and the gate's PowerShell search joined it, quotes and all, to the
  working directory. A relative entry is skipped by the scripts; the gate's PowerShell search reads it against
  the current location, as PowerShell does
- The private run directories that hold a tool's output are removed with retries, and a later run removes
  those left behind for more than 24 hours (on Windows a process of the ended run can hold a file open for a
  moment)
- When a process a tool started is still running after the tool's teardown, the IaC scan, the dependency audit,
  `tf-scratch.py`, the external review, the doctor and setup report it as a `Warning:` line and, in their JSON, a
  `warnings` list, and the skills show it to you; the status and exit code are unchanged
- The dependency audit's inventory names the Gradle launch that ran: the wrapper distribution's own `gradle`, or
  on Windows `java` with the wrapper's main class, instead of `./gradlew`. The remedies still name the wrapper
  script you run
- implementing-terraform-from-spec starts on any Terraform request against a specification before it reads the
  repository, including a repository that pins CloudFormation or CDK; its conflict step names the conflict and
  the matching skill and asks. The description now routes CloudFormation and CDK requests to those skills
  instead of reading "Not for CloudFormation or CDK projects"

### Fixed

- When the gate could not record a prompt (its state unusable), the block it printed could follow plain
  context and then not block the prompt; it now blocks with exit status 2 and the reason on standard error
- On a Python without `os.waitid` (the Python 3.9 macOS ships), a process a scanner or build tool left behind
  after it exited normally was not killed. Its process group is now killed once the child has ended, with or
  without `os.waitid`
- A hook call that held the gate's or the reviewer isolation's state lock and did not end made every later hook
  call of the session wait until Claude Code's hook time limit. The wait is now 5 seconds; past it the gate denies
  the call, before and after approval alike, since what the session approved cannot be read without the lock, an
  approval reply is not recorded and a gated skill does not start, and the isolation hook denies a registered
  reviewer's call. The reason says the lock is held
- The `python3` link check of setup on Windows reads PATH through the plugin's shared PATH reader, so a doubled
  or unmatched quote around an entry no longer counts as the interpreter's directory
- When the gate's path module could not load, its fallback refused every plugin skill, ungated ones included; it
  now reads the skill's `gate_rules.json` entry, so an ungated skill starts, and a skill whose entry cannot be
  checked is still refused
- Inline code with `open('a')` counted as a writer, its file name read as a mode; a mode is now an argument after
  the first, so `open('a')` reads a file named `a`
- When the IaC scan's total time limit fell while a gate record was being written, the record and its sidecar
  could be left out of step, and every later read then refused the gate. The limit now waits until both are
  written, and the phase still ends at the limit
- The gate reads a path literal in inline code as the shell and then the code quote it. Before, any quote could
  pair with any other, so a piece of the code could be taken for a write target

### Known limitations

- No sandbox on native Windows: Claude Code runs commands unsandboxed there. Use WSL2 for containment
- The gate eval cases cannot run on native Windows: `claude plugin eval` refuses to start without a sandbox.
  The eval scaffolds are bash, so the PowerShell-only configuration cannot run staged eval cases
- The external review needs Git Bash on Windows, because reviewers' PowerShell calls are denied
- On Windows the Terraform skills do not run the targeted plan or `terraform test`; they are the operator's
  step
- Claude Code finds `pwsh.exe` through PATH, while the gate parses with the engine at its install location. The
  gate refuses to parse when its own PATH search finds a different `pwsh.exe`, but a lookup by Claude Code that
  differs from that search is not seen
- winget is absent on Windows Server; many Windows install recipes come from vendor documentation and are
  marked as not yet run end to end
- `install.py --uninstall` does not remove the `python3.exe` link
- A Microsoft Store, Scoop or other second `pwsh.exe` first on PATH makes every PowerShell command of a gated
  session unparseable (denied before approval, asking after it) until it is removed from PATH or
  `C:\Program Files\PowerShell\7\` comes before it; the guide gives the steps
- From PowerShell, an npm launcher whose text differs from npm's generated one, or one named by its path, asks
  after approval; this is the current behaviour and may change
- On native Windows the gate eval cases do not run (`claude plugin eval` refuses to start without Claude Code's
  Windows sandbox), 29 product tests have no Windows equivalent (the guide's "Test status" names them by kind),
  and the opt-in end-to-end passes and the installer's real downloads were not part of this release's Windows run
- A git subcommand that a git release newer than the plugin's list adds is opaque until the list includes it:
  denied before approval in a gated project, asking after it
- A git subcommand that writes files and that the plugin's writer lists miss is read as writing only inside
  `.git`, so from Bash before approval it is not caught
- After approval the gate lists only the revisions a git command names: the intermediate commits of a stopped
  rebase are not listed, and `git cherry-pick` and `git revert` of a commit that adds `.claude/` do not ask. A pull
  from a remote always asks after approval, and `HEAD~0` counts as another revision. A formatter or git work-tree
  command at the top of a repository whose `.claude/` holds settings or hooks asks at every run
- With the skills installed without the plugin's hooks registration (skill mode), `git -C` and a `cd` may still
  lead git into any repository a plan was written in, without a question. With the plugin, starting a gated skill
  through the Skill tool after a `cd` into another repository adds that repository to the ones git may be led
  into
- In skill mode a git work tree in which no plan was written is not enrolled, so before approval a formatter,
  archive extraction or inline code run in a directory above it is not denied
- Before any plan of the session is approved, a command that writes anywhere under a directory holding your
  Claude settings or hooks asks rather than being denied
- `uv sync` and `uv add` build the project, and a build backend runs the repository's code, which can write
  anywhere
- Inline code that spells every path it writes is judged by those paths; its working directory asks after
  approval only where settings or hooks are already there
- uv's options are tables the gate keeps from uv's command-line reference: a command with an option missing from
  them (one a newer uv release adds) is denied before approval and asks after it until the tables are updated.
  A program an interpreter reads from standard input is not read, as a script file is not; it counts as writing
  anywhere under its directory, and so does an interpreter started with no words at all (a bare `python3`), so
  such a command asks after approval at the top of a project although it may write nothing. From PowerShell, a
  program a PowerShell pipeline feeds to an interpreter with options but no program word
  (`Get-Content x.py | python -u`) is not seen.
  `uv run --script`, `--isolated` and `--with` count as syncing the project as a plain `uv run` does, and the
  inline-code write scan also matches write words inside string literals: both can deny or ask where nothing is
  written
- On Windows a reviewer's Bash word that starts with one letter and a colon not followed by a slash (`a:b` as a
  search pattern) is refused as a drive-relative path even when it names no path

### Security

- Setup's state is protected at its Windows location under `%LOCALAPPDATA%`, which the gate denies to tool
  calls as it does `~/.local/state` on POSIX
- A lock file that is a link or writable by others, and a review home that is not your own, are refused
- The IaC scan's scanner input is a read-only tree, and copies a tool must read but never start get no
  executable bit (on Windows a deny-execute entry)
- git is resolved to an absolute path outside the repository on Windows; sensitive file names are matched in
  their `/` spelling there
- Windows path spellings that name another file (an alternate data stream, a trailing dot or space, a reserved
  device name, an 8.3 short name, a bare drive letter) are refused for edits, Bash and PowerShell before the
  gate's guards see the path: an edit is denied, a shell write is denied before approval and asks after it
- Batch files (`.cmd`, `.bat`) run from PowerShell are never permitted before approval, and a batch file given
  an argument that `cmd.exe` would interpret is treated as opaque, from PowerShell and from Git Bash
- PowerShell's session functions (`cd..`, `cd\`, `cd~`, the drive functions `A:` to `Z:`, `mkdir`, `help` and
  the rest) are opaque, so a command that changes the location asks rather than having its later relative
  writes judged against the old location
- A native program called from PowerShell is found in PowerShell's own search order (PATH entries in order,
  `name.ps1`, then `PATHEXT`); a first match that is untrusted, a script, a file started through its
  association, or no match at all is opaque instead of being passed over or permitted
- Before approval no path with a `.git` component is written in the folders writable before approval, on every
  platform, and the PowerShell read allowlist no longer accepts `git -C`, `--git-dir` or `--work-tree`
- git commands that write a path the command names are counted as writes, from Bash and from a native git after
  approval in PowerShell: `git bugreport`, `diagnose`, `bundle create`, `merge-file`, `mailsplit`, `mailinfo`,
  `format-patch -o`, `clone`, `init`, `worktree`, `credential-store`, the marks of `fast-export` and
  `fast-import`, `read-tree --index-output`, `apply --build-fake-ancestor`, the pack, index and commit-graph
  commands given an output path, and `interpret-trailers --in-place`, with each relative path placed where git
  puts it. One table in `core/gate/ps_tables.json` lists the work-tree writers and these path writers for both
  shells. `git apply --unsafe-paths`, `git fast-import --allow-unsafe-features` and `--relative-marks`, and
  `git checkout-index --prefix` write paths their input names and are opaque: denied before approval in a gated
  project, asking after it
- With the plugin, `git -C`, `--git-dir`, `--work-tree` and a `cd` lead git without a question only into the
  working directory's repository and the repositories gated skills were started in; a repository a plan was
  written into no longer counts
- After approval, a command that can write anywhere under a directory asks when that directory holds the user's
  Claude settings or hooks or a project's `.claude/` settings or hooks: a formatter, an archive extraction, a git
  report, clone or worktree directory, `rm -r`. `tar`, `bsdtar`, `unzip`, `patch`, `git apply` and `git am` ask at
  or above such a directory even when nothing is there yet. git commands that write tracked files back also ask
  when the project's index tracks such a file that is not on disk; the gate reads the index file itself rather
  than run git, and an index it cannot read counts as tracking one
- Before a project's approval, a command that can write anywhere under a directory (a formatter, an archive
  extraction, `patch`, inline interpreter code) is denied when that directory holds the project, as a write into
  the project is; a project a gated skill was started in without a plan counts as not approved. Above approved
  projects only, the rules for guarded settings decide as before
- `uv add`, `remove`, `lock`, `sync` and `version` count as writing `pyproject.toml`, `uv.lock` and the
  environment (`.venv`, or `UV_PROJECT_ENVIRONMENT`) of each directory holding a `pyproject.toml` from the
  directory uv starts in (`--project`, `UV_PROJECT`, `--directory`, `UV_WORKING_DIR`, else the working directory)
  up, and the cache where `--cache-dir` or `UV_CACHE_DIR` places it, instead of anywhere under the project; `uv
  init` still counts as writing anywhere under its directory. uv's options before the subcommand that take a value
  are skipped, so `uv --project DIR sync` is read as `uv sync`. Before, a `uv sync` run from `ai-planning/` was
  permitted before approval although it writes the project's lock and environment
- Inline interpreter code (`python3 -c`, `node -e`, a here-document) counts as a writer unless its text shows it
  only reads: no write the gate knows, no code built at run time (`exec`, `eval`, `getattr`, `importlib`, a
  computed `require`, `ctypes`, `createWriteStream`), and every `open()` reads. Code that runs commands, writes a
  path it computes or is not in its words counts as creating the paths its input names, like an archive
  extraction: after approval it asks when its working directory is at or above a project's `.claude/` or your
  Claude configuration directory, settings there or not
- `uv run` counts as writing what `uv sync` writes, since it brings the project environment up to date before
  it runs its command: without `uv.lock` under `--frozen`, `--locked`, `UV_FROZEN` or `UV_LOCKED`, and nothing of
  the project's under `--no-sync`, `--no-project`, `UV_NO_SYNC` or `UV_NO_PROJECT`, or when no `pyproject.toml`
  is found; `--active` adds `VIRTUAL_ENV`. Before a plan's approval, `uv run pytest` in a project with a
  `pyproject.toml` is now denied and `uv run --no-sync pytest` is allowed; before, `uv run` wrote the project's
  lock and environment unseen. The command `uv run`, `uv tool run` or `uvx` runs is judged as its own command,
  past uv's options (`uv --project . run ...`, `uv run --extra dev ...`), in the directory `--directory` names;
  `uv run -m NAME` is `python -m NAME`
- `uv venv [PATH]` counts as writing `PATH`, or `.venv` (and `UV_PROJECT_ENVIRONMENT` when set), under its working
  directory; `uv v` and `uv virtualenv` are `uv venv`
- An option uv's tables do not know makes a uv command opaque (denied before approval in a gated project, asking
  after it): among uv's global options, those of `uv run`, `uv tool run` and `uvx` before the command they run,
  and every option of `uv venv`, `sync`, `lock`, `add`, `remove`, `init`, `version` and each `uv pip`
  subcommand, since such an option may take a value and which word is the command or the path written is then not
  known. `--no_workspace` counts as `--no-project`, and `--no-frozen` or `--no-locked` after
  `--frozen` or `--locked` switches it back
- `uv run -` and `uv run <URL>` run as `python -` and `python <URL>`: a script the command holds (a here-document
  or here-string) is read as inline code, and any other counts as creating the paths its input names, denied
  before approval in a project and asking after it at or above a project's `.claude/` or your Claude
  configuration directory
- On Windows a registered reviewer's drive-relative path or word (`C:x`, a bare `C:`, the `C:Projectsx` Git Bash
  makes of an unquoted `C:\Projects\x`) is refused for Read, Grep, Glob and every Bash word. Before, such a word
  was checked as a name inside the working directory and allowed, although Windows reads it from the drive's own
  current directory
- `deno`, `bun`, `php` (and `php8.x`), `nodejs`, `pypy` and `pypy3` are interpreters whose inline code the gate
  reads, each by its own options: `python -c`, `node` and `bun` `-e`, `-p`, `--eval` and `--print`, `ruby -e`,
  `perl -e` and `-E` (combined too: `-ne`), `php -r`, `-B`, `-R` and `-E`, `deno eval`. Before, `node -p` and
  `node --eval` were not read as inline code. The write scan knows PHP's file and process functions, Perl's
  built-ins without parentheses, `sysopen` and `qx`, Ruby's `FileUtils`, `File`, `Dir`, `IO`, `spawn` and `%x`, and
  Deno's and Bun's file system and process APIs. Only a python name takes `-m` as a module
- The gate parses a PowerShell command only when the `pwsh.exe` PATH finds is the engine at its install
  location (or, with Windows PowerShell alone, when PATH holds no `pwsh.exe`)
- From PowerShell, a `/x` path word reaches a native program unconverted, so the gate no longer resolves it
  through Git Bash's mount table; a PowerShell write the gate cannot resolve asks after approval
- PowerShell write paths other than `-LiteralPath`, redirections included, refuse wildcard characters
- The install ask covers more Windows install forms: `winget import` and `configure`, `scoop`,
  `Install-WindowsFeature`, the AppX, MSIX and Windows package and feature cmdlets, `dism` package and feature
  options, installer packages run directly, a download saved to a file and then run, commands split over
  continued lines, and a PowerShell call operator with a computed program name; also `wusa`, `.msu` and
  `.appinstaller` packages, and a program named by its path (`& C:\Tools\choco.exe install git`)
- From PowerShell, a script named by its path (`.\x.ps1`) and a program named by a path without an `.exe`,
  `.com`, `.cmd` or `.bat` suffix are opaque: such a script runs in the session, so a location it sets would
  hold for the later commands. Before, such a call was read as an ordinary program
- The dependency audit on Windows refuses a batch git (`git.cmd`, `git.bat`) first on PATH, with an error that
  names it, because `cmd.exe` would parse the repository path again
- git commands whose effect their words do not show are opaque, from Bash and from PowerShell and on every
  platform: denied in a gated project before approval, asking after it. That covers a global option other than
  `--no-pager` and `-P` (`-c`, `--config-env`, `--exec-path`, `-p`); `-C`, `--git-dir` and `--work-tree`, and a
  `cd`, `pushd` or `env -C` earlier in the same command, that lead git out of the working directory's repository
  and the project repositories the session works in; a subcommand git does not have built in (an alias, a
  `git-<name>` program on PATH); `git help`, `--help` and a lone `-h`; the subcommands, forms and options that
  start a program (`difftool`, `hook`, `maintenance`, `submodule foreach`, `bisect run`, `--ext-diff`,
  `--textconv`, `--upload-pack`, `grep -O`, `rebase -x` and others); `git config --edit` and a `git config`
  write with `--global`, `--system` or `--file`; and a `GIT_*`, pager or editor variable the command sets, on
  Windows in any letter case. git's configuration, the repository it reads and the programs it starts can come
  from any of these, so a command the gate permitted before approval could run a program
- An abbreviated git option counts as the option: git accepts any unambiguous prefix of a long option, so
  `git ls-remote --upload-p=<command> .` (which runs the command), `git config --glob`, `git config --ed`,
  `git cat-file --fil` and `git cat-file --textc` are opaque like `--upload-pack`, `--global`, `--edit`,
  `--filters` and `--textconv`. Real options that only share a prefix with one of these (`git grep --text`,
  `git rev-list --filter`) are unaffected
- In PowerShell, an assignment to `$env:GIT_*`, `$env:PAGER`, `$env:EDITOR`, `$env:VISUAL` or `$env:SSH_ASKPASS`,
  or an `env:` path given to a command that is not a read cmdlet, makes every later git of the same command
  opaque, with the variable named
- From Bash, `git -C <project>` (and `--git-dir`, `--work-tree`) into a project repository the session works in
  is not opaque, also from a working directory outside it, so a reviewer outside the repository it reviews is not
  asked at every step; this holds for every caller, and that repository's own configuration runs, as for
  `git status` inside it. Any other repository is opaque
- An interpreter that reads its program from standard input the command does not hold counts as creating the
  paths its input names, as `uv run -` does: `python3 - < x.py`, `cat x.js | node`, `python3 /dev/stdin`,
  `node -i`, `php -a`, `ruby -`, `perl -`, `bun run -`, `deno run -`, and an interpreter with no program word
  whose input is fed by a `<` or a pipe, or that has no words at all. Denied before approval in a project, asking
  after it at or above a project's `.claude/` or your Claude configuration directory. A here-document or
  here-string fed to it is still read as inline code, unless a `<` after it replaces it. Before, such a program
  was not counted at all
- uv's output writers count as writes: `uv export -o` and `uv pip compile -o` the file they name; `uv build` its
  `-o`/`--out-dir`, else `dist/` in the source directory (with `--package`, `--all` or `--all-packages` also in
  every project root above it); `uv format`, unless `--check` or `--diff`, anywhere under its directory and every
  project root above it; `uv pip install`, `sync` and `uninstall` the `--target` or `--prefix` directory, unless
  `--dry-run`, where an install counts as creating what the packages name. An option of `uv build` or
  `uv format` that uv's tables do not know makes the command opaque
- From PowerShell, a program typed with its launcher's or a `PATHEXT` suffix is that program for the command
  rules, so `cdk.ps1 deploy` asks after approval as `cdk deploy` does; before, it did not. A comma list, a
  parameter with an attached value (`-c:x`) or `--` passed to an npm launcher is opaque, since the launcher gets
  them as a script's arguments. git's read-only exception and the exception for `python3` running the plugin's
  own scripts apply only to that program's own binary (`git.exe`, `python3.exe`), never to a launcher or another
  file of that name found first on PATH
- Every loader of the plugin's own modules (the setup scripts, the review and audit scripts, the plan digest)
  compiles them from source and neither reads nor writes bytecode, so a `.pyc` planted beside them is never run
  and no `__pycache__` is written into the plugin's tree
- The dependency audit refuses, on Windows, a revision entry it would write out whose name holds a `\` or a `:`,
  or a component Windows reserves, rewrites or may read as a short name, since Windows would open it as another
  path, possibly outside the scratch directory; check the revision out and run `audit --repo` instead. On every
  platform, a `.mvn/maven.config` that is a link, unreadable or over 64 KiB stops the audit (partial coverage),
  since the options it passes cannot be checked; before, such a file was read as absent
- The install ask reads a `#` inside a word as text. Before, it hid the rest of the line, so in a command that
  ran two `install.py --apply` calls separated by `;` the question named the first plan while the shell also
  applied the second
- The install ask sees more PowerShell forms: a comment between `&` or `.` and its target, a target word that
  expands a variable after its first character, `Start-Process` and `Invoke-Item` given a computed path,
  `Invoke-Expression` given a variable or expression, and statements continued over lines. The question is bound
  to the `install.py` call it names
- The dependency audit refuses a repository input that has another name (a hard link), which can be a file outside
  the repository: a requirements or lock file, a `.tf` file, wrapper properties or `.mvn/maven.config`. On Windows
  it trust-checks the Java and the cached Gradle launcher a Gradle run uses
- The advisory-data import rules match the plugin's `dependency-audit.py` written with backslashes or a drive
  prefix, so a local advisory dataset imported from PowerShell or a quoted Bash word asks as it does from a
  forward-slash path
- Inline code that computes the paths it writes (`open(sys.argv[1], 'w')`) has every argument word after its code
  judged as a path it writes, so after approval such a write to guarded settings asks as the same path written as
  a literal does
- Before approval a write under the planning folders that names a git control entry (`HEAD`, `config`,
  `packed-refs`, `commondir`, or a component `objects/`, `refs/`, `hooks/`, `info/`, `worktrees/`) is denied; after
  approval a write that completes or adds to a bare repository's layout there is denied. A directory holding
  `HEAD`, `objects/` and `refs/` is a repository boundary for `git -C`
- Before approval `git init` and `git clone` into a planning folder are denied, and an archive extraction or tree
  copy into one is denied when its members hold a `.git` or a git control entry or cannot be listed; after approval
  `git init --bare` and `git clone --bare` or `--mirror` there ask. Inline code that names the gate's folder or
  scripts is opaque
- Repeated `git -C` options are composed as git composes them, `env`'s options are read by one parser (`-u`,
  clusters and `-S` no longer hide `-C`), and an `env -S` string the gate cannot split is opaque. `git config -f`
  in a cluster, every `--output` and archive `-o` of git, and `pip install --target`, `--prefix` and `--root` are
  read as the writes they are
- `py`, `pyw` and `pythonw` are Python to the gate, its version selector skipped. `uv export` writes `uv.lock`
  unless frozen or locked; `uv cache clean` and `prune`, `uv python install`, `upgrade`, `uninstall` and `pin`
  count as their writes; a uv subcommand without an option table is opaque. `python -i` and a program read from
  `/dev/stdin` or `/dev/fd/N` count as creating what their input names. A string literal with an escape or a
  prefix counts as a computed path
- After approval, in a project with a `.claude/` entry, `git checkout`, `switch`, `merge`, `rebase`, `reset` and
  `pull` of another revision, and `git restore --source`, ask. In a project without one, the revision is listed
  with a read-only `git ls-tree`, and the command asks when it brings a `.claude` entry or when the listing cannot
  tell (an unknown name, a failed listing, a pull from a remote)
- From PowerShell, AWS Tools cmdlets bind their arguments from a parameter table per cmdlet, and a credential,
  profile or endpoint parameter (`-ProfileName`, `-Credential`, `-EndpointUrl`, `-AccessKey` and the others) makes
  the command opaque, since a profile can run an external program
- Guarded paths are judged on the name as given, and a `.claude/` folder that is itself a link is seen through.
  An approval in one repository never turns another repository's denial into a question. An MCP tool call asks
  while the working directory's or an enrolled project's plan is not approved. On Windows a path that resolves to
  a UNC or device path is refused
- Setup resolves the tools it starts on the PATH the child gets, checks an absolute tool path before running it,
  and extracts an archive with every file created exclusively
- The external review never prints an API key or another credential in an error message, and reads the
  manifest's paths in git's `/` form on every host

## 0.5.0 — 2026-11-30

### Added

- Shared AWS IaC security catalogue (decided 2026-11-27, `docs/design-notes.md`, "IaC security review"):
  `skills/iac-security-reviewer/references/security-dimensions.md`, the rules of the security reviewer of
  every Terraform, CloudFormation and CDK review and fix round, whichever skill dispatches it
  (`reviewing-terraform-security` for the change's Terraform files, `iac-security-reviewer` for its
  templates and CDK apps). It covers Terraform with `hashicorp/aws` 6.x, CloudFormation templates (SAM
  included) and CDK v2 apps in Python and Java with the templates they synthesise, its facts read on
  2026-11-27: 95 rules `IAC-SEC-nn` in 12 groups, IAM identity policies and roles; trust, resource
  policies and confused deputy (OIDC, SAML and Cognito trust, IRSA, EKS Pod Identity and access entries
  included); S3 and object stores; encryption and keys; network exposure; compute and instance metadata;
  entry points and the edge; data stores and recovery; secrets and state; logging, detection and
  guardrails; supply chain and deployment; and scanner suppressions. Each rule says what to look for in
  each of the three syntaxes, why it matters with its source, the safe form, its severity, when it applies
  and what is not a finding. A rule's control type decides how far it reaches: a hazard is graded from its
  effective exposure; a required control is Major when the specification, the repository's rules, a
  stated compliance regime or a demonstrated exposure requires it; optional hardening (AWS WAF, IAM
  database authentication, a customer managed key, an IMDS hop limit of 1, egress restriction, an upper
  bound on a root provider constraint with a committed lock file) is at most a Nit marked `unsure`. The
  reviewer reads the groups whose trigger the change meets (three always apply) and gives every group's
  outcome on its `Groups:` line. A scanner suppression (`checkov:skip`, CloudFormation `Metadata`, a cdk-nag
  acknowledgement, a cfn-lint ignore, Guard `SuppressedRules`) is judged as if it were absent: the hazard
  under its own rule and the suppression under IAC-SEC-92, whatever reason it gives
- Checkov gate, `core/scripts/iac-scan.py scan` (gates `checkov` and `checkov-coverage`, `checkov` a
  required gate of every Terraform, CloudFormation and CDK review): in every such review and fix round,
  the implementing skills' review step included (they never run Checkov themselves and report the
  review's result), Checkov scans
  the Terraform root modules the change touches (each root whole, with the local modules it calls inside
  the repository; the script maps each changed directory to the roots that reach it, so a changed child
  module is scanned inside its callers, and the review names roots with `--root` only on your word), the
  CloudFormation templates the change adds or modifies, or the CDK cloud assembly the synth gate already
  produced (nested assemblies and nested stacks included; nothing is synthesised for the scan), one scan
  naming every stack a change holds (`--stack terraform,cloudformation`, `cloudformation,cdk`, up to all
  three) so that one gate record covers the whole change, and runs its
  `secrets` framework over the same files, so a hard-coded password or key fails the gate under IAC-SEC-60
  without the value reaching any report. Checkov runs offline and hardened: on a private, read-only copy
  of the files (no `.checkov.yaml`, no `.terraform/`, no link that leaves the repository, no special file),
  with an environment built from nothing, its update check off, module downloads off, no platform call, a
  time limit, and a launcher that is never one inside the repository; no Terraform command and no project
  code runs. The map `core/scripts/iac_scan_map.json` names each check's catalogue rule and disposition:
  `gate` (a new failure fails the gate), `conditional` (judged against the rule's Applies when, never
  failing the gate alone, such as a customer managed key check) or `informational` (not a finding under
  the catalogue; listed, never failing), optionally per framework: the S3 public access block checks
  `CKV_AWS_53` to `CKV_AWS_56` are `gate` for Terraform's `aws_s3_bucket_public_access_block` and
  `conditional` on CloudFormation and CDK templates, where they also fire on a bucket that declares no
  public access block, which new buckets apply by default (an explicit flag that is not true is the Guard
  baseline's finding). Coverage and findings are separate results: the gate passes only with complete
  coverage and no new failure of a `gate` check; it fails on such a failure whatever the coverage; it is
  incomplete when coverage is partial (a parse error, nothing scanned where files were expected, an
  excluded file, a local module outside the repository). A check the map does not hold is listed as
  "severity unclassified, triage required": the review's triage dispositions it, and it neither fails the
  gate nor keeps it from passing. Findings are compared with the base revision (new, unchanged, fixed;
  without a usable base, "attribution unknown", which counts as new) and graded under the mapped
  catalogue rule, never by Checkov's severity; an unchanged failing check on a resource the change
  modifies is listed apart and reassessed in the review. A base occurrence the candidate no longer shows
  is "fixed" only with complete coverage of the candidate, otherwise "resolution unknown". You accept an
  entry by the occurrence id the report prints (`CKV_AWS_20@<12 hex digits>`); every entry of a check in
  one root by `<root id>:<check id>` (the root id the report's `Root` line prints, `<stack>:<root>`, such
  as `terraform:envs/prod:CKV_AWS_20`; the root's path alone only while no root of another stack in the
  scan has that path), and in every root by `*:<check id>`, only when you accept every entry in those
  words (a bare check id applies only while the check's new entries lie in one root); a secret Checkov
  found only by its occurrence id. A scan or baseline run that leaves out a stack an earlier run of that
  gate on the same snapshot covered is refused (exit 64), so a narrower run never replaces a red result.
  Suppressions the change adds, changes or removes are listed with
  whether a reason is given, never the reason's text. The report carries check and rule ids, paths, line
  ranges and resource addresses, never code, evaluated values or Checkov's raw output
- Checkov in setup: `core/deps/dependencies.json` lists Checkov `>=3.3.19,<3.5` as optional and recommended
  for the terraform, cloudformation and cdk stacks, installed as a uv tool (`uv tool install --python
  ">=3.10,<3.14" "checkov>=3.3.19,<3.5"`) or with pipx; Checkov itself needs Python 3.10 to 3.13, which
  uv downloads as a managed CPython when the system has none. `/implement-from-spec:setup` says what it
  buys. cfn-guard is now listed for the cdk stack too, as optional, for the Guard security baseline on
  the synthesised templates
- An exclusive maximum version for a dependency (`maximum_exclusive` in `core/deps/dependencies.json`):
  the doctor reports a release at or above it as `unsupported`, a gap that setup reports with the range
  to install and never replaces. Checkov 3.5 and later is reported this way
- Guard security baseline, `skills/implementing-cloudformation-from-spec/rules/security-baseline.guard` (its
  `cfn-guard test` cases beside it): six mechanical checks of catalogue hazards, a declared S3 public access
  block with a flag that is not true (IAC-SEC-20), security group ingress from any IPv4 or IPv6 address to an
  administration or database port, inline or standalone, protocol `-1` and enclosing port ranges included
  (IAC-SEC-40), RDS storage not encrypted (IAC-SEC-27), a launch template that does not require IMDSv2
  (IAC-SEC-47), a stateful resource without a retaining `DeletionPolicy` and `UpdateReplacePolicy`
  (IAC-SEC-34; `Snapshot` retains only on the types CloudFormation can snapshot, so on a DynamoDB table, for
  example, it is a finding), and a literal value in a secret property (`MasterUserPassword` of RDS, Aurora,
  DocumentDB and Redshift, an ElastiCache `AuthToken`, a Managed Microsoft AD `Password`, an IAM user's
  `LoginProfile` password; a secure dynamic reference or a `Ref` passes, and so does the shape CDK
  synthesises for a reference to a secret it manages: a `Fn::Join` with the delimiter `""` and exactly three
  parts, `{{resolve:secretsmanager:`, a `Ref` to an `AWS::SecretsManager::Secret` of the template and a
  brace-free string ending in `}}`) (IAC-SEC-60). A launch template whose
  `HttpEndpoint` is an intrinsic while `HttpTokens` is not `required`, a DB instance whose
  `DBClusterIdentifier` is conditional, `UpdateReplacePolicy: Snapshot` on a DocumentDB cluster (which the
  CloudFormation attribute pages list differently), and a secret built by `Fn::Sub`, a plaintext `ssm`
  reference, or any other `Fn::Join` (a middle part that is not a `Ref` to an `AWS::SecretsManager::Secret`,
  such as a parameter's or a custom resource's `Ref`) are unknowns. It runs
  on every template a CloudFormation change adds or modifies (plus each template `--template` adds, never in
  their place) and on every template of a CDK cloud assembly (nested assemblies and nested stacks included;
  a CDK change that also holds standalone templates runs both, `--stack cloudformation,cdk`), in the
  implementing skills (CloudFormation once on the verified tree, CDK after
  each wave's synth, each on a snapshot) and in reviews, through `core/scripts/iac-scan.py guard` (cfn-guard
  `>=3.1.0,<4`, run once per template on a private copy with an environment built from nothing; only its
  structured JSON is read, since its text reporter aborts on some failing clauses). The CloudFormation and CDK
  reviews register it as a required gate (`guard-security-baseline`, with `guard-security-baseline-coverage`;
  preparation prints `Guard security baseline: pending`), and the script records both itself: fail on an
  introduced finding you have not accepted (a red gate), incomplete on an unknown or a template Guard could
  not evaluate, not run without cfn-guard or a template. Results are compared with the base (for CDK, the base
  assembly; without one, attribution is unknown and counts as introduced), and the review reassesses a
  pre-existing entry on a resource the change modifies, as it does Checkov's. A value given by an intrinsic
  function, and a template with a `Transform`, is an unknown that leaves coverage incomplete, never a pass. No
  repository file waives a rule; you accept one for a logical ID in a template in the conversation, by a
  value the report prints after `to accept:` (the occurrence id `IAC-SEC-nn@<hash>`, or
  `IAC-SEC-nn:<template>:<LogicalId>`), so the acceptance holds for that template only; the short
  `IAC-SEC-nn:<LogicalId>` applies only while one template has that logical ID
- `IFS_IAC_SCAN_CHECKOV=off` and `IFS_IAC_SCAN_CFN_GUARD=off`: switches for tests and evaluations that make
  `iac-scan.py` find no Checkov or no cfn-guard, so the not-run path can be shown on a machine that has
  the tool, set in the session's environment or on the scan command alone (the evaluation of the not-run
  path asks the review for it in its prompt, since an evaluation case cannot set the session's
  environment). They only turn a tool off: the gate reports `not run (<tool> disabled by <variable>=off:
  ...)` and security verification is incomplete
- Terraform declaration audit, `core/scripts/dependency_audit_terraform.py`, the ecosystem `terraform` of
  `dependency-audit.py`: every Terraform review audits the provider and module declarations and the
  `.terraform.lock.hcl` files from the committed files alone, with a structural parser (nothing evaluated,
  no Terraform command, no network), the test files Terraform runs for a configuration (`.tftest.hcl`,
  `.tftest.json`) included. A root module is a directory with a provider configuration, a backend or a
  cloud block, or a lock file, and also one that requires providers or declares resources while no module
  call names it. Rules IAC-DEP-01 to IAC-DEP-10: a root module without a lock file (Major; Minor for a root
  inferred because nothing calls it), a provider missing from the lock file or locked with no `h1:` or
  `zh:` checksum, a locked version outside the declared constraints (each Major); a
  registry module without an exact version, a git source with `depth` in its query or without exactly one
  decoded `ref` that is a full commit hash, or a Mercurial source without exactly one decoded `rev` that is
  a full 40-hex changeset id, a
  module archive fetched by URL or from S3 or GCS (Blocker over plain http), a local module source that
  leaves the repository (each Major); a provider without an explicit source address (Minor), each an
  IAC-SEC-81 finding; static credentials in an `aws` or `awscc` provider block (IAC-DEP-09, an
  IAC-SEC-80 finding): a literal `secret_key` or `token` is a Blocker, a literal `access_key` alone Minor,
  and the entry names the argument and line, never the value; and a committed `.terraform/modules`,
  `.terraform/providers`, `.terraform/plugins` or `terraform.d/plugins` directory, which Terraform reads in
  place of the pinned release (IAC-DEP-10, Blocker, an IAC-SEC-81 finding). Same gates, status line, reports and
  acceptance as the Java and Python audits; each entry is a finding at its catalogue rule's severity, which
  can sit below the audit's class (a tag ref on a module the organisation owns is Minor under IAC-SEC-81),
  while a failed audit stays red until the declaration is fixed or you accept the entry. A declaration
  outside the parser's subset (an interpolated source, a function call, a heredoc) makes the result
  partial, never clean, as do `root module not established` (a directory that is a root only if nothing
  calls it, while a module call that could name it was not read), `test file not read` (a test file
  with no configuration to run it), `query file not read` (a `.tfquery.hcl` or `.tfquery.json` file in a
  directory with no configuration file) and `too many entries` (more than the audit's entry limit). The
  Terraform review registers the audit with `--ecosystem
  terraform`, so a run that audits another ecosystem records `not run (registered ecosystem not audited:
  ...)`, never a pass.
  `implementing-terraform-from-spec` checks every provider and module the plan names before approval
  (`dependency-audit.py check 'terraform:module:<source>@<version>' 'terraform:provider:<address>@<constraint>'`,
  rules IAC-DEP-04 to IAC-DEP-08, which need no repository)
- CDK dependency audit: every CDK review now audits the app's own Python or Java dependencies with
  `dependency-audit.py`, as the Python and Java reviews do (a Java app's build tool resolves its
  dependencies at review time, offline requested, as in the Java review); each entry is a CDK finding
  (`PY-DEP-01` or `JAVA-DEP-01`). The review names the ecosystem from the app's language (`--ecosystem
  pypi`, or `maven` for a Java app unless Python Lambda assets sit beside it, when both are audited),
  because the audit's own selection would take a repository's Terraform files and pass with the app
  unaudited.
  `implementing-cdk-from-spec` checks every new or changed dependency the plan names against the advisory
  data before approval, and its command rule `cdk-advisory-data-import` asks before an advisory data import
- `skills/iac-security-reviewer/references/id-migration.json`: every former security id (`TF-SEC`,
  `CFN-SEC`, `CFN-IAM`, `CDK-SEC`, `CDK-IAM` and the security-relevant `TF-PRV`, `TF-MOD`, `TF-IDM`,
  `TF-DRF`, `CFN-REU`, `CFN-CR`, `CDK-SYN` and others, 72 in all) mapped to the catalogue rules that
  replaced it, or marked as staying in its review file or retired, so earlier findings and graders
  still resolve

### Changed

- `reviewing-terraform-changes`, `reviewing-cloudformation-changes` and `reviewing-cdk-changes`: their
  security reviewer works from the shared catalogue and cites an `IAC-SEC-nn` rule per finding, with a
  `Groups:` line; the security sections of the three `references/review-dimensions.md` files are pointers
  to it, and the CloudFormation and CDK code reviewer applies its retention and deletion rules (IAC-SEC-34
  to IAC-SEC-38) in its Data safety group. The precedence rule is stated once: the project's rules,
  specification and plan choose among safe forms and settle conventions, but a hazard stays a finding
  whatever a repository file says; only you, in the conversation, can defer a security Blocker or Major.
  The `Read-only checks:` line gains the Checkov gate, the Guard baseline (CloudFormation, CDK) and the
  dependency audit's status line (Terraform, CDK). tflint stays advisory
- IaC hand-off gates: a review whose change hands Terraform, CloudFormation or CDK files to an IaC security
  reviewer (a Python or Java review with a SAM template or a Terraform module beside the code, a Terraform
  review with templates, a CloudFormation review with Terraform files) registers and runs that stack's
  gates as required gates of its own: the Checkov gate for any of the three, the Guard baseline for
  templates and CDK code, through the same commands as the IaC reviews, one scan naming every stack. A
  hand-off gate that does not run leaves verification incomplete, so such a review no longer reads
  complete on the reviewer's reading alone. A review that synthesises nothing records `not run (no
  synthesised assembly: ...)` for CDK code
- A missing or unusable Checkov (not installed, outside `>=3.3.19,<3.5`) makes the gate `not run` with the
  install remedy, so security verification is incomplete; it never blocks a review by itself. The same
  holds for a CDK review without cfn-guard, whose Guard baseline did not run
- A CDK app in a language that is neither Python nor Java (a TypeScript app, for example) now ends its
  review with security verification incomplete: the review passes `--ecosystem pypi` for its Python Lambda
  assets, and with none the dependency audit reads `not run (no Python dependency file: ...)`; the report
  says that the app's own (Node) dependencies were not audited
- Severity changes, each recorded in the catalogue:
  - A secret value unwrapped into a Lambda or container environment variable (formerly CDK-SEC-02, now
    IAC-SEC-63) is Major by default, as CFN-SEC-03 already was; Blocker in tags, names or descriptions, or
    when the change shows a reader beyond the consumer
  - KMS key rotation (IAC-SEC-30) is Major only where the specification, the repository's rules or a
    compliance regime requires it; otherwise a Nit marked `unsure`, where TF-SEC-09 and the CDK encryption
    check made it Major
  - A root provider constraint without an upper bound (TF-PRV-03) is at most a question, a Nit marked
    `unsure`, when the root's lock file is committed, since the lock file selects the version; Major only
    when no lock file is committed for that root
  - An access key id without its secret access key is a Nit marked `unsure`, not a hard-coded secret: AWS
    authenticates only with both (IAC-SEC-60, IAC-SEC-80). The Terraform declaration audit, whose lowest
    class is Minor, reports a literal `access_key` in a provider block as a Minor IAC-DEP-09 entry
  - Secret rotation that consumers miss (IAC-SEC-67) and the account detection services, VPC flow logs,
    access logging, control-plane audit logs and log retention (IAC-SEC-73 to IAC-SEC-77) are Major where
    required and a Nit marked `unsure` otherwise
  - Versioning and Object Lock on audit, log and backup buckets (IAC-SEC-26) is Major where a retention,
    WORM or tamper-resistance requirement exists, and a Nit marked `unsure` otherwise
  - A cross-account Lambda consumer of an SQS queue on the AWS managed key is not a security finding: it
    fails to invoke rather than exposes data, and the code review judges it (IAC-SEC-29)
  - EFS encryption at rest (IAC-SEC-27) follows the service change of 2026-09-04, from which Amazon EFS
    encrypts every new file system: a new file system with `encrypted = false`, or with it unset for
    personal, financial or secret data, is Major marked `unsure` until the Region is confirmed to have the
    change; unset otherwise is not a finding; a file system created earlier keeps the setting it was
    created with
- `implementing-terraform-from-spec/references/terraform-practices.md`: secrets in Terraform follow the
  catalogue (IAC-SEC-64): a service-managed secret first, then a write-only argument fed by an ephemeral
  resource, then `sensitive` with protected state; a secret read through a data source is persisted in
  state, so the 0.4.0 advice to read it from Secrets Manager or SSM at run time no longer stands alone
- `dependency-audit.py`: `--ecosystem terraform` on `audit`, `terraform:module:` and `terraform:provider:`
  coordinates on `check`; without `--ecosystem`, Terraform files select Terraform only when the project
  holds no Maven, Gradle or Python dependency file, so Java and Python reviews of a mixed repository are
  unchanged. The not-run line of a directory with no build file of any kind names Terraform files too.
  `register --snapshot` and `audit --snapshot` now take a comma list of ecosystems in `--ecosystem`: the
  Java, Python and CDK reviews now register `--ecosystem maven,pypi` (output unchanged for a repository
  with no infrastructure; Terraform is never selected for them). The audit still selects its
  ecosystems from the files, and one that covers none of the listed ones (an app beside Terraform files,
  audited as Terraform alone) records `not run (registered ecosystem not audited: ...)`, never a pass of an
  audit that did not cover the app. The CDK review also registers `--for-stack cdk`: a PyPI side whose
  project declares no Python dependency does not meet the `maven,pypi` list either, since a CDK app always
  depends on `aws-cdk-lib` somewhere the audit does not read (`package.json` for a TypeScript app), so a
  TypeScript app, or a Python app whose audit finds nothing to match, also records `not run (registered
  ecosystem not audited: the gate was registered for a CDK app's Maven or PyPI dependencies, and the
  project declares no Python dependency in a file the audit reads, so the app's dependencies are not
  audited: ...)`, never the pass "no third-party Python dependency declared" would otherwise give

### Known limitations

- No advisory data for Terraform providers or modules in this release: the Terraform audit checks how
  they are declared, pinned and locked, never whether a version has a known vulnerability. Its status
  line says "provider advisory coverage not available in this release; module vulnerability coverage not
  available", which is never "no advisory"
- Guard resolves no intrinsic function and no transform: a value given by `Ref`, `Fn::If` or a parameter,
  and every resource of a template with a `Transform` (SAM, `AWS::LanguageExtensions`, a macro), is an
  unknown that leaves the baseline's coverage incomplete. A review makes no AWS call to fetch the processed
  template; supply it yourself to complete the coverage. A YAML integer CloudFormation reads differently
  from Guard (a leading-zero octal such as `026`, `0x`, `0b`, an `_` separator, a sexagesimal `55:06`) and
  a resource Guard cannot evaluate are coverage items in the same way, never a pass
- Checkov does not scan a Terraform local module whose source lies outside the repository (or is
  absolute): that root is not scanned and coverage is partial. Remote modules are never downloaded and
  are listed as not scanned
- A CloudFormation template written inline in a Terraform `aws_cloudformation_stack`'s `template_body`
  heredoc, or a file named `*.tf.json` that is really a CloudFormation template, is Terraform's own file:
  it gets only the Terraform review's Checkov scan, never the CloudFormation review's gate or the Guard
  baseline, and Checkov's Terraform framework does not evaluate the string as a CloudFormation template.
  The Terraform security reviewer judges it by hand
- Checkov 3.5 and later is refused until the plugin's real-tool tests pass on it; install a release of
  `>=3.3.19,<3.5`
- Checkov's secret detectors match known secret formats only: in the plugin's tests, offline Checkov
  3.3.19 flagged neither made-up keys in a Terraform provider block nor a literal `MasterUserPassword` in
  a CloudFormation template. IAC-DEP-09 and the Guard baseline's `SECRET_PROPERTY_LITERAL` check those
  cases mechanically; every other literal secret rests on the security reviewer (IAC-SEC-60)
- The Checkov gate does not scan a Terraform plan: `terraform show -json` can start provider binaries, and
  its output holds secrets in plain text
- Terraform declarations a Python, Java, CloudFormation or CDK review hands off are not run through the
  Terraform declaration audit (IAC-DEP-01 to IAC-DEP-10): the hand-off security reviewer still applies
  IAC-SEC-80 and IAC-SEC-81 to them, and a Terraform review of those files runs the audit
- On macOS the scanner child's memory is not capped (the platform refuses to lower `RLIMIT_DATA`), so only
  the time and output limits bound a Checkov or Guard run there
- On a Python without `os.waitid` (the Python 3.9 macOS ships), a process a scanner leaves behind after it
  exits normally is not killed, because its process group id is no longer reserved once the scanner is
  reaped

### Security

- A file under review whose name looks like a command-line option (for example `--external-review=command`)
  is passed to the external-review step as `./<name>`, so it is read as a file and can no longer switch
  the external review on or choose its command; the reviewing skills' fix-round `--files` instructions
  follow the same rule. Earlier releases are affected
- Checkov is treated as a tool that reads hostile input: configuration files and external checks the
  repository could plant are never loaded, the scanner reaches no network, its environment and home
  directory are private and empty, the scan tree holds only the change's regular files, and every
  repository value in a report is quoted and escaped as data. cfn-guard gets the same treatment in the
  Guard baseline: a launcher outside the repository that no one else can write, an environment built from
  nothing, a private copy of each template, and its standard error (which can quote the template) kept
  out of every report
- The scanner off switches can only remove a tool, never name another one, so a repository that sets one
  (for example through its `.claude/settings.json`) can make a review's verification incomplete but never
  make it pass
- Threat model: TM-83 to TM-92 (scanner configuration and external checks, network paths, environment
  inheritance, scan-tree containment, scanner output carrying repository text, suppressions as
  repository-authored waivers, the Guard baseline and the Checkov gate reading clean when they are not,
  Terraform declaration files as hostile input, the CDK review's Java build) and data flows 29 to 32
- The Terraform review runs no Terraform or TFLint command in the repository but `fmt -check`, and no
  `plan`, `test` or `init` there whatever the user answers: a committed `.terraform/`, `terraform.d/plugins`
  or `.tflint.d/plugins`, a `dev_overrides` configuration the project's shell points at, or a symlink made
  Terraform or TFLint start the repository's code on the reviewer's machine. Validate and TFLint now run
  in a scratch copy built only from the regular files git tracks (never rsync or `git archive`, whose
  `export-ignore` could drop a broken file), without those directories in any letter case, state or real
  tfvars, with any symlink making the check not run, under `env -i` with a private `HOME` and the review's
  own CLI configuration. Providers come only from a mirror written as an absolute path outside the
  repository or, after a yes to a question listing every provider and host `terraform providers` prints,
  the origin registries; modules only after a yes naming their sources; otherwise the check is not run.
  TFLint copies only repository plugin blocks whose label, source and version match strict patterns,
  never `deep_check`, credentials or `signing_key`, and installs downloads into the review's own plugin
  directory. Each committed working directory or mirror is an IAC-SEC-81 finding (IAC-DEP-10), a committed
  TFLint plugin a Minor one. The implementing skill applies the same rules, judges only tracked
  directories, and downloads providers only after the user's yes (threat model TM-93)

## 0.4.0 — 2026-11-25

### Added

- Python security reviewer (decided 2026-11-25, `docs/design-notes.md`, "Python security review"): a
  dedicated Claude reviewer on every Python review and every fix round, the `code-reviewer` skill on Opus
  (`security` in the dispatch manifest), which owns the Safety/security dimension for every file of the
  change, Python sources, configuration and dependency, lock and installer files alike, including the
  security consequence of a defect a lens reviewer's check describes. It works from a new catalogue,
  `skills/reviewing-python-changes/references/security-dimensions.md` (CPython 3.11 to 3.15; AWS Lambda,
  Strands agents on AgentCore, Django, Flask, FastAPI; facts read 2026-11-25): 103 rules in 14 groups,
  injection, deserialisation and data binding, XML, cryptography and TLS, authentication and tokens,
  authorisation, the web surface, files and denial of service, input and outbound requests, platform
  mechanisms, AI agents and model output, the AWS SDK and Lambda, the code patterns behind named CVEs in
  the interpreter and widely used libraries, and the `PY-DEP` rules for dependencies, indexes, lock files
  and installers. It reads the groups whose trigger the change meets (four always apply), gives every
  group's outcome on its `Groups:` line, and looks nothing up: a finding that depends on a version, a
  default or a date is marked "verify against the docs" and checked by the main conversation
- Dependency audit for Python reviews, in `core/scripts/dependency-audit.py`: the project's lock and pin
  files (`uv.lock`, `poetry.lock`, `pdm.lock`, `pylock.toml` and `pylock.<name>.toml`, `Pipfile.lock`, and
  requirements files pinned with `==` or `===`, with the files they name with `-r` and `-c`) are read as
  data, never resolved: no installer, resolver or build backend runs and nothing from the project is
  imported, since building a source distribution runs the repository's code. Every package version, in
  every group and extra, whatever its environment marker, is matched with PEP 440 ordering against a local
  copy of the public OSV PyPI export (PyPI Advisory Database and GitHub Advisory Database records, CC-BY
  4.0; OpenSSF Malicious Packages, Apache 2.0), downloaded at most once a day into
  `~/.local/state/implement-from-spec/advisories/pypi/`, and compared with the base revision's files,
  module by module. The same gates, status lines, report blocks, acceptance and setting as the Java audit;
  `skills/reviewing-python-changes/references/dispatch.json` lists the gate under `required_gates`, so the
  preparation registers it as pending. Declarations without a lock or pin file, an unpinned requirement
  and a package from a VCS, a URL or a local path make the result partial, each with its remedy; Python
  sources with no Python lock, pin or declaration file anywhere in the repository pass with nothing to
  match, `coverage complete (no third-party Python dependency declared)`, undeclared imports and
  runtime-provided packages being the security reviewer's (PY-DEP-10, PY-DEP-11).
  `PYSEC` records, which carry no severity word, take the word of the GitHub advisory they are an alias
  of, else the rating of their CVSS 3.x base score; aliased advisories of one occurrence are one entry; a
  local version is matched as its public version too and marked unsure. A project with both Java build
  files and Python dependency files is audited for both, each with its own data
- `dependency-audit.py`: `audit --ecosystem maven|pypi` audits one ecosystem alone; `refresh --ecosystem
  pypi [--from <zip or directory>]` fills the PyPI cache (plain `refresh` stays Maven's); `check` takes
  `pypi:<name>==<version>` beside `GROUP:ARTIFACT:VERSION`
- `implementing-python-from-spec`: a dependency check at plan time (`dependency-audit.py check
  pypi:<name>==<version> ...`): every new dependency the plan names is matched before approval, and a
  match becomes an open question or an approval line with the reported fix, never changed silently, as
  for Java; security defaults in `references/python-practices.md` for the implementing subagents, the
  generation-time form of the catalogue's rules
- `implementing-python-from-spec/gate_rules.json`: the rule `python-advisory-data-import` asks before
  `dependency-audit.py refresh --from`, for either ecosystem

### Changed

- `reviewing-python-changes`: the Claude stage is four lens reviewers (specification fidelity, failure
  handling, types and design, tests) and the security reviewer; the lens "security and AWS runtime" is
  gone, and its AWS runtime and logging groups (7 and 9) and PY-ARC-03 belong to the failure-handling
  lens. Group 8 of `references/review-dimensions.md` is a pointer to the new catalogue, whose rules
  `PY-SEC-01` to `PY-SEC-11` keep their numbers. The review runs the dependency audit after the quality
  gate, its `Quality gate:` line ends with the audit's status line, and `dependency audit` is a finding
  source (rule `PY-DEP-01`, `references/dependency-audit.md`). Asking to "skip security" leaves
  verification incomplete; the audit still runs
- `dependency-audit.py`: the ecosystem-neutral half (the advisory store, matching, classes, attribution
  and reports) moved to `core/scripts/dependency_audit_osv.py`, and the PyPI inventory and PEP 440 are
  `core/scripts/dependency_audit_pypi.py`, both loaded by path. Java reports are unchanged, except that
  the not-run line of a directory with no build file of any kind, and the usage line of `check`, now name
  the Python files too
- A Java project that also holds Python lock, pin or dependency declaration files is now audited for both
  ecosystems; a `pyproject.toml` that configures tools only does not count, on python3 3.9 and 3.10 too,
  where its table headers decide
- `reviewing-java-changes/references/security-dimensions.md`: JAVA-SEC-35 maps CWE-378 in place of
  CWE-377, which CWE 5.0 deprecated (CWE-379 it mapped already)
- `implementing-java-from-spec/gate_rules.json`: `java-advisory-data-import` no longer matches an import
  naming `--ecosystem pypi`, which the Python rule asks for

### Fixed

- `reviewing-java-changes` and `reviewing-python-changes`: a fix round's re-run of the dependency audit
  now repeats every option the review's first audit run carried (`--accept`, `--profile`, `--build-tool`,
  `--project-dir`, `--timeout`, `--total-timeout` and `--dependency-audit on`), with the same interpreter.
  A round that dropped them could read the audit as `off` or `not run` with the fix left unaudited, even
  though the user had asked for it on the first run

### Known limitations

- The PyPI audit needs python3 3.11 or later (`tomllib`) only to read a TOML lock file, a Pipfile or a
  declaring `pyproject.toml`; on an older interpreter that side is recorded as not run, while requirements
  files, `Pipfile.lock`, `setup.cfg` and the rest of the plugin, the Java audit and `check
  pypi:<name>==<version>` keep the 3.9 minimum. There, a `pyproject.toml` is judged by its table headers,
  so one of tool settings alone leaves a Java project's audit as it was
- The PyPI audit now checks the lock file against the declarations: an uncovered or out-of-date lock file
  (a dependency declared but not listed, a main dependency an environment marker narrows included) is
  reported as `lock file out of date` rather than trusted as written, and a declaration it cannot read (a
  `setup.py` list built in code, a `setup` that is wrapped or rebound or a file that reaches names
  dynamically, the file being read with `ast` and never run, a dynamic field other than setuptools' `file =`
  list, a `pyproject.toml` that does not parse) as `declarations not read` unless a lock file that locks
  every group covers it, whose names it shows are then still compared with that lock file. The check is by name, not by version range. Lock and pin files in every directory under the project directory are modules, not only the
  top; a directory outside the project is still found only by naming it with `--project-dir`
- Environment markers are not evaluated, so a package locked for another platform or Python release is
  reported too
- A `setup.py` that reaches names dynamically (`exec`, `eval`, `globals`, `importlib` and the like) is not
  read, so one that reads its version with `exec(open(...).read())` gives `declarations not read` unless a
  lock file that locks every group covers it

### Security

- The PyPI audit runs nothing of the project: lock, pin and declaration files are read as data, a
  `setup.py` is never run, and a revision's files are read through `git ls-tree` and `git cat-file`
  without being written out
- Lock and pin files are hostile input: a per-run budget of at most 16 MiB a file, 200 files and 64 MiB in
  all, a per-side cap of 100,000 packages or requirements kept, 100,000 packages or lines read from a
  single file, and a deadline checked before each file so the audit ends within one file's reading of
  `--total-timeout`, and the same deadline checked while the dependencies are matched; reports are bounded
  (10 advisories an entry and 500 entries a block in the text report, 100 and 5,000 in the JSON report,
  each cut said where it applies); an option pip does not read, on its own line or after a requirement,
  makes the file not read; a constraint to a URL, a VCS or a path makes the package not evaluated; a file
  is opened without following a link, must be a regular file, and a link, `-r`
  or `-c` is followed only to a file inside the repository (at most 8 links in a revision, 16 levels of
  includes); only UTF-8 is read; versions are parsed by a scanner with no regex and a length cap; every
  package name and version a report prints passes a grammar
- The PyPI advisory data is downloaded from the same host as the Maven export and kept under the
  protected `advisories/` directory, so the gate's protection, the cache checks and the limits apply to it
  unchanged; a PyPI dataset must hold at least 10,000 usable advisories
- Threat model: TM-80 (lock and pin files as hostile input), TM-81 (the audit executing the project's
  code), TM-82 (the PyPI audit reading clean when it is not), data flow 28; TM-71 to TM-79 and data flows
  26 and 27 extended to the second ecosystem and re-cited after the script's split

## 0.3.0 — 2026-11-24

### Added

- Specification handling (decided 2026-11-24, `docs/design-notes.md`): a new skill, `spec-handling`, and
  a new read-only checker, `core/scripts/spec-layout.py`. Every implementing skill now finds the
  project's specification first (`specification/`, `docs/specifications/` or `docs/SPECIFICATION.md`),
  follows it as written and extends it in place, in its own layout and format; only a project that has
  none gets a first specification derived from its code, in `specification/`: an index, functional and
  non-functional item files, and architecture, deployment, feature-list, test-case, traceability
  (generated) and open-question documents. Migration into `specification/` happens only on request.
  The skill also runs on its own (`/implement-from-spec:spec-handling`). Guide:
  `docs/user-guide/specification.md`
- `spec-layout.py` subcommands `detect`, `check`, `digest`, `survey` and `traceability`, and the options
  `--draft`, `--plan`, `--base`, `--spec` (repeatable: a specification kept elsewhere, layout `named`),
  `--id-regex` and `--json`
- `detect` names candidate specification files outside the recognised places; with layout `none` and a
  candidate, the plan asks before any baseline, recommending the candidate as the existing specification
- Plans carry a `## Specification changes` section: one record per item the change adds, changes or
  strikes (or "none"), `deleted` records for a requested migration, and exactly one
  `Draft digest: sha256 <hex>` line from `spec-layout.py digest`. Every specification file the change
  adds or changes is drafted under `ai-planning/<slug>.spec/`, so approving the plan binds the exact
  draft. After approval a first-wave task re-runs the check, copies the draft into place and runs the
  check again; a resumed run after a partial copy passes. Verification, after the sync, runs
  `check --plan --base`. Drafted files are frozen at approval; a last-wave sync task, planned
  whenever the layout keeps a generated `TRACEABILITY.md`, updates only the generated report and the
  living documents the draft does not contain
- `spec-layout.py check` joins the analysis gate and the verification: it fails a draft that no longer
  matches the plan's digest, a difference between the item delta and the plan's records, an ID that is
  no longer defined, a drafted file not written byte for byte, a specification file that matches a
  secret pattern (every text file of a draft is scanned), a draft file that is sensitive
  (`draft-sensitive`) or binary and unnamed (`draft-binary`), a record that is duplicated
  (`record-duplicate`) or names the wrong file (`record-file`), a format defect in the layout the skill
  creates, and a generated traceability report that is out of date
- A repository with more than one recognised specification place fails `layout-ambiguous` until
  `--spec` or the plan's ``Specification root: `<place>` `` line names one. `detect` lists every item
  with its file and line. `--spec` takes existing Markdown files only (exit 2 otherwise)
- A symlink anywhere in the specification places, the traceability report's path and its parents
  included, stops `detect`, `check` and `traceability` with exit 2. The draft digest is computed by
  `core/gate/draft_digest.py`, shared with the approval gate; without it every `spec-layout.py` command
  exits 2
- A plan drafted before specification handling (no `## Specification changes`) still passes: each item
  it changed is a WARN `change-legacy` for the user to confirm, as 0.2.0's contract section 10 required
- Four eval cases for the new behaviour (a project without a specification, an extension in place, a
  post-approval run, and the skill on its own)
- Java security reviewer (decided 2026-11-24, `docs/design-notes.md`, "Java security review"): a second
  Claude reviewer on every Java review and every fix round, the `code-reviewer` skill on Opus, which owns
  the Safety/security dimension for every file of the change, including the security consequence of a
  defect the code reviewer's checks describe. It works from a new catalogue,
  `skills/reviewing-java-changes/references/security-dimensions.md` (Java 17, 21 and 25; Spring Boot 3.x
  and 4.x; AWS Lambda and the SDK for Java 2.x; Maven and Gradle builds; facts read 2026-11-24): injection,
  deserialisation and data binding, XML, cryptography and TLS, authentication and tokens, authorisation,
  the Spring web surface, files and denial of service, logs and failure, platform mechanisms, AWS, the
  code patterns behind named CVEs, and the `JAVA-DEP` rules for dependencies and the build supply chain.
  It reads the groups whose trigger the change meets (five always apply, and a trigger it cannot rule out
  counts as met), reports the others as `not applicable (<reason>)`, and gives every group's outcome on
  its `Groups:` line; a group left unsure makes verification incomplete. It looks nothing up: a finding
  that depends on a version, a default or a date is marked "verify against the docs" and checked by the
  main conversation
- Dependency audit for Java reviews, `core/scripts/dependency-audit.py`: the build tool lists the
  project's dependencies offline (Maven `dependency:tree`; Gradle through the init script below), and
  the script matches them against a local copy of the public OSV Maven export (GitHub Advisory
  Database records, CC-BY 4.0), downloaded at most once a day; the plugin sends nothing about the project.
  The preparation registers the gate `dependency-audit` as pending, and each attempt records it as pending
  again before it starts, so a review without the audit's result is incomplete; a pass or a fail also
  records its coverage as the gate `dependency-audit-coverage`, and its status line ends with `coverage
  complete` or `coverage partial (...)`, so a fail found in a partial inventory is a red gate and an
  incomplete verification. The base revision is always resolved from its own files, and each Maven profile
  named is resolved in a run of its own, each dependency scope naming every build that resolved it. An
  advisory range whose events can be read more than one way, or a SEMVER range, whose ordering is not
  Maven's, is not matched and counts as a Major marked unsure, never by a guess; a reported fix checked
  against every advisory for that artifact says so, else it is marked not checked against every advisory.
  The report lists each vulnerable occurrence as introduced by the change, attribution
  unknown, accepted by the user or pre-existing, with the advisory ids, the class and the fix the
  advisories report; a Blocker or Major the change introduced fails the gate, and the review is Blocked
  until the dependency is fixed or the user accepts the advisory. `refresh --from` imports a copy of the
  export on a machine without internet access; `audit --repo` audits a project outside a review. A
  build plugin, compiler-plugin processor path or Gradle buildscript dependency the change adds or
  changes, which the inventory leaves out, is matched with `check`.
  `--timeout` limits each build-tool run (default 120 seconds) and `--total-timeout` the whole audit, the
  lock wait and the download included (default 480 seconds), so the audit ends with a result of its own
  within one Bash tool command, except a git read or a network read that keeps trickling: then the Bash
  command ends first and the gate stays pending, which reads as verification incomplete
- Gradle projects in the dependency audit: Gradle itself resolves every resolvable configuration of every
  project, offline, through the plugin's init script `core/scripts/dependency-audit-graph.init.gradle`
  (Gradle 6.6 and later), with the distribution the project's wrapper names when it is in the Gradle user
  home under that distribution's URL with its completion marker left (an archive still beside the marker
  must match the `distributionSha256Sum` the wrapper's properties give, when they give one; the wrapper
  deletes the archive once it unpacks the distribution, so a marker and an unpacked distribution with no
  archive left count as provisioned), never the `gradlew` script, and writes nothing in the project; for the run, the Maven and Ivy
  repositories of the projects and of the settings' `dependencyResolutionManagement` are read without
  their artefact-only metadata source, so a module without metadata counts as unresolved, while the
  `buildscript` and `pluginManagement` repositories stay as declared; each entry's context is ship,
  compile, test, build or other (other counts as shipping); the buildscript classpath, file dependencies,
  shaded content and included builds are outside the inventory, and an included build, a flat-directory
  repository or a dependency result of an unknown kind makes the result partial
- Build tool selection in the dependency audit: a `pom.xml` is resolved by Maven, Gradle build files by
  Gradle, and a project directory holding both by both, each occurrence labelled with its tool and
  coverage complete only when both resolve; `--build-tool maven|gradle` names the one the project uses,
  and the base revision follows the same rule on its own files
- Setting `dependency_audit`: `on` (default) or `off`. Only the user's saved plugin options or a flag on
  the script switch it off; an environment variable can only switch it on, and an `off` from the
  environment, or from a settings file inside the repository under audit, is recorded as not run
- `implementing-java-from-spec`: a dependency check at plan time (`dependency-audit.py check`). Every new
  dependency and plugin the plan names is matched against the same advisory data before approval; a
  match becomes an open question, or an approval line when the plan chose the version, with the reported
  fix as the recommendation, and is never changed silently. When a specification item states the
  version, the draft carries that item changed to the reported fix, recorded under
  `## Specification changes`, so `approve` accepts both. The plan states where each version comes from,
  and a version the plan chose itself is marked as such
- `implementing-java-from-spec`: security defaults in `references/java-practices.md` for the implementing
  subagents, the generation-time form of the catalogue's rules

### Changed

- A requirement with no specification item (a feature spec under `ai-planning/`, a request in plain
  words) becomes a new item of the project's specification, with the next free ID. Plan-local
  `SPEC-PLAN-n` IDs are superseded: plans drafted earlier still pass, and `spec-trace.py plan` fails
  `plan-local-id` for one in a plan with `## Specification changes`
- The strict format rules apply only to a specification whose index carries
  `Format: implement-from-spec specification format 1`; older layouts get warnings, and only for new or
  changed items
- The traceability report is regenerated only when it carries the plugin's generated mark; a project's
  own report is never overwritten. `traceability` prints to stdout only on a clean run, and the skill
  writes it through a temporary file under `ai-planning/` that it moves into place on success
- The approval gate (K22) binds a plan's specification draft: on `approve` it computes the draft's
  digest and approves only when it equals the plan's `Draft digest:` line, refusing when they differ,
  when one exists without the other, or when the draft cannot be digested ("Nothing was approved: have
  the plan and its draft re-checked …"). While the approval holds, a write into the draft or naming
  `ai-planning/` revokes it; before a write to a drafted path (or naming the repository root) the gate
  re-checks the digest, and on a mismatch revokes the approval and denies the write. A missing
  `core/gate/draft_digest.py` fails closed. Residuals: location-only writes (git, formatters, inline
  code, unresolvable targets) revoke only inside the draft; changes behind the hook's back or between the
  re-check and a copy's read are caught at the next drafted write or by the skill's check; written bytes
  are judged only by `spec-layout.py check`. Plans without a draft behave as in 0.2.0, and the approval
  grammar is unchanged; nothing outside `ai-planning/` and `.claude/` is written before approval,
  specification files included
- `spec-trace.py code` no longer prints the `unwired` hint for an owned Markdown file: a document is
  never imported
- The report has a `Specification:` line (contract section 11)

- `reviewing-java-changes`: the Claude stage is two reviewers, the code reviewer (correctness, design,
  patterns, extensibility, maintainability, readability, contract files and documentation fidelity) and
  the security reviewer, where one reviewer covered seven dimensions. The report's `Quality gate:` line
  ends with the audit's status line (`Dependency audit: pass (...)`, `fail (...)`, `not run (<category>:
  <what to do>)` or `off (configuration: <source>)`), `dependency audit` is a finding source, and the
  `Reviewers:` line takes Safety/security from the security reviewer. "Skip security" leaves the security reviewer out and
  makes verification incomplete; the audit still runs
- `reviewing-java-changes/references/review-dimensions.md`: its security group is a pointer to the new
  catalogue, whose rules `JAVA-SEC-01` to `JAVA-SEC-12` keep their numbers; JAVA-CTR-03 no longer counts
  the AWS Encryption SDK for Java (`com.amazonaws:aws-encryption-sdk-java`) as the AWS SDK for Java 1.x
- `core/scripts/review-prepare.py`: a dispatch manifest may name `required_gates`, each with the plugin
  script that registers it; the preparation runs its `register` command and prints the line it returns,
  and records the gate as not run ("registration failed") when the script cannot run. The schema id is
  unchanged
- `implementing-java-from-spec`: the report's `Checks:` line carries the review's `dependency-audit`
  entry; the external stage's review focus follows the catalogue's groups

### Fixed

These also affect 0.2.0 users:

- On a case-insensitive volume (the macOS default), a write through a differently cased path (for
  example `PROJ/src/a.py` for `proj/src/a.py`) to a gated project, its `ai-planning/` folder, its plan,
  its `.claude` settings or the plugin's own files was allowed before approval. The gate now compares
  every path as the file system spells it; on a case-sensitive volume nothing changes
- A firmlink alias of a project path (on macOS, `/System/Volumes/Data/<path>` for `<path>`) was allowed
  before approval. The gate now resolves it to the project's own path, on a case-insensitive system
  volume (the default)
- A shell command whose program name was in upper case (`RM`, `CP` and others, which a case-insensitive
  volume runs as `rm` and `cp`) was not analysed as a write. Such a name is now read as the program the
  shell finds on the hook's `PATH`; one found only on the Bash tool's `PATH` is not
- `spec-external-review.py` took a quoted value of 16 or more characters made only of letters, digits
  and underscores for an identifier and did not withhold it, so such a secret value was sent to the
  reviewer. Only capital words joined by underscores (`API_TOKEN_NAME`) are now treated as identifiers
- Repository file names in the external reviewer's terminal output, status lines and saved review
  record are escaped (backslash doubled, controls, separators and bidi characters as `\n`, `\xNN`,
  `\uNNNN`), so a file name can no longer forge or restyle a line
- Inline interpreter code (`python3 -c`, a here-document fed to an interpreter) was not seen as a write
  before approval when the interpreter's name was quoted, in upper case, an absolute path, versioned
  (`python3.12`) or behind a wrapper (`env`, `nice`); it is now analysed like the plain name
- Reviewer isolation compared paths, roots and credential names as text, so on a case-insensitive volume
  a reviewer could read a repository's `.env` as `.ENV`, and on macOS `~/.aws/credentials` through its
  firmlink alias under `/System/Volumes/Data`. Every path and root it compares is now spelled as the file
  system holds it, the gate's own way, and credential directories, `.env` names and the credential
  patterns of Glob, Grep and the shell are compared in any letter case and normalisation
- The setup ask hook matched `install.py` as typed, so `INSTALL.PY --apply`, which a case-insensitive
  volume runs as `install.py`, installed without its permission prompt. The installer's name is now
  matched in any letter case and with format characters dropped, and the dispatcher passes such a
  command to the ask hook

### Known limitations

- No runnable eval proves the post-approval apply step live: the post-approval eval needs gate state a
  resumed run lacks. The script side is covered by a host integration test in the maintainers' test
  suite
- The dependency audit's inventory leaves out local file and file-tree dependencies (Gradle `files()`
  and `fileTree()`, `flatDir`, Maven system-scope dependencies): they are never resolved against the
  advisory dataset, so a vulnerable jar brought in this way is not reported
- The dependency audit's download deadline does not bound a response that keeps trickling bytes: the
  attempt is recorded as pending before the run starts, so a hang leaves the gate not run rather than
  wrongly passed, but the audit does not always end within its stated total timeout
- A dependency finding closes when the current report's advisory dataset no longer lists it, which is
  also true when the advisory was simply dropped from the dataset rather than fixed; the coordinate and
  version are not re-checked against the previous dataset before closing
- Running a gate script through a symlink has not been checked against the gate's rule for its own
  scripts
- The approved draft is guarded only as far as the gate sees each write: a shell or NotebookEdit write
  into the draft that lands after approval gets no after-the-fact check, a symlink re-pointed after
  approval escapes the paths the gate recorded, and `node -p` and `node --eval` are not recognised as
  inline code
- The gate's shell analysis is best effort: it does not catch inline interpreter code it cannot read
  (strings split up, other languages' file APIs, code an interpreter reads from stdin), treats neither
  `link` nor rsync's `--link-dest` as making hard links, and misparses the wrapper options `command -p`
  and `exec -a`, besides the residuals above. Run the agent in a sandbox when you need a hard boundary

### Security

- Threat model: TM-63 (repository text promoted into a specification the plugin derives, and read back
  by later runs), TM-64 (an existing item reworded, renumbered or dropped without the user's approval)
  and TM-65 (`spec-layout.py` reading outside the repository through a symlink or a draft path), and
  TM-66 to TM-70 (a written specification that is not the approved draft, the traceability report's
  target and content, a new skill and the gate, specification files reaching the external reviewer, and
  a specification kept where detect does not recognise it)
- Credential values stay out of specification items: the baseline survey skips the files the external
  review treats as sensitive, and `spec-layout.py check` fails a specification file that matches a
  secret pattern

- The audit's reports carry no advisory text and no line of the build tool's output: only advisory ids,
  coordinates, versions, severity words, dates and counts that pass a grammar; the build tool's raw
  output stays in a file only the user can read under `~/.local/state/implement-from-spec/dependency-audit/`
- The advisory data lives in `~/.local/state/implement-from-spec/advisories/`, found from the home
  directory alone, and is refused when it lies inside the repository under audit, is a link, belongs to
  another user or can be written by others. Every dataset, downloaded or imported, must hold at least 5,000
  usable advisories and no two different records under one id, its digest is checked on every load, and
  data last checked more than 7 days ago is not used. The download
  comes from one fixed HTTPS address, follows no redirect and is read within size and time limits
- The build tool runs with the user's permissions, as the project's tests do: its offline switch is a
  request, not a sandbox. It is started with an argument list, no shell and closed standard input, in
  its own process group that is ended at the time limit, and never from a program inside the repository;
  `PATH` reaches it absolute and without the repository's directories
- The approval gate protects the dependency audit's directories: in a gated session it denies the tool
  calls that would write, remove or replace the advisory cache or the build-output directory
  (`~/.local/state/implement-from-spec/advisories/` and `.../dependency-audit/`, listed in
  `core/gate/ifs_paths.py`); only the script writes them, and reads stay allowed. In that session an
  import of advisory data (`dependency-audit.py refresh --from`) asks you first, before and after plan
  approval, since the copy it publishes decides what the audit can find; a download, `check` and `audit`
  do not ask. A review whose advisory data was imported says so in its section for the human reviewer
- Threat model: TM-71 and TM-72 (the advisory download and the advisory cache), TM-73 to TM-77 (advisory
  and build-tool text reaching a model, the project's build running at review time, a repository switching
  the audit off, a revision written out from git, and a secret in the build tool's output), and TM-78 and
  TM-79 (an audit that reads clean when it is not, and a review that reads complete without the audit),
  with data flows 26 and 27

## 0.2.0 — 2026-11-13

### Changed

- Eval speed and review cost (2026-10-27, analysis in the maintainer's timing report): one PreToolUse
  dispatcher hook, `core/gate/ifs-pretool.py`, in place of the four PreToolUse registrations of 0.1.0. It is
  registered on every tool (matcher `*`, `onFailure: block`), Read, Grep and Glob included, because the
  reviewer isolation needs every tool call; calls no check can decide load nothing beyond the dispatcher;
  Python review lenses on Opus (the critical lens 357 s to 129 s at the same cost); lane discipline
  and a capped finding line, with findings written once in findings.md; CDK reviewers dispatched in
  parallel with `cdk synth`; fix rounds re-dispatch only the lens that owns a finding; a local eval
  runner with one longest-first queue
- Review model (decided 2026-10-26, `docs/design-notes.md`): every review is bound to a snapshot of the
  change (`core/scripts/review-snapshot.py`), classified by an escalation-only risk script
  (`core/scripts/review-risk.py`) that adds Opus lenses, a human-approval requirement and a mandatory
  security hand-off, and read under the review policy (`CLAUDE.md`, `AGENTS.md`, `REVIEW.md`) of the base
  revision, never the change's own. Reviewer subagents are held read-only by a new hook,
  `core/gate/review-isolation.py`. Findings carry an Evidence clause and a causal pre-existing
  attribution; the report opens with a fail-closed state block (recommendation, verification, approval
  required, risk, rollback) and a JSON state line the implementing skills read; fixes are re-reviewed on
  the snapshot delta, at most two fix rounds. Ten new review eval cases, tagged `review-model`

### Security

Fixes from the triage of pull request 1, from three independent reviews of those fixes and from the pull
request's code review (two rounds), in the unreleased changes above (2026-11-12):

- The PreToolUse dispatcher's failure policy is fail-closed for every tool, by decision: when `python3`
  cannot run, every tool call of a session with the plugin is blocked, reads included, until it is fixed
  or the plugin is turned off; documented in the threat model (TM-47) and tested
- The dispatcher no longer keeps its own copy of the gate's and the isolation hook's state locations: all
  three use `core/gate/ifs_paths.py`, and a paths module that cannot load fails closed
- `SPEC_GATE_STATE_DIR` is removed: it took precedence over the plugin data directory, a repository's settings
  `env` block could set it, and moving the gate's state between two calls made an activated session read as
  ungated. Starting a gated skill now also writes an activation record under
  `~/.local/state/implement-from-spec/active/`; while it exists, a gate state that is missing, unreadable or
  somewhere else denies every write and shell command of the session (start a new session to continue), and
  a registered reviewer whose registration is lost is denied every call (TM-61). A state file or record that
  cannot be read or even checked (mode 000, a directory above it the hooks may not search, a dangling symlink
  in its place) counts as present: the session's guards and the reviewer's isolation then deny with a message
  naming the directories, where an unreadable state and record used to read as "no state" and lifted both
  (TM-55, TM-61). While the plugin's state directories cannot be reached, this denies the writes and shell
  commands of every session and the calls of every subagent. The hooks' failure handlers build their messages
  best-effort, so a deny is printed even when the error came from `core/gate/ifs_paths.py` itself: until the
  fourth fix round the gate's guard handler and the isolation hook's (naming the activation records, the
  state directory, or checking a reviewer's raw records) could raise there, and the deny was lost to a
  traceback
- Reviewer isolation is an allowlist: a registered reviewer may use Read, Grep, Glob, read-only Bash and a
  few bookkeeping tools; every other tool is denied, a new Claude Code tool included
- A reviewer's `grep` and `rg` take only an allowlist of read-only options, each matched by its full name, with
  `--opt=value` and `--opt value` both checked; an abbreviation, an unlisted option and a value given to an
  option that takes none are denied. Until the code review, `rg` forbade only `--pre` and `--pre-glob`:
  `rg --hostname-bin=<program>` ran a program (a script in the change under review, an instruction planted in
  it could ask for), and its spaced form was taken for the pattern and never checked; and BSD grep took
  `--regex=` for `--regexp=`, so the hook took the next word, a file outside the allowed roots, for the
  pattern. Options that run or load something (`rg --pre`, `--hostname-bin`, `--hyperlink-format`, `-z`,
  `--ignore-file`, `--type-add`; ugrep's `--filter`, `--pager`, `--view`, `--config`, `--exclude-from`), that
  follow symbolic links out of the paths given (`grep -R`, `-S`, `rg -L`) or whose value kind differs between
  BSD grep, GNU grep and ugrep (`-O`, `-J`, `-M`) are not on it (TM-55)
- A reviewer's `sort`, `wc`, `file` and `diff` take an allowlist of read-only options too, and `find` an
  allowlist of tests and actions. Until the seventh round, `sort --files0-from=<list>`, `wc --files0-from`,
  `file -f <list>` and GNU and bfs `find -files0-from <list>` read the files or starting points that a list
  committed in the change names, outside the allowed roots, while only the list itself was checked; `find -L`,
  `-H` and `-follow` and `ls -L` followed a committed symbolic link out of the roots, and bfs `find -rm`
  (Claude Code's `find`) deleted. `diff` of two directories, or of a directory and an absent path or a
  dangling symbolic link (which `-N` and `-P` turn into an empty directory), now needs `--no-dereference`, since GNU and Apple's diff follow
  a committed link inside them with or without `-r`, and for a directory and a file the file diff reads in
  the directory is checked like any path (TM-55)
- One reading of the Skill tool's `skill` input for the gate, the dispatcher and the reviewer isolation
  (`ifs_paths.skill_parts`): the surrounding whitespace and a leading `/` are dropped, as Claude Code's Skill
  tool drops them. The isolation hook already did; the gate did not, so `/implementing-python-from-spec` or
  a padded name could start a gated skill with no activation and no gate (TM-08)
- The CDK, CloudFormation and Terraform reviews no longer write into the review snapshot directory: in an
  implementing skill's gated session the gate denies every tool-call write there, so `cdk synth --output
  <DIR>/synth/change.out`, the gate outputs redirected to `<DIR>/gates/` and the change set or plan output
  copied to `<DIR>/input/` were denied, and the IaC security reviewer of an implementing CDK review got no
  synthesised template. The command now writes to a scratch directory, and the new
  `review-snapshot.py attach` copies the result in: write-once, only to `synth/<name>.out`, `gates/<name>.txt`
  or `input/<name>` (never `input/change.diff`) of a snapshot directly under the default snapshot roots that
  still verifies, never through a symlink on either side, from no source that is or holds a credential path
  (every entry of a directory checked), without CDK's `asset.<sha256>`
  staging, within 256 MiB and 20,000 files. Reviewers cannot run it, and the gate still denies the direct
  writes. A new eval case, `cloudformation-review-gated-session`, runs the review step of
  `implementing-cloudformation-from-spec` in the session its command gates (TM-58)
- In a gated session the gate also denies tool writes, deletions and renames of the other hooks' state: the
  reviewer registrations, the activation records, the review snapshots and the timing log; a shell command
  may not name the registrations or the records
- No bytecode cache under the plugin data directory: the dispatcher's checks and `ifs_paths.py` are compiled
  from source and the dispatcher writes no `.pyc`, so a file planted in the former cache directory can no
  longer run inside the hooks. The modules a check loads itself (`depslib.py` and `install.py` on the setup
  ask path) and the standard library still use Python's normal loader (TM-40). The price, measured on
  macOS's built-in Python 3.9 (2026-11-12, median of 15 calls, wall time with interpreter start): a gated
  Bash call 98 to 148 ms, a gated Write 98 to 172 ms, a registered reviewer's Read 86 to 162 ms; a call no
  check can decide is unchanged at 58 ms
- The opt-in hook timing log (`IFS_HOOK_TIMING_LOG`, `EVAL_IFS_HOOK_TIMING_LOG`) is written only in
  `~/.local/state/implement-from-spec/hook-timing/`, reached from `HOME` through directory descriptors with
  no symlink followed, and only to a private (0600) regular file of the user with one link that the record
  keeps within 64 MiB (a soft cap: hooks writing at the same moment can pass it by one record each), opened
  non-blocking; anything else is skipped. A repository's settings `env` block can still switch it on,
  which writes timestamps, tool names and ids to that directory (TM-57)
- Terraform review: `terraform validate` in a scratch copy runs `init` without a question only when the root
  has no `module` block and no JSON configuration at all (no `.tf.json` or `.tftest.json` file in the root or
  a directory directly below it, whatever it holds, since a JSON key can be escaped past a text search; no
  `.tf` or `.tftest.hcl` file there holds the word `module`; no symlink; no error from the search, whose
  errors are no longer discarded) and a local provider mirror holds the providers; otherwise the user is
  asked before `init`. The search's `grep` exits 1 when nothing matches, and `find` with it, so the text now
  reads "no module" from no output at all with exit 0 or 1, and asks on any path, any error message or any
  other exit; until the fourth fix round it asked on every non-zero exit, so every module-free root asked.
  This is skill text the orchestrator follows; nothing enforces it (TM-59)
- `spec-external-review.py --policy-dir` accepts only the `policy/` directory of a snapshot of the change under
  review (`<snapshot home>/<id12>/policy`, `<id12>` in the id's exact form, its manifest naming `--repo`, its
  policy at its base, the same mode and commits as the change arguments, and every policy file that applies
  to a changed path recorded), with no symlink from the state directory down (each component opened with
  `O_NOFOLLOW` through the one above it); each policy file is read once and the bytes sent are the bytes
  checked against the manifest's sha256, and without `--rules` every recorded file must be there and readable;
  a directory inside the repository is no longer accepted. A `--files` review (a fix round's delta), which
  names no base, also needs `--snapshot-id`, the round's snapshot's full id, equal to its manifest's, and the
  snapshot's base must be an ancestor of `HEAD`; before, it was bound by coverage only, so an older snapshot
  of another base was accepted. `review-prepare.py`'s runner command carries the id, and the reviewing
  skills' fix rounds keep it (TM-15)
- Review records: a record whose `.sha256` sidecar is missing counts as changed outside its writer, so
  deleting `risk.json.sha256` and editing `risk.json` invalidates the snapshot and keeps human approval
  required. A record deleted together with its sidecar still reads as never recorded (TM-58)
- Review policy copies: `verify`, `state` and a reused snapshot check `policy/` against the manifest (every
  recorded file present with its sha256, nothing else there). Until the seventh round nothing but the
  external stage checked them, so a `policy/REVIEW.md` edited after the snapshot steered the Claude reviewers
  while `state` still printed valid; now the snapshot reads invalidated, and `create` refuses to reuse such a
  directory (TM-58)
- `review-snapshot.py state` refuses (exit 64) "No blocking findings" with an open Blocker or Major and
  "Changes requested" with an open Blocker: such a block read as a complete review to the implementing skills
- `review-prepare.py` prints repository-derived names with control characters, newlines and bidi controls
  escaped, so a file name cannot add or restyle an output line, and writes them escaped into the reviewer
  briefs too, where a model would read a forged heading or rule as part of the brief; when such a name would
  have to go into the external runner's command, the external stage reports `not run` instead (TM-62)

### Fixed

- A plan approved in an earlier session: the approval message now opens by saying why that approval does
  not unlock this session (approval is per session and bound to the plan's exact content), in all five
  implementing skills
- CDK: a request that renames or moves an existing resource gets an approval message that opens by
  saying a plain `cdk deploy` would replace it (both logical IDs named), then offers the safe paths (keep
  the construct ID, keep the logical ID, or a separate `cdk refactor` with its `--dry-run` mapping)
- Documentation: the README and the customer hand-off no longer say the hooks fail open without `python3`
  (on Claude Code 2.1.295 or later every tool call blocks until it is fixed or the plugin is turned off);
  the README's "Security model" lists the residual risks the threat model names; the threat model's
  citations were re-read and re-pointed for every row, with data flows for the review snapshots, the
  activation records and the timing log; the design notes and the user guides state the current Terraform
  `init` rule, the report's sections (covered-by-gate findings are counts only), the documentation sync
  before the review in the infrastructure skills, and the `--files` limit of the external review's
  snapshot binding

## 0.1.0 — 2026-11-12

### Added

- Skills
  - `implementing-terraform-from-spec`: Terraform modules and wiring; fmt, validate and a targeted plan
    with zero destroys
  - `implementing-cdk-from-spec`: AWS CDK v2 apps in Python or Java; synth, assertion tests, cdk-nag and
    a change-set diff with no replacement of existing resources
  - `implementing-cloudformation-from-spec`: CloudFormation templates, Guard rules and template tests;
    cfn-lint, cfn-guard, cloudformation-validate and a change-set replacement rule
  - `implementing-java-from-spec`: Java services, Lambda functions and libraries, test-first through the
    project's build wrapper, with a local smoke gate
  - `implementing-python-from-spec`: Python Lambda handlers, Strands agents, libraries and scripts,
    test-first, with the project's lint, type and test gates
  - `reviewing-terraform-changes`, `reviewing-cdk-changes`, `reviewing-cloudformation-changes`,
    `reviewing-java-changes` and `reviewing-python-changes`: reviews of a change in two parallel stages
    (Claude reviewers and the external reviewer) over the stack's review dimensions
  - `setup`: checks and installs the stacks' command-line tools, only with your approval
- Review dimensions: a `references/review-dimensions.md` per stack (Terraform, CloudFormation, CDK, Java,
  Python), each building on the shared principles and architecture smells in
  `core/review/principles-and-architecture-smells.md`; used by the review skills, the implementing
  skills' review step and the reviewer skills
- Reviewer skills: `reviewing-terraform-code`, `reviewing-terraform-security`, `iac-security-reviewer`
  (CloudFormation and CDK), `code-reviewer` and `running-external-review`, all read-only, each loaded by
  a generic subagent that a review step dispatches; the plugin ships no agents
- Shared core
  - The approval gate (`core/gate/spec-approval-gate.py`), registered once in `hooks/hooks.json`, inert
    until a gated skill starts, gating only that repository. Deploys and live changes always ask
  - `spec-trace.py`: plan and code traceability checks
  - `spec-external-review.py`: the external review stage, configured by the plugin's settings; off by
    default, opt-in as GPT-6 Astra on Amazon Bedrock, through an AWS profile or a Bedrock API key, or a
    custom command
  - `core/scripts/bedrock-gpt`: the Responses API client for API-key authentication, kept off the Bash
    tool's PATH (a plugin's `bin/` is on it)
  - `core/deps/`: the dependency manifest, the read-only doctor and the installer behind `setup`
  - Python 3.9 or later, standard library only
- Setup
  - An optional SessionStart notice: one line when setup never ran or last found a missing required
    tool, silent otherwise; turned off with the `setup_session_notice` option
  - One state directory for the doctor, the installer, the install ask hook and the notice,
    `${XDG_STATE_HOME:-~/.local/state}/implement-from-spec/setup/` (`--data-dir` overrides it for one
    run); it is not removed on uninstall, see the README
  - A clean-container install check on five Linux images (Amazon Linux 2023, Debian 12, Ubuntu 24.04,
    Fedora 44, Red Hat UBI 9), run in the maintainers' test container
- Documentation
  - README, per-stack user guides, external review and model provider guides, the specification input
    format, customer hand-off, design notes
  - README: the licences of the tools setup installs (each from its vendor under the vendor's licence;
    Terraform 1.6 and later under the Business Source License 1.1) and an acknowledgement of Everything
    Claude Code
  - `docs/security/threat-model.md`: a threat model on the Four Question Frame, with a data-flow diagram
    and every control cited by file and line
  - `LICENSE` (Apache License 2.0, for the whole repository),
    `NOTICE`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`; a copyright line and
    `SPDX-License-Identifier: Apache-2.0` header on every script
- Tests and release records, kept in the maintainers' development repository and not part of the
  released plugin
  - Unit tests for the gate (every `gate_rules.json` example), spec-trace, the external review script
    and the dependency tools; a component check; 37 eval cases, with results kept per version; per-stack
    sample projects
  - A container runner with smoke, live gate, end-to-end, install check and eval runs; every check runs
    locally, including the security scans (no CI)
  - A documentation walkthrough: a newcomer follows the README's Install and Getting started literally in
    a clean container, with live sessions, and the findings are written out
  - An eval summary that combines the latest saved result of each case per model, the pass rate of each
    skill against the 80% bar and a freshness flag per result (`current`, `stale`, `same-commit`)
  - A release checklist, a provenance record of every file, the scan procedure and the triage record of
    every finding
  - A release export: only the shipped files, checked for missing paths, broken links and internal names,
    into a fresh repository with one commit

### Changed

- External reviewer off by default (decided 2026-10-19, reversing the on-by-default decision of
  2026-10-16): `external_review` defaults to `off` in `plugin.json` and in `spec-external-review.py`, and
  the doctor and `install.py` default to `--review-auth off`. Nothing goes to a non-Claude model until
  the user sets `external_review = bedrock-gpt` (or `command`); the report then says "External review:
  off (configuration)". Setup offers to enable the reviewer, saying what it would send to Amazon
  Bedrock, and leaves it off when the user declines or does not answer; it checks the AWS CLI for the
  reviewer only when the user enables it with `aws-profile`. A misspelt mode is reported as not run,
  never taken as off
- Contract rules every implementing skill follows
  - A read of live state the plan names (a targeted plan, a diff, a change set) runs under the gate's
    approval prompt, with no second question in the conversation; denied or not possible, it is
    recorded as not run with the operator's command, and verification and review go on
  - A dependency step the plan names and the user denies is not retried or substituted; the tasks that
    need it are marked blocked and the report says "verification incomplete"
  - Same-change files (a specification topic file, a registry, a coverage matrix, the living documents)
    are in a task's Owns from the start; one found after approval is an amendment
  - After approval the plan is read-only: status and notes go in the ledger, an edit revokes the
    approval, and a correctly amended plan is approved again in a new turn
  - The final report gives the external review result on its own line, quoted literally
  - A user instruction that a binding project rule forbids (an install, a test framework, a dependency
    under approval) is not a stop: the plan follows the rule, records the conflict under its open
    questions with the rule quoted as the recommended answer, and the approval message asks once
- Skill triggering: every skill description leads with its triggers, and a `when_to_use` field adds
  the requests that used to be missed (a waived plan, a plan resumed from an earlier session, a
  dependency or resource added to a specification project, a diff to review, a review that keeps the
  external reviewer out, a terse question about a commit). A waived plan still gets a plan, and an
  earlier approval does not carry over
- Approval: the planning turn ends with one fixed plain-text message: the plan line, a mandatory
  `Design:` line (two to four sentences of prose on what the plan builds and how it is wired), the
  no-write line, what runs after approve, and the approval question word for word
- Deploy and apply requests: the skill runs nothing and does not answer with a refusal alone; the reply
  gives the operator's exact commands for the project's profile and root, and the pre-deploy or
  pre-apply checks the plan and ledger record
- Plans: Java and Python plans have an open questions section and list the dependencies that need
  approval, each open question with its source, options and recommended answer
- Reviews: what the approved plan explicitly leaves out (a stated exclusion, a deferred item, an
  operator check) is the agreed scope, not a finding; a binding rule the plan cannot waive is still
  reported, with the rule quoted
- Setup: "all" installs the required gaps only; optional tools and the alternative member of a pair
  only when named
- Evals: the judge model defaults to Sonnet
- spec-trace
  - `unowned-change`: a write outside every task's Owns FAILs, judged from the approval baseline commit
    as well as the working tree; amendment and baseline paths WARN
  - `tests-unowned`: a test path that does not exist yet and that no task owns FAILs at plan time
  - Task fields may wrap onto following lines; a backticked Tests entry that is prose FAILs
  - `outside-repo`: an owned file or test that resolves outside the repository through a symlink FAILs
  - A path owned in several waves is judged by its last owner
- Terraform: `terraform init` asks unless the backend is disabled; state migration flags ask
- Setup: cfn-lint requires 1.47.0 or later (Python 3.10 or later), installed through uv with a matching
  Python
- Reviewer agents rewritten in original wording; their output contracts are unchanged
- Java fixture on Spring Boot 3.5.16; CDK Java dependencies pinned to their newest releases

### Fixed

- spec-trace: code quoted in a `Tests: none — <reason>` entry is no longer read as a test path;
  `src/test/` and `*Test.java`-style names count as tests
- Setup: a skill's preflight and the SessionStart notice read the same saved doctor result (they used
  to resolve different directories)
- Setup reads the external reviewer's configuration (`spec-external-review.py --show-config`) before
  asking, and asks about the reviewer only when nothing is configured
- Reviews: the review runner is dispatched on every review, also when the external review is off or
  the user keeps the change away from the external reviewer (`--external-review off`), and the
  report's External review line is the one the runner returned
- Reports: every line below the heading is plain text, with no bold labels, and the External review
  line is the script's line with no bold, quotation marks or code span

### Security

- The approval gate now also analyses here-documents and here-strings fed to a shell, `eval`,
  `env -S`/`env -C` and `bash -c` option clusters, `find -exec` bodies, function bodies, inline
  interpreter code that runs commands or writes files, in-place `sed` and `perl` edits, archive
  extraction (`tar`, `unzip`), symbolic and hard links, git global options and `--work-tree`, and a `cd`
  that may not run
- The gate protects its own script, directory and state and the plugin's hooks from shell commands,
  and guards the user's Claude settings and hooks as well as the project's, also through symlinks
- The gate fails closed: a malformed or missing `gate_rules.json` makes every shell command ask, a gated
  skill the gate cannot record is refused, and an edit of an approved plan revokes the approval
- The gate runs as `python3 -I`, with its own directory removed from the import path
- The gate treats a tool's side effects in the project as writes, denied before approval: `terraform
  init`, `get` and `providers lock`, a saved `terraform plan -out`, `cdk synth`, Maven and Gradle
  builds, `pip` into a project virtual environment and `python -m venv`, `npm install`, `sam build` and
  `cloudformation package`. Planning reads provider schemas through the MCP server or the Registry,
  or works in a copy under `${TMPDIR:-/tmp}`
- The gate no longer lets an unquoted command substitution cut a write target short, a bypass found
  in an end-to-end run
- External review: more sensitive files are withheld (`.envrc`, kube and Docker configs,
  `.git-credentials`, `.pgpass` and others), plain diffs are parsed hunk by hunk and a malformed hunk is
  withheld, `git diff` runs without text conversion, and the reviewer command is logged by program name
  and argument count only
- git-secrets runs in the release scan alongside ASH, Semgrep and Bandit
