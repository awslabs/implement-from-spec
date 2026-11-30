# AWS CDK

`implement-from-spec:implementing-cdk-from-spec` implements AWS CDK v2 apps in Python or Java (stacks,
constructs, assertion tests, cdk-nag rules) from specification items. It ends at a change-set diff that
shows no existing resource replaced. Deploying stays in your hands.

## Requirements

- Node.js 22 or later and the AWS CDK CLI. A CLI pinned in the project (`node_modules/.bin/cdk`) is used
  first
- The AWS CLI v2
- For Python apps: Python 3 with pip. For Java apps: a JDK, and Maven or Gradle unless the project ships
  a wrapper
- Recommended: Checkov `>=3.3.19,<3.5` and `cfn-guard` `>=3.1.0,<4`, for the review's Checkov gate and
  the plugin's Guard security baseline on the synthesised templates. Setup lists both as optional for the
  cdk stack. Without either, every review, and the review step of every implementation, ends with
  security verification incomplete (see "Security checks"); neither ever blocks a run. Checkov itself
  needs a Python 3.10 to 3.13
- Optional: `cfn-lint` and `cloudformation-validate`, for checks on the synthesised templates
- AWS credentials for the target account, for the change-set diff
- The AWS Documentation MCP server, or web access to `docs.aws.amazon.com`

Check and install with `/implement-from-spec:setup cdk`. Setup reads each tool's minimum version and
install recipes from [`core/deps/dependencies.json`](../../core/deps/dependencies.json), shows every gap
with its exact commands, and installs only what you approve. The skill checks the same tools, read-only,
at the start of every run, and stops before planning when a required one is missing. For a Python app it
also checks that the project's virtual environment imports `aws_cdk`, `constructs` and `pytest`; when it
does not, it stops and gives you the setup command from the project's rules instead of installing
anything. A TypeScript or other-language app gets the template-level checks on its synthesised templates
only, and the plan says so; its review ends with security verification incomplete, because the
dependency audit reads Python and Java dependency files only, and the report says that the app's
dependencies were not audited.

When setup lists the gaps it asks what to install: name the required tools (the optional ones are not
needed to run the skill), then allow setup's `install.py ... --apply` command when Claude Code asks for
permission. Setup installs user-scope tools into directories such as `~/.local/bin` and never edits your
shell profile: add the directories its report names to PATH. The skill's tool check looks in them anyway,
but the project's own commands need them on PATH.

## What the project should have

- A CDK app: `cdk.json`, the entry point, and `requirements.txt` and `requirements-dev.txt`, or `pom.xml`
- A `CLAUDE.md` or `AGENTS.md` with the AWS profile and account, the stack order, naming and retention
  rules, and how the pipeline synthesises and deploys
- The specification items, or a feature spec under `ai-planning/`, in one of the formats of
  [spec-format.md](../spec-format.md)
- A `.gitignore` that covers `cdk.out/`, the virtual environment and build output: after implementation
  every changed or untracked file must belong to a task (see "How a run goes", step 7)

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

1. Ingest: the items, the project rules, `cdk.json` and the dependency files, every stack the items
   touch, and the synthesised templates (`cdk synth --quiet`) for the logical IDs of existing resources.
   Every construct, property, default and CLI flag comes from documentation read in the session
2. Plan: `ai-planning/<slug>.plan`, prose only
3. Analysis gate: `spec-trace.py plan` and `spec-layout.py check`, then a self-review of stack fit, logical
   ID stability, data protection (`RemovalPolicy.RETAIN` or what the items require, set explicitly and
   asserted in a test), replacement behaviour, IAM (`grant*` methods first), tests, dependencies and scope.
   Every new or changed dependency the plan names is matched by its exact version against the public
   advisory data (`dependency-audit.py check`, by PyPI name or Maven coordinates); a match becomes an open
   question or an approval line with the reported fix, never a silent change
4. Your `approve`
5. Implementation in waves, test first with fine-grained assertion tests. After each wave: the app's tests
   (`pytest`, or `mvn test` through the wrapper), `cdk synth --quiet` (which runs cdk-nag when the app
   registers it), and `cfn-lint`, `cfn-guard` and `cloudformation-validate` when installed. cdk-nag
   findings are fixed, or acknowledged on the narrowest construct with a recorded reason. The plugin's
   Guard security baseline (`core/scripts/iac-scan.py guard`) runs on every template the synth wrote when
   `cfn-guard` is installed; a finding on a resource the plan adds or changes is fixed in the construct
   code, never by an acknowledgement or an escape hatch
6. Replacement evidence: `cdk diff <stack> --method change-set --exclusively` per changed stack, then
   `cdk diff --method change-set` for the whole app. Required: no existing resource destroyed or replaced,
   no change outside the plan. A `--method template` diff is not evidence. When the change set cannot be
   created, the report says the evidence is missing and why
7. Verification of each item and `spec-trace.py code`. Besides the owned files and their tests, it fails
   every file changed against `HEAD` that no task owns and that is not under `ai-planning/`
   (`unowned-change`). A write outside the plan is an amendment you approve, never a ruling the skill
   makes alone
8. Review, after a documentation sync (so the reviewed snapshot holds it): the `code-reviewer` and
   `iac-security-reviewer` skills (Claude, each loaded by its own generic subagent), applying the skill's
   `references/review.md` and the checks of
   [`reviewing-cdk-changes/references/review-dimensions.md`](../../skills/reviewing-cdk-changes/references/review-dimensions.md)
   (and the Python or Java review dimensions for the app code), the security reviewer working from the
   shared AWS IaC security catalogue, and, when you enable it, the external reviewer (off by default), in
   parallel. Beside them the main conversation runs the Checkov gate and the Guard baseline on the
   synthesised templates and the dependency audit of the app ("Security checks")
9. Checks and diffs again after the fixes, the security checks included
10. The report, with the diff results per stack and for the whole app, and the operator's next steps

**Construct IDs.** A changed construct ID or path is a changed logical ID, and CloudFormation creates a
new resource and deletes the old one. The skill keeps existing IDs. A wanted rename becomes a separate
`cdk refactor` step: the skill shows the mapping with `--dry-run`, and you run the refactor before the
deploy.

## What asks first

The gate asks before each of these, before and after plan approval:

- `cdk diff` with the default or change-set method: it creates a change set with the deploy role
- `cdk deploy`, `destroy`, `bootstrap`, `import`, `watch`, `orphan`, `publish-assets`
- `cdk refactor` without `--dry-run`, and `cdk validate` (a service-side check)
- Every mutating `aws` CLI call
- Package installs and dependency changes: `pip`, `pip3`, `uv`, `poetry` and `pipx` `install`, `add` and
  `inject`; `npm`, `pnpm` and `yarn` `install`, `add`, `ci` and `update`; the Maven goals
  `dependency:get`, `dependency:copy`, `install:install-file`, `versions:set` and the `versions:use-*` and
  `versions:update-*` goals; `brew install`, `reinstall` and `upgrade`

`cdk synth`, `cdk diff --method template` and read-only `aws` calls run without asking. In a gated
session the rules of all five implementing skills apply together.

Before you approve the plan, the gate also denies every write in the repository outside `ai-planning/` and
`.claude/` (README, "The approval gate").

The change-set diffs of step 6 are reads of live state the approved plan names: the gate's prompt is the
confirmation, and the skill does not ask again in the conversation. If you decline, or the session cannot
answer or has no credentials, the skill records the diff as not run in the ledger with the command for you
to run, goes on to verification and review, and the report says the replacement evidence is missing and
why. It never falls back to a template diff. A dependency install the plan names that you decline is not
retried and gets no substitute: the tasks that need it are marked `blocked`, the others are finished, and
the report's status is "verification incomplete (<command> denied)" (contract section 12).

## Security checks

Every CDK review, the implementing skill's review step included, judges security four ways, and each fix
round repeats all four. What deploys is the synthesised template, so the scanners read the cloud assembly
the review's synth step produced (nested assemblies and nested stacks included); nothing is synthesised
for them, and without an assembly they did not run. The implementing skill also runs the Guard baseline
after each wave (step 5); it never runs the Checkov gate or the dependency audit itself, which run in
the review it invokes (step 8), and its report carries the review's status lines.

**The security reviewer.** `iac-security-reviewer` reviews the app code, `cdk.json`, `cdk.context.json`
and the synthesised templates against the shared catalogue
[`iac-security-reviewer/references/security-dimensions.md`](../../skills/iac-security-reviewer/references/security-dimensions.md),
which the Terraform and CloudFormation reviews use too: 95 rules `IAC-SEC-nn` in 12 groups. It reads the
code without running it, judges what the template shows (escape hatches and Aspects act after the code),
reads the groups whose trigger the change meets (IAM identity policies, secrets and state, and the supply
chain always apply), cites one rule per finding and gives every group's outcome on its `Groups:` line.
The code reviewer applies the retention and deletion rules (IAC-SEC-34 to IAC-SEC-38) in its Data safety
group too, and the review merges the two. A control that is a policy choice, such as AWS WAF or a
customer managed key, is a finding only when your specification, your project's rules, a stated
compliance regime or a demonstrated exposure requires it; otherwise it is at most a question, a Nit
marked `unsure`. Your project's rules choose among safe forms and settle conventions; they never waive a
hazard, and a cdk-nag acknowledgement is judged as if it were absent (IAC-SEC-92).

**The Guard security baseline.** The CloudFormation skill's
[`rules/security-baseline.guard`](../../skills/implementing-cloudformation-from-spec/rules/security-baseline.guard)
runs through `core/scripts/iac-scan.py guard --snapshot <DIR> --stack cdk --assembly change.out` on
every `*.template.json` of the assembly the review's synthesis attached to its snapshot,
nested assemblies and nested stack templates included, and checks six catalogue hazards mechanically: a
declared S3 public access block with a flag that is not `true` (IAC-SEC-20), security group ingress from
anywhere to every port or to an administration or database port (IAC-SEC-40), RDS storage not encrypted
(IAC-SEC-27), a launch template that does not require IMDSv2 (IAC-SEC-47), a stateful resource whose
deletion or replacement would delete it (IAC-SEC-34, the construct's `RemovalPolicy`), and a literal
value in a secret property such as a database's `MasterUserPassword` (IAC-SEC-60; the reference CDK
synthesises for a `SecretValue` from Secrets Manager passes, `SecretValue.unsafe_plain_text` does not).
Results are
compared with the base assembly; without one, attribution is unknown and counts as introduced. A value
Guard cannot resolve is an unknown that leaves coverage incomplete, never a pass. It reads no exception
from the repository. Every review registers it as a required gate (`Guard security baseline: pending` at
preparation); a fail is a red gate that blocks the review until the construct code is fixed or you accept
the entry. When the change also adds or modifies standalone CloudFormation templates (template files
beside the app, outside the assembly), the one run names both stacks (`--stack cloudformation,cdk`) and
evaluates those templates as a CloudFormation review does, beside the assembly's.
[cloudformation.md, "Security checks"](cloudformation.md#security-checks) gives the rules and the status
values in full.

**The Checkov gate.** `core/scripts/iac-scan.py` runs Checkov, and Checkov's secrets check, on the cloud
assembly, on a private, read-only copy, with no network and no project code. Failing checks are compared
with the base assembly (without one, every finding is "attribution unknown", which counts as new) and
graded under the catalogue rule they map to, by the disposition the plugin's map gives each check (only
a `gate` check fails the gate; [cloudformation.md](cloudformation.md#security-checks) explains the
dispositions). The synthesised templates are CloudFormation to Checkov, so the S3 public access block
checks `CKV_AWS_53` to `CKV_AWS_56` are `conditional` here as for templates: a bucket that declares no
`PublicAccessBlockConfiguration` blocks public access by default. A check the map does not hold is
"severity unclassified, triage required": the review dispositions it, and it neither fails the gate nor
keeps it from passing. Its status line, on the review's `Read-only checks:` line, reads `pass` (complete
coverage, no new failure of a `gate` check), `fail` (such a failure, whatever the coverage: a red gate
that blocks the review), `incomplete` (coverage partial) or `not run` (no usable Checkov, with the install
remedy). A `Metadata` suppression in the template does not turn a failure into a pass, and a literal
secret Checkov's detectors do not recognise is still the security reviewer's (IAC-SEC-60). One scan
names every stack the change holds, in a fixed order, so one gate record covers the whole change:
`--stack cloudformation,cdk` with standalone templates, `--stack terraform,cdk` when the change also holds
Terraform files (which the review hands to `reviewing-terraform-security`, its roots the script's own,
[terraform.md](terraform.md#security-checks)), or `--stack terraform,cloudformation,cdk` with both.
Those Terraform files are not run through the Terraform declaration audit (IAC-DEP-01 to IAC-DEP-10): the
hand-off reviewer still applies IAC-SEC-80 (static credentials in provider blocks) and IAC-SEC-81
(unpinned module and provider sources, lock files) to them, and a Terraform review of those files runs
the audit. A Python or Java review of a change that holds CDK construct code registers and runs this gate and the
Guard baseline too, without synthesising: with no cloud assembly they read `not run (no synthesised
assembly: ...)` and verification is incomplete ([python.md](python.md#the-security-reviewer)).

**The dependency audit.** `dependency-audit.py` audits the app's own Python or Java dependencies, exactly
as the Python and Java reviews do ([python.md](python.md#the-dependency-audit),
[java.md](java.md#the-dependency-audit)): a Python app's lock, pin and requirements files are read as
data, Lambda asset directories included, and a range such as `constructs>=10.0.0,<11.0.0` leaves the audit
partial until you pin it; a Java app's Maven or Gradle build resolves its dependencies offline, as the
Java review's does. The preparation registers the gate for `--ecosystem maven,pypi --for-stack cdk` (the
ecosystems a CDK app can be audited in): an audit of the snapshot that covers neither (a repository with
Terraform files and no Python or Java dependency file, audited as Terraform alone) records `not run
(registered ecosystem not audited: ...)`, never a pass of an audit that did not cover the app, and
`--for-stack cdk` makes the same category fire when the only ecosystem covered is PyPI and the project
declares no Python dependency: a CDK app always depends on `aws-cdk-lib` somewhere the audit does not
read (`package.json` for a TypeScript app, or a Python app whose own audit finds nothing to match), so the
report reads `not run (registered ecosystem not audited: the gate was registered for a CDK app's Maven
or PyPI dependencies, and the project declares no Python dependency in a file the audit reads, so the
app's dependencies are not audited: ...)`, never the pass "no third-party Python dependency declared"
would otherwise give. The review then names the ecosystem
from the app's language: `--ecosystem pypi` for a
Python app, `--ecosystem maven` for a Java app (left out when Python Lambda assets sit beside it, so that
both are audited), and `pypi` for an app in another language (TypeScript, for example), whose Python
Lambda assets, if any, are then audited; with none, the result reads `not run (no Python dependency
file: ...)`, so the report says the app's own (Node) dependencies were not audited. Without the explicit
flag, the audit's own selection takes a repository's Terraform files only when it finds no
Python or Java dependency file, and would pass with the app unaudited. Each entry is a finding under
`PY-DEP-01` or `JAVA-DEP-01`, at the audit's class: the libraries that run at synthesis (`aws-cdk-lib`,
`constructs`, cdk-nag) run with the deploying machine's credentials, so a build-time library is not
graded lower. The Node.js side (the CDK CLI, `package.json`,
a TypeScript app's packages) is not audited. Like the Python and Java audits, it downloads the public OSV
export at most once a day; `dependency_audit = off` in `/config` switches it off, and the report then
says verification is incomplete.

### When security verification is incomplete

The report's status reads `verification incomplete (<what is missing>)` and the review is never clean
when a security check could not finish: the Checkov gate, the Guard baseline or the dependency audit did
not run or covered the change in part, the synthesised template could not be reviewed, or the security
reviewer left a group `unsure`. A missing check never blocks the run by itself. To complete it:

- Checkov not installed, or outside `>=3.3.19,<3.5` (3.5 and later is refused until the plugin is tested
  on it): run `/implement-from-spec:setup cdk` and approve the Checkov line. Its recipes come from
  [`core/deps/dependencies.json`](../../core/deps/dependencies.json): `uv tool install --python
  ">=3.10,<3.14" "checkov>=3.3.19,<3.5"`, or `pipx install "checkov>=3.3.19,<3.5"` on a Python 3.10 to
  3.13. The range is a tested compatibility window, not a pin: the gate checks the installed version on
  every run and refuses one outside it; `checkov --version` shows which release you have. Then review again
- `cfn-guard` missing, or outside the baseline's range `>=3.1.0,<4`: run `/implement-from-spec:setup cdk`
  and name cfn-guard when it asks what to install (optional for the cdk stack: setup lists it with its
  recipe, and installs it only when you name it)
- A line that reads `disabled by IFS_IAC_SCAN_CHECKOV=off` or `IFS_IAC_SCAN_CFN_GUARD=off`: unset the
  variable. Both switches exist for tests and evaluations and only turn a tool off
  ([cloudformation.md](cloudformation.md#security-checks))
- `cdk synth` failed or did not run: fix the synthesis; neither scanner runs without an assembly
- The dependency audit did not run or was partial: the report names the category and its remedy (pin the
  requirements, commit a lock file, name the app's directory). A TypeScript app stays incomplete, since
  its dependencies are not audited

### Accepting a finding

Only you accept a finding, and only in the conversation: name the Checkov occurrence id the report
prints for one entry (`CKV_AWS_20@<12 hex digits>`, the only way to accept a hard-coded secret's
`CKV_SECRET_` entry), or say that you accept every entry of a check in a stack or root the report names,
or in every one of them (the skill then passes the root id the report's `Root` line prints, such as
`cdk:synth/change.out:CKV_AWS_20`, or `*:CKV_AWS_20`); a baseline finding
by the value the report prints after `to accept:` (`IAC-SEC-34@<hash>`, or
`IAC-SEC-34:<template>:<LogicalId>`, which names the template because stacks of one app often share
construct IDs; the acceptance holds for that template only); or an advisory id of the dependency audit. The skill runs
the check again with your acceptance and records the
finding as deferred with your words. An acceptance holds for this review and its fix rounds and is saved
nowhere: no repository file, cdk-nag acknowledgement, tag or suppression accepts a finding, and the next
review reports it again.

### Former rule ids

The CDK security checks `CDK-SEC-01` to `CDK-SEC-08` and most `CDK-IAM` checks, and the security part of
`CDK-SYN-07`, moved into the catalogue; `CDK-IAM-05` and `CDK-IAM-08` stay in `review-dimensions.md`,
applied by the security reviewer. The moved sections are pointers, and
[`iac-security-reviewer/references/id-migration.json`](../../skills/iac-security-reviewer/references/id-migration.json)
maps every former id to the `IAC-SEC` rules that replaced it, or records that it stays where it was.

## The report

The run ends with the report of contract section 11: the items in scope and whether each was verified,
what changed, every check with its result, the `spec-trace code` counts, the review outcome (snapshot,
change digest, review state, findings fixed, rejected, covered by gate and open, fix rounds,
and the external reviewer's `External review: <state>
(<reason>)` line verbatim), files withheld from the external reviewer, findings that need runtime
verification, the rulings the skill made, amendments, deferred items, the status (`implementation
complete` or `verification incomplete (<what is missing>)`), and the next steps for the operator. For the
CDK it adds the change-set diff result per stack and for the whole app; the next steps name any
`cdk refactor` to run first, the deploy command or pipeline run, the change set to inspect before
deploying, and read-only smoke commands. Nothing has been deployed.

## Reviewing a change on its own

```
/implement-from-spec:reviewing-cdk-changes . main..HEAD
```

The arguments are the repository and the change: the working tree, a git range, a PR branch, a file list
or a diff file, optionally `--plan ai-planning/<slug>.plan`. The skill runs the same two stages, plus only
read-only checks (`cdk synth`, the app's tests, cdk-nag, `cfn-lint`, `cfn-guard`, the Guard security
baseline, the Checkov gate and the dependency audit), verifies every finding
against the code and the synthesised templates, sets severity itself, and returns one Blocker, Major,
Minor and Nit report with a fix per finding, opening with the review state block (snapshot,
recommendation, verification, approval required, risk, rollback; see
[external-review.md](external-review.md#the-review-around-it-snapshot-isolation-state-and-fix-rounds)). It compares the logical IDs of the base and
the changed synthesised templates to find renamed constructs. The change-set diffs are offered with the
account the project's rules name and run only after you approve; without them the report says
"Replacement evidence: not run" and does not claim that nothing is replaced.

## Out of scope

- Deploying, bootstrapping, importing, running the refactor itself, or drift detection
- Plain CloudFormation templates ([cloudformation.md](cloudformation.md)), Terraform
  ([terraform.md](terraform.md)), Lambda handler code ([python.md](python.md), [java.md](java.md))
- Changing a specification item: the skill asks, and you decide
