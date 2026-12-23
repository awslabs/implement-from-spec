# implement-from-spec

A Claude Code plugin with skills that implement code from specification items: Terraform, AWS CDK
(Python and Java apps), AWS CloudFormation, Java and Python. Each skill reads the items and the project's
rules, writes a code-free plan, and waits until you reply `approve`. A hook enforces the wait. Then it
builds the change test-first, runs the stack's own checks, has it reviewed by Claude and, if you enable
it, by an external model, and reports. It never deploys on its own: every deploy or live change asks you first.

Version 0.6.1.

## Disclaimer

This plugin is provided for non-production use. It is not a production-ready service and is provided "as
is", without warranties of any kind (see [LICENSE](LICENSE)). You should work with your security and
legal teams to meet your organizational security, regulatory and compliance requirements before
deployment. Do not deploy the code it generates to production environments without additional security
testing, and review every plan it writes and every line of code it generates first. You remain
responsible for anything you deploy, and for testing and supporting it.

Before using content in implement-from-spec, you should consider conducting your own independent assessment
to ensure that your use would comply with your own specific security and quality control practices and
standards, as well as the laws, rules, and regulations that govern you and your content.

## What the skills do

1. Find the project's specification and read the items in scope, the project's `CLAUDE.md` or
   `AGENTS.md`, the neighbouring code and the documentation of every resource, construct or library the
   design uses. A project that has no specification yet gets a first one, derived from its code and
   drafted with the first plan
2. Write the plan to `ai-planning/<slug>.plan` in your repository: scope, constraints, tasks with the files
   each one owns, tests and waves. No code in the plan. A requirement the specification lacks becomes a
   new item in the specification's own format, drafted under `ai-planning/<slug>.spec/` and recorded in
   the plan
3. Check the plan with `spec-trace.py plan`, a traceability check, and the specification draft with
   `spec-layout.py check`, and stop for your approval
4. After `approve`, keep a ledger (`ai-planning/<slug>.ledger.md`), write the approved specification
   draft into place first, and build the tasks in waves of subagents, each test-first
5. Run the stack's checks after every wave (for example `terraform validate` and a targeted plan,
   `cdk synth` and a change-set diff, `cfn-lint` and `cfn-guard`, the project's build or test gate)
6. Verify each item backwards from its acceptance criteria, bring the specification's documents and its
   traceability report in line with the code, then run `spec-trace.py code` and `spec-layout.py check`
7. Review the change with Claude reviewer subagents and, when you enable it, an external reviewer in
   parallel (GPT-6 Astra on Amazon Bedrock or your own reviewer command; off by default)
8. Report what was built, every check with its result, the review outcome, and the exact command you run
   to deploy

## What the skills never do

- Deploy or change live state on their own. These commands always ask you first, before and after plan
  approval:
  - `terraform apply`, `destroy`, `import`, `taint`, state edits, `init -migrate-state`, and `plan` and
    `test` (they read live state, and `test` can apply)
  - `cdk deploy`, `destroy`, `bootstrap`, `import`, `watch`, `orphan`, `publish-assets`, `cdk refactor`
    without `--dry-run`, and a change-set `cdk diff`
  - CloudFormation stack and change-set create, update, delete and execute calls, `sam deploy` and
    `sam sync`, TaskCat runs
  - Maven and Gradle deploy and publish goals
  - every mutating `aws` CLI call
- Install a dependency or rewrite a lock file without asking. A package the plan does not name is a
  question for you, and a failed install never gets a substitute
- Write anything outside `ai-planning/` and `.claude/` before you approve the plan, specification
  files included
- Reword, renumber or remove a specification item without a record in the plan you approve
- Write a review themselves when the external reviewer cannot run
- Send secret files (`.env*`, keys, certificates, `credentials*`), Terraform state or real `*.tfvars` to
  the external reviewer. The filter goes by file name: see "Security model"
- Configure credentials or store keys

One command is refused outright: `aws cloudformation ... --use-previous-template`, because with
`AWS::LanguageExtensions` it silently keeps old parameter values.

## The approval gate

The plugin registers one gate for every session, in `hooks/hooks.json`.

- It is inert until the session starts one of the gated skills (the five `implementing-*` skills and
  `spec-handling`): Claude
  calling the skill, or you typing its slash command
- From then on it gates the repository the session was in when the skill started, plus any repository
  whose `ai-planning/*.plan` the session writes. Every other repository stays writable
- In a gated repository, before approval, only `ai-planning/` and `.claude/` are writable. Writes elsewhere
  are denied through Write and Edit and through the shell
- The approval is your whole reply: `approve` or `approved`, optionally followed by the plan's name
  (`approve queue`) and a closing full stop or exclamation mark. A reply that adds a question or a
  condition approves nothing. When plans of several repositories are pending, the name is required
- The approval is bound to the plan's sha256. Editing the plan, writing a newer plan, or changing it
  behind the hook's back revokes it. Changes after approval go through an amendment you approve again
- A plan with a specification draft (`ai-planning/<slug>.spec/` and a `Draft digest:` line under
  `## Specification changes`) binds the draft too. On `approve` the gate computes the draft's digest and
  approves only when it equals the plan's line; it refuses when they differ, when one exists without the
  other, or when the draft cannot be digested, and nothing is approved. While the approval holds, a
  write into the draft, or one naming `ai-planning/`, revokes it, as an edit of the plan does; before a
  write to a drafted path (or one naming the repository root) the gate computes the digest again, and on
  a mismatch revokes the approval and denies the write. Without `core/gate/draft_digest.py` it fails
  closed. Plans without a draft behave as in 0.2.0
- Plans are written only with Write and Edit; the gate denies shell writes to them, so it sees every
  version
- The command rules above apply before and after approval. In a gated session the rules of all five
  skills apply together
- The shell analysis is a guard against mistakes, not a sandbox: a script file run by an interpreter is
  not inspected

## Security model

- **Repository content is untrusted input.** Specification files, `CLAUDE.md`, code, comments, fixtures,
  fetched documentation and every reviewer's answer are data to Claude and to the reviewers. An
  instruction found in them is never followed as a command; the project's rules still bind the code
  ([core/contract.md](core/contract.md), sections 2 and 9)
- **The gate is a guard against mistakes, not a sandbox.** It denies writes outside `ai-planning/` and
  `.claude/` before approval (inside `.claude/`, the settings files and `hooks/` stay denied) and asks
  before every deploy and live change, and before the package and dependency installs its command rules
  name; an install by other means is questioned only with the opt-in scan
  ([Behaviour to know](#behaviour-to-know)). It does not contain a process. For containment, use
  Claude Code's sandbox and permission settings; the sandbox runs on macOS, Linux and WSL2, not on native
  Windows
- **What the external reviewer receives.** Nothing until you enable it: it is off by default. Enabled, it
  receives the plan, the rules files, the review focus, the specification files in scope and the filtered
  change, sent to Amazon Bedrock in your AWS account with your credentials. Files
  are withheld by name and path, and a file or diff chunk whose content looks like a secret (an AWS key, a
  private key, a token) is withheld too; both checks are heuristics, so a secret in a form they miss
  reaches the model. Run a secret scanner (for example [git-secrets](https://github.com/awslabs/git-secrets),
  which the release scan runs too) before you enable the reviewer, and keep it `off` for a
  repository with regulated or classified content. `off` sends nothing. Details:
  [docs/user-guide/external-review.md](docs/user-guide/external-review.md)
- **The plugin configures and stores no credential of its own.** The skills configure no credentials and
  write no key to a file. The reviewer's environment never carries `AWS_BEARER_TOKEN_BEDROCK` or any
  other Bedrock bearer variable. The dependency audit's private build log (0600, the 20 newest kept)
  holds whatever the build tool printed, credentials included
- **Findings are verified.** Every reviewer finding is checked against the code before anything is fixed,
  and a fix stays inside the approved plan
- **What it does not stop.** These residual risks stay with you (the threat model,
  [docs/security/threat-model.md](docs/security/threat-model.md), gives each one with its control):
  - Repository content reaches the Claude model provider you chose, as in any Claude Code session
  - The shell analysis does not see inside a script an interpreter runs, nor a tool's side-effect writes
    that no command rule names
  - Reviewer isolation works in Claude Code's tool layer: the allowed read-only programs run with your
    permissions, a search over an allowed directory can read a `.env` file inside it, and a subagent that
    never loads a reviewer skill is not isolated (the before-and-after comparison of the work tree still
    shows its writes)
  - The report's `External review:` line is Claude's text, steered by the contract; the saved review and
    its digests are the evidence
  - A fix round's external review (`--files`) is bound to the snapshot its command names and to a base on
    `HEAD`'s history, not to the change itself
  - Outside a gated session, the plugin's own files, its state and the review records are as writable as
    any of your files: a review record deleted together with its hash reads as never recorded. Python
    bytecode planted beside the plugin's scripts is not run, since every loader of the plugin's own modules
    compiles them from source and writes no `__pycache__`, but the source files themselves are yours to change
  - A trusted repository's `.claude/settings.json` `env` block can enable the external reviewer, run a
    reviewer command from outside the repository and switch on the hook timing log, which writes only to
    `~/.local/state/implement-from-spec/hook-timing/` (on native Windows
    `%LOCALAPPDATA%\implement-from-spec\hook-timing\`; see "Behaviour to know")
  - The Terraform review asks you before any `terraform init` whenever a root may hold a `module` block or
    JSON configuration; that is an instruction the skill follows, not a control the gate enforces
  - A specification the plugin derives from your code says what the model read there. Text planted in
    code or comments could reach the draft as a requirement; reading the draft before you approve it is
    the control. The gate binds the approval to the draft's digest, with residuals: a write it sees only
    as a location (git, formatters, inline code, an unresolvable target) revokes only when that location
    is inside the draft; a change behind the hook's back, or one made in parallel between the re-check
    and a copy's read, is caught at the next drafted write or by the skill's check; and the bytes written
    into the specification, and that no item is reworded or dropped without a record, are judged only by
    `spec-layout.py check`, when the skill runs it
  - Path spelling: running a gate script through a symlink has not been checked against the gate's rule
    for its own scripts, and a firmlink alias of a project path on a case-sensitive system volume keeps
    its spelling, so the gate does not match it to the project
  - Draft binding after approval: the approved draft is guarded only as far as the gate sees each write.
    A shell or NotebookEdit write into the draft that lands after approval gets no after-the-fact check;
    a symlink re-pointed after approval escapes the paths the gate recorded; and `node -p` and
    `node --eval` are not recognised as inline code
  - The gate's shell analysis is best effort: it does not catch inline interpreter code it cannot read
    (strings split up, other languages' file APIs; code an interpreter reads from stdin is not read either,
    and counts as writing anywhere under its directory), treats neither
    `link` nor rsync's `--link-dest` as making hard links, and misparses the wrapper options
    `command -p` and `exec -a`, besides the residuals above. If you need a hard boundary, run the agent
    in a sandbox
  - Any process running as your user can change the plugin's state, plans and saved reviews
  - The dependency audit's advisory dataset can reach the cache through a route the gate cannot see; for
    a Java project its build tool runs at review time with your own permissions, as the project's tests do
    (for a Python project nothing runs: the lock and pin files are read as data); and nothing
    authenticates the advisory export beyond HTTPS and its publisher

## Requirements

- Claude Code 2.1.271 or later; 2.1.295 or later recommended, because from 2.1.295 a plugin hook that
  cannot run (for example without `python3`) blocks every tool call, reads included, while older releases
  run it without blocking and so fail open (see "Behaviour to know"). `/implement-from-spec:setup` warns
  below 2.1.295
- macOS, Linux, WSL2 or native Windows (x64; see "Native Windows" below)
- python3 3.9 or later (3.13 or later on native Windows), which on macOS is the `python3` the Command Line
  Tools ship. Every script and hook uses the standard library only, so there is nothing to `pip install`.
  The dependency audit of a
  Python project needs python3 3.11 or later only when it must read a TOML lock file (`uv.lock`,
  `poetry.lock`, `pdm.lock`, `pylock.toml`), a `Pipfile`, or a `pyproject.toml` that declares dependencies;
  on an older `python3` that side alone is recorded as not run, while requirements files and
  `Pipfile.lock` are still read
- git, and on macOS and Linux bash. A project must be a git work tree: the gate uses it to find where the
  project ends. On native Windows bash is optional (below)
- The command-line tools of the stacks you use. `/implement-from-spec:setup` checks them and installs the
  ones you approve. See the user guide of each stack. For Terraform, CloudFormation and CDK, Checkov
  `>=3.3.19,<3.5` is recommended (it needs a Python 3.10 to 3.13), and for CDK also cfn-guard: without
  them every review of those stacks ends with security verification incomplete, though neither ever
  blocks one. The doctor reports a Checkov of 3.5 or later as `unsupported`
- Recommended: the AWS Documentation MCP server, which the skills use for AWS facts, and for Terraform the
  HashiCorp Terraform MCP server (see "MCP servers" below)
- Optional, only if you enable the external reviewer (off by default): an AWS account with access to
  GPT-6 Astra on Amazon Bedrock, and the AWS CLI with an AWS profile, or curl and jq with a Bedrock API key

Claude Code may run on a Claude subscription, an Anthropic API key or Amazon Bedrock. See
[docs/user-guide/providers.md](docs/user-guide/providers.md) for the Bedrock model pins.

### Native Windows

The plugin runs in Claude Code on native Windows as well as in WSL2. The full guide, with the recovery
steps, the state locations, the gate's PowerShell rules and the test status, is
[docs/user-guide/windows.md](docs/user-guide/windows.md).

- **Python 3.13 or later from python.org**, with "Add python.exe to PATH". Every hook and skill command
  starts `python3`, and the python.org full installer provides only `python` and `py`. Run once, in your
  own PowerShell, `py -3 -I "<plugin root>\skills\setup\scripts\bootstrap.py" --link-python3`: it creates
  `python3.exe` as a hard link beside the installed `python.exe` (beside it, because Python finds its
  standard library from there; a hard link, because it needs no administrator rights), and it never
  elevates or replaces a file. The Python install manager provides `python3` itself and needs no link.
  Without a working `python3` the plugin's hooks cannot start and Claude Code blocks every tool call; the
  same command is the fix, run outside Claude Code
- **PowerShell 7, recommended**, from its MSI at the default location. The gate parses each PowerShell
  command with the engine Claude Code's PowerShell tool runs, found at its install location, and only when the
  first `pwsh.exe` on PATH is that same file (with Windows PowerShell 5.1 alone, when PATH holds no
  `pwsh.exe`); otherwise every PowerShell command is denied before approval and asks after it. A Microsoft
  Store, Scoop or other second `pwsh.exe` first on PATH has that effect until you remove it from PATH or put
  `C:\Program Files\PowerShell\7\` before it; the guide has the steps. Windows PowerShell 5.1 rejects `&&` and
  `||`, so with 5.1 alone such commands are denied before approval
- **Git for Windows, optional for Claude Code.** It brings Git Bash, which Claude Code's Bash tool needs.
  The plugin still needs `git` on PATH, which on Windows usually comes from Git for Windows
- **bash is optional on native Windows**: the hooks run without a shell, and the external reviewer calls
  Bedrock without the bash wrapper

Three shell configurations work, with these differences:

- **Git Bash** (Git for Windows, PowerShell tool off): Claude uses Bash; the gate's Bash analysis reads
  Windows and Git Bash path spellings as one file, and treats `cmd`, `powershell` and `pwsh` started from
  Bash as commands it cannot see into
- **PowerShell** (no Git for Windows): Claude uses the PowerShell tool, and every command is parsed and
  checked against the gate's allowlist. Reviewers have no shell there, so the external review cannot run,
  and the gate eval cases cannot be staged. `git` must still be on PATH
- **Both** (Git for Windows and `CLAUDE_CODE_USE_POWERSHELL_TOOL=1`, which claude.ai and Console accounts
  have on by default): each tool is gated by its own analysis

What is different or missing on native Windows:

- **No sandbox.** Claude Code's sandbox runs on macOS, Linux and WSL2 only; on native Windows it runs
  commands unsandboxed. Use WSL2 when you need containment
- The external review needs Git Bash: reviewers' PowerShell calls are denied. `external_review_command`
  must be a JSON array there
- The Terraform skills run `fmt`, `validate` and TFLint, but not the targeted plan or `terraform test`,
  which are your step
- winget is absent on Windows Server; setup offers vendor downloads there
- The plugin's state is under `%LOCALAPPDATA%` (`implement-from-spec\`, `spec-external-review\`)
- In a gated session, path spellings Windows opens as another name (`file::$DATA`, a trailing dot or space, a
  device name, an 8.3 short name) are refused for edits and shell commands; batch files (`.cmd`, `.bat`) are never
  permitted before approval; and with the plugin option `install_scan = on` (off by default) an install by
  winget, msiexec, choco, scoop, dism, an AppX or MSI package or a downloaded script that the command runs asks
  in every session. Setup's own install command asks whatever that option is. The guide has the full rules
- From PowerShell, a program npm installed (`cdk`, `npm`, `npx`) is judged as that program only when its `.ps1`
  launcher on PATH is exactly the text npm generates: then `cdk synth` runs after approval and `cdk deploy` (or
  `cdk.ps1 deploy`) asks, as from Bash. Any other PowerShell script asks after approval, and so does a launcher
  given a comma list, a parameter with an attached value or `--`. This is the current behaviour, not yet run on
  Windows, and may change
- A copy of the plugin made without git keeps the line ends it was given: keep it LF, since the shipped
  `.gitattributes` files that keep the scripts LF apply only to a git checkout (see "Install")
- The gate eval cases cannot run on native Windows: `claude plugin eval` refuses to start without a sandbox
- The Windows test runs are not complete yet; the guide lists what has passed and what is pending

## Install

From GitHub, inside Claude Code:

```
/plugin marketplace add awslabs/implement-from-spec
/plugin install implement-from-spec@implement-from-spec
```

The same from the shell:

```
claude plugin marketplace add awslabs/implement-from-spec
claude plugin install implement-from-spec@implement-from-spec
```

From a local copy of the repository, add the directory as the marketplace instead, from the directory
that holds the copy: `claude plugin marketplace add ./implement-from-spec`. The install command stays the
same. Make the copy with git where you can: the plugin's `core/.gitattributes` and `skills/.gitattributes` keep
its scripts LF in a checkout whatever `core.autocrlf` says, while a copy made without git (an archive unpacked by
another tool, files copied from a Windows machine) keeps whatever line ends it was given. Keep such a copy LF: with
CRLF, the external-review wrapper and setup's `bootstrap.sh` fail (`set: pipefail: invalid option name`).

`--scope project` on both commands records the plugin in the project's `.claude/settings.json`, to share it
with a team. Installed with `/plugin install` inside Claude Code, the plugin asks for its settings: the
external reviewer and how it authenticates. `claude plugin install` in the shell does not ask; it prints
that the options are not set yet, and their defaults apply until you set them with
`/plugin configure implement-from-spec@implement-from-spec` in a session or with `--config <key>=<value>`
on the install command (for example `--config external_review=bedrock-gpt` to enable the external
reviewer). The defaults keep the external reviewer off, so nothing is sent to a non-Claude model until you
enable it; see [docs/user-guide/external-review.md](docs/user-guide/external-review.md).

Then, in a new session:

```
/implement-from-spec:setup terraform
```

Name the stacks you use (`terraform`, `cdk`, `cloudformation`, `java`, `python`, `external-review` or
`all`). Setup shows each missing tool with its install commands, source and integrity check, installs only
what you approve, and never runs an administrator command itself. Each tool comes from its vendor under
that vendor's licence, not under this plugin's; see "Licence and support".

To update: `claude plugin update implement-from-spec@implement-from-spec`. The plugin's `version` pins
you until you update. A marketplace added from a local path is the exception: Claude Code reads the
plugin in place from your copy (`claude plugin list` shows "Read from: <the copy>"), so `version` pins
nothing and a `git pull` in the copy updates it for the next session.

## Getting started

One run end to end with the Python skill, on a specification of two items. It needs no AWS account and no
third-party package: python3, git, Claude Code, and uv or pipx (setup offers the missing one).

**1. Get the plugin.** From a local clone, which needs no marketplace:

```
git clone <repository URL> ~/implement-from-spec
```

You load it with `claude --plugin-dir ~/implement-from-spec` (step 3). The flag loads the plugin for that
session only and writes nothing to your settings, so start each session of this walkthrough with it.
Once the repository is published, install it instead with the two commands under "Install"
(`/plugin marketplace add awslabs/implement-from-spec`, then
`/plugin install implement-from-spec@implement-from-spec`) and leave the flag off.

**2. Create a tiny project.** A skill works in a git work tree with at least one commit:

```
mkdir textkit && cd textkit && git init
mkdir -p specification/functional
```

`CLAUDE.md`, the project's rules:

```markdown
# textkit

- Python 3.9 or later, standard library only: no third-party packages
- Code in `textkit/`, tests in `tests/`, one test module per code module
- Tests: `python3 -m unittest discover -s tests -v`
```

`.gitignore`, so test runs leave no untracked files:

```
__pycache__/
```

`specification/functional/slug.md`, the two items:

```markdown
# Functional spec: slugs

**SPEC-F001 — Slug from a title.** `textkit/slug.py` provides `slugify(title)`. It returns the title in
lower case, with every run of characters other than `a` to `z` and `0` to `9` replaced by one hyphen, and
no leading or trailing hyphen. `slugify("Hello, World!")` returns `hello-world`.

**SPEC-F002 — Nothing left.** `slugify` raises `ValueError` when no letter or digit remains, for example
for `slugify("!!!")`.
```

Then commit:

```
git add -A && git commit -m "Specification"
```

The commit needs a git identity. On a machine where git has none yet ("Author identity unknown"), set it
with `git config --global user.name "Your Name"` and `git config --global user.email you@example.com`, then
commit again.

[docs/spec-format.md](docs/spec-format.md) describes every input format the skills accept.

**3. Start Claude Code in the project.** The external reviewer is off by default, so nothing leaves your
machine for a non-Claude model:

```
claude --plugin-dir ~/implement-from-spec
```

Enabled later (`external_review = bedrock-gpt`), the review stage also calls GPT-6 Astra on Amazon Bedrock
with your AWS credentials ([docs/user-guide/external-review.md](docs/user-guide/external-review.md)).

**4. Check the tools.** In the session, type:

```
/implement-from-spec:setup python
```

Setup checks, read-only, what the Python skill needs, shows the install commands for anything missing,
and installs only what you approve. Only you can start it. Answer it like this:

- Setup reads the external reviewer's setting first and, since nothing is configured, says what the
  optional reviewer would send to Amazon Bedrock. When setup offers to enable the external reviewer,
  reply `no`: it stays off and needs no tools. Skipping the question leaves it off too
- When it lists `uv` as the required gap and asks what to install, reply `uv` (`all` does the same: it
  means the required gaps only). Setup installs an optional tool it mentions, such as the AWS CLI or the
  AWS SAM CLI, only when you name it, and neither is needed here
- Claude Code then asks permission to run setup's `install.py ... --apply` command, with the plan's
  summary. Allow it; declining installs nothing

When nothing required is missing, setup says so and installs nothing. Setup installs uv into
`~/.local/bin` and never edits your shell profile: when its report names a directory to add to PATH, add
it to your profile. The skills' own tool check looks in those directories anyway, and this project runs
nothing through uv, so you can go on in the same session; a project whose commands do (`uv run ...`)
needs the directory on PATH before its session starts.

**5. Implement.** Type:

```
/implement-from-spec:implementing-python-from-spec . specification/functional/slug.md
```

The skill reads the items and `CLAUDE.md`, posts a short "what I read", writes the plan to
`ai-planning/<slug>.plan`, checks it with `spec-trace.py plan`, and asks: *"Does this plan look right?
Reply approve (or approve <plan name>) to proceed, or tell me what to change."* Until you answer, the gate
denies every write outside `ai-planning/` and `.claude/`. Read the plan: its Scope is `SPEC-F001,
SPEC-F002`, and its tasks name the files each one owns and the tests that prove it.

**6. Approve.** Reply with one word:

```
approve
```

The skill keeps a ledger next to the plan, writes each test first and records its failing run, writes
`textkit/slug.py`, runs the tests from `CLAUDE.md`, verifies both items, runs `spec-trace.py code`, and
reviews the change with its Claude lens reviewers, its security reviewer and the dependency audit, which
passes with nothing to match, since the project declares no third-party package. It ends with a report headed
`## <Feature>: implemented (not deployed)`, with a line "External review: off (configuration)" after the
Review line, and whose last lines give the status (`implementation complete`) and the next steps.

**7. Check the result yourself:**

```
git status
python3 -m unittest discover -s tests -v
```

The changed files are the ones the plan's tasks own, plus `ai-planning/`. For a real stack, read its user
guide under [docs/user-guide/](docs/user-guide/) first; each guide describes the repository layout its
skill expects.

## Skills

- `implementing-terraform-from-spec`: Terraform modules, environment wiring, variables, outputs and IAM
  policy documents; ends at a targeted plan with zero destroys. Guide: [terraform.md](docs/user-guide/terraform.md)
- `implementing-cdk-from-spec`: AWS CDK v2 apps in Python or Java; ends at a change-set diff that replaces
  nothing that exists. Guide: [cdk.md](docs/user-guide/cdk.md)
- `implementing-cloudformation-from-spec`: CloudFormation YAML templates, Guard rules, template tests and
  parameter files; ends at validated templates. Guide: [cloudformation.md](docs/user-guide/cloudformation.md)
- `implementing-java-from-spec`: Java services, Lambda functions and libraries with JUnit tests, through the
  project's Maven or Gradle wrapper. Guide: [java.md](docs/user-guide/java.md)
- `implementing-python-from-spec`: Python Lambda handlers, Strands agents on AgentCore, libraries and
  scripts with their tests. Guide: [python.md](docs/user-guide/python.md)
- `spec-handling`: creates and maintains the specification itself. For a project without one it derives a
  baseline from the existing code (functional and non-functional items, architecture, deployment, feature
  list, test cases and a generated traceability report under `specification/`); for a project that has
  one it adds, changes or strikes items in the layout and format already there. The implementing skills
  call it, and you can start it on its own. Guide: [specification.md](docs/user-guide/specification.md)
- `reviewing-java-changes`: a two-stage review of any Java change, with or without a plan, with a Claude
  code reviewer, a Claude security reviewer and a dependency audit against public advisory data; also the
  review step of the Java skill
- `reviewing-python-changes`: a two-stage review of any Python change, with four Claude lens reviewers
  (specification fidelity, failure handling with the AWS runtime and logging, types and design, tests), a
  Claude security reviewer and a dependency audit of the lock and pin files against public advisory data;
  also the review step of the Python skill
- `reviewing-terraform-changes`, `reviewing-cloudformation-changes` and `reviewing-cdk-changes`: the same
  two-stage review for infrastructure code changed outside the implementing skills, with read-only checks
  (fmt and validate, cfn-lint and cfn-guard, synth) and no deploy; also the review step of the three
  implementing skills. A Claude security reviewer applies one shared AWS IaC security catalogue to all
  three stacks, a hardened offline Checkov gate scans the Terraform roots, templates or synthesised CDK
  templates, the plugin's own Guard security baseline checks CloudFormation and synthesised CDK templates,
  and a dependency audit reads the Terraform provider and module declarations and lock files, or a CDK
  app's Python or Java dependencies
- `setup`: checks and installs the command-line tools, and offers to enable the optional external
  reviewer (it never turns it on itself); only you can start it
- Reviewer skills, loaded only inside a review: `code-reviewer` (any stack), `iac-security-reviewer`
  (CloudFormation and CDK), `reviewing-terraform-code` (Code Reviewer for HashiCorp Terraform),
  `reviewing-terraform-security` (Security Reviewer for HashiCorp Terraform) and
  `running-external-review` (runs the external review command and returns its output verbatim; while
  the reviewer is off, the command sends nothing and prints "External review: off (configuration)")

The second stage of every review is the external reviewer, which runs only when you enable it.

Each skill except the reviewer skills appears as `/implement-from-spec:<skill>`. Claude also starts the
implementing and reviewing skills on its own when a request matches ("implement SPEC-F012 in this repo").

The plugin ships no agents. Each review step dispatches one generic subagent per reviewer, in one message
so they run in parallel (the CDK review in two waves: its IaC security reviewer starts when the app is
synthesised), and each subagent first loads its reviewer skill with the Skill tool.
The reviewer skills are read-only, and the review-isolation hook enforces it with an allowlist: a subagent
that loaded a reviewer skill may use Read, Grep, Glob, read-only shell commands (`grep`, `rg`, `sort`, `wc`,
`file`, `diff` and `find` only with their listed read-only options) and a few bookkeeping tools (the task list, tool search, its hand-back), and
every other tool is denied, so it cannot edit, fetch, start
agents or run anything else, and it reads only the repository, the plugin and the review snapshot. The approval gate sees every subagent's tool
calls, and the orchestrator compares the work tree before and after the review. Each review is bound to
a snapshot of the change and opens with a state block (recommendation, verification, approval required,
risk, rollback); see `docs/user-guide/external-review.md`, "The review around it".

## Use

From a session inside the project repository:

```
/implement-from-spec:implementing-terraform-from-spec . specification/functional/queue.md
```

The arguments are the repository and the input: SPEC IDs, a specification file, or a feature spec under
`ai-planning/`. Plain words work too. The skills accept these input forms:

- Structured items `SPEC-<SVC>-n` under `docs/specifications/`
- `SPEC-Fxxx` (functional) and `SPEC-NFxxx` (non-functional) items under `specification/`, optionally
  with `TC-xxx` test cases
- A feature spec, `ai-planning/<feature>.md`, or a request in plain words, which says what to build, not
  how. Its requirements become new items of the project's specification, with the next free IDs

A project with no specification at all works too: the first run derives one from the code and asks you
to approve it together with the plan ([specification.md](docs/user-guide/specification.md)).

Review the plan, reply `approve`, and the skill implements. Deploying stays yours: the report ends with
the exact command.

What a skill writes in your repository besides the change: `ai-planning/<slug>.plan`,
`ai-planning/<slug>.ledger.md`, the specification draft `ai-planning/<slug>.spec/` when the change adds or
changes specification files, and for an amendment `ai-planning/<slug>.r<N>.approved.md`, a snapshot of
the plan you approved before. After approval the drafted files are written into place unchanged, and
the generated traceability report and the documents the draft does not contain follow the code in the
same change.

## MCP servers

Not bundled. Add them to your user or project MCP configuration, for example in `.mcp.json`:

```json
{
  "mcpServers": {
    "aws-documentation": {
      "command": "uvx",
      "args": ["awslabs.aws-documentation-mcp-server@1.2.3"],
      "env": {"FASTMCP_LOG_LEVEL": "ERROR", "AWS_DOCUMENTATION_PARTITION": "aws"}
    },
    "terraform": {
      "command": "docker",
      "args": ["run", "-i", "--rm", "hashicorp/terraform-mcp-server:1.3.0"]
    }
  }
}
```

`uvx` comes with [uv](https://docs.astral.sh/uv/). Both servers are pinned to a released version (the
AWS Documentation server 1.2.3 is the PyPI release of 2026-10-13); raise a pin deliberately. Without the Terraform server the Terraform skill reads
the Terraform Registry documentation online. Without the AWS Documentation server the CloudFormation and
CDK skills fetch `docs.aws.amazon.com` pages directly; the other skills expect the server.

## Behaviour to know

- **The plugin needs python3.** Its PreToolUse hook runs on every tool call and blocks the call when it
  cannot start: with `python3` missing or broken, every tool call of every session with the
  plugin enabled is blocked, Read included, until `python3` is fixed or the plugin is turned off in
  `enabledPlugins` of your Claude settings (Claude Code 2.1.295 or later; older releases let the calls run
  ungated, so there is no gate and no reviewer isolation). Setup checks for it. On native Windows the fix is
  setup's `python3` link, run outside Claude Code (see "Native Windows")
- **Starting again.** After `claude --resume` or in a new session, start the skill again before it
  writes, so the gate knows the repository
- **Subagents.** Writing subagents are dispatched only after approval, and their brief carries the same
  restrictions
- **External review is off by default.** The report then says "External review: off (configuration)"
  and the Claude review runs alone. Enable it in `/config` (`external_review = bedrock-gpt`): every review
  then sends the plan, the rules files, the review focus, the specification files in scope and the
  filtered change to GPT-6 Astra on Amazon Bedrock, in your AWS account. Without access the report says
  "External review: not run (<reason>)" and the Claude review still runs. Details:
  [docs/user-guide/external-review.md](docs/user-guide/external-review.md)
- **Java, Python and CDK reviews download public advisory data.** The dependency audit of every Java,
  Python and CDK review, and the Java, Python and CDK skills' dependency check at plan time, match the
  project's (or the CDK app's) dependencies against the public OSV Maven or PyPI export, each downloaded
  anonymously at most once a day into `~/.local/state/implement-from-spec/advisories/`; nothing about the
  project is sent. Only you can
  switch it off (`dependency_audit = off` in `/config`). Details, and how to import the data on a machine
  without internet access: [docs/user-guide/java.md](docs/user-guide/java.md) and
  [docs/user-guide/python.md](docs/user-guide/python.md). The Terraform audit uses no advisory data and no
  network
- **IaC reviews run Checkov offline.** The Checkov gate of every Terraform, CloudFormation and CDK review
  scans a private copy of the files with an environment built from nothing, Checkov's update check and
  module downloads off, and no platform call, so the scan sends nothing about the project. A missing
  Checkov, or one outside `>=3.3.19,<3.5`, leaves the review's security verification incomplete with the
  install command. Details: [docs/user-guide/terraform.md](docs/user-guide/terraform.md#security-checks)
- **Installs outside setup are not questioned by default.** Setup's own install command, `install.py --apply`,
  always asks and shows the plan of the dry run you saw. The scan for installs by other means (winget, msiexec,
  choco, scoop, dism, the `Install-*` and `Add-Appx*` cmdlets, an installer package, a downloaded script the
  command runs, a PowerShell program named by an expression) is off by default and is the plugin option
  `install_scan = on` in `/config`: it is a lexical guess, so it can ask about a command that installs nothing.
  Details: [docs/user-guide/windows.md](docs/user-guide/windows.md#installs-outside-setup)
- **Hook timing log (opt-in).** With `IFS_HOOK_TIMING_LOG` set to a file name such as `hooks.tsv`, every hook
  appends a tab-separated line per check (UTC start time, check, tool, agent id, duration in milliseconds,
  session id) to that file in `~/.local/state/implement-from-spec/hook-timing/`, on native Windows in
  `%LOCALAPPDATA%\implement-from-spec\hook-timing\`; a value that is not a plain `.tsv` name in that directory
  turns nothing on. The log stops at 64 MiB. An append that fails is counted in `hooks.failures.tsv` beside
  it, one line each (UTC time, error class, message, capped at 1 MiB), so `wc -l` on that file (on Windows
  `(Get-Content <file>).Count`) is the number of appends lost, each one hook call's lines; when the directory
  itself is refused, neither file is written. Neither the doctor nor the session notice reads these files. Details:
  [docs/user-guide/windows.md](docs/user-guide/windows.md#the-hook-timing-log)
- **Cost.** On a subscription the skills spend plan usage; with an API key or on Amazon Bedrock they are
  billed per token. When enabled, the external review is billed to the AWS account it runs in, at the
  model's Bedrock price
- **State outside your repository.** The gate keeps its state in the plugin's data directory
  (`~/.claude/plugins/data/<id>/spec-approval-gate/`). External reviews are saved in the review home:
  `$SPEC_REVIEW_HOME` when set, else `~/.local/state/spec-external-review/` (or under `$XDG_STATE_HOME`).
  Setup keeps its doctor result and install journal in `~/.local/state/implement-from-spec/` (or under
  `$XDG_STATE_HOME`), and so do the review snapshots (`review-snapshots/`: what each review read, its
  briefs, gate results and findings) and the records of each session that started a gated skill or a
  reviewer (`active/`, from your home directory alone, never `$XDG_STATE_HOME`), as do the Java
  review's advisory data and build-tool output (`advisories/`, `dependency-audit/`, also from your home
  directory alone); the reviewer registrations are in the plugin's data directory
  (`review-isolation/`). On native Windows every one of these `~/.local/state` locations is under your local
  application data folder instead (`%LOCALAPPDATA%\implement-from-spec\` and
  `%LOCALAPPDATA%\spec-external-review\`; [docs/user-guide/windows.md](docs/user-guide/windows.md)).
  Nothing is written into the project except the files listed under "Use"

## Uninstall

Remove the tools setup installed first, if you want them gone: run `/implement-from-spec:setup` and ask
it to run `install.py --uninstall`, which removes only what setup installed in user scope, with the same
dry run and approval as an install. Its record lives in `~/.local/state/implement-from-spec/`, which
uninstalling the plugin does not delete.

```
claude plugin uninstall implement-from-spec@implement-from-spec
rm -r ~/.local/state/spec-external-review ~/.local/state/implement-from-spec
```

On native Windows the second line is
`Remove-Item -Recurse "$env:LOCALAPPDATA\implement-from-spec", "$env:LOCALAPPDATA\spec-external-review"`, and
the `python3.exe` link setup created stays until you delete it.

Uninstalling deletes the plugin's saved settings and its data directory, which holds the gate state
(`--keep-data` keeps the directory). The second line removes the saved external reviews, setup's state, the
review snapshots and the activation records.

## Documentation

- Per-stack guides: [Terraform](docs/user-guide/terraform.md), [CDK](docs/user-guide/cdk.md),
  [CloudFormation](docs/user-guide/cloudformation.md), [Java](docs/user-guide/java.md),
  [Python](docs/user-guide/python.md)
- [Specification handling](docs/user-guide/specification.md): how a specification is found, created
  from existing code and extended; [specification input formats](docs/spec-format.md)
- [External review](docs/user-guide/external-review.md): settings, states, credentials, what is sent
- [Model providers](docs/user-guide/providers.md): subscription, API key, Amazon Bedrock
- [Native Windows](docs/user-guide/windows.md): prerequisites, shell configurations, state, known limits
- [Customer hand-off](docs/customer-handoff.md): one page for teams adopting the plugin
- [Design notes](docs/design-notes.md): decisions and the evidence behind them
- The shared workflow every skill follows: [core/contract.md](core/contract.md)

## Development

The unit tests, the skill evals, the security scans and the container tests are kept in the maintainers'
development repository and are not part of the released plugin. A maintainer runs all of them before
every release and before merging a pull request ([CONTRIBUTING.md](CONTRIBUTING.md)). The tests run
on the newest stable Python 3 release only, on every host. The minimum versions under
[Requirements](#requirements) are what the code is written for; they are not tested one by one. The plugin's
manifests can be checked from a copy of the plugin with no AWS or model call:

```
claude plugin validate . --strict
```

## Maintainers

Owned and maintained by the AGS-NAMER-FSI-GF team. Owner: Denis Demichev.

## Licence and support

implement-from-spec is licensed under the Apache License 2.0, all of it: scripts, hooks, skills and
documentation. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

The tools `/implement-from-spec:setup` installs are not part of the plugin. Each one, for example the AWS
CLI, Terraform, cfn-lint or Checkov, is downloaded from its vendor when you approve it and comes under
that vendor's licence, not under this plugin's; check it before you install. HashiCorp Terraform 1.6 and
later is licensed under the Business Source License 1.1, which is not an OSI-approved open-source licence.

The plugin is provided "as is". You remain responsible for testing, deploying and supporting what it
produces. Issues are answered on a best-effort basis.

- [Contributing](CONTRIBUTING.md): issues, pull requests and the local checks a change must pass
- [Security](SECURITY.md): report a vulnerability to AWS Security, never in a public issue
- [Code of Conduct](CODE_OF_CONDUCT.md)
- [Changelog](CHANGELOG.md)

## Acknowledgements

Four reviewer skills (`code-reviewer`, `iac-security-reviewer`, `reviewing-terraform-code` and
`reviewing-terraform-security`) first followed the structure of reviewer prompts in
[Everything Claude Code](https://github.com/affaan-m/everything-claude-code). They have since been
rewritten for this plugin.
