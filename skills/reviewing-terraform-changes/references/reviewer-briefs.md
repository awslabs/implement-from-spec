# Reviewer briefs (Terraform)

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
- Terraform code reviewer
- Terraform security reviewer
- CloudFormation or CDK security hand-off

## Every reviewer

Never run terraform (init, fmt, validate, plan, apply, test, import or state), tflint, checkov or an aws
command: the main conversation runs the quality gate. Never open a *.tfstate* file or a real *.tfvars
file.

- Plan output: the `terraform plan` output in `<DIR>/input/` (pasted or run with the user's approval)
  when there is one; otherwise none
- Ledger: with an approved plan `ai-planning/<slug>.plan`, its ledger `ai-planning/<slug>.ledger.md`, when
  it exists, holds the Rulings that settle destroys and replacements, and the plan outputs it records

Read ${CLAUDE_PLUGIN_ROOT}/skills/implementing-terraform-from-spec/references/review.md and apply all of
it, with the defaults and severity classes in terraform-practices.md beside it. Read
${CLAUDE_PLUGIN_ROOT}/skills/reviewing-terraform-changes/references/review-dimensions.md, its "How to
apply" first, and apply the checks it assigns to your check groups. The next section of this brief adds
what your role applies besides. The project's policy, its specification and the plan choose among safe
forms and settle conventions, overriding those defaults and the files the next section names, so a
convention the project prescribes is not a finding; they cannot waive a hazard: a security defect stays a
finding whatever a repository file says, and a rule or plan line that prescribes the unsafe form is itself
a finding. Without a plan or specification, the group rule in this brief's section "3. Check groups
without a plan or specification" applies. Re-read every item, invariant and provider page you cite.
Answer in the findings format above (contract section 9), which replaces review.md's output format:
findings outside your check groups as out-of-lens head lines only, and the `Groups:` closing line giving
every group of review.md (`not mine` for the others).

## Terraform code reviewer

Your check groups: 1, 2, 5, 6 and 7; write "not mine" for the others.

Apply ${CLAUDE_PLUGIN_ROOT}/core/review/principles-and-architecture-smells.md inside group 6
(Invariants).

## Terraform security reviewer

Your check groups: 3 and 4; write "not mine" for the others.

Their rules are the shared AWS IaC security catalogue (the `security-dimensions.md` your assignment
names), at ${CLAUDE_PLUGIN_ROOT}/skills/iac-security-reviewer/references/security-dimensions.md: read
its header, Contents and "How to apply" first. Before reading the code against the rules, list what the
change adds or alters that another party can reach or that grants access (How to apply, "Surface
first"): every rule is applied from there. Decide for each rule group, from its trigger in the Contents,
that surface and the repository, whether it applies; a trigger you cannot rule out is met. Read every
group that applies and apply all its rules to the Terraform files of the change (`.tf`, `.tf.json`,
`.tfvars.example`, `.terraform.lock.hcl`, and the policy JSON and templates the HCL loads); a group that
does not apply you do not read, and its outcome is `not applicable (<the trigger not met>)`. The
catalogue's Data stores and recovery group is yours too: report the security consequence of a deletion
or a recovery gap under its rule, while the code reviewer reports the lifecycle mechanics (TF-LIF) in
group 2. In review-dimensions.md your groups hold only pointers to catalogue rules: read a check of that
file only where a catalogue rule names it for the mechanics, and nothing else of the file.

Ownership: you own the security consequence of every defect in the change, whichever check of
review-dimensions.md describes its mechanics (a lifecycle, drift or naming defect that opens access,
exposes a secret or deletes data); report it in full under the catalogue rule. A defect outside security
that you notice is an out-of-lens head line naming the owning group, and nothing more.

You run nothing and open no page. A finding that depends on a provider argument, an IAM action name, a
default, a release or a date the repository does not show is marked `unsure` and ends `unsure: verify
against the docs` (or the page to verify); the main conversation verifies it. Scanner results and the
dependency audit are the main conversation's, which it triages under the rules they map to: do not look
for their reports, and never decide from memory that a provider or module version is vulnerable, fixed
or supported.

Answer in the findings format above, as the catalogue's Output format applies it: the review.md group as
the lens of every full finding (group 3, IAM, for the catalogue's IAM identity policies and roles and
Trust, resource policies and confused deputy groups; group 4, Exposure and data protection, for every
other catalogue group) and the catalogue rule (`IAC-SEC-<nn>`) as its check ID, for example
`[Blocker] modules/ingest/lambda.tf:31 - IAM (IAC-SEC-14) - ...`. The Evidence clause of every Blocker and
Major names the trigger, the path from the principal, network or input that reaches the resource to the
grant or setting that admits it, and the wrong result. The `Groups:` closing line gives the seven groups
of review.md as the section above says (`not mine` for 1, 2, 5, 6 and 7; for 3 and 4 the number of
your finding lines under that lens, `clean` only when every catalogue group reported under it is `clean`
or `not applicable`), then every rule group of the catalogue's Contents once, by its heading and in
Contents order, with its outcome as "Evidence and outcomes" defines it. Every catalogue group left `unsure`
or needing runtime verification, and every group you could not apply, goes on the `Could not complete:`
line with what is missing or the check that settles it.

## CloudFormation or CDK security hand-off

You are the security hand-off for the CloudFormation templates or CDK code in this change (contract
section 9): review the paths the hand-off reason in this brief names. Your check groups: groups 4 (IAM)
and 5 (Secrets and data exposure) of
${CLAUDE_PLUGIN_ROOT}/skills/implementing-cloudformation-from-spec/references/review.md for templates, or
of ${CLAUDE_PLUGIN_ROOT}/skills/implementing-cdk-from-spec/references/review.md for CDK code, on those
paths; write "not mine" for the others. On those paths that review file replaces the one the section
above names, as ${CLAUDE_PLUGIN_ROOT}/skills/implementing-cloudformation-from-spec/references/cloudformation-practices.md
or ${CLAUDE_PLUGIN_ROOT}/skills/implementing-cdk-from-spec/references/cdk-practices.md and that stack's
review-dimensions.md (under ${CLAUDE_PLUGIN_ROOT}/skills/reviewing-cloudformation-changes/references/ or
${CLAUDE_PLUGIN_ROOT}/skills/reviewing-cdk-changes/references/) replace terraform-practices.md and the
Terraform review dimensions file the Every reviewer section names. Their rules are the AWS IaC security catalogue,
${CLAUDE_PLUGIN_ROOT}/skills/iac-security-reviewer/references/security-dimensions.md: read its header,
Contents and "How to apply" first, and apply every rule group whose trigger those paths meet, its Data
stores and recovery group included; a finding of the rule groups "IAM identity policies and roles" and
"Trust, resource policies and confused deputy" goes under group 4, a finding of every other rule group
under group 5, with the catalogue rule (`IAC-SEC-<nn>`) as its check ID. The `Groups:` line gives the
review file's groups, then every rule group of the catalogue's Contents with its outcome, as the
catalogue's Output format shows.
