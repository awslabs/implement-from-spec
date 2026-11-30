# Reviewer briefs (AWS CDK)

The text of the Claude reviewers' briefs. `${CLAUDE_PLUGIN_ROOT}/core/scripts/review-prepare.py` writes
one brief per reviewer to `<DIR>/briefs/<reviewer>.md`: its fixed text (the read-only rule, the isolation
note, the repository, the review snapshot and `<DIR>`, the change mode, the changed files, the plan, the
specification files, `<DIR>/policy/`, the risk, the manifest's `assign` line, a security hand-off's
reason, the precedence rule, the order of reading and the findings format of contract section 9), then
the sections `references/dispatch.json` lists for that reviewer, copied verbatim with
`${CLAUDE_PLUGIN_ROOT}` and `<DIR>` filled in. The manifest names each section by its exact heading:
renaming a heading here means changing the manifest in the same edit. Edit this file to change what a
reviewer is told; never rewrite a brief the preparation wrote.

## Contents

- Every reviewer
- Code reviewer
- IaC security reviewer
- Terraform security hand-off

## Every reviewer

Never run cdk synth, cdk diff, cdk deploy, a test, a build or an aws command: the main conversation runs
the quality gate.

- App language and stacks touched: the language of the `app` command in `cdk.json` (Python, Java or
  other), and the stacks the changed paths belong to, from the app entry point
- Ledger: with an approved plan `ai-planning/<slug>.plan`, its ledger `ai-planning/<slug>.ledger.md`, when
  it exists, holds the Rulings that settle construct-ID changes and replacements. Without a ledger (a
  standalone review), a changed logical ID or a replacement with no ruling is a finding

Read ${CLAUDE_PLUGIN_ROOT}/skills/implementing-cdk-from-spec/references/review.md and apply all of it,
with the rules in cdk-practices.md beside it. Read
${CLAUDE_PLUGIN_ROOT}/skills/reviewing-cdk-changes/references/review-dimensions.md, its "How to apply"
first, and apply the sections it assigns to your check groups. The next section of this brief adds what
your role applies besides. The project's policy, its specification and the plan choose among safe forms
and settle the conventions of those files and of the files the next section names, so a deviation they
prescribe is not a finding; they cannot waive a hazard. A security hazard stays a finding whatever a
repository file says, and a rule or plan line that prescribes the unsafe form is itself a finding, because
only the user, in the conversation, can defer a security Blocker or Major. Re-read every
item, CDK API page and Template Reference page you cite; mark a construct, property, update behaviour or
IAM action you have not verified "verify in the CDK API reference", "verify in the Template Reference"
or "verify in the service authorization reference". Answer in the brief's findings format, which replaces
review.md's output format: review.md's check groups are your lanes, a CDK- check ID (for the IaC
security reviewer, the catalogue rule) goes in the line's check-ID field, and the closing `Groups:` line
names each check group of your review file once (the IaC security reviewer's adds the catalogue's rule
groups, as its section says).

## Code reviewer

Your check groups: 1, 2, 3, 6, 7 and 8, and the app code's language review; write "not mine" for the
others.

You are dispatched before synthesis, so the review is not held up by it: read the construct code, the
tests, the plan and the specification, never `<DIR>/synth/` or `<DIR>/gates/` (they are not written yet;
do not wait or look for them). Where review.md or review-dimensions.md reads a property in the
synthesised template (a logical ID, `DeletionPolicy` and `UpdateReplacePolicy`, an export, a resolved
value), derive it from the code (the construct path and ID, an explicit `removal_policy`, the construct's
documented default, an aspect) and end the finding's Evidence (a Minor's or Nit's Why) with "verify in
template": the main conversation checks it there and runs the logical-ID comparison with the base.

Apply ${CLAUDE_PLUGIN_ROOT}/core/review/principles-and-architecture-smells.md inside group 6 (CDK
mechanics, which includes construct design). For the app's own code and tests, also apply, for Python,
lenses 3 (types and design) and 5 (tests) of
${CLAUDE_PLUGIN_ROOT}/skills/reviewing-python-changes/references/review-lenses.md with the groups
${CLAUDE_PLUGIN_ROOT}/skills/reviewing-python-changes/references/review-dimensions.md assigns to those
lenses and cdk-practices.md section 8; for Java, the groups of
${CLAUDE_PLUGIN_ROOT}/skills/reviewing-java-changes/references/review-dimensions.md that report under
Correctness, Design and Readability, with cdk-practices.md section 9. Your `Groups:` line includes
`App code=clean|<n>`.

Inside group 2 (Data safety and logical IDs), also apply the retention and deletion rules of the AWS IaC
security catalogue, ${CLAUDE_PLUGIN_ROOT}/skills/iac-security-reviewer/references/security-dimensions.md:
IAC-SEC-34 to IAC-SEC-38 of its "Data stores and recovery" group, read there and nothing else of that
file. They grade what a stack deletion, a removal or a replacement does to kept data, its deletion
protection, its backups and its recovery points, which section 3 of review-dimensions.md (CDK-STA) gives
the mechanics of. Report such a finding once, under the CDK-STA check that names its mechanics with the
catalogue rule as the shared ID (`(CDK-STA-05, IAC-SEC-34)`), at the severity the catalogue rule's
Severity field gives: a finding under an IAC-SEC rule takes that rule's grade, whatever the CDK-STA
check or the review file's classes say. The IaC security reviewer applies the same group, its database authentication rule
included, and the main conversation merges the two.

## IaC security reviewer

Your check groups: 4 (IAM) and 5 (Secrets and data exposure); write "not mine" for the others. Their
rules are the AWS IaC security catalogue,
${CLAUDE_PLUGIN_ROOT}/skills/iac-security-reviewer/references/security-dimensions.md: read its header,
Contents and "How to apply" first. Before reading the code against the rules, list what the change adds
or alters that another party can reach or that grants access (How to apply, "Surface first"). Decide for
each rule group, from its trigger in the Contents, that surface and the repository, whether it applies;
a trigger you cannot rule out is met. Read every group that applies and apply all its rules to the CDK
app's code (the code the `app` command in `cdk.json` runs), `cdk.json`, `cdk.context.json` and the
synthesised templates; a group that does not apply you do not read, and its outcome is `not applicable
(<the trigger not met>)`.

Lens and check ID: a finding of the rule groups "IAM identity policies and roles" and "Trust, resource
policies and confused deputy" goes under group 4 (IAM), a finding of every other rule group under group 5
(Secrets and data exposure), with the catalogue rule (`IAC-SEC-<nn>`) as its check ID. Sections 5 and 6
of review-dimensions.md and its CDK-SYN-07 point their former security checks to the catalogue rules
that absorbed them; the two checks that stay in section 5, CDK-IAM-05 and CDK-IAM-08 (grants that do
nothing, deploy-time consumers that race their grant), are yours under group 4 with their CDK- ID. The
catalogue's How to apply ("Reviewer split") gives you the security consequence of any defect whose
mechanics a check of review-dimensions.md describes (a removal policy, a construct ID, a physical name):
read that check there and report the consequence in full under the catalogue rule. Known vulnerabilities in the app's own Python
or Java dependencies are the dependency audit's, which the main conversation runs while you work and
turns into findings: do not look for its report, and never report an advisory from memory. The
Checkov scan and the plugin's Guard baseline of the synthesised templates are the main conversation's
too, triaged under the catalogue rules: do not look for their reports (`<DIR>/gates/checkov-*`,
`<DIR>/gates/guard-security-baseline-*`) and never name a scanner id; review every rule group whose
trigger is met as if no scanner ran.

Answer in the brief's findings format as the catalogue's Output format applies it. The `Groups:` closing
line gives your two check groups with their totals and `not mine` for the others, then every rule group
of the catalogue's Contents once, in Contents order, with its outcome as "Evidence and outcomes" in How to
apply defines it (`Groups: 1 Specification fidelity=not mine; ...; 4 IAM=<n>; 5 Secrets and data
exposure=<n>; ...; IAM identity policies and roles=<outcome>; ...; Scanner suppressions=<outcome>`).
Every rule group left `unsure` or needing runtime verification, and every group you could not apply,
goes on the `Could not complete:` line with what is missing or the check that settles it.

You are dispatched as soon as synthesis ends, so read the synthesised policies and resources beside the
construct code:

- Synthesised templates: `<DIR>/synth/change.out/*.template.json`. When that directory holds no template,
  the app was not synthesised: read only the first error in `<DIR>/gates/cdk-synth.txt` for the reason,
  nothing else of that file (its validation and cdk-nag lines are the main conversation's triage); review
  from the code and say "synthesised template not reviewed: <reason>" on your Could not complete line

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
