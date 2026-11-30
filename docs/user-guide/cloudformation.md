# AWS CloudFormation

`implement-from-spec:implementing-cloudformation-from-spec` implements CloudFormation YAML templates,
Guard rules, template tests and parameter files from specification items. It ends at validated templates
and, when a dev change set exists, a replacement check on it. Deploying stays with you or your pipeline.

## Requirements

- `cfn-lint` and CloudFormation Guard (`cfn-guard`), unless the project has its own validate entry point
- The AWS CLI v2, for read-only change-set inspection
- Recommended: `cloudformation-validate` (AWS CloudFormation Validate), which adds offline schema checks
- Recommended: Checkov `>=3.3.19,<3.5`, for the review's Checkov gate. Without it every review, and the
  review step of every implementation, ends with security verification incomplete (see "Security
  checks"); it never blocks a run. Checkov itself needs a Python 3.10 to 3.13
- Optional: TaskCat, only when you opt in, because it creates real stacks
- The AWS Documentation MCP server, or web access to `docs.aws.amazon.com`

Check and install with `/implement-from-spec:setup cloudformation`. Setup reads each tool's minimum
version and install recipes from [`core/deps/dependencies.json`](../../core/deps/dependencies.json), shows
every gap with its exact commands, and installs only what you approve. The skill checks the same tools,
read-only, at the start of every run, and stops before planning when a required one is missing.

When setup lists the gaps it asks what to install: name the required tools (the optional ones are not
needed to run the skill), then allow setup's `install.py ... --apply` command when Claude Code asks for
permission. Setup installs user-scope tools into directories such as `~/.local/bin` and never edits your
shell profile: add the directories its report names to PATH. The skill's tool check looks in them anyway,
but the project's own commands need them on PATH.

## What the project should have

- Templates and parameter files, for example `infra/<stack>.yaml` and `params/`, Guard rules (for example
  under `policies/guard/`) and template tests
- The ownership rules: which specification owns each stack, role and parameter, and the stack order.
  Usually the specifications index and `CLAUDE.md`
- The pipeline's validate stage or a validate script. The skill runs it, since that is what the pipeline
  judges
- The specification items, or a feature spec under `ai-planning/`, in one of the formats of
  [spec-format.md](../spec-format.md)
- A `.gitignore` that covers build and packaging output: after implementation every changed or
  untracked file must belong to a task (see "How a run goes", step 6). The change-set JSON the skill keeps
  as evidence goes under `ai-planning/`, which is exempt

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

1. Ingest: the items, the ownership rules, the existing templates, parameter files, Guard rules and
   tests, the validate stage, and the Template Reference page of every resource type the design uses
2. Plan: `ai-planning/<slug>.plan`, prose only
3. Analysis gate: `spec-trace.py plan` and `spec-layout.py check`, then a self-review of stack fit, quotas
   after `Fn::ForEach` expansion, data protection (both `DeletionPolicy` and `UpdateReplacePolicy` set
   explicitly, since both default to `Delete`), replacement behaviour, IAM, typed and constrained parameters
   with no secret defaults, Guard rules and tests, and scope
4. Your `approve`
5. Implementation in waves. Test first means a Guard rule fixture or a template test that fails before the
   resource exists. After each wave the full validation runs: the project's validate entry point, or
   `cfn-lint`, `cloudformation-validate` when installed, `cfn-guard test` and `cfn-guard validate`, and
   the template tests
6. Verification of each item and `spec-trace.py code`. Besides the owned files and their tests, it fails every
   file changed against `HEAD` that no task owns and that is not under `ai-planning/` (`unowned-change`); a
   write outside the plan is an amendment you approve, never a ruling the skill makes alone. The plugin's
   Guard security baseline then runs once on the verified tree: the skill pins it in a snapshot
   (`review-snapshot.py create`) and runs `core/scripts/iac-scan.py guard` over the templates the plan's tasks
   own, also when the project has its own validate entry point ("Security checks"); a baseline finding on a
   resource the plan adds or changes is a verification failure to fix, followed by a new snapshot and run.
   When the change updates an existing stack and a dev change set exists, the skill inspects it read-only and
   runs the bundled Guard rule on it. The rule fails on every `Modify` whose `Replacement` is `True` or
   `Conditional`, and on every `Remove` whose `PolicyAction` is not `Retain` or `Snapshot`. A failure stops
   the run unless you agreed to that replacement. When no change set is named, or the inspection cannot run,
   the check is recorded as not run, with the commands for you to run, and the run goes on to review; the
   skill never creates a change set to get one
7. Review, after a documentation sync (so the reviewed snapshot holds it): the `iac-security-reviewer`
   skill (security, from the shared AWS IaC security catalogue) and the `code-reviewer` skill
   (everything else), each loaded by its own generic subagent,
   applying the skill's `references/review.md` and the checks of
   [`reviewing-cloudformation-changes/references/review-dimensions.md`](../../skills/reviewing-cloudformation-changes/references/review-dimensions.md),
   and, when you enable it, the external reviewer (off by default), in parallel. Beside them the main
   conversation runs the Checkov gate and the Guard security baseline ("Security checks")
8. Validation again after the fixes, with the Checkov gate and the baseline run again on the new snapshot
9. The report, with the deploy command or pipeline run, the change-set check to run before deploying, and
   read-only smoke commands

Logical IDs, export names and registry keys of existing resources never change: a new logical ID is a new
resource, and the old one is deleted. A change set in a dev account is created only when you ask for one
by name.

## What asks first, and what is refused

The gate asks before each of these, before and after plan approval:

- Mutating `aws cloudformation` calls: `create-stack`, `update-stack`, `delete-stack`, `deploy`,
  `create-change-set`, `execute-change-set` and the rest
- `sam`, `cdk`, `rain` and `taskcat` `deploy`, `test`, `sync`, `destroy`, `delete` and `rm` commands
- Every other mutating `aws` CLI call
- Tool installs through `pip`, `pip3`, `pipx`, `uv`, `brew` or `cargo`, including `python3 -m pip install`

Read-only `aws cloudformation` calls (`describe-*`, `list-*`, `get-*`, `validate-template`,
`estimate-template-cost`, `detect-*`, `wait`) run without asking. In a gated session the rules of all five
implementing skills apply together.

Refused: any `aws cloudformation` call with `--use-previous-template`. With `AWS::LanguageExtensions`, it
reuses the processed template with the old literal parameter values, so new values are silently not
applied.

Before you approve the plan, the gate also denies every write in the repository outside `ai-planning/` and
`.claude/` (README, "The approval gate"). When the gate asks about a live read the approved plan names,
its prompt is the confirmation, and the skill does not ask again in the conversation; declined or unable
to run, the check is recorded as not run with the command for you to run. A tool install the plan names
that you decline is not retried and gets no substitute: the tasks that need it are marked `blocked`, the
others are finished, and the report's status is "verification incomplete (<command> denied)" (contract
section 12).

## Security checks

Every CloudFormation review, the implementing skill's review step included, judges security three ways,
and each fix round repeats all three. The implementing skill also runs the Guard baseline once in its
verification (step 6), and the review runs it again on its own snapshot; it never runs the Checkov gate
itself, which runs in the review it invokes (step 7), and its report carries the review's status lines.

**The security reviewer.** `iac-security-reviewer` reviews the change's templates and parameter files
against the shared catalogue
[`iac-security-reviewer/references/security-dimensions.md`](../../skills/iac-security-reviewer/references/security-dimensions.md),
which the Terraform and CDK reviews use too: 95 rules `IAC-SEC-nn` in 12 groups, SAM included. It
resolves intrinsics, parameters and every `Fn::If` branch before it judges, reads the groups whose
trigger the change meets (IAM identity policies, secrets and state, and the supply chain always apply),
cites one rule per finding and gives every group's outcome on its `Groups:` line. The code reviewer
applies the catalogue's retention and deletion rules (IAC-SEC-34 to IAC-SEC-38) in its Data safety group
too, and the review merges the two. A control that is a policy choice, such as AWS WAF, a customer managed
key or IAM database authentication, is a finding only when your specification, your project's rules, a
stated compliance regime or a demonstrated exposure requires it; otherwise it is at most a question, a Nit
marked `unsure`. Your project's rules choose among safe forms and settle conventions; they never waive a
hazard.

**The Guard security baseline.** The plugin's own Guard rules,
[`rules/security-baseline.guard`](../../skills/implementing-cloudformation-from-spec/rules/security-baseline.guard),
run through `core/scripts/iac-scan.py guard`, which calls `cfn-guard validate` once per template the change
adds or modifies (and each template `--template` adds to them), on a private copy, and reads only Guard's
structured JSON. They check six catalogue hazards mechanically:

- IAC-SEC-20: a declared `PublicAccessBlockConfiguration` with a flag that is not `true`
- IAC-SEC-40: security group ingress from `0.0.0.0/0` or `::/0` to every port, or to an administration or
  database port (22, 3389 and the database and search ports the rule file lists, such as 3306, 5432 and
  6379), inline or as a standalone `AWS::EC2::SecurityGroupIngress`, enclosing ranges included
- IAC-SEC-27: an RDS cluster, or an instance outside a cluster, without `StorageEncrypted: true`. An
  instance whose `DBClusterIdentifier` is conditional (an `Fn::If` that can return `AWS::NoValue`) is an
  unknown, so a conditional cluster never skips the check
- IAC-SEC-47: a launch template that does not set `HttpTokens: required`. A template that leaves
  `HttpTokens` unset or optional while `HttpEndpoint` is an intrinsic is an unknown
- IAC-SEC-34: a stateful resource without a retaining `DeletionPolicy` and `UpdateReplacePolicy`. `Snapshot`
  retains only on the types CloudFormation can snapshot: on another type, such as a DynamoDB table, it is
  a finding, since CloudFormation deletes that resource. `UpdateReplacePolicy: Snapshot` on a DocumentDB
  cluster, which CloudFormation's two attribute pages list differently, is an unknown
- IAC-SEC-60: a literal value in a property that carries a secret: `MasterUserPassword` of an RDS
  instance or cluster, a DocumentDB cluster or a Redshift cluster, an ElastiCache replication group's
  `AuthToken`, an AWS Managed Microsoft AD `Password`, an IAM user's `LoginProfile` password. A
  `{{resolve:secretsmanager:...}}` or `{{resolve:ssm-secure:...}}` reference, a `Ref` to a parameter
  (whose `NoEcho` the reviewer judges) and a service-managed password pass. A secret built by `Fn::Sub`,
  a plaintext `ssm` reference, or a three-part `Fn::Join` whose middle part is anything but a `Ref` to a
  resource of the template is an unknown

Each result is compared with the base version of the template, so a finding the change did not introduce
is reported as pre-existing. The review reassesses a pre-existing entry on a resource the change modifies,
as it does Checkov's: a hazard the change keeps, widens or makes reachable there is the change's finding.
Guard resolves nothing: a value given by `Ref`, `Fn::If` or another intrinsic
is an unknown, and a template with a `Transform` (SAM, `AWS::LanguageExtensions`, a macro) is unknown as a
whole. An unknown is never a pass: the security reviewer judges the resource, and the baseline's coverage
is incomplete. A review makes no AWS call to fetch the processed template; to complete the coverage,
produce it yourself (for example with `aws cloudformation get-template --template-stage Processed`) and
commit it with the change, or have the review add it with `--template`, which evaluates it beside the
templates the change adds or modifies, never instead of them.
The baseline reads no exception from the repository: tags, `Metadata` and Guard `SuppressedRules` waive
nothing. It runs beside your project's own Guard rules, never in their place.

Every review registers the baseline as a required gate (`guard-security-baseline`, with its coverage
record `guard-security-baseline-coverage`): preparation prints `Guard security baseline: pending`, and the
script's status line replaces it on the `Read-only checks:` line:

- `pass`: every template evaluated, no unknown, and no finding the change introduced
- `fail`: a finding the change introduced, or whose attribution is unknown, that you have not accepted.
  It is a red gate: the review is Blocked until the template is fixed or you accept the entry
- `incomplete`: no such finding, but an unknown or a template Guard could not evaluate
- `not run`: no usable `cfn-guard`, no template, or a pasted diff, with the remedy

**The Checkov gate.** `core/scripts/iac-scan.py` runs Checkov on the templates the change touches, and
Checkov's secrets check over the same files. It works on a private, read-only copy of the files (no
`.checkov.yaml`, no link that leaves the repository), reaches no network and runs no project code. Every
failing check is compared with the base revision and graded under the catalogue rule it maps to, never by
Checkov's own severity. The plugin's map
([`core/scripts/iac_scan_map.json`](../../core/scripts/iac_scan_map.json)) gives each check a
disposition: `gate` (a new failure fails the gate), `conditional` (judged against the rule's *Applies
when*; never fails the gate alone) or `informational` (not a finding under the catalogue; listed, never
fails), and a disposition can differ by framework. The S3 public access block checks `CKV_AWS_53` to
`CKV_AWS_56` are `conditional` on templates: they also fire on a bucket that declares no
`PublicAccessBlockConfiguration`, which is not a finding because new buckets block public access by
default, while an explicit flag that is not `true` is the Guard baseline's finding. A check the map does
not hold is listed as "severity unclassified, triage required": the review dispositions it, and it
neither fails the gate nor keeps it from passing. A CloudFormation template written inline in a
Terraform heredoc (`aws_cloudformation_stack`'s `template_body`), or a file named `*.tf.json` that is
really a CloudFormation template, is Terraform's own file to this gate: it gets only the Terraform
review's Checkov scan, never this gate or the Guard baseline, and Checkov's Terraform framework does not
evaluate the string as a CloudFormation template; the security reviewer judges it by hand. Its status
line appears on the review's `Read-only checks:` line:

- `pass`: complete coverage and no new failure of a `gate` check
- `fail`: a new failure of a `gate` check, whatever the coverage. It is a red gate: the review is Blocked
  until the template is fixed or you accept the entry. A `Metadata` suppression (`checkov` skip,
  `cfn_nag`, cfn-lint `ignore_checks`) does not turn it into a pass; the review judges the hazard as if
  the suppression were absent, and the suppression itself under IAC-SEC-92
- `incomplete`: coverage partial (a parse error, nothing scanned, an excluded file)
- `not run`: no usable Checkov, with the install remedy

Checkov's secret detectors match known secret formats and miss others: in the plugin's tests they did not
flag a literal `MasterUserPassword`. The Guard baseline checks the secret properties above mechanically,
and the security reviewer judges every secret under IAC-SEC-60 whatever the scanners say.

**Other stacks in the change.** When a CloudFormation change also holds Terraform files, the review hands
them to `reviewing-terraform-security`, and the one Checkov scan names both stacks (`--stack
terraform,cloudformation`), so one gate record covers the whole change; the Terraform roots are the
script's own, the root modules that reach the changed files ([terraform.md](terraform.md#security-checks)).
Those Terraform files are not run through the Terraform declaration audit (IAC-DEP-01 to IAC-DEP-10): the
hand-off reviewer still applies IAC-SEC-80 (static credentials in provider blocks) and IAC-SEC-81
(unpinned module and provider sources, lock files) to them, and a Terraform review of those files runs
the audit. A Python or Java review of a change that holds templates (a SAM template beside a Lambda function, for
example), and a Terraform review of one, hands them to `iac-security-reviewer` and registers and runs both
gates of this section, the Checkov gate and the Guard baseline, as required gates
([python.md](python.md#the-security-reviewer)).

**Turning a scanner off.** `IFS_IAC_SCAN_CHECKOV=off` or `IFS_IAC_SCAN_CFN_GUARD=off` in the environment
of the session makes the script find no Checkov or no `cfn-guard`, for tests and evaluations that must
show the not-run path. The switches only turn a tool off: its gate then reports `not run (<tool> disabled
by <variable>=off: ...)` and security verification is incomplete, so they can never make a review pass.

### When security verification is incomplete

The report's status reads `verification incomplete (<what is missing>)` and the review is never clean
when a security check could not finish: the Checkov gate or the Guard baseline did not run or covered the
change in part, or the security reviewer left a group `unsure`. A missing check never blocks the run by
itself. To complete it:

- Checkov not installed, or outside `>=3.3.19,<3.5` (3.5 and later is refused until the plugin is tested
  on it): run `/implement-from-spec:setup cloudformation` and approve the Checkov line. Its recipes come
  from [`core/deps/dependencies.json`](../../core/deps/dependencies.json): `uv tool install --python
  ">=3.10,<3.14" "checkov>=3.3.19,<3.5"`, or `pipx install "checkov>=3.3.19,<3.5"` on a Python 3.10 to
  3.13. The range is a tested compatibility window, not a pin: the gate checks the installed version on
  every run and refuses one outside it; `checkov --version` shows which release you have. Then review again
- cfn-guard missing, or outside the baseline's range `>=3.1.0,<4`: the same setup run installs it
- A line that reads `disabled by IFS_IAC_SCAN_CHECKOV=off` or `IFS_IAC_SCAN_CFN_GUARD=off`: unset the
  variable
- Baseline unknowns: the report lists each template, rule and logical ID. Supply the processed template
  for a template with a `Transform`; a value that only a parameter or condition decides stays for the
  reviewer to judge
- Checkov coverage partial: the report names each reason, such as the file that did not parse

### Accepting a finding

Only you accept a finding, and only in the conversation: name the Checkov occurrence id the report
prints for one entry (`CKV_AWS_20@<12 hex digits>`, the only way to accept a hard-coded secret's
`CKV_SECRET_` entry), or say that you accept every entry of a check in a template or directory the
report names, or in every one of them (the skill then passes the root id the report's `Root` line
prints, such as `cloudformation:stacks:CKV_AWS_20`, or `*:CKV_AWS_20`; a bare check id applies only while the check's new entries lie in one root); or name a baseline finding by
a value the report prints after `to accept:` ("accept IAC-SEC-34@<hash>", or
`IAC-SEC-34:templates/data.yaml:ReportsTable`, which names the template). Logical IDs are unique only
within a template, so an acceptance holds for that template only, and the short `IAC-SEC-34:ReportsTable`
applies only while one template has that logical ID. The skill runs the check again with your acceptance and records the finding as deferred with your words. An
acceptance holds for this review and its fix rounds and is
saved nowhere: no repository file, `Metadata` entry, tag or suppression accepts a finding, and the next
review reports it again.

### Former rule ids

The CloudFormation security checks `CFN-SEC-01` to `CFN-SEC-05` and `CFN-IAM-01` to `CFN-IAM-06`, and the
security parts of some `CFN-CR`, `CFN-REU`, `CFN-OPS` and `CFN-TST` checks, moved into the catalogue
(`CFN-IAM-04`, custom-named IAM resources, is retired). Their sections in `review-dimensions.md` are
pointers, and
[`iac-security-reviewer/references/id-migration.json`](../../skills/iac-security-reviewer/references/id-migration.json)
maps every former id to the `IAC-SEC` rules that replaced it, or records that it stays where it was.

## The report

The run ends with the report of contract section 11: the items in scope and whether each was verified,
what changed, every check with its result, the `spec-trace code` counts, the review outcome (snapshot,
change digest, review state, findings fixed, rejected, covered by gate and open, fix rounds,
and the external reviewer's `External review: <state>
(<reason>)` line verbatim), files withheld from the external reviewer, findings that need runtime
verification, the rulings the skill made, amendments, deferred items, the status (`implementation
complete` or `verification incomplete (<what is missing>)`), and the next steps for the operator: the
pipeline run or the exact deploy command, the change set to inspect for `Replacement` and `PolicyAction`
before deploying, and read-only smoke commands. Nothing has been deployed.

## Reviewing a change on its own

```
/implement-from-spec:reviewing-cloudformation-changes . main..HEAD
```

The arguments are the repository and the change: the working tree, a git range, a PR branch, a file list
or a diff file, optionally `--plan ai-planning/<slug>.plan` and `--change-set <file>`, a
`describe-change-set --output json` file you created. The skill runs the same two stages, plus only
read-only checks (`cfn-lint`, `cfn-validate`, `cfn-guard`, the Guard security baseline, the Checkov gate,
and the change-set replacement rule on the change set you supplied), verifies every finding against the
templates, sets severity itself, and returns one Blocker, Major, Minor and Nit report with a fix per
finding, opening with the review state block (snapshot, recommendation, verification, approval required,
risk, rollback; see
[external-review.md](external-review.md#the-review-around-it-snapshot-isolation-state-and-fix-rounds)). It
never creates a change set; without one, the report does not claim that nothing is replaced.

## Out of scope

- Deploying, creating or executing change sets, importing resources, drift detection
- Terraform ([terraform.md](terraform.md)), CDK ([cdk.md](cdk.md)), application code
- Changing a specification item: the skill asks, and you decide
