# Terraform practices

The defaults this skill applies when the project's CLAUDE.md documents nothing stricter. The project's
documented pattern always wins; record any deviation as a ruling in the ledger.

## Contents

1. Layout
2. Module pattern and checklist
3. State safety
4. Validation
5. Review classes
6. Sources these defaults follow

## 1. Layout

The default layout, the one the plugin's Terraform test fixture uses: `bootstrap/` (state bucket
and lock table, local state; recent Terraform versions lock S3 state with a lock file instead of a DynamoDB
table, so follow what the project's pinned version and backend config use), `environment/` (the root module and its wiring), `envs/` (tfvars and backend
config per environment, with a commented `*.tfvars.example`), `modules/<name>/`. A project with another
layout states it in CLAUDE.md; use that.

## 2. Module pattern and checklist

Every new module has `main.tf` (resources, data sources, IAM policy documents), `variables.tf` (every
input with a `type` and a `description`), `outputs.tf` (at least name, ARN and the policy JSON its
consumers need) and `versions.tf` (`required_version` and the provider constraint).

IAM flows one way: resource modules export policy JSON from `aws_iam_policy_document` data sources; only
the compute module (or the project's documented attachment point) creates roles, policies and
attachments. That keeps a role's whole grant reviewable in one file.

Checklist (phase 3 and the review):

- each new module is about 300 lines of HCL or less
- resource modules create no roles or attachments
- new attachment-point variables follow the existing names (for example `<resource>_rw_policy_json`,
  `<resource>_enabled`)
- every new module has a `versions.tf` with a constraint compatible with the root's
- every provider requirement names its `source`; every registry module call has an exact `version`, every
  git or Mercurial source a `?ref=` at a full commit hash; no archive source and no local source outside
  the repository; every root module keeps its committed `.terraform.lock.hcl` (the catalogue's IAC-SEC-81,
  checked at plan time with `dependency-audit.py check` and in the review by its audit)
- the only existing resource the change modifies is the attachment point, receiving new inputs
- every variable has a `type` and a `description`; every output has a `description`
- tags come from provider `default_tags`

## 3. State safety

- A targeted plan (`-target=module.<new>`) shows the targeted part of the graph is additive (zero destroys,
  zero changes outside the attachment point); only a full plan of the root shows nothing else changes
- Data-holding resources carry `lifecycle { prevent_destroy = true }` and the resource's own deletion
  protection argument where it has one
- Renaming a resource address destroys and recreates it unless a `moved` block records the rename; a
  rename without one is a Blocker
- An argument that forces replacement on an existing resource is a stop-and-ask
- No secret as a literal or a variable default in any committed file (`.tf`, `.tf.json`, `*.tfvars`,
  `*.tfvars.example`; IAC-SEC-60). Reading a secret at run time does not keep it out of state: a data
  source (`data "aws_secretsmanager_secret_version"`, `data "aws_ssm_parameter"`), a `random_password`
  and a secret argument fed from either store the value in state, and `sensitive = true` hides it from
  output only: "Terraform stores values with the `sensitive` argument in both state and plan files, and
  anyone who can access those files can access your sensitive values."
  (developer.hashicorp.com/terraform/language/manage-sensitive-data; IAC-SEC-64). The safe forms, in this
  order of preference:
  1. a secret the service manages: `manage_master_user_password = true` on `aws_db_instance` and
     `aws_rds_cluster`, so no secret passes through Terraform
  2. a write-only argument (`password_wo`, `master_password_wo`, `secret_string_wo`, `value_wo`, each
     with its `*_wo_version` changed whenever the value changes) fed from an ephemeral source (an
     `ephemeral` resource block or a variable with `ephemeral = true`): "Use Terraform 1.10 or later to add
     the `ephemeral` argument to variables and child module outputs, or add the `ephemeral` block", and "Use
     Terraform 1.11 or later to use a write-only argument on a managed resource"; "Each provider defines any
     available write-only arguments on their managed resources", so read the argument on the pinned
     provider's page. A write-only argument also accepts a non-ephemeral value, whose source then keeps the
     secret in state
  3. only where the pinned Terraform or provider offers neither: the value marked `sensitive = true`, in a
     state backend that is encrypted, locked and readable only by the pipeline and the operators
     (IAC-SEC-91), recorded as a ruling in the ledger with the upgrade that would remove it
- A secret kept in Parameter Store is a `SecureString`, never a `String` or `StringList` and never
  `insecure_value` (IAC-SEC-66); a root output that carries a secret is marked `sensitive = true`
- `apply`, `destroy`, `import`, `taint`, `state` edits and `init -migrate-state` are the operator's; the plugin's approval gate (K22)
  asks before any of them, and before an `init` with the backend enabled (`init -backend=false` is enough
  for `fmt` and `validate`)

## 4. Validation

    terraform -chdir=<root> fmt -recursive
    env -i <the standing rule's allowlist> terraform -chdir=<root> validate
    env -i <the standing rule's allowlist> AWS_PROFILE=<profile> \
      terraform -chdir=<root> plan -var-file=<tfvars> -target=module.<new_a> -target=module.<new_b>

`fmt` only parses and runs in the project. `init -backend=false`, `validate`, the plan and `terraform test`
follow SKILL.md's standing rule on repository code: in the project only when git tracks no `.terraform`
or `terraform.d` directory, under `env -i` with the skill's own CLI configuration; otherwise `validate`
runs in the review's scratch copy and the plan and `terraform test` are the operator's step. Downloading
a provider is the user's step after a yes that names it. `fmt` and `validate` need no confirmation; the
plan reads live state, so K22 asks. When the project uses a policy engine, run it as its CI does and
report it (tflint as below); Checkov runs as the review's gate (below), never as the project's CI runs it.

Tests: the native framework (`*.tftest.hcl` files, `terraform test`) exists since Terraform v1.6.0, and
mock providers (`mock_provider` blocks) since v1.7.0 ("Test mocking is available in Terraform v1.7.0 and
later"). A `run` block executes `command = apply` unless it says `command = plan`, so a test file the
skill writes uses `command = plan` or mock providers, and K22 asks before `terraform test` either way.
Check the project's `required_version` before relying on mocks.

Static analysis: Checkov is the review's security gate (`core/scripts/iac-scan.py`, run by
`reviewing-terraform-changes` on every root module the change touches, hardened and offline, with no
module download and none of the repository's own Checkov configuration or skips applied): a new failing
check of disposition gate blocks the review until it is fixed or the user accepts it, and a missing
Checkov, or a scan that covered a root in part, leaves verification incomplete with the install remedy,
never clean and never Blocked by itself. A `#checkov:skip` comment is no fix: the gate counts the
suppressed check as failing and the review judges the suppression (IAC-SEC-92). tflint is optional and
advisory: run it when installed or when the project's CI does, and report it; a missing tflint is
reported as not run, never as clean. It never runs in place or as the project's CI runs it: a
repository can commit a TFLint plugin binary (`.tflint.d/plugins`, or a `plugin_dir` its `.tflint.hcl`
names, or a plugin label holding `../`) that TFLint starts, so it runs exactly as the review's check 4
does (`${CLAUDE_PLUGIN_ROOT}/skills/reviewing-terraform-changes/references/standalone-review.md` section 2:
check 3's scratch copy, `env -i` with a private `HOME`, a configuration of the skill's own passed by an
absolute `--config` with a `plugin_dir` outside the repository, and only the repository's plugin blocks
whose label, `source` and `version` match the strict patterns there, without `deep_check`, credentials
or `signing_key`), and `tflint --init` asks first, naming each plugin source and version, and installs
into a plugin directory of the run's own, never `~/.tflint.d/plugins`.

## 5. Review classes

Security findings take their class from their rule in the shared AWS IaC security catalogue,
`${CLAUDE_PLUGIN_ROOT}/skills/iac-security-reviewer/references/security-dimensions.md`, graded from the
effective permissions and exposure of what the configuration renders, never from syntax alone: a `"*"`
resource is judged by what its actions reach (IAC-SEC-01), `Principal: "*"` with its effect, conditions
and resource (IAC-SEC-11), and a comment never lowers a grade, while a specification item that names the
access can make it the intended one. The dependency audit's entries are graded by their catalogue rule
(IAC-SEC-81; an IAC-DEP-09 entry is IAC-SEC-80 instead), while a failed audit stays red until the user
accepts the entry, whatever severity the finding takes. The classes below are the rest, the code review's:

- **Blocker**: a destroy or replacement of an existing resource; a rename without `moved`; an
  architecture invariant broken; red fmt, validate or plan
- **Major**: a role, policy or attachment inside a resource module (module placement, section 2: the
  code reviewer's; the grant itself is graded under the catalogue, which can make it a Blocker); a
  variable without type or description; an output without description; missing
  `prevent_destroy` or deletion protection where data lives; per-resource tags instead of `default_tags`;
  an operator variable missing from the example tfvars; a module over about 300 lines
- **Minor** and **Nit**: naming polish, comment rot, redundant `depends_on`

## 6. Sources these defaults follow

Read these for the detail; this file does not restate them, and the project's rules override them:

- HashiCorp's agent skills (github.com/hashicorp/agent-skills, MPL-2.0): `terraform-style-guide`
  (`plugins/terraform/skills/terraform-style-guide`: file organisation, formatting, naming, variables,
  outputs, version pinning, review checklist) and `terraform-test`
  (`plugins/terraform/skills/terraform-test`: test files, run blocks, mocking, running tests)
- AWS Prescriptive Guidance, "Best practices for using the Terraform AWS Provider"
  (docs.aws.amazon.com/prescriptive-guidance/latest/terraform-aws-provider-best-practices/): security
  (least privilege, remote state encryption, "Perform static analysis"), backends, code base structure,
  provider version management, community modules
- Terraform's testing documentation (developer.hashicorp.com/terraform/language/tests and
  .../tests/mocking): the version facts in section 4
- Terraform's sensitive-data documentation (developer.hashicorp.com/terraform/language/manage-sensitive-data
  and .../manage-sensitive-data/write-only): the state and version facts in section 3
- The shared AWS IaC security catalogue
  (`${CLAUDE_PLUGIN_ROOT}/skills/iac-security-reviewer/references/security-dimensions.md`): the security
  rules the review applies, each with its safe form and source; the project's rules, the specification
  and the plan choose among safe forms but cannot require an unsafe one
