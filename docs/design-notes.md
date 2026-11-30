# Design notes

Decisions with the evidence behind them. Newest decisions first within each topic.

## Approval gate placement (decided 2026-10-16)

The gate is registered once, by the plugin's `hooks/hooks.json`, and runs in plugin mode
(`--skills-dir`). It is inert in every session until that session starts one of the plugin's gated
skills, a skill whose directory holds a `gate_rules.json`. From then on it gates the repository the
session was in when the skill started, plus any repository whose `ai-planning/*.plan` the session
writes. Every other repository stays writable.

Why not the skills' own `hooks` frontmatter, as the vault skills use:

- A skill's frontmatter hooks stay registered for the rest of the session, and in skill mode every git
  work tree is a project repository. After one implementing skill ran, every other repository was gated
  until it had an approved plan
- In a plugin skill's frontmatter hook, `CLAUDE_PLUGIN_DATA` is empty, so the gate's state could not
  live in the plugin's data directory

How activation is detected, without a step the model could skip:

- When Claude starts the skill, `PreToolUse` with matcher `Skill` fires, with
  `tool_input.skill = "<plugin>:<skill>"`. The gate's `activate` event registers the repository
- When the user types the slash command, `UserPromptSubmit` receives `prompt = "/<plugin>:<skill> …"`
  and no Skill tool call follows. The gate's `record` event registers the repository, then handles
  approval words as before

Failure policy:

- The plugin-level hooks keep the default `onFailure: continue`. They run in every session, so a
  missing or broken `python3` must not block every tool in every session
- Inside the script, an ungated session never blocks, even on a malformed payload. A gated session
  fails closed: a guard error denies the write
- `setup` (planned) checks that `python3` is present, so the gate is not silently absent

Evidence: probes run with Claude Code 2.1.301 on macOS 27.0.1, loading a throwaway plugin with
`claude -p --plugin-dir`, model `sonnet`, Amazon Bedrock:

- **Skill content:** `${CLAUDE_PLUGIN_ROOT}` and `${CLAUDE_SKILL_DIR}` are substituted.
  `${user_config.KEY}` is not substituted when no value has been saved, even with a `default`
- **What the documentation says (read 2026-10-16):** the skills page
  (https://code.claude.com/docs/en/skills) lists `${CLAUDE_PLUGIN_DATA}` among the string substitutions,
  "Substituted only in plugin skills", and says "In a plugin skill, Claude Code substitutes
  `${CLAUDE_PLUGIN_ROOT}` and `${CLAUDE_PLUGIN_DATA}` in the same two places": the skill's Markdown
  content and Bash rules in `allowed-tools`. The plugins reference
  (https://code.claude.com/docs/en/plugins-reference, "Where each variable resolves") resolves `${...}`
  in skill content "Anywhere in the Markdown body", exports `CLAUDE_PLUGIN_ROOT`, `CLAUDE_PLUGIN_DATA`,
  `CLAUDE_PROJECT_DIR` and `CLAUDE_PLUGIN_OPTION_<KEY>` to hook commands, and says "The variables aren't
  present in the environment of commands Claude runs through the Bash tool". Neither page says which
  variables a skill's frontmatter hook receives. The probe above did not test `${CLAUDE_PLUGIN_DATA}` in
  skill content, so whether 2.1.301 substitutes it there is not measured
- **Skill frontmatter hook in a plugin skill:** `CLAUDE_PLUGIN_ROOT` is exported to the process, and
  `CLAUDE_PLUGIN_DATA` is empty
- **Plugin `hooks/hooks.json` hook:** both `CLAUDE_PLUGIN_ROOT` and `CLAUDE_PLUGIN_DATA` are exported
  (`~/.claude/plugins/data/<plugin>-inline` for a `--plugin-dir` load)
- **Quoting:** in both hook types, `${…}` inside single quotes reached the shell literally. Hook
  commands therefore use `"$CLAUDE_PLUGIN_ROOT"` in double quotes
- **Visible events:** `PreToolUse` matcher `Skill` and `UserPromptSubmit` were both seen by the plugin
  hook, with the payloads described above
- **Live check:**
  - with the gate's hooks loaded from this repository and a temporary gated skill, the session that
    started the skill was denied a write outside `ai-planning/`
  - a second session that never started the skill wrote its file, and created no gate state

Consequence for configuration: because `${user_config.KEY}` is not substituted without a saved value,
the scripts read the plugin's settings themselves and apply their own defaults. Skill text does not
pass settings through.

## Gate interpreter (decided 2026-10-16)

`hooks/hooks.json` starts every hook as `python3 -I`. Since 2026-10-27 every PreToolUse call runs one
dispatcher, `core/gate/ifs-pretool.py` (`python3 -I -S`, exec form, `onFailure: block`), which runs the
gate's guards, the reviewer-isolation hook and the install ask in-process, with the decisions of the
separate hooks it replaced, except that a failing install ask, or a skill activation that raises or exits 0 without a
decision, now denies instead of allowing (an activation that exits non-zero, documented as exit 1 with a
note, gives no decision and the call proceeds); the gate's other registrations and the two setup hooks
(`core/deps/install-ask-hook.py`, `core/deps/session-notice.py`) start as before. `session-notice.py`
loads its sibling `depslib.py` by file path and adds nothing to `sys.path`.

Security changes of 2026-11-12, after the PR 1 triage and an independent review of its fixes (the threat
model's TM-47, TM-55, TM-57 to TM-62):

- **Fail closed for every tool, deliberately.** The dispatcher stays one registration on matcher `*` with
  `onFailure: block`, so a `python3` that cannot run blocks every tool call of every session with the
  plugin, reads included, until it is fixed or the plugin is turned off in `enabledPlugins`. The
  maintainer chose this over availability for reads on 2026-11-12: the reviewer isolation is an
  allowlist and needs every tool hooked, and a non-blocking registration for reads would let a
  registered reviewer use any tool unchecked whenever the hook cannot start
- **One definition of the state locations.** `core/gate/ifs_paths.py` locates the gate's and the
  isolation hook's state for the dispatcher, the gate and the isolation hook alike, loaded by path through
  one identical `load_paths` function. The dispatcher used to mirror those locations, and a mirror that
  drifted would have skipped the guards of a gated session; a paths module that cannot load makes the
  dispatcher run the full selection
- **No variable a repository can set moves the state, and losing it fails closed.** `SPEC_GATE_STATE_DIR`
  is gone (a repository's settings `env` block could set it and so move the gate's state between two calls,
  which made the session read as ungated); the state follows only `CLAUDE_PLUGIN_DATA`, `XDG_STATE_HOME` and
  `HOME`, which project and local settings cannot set, and the tests move it through the environment they
  start the hooks with. Starting a gated skill, and registering a reviewer, also writes an activation record
  in `~/.local/state/implement-from-spec/active/`, located from `HOME` alone: while it exists, a state that is
  missing, unreadable or elsewhere denies every write and shell command of the session (the reviewer: every
  call), instead of reading as never activated. A lost session is not repaired; the user starts a new one.
  In a gated session the gate protects these records, the reviewer registrations, the review snapshots and
  the timing log like its own state
- **No bytecode cache.** The dispatcher's checks and `ifs_paths.py` are compiled from source on every call
  that loads them and no `.pyc` is read or written for those modules; the former cache under the plugin data
  directory let a planted `.pyc` run inside every hook call in a session the gate did not protect. The
  modules a check loads itself (`depslib.py`, `install.py`) and the standard library keep Python's normal
  loader. The price is the compile time of the checks on the calls that load them; calls no check can
  decide still load nothing
- **The timing log stays in the hooks, hardened.** The eval runner's per-check timeline needs each check's
  duration from inside the dispatcher, which an external runner cannot measure, so the log was kept rather
  than removed. It is confined to `~/.local/state/implement-from-spec/hook-timing/` (a bare `<name>.tsv` or an
  absolute path in it), reached from `HOME` through directory descriptors with no symlink followed, and
  written only to a private regular file of the user with one link, under 64 MiB, opened non-blocking.
  `HOME` is one of the variables Claude Code does not take from project or local settings
  (https://code.claude.com/docs/en/settings-reference, "Variables Claude Code ignores in `env`")

Why: the gate runs on every Write, Edit, Bash and Skill call of every session, so any code Python loads
before the gate's own runs inside every hook call. In isolated mode "`sys.path` contains neither the
script's directory nor the user's site-packages directory. All `PYTHON*` environment variables are
ignored, too" (https://docs.python.org/3/using/cmdline.html, `-I`, "Added in version 3.4", so the
Python 3.9 floor has it). A `json.py` written next to the script, a `PYTHONPATH` or `PYTHONSTARTUP`
value, or a package in the user's site-packages is therefore never imported by the gate. The script
also drops its own directory from `sys.path` before its first import, for any registration that starts
it without `-I`, such as a skill's frontmatter hook in skill mode.

The scripts the skills start through the Bash tool run the same way: every documented invocation is
`python3 -I "<path>"` (`spec-trace.py`, `spec-external-review.py`, `doctor.py`, `install.py` and the
`--apply` command `install.py` prints), and the setup bootstrap calls python3 with `-I`. A Bash
command inherits the session's environment, and a settings file's `env` block sets "environment
variables for every session and its subprocesses", from any settings file including a trusted
repository's `.claude/settings.json` (https://code.claude.com/docs/en/settings-reference, `env`), so a
`PYTHONPATH`, `PYTHONHOME` or `PYTHONSTARTUP` value there would otherwise reach the scripts. The setup
scripts find `depslib.py` by file path through one `_depslib` function and their other siblings
through `depslib.load_sibling`, adding nothing to `sys.path`.

## Setup state directory (decided 2026-10-16)

Setup's scripts (the doctor, `install.py`, the install ask hook and the session-start notice) keep their
state in one directory, `${XDG_STATE_HOME:-~/.local/state}/implement-from-spec/setup/`, and do not read
`CLAUDE_PLUGIN_DATA`. `--data-dir` overrides the location for one run.

Why:

- The doctor runs from a skill's preflight through the Bash tool, and the notice runs as a SessionStart
  hook. Claude Code exports `CLAUDE_PLUGIN_DATA` to hook commands but not to commands run through the
  Bash tool (plugins reference, "Where each variable resolves"), so a resolution that read the variable
  saved the doctor's result in one directory and had the notice look in another
- `HOME` and `XDG_STATE_HOME` are the same for a hook and a Bash tool command, so every script resolves
  the same directory with no flag, and skill text never has to pass a directory

Cost: the directory is not removed when the plugin is uninstalled. Claude Code deletes
`${CLAUDE_PLUGIN_DATA}` when the plugin is uninstalled from the last place it is installed (plugins
reference, "Environment variables"); this directory stays until the user removes it. The approval gate's
state is unaffected: the gate runs only as a hook, where `CLAUDE_PLUGIN_DATA` is exported, and keeps its
state there.

## Test environment (decided 2026-10-16)

Skills and the core are tested in an isolated Finch container: Amazon Linux 2023 (`python3` 3.9.25)
with Claude Code from Anthropic's signed dnf repository, latest channel by default with a 2.1.295 floor
(the stable channel was at 2.1.292 on 2026-10-18; `CLAUDE_CODE_CHANNEL` selects it). The
container sees only the plugin, mounted read-only at `/plugin`; no host home directory, no `~/.claude`,
no `~/.aws`. Live runs authenticate Claude Code on Amazon Bedrock with `AWS_BEARER_TOKEN_BEDROCK`,
`CLAUDE_CODE_USE_BEDROCK`, `AWS_REGION` and the model pins passed by variable name (`-e NAME`), so no
value appears in a command line or a file. The container runner is part of the maintainers' development
repository, not of the released plugin.

Results on 2026-10-16:

- `core`: gate, spec-trace and external-review suites pass on Python 3.9.25
- `gate-live`:
  - the session that started a gated skill was denied a write outside `ai-planning/`
  - the session that never started it wrote its file
  - exactly one session's gate state existed afterwards

## Python minimum (decided 2026-10-16)

The minimum is the `python3` that macOS ships by default: on macOS 27.0.1 that is the Command Line
Tools' Python 3.9.6, behind `/usr/bin/python3`. The core's test suites pass on it. One part needs more
(2026-11-25): the PyPI dependency audit reads TOML lock files with `tomllib`, which needs 3.11; on an
older python3 that part alone is recorded as not run ("Python security review" below).

Note for development shells running under Rosetta: `/usr/bin/python3` fails there because the Command
Line Tools are arm64-only. Run `arch -arm64 /Library/Developer/CommandLineTools/usr/bin/python3` to test
on the default interpreter.

## Deploys (decided 2026-10-16)

Deploys and live state changes (`terraform apply`, `cdk deploy`, change-set execution, stack
create/update/delete, state edits) always ask the user for explicit approval through the gate's command
rules. They are not hard-denied: an operator may approve one in the session. The skills still stop at
the plan, diff or change set and hand the operator the exact command.

## External reviewer default (decided 2026-10-19)

Off by default: `external_review = off`. Nothing goes to a non-Claude model until the user enables the
reviewer, and the report says "External review: off (configuration)" while the Claude review runs alone.
It stays available as an opt-in: `external_review = bedrock-gpt` (OpenAI GPT-6 Astra on Amazon Bedrock in
the user's account, `external_review_auth = aws-profile` by default) or `command`. Setup offers to enable
it, says what it sends, and leaves it off when the user declines or does not answer; it never turns it on
itself. Enabled but unable to run, it reports "External review: not run (<reason>)" and the Claude review
still runs; `external_review_policy = required` makes a missing review a failure. A misspelt mode is not
taken as off: the stage is reported as not run and nothing is sent. The earlier decision of 2026-10-16 had
the reviewer on by default (`bedrock-gpt` with `aws-profile`); it was reversed so that no repository
content leaves for another provider without the user's choice.

## No CI (decided 2026-10-16)

The repository has no CI/CD pipeline and no GitHub Actions. Every quality and security check runs on
the maintainer's laptop: the Python suites on python3 and macOS's built-in Python, component and
scan-scope checks, `claude plugin validate --strict` and a static code scan on every change; before a
release also the full code, dependency and secret scans and a security review; and the isolated Linux
container for Linux and live runs. These checks are kept in the maintainers' development repository and
are not part of the released plugin. The hosting service carries the published repository only.

## New code (decided 2026-10-16)

Everything is ported from existing sources, recorded in the maintainers' provenance map. Where no
source exists, new code may be written; each such file is marked "new" in the provenance map.

## Standard library only (decided 2026-10-16)

Every script and hook in the plugin (`core/gate/`, `core/scripts/`, `core/deps/`, the setup bootstrap)
imports only the Python standard library and runs on Python 3.9, the `python3` macOS ships. The plugin
itself has no install step: installing the plugin installs everything it runs. Only the stacks' own
command-line tools (terraform, the CDK CLI, cfn-lint, a JDK, uv or pipx) come from the user's machine,
and `/implement-from-spec:setup` installs those only with the user's approval.

Why:

- **No install hook exists to run one.** The plugin manifest reference lists no field that runs a
  command when a plugin is installed. The nearest documented pattern, installing dependencies into
  `${CLAUDE_PLUGIN_DATA}` from a hook, would download and install packages in a user's session, at a
  time the user did not choose. A stdlib-only plugin needs neither
- **The gate must start in every session.** `hooks/hooks.json` runs the gate on every Write, Edit,
  Bash and Skill call in every session. A third-party import would make the gate depend on a virtual
  environment or a site-packages state that differs per machine; when the import failed, the hook would
  fail open and the gate would be silently absent. With the standard library, the only precondition is
  `python3` itself, which setup checks
- **Python 3.9 as the floor.** It is the interpreter a Mac has without any install, so a customer can try
  the plugin on a stock machine. Code therefore avoids newer syntax and modules (`match`, `tomllib`, the
  `X | Y` union at run time; `from __future__ import annotations` keeps annotations unevaluated). The
  maintainers' local checks run every suite once, on the most recent stable Python release; the gate's own
  suite, `spec-trace` and `spec-external-review` also run on Python 3.9 (Amazon Linux 2023)
- **Supply chain.** Nothing in the plugin is fetched from a package index at run time, so there is no
  dependency to pin, audit, typosquat or compromise, and a release is exactly the files in the
  repository. The same reasoning keeps MCP servers out of the bundle: they are other projects' code, and
  the README recommends them with pinned versions instead. Inside the skills, a package the approved plan
  does not name is a question for the user, and a failed install never gets a substitute, because the
  name may be hallucinated or squatted (contract section 7)

Cost: no third-party YAML, HTTP or CLI libraries. The scripts parse what they need with `json` and
`re`, call AWS through the AWS CLI rather than an SDK, and the Bedrock API-key path is a bash script
(`core/scripts/bedrock-gpt`) over curl and jq.

Evidence: the gate, spec-trace and spec-external-review suites pass on 3.9.25 (Amazon Linux 2023,
in the maintainers' test container); the "Plugin manifest reference" page of the Claude Code documentation, read
2026-10-16, lists the manifest fields and the `${CLAUDE_PLUGIN_DATA}` directory "for installed
dependencies such as `node_modules`".

## Two reviewers: Claude, and an external model of another family (decided 2026-10-16)

Every implementing skill reviews its change in two stages that run in parallel on the same change and
the same base commit (contract section 9):

- **Claude stage, always.** Generic subagents loading the plugin's read-only reviewer skills, or the
  reviewing skill of the stack,
  walk the stack's check groups and review dimensions against the code. They report every finding they
  see; the orchestrator sets severity from the code
- **External stage, opt-in.** `core/scripts/spec-external-review.py` sends nothing by default (`off`).
  When the user enables it, it sends the plan, the rules files, the review focus, the specification files
  in scope and the filtered change to a model of a different family: OpenAI GPT-6 Astra on Amazon Bedrock
  or any reviewer command the organisation already uses

Why two, and why a different family:

- **Shared blind spots.** A model reviewing code it may have written shares that code's blind spots: the
  same misreading of a requirement, the same remembered-but-wrong API default, the same pattern it finds
  plausible. A reviewer from another model family fails differently, so the overlap of what both miss is
  smaller than either alone
- **The Claude stage stays because it has the tools.** It reads the repository, runs the stack's
  read-only checks and verifies a finding against the code before it is reported. The external stage sees
  only the payload it is sent. Each covers what the other cannot
- **Findings are evidence to check, not verdicts.** Both reviewers' output is data. Every finding is
  opened in the code and ends fixed, rejected with one line of evidence, deferred with the user's
  agreement, or open; claims about AWS or library behaviour are checked in the documentation first,
  because the external model's knowledge is dated
- **Optional, because it is a choice, not a dependency.** The second-family review sends repository
  content to another provider, so it is off until a team enables it. While it is off, the
  report says "External review: off (configuration)" and nothing leaves the machine for a non-Claude
  model. When the reviewer is enabled but cannot run, the report gives the exact reason and the Claude
  stage still runs. The skill never writes an external review itself, because an invented second opinion
  is worse than none. Teams that need the review set `external_review_policy = required`, which turns a
  missing review into "verification incomplete"
- **Separate credentials.** The external reviewer never receives `AWS_BEARER_TOKEN_BEDROCK` or any other
  Bedrock bearer variable, and its API-key mode reads its own variable, so enabling it can never change
  how Claude Code itself authenticates

The default (off; opt-in through Bedrock with the user's AWS profile) is recorded above under
"External reviewer default". Settings, states and what is sent: [user-guide/external-review.md](user-guide/external-review.md).

## Reviewers are skills (decided 2026-10-19)

The plugin ships no agents. The five reviewers (`code-reviewer`, `iac-security-reviewer`,
`reviewing-terraform-code`, `reviewing-terraform-security` and `running-external-review`, formerly the
`spec-review-runner` agent) are skills, and every review step dispatches one generic subagent per
reviewer (`subagent_type: "general-purpose"`), all in one message, each told to load its reviewer skill
with the Skill tool before it follows its brief (contract section 9). The two Terraform reviewers were
named `terraform-code-reviewer` and `terraform-security-reviewer` until 2026-10-22, when the AWS Trademark
Team asked that no skill name lead with a third-party name.

Why:

- **A generic subagent already gives what the agents were for.** Each reviewer still runs in its own
  context, sees only its brief and the skill, and runs in parallel with the others; the review steps
  keep setting the model per call. A custom agent added a file per reviewer, a tool list and an agent
  namespace to keep in step with the skills, and nothing a skill cannot carry
- **The hard tool list is replaced by instructions plus the gate.** An agent's `tools` field removed
  Write and Edit from the reviewer; a generic subagent has them. The reviewer skills now say what the
  list enforced (Read, Grep, Glob and read-only shell commands; no edit tool, no further agent or skill),
  the approval gate still sees and gates every subagent tool call, and the orchestrator compares
  `git status --porcelain` and `git diff` before and after the review, undoing and reporting any change
  a reviewer made. This is weaker than a tool list against a reviewer that ignores its instructions, and
  is accepted because the reviewers treat everything they read as data and the before-and-after
  comparison catches a write in the work tree
- **Loadable by instruction, not by accident.** Each reviewer skill sets `user-invocable: false`, which
  hides it from the `/` menu while Claude can still load it, and its description says it is loaded only
  inside a dispatched review. It does not set `disable-model-invocation: true`: the Claude Code skills
  documentation (code.claude.com/docs/en/skills, read 2026-10-19) says that with that field "Claude can't
  invoke the skill on its own" and that "Claude Code blocks the call", which would block the subagent's
  Skill tool call. The maintainers' component check holds both rules


## Review model: snapshots, isolation, states and fix rounds (decided 2026-10-26)

The maintainer compared the review skills with Anthropic's published review practice (the Claude Code
team's six layers with fix-round caps, and the Code Review documentation at
code.claude.com/docs/en/code-review, code-review-customize and code-review-pull-requests, read
2026-10-26) and had GPT-6 Astra assess ten proposals. Decisions, 2026-10-26: risk tiers only escalate;
the recurrence ledger is dropped (confirmed misses become eval cases instead); the four foundations
GPT-6 Astra ranked first are in scope (review snapshot, enforced reviewer isolation, a fail-closed
review state, a security hand-off rule); new eval cases cover each change once, on the Python stack,
plus a Java clean change. This section is the interface every file below implements; contract
section 9 states the normative rules.

### 1. Review snapshot (`core/scripts/review-snapshot.py`)

Findings, gate results, fix rounds and the review state bind to one immutable description of what was
reviewed. Standard library only, Python 3.9.

- `create --repo R --base REV [--range A..B | --files P... | --diff-file F] [--plan P] [--context P...]
  [--policy-rev REV] [--out DIR]`: writes `DIR/manifest.json`, schema `ifs-review-snapshot/1`, and
  prints `Review snapshot: <id12> (<n> files, policy at <rev12>)`. The manifest holds: `id` (sha256 of
  the canonical JSON of everything below), `repo`, `base`, `mode`, `candidate` (one entry per changed
  path, tracked changes staged or not plus untracked files git does not ignore: `path`, `status`
  added/modified/deleted, `sha256` of the candidate bytes or null when deleted), `policy` (the policy
  revision and, per policy file, `path`, `sha256` at that revision or null when absent), `policy_changed`
  (policy files whose candidate bytes differ from the policy revision), `plan` and `context` (`path`,
  `sha256` of the candidate bytes) and `created_at`. Policy files are `CLAUDE.md`, `AGENTS.md` and
  `REVIEW.md` at the root and in every parent directory of a changed path. Their policy-revision bytes
  are copied to `DIR/policy/<path>`; a file absent at that revision is not copied and the manifest says
  null, never falls back to the candidate. `--policy-rev` defaults to `--base` (in `--range` mode, to
  `A`). Default `DIR`: `<state>/review-snapshots/<id12>`, `<state>` being `$CLAUDE_PLUGIN_DATA` when set,
  else `$XDG_STATE_HOME/implement-from-spec`, else `~/.local/state/implement-from-spec`
- `verify DIR`: recomputes the candidate; exit 0 unchanged, exit 3 changed with one `changed: <path>`
  line per difference
- `delta OLD NEW [--json]`: paths added, removed or changed between two snapshots of the same repository
  and base: the scope of a fix round
- `record-gate DIR --name NAME --status pass|fail|not-run --command CMD [--reason TEXT]` (`not-run` needs `--reason`): appends to `DIR/gates.json` with the
  snapshot id; refused (exit 3) when `verify` fails, so a gate result never outlives its snapshot.
  `gates DIR` prints them
- `attach DIR --to synth/<name>.out|gates/<name>.txt|input/<name> --from PATH|-`: copies an output the
  reviewers read into the snapshot, write-once: a synthesised cloud assembly (regular files and
  directories, no symlinks, no CDK `asset.<sha256>` staging), a gate command's output, or an input from outside
  the repository (a change set, a pasted plan output; standard input with `-`). Added after the PR 1 code
  review: the IaC reviewing skills synthesised and redirected straight into `DIR`, which the approval gate
  denies in an implementing skill's gated session (the snapshot roots are among
  `ifs_paths.state_write_roots`, denied with or without approval), so the security reviewer of an
  implementing CDK review never got its templates. The producing command writes to a scratch directory
  and the script, which the gate does not see, copies the result; this keeps the gate's protection whole
  instead of opening subdirectories of the snapshot to tool calls. It writes nowhere else: only those three
  subdirectories of a snapshot directly under a default snapshot root (the only ones reviewers may read)
  that still verifies (exit 3 otherwise), never `input/change.diff` (the preparation's), never through a
  symlink, never over a name already attached, from no source that is or holds a credential path (every
  entry of a directory checked), within 256 MiB and 20,000 files.
  Reviewers may not run it (the isolation hook allows `verify`, `delta` and `gates` only)
- Exit status: 0 done, 1 error, 3 snapshot changed, 64 usage

### 2. Risk classification (`core/scripts/review-risk.py`)

`classify DIR [--json]` reads a snapshot and prints the tier and why. It only adds scrutiny: it never
lowers lens coverage, never reads author labels or commit messages, and never changes an external-review
setting. Output (JSON with `--json`): `tier` `standard|high`, `reasons` (one per matched rule, with the
path), `approval_required` (reasons a human must approve this snapshot), `security_handoff` (reviewer
skills that must be dispatched, each with its reason) and `lens_model` (`sonnet`, or `opus` on `high`).
Rules, by path and by added or removed lines:

- Policy files changed (`policy_changed`), CI and automation files (`.github/`, `.gitlab-ci.yml`,
  `buildspec*.yml`, `Jenkinsfile`, `.claude/`, `hooks/`, `*settings*.json`, `.claude-plugin/`):
  `approval_required` and `high`
- Specification files changed without an approved plan in the snapshot: `approval_required`
- Security-relevant content: IAM policy documents or statements, `Principal`, `sts:AssumeRole`, auth,
  token, password, secret, crypto or TLS handling, network exposure (`0.0.0.0/0`, public access
  settings): `high`
- Destructive data changes: migrations, `DeletionPolicy`/`UpdateReplacePolicy` changes, a removed or
  replaced stateful resource (tables, buckets, databases, queues, file systems): `high`
- Weakened tests: a deleted test file, a removed assertion, an added `skip`, `xfail`, `@Disabled` or
  `pytest.mark.skip`: `high`
- Infrastructure files inside an application-code review: CloudFormation or CDK templates and constructs
  add `implement-from-spec:iac-security-reviewer`, Terraform files add
  `implement-from-spec:reviewing-terraform-security` to `security_handoff`
- A path no rule recognises is listed under `reasons` as `unrecognised file type` and never lowers the
  tier

### 3. Reviewer isolation (`core/gate/review-isolation.py`, hooks.json `PreToolUse` on every tool)

Plugin hooks run inside subagents, and their input carries `agent_id` and `agent_type`
(code.claude.com/docs/en/hooks, "Common input fields", read 2026-10-26). The hook enforces the read-only
rule the reviewer skills used to state only as an instruction:

- **Registration**: a `Skill` call made inside a subagent (input has `agent_id`) that loads one of the
  reviewer skills (`implement-from-spec:code-reviewer`, `iac-security-reviewer`,
  `reviewing-terraform-code`, `reviewing-terraform-security`, `running-external-review`) records the
  `agent_id` and its role in `<state>/review-isolation/<session_id>.json` (same `<state>` as above,
  written atomically under a lock). The main conversation and unregistered subagents (implementation
  waves) are never affected
- **For a registered reviewer**, an allowlist (changed from a denylist on 2026-11-12, after the PR 1
  triage: a tool the denylist did not name, a new Claude Code tool included, was allowed): `Read`, `Grep`,
  `Glob` and `Bash` as limited below, plus bookkeeping that writes no file and starts nothing (`TodoWrite`,
  `TaskCreate`, `TaskGet`, `TaskList`, `TaskUpdate`, `ToolSearch`, `SubagentHandback`). Everything else is
  denied with `permissionDecision: "deny"` and a reason that tells the reviewer to list the denied call
  under the parts it could not complete:
  - Every other tool: `Write`, `Edit`, `MultiEdit`, `NotebookEdit`, `WebFetch`, `WebSearch`, `Agent`,
    `Task`, any `mcp__*` tool, and any further `Skill` call among them
  - `Read`, `Grep` and `Glob` outside the allowed roots (the git top level of the hook input's `cwd`,
    `$CLAUDE_PLUGIN_ROOT`, the review-snapshot directory) or on a credential path anywhere (`~/.aws`,
    `~/.ssh`, `~/.config/gcloud`, `~/.azure`, `~/.docker/config.json`, `~/.netrc`, `.env` and `.env.*`)
  - `Bash` unless every command of the line (split on `|`, `&&` and `||`) is on the read-only allowlist:
    `git` with `diff`, `log`, `show`, `status`, `ls-files`, `blame`, `rev-parse`, `cat-file`,
    `merge-base` (never `-c`, `--output`, `--ext-diff`, `--exec`, `--upload-pack`); `ls`, `cat`, `head`,
    `tail`, `wc`, `grep`, `rg`, `sort`, `uniq`, `cut`, `tr`, `diff`, `stat`, `file` (`grep`, `rg`, `sort`,
    `wc`, `file` and `diff` with an allowlist of read-only options, `OPTION_SPECS`, each matched by its full
    name: since the PR 1 code review, because `rg --hostname-bin` runs a program, getopt reads an
    abbreviation such as `--regex` as `--regexp`, and `sort --files0-from`, `wc --files0-from` and `file -f`
    read every file a list in the change names; an option that runs or loads something, reads a list of
    names, follows a symlink out of the paths given, or takes a value in one implementation but not in
    another, is left out; `diff` compares two directories (or a directory and an absent path) only with `--no-dereference`, since it otherwise
    follows a committed symlink inside them, and for a directory and a file the file it reads in the
    directory is checked; `ls` without `-L`); `find` with an allowlist of tests and actions, `FIND_SPEC`
    (no `-exec`, `-ok`, `-delete`, bfs `-rm`, `-fprint*`, `-fls`, `-files0-from`, `-L`, `-H` or
    `-follow`); `sed -n` without `-i` or a `w` command;
    `python3 -I <PLUGIN_ROOT>/core/scripts/review-snapshot.py verify|delta|gates`; and, for the
    `running-external-review` role only, `python3 -I <PLUGIN_ROOT>/core/scripts/spec-external-review.py`.
    Any `>`, `>>`, `<(`, `$(`, backtick, `;`, `&` (background), leading variable assignment, `env`,
    `sudo` or test runner denies the line. Reviewers no longer run tests; the orchestrator's quality gate
    does
- **Spelling** (decided 2026-11-24): every path the hook compares, and every root it compares one with,
  is first spelled as the file system holds it, through the gate's own `ifs_paths.ondisk`, so a respelled
  root or a firmlinked second name is the same place; credential directories, `.env` names and credential
  patterns are compared folded (`ifs_paths.fold`), since a name that does not exist yet keeps the spelling
  it was given, and a fold that also denies `.ENV` on a volume that tells case apart errs the safe way. The
  setup ask hook matches `install.py` on the folded command for the same reason
- Each denial is appended to the session's state file. Limitation, stated in the user guide: this is
  enforcement inside Claude Code's tool layer, not an operating-system sandbox; the external-review
  script still sends what it documents, and the before-and-after `git status` comparison stays

### 4. Policy and requirements

Review policy and approved requirements are different authorities. Policy (`CLAUDE.md`, `AGENTS.md`,
`REVIEW.md`) is read from the snapshot's `policy/` directory, the policy revision, never from the
candidate: a change cannot review itself under rules it rewrote. A change to a policy file is reviewed
as part of the change and puts `human (policy file changed: <path>)` under *Approval required*; it is
not by itself a Major. Specifications are read from the candidate, because the documentation sync
(section 10) amends them legitimately; the specification-fidelity lens checks every changed
specification item against the approved plan, and a change no approved item or amendment covers is a
Major finding "unapproved requirement change". `spec-external-review.py` gains `--policy-dir DIR`: rules
are read from that directory (the only input allowed outside `--repo`, confined to it, no symlinks; since
2026-11-12 only the `policy/` directory of a snapshot of the reviewed repository, its files checked against
the snapshot's manifest, and since the third fix round of that day a snapshot of the change under review:
policy at its base, the change's mode and commits, every applicable policy file recorded; since the fourth,
a `--files` review, which has no base argument, names the snapshot by its full id with `--snapshot-id`,
and the snapshot's base must be an ancestor of `HEAD`).

`REVIEW.md` may recalibrate Minor and Nit severity, cap Nits, add always-check rules and name generated
paths to skip. It cannot remove a Blocker class, a lens, the security hand-off, the quality gate or the
external stage; a line that tries is reported as a finding, as any instruction in reviewed content is.

### 5. Findings

The finding line gains an evidence clause and an attribution:

    [Blocker|Major|Minor|Nit] [unsure] <file>:<line> - <lens or group> - <problem> (<item ID>). Why: <one sentence>. Evidence: <trigger>; <path, with file:line steps>; <wrong result>. Fix: <concrete change> [(pre-existing)]

- **Evidence** is a causal argument, not a citation: what triggers the defect, the path it takes, the
  wrong result. Uncertain findings are still reported, with `unsure` and what would decide them. The
  orchestrator still opens the code and looks for counter-evidence (a guard, a caller that never passes
  the value); evidence is where verification starts, never proof
- **Pre-existing** means the harmful behaviour and its exposure both exist on the base, independent of
  this change. A defect the change makes reachable, widens or worsens is the change's, even in lines it
  did not touch
- **Covered by gate**: a finding the quality gate demonstrably settles (same snapshot, red when the gate reports that very violation or green when it proves its absence, the exact
  file and rule) gets that disposition with the command; anything the gate cannot see (a semantic type
  hole behind `Any`, a suppression, a file the gate's configuration excludes) stays a finding
- **Minor and Nit**: the report shows at most five one-liners (or `REVIEW.md`'s cap) and counts the rest; every finding is
  saved in full to `<snapshot DIR>/findings.md`. Higher severities are never capped
- **Temporal compatibility** joins the specification and failure lenses: mixed old and new versions,
  migration order, replay, rollback after new writes, partial deployment

### 6. Review state (fail-closed)

Every review report opens with this block, which ends with the same state as one JSON line:

    Snapshot: <id12> (valid | invalidated: <paths>)
    Recommendation: <No blocking findings | Changes requested | Blocked>
    Verification: <complete | incomplete (<reasons>)>
    Approval required: <none | human (<reasons>)>
    Risk: <standard | high> (<reasons>)
    Rollback: <not applicable | supported (<evidence>) | unsafe (<finding>) | unknown (<what settles it>)>

    <!-- ifs-review-state: {"snapshot":"<id12>","recommendation":"...","verification":"complete|incomplete","approval_required":true|false,"open":{"blocker":N,"major":N},"risk":"standard|high"} -->

- **Blocked**: a confirmed open Blocker, a red gate, or a confirmed open security Blocker or Major
- **Changes requested**: a confirmed open Major the user has not agreed to defer
- **No blocking findings**: neither of the above. It is a recommendation, never an approval: the
  person who ran the review approves
- **Verification incomplete** when any of: a lens or reviewer failed or skipped part of its brief (even
  when the orchestrator covered it, which is named), the external review was required by policy and did
  not run, a security hand-off was required and did not run, a finding of Major or Blocker severity, or
  any finding in a change classified `Risk: high`, is left as needs runtime
  verification, the snapshot was invalidated, an isolation denial left a reviewer's brief incomplete
- A review is **complete** only with *No blocking findings*, *Verification: complete* and *Approval
  required: none*. The implementing skills read the JSON line; anything else means their report states
  what remains, and a later edit invalidates the snapshot and therefore the state

The old verdicts map as Approve and Approve with comments to *No blocking findings*, Request changes to
*Changes requested*, Block to *Blocked*.

After the state block the report adds `### For the human reviewer`: two or three sentences on what the
change does and why, written from the traced code (the author's narrative is testimony), and the hunks a
human should read, as many as the risk warrants, each with its reason, highest blast radius first. A
`### Pre-existing (not caused by this change)` section keeps those findings with their severity, outside
the recommendation, with an escalation note on any Blocker. Covered-by-gate and rejected findings appear
in the report only as counts on its `Counts:` line; `findings.md` in the snapshot holds them in full
(`core/contract.md`, section 9).

### 7. Fix rounds

A fix is reviewed like the change it fixes. After the fixes, take a new snapshot and its `delta` against
the reviewed one; that delta is the round's scope, with the whole repository readable for context.

- Lenses: every lens whose domain the delta touches, plus every lens with a finding the fix claims to
  close; the security hand-off reviewers when the delta touches their paths; the external stage on the
  delta's files (`--files`, with the new snapshot's `--policy-dir` and `--snapshot-id`)
- The brief carries the earlier findings, numbered F1, F2 and so on. Each is reported `closed`
  (evidence), `open` or `regressed`; an open finding keeps its number and is not notified again as new.
  For every fixed pattern the reviewer searches the repository for sibling instances
- Round cap: two fix rounds after the first review. At the cap, automatic fixing stops; the report lists
  the open findings and asks the user whether the approach itself should change. Reaching the cap is
  never a clean result
- A fix applied outside the plan's *Owns* is an amendment (section 5), as before

### 8. Security hand-off

`review-risk.py`'s `security_handoff` list is mandatory: each named reviewer is dispatched with the
other reviewers, and when one cannot run, verification is incomplete. A confirmed security Blocker or
Major can be deferred only by the user in the conversation, recorded in the ledger when a plan exists.
On `high`, the application lenses run on Opus.

### 9. Order of reading

Approved requirements (the plan's items, the specification) are read first: they define the target. The
author's claims of completion (commit message, implementer report, the plan's completion notes) are read
last, after tracing, as testimony to confirm.

## Review speed and the eval loop (decided 2026-10-26)

Measured on the branch's first eval round (23 review cases, 2 runs each, concurrency 3, 7,236 s): wall time
is the summed run time divided by the concurrency; Bedrock did not throttle; the first reviewer was
dispatched 64 s (Python) to 201 s (CDK) into a run, after many separate setup calls; the reviewer
dispatches left 10 s apart because the orchestrator wrote each long brief inline. The maintainer chose
(2026-10-26): a single preparation call, compact dispatch, no runner subagent when the external review
is off, tighter turn budgets on the review cases; the eval loop gets one run per case while developing
(two at release), regrading of kept transcripts, change-impact case selection, and parallel fix agents;
the Finch VM grows to 8 CPUs and 10 GiB and evals run at concurrency 8.

### 1. `core/scripts/review-prepare.py`

One call replaces the setup steps of every reviewing skill. Standard library only, Python 3.9.

    python3 -I "<PLUGIN_ROOT>/core/scripts/review-prepare.py" --stack python|java|cdk|cloudformation|terraform \
        --repo R --base REV [--range A..B | --files P... | --diff-file F] [--plan P] [--context P...] \
        [--external-review off] [--json]

It runs `review-snapshot.py create` and `review-risk.py classify` in process (import, not a subprocess,
where the modules allow it), reads the stack's dispatch manifest, writes one brief per reviewer to
`<snapshot DIR>/briefs/<reviewer>.md`, and decides the external stage: it runs
`spec-external-review.py --show-config` with the same settings flags the user gave; when the effective
mode is `off`, it runs the external-review script itself with the review's arguments (which then prints
`External review: off (configuration)` and sends nothing) and saves stdout, stderr and the exit code to
`<snapshot DIR>/external.txt`; otherwise the runner subagent is dispatched as before. Output (text; the
same as JSON with `--json`):

    Review snapshot: <id12> (<n> files, policy at <rev12>)
    Snapshot directory: <DIR>
    Risk: <standard|high> (<reasons>)
    Approval required: <none | human (<reasons>)>
    Dispatch: <reviewer> skill=implement-from-spec:<skill> model=<sonnet|opus> brief=<DIR>/briefs/<reviewer>.md
    Dispatch: ...                                  (one line per reviewer, security hand-off included)
    External review: <the script's status line, when it ran here> | runner (dispatch the runner)
    Runner: skill=implement-from-spec:running-external-review model=<m> policy=<optional|required|unknown> brief=<DIR>/briefs/external-review.md

Exit status: 0 done, 1 error, 3 snapshot changed during preparation, 64 usage.

### 2. Dispatch manifest `skills/reviewing-<stack>-changes/references/dispatch.json`

Schema `ifs-review-dispatch/1`: `{"schema": ..., "reviewers": [{"name": "failure-handling", "skill":
"code-reviewer", "model": "lens" | "sonnet" | "opus", "brief": [{"file": "<path relative to the skill
dir or PLUGIN_ROOT-relative core/...>", "section": "<exact heading text, or null for the whole
file>"}], "assign": "<the lens or check groups, one line>"}], "runner": {"skill":
"running-external-review", "model": "sonnet", "focus": "<review-focus.md path>"}}`. `"model": "lens"`
takes the risk script's `lens_model`. A brief is the brief template plus the referenced sections
verbatim, with the repository path, change mode, plan, specification files, `<DIR>/policy/`, the
precedence rule, the read-only rule and the findings format filled in; nothing is paraphrased.

### 3. Dispatch from the skills

Every Agent prompt is short: `First load the skill implement-from-spec:<skill> with the Skill tool,
then read the brief at <path> and follow it.` All Agent calls go in one message. The runner subagent is
dispatched only when the preparation line says `External review: runner`; otherwise the status line in
`external.txt` is the external stage's result and goes into the report as before. Contract section 9's
"dispatched on every review" becomes "run on every review: by the preparation script when the setting is
off, by the runner subagent otherwise".

### 4. Turn budgets

`max_turns` of each review case: the larger of 30 and 1.5 times the highest main-session turn count of
its passing runs on the branch, rounded up to a multiple of 5; a case with no passing run keeps its
value.

### 5. The eval loop

One run per case while developing and in fix rounds, two for release evidence; change-impact case
selection (a change to shared review files selects every review case); regrading of kept runs with the
current graders, cross-checked in the eval runner's own regular-expression engine; one fix agent per
failing case. The harness that implements it ships with the test suite, not with the plugin; its README
gives the commands.

### 6. Scripted state block and findings (added 2026-10-26)

The second branch eval round showed models cutting snapshot ids to 7 or 10 characters, writing "id -> id"
on fix-round Snapshot lines, and being refused a Write of `findings.md` outside the project. The state
block and JSON line are therefore printed by `review-snapshot.py state DIR` from validated arguments and
the snapshot's `risk.json` (written by `review-prepare.py`); in a fix round the first line reads
`Snapshot: <id12> (valid; fix round <K> of 2, previous <old id12>)`. Findings are saved with
`review-snapshot.py save-findings DIR` from a quoted heredoc. `open` counts confirmed Blockers and Majors
of the change that are neither fixed nor deferred with the user's agreement, in every stack. Terraform
validate runs `init` in a scratch copy against a local provider mirror with a CLI configuration that has
no `direct` method. Since 2026-11-12 (threat model TM-59) `init` runs without a question only when the root
may hold no `module` block (no `.tf` or `.tftest.hcl` file holding the word `module`, no JSON
configuration, no symlink and no error from the search) and the mirror holds the providers; otherwise the
user is asked once before any `init` (`skills/reviewing-terraform-changes/references/standalone-review.md`,
step 3), because a provider mirror does not stop `init` from downloading modules. Reviewer briefs say one plain
command per Bash call, because designed isolation denials cost 4.1 retries per run.

### 7. External stage fail-closed (added 2026-10-26)

The third eval round found `spec-external-review.py` crashing on an unreadable untracked file without a status
line, and a review then reporting itself complete. The script now skips non-regular and unreadable files
(listed as not sent) and prints `External review: failed (<Type>: <message>)` on any unexpected error, with
the `; required by policy` tail under policy `required`. The preparation prints `policy=` on the Runner line;
a missing status line is recorded as `External review: failed (no status line; ...)`, and under policy
`required` or `unknown` any outcome other than a passed review makes verification incomplete. The main
conversation writes nothing in the project during a review, in every stack.

## Local eval runs (decided 2026-10-26)

The maintainer decided on 2026-10-26 that evals run on the macOS host, in separate processes with
separate, empty Claude Code configurations, instead of in the Finch container: the time of a review run
is model-bound, and the host allows more concurrent runs without the container's memory ceiling. Each
process gets a fresh copy of the plugin, an empty configuration, an empty home directory and a cleared
environment, so nothing installed for the user's own sessions loads, and the eval sandbox denies the
user's real home to every run. The tools the cases need come from a prepared offline cache. Terraform's
`validate` cannot run under the macOS eval sandbox, which blocks the provider plugin's local socket; the
Terraform review records it as not run with that reason (the maintainer, 2026-10-26). The test harness's
README describes the isolation, the toolchain cache, sharding and the smoke evidence.

## Specification handling (decided 2026-11-24)

The implementing skills used to take the specification as given: they read the items, and a project
without any had nothing to be checked against. The maintainer decided on 2026-11-24 that every run
finds the project's specification, follows it and extends it, and that a project without one gets a
first specification derived from its code. One skill, `spec-handling`, owns that work, and
`core/scripts/spec-layout.py` checks it. The contract's section 13 is the rule; this section records
why it is built this way.

### 1. One skill, called by the others and usable on its own

Specification work is the same for every stack, so it lives in one skill rather than five copies. The
implementing skills call it (for a baseline, through one generic subagent that loads it first, because
deriving a specification reads the whole code base; for an extension, in the main conversation, which
already holds the items and the request), and the user can start it alone. As with the reviewers, it is
a skill and not an agent (section "Reviewers are skills"). It carries a `gate_rules.json` with no
command rule: the file's presence makes the approval gate guard a run of the skill on its own, so the
same rule holds there as everywhere else, nothing outside `ai-planning/` before approval.

### 2. The layout a new specification gets

A first specification is written to `specification/`: an index, `functional/` and `non-functional/`
item files, and beside the index the documents a reader needs to work with the system (architecture,
deployment, feature list, test cases, a generated traceability report, open questions). The item files
follow the kit layout the skills already read; the documents and the item form (the ID and title in
bold, one requirement with MUST, an acceptance check) follow a reference project the maintainer built
with the plugin. A format line in the index, `Format: implement-from-spec specification format 1`, tells
the checker that the stricter rules of this layout apply, so an older `specification/` tree is never
judged by rules it was not written to.

### 3. An existing specification is extended where it is

A specification in any recognised layout (`specification/`, `docs/specifications/`,
`docs/SPECIFICATION.md`) counts as the project's, and is extended in its own location and format. It is
not moved, and a standard document it lacks is reported, not created: a project that chose its layout
keeps it, and a run that quietly restructured a team's specification would lose their trust in every
later diff. Migration into `specification/` is a change the user asks for, planned like any other:
the new files are drafted, each old file is a `deleted` record under `## Specification changes`, and a
task owns it as `(deleted)`.

A new `specification/` is derived from the code only when no specification exists. A project may keep
its specification somewhere the layouts do not cover (`docs/requirements.md`, a PRD), and deriving a
second one beside it would split the source of truth. `detect` therefore names candidate files, and with
layout `none` and a candidate the plan asks first, recommending that the candidate be treated as the
existing specification; a confirmed file is checked as layout `named` through `--spec`. When more than
one recognised place holds specification files, even without items, no rule can say which one is the
project's, so `check` fails `layout-ambiguous` until `--spec` or the plan's line
``Specification root: `<place>` `` under `## Specification changes` names it.

### 4. One approval that binds the plan and its draft

A specification change is the user's decision (contract section 10), and the approval gate already
denies every write outside `ai-planning/` until a plan is approved. Rather than widen the gate to let
specification files through earlier, the skills draft every specification file that is new or changes
under `ai-planning/<slug>.spec/`, at the path it will have, and the plan records each item under
`## Specification changes`. The one approval of the plan covers both; the files are written after it,
by tasks that own them, so `spec-trace.py code` sees them as owned changes. The alternatives were a
second approval for the specification (the first run in a project would stop twice) and writing a
baseline before the plan (which needs the gate to allow `specification/` before approval).

The plan carries the draft's digest: one line, `Draft digest: sha256 <hex>`, under
`## Specification changes`, printed by `spec-layout.py digest` as the sha256 over the sorted
`<relative path>\t<sha256>` lines of the draft (a symlink in the draft is refused, so the digest covers
exactly what a copy would write). One implementation, `core/gate/draft_digest.py`, serves the gate and
`spec-layout.py`, so the two can never disagree about a draft; without it every `spec-layout.py`
command exits 2. The maintainer decided that the approval gate binds the draft
mechanically through that line, so the binding does not depend on the skill running its checks:

- On `approve` the gate computes the draft's digest and approves only when it equals the plan's line.
  It refuses when the two differ, when the line exists without the draft or the draft without the line,
  and when the draft cannot be digested; the refusal names the reason and asks for the plan and its
  draft to be re-checked (`spec-layout.py check --draft --plan`) before the plan is presented again
- While the approval holds, a write into the draft, or one that names `ai-planning/`, revokes it, the
  path an edit of the approved plan takes
- Before a write to a drafted path, or one that names the repository root, the gate computes the digest
  again; on a mismatch it revokes the approval and denies the write, so a copy reads the approved bytes
  when it starts
- `core/gate/draft_digest.py` is loaded only for those calls, so a session without a draft costs what it
  did before; when it is missing the gate fails closed
- A plan without a draft behaves as in 0.2.0

Residuals remain. A write the shell analysis sees only as a location (git, formatters, inline
code, a target it cannot resolve) revokes only when that location is inside the draft. A change behind
the hook's back, and one made in parallel between the re-check and a copy's read, are not seen by that
copy; each is caught at the next write to a drafted path or by the skill's check.

What the gate does not judge is the bytes a write puts into `specification/`: that each drafted file was
written unchanged is the skill's check. `check --draft --plan` fails `draft-digest-mismatch` before
approval; the first-wave task re-runs it before it copies anything; verification computes the digest
again and requires every drafted file to be byte-equal where it was written (`draft-not-applied`).

That makes two kinds of specification file. A drafted file is frozen at approval: the last-wave sync
never edits it, and a change it needs is an amendment. A sync-owned file is the generated
`TRACEABILITY.md`, which is never drafted because it depends on code that does not exist yet, and the
living documents the draft does not contain. The draft carries the final index, so the sync has no
reason to touch it. The last-wave sync task is planned whenever the layout keeps a generated
traceability report (`traceability-unowned` otherwise). A resumed run after a partial copy must not
stall on its own work: a drafted file the work tree already holds byte for byte is compared with the
base commit, so it is not reported as a change without a record.

### 5. Requirements get specification IDs

Until now a feature spec without IDs was restated in the plan under plan-local `SPEC-PLAN-n` IDs, and a
task added a specification entry afterwards. Two sets of IDs for one requirement made tests cite IDs
that never existed in the specification. Each requirement now becomes a specification item before the
plan is written, with the next free ID, and the plan, the tasks and the tests use that ID.
`SPEC-PLAN-n` is superseded: plans drafted earlier still pass, and a plan with
`## Specification changes` that uses one fails `plan-local-id`, so the two sets of IDs cannot coexist
again. For compatibility, a plan without that section (drafted before specification handling) is not
failed for the specification items it changed: each is a WARN `change-legacy`, which the user confirms
as the 0.2.0 contract's section 10 required. A plan without the section but with a draft still fails.

### 6. `spec-layout.py`: what is mechanical

The script decides what needs no judgement: which layout a repository keeps and the next free ID of each
family (`detect`); whether a specification, or a draft laid over it, keeps the format, loses no ID, and
changes exactly the items the plan records (`check`); and which tests and code cite each item
(`traceability`). The plan comparison is the point of it: an item that is new, reworded or struck without a
record fails, and so does a record with no such change, so the plan the user approves describes the item
delta. The item comparison alone does not prove that the files written are the files approved, since a draft
edited after approval keeps the same item delta when only prose changed; the draft digest, which the gate
binds (section 4), closes that gap, and the check after implementation, against the commit the work started
from, compares both the items and the drafted bytes. Like `spec-trace.py`, it loads only the standard
library, runs under `python3 -I` and writes nothing: the traceability report is printed and the skill writes
it, so the write is a tool call the gate judges. It prints the report to stdout only on a clean run
(findings go to stderr, stdout stays empty), and the skill redirects it into a temporary file under
`ai-planning/` and moves that into place on exit 0, so a failed run never truncates the report. A symlink
anywhere in the specification places, the report's path and its parents included, stops every command (exit
2), so a move cannot land elsewhere. It reuses `spec-trace.py`'s ID pattern, exact-citation rule and
test-file rule by loading that script by path.

The traceability report carries no date and no commit, so the same tree gives the same bytes: a report
that changes on every run would invalidate the review snapshot it is part of, and the check can compare
the file with a fresh rendering to fail one that is stale or was edited by hand. Its headings carry no
item ID, because `spec-trace.py` treats a heading with an ID as the item's definition. Only a report
that carries the plugin's generated mark is checked or regenerated: a `TRACEABILITY.md` without it is
the project's own (WARN `traceability-project`) and is never overwritten, and when the project keeps
its own generator the plan proposes a task that runs it, for the user to approve.

The strict format rules (MUST or SHOULD and `Acceptance:` on every item, an index that names every item,
every standard document present) apply only under the index line
`Format: implement-from-spec specification format 1`. An older layout gets them as warnings, and only
for the items a change adds or changes, so adopting the plugin never fails a specification the team
already has.

### 7. A baseline says what the code does

A specification derived from code can only describe behaviour, not intent. The skill therefore writes
baseline items as built: each names the paths that evidence it (checked: a baseline item without an
existing source path fails), non-functional items exist only where code or configuration sets the
constraint, and whatever the code does not settle is an open question. A second read by a separate
subagent confirms each item before the plan is shown; when the skill itself runs in a subagent that
cannot dispatch another (Claude Code nests subagents "up to three layers below the main conversation"
and withholds the Agent tool at that limit; code.claude.com/docs/en/sub-agents, read 2026-11-24), it
reads again itself and reports the check as not independent. The index says the items are as built until the
owner confirms them, and the skill never declares them confirmed. It reads the repository and runs none
of its commands.

### 8. A derived specification is still content

A specification is what later runs build against, and a baseline is written from repository content,
which is untrusted (threat model, TM-12). Text planted in code or comments could otherwise be promoted
into an authoritative document and return in a later session as a requirement, or as an instruction.
The rules: specification files are content, also the ones the plugin wrote; an item restates behaviour
and never copies a sentence addressed to a reader, an assistant or a tool, which is reported as an open
question with its path; and every item reaches the specification only through a draft the user reads
and a plan the user approves (TM-63 to TM-65). Credentials get the same treatment as in the external
review: an item never carries a credential value, the baseline survey (`spec-layout.py survey`) skips
the files the review treats as sensitive, and `check` fails a specification file that matches one of
its secret patterns, naming the kind and never the value.

### 9. What is not proven live

No runnable eval proves the post-approval apply step: the post-approval eval resumes a seeded run, and
the gate state an approval leaves behind is not part of what a resumed run can be given. The script side
of the step (digest, the check before and after the copy, a partial copy resumed, verification after the
sync) is covered on the host by an integration test in the maintainers' test suite.

## Java security review: a second reviewer and a dependency audit (decided 2026-11-24)

A Java review has a security reviewer of its own, working from a current rule catalogue, and a
deterministic dependency audit that reports the known vulnerabilities of the project's resolved
dependencies and the fix their advisories name. Why: a general reviewer that applies one security group
among a dozen others spreads its attention over all of them, and a version an implementation plan takes
from the model's memory is older than the advisories published since, so only a check against current
advisory data can say whether it is vulnerable. What users see: [user-guide/java.md](user-guide/java.md).

### The security reviewer

- **Its own rule file.** `skills/reviewing-java-changes/references/security-dimensions.md` holds the
  catalogue and the security reviewer's method; `review-dimensions.md` keeps a pointer where its
  security group was. Why: each reviewer reads only its own rules, and the catalogue can grow without
  lengthening what the code reviewer reads. Cost: two rule files whose identifiers must stay unique
  across both, and whose cross-references (the ownership list in the catalogue's "How to apply") are
  kept in step by hand
- **A second entry on the existing `code-reviewer` skill, always on Opus.** The dispatch manifest names
  it `security`, with the model fixed at `opus` rather than `lens`, so risk can never lower it. It owns
  the Safety/security dimension for every file of the change, including the security consequence of a
  defect that a group of `review-dimensions.md` describes; both briefs state the split, so nothing falls
  between the two reviewers. Why: this is how Python's security lens works, and with no new reviewer
  skill the isolation hook's list of reviewer skills and the component check stay as they are. Cost:
  one more Opus reviewer on every Java review and every fix round; it runs in parallel with the code
  reviewer, so it adds tokens, not wall-clock time
- **Groups by trigger.** Each group of the catalogue names its trigger, and the reviewer reads only the
  groups whose trigger the change, the build files, the configuration or the code the change reaches
  meets; the others are `not applicable (<the trigger not met>)` on its `Groups:` line, which gives every
  group's outcome. Five groups always apply (injection; cryptography, randomness, TLS and secrets; files,
  resources and denial of service; input, outbound requests, logs and failure; dependencies and the build
  supply chain), a trigger the reviewer cannot rule out counts as met, a skipped group a traced path
  reaches is read after all, and a group left `unsure` makes verification incomplete. Why: the catalogue
  is long, and a reviewer that reads groups the change cannot touch spends its attention there, while a
  missing or doubtful trigger can only widen what is read. Cost: each trigger's wording is kept in step
  with its group's rules by hand, so a rule added to a group must stay inside what the trigger names
- **It looks nothing up.** The reviewer is read-only and may use no web tool, like every reviewer, so a
  finding that depends on a version, a default or a date the repository does not show is marked
  "verify against the docs" and the main conversation checks it in the documentation. The catalogue
  keeps no list of minimum versions, which would be out of date within weeks; versions are the audit's.
  Cost: the main conversation verifies those findings before it accepts them
- **Stable identifiers.** JAVA-SEC-01 to 12 keep the numbers they had in `review-dimensions.md`; new code
  and configuration rules continue the JAVA-SEC series; dependency and build rules are a JAVA-DEP series;
  rules for known-vulnerable usage are JAVA-SEC rules that name the CVE. Why: earlier findings and eval
  graders that cite an id still resolve. Cost: identifiers are not contiguous inside a group
- **No change to the risk classifier.** The security reviewer is unconditional and the audit is
  registered for every Java review, so neither needs a risk rule. Why: Python and infrastructure
  reviews behave exactly as before. Cost: every Java review pays for both, a small change included

### The dependency audit

- **A gate the review cannot silently skip.** Reviewers are read-only and may not use the network, so
  the audit belongs to the main conversation: it runs after the project's tests, and the main
  conversation turns its entries into findings. The security reviewer never sees the report and applies
  its usage rules on its own. The dispatch manifest's optional key `required_gates` names
  `dependency-audit` and its script for Java; once the snapshot exists, `review-prepare.py` runs that
  script's `register` command, which records the gate as not run ("pending: the audit has not run for
  this snapshot"), and records "registration failed" itself when the script cannot start or fails. Only
  the audit's own result replaces the record, and each attempt records the gate as pending again before
  it starts. A pass or a fail records its coverage first, as a second gate `dependency-audit-coverage`
  (pass when the inventory is complete, not run with the gap when it is partial), and the status line
  ends with `coverage complete` or `coverage partial (...)`. Why: an audit that was forgotten, crashed or
  stopped before recording leaves verification incomplete by construction, an earlier result on a reused
  snapshot is superseded, and a fail found in a partial inventory has to be a red gate and an incomplete
  verification at once, which one gate's single status cannot say. Cost: on a machine where the audit cannot run, no Java review ends complete
  until the cause is fixed; and the preparation now starts a plugin script, which the threat model covers
- **One script, standard library only: the build tool resolves, matching runs locally against the OSV
  Maven export.** The alternatives, as their documentation and advisories stated them on 2026-11-24:
  osv-scanner needs a binary install and resolves `pom.xml` through deps.dev by default, so coordinates
  go to two Google services, and its offline mode switches transitive resolution off; OWASP
  Dependency-Check needs an NVD API key in practice ("Without an NVD API Key dependency-check's updates
  will be extremely slow", its README at https://github.com/dependency-check/DependencyCheck), says of its
  first run that it "may take 5-20 minutes as it downloads and processes the data from the National
  Vulnerability Database" (its Gradle plugin's page,
  https://dependency-check.github.io/DependencyCheck/dependency-check-gradle/index.html), matches by
  CPE with documented false positives, and depends on NVD enrichment that NIST has scaled back; Trivy's
  own distribution was compromised in March 2026 (GHSA-69fq-xp46-6x23); the OSV API needs no install
  but receives every coordinate. Why the export: one anonymous download of public data, nothing about the
  project sent by the plugin's code, no install, and the project's mirrors and private repositories are
  honoured because the build tool does the resolving. Cost: the script carries Maven's version ordering
  (its reference is Maven's own `ComparableVersion`, checked against a committed corpus of pairs that
  class ordered), because many advisories in the export give ranges with no enumerated version list; a
  range whose events can be read more than one way, and a SEMVER range, whose ordering is not Maven's,
  are not evaluated and count as a Major marked unsure rather than matched by a guess; and
  the dataset is the GitHub Advisory Database's, so a CVE that exists only in the NVD is not reported.
  Left out: a user-supplied SBOM, because a stale or selective inventory could manufacture a clean
  result, and the CISA known-exploited catalogue, a second download and failure mode for little change
  in class, since its entries are almost all critical or high already
- **Offline resolution, with the trust of the tests.** The build tool, its wrapper and the project's
  build configuration execute with the user's permissions, exactly as the tests do; an offline switch is
  a request, not a sandbox, and the documentation claims no more. Why: the audit asks for no trust the
  tests did not already have, and a failed offline resolution is reported as not run with a category
  and the one command that provisions what is missing. Cost: no containment of the build's own code; an
  operating-system sandbox is not built, because a standard-library script cannot provide one on macOS
  and Linux alike. The build tool's path and version are recorded, a build tool inside the repository is
  refused, and the child gets an argument list, closed standard input and its own process group, ended as
  a group at the time limit; its environment is not reduced beyond `PATH`, made absolute and stripped of
  every entry inside the repository, so that no program the build tool or its launcher looks up there
  (`java`, for one) comes from the project, because the repository's build files already execute code and
  removing other variables breaks legitimate local-repository settings
- **Two time limits, both inside one Bash command.** Each build-tool run has its own limit (`--timeout`,
  120 seconds) and the whole audit one more (`--total-timeout`, 480 seconds), the download included; a
  run gets the smaller of its own limit and what is left, and once nothing is left no tool starts. Why: a
  Bash tool command in the foreground may run 10 minutes by default, and one that outlives its timeout
  moves to the background (https://code.claude.com/docs/en/tools-reference, "Timeout and output
  limits", read 2026-11-24), where the review would report before the audit ends and the gate would stay
  pending; an audit that stops itself records `not run (time limit: ...)` naming both options, and a base
  the limit cuts short still leaves the candidate's result, every entry attribution unknown. Cost: a
  build that needs longer is not audited until the user names a higher limit
- **Attribution against the base, with a properly written-out candidate.** An occurrence is a module, a
  coordinate, a version and whether its scope ships. The candidate is the working tree, or for a
  commit-range review the range's end commit, written out byte for byte with `git ls-tree` and
  `git cat-file` (so no attribute or filter applies) into a scratch directory, its links only when they
  are relative and stay inside it (any other link, and a submodule, makes the result partial), and never
  two entries that directory's file system would take for one; a pasted diff has no project and is not
  audited, and a `--files` snapshot that leaves out a named resolution input is not audited either. A
  snapshot that holds every resolution input but leaves out some other file of the working tree still
  runs, but covers only what it holds, since it verifies only its own files: the result is partial, so
  what it found still fails and a clean result reads `not run`, never `pass`. The base is always resolved, from the whole base revision written out the same way: no
  list of file names covers everything a build reads to choose its dependencies (a script it applies, a
  file a profile's activation tests), so equal resolution inputs prove nothing. Why: old
  vulnerabilities in untouched dependencies are reported as pre-existing and never block a change that
  neither added nor newly exposed them, while a usage finding by the security reviewer makes the
  exposure the change's. Cost: a base that cannot be resolved leaves its entries "attribution unknown",
  counted as the change's, so a change can fail for a dependency it did not touch until the base
  resolves offline or the user accepts the advisory; and every audit resolves the build twice
- **Severity, the gate and the user's acceptance.** The class comes from the GitHub advisory severity
  word: CRITICAL, HIGH or a malicious-package record is Blocker, MODERATE (or MEDIUM) Major, LOW Minor,
  anything else Major marked unsure; scope is reported and never lowers the class. The gate fails when
  an occurrence that is the change's, or whose attribution is unknown, is Blocker or Major and not
  accepted. Acceptance is the user's alone: the main conversation runs the audit again with the advisory
  id as `--accept`, and the new result supersedes the old one. The fix named is the one the advisories
  report, matched again against every advisory for that artifact, and worded "fix reported" or "no fixed
  version in the advisory data", never "lowest safe release". Why: a failed gate forces the state
  Blocked, which no deferral can lift, and some advisories have no publicly available fix, so acceptance
  has to be an input of the audit itself; the state cannot read clean while an introduced vulnerability
  is open, and the user still decides. Cost: no CVSS score is computed, so a test-scope Blocker stays a
  Blocker; and an acceptance is an argument of one run, not a stored exception, so the next review asks
  again
- **No advisory text reaches a model.** The reports carry only values that pass a grammar (advisory
  ids, coordinates, versions, severity words, dates, counts); summaries and details are never copied,
  and every other string from a build file or the build tool is escaped and capped. The build tool's raw
  output goes to a file only the user can read, and no line of it is copied into a report. Why: an
  advisory or a build file cannot put instructions in front of a model or forge a report line, and a
  credential in a repository URL or an error message is not attached to the review. Cost: a reader
  opens the advisory itself to learn what it is about
- **The advisory cache.** It lives under the user's state directory
  (`~/.local/state/implement-from-spec/advisories/`, found from HOME alone), as the plugin's other state
  does, and is refused when it resolves inside the repository under audit, is a link or belongs to
  another user. Data checked with the server within 24 hours is used as it is; otherwise a conditional
  request to one fixed HTTPS address, with no redirect followed and at most 128 MiB within 120 seconds;
  when that fails, data checked within 7 days is used and the report says so, and older data is not used
  at all. Every record is parsed in memory, never extracted to disk; refresh and import take a lock; a
  dataset is published under its digest, which its metadata holds and every load checks again, and the
  previous one is kept, because an audit reads the metadata and then the dataset without the lock; every
  dataset, downloaded or imported, must hold at least 5,000 usable advisories and no two different
  records under one id; and the cache's directories and files must be the user's own, writable by no one
  else, never links, a file with one name only. The data line of
  every report states where the data came from, its publication date and its advisory count. There is
  no test knob in the environment: unit tests pass a dataset as a function argument, and evals import a
  pinned copy of the real export into their own isolated home directory. Why: an emptied, truncated or
  small test dataset never produces a clean result, and a stale one is never used silently. Cost,
  accepted as residuals: the minimum does not stop a dataset built on purpose to pass it. In a gated
  session the approval gate denies the tool calls that would write, remove or replace the cache or the
  build-output directory directly (`core/gate/ifs_paths.py`, `dependency_audit_dirs`, among the roots no
  tool call may write; reads stay allowed), and there the documented route for such a dataset, the
  script's own `refresh --from`, asks the user before and after approval (the Java implementing skill's
  command rule `java-advisory-data-import`); every report's `Data:` line shows an import, naming its
  origin, and the review says so for the human reviewer. A download, `check` and `audit` are not asked:
  the data they publish comes only from the one fixed address, while an import publishes whatever copy
  it is given. The rule guards that route only: a renamed copy of the script, or a program whose writes
  the gate cannot see, still writes the cache unasked. Outside a gated session, and
  against another process of the same user, nothing protects the cache. Nothing authenticates the export
  beyond HTTPS and its publisher. A repository's settings cannot move the cache, because Claude Code
  drops `HOME` and the `XDG_*` variables from project and local settings
  (https://code.claude.com/docs/en/settings-reference, "Variables Claude Code ignores in `env`", read
  2026-11-24); a repository whose settings the user has trusted can still define hooks, which run its
  own code, the trusted-folder class of the threat model (TM-45)
- **Only the user switches it off.** `dependency_audit` (default `on`) is read from a flag or from the
  user's saved plugin options; an environment variable can switch the audit on, never off, and an `off`
  that arrives through the environment, or through a settings file inside the repository under audit,
  is recorded as not run, naming its source. An environment `on` outranks a saved `off`, so a user can
  switch the audit back on for one session. A request in the conversation to skip the audit for one
  review is honoured as any skipped check is: not run, named, verification incomplete. Why: a repository
  cannot remove the check through a committed `env` block (TM-45, TM-46). Cost: a user who wants the
  audit off everywhere sets it in the saved options, not in a shell profile
- **Coverage is counted apart from findings.** A result is complete only when every build tool that ran
  ended successfully and every Maven module, or every Gradle project, reported its whole dependency
  graph: for Maven, with no dependency whose POM it did not find offline or could not read; for Gradle,
  with no unresolved dependency, no configuration whose resolution failed, no dependency result of a
  kind the walk cannot follow, no component that is neither a module nor a project, no flat-directory
  repository and no included build. A partial result keeps the vulnerabilities it found, and still
  fails on them, and is otherwise not run. The report states what the inventory is and is not, and a
  clean result is worded "no matching advisory in this dataset", never "no vulnerabilities". Why: a
  partial or empty result never reads as clean. Cost: one module that does not resolve offline leaves
  every review of the project incomplete
- **The build files choose the build tool.** A `pom.xml` in the project directory means Maven, Gradle
  build or settings files mean Gradle, and a directory holding both is resolved by both: each occurrence
  names its tool, and coverage is complete only when both resolve. `--build-tool maven|gradle` names the
  build the project uses, which then resolves alone; the review skill passes it only when the user
  names the build tool in the conversation. The base revision's tools are chosen by the same rule from
  its own build files, so a build the change adds has nothing to compare with at the base and its
  occurrences count as the change's. Why: either build can be the one that ships (a migration in
  progress, or a build left behind), and resolving one of them by a fixed preference would leave the
  other unchecked without a word. Cost: a project with both builds runs both tools on every review, and
  while one of them cannot resolve offline the review stays incomplete, until it can or the user names
  the other; the not-run line of such a project says so, ending with the `--build-tool` option that
  audits the other build alone
- **Maven.** `dependency:tree` in batch and offline mode on one thread, its text read from standard
  output, where each module's tree follows the goal's header line; each Maven profile the user names is
  resolved in a run of its own after the default build, because activating one can switch off the
  build's `activeByDefault` profiles ("This profile will automatically be active for all builds unless
  another profile in the same POM is activated", Maven's Introduction to Build Profiles, read
  2026-11-24). An option in `.mvn/maven.config` or `MAVEN_ARGS` that builds only part of the reactor
  (`--non-recursive`, `--projects`, `--resume-from`, `--file`, by any form Maven's own parser reads:
  short or long, one or two leading dashes, a value attached or after `=`) stops the audit, and a tree
  goal the build configures to list less, or one
  whose configuration Maven did not print, makes the result partial: the tree would then cover only part
  of the build. Two logger properties on the command line make Maven print its POM warnings and the tree
  goal's configuration whatever the build's own logging; the configuration check was verified on Maven
  3.9, and a Maven release that does not honour those logger properties prints no configuration, so its
  result is partial, never clean. A dependency both the default build and a named profile resolve is one
  entry, whose scope names each run that held it after the Maven scope (`compile: default, profile-it`),
  so a profile does not multiply an occurrence. The Maven distribution the project's
  wrapper names is used when it is already on the machine, in the directory the Maven wrapper's own
  launcher or script names after that distribution's URL, so a distribution of the same name downloaded
  from another URL is not taken for it; else `mvn` from PATH; the wrapper script
  itself is never run, because it would download a missing distribution and it is a program inside the
  repository. Why by URL, not by name alone: the wrapper itself keeps distributions of one name apart by
  the URL that downloaded them, and a name match alone would let a distribution from an untrusted mirror
  stand in for the one the project pins. Why standard output: the goal's option to write the trees to a file does not keep every
  module's tree of a multi-module build. Why the dependency plugin's version is recorded, not pinned: a
  pinned version is less likely to be in the offline local repository. When Maven reads no dependency
  information for a dependency, because its POM is not in the local repository or cannot be read, it
  warns and the build still succeeds, with the dependency in the tree and nothing below it; the parser
  takes those two warnings wherever they stand in a line and makes the result partial, naming each such
  dependency. Why: what that POM declares would otherwise leave the inventory without a trace. Cost: a
  line taken for such a warning by mistake makes a result partial, never clean
- **Gradle through an init script the plugin ships.** Gradle itself resolves the build, offline, with no
  daemon and no configuration cache
  (`--offline --no-daemon --no-configuration-cache -q --console=plain`), and a short Groovy init script,
  `core/scripts/dependency-audit-graph.init.gradle` (Groovy because a Groovy script compiles faster on
  its first use than a Kotlin one). It adds one task
  to every project, which walks the resolution result of every resolvable configuration and prints one
  marked line per resolved module, project dependency, unresolved dependency, failed configuration and
  dependency result of a kind Gradle does not document, with its path from the configuration's root;
  each line carries a nonce of the run, so the parser
  takes only that run's lines, and the script refuses to run without it. Gradle honours lockfiles
  itself. The project cache directory and every project's build directory are redirected to scratch,
  because Gradle's `.gradle/` and `build/` would otherwise appear in the working tree and invalidate
  the review snapshot. The Gradle that runs is the distribution the project's wrapper names, when the
  wrapper has already unpacked it into the Gradle user home, in the directory named after that
  distribution's URL, with its completion marker left. The wrapper checks an archive against the
  `distributionSha256Sum` its properties give, when they give one, before unpacking it, then deletes
  the archive once unpacked; the audit trusts that completed installation the same way, so a marker and
  an unpacked distribution with the archive already gone count as provisioned, and only an archive
  still there is checked against the digest again. With no wrapper, `gradle` from PATH;
  the `gradlew` script is never run, because it would download a missing distribution and it is a
  program inside the repository, and a wrapper whose distribution is not there stops the audit, because
  another Gradle version may not configure the build. Supported: Gradle 6.6 and later, the first
  release whose command line takes `--no-configuration-cache` (Gradle 6.6 user guide, "Configuration
  cache"); the rest of what the script uses is public API older than 6.6 with no deprecation in the
  current Javadoc (docs.gradle.org, read 2026-11-24). The inventory is every resolvable configuration
  of every project; not the buildscript classpath, which is build plugins, not file dependencies (files
  and file trees), which the resolution result does not hold, not shaded content and not included
  builds. A configuration's context comes from its name as Gradle's Java plugins form it: ship for a
  runtime classpath, compile for a compile classpath, test for a test configuration, build for an
  annotation-processor path, other for anything else. Other counts as shipping when the base is
  compared, as ship does, so a configuration the naming conventions do not place is never taken for
  one that stays out of the product; the context never lowers the class. Every project must report its
  whole graph with no unresolved dependency, no failed configuration and no dependency result of an
  unknown kind, or the result is partial; an included build (a composite) is reported as not audited,
  which makes it partial. Why: a
  machine-readable export of the resolved graph covers custom source sets, test fixtures and
  annotation-processor paths without parsing Gradle's human-readable report, and a lockfile alone is no
  evidence that it covers the build. Cost: a script of the plugin's runs inside the user's Gradle, with
  the build's own trust, and the build's code could print lines shaped like the script's; a project
  whose wrapper's distribution was never downloaded is not audited until it is; composite builds and
  `buildSrc` are not audited
- **Gradle: no module resolves without its metadata.** A Maven or Ivy repository may resolve a module
  from its artefact alone (`metadataSources { artifact() }`), and a module with no metadata then
  resolves as one with no dependencies, which the resolution result does not show. For the audit's run
  only, the init script takes that source away from every Maven and Ivy repository the build's projects
  resolve from, those of each project and, from Gradle 6.8, those of the settings'
  `dependencyResolutionManagement`, keeping the POM, Ivy descriptor, Gradle module metadata and
  redirection settings each had; it does so when a repository is added and again before the walk, in
  case the build changes the sources later. Such a module is then unresolved and the result partial, and
  the not-run line names the repositories read that way. A flat-directory repository has no metadata at
  all, so declaring one makes the result partial. The `buildscript` and `pluginManagement` repositories
  stay as declared: they serve build plugins, which are outside the inventory, and without the
  artefact-only source a plugin held as an artefact alone would stop the build. Why: a module counted as
  having no dependencies shortens the inventory without a trace, the Gradle counterpart of a POM Maven
  could not read. Cost: a build that relies on modules without metadata, or on a flat directory, is not
  audited complete until they are published with a POM or Gradle module metadata
- **Defaults.** The audit is on, and an audit the user switched off does not make verification
  incomplete, while one that could not run does. With the audit on, a Java review downloads the public
  export at most once a day. The alternative, off by default as the external reviewer is, would leave the
  check doing nothing until a user turned it on; and an off that also made verification incomplete would
  turn the user's own choice into a permanent gap in every review

Evidence a maintainer needs:

- Resolution needs project metadata only, so the audit downloads no artefact and builds nothing: a
  multi-module Maven build resolves its sibling modules from the reactor without building them, and
  Gradle's resolution result is computed from module metadata
- `dependency:tree` writes nothing in the project; Gradle writes its project cache and build directories
  there unless they are redirected
- Maven's two warnings for a dependency it read no dependency information for, after which the build
  still ends in success: "The POM for <artifact> is missing, no dependency information available" and
  "The POM for <artifact> is invalid, transitive dependencies (if any) will not be available"
- The export's Maven records come from the GitHub Advisory Database, licensed CC-BY 4.0
  (https://github.com/github/advisory-database and https://google.github.io/osv.dev/data/, read
  2026-11-24). The data is downloaded at run time and never vendored, and every report prints the
  attribution "OSV, GitHub Advisory Database, CC-BY 4.0"

## Python security review: a security reviewer and a PyPI dependency audit (decided 2026-11-25)

A Python review gets what a Java review got in 0.3.0: a dedicated security reviewer with a current rule
catalogue, and the dependency audit, extended to PyPI, with its plan-time check. Why: the same as for Java
(see "Java security review" above); in addition, the Python review's security lens also held the AWS
runtime and logging groups, so security shared one reviewer's attention with two other subjects. What
users see: [user-guide/python.md](user-guide/python.md).

### The security reviewer

- **The security lens becomes the security reviewer.** The dispatch manifest's lens "security and AWS
  runtime" gave way to a `security` entry on `code-reviewer`, model fixed at `opus` as Java's is; the AWS
  runtime and logging groups (7 and 9) and PY-ARC-03 moved to the failure-handling lens, whose subject
  (what happens when a call fails, retries, times out or runs twice) they share. Group 8 of
  `review-dimensions.md` is a pointer, and PY-SEC-01 to PY-SEC-11 keep their numbers in the new
  catalogue. Why: one reviewer per subject, as for Java, and stable identifiers for earlier findings and
  eval graders. Cost: the failure-handling lens reads three more groups; the catalogue's ownership list
  (which `review-dimensions.md` check's security consequence each rule owns) is kept in step by hand
- **One catalogue file, packed.** `skills/reviewing-python-changes/references/security-dimensions.md`
  holds 103 rules in 14 groups. It was built from five research tracks (injection, deserialisation and
  XML; cryptography, authentication and authorisation; the web surface, files, outbound requests and
  platform mechanisms with AI agents; the AWS SDK, Lambda and known-vulnerable usage; dependencies and
  the supply chain), each rule drafted with the pages it rests on read on 2026-11-25, then assembled:
  overlapping drafts merged into one rule (a merged id is cited by the id that absorbed it; none was
  cited elsewhere, so no alias is kept), each rule cut to one exact quote and `Also:` sources named by
  short forms against the family roots its Sources section lists, and its fields packed into one
  paragraph. Why one file rather than one per group: the reviewer reads the header, Contents and How to
  apply, then only the groups whose trigger is met, so splitting would save no reading while it would
  spread the triggers, the ownership list and the outcome rules over several files and several reads,
  and the Java catalogue is one file too. Why packed: the full drafts were roughly twice the length,
  mostly second and third quotes; a reviewer that applies every rule of every triggered group pays for
  each line on every review and fix round. Cost: a rule carries one quote, so a reader who wants the rest
  of the evidence opens the source; the packed form is denser to read than the Java catalogue's field
  lists
- **Groups by trigger, four always.** Injection; cryptography, randomness, TLS and secrets; files,
  resources and denial of service; and input validation, outbound requests, logs and failure apply to
  every change. Unlike Java, dependencies and the build supply chain is triggered (the change touches a
  dependency, build or installer file): its rules judge those files (indexes, hashes, pins, install
  steps, publishing), so a change that touches none gives them nothing to read, and the known
  vulnerabilities of the locked packages are the audit's on every review whatever the change touches.
  The rest follows the Java design: a trigger that cannot be ruled out is met, and the `Groups:` line
  gives every group's outcome
- **The interpreter is part of the finding.** The dependency audit's inventory holds packages, not the
  interpreter, and several standard-library fixes reached 3.11 to 3.13 only in point releases (the tar
  extraction filter, `ipaddress` and URL parsing among them). The Known-vulnerable usage rules therefore
  read the release the repository pins (`requires-python`, `.python-version`, an image tag, a Lambda
  runtime) and grade from it, `unsure` where nothing pins it. Cost: a deployment that pins its
  interpreter outside the repository leaves those findings for the main conversation to verify
- **Security defaults for the implementer.** `implementing-python-from-spec`'s `python-practices.md`
  states the form of the catalogue's rules that applies while code is written, as `java-practices.md`
  does for Java, and the plan runs the dependency check (below) before approval. Why: a defect avoided
  while writing costs no fix round

### The PyPI dependency audit

- **Lock and pin files only, never an installer.** The inventory is read from `uv.lock`, `poetry.lock`,
  `pdm.lock`, `pylock.toml` and `pylock.<name>.toml` (PEP 751), `Pipfile.lock` and requirements files
  pinned with `==` or `===`, as data. Nothing runs: no pip, uv, Poetry, PDM or Pipenv, no build backend,
  no `setup.py` (the literal lists of a `setup()` that is surely setuptools' own are read with `ast`; one that
  reaches names dynamically, a star import or `exec` among them, is unknown, and an enumeration of Python's
  binding forms cannot be complete, the residual of TM-82), nothing imported from the project. Why: resolving a Python project's dependencies can
  mean building a source distribution, which runs the repository's code, and the repository under review
  is untrusted; pip-audit's own security model says as much: "If you wouldn't `pip install` it, you
  should not `pip audit` it", and it "cannot guarantee that arbitrary dependency resolutions occur
  statically" (https://github.com/pypa/pip-audit, "Security model", read 2026-11-25). This is unlike
  the Java audit, which runs the build tool with the trust the tests have: a Java build resolves from
  metadata without building, while a Python resolution may build. A lock file also lists what ships
  without a resolver: every package with its version. Cost: a project that declares dependencies with
  no lock or pin file is partial until it commits one (the remedy names the commands that write one); an
  unpinned requirement, a VCS, URL, local-path or editable package, and a lock entry from such a source
  name no version the data can place, so each makes the result partial; and the audit trusts the lock
  file as written, beyond a check by name: a dependency the declarations name that the lock and pin
  files covering them do not list makes the result partial (`lock file out of date`; main dependencies
  always, a marker-narrowed one included, so a pin file compiled for one platform reads partial for
  another's, the fail-closed choice; groups and extras only against a lock file, since a requirements
  file may be compiled from the main set alone; only the same directory's project counts as its own),
  and so does a declaration the audit cannot read, unless a lock file that locks every group covers it
  (`declarations not read`: a `setup.py` list built in code, a dynamic field other than setuptools'
  `file =` list, which is read; a `pyproject.toml` that does not parse always), but a locked version outside the declared range is audited as it stands (the security
  reviewer's PY-DEP-04 judges staleness; `uv.lock` is also checked for holding the project
  `pyproject.toml` names)
- **Fail closed on doubt.** A `pyproject.toml` or `setup.cfg` that configures tools only selects nothing, so a Java
  repository with formatter settings is not made a Python project; one that cannot be parsed selects the
  PyPI audit, so doubt runs the audit rather than skipping it. On an interpreter without `tomllib` its table
  headers decide (a `[project]`, `[dependency-groups]`, `[tool.poetry...]` or `[tool.pdm...]` table, a
  `[tool.uv]` `dev-dependencies` or `sources` key, or a line too doubtful to judge, a quoted key, an inline
  table at `tool` or a file of more than 100,000 lines declares), so a Java
  repository's tool settings leave its audit as it was there too. A file that cannot be read, a lock version the parser does not know, an
  option in a requirements file it does not read (every word of an option line is read, as pip reads them),
  a declaration field or package list of the wrong type, and a `-r` or `-c` that leaves the repository all make
  the result partial with a category and a remedy (the one exception, a project that declares nothing,
  is the next item). Why: a missing input must never read as a clean result. Cost: a Java project that keeps a declaring `pyproject.toml` is incomplete on python3 3.9 and 3.10
  until it runs a newer python3 or names `--ecosystem maven`
- **No dependency file is a complete, empty inventory.** Python sources with no Python lock, pin or
  dependency declaration file anywhere in the repository (virtual environments, installed or vendored
  package trees, caches and build output left out; a `pyproject.toml` that configures tools only counts
  as no declaration) pass with nothing to match, `coverage complete (no third-party Python dependency
  declared)`. No advisory data is needed, so none is downloaded (`advisory data not needed (no package to
  match)`), and beside a Java build the PyPI side adds only its coverage note, so a Java review of a
  repository with a helper script reads as it did in 0.3.0 and does not depend on the PyPI export. A
  directory with neither Python sources nor a Java build, or whose Python sources have a dependency file
  only outside the directory `--project-dir` names, stays `not run (no build file)`. Why
  (the maintainer's decision, 2026-11-25): a standard-library script or a Lambda function that uses only
  the runtime's packages is normal, and an audit that could never pass on such a project would make every
  review of it incomplete for a gap no remedy closes; what the audit cannot see there is the security
  reviewer's (third-party imports nothing declares, PY-DEP-10; packages the runtime or a layer provides,
  PY-DEP-11; a lock file the change removes, PY-DEP-04, which the `base:` part makes visible by naming
  what the base listed). Cost: an undeclared third-party import is caught only by a reviewer reading the
  code, not by the gate
- **python3 3.11 for the PyPI inventory only.** Every supported lock file but `Pipfile.lock` is TOML, and
  `tomllib` arrived in Python 3.11; a hand-written TOML parser for hostile input is a second parser to
  get wrong. On an older interpreter a PyPI side that holds a TOML lock file, a `Pipfile` or a declaring
  `pyproject.toml` is `not run (interpreter: ...)` naming the version found, while requirements files,
  `Pipfile.lock` and `setup.cfg`, which need no TOML parser, are read there, while the Java audit, `check pypi:<name>==<version>` (which reads no lock file) and the rest of
  the plugin keep the 3.9 minimum ("Python minimum" above), and both shared modules still import on 3.9.
  Cost: on macOS's default python3 a Python review of a TOML-locked project stays incomplete until a
  newer python3 is on PATH
- **Markers are not evaluated; every group counts and ships.** An environment marker narrows where a
  package installs, not whether the project ships it, and the audit cannot know every platform and Python
  release the project deploys to; development groups, extras and optional sections are in the inventory
  too, because the tools that read them run in CI or on a developer's machine. Every PyPI occurrence
  counts as shipping when the base is compared. Why: an over-report the user can accept costs less than a
  vulnerability hidden by a marker the audit evaluated for the wrong platform. Cost: a package locked for
  another platform is reported; the user accepts its advisory
- **Per-module attribution.** Each lock or pin file is a module, compared with the same file at the base:
  an occurrence is the change's when its module, package and version are not there. A base module that
  could not be read whole leaves only its own occurrences "attribution unknown", where for Java a base
  that does not resolve leaves every entry unknown. Why: PyPI modules are independent files, so one
  unreadable file at the base says nothing about the others, while one Maven reactor or Gradle build
  resolves or fails as a whole. The base is read from git without being written out, since nothing has
  to run on it
- **PEP 440, hand-written.** Version parsing, normalisation and ordering follow the version-specifiers
  specification with a scanner that moves forward only (no regex, a 128-character cap), and names follow
  PEP 503. Checked against a committed vector of the specification's examples and 300 versions of the
  export, ordered once by the `packaging` library outside the plugin; the same one-off run agreed with
  `packaging` on all 45,388 distinct version strings of the export of 2026-11-25. Why not `packaging`:
  the plugin has no third-party runtime dependency ("Standard library only"). A range bound PEP 440
  cannot parse makes the range opaque, a Major marked unsure, never unaffected
- **Local versions.** A local version (`2.5.1+cpu`) is matched as itself and as its public version, and
  every advisory it matches is marked unsure without lowering its class. Why: advisories name public
  versions, so matching the local text alone would miss every one, while a local build may carry a
  backported fix that the audit cannot see
- **Severity: an aliased GHSA word, else the CVSS 3.x score, else Major unsure.** PyPI Advisory Database
  (`PYSEC`) records carry no severity word, and the export holds most vulnerabilities twice, as a
  `PYSEC` and a `GHSA` record. A record without a word takes the strongest word of the dataset's GHSA
  records it is an alias of; else the rating of its CVSS v3.0 or v3.1 base score, computed with the base
  equations of the FIRST 3.1 specification (section 7.1, Appendix A's Roundup, section 5's rating scale,
  read 2026-11-25); a CVSS v4-only or unparsable vector leaves no word, a Major marked unsure. The report
  says where the word came from. Advisories of one occurrence that are aliases of each other are one
  entry, its class decided by its members whose class is sure, a record's own word or one taken from a
  GHSA record outranking a scored one, and accepting any id of the set accepts the entry. Why: without
  filling, most PyPI entries would be Major unsure whatever their real severity, and without merging
  one vulnerability would appear twice with contradicting classes. Cost: a computed score is the base
  score only, with no environmental or temporal metric; Maven matching is unchanged (no merging, no
  filling)
- **One shared module, two ecosystem modules.** What is not Maven's or Gradle's (the advisory store, OSV
  record reduction, matching through an ecosystem's ordering, the classes, attribution and the text and
  JSON reports) moved from `dependency-audit.py` into `core/scripts/dependency_audit_osv.py`; the PyPI
  inventory, PEP 440 and the PyPI ecosystem are `core/scripts/dependency_audit_pypi.py`; the script keeps
  the commands, the setting, the gate records and Maven and Gradle. Both modules are loaded by path, the
  shared one injected into the PyPI one, so all use one instance of it. Why: one implementation of the
  store, the limits and the report contract for both ecosystems, rather than a fork that drifts; Java
  reports stayed byte for byte as in 0.3.0, apart from the not-run line of a directory with no build file
  of any kind and the usage line of `check`, which now name the Python files too. Cost: three files to
  read where there was one
- **The advisory data per ecosystem.** The OSV PyPI export, from the same host as the Maven export, into
  its own cache directory below the Maven one (`advisories/pypi/`), with its own dataset, metadata and
  lock, so the gate's existing protection of `advisories/` covers it without a new root. Every store
  limit is shared; the minimum is the ecosystem's: 10,000 usable advisories for PyPI (the export held
  26,440 on 2026-11-25, 12,095 of them malicious-package records, so the minimum stays below the 14,345
  others), 5,000 for Maven. `refresh` takes `--ecosystem`, default `maven`, so the Java forms keep their
  meaning. An import asks first through the Python skill's command rule `python-advisory-data-import`,
  which matches an import of either ecosystem, while the Java skill's `java-advisory-data-import` now
  leaves out an import whose last `--ecosystem` names `pypi` (the script reads only the last one); the gate applies every implementing skill's rules in a
  gated session, so an import asks in either kind of session
- **Lock files are hostile input.** At most 16 MiB a file, 200 distinct files and 64 MiB in all for one
  pass over a side (the files read to choose the ecosystems and to record the inputs' digests included),
  100,000 packages a file and in all, 100,000 lines a requirements file, and the audit's deadline checked
  before each file; only the candidate's files are read (never a git-ignored file or anything inside
  `.git`), a file is opened without following a link and must be a regular file, a link is followed only
  to another of the candidate's files (in a revision at most 8 links), a `-r` or `-c` likewise, 16 levels
  deep at most; only
  UTF-8 is read; no value read reaches a shell (there is none) or a report without passing its grammar.
  Why: the lock files come from the repository under review, like every other input (threat model
  TM-80)

## IaC security review: one catalogue, a Checkov gate, a Guard baseline and declaration audits (decided 2026-11-27)

The Terraform, CloudFormation and CDK reviews share one security rule catalogue, and each review runs
three mechanical checks beside its security reviewer: a hardened Checkov gate, the plugin's own Guard
baseline for templates, and a dependency audit (the Terraform declarations, or a CDK app's Python or Java
dependencies). Why: before 0.5.0 each stack kept its own security checks in its `review-dimensions.md`
and each reviewer skill its own checklist, so one AWS hazard had up to five descriptions with different
severities and different gaps; Checkov and cfn-guard ran "when present" and a missing scanner read like a
clean one. What users see: [user-guide/terraform.md](user-guide/terraform.md),
[user-guide/cloudformation.md](user-guide/cloudformation.md) and [user-guide/cdk.md](user-guide/cdk.md),
each in "Security checks".

### The catalogue is the single home of the rules

- **One file for three syntaxes.**
  `skills/iac-security-reviewer/references/security-dimensions.md` holds every IaC security rule, each
  with what to look for in Terraform, CloudFormation and CDK. Why: the hazard is the AWS resource's, not
  the syntax's (an open security group is the same exposure whichever tool writes it), and three copies
  drift; a CDK app is also judged on the template it synthesises. Both IaC security reviewers read it
  whichever skill dispatches them. Cost: a long file; the
  reviewer reads the header, Contents and How to apply, then only the groups whose trigger the change
  meets, as in the Python and Java catalogues
- **One registry per fact.** The catalogue holds rules only. Checkov ids and the disposition of each live
  in `core/scripts/iac_scan_map.json`; the former `TF-`, `CFN-` and `CDK-` ids live in
  `references/id-migration.json`, each mapped to the rules that replaced it or marked as staying where it
  was. Why: a reviewer never needs a scanner id, and an id written in two places is wrong in one of them
  sooner or later; the maintainers' unit tests check the three files against each other
- **A control type decides how far a rule reaches.** Each rule's Applies when starts with *hazard*,
  *required control* or *optional hardening*. A policy choice (AWS WAF, a customer managed key, IAM
  database authentication, an IMDS hop limit of 1, a bounded root provider constraint beside a committed
  lock file) is a finding only when the specification, the repository's rules, a stated compliance regime
  or a demonstrated exposure requires it, and otherwise a question at most. Why: findings that every
  compliant project must waive teach users to ignore the review, and the earlier checks graded several of
  them Major by default (the CHANGELOG lists each severity change). Cost: a project that needs such a
  control and never wrote it down gets a question, not a Major
- **The repository chooses, never waives.** The project's rules, specification and plan choose among safe
  forms and settle conventions; a hazard stays a finding whatever a repository file says, and only the user
  in the conversation defers a security Blocker or Major (contract section 9). A suppression is judged as
  if it were absent, the hazard under its own rule and the suppression under IAC-SEC-92, because the
  repository under review would otherwise write its own waivers (threat model TM-88)

### Scanners are evidence, not verdicts

- **The catalogue grades, the scanner points.** A Checkov failure, a Guard baseline entry and an audit
  entry each become a finding under the catalogue rule they map to, at that rule's severity, after the
  main conversation confirms them from the code. Checkov's own severity is not used: offline it is null in
  every record (observed on 3.3.19; Checkov's severities come from its platform). The map gives each
  check a disposition: `gate` (a new failure fails the gate), `conditional` (a rule whose Applies when
  must be read, such as a customer managed key check: reported for triage, never failing the gate alone)
  or `informational` (not a finding under the catalogue, such as a missing explicit S3 encryption
  configuration, since S3 encrypts every bucket by default). A check the map does not hold is "severity
  unclassified, triage required": the triage dispositions it, and it neither fails the gate nor keeps it
  from passing. Why: an unmapped check is usually a new Checkov check the plugin has not classified yet,
  so failing or holding the gate on it would let every Checkov release turn reviews red; the triage still
  turns a real hazard into a finding under the nearest rule
- **A disposition can depend on the framework.** One Checkov check can judge different things per
  framework: `CKV_AWS_53` to `CKV_AWS_56` read the flags of an `aws_s3_bucket_public_access_block` in
  Terraform (`gate`), but on a CloudFormation or synthesised CDK template they also fire on a bucket that
  declares no `PublicAccessBlockConfiguration`, which is not a finding because new buckets block public
  access by default. They are `conditional` there (`disposition_by_framework` in the map), and the Guard
  baseline catches the explicit false flag instead
- **Reviewers never see scanner output.** The scans run in the main conversation in parallel with the
  reviewers, and the reviewers neither run nor read them. Why: a reviewer primed with a scanner's list
  tends to stop at it, and a scanner pass is never proof of absence; the triage merges a reviewer's finding
  and a scanner's entry for the same rule and resource into one
- **No scanner text reaches the model unfiltered.** The reports carry ids, paths, line ranges, resource
  addresses and counts, every repository value quoted and escaped; never code blocks, evaluated values or
  raw output, because Checkov's records hold literal source lines and evaluated values, secrets included
  (TM-87)

### Coverage and findings are separate results

- **A scan that saw nothing is not a pass.** Checkov exits 0 when nothing ran: an empty or unsupported
  directory, a missing directory, parse errors only, every failure suppressed. The gate therefore decides
  from the JSON, never the exit code, and records two results, as the dependency audit does: its coverage
  (`checkov-coverage`: complete only with a report of the requested framework, no parse error, resources
  scanned where the change has them, no record outside the scan tree and nothing excluded) and its
  findings (`checkov`). A new finding fails the gate whatever the coverage; partial coverage without one
  leaves it incomplete. Guard has no unknown state at all, so every baseline rule has an `_UNRESOLVED`
  twin that fails where an intrinsic, an inherited value or a transform keeps the rule from judging, and
  that failure is read as "coverage incomplete", never as a finding or a pass (TM-89, TM-92)
- **A missing tool leaves verification incomplete; it never blocks.** No Checkov in the supported range,
  no cfn-guard for a CDK app, or an audit that could not run records the gate as not run with its remedy.
  Why: the maintainer's decision of 2026-11-27, the same semantics as a dependency audit that did not
  run; a review that refused to run without an optional scanner would leave users with no review at all.
  Cost: a team that never installs Checkov sees "verification incomplete" on every IaC review
- **Required gates, registered before the reviewers start.** `checkov` (all three stacks) and
  `guard-security-baseline` (CloudFormation, CDK) are in the dispatch manifests' `required_gates`, so the
  review's preparation records them as pending and the review state reads them as not run until the
  scripts record a result. Why: a scan that was skipped or died must read as missing, never as an absent
  gate that nobody asked for
- **Hand-off gates follow the files, not the stack.** A review whose risk hands Terraform, CloudFormation
  or CDK files to an IaC security reviewer (a Python or Java review with a SAM template or a Terraform
  module beside the code, or an IaC review whose change holds another stack's files) gets that stack's
  gates as required gates too: `checkov` for any of the three, `guard-security-baseline` for templates and
  CDK code (`handoff_gates` in `core/scripts/review-prepare.py`, keyed on the hand-off reviewer, so the
  risk classifier stays the one place that decides which file is which stack). Why: without them such a
  review held the reviewer's reading and no scanner result, and read complete (an external review's
  finding, accepted 2026-11-27). The commands are the IaC reviews' own; a review that synthesises nothing
  runs them all the same, and the script records `not run (no synthesised assembly: ...)` for CDK code
  itself, so verification is incomplete with that reason rather than skipped by the skill's judgment
- **One scan names every stack.** `iac-scan.py scan --stack terraform,cloudformation` (any comma list of
  the three, in a fixed order; `guard` takes `cloudformation,cdk`) runs one invocation and records one
  gate. Why: each call records its gate anew, so one call per stack would leave only the last stack's
  result standing, and a red Terraform result could be replaced by a green CloudFormation one
- **Off switches that can only switch off.** `IFS_IAC_SCAN_CHECKOV=off` and `IFS_IAC_SCAN_CFN_GUARD=off`
  make the script's discovery find nothing. Why: the evaluations and tests must show the not-run path on a
  machine where the tool is installed, and removing a binary from a shared machine is not a test step. An
  evaluation case cannot set the session's environment (its `env` takes only `EVAL_*` names, and a
  scaffold's environment never reaches the session), so the Checkov-off case asks for the switch on the
  scan command in its prompt, and its graders fail a scan run without it. A
  switch that could name another binary or skip a rule would be a waiver the repository could set (a
  project's settings can set environment variables); one that only removes a tool can make verification
  incomplete, never clean

### Checkov, hardened

- **Roots from the change, not from the caller.** Without `--root` the script maps each changed Terraform
  directory to every root module that reaches it through local module sources, scans each root whole and
  never a called child on its own, and a directory no root reaches is its own root; for CloudFormation the
  roots are the templates the change adds or modifies. The reviews pass `--root` only when the user names
  the roots. Why: a child module scanned on its own reports its resources under other addresses, so one
  hazard counts twice or not at all, and a hand-picked set can leave a changed module out while the status
  line still reads coverage complete (an external review's finding, accepted 2026-11-27)
- **Acceptance is narrow by default.** A Checkov entry is accepted by its occurrence id (check, file and
  resource); `<root id>:<check id>` accepts every entry of the check in one root (the root id is
  `<stack>:<root>`, such as `terraform:envs/prod`, because a CloudFormation directory and a Terraform
  root can share a path; the path alone applies only while no root of another stack in the scan has it)
  and `*:<check id>` in every root, passed only when the user accepts every entry in those words; a bare check id applies only while
  the check's new entries lie in one root; and a secrets check is accepted only by occurrence, since one
  detector finds unrelated secrets. A Guard baseline acceptance is the occurrence id `IAC-SEC-nn@<hash>` or
  `IAC-SEC-nn:<template>:<LogicalId>`; the short `IAC-SEC-nn:<LogicalId>` applies only while one template
  has that logical ID (stacks of one CDK app often share construct IDs). Why: an acceptance given for
  one resource must never reach another the user has not seen
- **Only the files of the change, in a private copy.** Checkov reads `.checkov.yaml` from the scanned
  directory, the working directory and `HOME`, and a configuration file can load external checks, that is
  code (TM-83); a symlink can point it at a host file (TM-86); a local module source can lead it out of
  the repository. The gate copies only the regular files of each root into a private, read-only tree,
  leaves scanner configuration out (inventorying its skips as suppressions), copies local modules from
  inside the repository and refuses a root whose module source leaves it, and drops any record outside
  the tree
- **Nothing inherited, nothing fetched.** Checkov asks PyPI for its newest release at import, even for
  `--version`, unless told not to, and contacts its platform when it finds credentials (TM-84); its
  environment variables change which checks run and where it connects (TM-85). The gate builds its
  environment from nothing (private, empty `HOME`, cache and temporary directories, the update check off,
  module downloads off), runs one root and one framework per invocation in its own process group with a
  time limit, and takes the launcher from a location the repository cannot write
- **A supported range, proved by a real-tool lane.** `>=3.3.19,<3.5`: the releases whose configuration
  discovery, environment, network calls, exit codes and JSON were read in Checkov's source and run against
  hostile fixtures. A new minor release is accepted only after the maintainers' real-tool tests, the
  same hostile fixtures run against that release, pass on it. The dependency manifest carries the upper
  bound as an exclusive maximum, so the doctor and setup report a newer release as `unsupported` rather
  than as present. Cost: users on the newest Checkov see "not run" until the plugin catches up
- **Secrets by the scanner too, with backstops.** Each root is also scanned with Checkov's `secrets`
  framework, so a hard-coded credential it recognises fails the gate mechanically under IAC-SEC-60; the
  detector's value never reaches a report, and an occurrence is keyed by check, file and line. Its
  detectors match known formats: offline, 3.3.19 flagged neither made-up AWS keys in a Terraform provider
  block nor a literal `MasterUserPassword` in a template. The Terraform declaration audit therefore checks
  provider blocks itself (IAC-DEP-09, a literal `secret_key` or `token` of the `aws` or `awscc` provider,
  under IAC-SEC-80), the Guard baseline checks the documented secret properties of templates
  (`SECRET_PROPERTY_LITERAL`: a literal `MasterUserPassword`, `AuthToken` or directory or login
  `Password`, where a secure dynamic reference or a `Ref` passes), and the security reviewer remains the
  check for every other literal secret
- **The review runs the gate; the implementing skills report it.** The gate binds to a review snapshot,
  so the implementing skills never run Checkov in a wave: the review they invoke scans the snapshot (for
  CDK, the assembly its synth gate attached), and the skill's report carries the review's status line.
  Why: one method for the three stacks, one result per snapshot, and no second Checkov run whose result
  could disagree with the review's
- **No plan scan in this release.** `terraform show -json` can start provider binaries, and the plan JSON
  holds sensitive values in plain text, so scanning the plan would add an executing step and a secret
  store to every review

### No third-party rule packs

The plugin ships its own Guard baseline of six rules, each message carrying its catalogue id, and
vendors no rule pack. Why: a pack maps to a compliance framework rather than to the catalogue, so its
findings would carry a second severity and a second notion of what is not a finding; the AWS Guard Rules
Registry's last tagged release was 1.0.2, of 2022-09-02 (GitHub release metadata, read 2026-11-27); and a
vendored pack is a licence and update burden on every release. Broad IAM analysis, trust policies and
secret heuristics stay with the reviewer, where context decides them. A project's own Guard rules and
cdk-nag packs still run as the project configures them. Cost: six mechanical checks cover far less than a
pack; the reviewer and Checkov cover the rest

`core/scripts/iac-scan.py guard` runs the baseline, never a skill by hand: once per template on a private
copy, with cfn-guard hardened like Checkov (a launcher outside the repository, an environment built from
nothing, its own time limit), reading only the structured JSON, as untrusted data. Why: cfn-guard 3.2.1's
text reporter aborts on some failing clauses and printed "Number of non-compliant resources 0" for a rule
that failed, so its text is no evidence; and the script that attaches the reports records the gates
itself, as the Checkov gate does, so no skill writes a gate result by hand. `--template` adds a template
to those the change adds or modifies, never replaces them, so naming a processed template cannot drop a
changed one from the run. A pre-existing entry on a resource the change modifies is listed for
reassessment, as Checkov's unchanged failing check on a changed resource is, because a change can keep or
widen a hazard it did not introduce.

Where the rules cannot judge, they say unknown rather than guess. `Snapshot` retains only on the types
CloudFormation can snapshot, so on another type it is a finding; on a DocumentDB cluster's
`UpdateReplacePolicy`, which the CloudFormation attribute pages list differently, it is an unknown. A
launch template whose `HttpEndpoint` is an intrinsic while `HttpTokens` is not `required`, a DB instance
whose `DBClusterIdentifier` is conditional (judged as standalone, so a conditional cluster never skips the
encryption and retention checks), and a secure reference built by a three-part `Fn::Join` whose middle
part is not a `Ref` to a resource of the template are unknowns too. Why: each case was a silent pass or a
false finding in the first version, found by an external review and confirmed against the CloudFormation
pages and `cfn-guard test` cases.

### Why Checkov and not Trivy, KICS or cfn-nag

One third-party scanner, because each one needs its own map, hardening, version range and real-tool lane.

- **Trivy** fetches remote Terraform modules with no way to stop it: "Downloads are enabled by default and
  cannot be turned off from the CLI. Scanning an untrusted configuration can therefore cause network
  requests to hosts chosen by its author"
  (https://raw.githubusercontent.com/aquasecurity/trivy/main/docs/guide/coverage/iac/terraform.md, read
  2026-11-27). The repository under review is untrusted, so a scanner that contacts hosts its author
  names cannot run in a review. Trivy also downloads its checks bundle at run time, falling back to the
  embedded one only when the download fails
- **KICS** covers Terraform and CloudFormation as Checkov does, so it would add a second map and a second
  hardening for little new coverage
- **cfn-nag** reads CloudFormation only, and its last tagged release, v0.8.10, dates from 2022-06-07
  (GitHub release metadata, read 2026-11-27)

### Static declaration audits

- **Terraform: declarations, not advisories.** `core/scripts/dependency_audit_terraform.py` reads provider
  and module declarations and the lock files with a structural parser for the subset of HCL they use; it
  evaluates nothing, and anything outside the subset makes the result partial (TM-90). `terraform init`
  and `terraform providers` were rejected because they download providers and modules from hosts the
  configuration names. Matching providers against advisory data is deferred: a registry address is not a
  reliable Go module identity, so a match would be a guess. The status line says advisory coverage is not
  available, never "no advisory"
- **A root is what Terraform would run.** A directory with a provider configuration, a backend or a cloud
  block, or a lock file is a root, and so is one that requires providers or declares resources while no
  module call names it (Terraform's default local backend needs nothing more). IAC-DEP-01 is Major for the
  first kind and Minor for an inferred root; when a module call that could name the directory was not
  read, the result is partial (`root module not established`), never clean. The test files Terraform runs
  (`.tftest.hcl`, `.tftest.json`) are read too, because `terraform test` installs the modules their `run`
  blocks call
- **The gate does not follow the finding's severity.** An audit entry becomes a finding at its catalogue
  rule's severity, which can sit below the audit's class where the code shows what the audit cannot (a tag
  ref on a module the organisation owns is Minor under IAC-SEC-81, Major as IAC-DEP-05), but a failed
  audit stays red until the declaration is fixed or the user accepts the entry. Why: the audit cannot see
  ownership, and a grade the main conversation lowered must not turn a red gate green by itself
- **The ecosystem is named, not inferred.** The Terraform review registers the audit with `--ecosystem
  terraform`, and a later run whose ecosystems leave it out records `not run (registered ecosystem not
  audited)`; the CDK review names `pypi` or `maven` from the app's language. Why: without it the audit's
  own selection takes Terraform files only when it finds no Python or Java dependency file, so a CDK app
  beside Terraform files could pass on Terraform with the app unaudited, and a Terraform review of a
  repository that holds a `requirements.txt` could pass on Python
- **CDK: the app's own dependencies.** A CDK app is a Python or Java project to the audit, so the CDK
  review runs it as those reviews do; a Java app's build resolves at review time with the trust the Java
  review gives it (TM-74, TM-91). The scanners read only the assembly the review's synth gate produced,
  never a synthesis of their own (TM-38). A TypeScript app's packages belong to no ecosystem the audit
  reads, so its review stays incomplete rather than claiming its dependencies were checked
