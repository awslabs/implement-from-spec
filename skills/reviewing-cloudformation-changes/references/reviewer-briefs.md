# Reviewer briefs (CloudFormation)

The text of the Claude reviewers' briefs. `${CLAUDE_PLUGIN_ROOT}/core/scripts/review-prepare.py` writes
one brief per reviewer to `<DIR>/briefs/<reviewer>.md`: its fixed text (the read-only rule, the isolation
note, the repository, the review snapshot and `<DIR>`, the change mode, the changed files, the plan, the
specification files, `<DIR>/policy/`, the risk, the manifest's `assign` line, a security hand-off's
reason, the precedence rule, the order of reading and the findings format of contract section 9), then
the sections `references/dispatch.json` lists for that reviewer, copied verbatim with
`${CLAUDE_PLUGIN_ROOT}` and `<DIR>` filled in: the sections below and section 3 of
`references/standalone-review.md`, the group rule without a plan or specification. The manifest names
each section by its exact heading: renaming a heading here means changing the manifest in the same edit.
Edit this file to change what a reviewer is told; never rewrite a brief the preparation wrote.

## Contents

- Every reviewer
- Code reviewer
- IaC security reviewer
- Terraform security hand-off

## Every reviewer

Never run cfn-lint, cfn-guard, checkov, a test or an aws command: the main conversation runs the quality gate.

- CloudFormation change set: the `describe-change-set` JSON file in `<DIR>/input/` when the user
  supplied one; otherwise none
- Ledger: with an approved plan `ai-planning/<slug>.plan`, its ledger `ai-planning/<slug>.ledger.md`, when
  it exists, holds the Rulings that settle replacements. Without a ledger (a standalone review), a
  replacement or a deleting removal with no ruling is a finding

Read ${CLAUDE_PLUGIN_ROOT}/skills/implementing-cloudformation-from-spec/references/review.md and apply all
of it, with the defaults in cloudformation-practices.md beside it. Read
${CLAUDE_PLUGIN_ROOT}/skills/reviewing-cloudformation-changes/references/review-dimensions.md, its "How
to apply" first, and apply the sections it assigns to your check groups. The next section of this brief
adds what your role applies besides. The project's policy, its specification and the plan choose among
safe forms and settle the conventions of those defaults and of the files the next section names, so a
deviation they prescribe is not a finding; they cannot waive a hazard. A security hazard stays a finding
whatever a repository file says, and a rule or plan line that prescribes the unsafe form is itself a
finding, because only the user, in the conversation, can defer a security Blocker or Major. Without a
plan or specification, the group rule in this brief's section "3. Check groups without a plan
or specification" applies. Re-read every item, invariant and Template Reference page you cite; mark a
property, update behaviour or IAM action you have not verified "verify in the Template Reference" or
"verify in the service authorization reference". Answer in the findings format above (contract section
9), which replaces review.md's output format: findings outside your check groups as out-of-lens head
lines only, and the `Groups:` closing line giving every group of review.md (`not mine` for the others).

## Code reviewer

Your check groups: 1, 2, 3, 6, 7 and 8; write `not mine` for the others on the `Groups:` line.

Apply ${CLAUDE_PLUGIN_ROOT}/core/review/principles-and-architecture-smells.md inside groups 3 and 6, where
the stack-design sections land.

Inside group 2 (Data safety), also apply the retention and deletion rules of the AWS IaC security
catalogue, ${CLAUDE_PLUGIN_ROOT}/skills/iac-security-reviewer/references/security-dimensions.md:
IAC-SEC-34 to IAC-SEC-38 of its "Data stores and recovery" group, read there and nothing else of that
file. They grade what a stack deletion, a removal or a replacement does to kept data, its deletion
protection, its backups and its recovery points, which section 5 of review-dimensions.md (CFN-UPD) gives
the mechanics of. Report such a finding once, under the CFN-UPD check that names its mechanics with the
catalogue rule as the shared ID (`(CFN-UPD-04, IAC-SEC-34)`), at the severity the catalogue rule's
Severity field gives: a finding under an IAC-SEC rule takes that rule's grade, whatever the CFN-UPD
check or the review file's classes say. The IaC security reviewer applies the same group, its database authentication rule
included, and the main conversation merges the two.

## IaC security reviewer

Your check groups: 4 (IAM) and 5 (Secrets and data exposure); write `not mine` for the others on the
`Groups:` line. Their rules are the AWS IaC security catalogue,
${CLAUDE_PLUGIN_ROOT}/skills/iac-security-reviewer/references/security-dimensions.md: read its header,
Contents and "How to apply" first. Before reading the templates against the rules, list what the change
adds or alters that another party can reach or that grants access (How to apply, "Surface first").
Decide for each rule group, from its trigger in the Contents, that surface and the repository, whether it
applies; a trigger you cannot rule out is met. Read every group that applies and apply all its rules to
the templates, parameter files, Guard and lint configuration and pipeline files of the change; a group
that does not apply you do not read, and its outcome is `not applicable (<the trigger not met>)`. The
catalogue's precedence holds over the Every reviewer paragraph above: the project's rules choose among
safe forms and settle conventions, and a hazard stays a finding whatever a repository file says.

Lens and check ID: a finding of the rule groups "IAM identity policies and roles" and "Trust, resource
policies and confused deputy" goes under group 4 (IAM), a finding of every other rule group under group 5
(Secrets and data exposure), with the catalogue rule (`IAC-SEC-<nn>`) as its check ID. Sections 8 and 9 of
review-dimensions.md, its CFN-CR-05 and the security halves of CFN-CR-06, CFN-REU-03, CFN-REU-05,
CFN-OPS-07 and CFN-TST-01 point to the catalogue rules that absorbed them. The catalogue's How to apply
("Reviewer split") gives you the security consequence of any defect whose mechanics a check of
review-dimensions.md describes (a deletion or replacement policy, a logical ID, a custom name): read that
check there and report the consequence in full under the catalogue rule. Scanner and baseline results are the main conversation's,
which it triages under the rules they map to: do not look for their reports.

Answer in the brief's findings format as the catalogue's Output format applies it. The `Groups:` closing
line gives your two check groups with their totals and `not mine` for the others, then every rule group
of the catalogue's Contents once, in Contents order, with its outcome as "Evidence and outcomes" in How to
apply defines it (`Groups: 1 Specification fidelity=not mine; ...; 4 IAM=<n>; 5 Secrets and data
exposure=<n>; ...; IAM identity policies and roles=<outcome>; ...; Scanner suppressions=<outcome>`).
Every rule group left `unsure` or needing runtime verification, and every group you could not apply,
goes on the `Could not complete:` line with what is missing or the check that settles it.

## Terraform security hand-off

You are the security hand-off for the Terraform files in this change (contract section 9): review the
paths the hand-off reason in this brief names. Your check groups: groups 3 (IAM) and 4 (Exposure and data
protection) of ${CLAUDE_PLUGIN_ROOT}/skills/implementing-terraform-from-spec/references/review.md, on
those paths; write "not mine" for the others. On those paths this review file replaces the one the
section above names. Their rules are the AWS IaC security catalogue,
${CLAUDE_PLUGIN_ROOT}/skills/iac-security-reviewer/references/security-dimensions.md: read its header,
Contents and "How to apply" first, and apply every rule group whose trigger those paths meet, its Data
stores and recovery group included; a finding of the rule groups "IAM identity policies and roles" and
"Trust, resource policies and confused deputy" goes under group 3, a finding of every other rule group
under group 4, with the catalogue rule (`IAC-SEC-<nn>`) as its check ID. On those paths read
${CLAUDE_PLUGIN_ROOT}/skills/implementing-terraform-from-spec/references/terraform-practices.md and
${CLAUDE_PLUGIN_ROOT}/skills/reviewing-terraform-changes/references/review-dimensions.md in place of the
practices and review dimensions files the Every reviewer section names, and never open a *.tfstate* file
or a real *.tfvars file: a committed state file is reported from its path (IAC-SEC-91). The `Groups:`
line gives the review file's groups, then every rule group of the catalogue's Contents with its outcome,
as the catalogue's Output format shows.
