# Terraform

`implement-from-spec:implementing-terraform-from-spec` implements Terraform infrastructure (modules,
environment wiring, variables, outputs, IAM policy documents) from specification items or a feature spec.
It ends at a targeted plan with zero destroys. Applying stays in your hands.

## Requirements

- terraform 1.6.0 or later on PATH (setup's minimum)
- Recommended: Checkov `>=3.3.19,<3.5`, for the review's Checkov gate. Without it every review, and the
  review step of every implementation, ends with security verification incomplete (see "Security
  checks"); it never blocks a run. Checkov itself needs a Python 3.10 to 3.13
- Optional: TFLint, when the project configures `.tflint.hcl`
- Optional: the AWS CLI v2, for read-only checks of the target account; required only for the external
  reviewer in `aws-profile` mode
- The AWS Documentation MCP server; the Terraform MCP server when you have it, otherwise the skill reads
  the Terraform Registry documentation online

Check and install with `/implement-from-spec:setup terraform`. Setup reads each tool's minimum version
and install recipes from [`core/deps/dependencies.json`](../../core/deps/dependencies.json), shows every
gap with its exact commands, and installs only what you approve. The skill checks the same tools,
read-only, at the start of every run, and stops before planning when a required one is missing.

When setup lists the gaps it asks what to install: name the required tools (the optional ones are not
needed to run the skill), then allow setup's `install.py ... --apply` command when Claude Code asks for
permission. Setup installs user-scope tools into directories such as `~/.local/bin` and never edits your
shell profile: add the directories its report names to PATH. The skill's tool check looks in them anyway,
but the project's own commands need them on PATH.

## What the project should have

- A `CLAUDE.md` that names the AWS profile every Terraform command runs under. Without one, the skill asks
  before the first plan, because the default profile may be another account
- The project's **architecture invariants** in `CLAUDE.md`: rules that silently break the stack when
  "tidied up". The skill treats them as blocking. A design that needs to break one stops for you
- A layout the skill can follow. With nothing documented it assumes the default: a `bootstrap/` root for
  remote state, an `environment/` root that wires modules, `envs/` for backend and variable files, and
  `modules/`. Resource modules export IAM policy JSON; only the compute module (or the project's
  documented attachment point) creates roles and attachments
- The specification items: a `specification/` tree with `functional/` (`SPEC-Fxxx`) and `non-functional/`
  (`SPEC-NFxxx`) topic files, structured `SPEC-<SVC>-n` items under `docs/specifications/`, or a feature
  spec under `ai-planning/`. [spec-format.md](../spec-format.md) gives the rules for each
- A `.gitignore` that covers `.terraform/`, plan files and local state: after implementation every
  changed or untracked file must belong to a task (see "How a run goes", step 7)
- Optional: a cost baseline, for example `ai-planning/costs.md`. The report gives the cost delta against it

## The specification

Every run starts by finding the project's specification (`spec-layout.py detect`): `specification/`,
`docs/specifications/` or `docs/SPECIFICATION.md`, or a file elsewhere that you confirm when detect names
it as a candidate. The skill follows it as written and extends it in place, in its own layout and
format: a requirement it lacks becomes a new item with the next free ID, and an item the change must
alter or reverse is changed or struck through, never silently. Only a project with no specification
gets a first one in `specification/`, derived from the existing code. Every specification file the
change adds or changes is drafted under `ai-planning/<slug>.spec/`, recorded in the plan's
`## Specification changes` with the draft's digest, and written into place first after your `approve`;
the last wave then brings the living documents and the generated traceability report in line with the
code. The `spec-handling` skill does this work: see [specification.md](specification.md).

## How a run goes

1. Ingest: the spec, the invariants, the pattern module, `versions.tf` in every root, the environment
   wiring, the example tfvars and the provider documentation of every resource type. Open questions about
   live account state become pre-apply manual checks in the plan; the skill does not query AWS while
   planning. It posts a short "what I read"
2. Plan: `ai-planning/<slug>.plan`, with no HCL, policy JSON or pseudocode. Every provider and module the
   plan names is checked against the declaration rules before you approve (`dependency-audit.py check`,
   see "Security checks"); a broken rule becomes an open question or an approval line, never a silent
   change
3. Analysis gate: `spec-trace.py plan` and `spec-layout.py check`, then a self-review of the module pattern,
   naming, IAM least privilege, safety invariants (public access blocks, `prevent_destroy` where data lives,
   no existing `lifecycle` block touched) and scope
4. Your `approve`
5. Implementation in waves. Test first means a `terraform test` run with `command = plan` or mock
   providers, or a `check` or `validation` block, that fails before the resource exists. `terraform fmt`
   and `validate` run after each module and on the root after each wave
6. A targeted plan of the new modules. Required: zero destroys, zero changes to existing resources apart
   from the documented IAM attachment point, and additions that match the plan. Anything unexpected stops
   the run. A full plan of the root is run before the report claims the change destroys nothing anywhere;
   without one, the report says global effects are unverified
7. Verification of each item and `spec-trace.py code`. Besides the owned files and their tests, it fails
   every file changed against `HEAD` that no task owns and that is not under `ai-planning/`
   (`unowned-change`). A write outside the plan is an amendment you approve, never a ruling the skill
   makes alone
8. Review, after a sync of the specification, the cost file and `CLAUDE.md` (so the reviewed snapshot
   holds them): the `reviewing-terraform-code` (Code Reviewer for HashiCorp Terraform) and
   `reviewing-terraform-security` (Security Reviewer for HashiCorp Terraform) skills (Claude, each loaded by
   its own generic subagent), applying the skill's
   `references/review.md`, the checks of
   [`reviewing-terraform-changes/references/review-dimensions.md`](../../skills/reviewing-terraform-changes/references/review-dimensions.md)
   and, for security, the shared AWS IaC security catalogue, and, when you enable it, the external
   reviewer (off by default), in parallel. Beside them the main conversation runs the Checkov gate and the
   Terraform declaration audit ("Security checks")
9. Re-validation after the fixes, with the Checkov gate and the declaration audit run again on the new
   snapshot
10. The report, with the plan counts, the cost delta and the apply command for the operator

On native Windows steps 5 and 6 run differently: no single Windows command clears the environment of a
child Terraform in a form the approval gate can analyse, so `validate` runs only in the review's private
scratch copy (through `core/scripts/tf-scratch.py`), and the targeted plan and `terraform test` are your step,
not the skill's ([windows.md](windows.md#terraform-plan-and-test)).

A provider version a new resource needs is said prominently in the plan, because you must run
`terraform init -upgrade`.

## What asks first

The gate asks before each of these, before and after plan approval:

- `terraform` or `tofu` `apply`, `destroy`, `import`, `taint`, `untaint`, `force-unlock`, `refresh`,
  `state rm`, `state mv`, `state push`, `state replace-provider`, `workspace delete`
- `plan` and `test`: a plan reads live state under whatever AWS profile is active, so you confirm the
  account; `terraform test` applies by default unless its run blocks use `command = plan` or mocks
- `init -migrate-state`
- Every mutating `aws` CLI call. Read-only calls (`describe`, `list`, `get` and similar) and
  `aws sts get-caller-identity` run without asking

`fmt`, `validate` and `state list` run without asking. In a gated session the rules of all five
implementing skills apply together, so for example a package install also asks.

Before you approve the plan, the gate also denies every write in the repository outside `ai-planning/` and
`.claude/` (README, "The approval gate").

When a prompt comes up for a live read the approved plan names (the targeted plan, the full plan of the
root), that prompt is the confirmation: the skill does not ask again in the conversation. If you decline,
or the session cannot answer (no credentials, a non-interactive run), the skill records the plan as not
run in the ledger with the command for you to run, goes on to verification and review, and the report
says so. A dependency install the plan names that you decline is not retried and gets no substitute: the
tasks that need it are marked `blocked`, the others are finished, and
the report's status is "verification incomplete (<command> denied)" (contract section 12).

## Security checks

Every Terraform review, the implementing skill's review step included, judges security three ways, and
each fix round repeats all three. The implementing skill never runs the Checkov gate or the declaration
audit itself: both run in the review it invokes (step 8), and its report carries the review's status
lines.

**The security reviewer.** `reviewing-terraform-security` reviews the change's Terraform files (`.tf`,
`.tf.json`, `.tfvars`, the lock file, and the policy JSON and templates the HCL loads) against the shared
catalogue
[`iac-security-reviewer/references/security-dimensions.md`](../../skills/iac-security-reviewer/references/security-dimensions.md),
which the CloudFormation and CDK reviews use too: 95 rules `IAC-SEC-nn` in 12 groups, for `hashicorp/aws`
6.x. It reads the groups whose trigger the change meets (IAM identity policies, secrets and state, and the
supply chain always apply), cites one rule per finding and gives every group's outcome on its `Groups:`
line. A control that is a policy choice, such as AWS WAF, a customer managed key, IAM database
authentication or an upper bound on a root provider constraint when the lock file is committed, is a
finding only when your specification, your project's rules, a stated compliance regime or a demonstrated
exposure requires it; otherwise it is at most a question, a Nit marked `unsure`. Your project's rules
choose among safe forms and settle conventions; they never waive a hazard.

**The Checkov gate.** `core/scripts/iac-scan.py` runs Checkov on every root module the change touches,
whole, with the local modules it calls from inside the repository, and runs Checkov's secrets check over
the same files. The script finds the roots itself: each changed directory is scanned inside every root
module that reaches it through local module sources (a changed child module through the roots that call
it, never a second time on its own), and a directory no root reaches is its own root. The review names
roots of its own (`--root`) only when you name them in the conversation, because a hand-picked set can
leave a changed module out while the scan still reads complete. It works on a private, read-only copy of
the files: no `.checkov.yaml`, no `.terraform/`
and no link that leaves the repository is copied, nothing is downloaded, no module is fetched, and no
Terraform command runs. Every failing check is compared with the base revision and graded under the
catalogue rule it maps to, never by Checkov's own severity. The plugin's map
([`core/scripts/iac_scan_map.json`](../../core/scripts/iac_scan_map.json)) gives each check a
disposition: `gate` (a new failure fails the gate), `conditional` (judged against the rule's *Applies
when*, for example a customer managed key check; never fails the gate alone) or `informational` (not a
finding under the catalogue, such as a missing explicit S3 encryption configuration; listed, never
fails). A check the map does not hold is listed as "severity unclassified, triage required": the review
dispositions it, and it neither fails the gate nor keeps it from passing. A CloudFormation template
written inline in an `aws_cloudformation_stack`'s `template_body` heredoc, or a file named `*.tf.json`
that is really a CloudFormation template, is Terraform's own file to this scan: it gets only this
Checkov scan, never the CloudFormation review's gate or the Guard baseline, and Checkov's Terraform
framework does not evaluate the string as a CloudFormation template; you judge it by hand. The status
line is the first entry of its report and appears on the review's `Read-only checks:` line:

- `pass`: complete coverage and no new failure of a `gate` check
- `fail`: a new failure of a `gate` check, whatever the coverage. It is a red gate: the review is Blocked
  until the code is fixed or you accept the entry. A suppression such as `#checkov:skip=CKV_AWS_20` does
  not turn it into a pass; the review judges the hazard as if the suppression were absent, and the
  suppression itself under IAC-SEC-92
- `incomplete`: coverage partial (a parse error, nothing scanned, an excluded file, a local module outside
  the repository)
- `not run`: no usable Checkov, with the install remedy

Checkov's secret detectors match known secret formats and miss others: in the plugin's tests they did not
flag made-up keys in an AWS provider block. The declaration audit's IAC-DEP-09 checks that case
mechanically, and the security reviewer judges every secret under IAC-SEC-60 whatever the scanners say.

**The declaration audit.** `dependency-audit.py audit --ecosystem terraform` reads the provider and module
declarations, the test files Terraform runs for a configuration (`.tftest.hcl` and `.tftest.json`, beside
it and in its `tests` directory: the modules their `run` blocks call and their provider blocks) and every
`.terraform.lock.hcl` as data, the provider blocks of its `.tfquery.hcl` and `.tfquery.json` files, and any
committed `.terraform/modules`, `.terraform/providers`, `.terraform/plugins` or `terraform.d/plugins`
directory, with no Terraform command and no network, and reports ten rules. `--ecosystem terraform`
always: without it, `.tf` and `.tf.json` files select the Terraform audit only when the project holds no
Maven or Gradle build file, no Python lock, pin or declaration file and no Python source at all, so a
Python or Java review of a repository that also holds infrastructure is unaffected. The
review registers the audit for the `terraform` ecosystem, so a run that audits another ecosystem records
`not run (registered ecosystem not audited: ...)`, never a pass. A root module is a directory with a
provider configuration, a backend or a cloud block, or a lock file, and also one that requires providers
or declares resources while no module call of the repository names it. IAC-DEP-01 to IAC-DEP-08 and
IAC-DEP-10 are IAC-SEC-81 findings, IAC-DEP-09 an IAC-SEC-80 finding:

- IAC-DEP-01 (Major for a root with a provider configuration, a backend or a cloud block; Minor for a root
  inferred because nothing calls it): a root module without a dependency lock file
- IAC-DEP-02 (Major): a provider missing from the lock file, or locked with no `h1:` or `zh:` checksum (a
  version pin that pins no content)
- IAC-DEP-03 (Major): a locked provider version outside the declared constraints
- IAC-DEP-04 (Major): a registry module without an exact version
- IAC-DEP-05 (Major): a git source with `depth` in its query (which makes `ref` name a branch or tag to
  git, whatever it looks like) or without exactly one decoded `ref` that is a full commit hash; a
  Mercurial source without exactly one decoded `rev` that is a full 40-hex changeset id
- IAC-DEP-06 (Major; Blocker over plain http): a module archive fetched by URL or from S3 or GCS
- IAC-DEP-07 (Major): a local module source that leaves the repository
- IAC-DEP-08 (Minor): a provider without an explicit source address
- IAC-DEP-09 (Blocker; Minor for an access key id alone): a literal `secret_key` or `token` (or
  `access_key`) in an `aws` or `awscc` provider block. The entry names the argument, file and line, never
  the value; a value from a variable, an interpolation or a function is the security reviewer's to judge
- IAC-DEP-10 (Blocker): a committed `.terraform/modules`, `.terraform/providers`, `.terraform/plugins` or
  `terraform.d/plugins` directory, which Terraform reads in place of the pinned release

Each entry becomes a finding at its catalogue rule's severity, which can differ from the audit's class
where the code decides a case the audit cannot see: a tag ref on a module your organisation owns is Minor
under IAC-SEC-81, while IAC-DEP-05, which cannot see who owns a module, reports it as Major, and the
report gives both. The gate does not follow the finding's severity: a failed audit stays red, and the
review Blocked, until the declaration is fixed or you accept the entry.

A declaration the parser does not read (an interpolated source, a function call, a heredoc) makes the
result partial, never clean, and so do four cases the audit cannot settle: `root module not established` (a
directory that would be a root only because nothing calls it, while a module call that could name it was
not read), `test file not read` (a test file with no configuration beside it or above its `tests`
directory), `query file not read` (a `.tfquery.hcl` or `.tfquery.json` file in a directory with no
configuration file, so its provider blocks were not read) and `too many entries` (more than the audit's
entry limit: a smaller `--project-dir` is the user's remedy, and the entries already found still stand).
The audit has no advisory data for providers or modules in this release: its
status line says "provider advisory coverage not available in this release; module vulnerability coverage
not available", which never means that no advisory exists. Remedies that name `terraform providers lock`
or `terraform init -upgrade` are yours to run, because both download providers. At plan time,
`dependency-audit.py check 'terraform:module:<source>@<version>' 'terraform:provider:<address>@<constraint>'`
judges the rules that need no repository (IAC-DEP-04 to IAC-DEP-08) for what the plan names.

**Other stacks in the change.** When a Terraform change also holds CloudFormation templates or CDK code,
the review hands them to `iac-security-reviewer` and runs their gates too: the one Checkov scan names
every stack the change holds (`--stack terraform,cloudformation`, `terraform,cdk` or
`terraform,cloudformation,cdk`), so one gate record covers the whole change, and the preparation also
registers the Guard security baseline (`Guard security baseline: pending`), which runs as in a
CloudFormation or CDK review ([cloudformation.md](cloudformation.md#security-checks)). The Terraform
review synthesises nothing, so a CDK part without a cloud assembly reads `not run (no synthesised
assembly: ...)` and verification is incomplete. A Python or Java review of a change that holds Terraform
files registers and runs the Checkov gate the same way ([python.md](python.md#the-security-reviewer)).

**Turning a scanner off.** `IFS_IAC_SCAN_CHECKOV=off` in the environment of the session, or of the scan
command alone (ask the review to run the scan with it), makes the gate find no Checkov, for tests and
evaluations that must show the not-run path. The switch only turns
Checkov off: the gate then reports `not run (checkov disabled by IFS_IAC_SCAN_CHECKOV=off: ...)` and
security verification is incomplete, as with no Checkov installed, so it can never make a review pass.

### When security verification is incomplete

The report's status reads `verification incomplete (<what is missing>)` and the review is never clean
when a security check could not finish: the Checkov gate or the declaration audit did not run or covered
the change in part, or the security reviewer left a group `unsure`. A missing check never blocks the run
by itself. To complete it:

- Checkov not installed, or outside `>=3.3.19,<3.5` (3.5 and later is refused until the plugin is tested
  on it): run `/implement-from-spec:setup terraform` and approve the Checkov line. Its recipes come from
  [`core/deps/dependencies.json`](../../core/deps/dependencies.json): `uv tool install --python
  ">=3.10,<3.14" "checkov>=3.3.19,<3.5"`, or `pipx install "checkov>=3.3.19,<3.5"` on a Python 3.10 to
  3.13. The range is a tested compatibility window, not a pin: the gate checks the installed version on
  every run and refuses one outside it; `checkov --version` shows which release you have. Then review again. When the line reads `checkov disabled by IFS_IAC_SCAN_CHECKOV=off`, unset the
  variable
- Coverage partial: the report names each reason. A local module outside the repository is not scanned;
  move it inside the repository, or the root stays partly covered. A declaration the audit cannot read
  keeps its result partial until it is written as a literal
- A root without a lock file: run `terraform providers lock` yourself and commit `.terraform.lock.hcl`

### Accepting a finding

Only you accept a finding, and only in the conversation: name the occurrence id the report prints for
one entry (`CKV_AWS_20@<12 hex digits>` for Checkov, `IAC-DEP-04-<12 hex digits>` for the declaration
audit), for example "accept CKV_AWS_20@4a8286a4e16b". When you say that you accept every entry of a
Checkov check in a root module the report names, the skill passes `<root id>:<check id>` with the root
id the report's `Root` line prints (such as `terraform:envs/prod:CKV_AWS_20`), and `*:<check id>` only when you accept it in every root; a bare check id applies
only while the check's new entries lie in one root. A rule id of the declaration audit (`IAC-DEP-04`)
stands for every entry of it, so the skill passes one only when you accept every entry of that rule. A
secret Checkov found is accepted by its occurrence id only. The skill runs the check
again with `--accept` for every id you have accepted so far, and records the finding as deferred with your
words. An occurrence id is bound to its check, file and resource: an edit that moves or renames the
resource gives it a new id, which you accept again or the fix removes. An acceptance holds for this
review and its fix rounds and is saved nowhere: no repository file, comment, tag or suppression accepts a
finding, and the next review reports it again.

### Former rule ids

The Terraform security checks `TF-SEC-01` to `TF-SEC-09` and the security parts of `TF-PRV`, `TF-MOD`,
`TF-IDM`, `TF-DRF`, `TF-STA` and `TF-DEP` checks moved into the catalogue. Their sections in
`review-dimensions.md` are pointers, and
[`iac-security-reviewer/references/id-migration.json`](../../skills/iac-security-reviewer/references/id-migration.json)
maps every former id to the `IAC-SEC` rules that replaced it, or records that it stays where it was.

## The report

The run ends with the report of contract section 11: the items in scope and whether each was verified,
what changed, every check with its result, the `spec-trace code` counts, the review outcome (snapshot,
change digest, review state, findings fixed, rejected, covered by gate and open, fix rounds,
and the external reviewer's `External review: <state>
(<reason>)` line verbatim), files withheld from the external reviewer, findings that need runtime
verification, the rulings the skill made, amendments, deferred items, the status (`implementation
complete` or `verification incomplete (<what is missing>)`), and the next steps for the operator. For
Terraform it adds the counts of the targeted plan and, when it ran, of the full plan, the cost delta
against the baseline, and the exact apply command. Nothing has been applied.

## Reviewing a change on its own

```
/implement-from-spec:reviewing-terraform-changes . main..HEAD
```

The arguments are the repository and the change: the working tree, a git range, a PR branch, a file list
or a diff file, optionally `--plan ai-planning/<slug>.plan`. The skill runs the same two stages, plus only
read-only checks (`fmt -check`, `validate`, TFLint when present, the Checkov gate and the declaration
audit; never `plan` or `apply`),
verifies every finding against the code, sets severity itself, and returns one Blocker, Major, Minor and
Nit report with a fix per finding, opening with the review state block (snapshot, recommendation,
verification, approval required, risk, rollback; see
[external-review.md](external-review.md#the-review-around-it-snapshot-isolation-state-and-fix-rounds)). Without a plan, its destroy and replacement analysis
comes from the code, and the report says so.

## Out of scope

- Applying, importing or editing state: the operator does
- Live AWS inspection during planning
- CloudFormation projects ([cloudformation.md](cloudformation.md)) and CDK apps ([cdk.md](cdk.md))

A project whose `CLAUDE.md` pins another infrastructure tool stops the skill at ingest, with the name of
the matching skill.
