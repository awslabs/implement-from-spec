# Terraform review: the dependency audit

Read this when the audit's status line is not a pass, when its report lists an entry, or when the user
accepts an entry (SKILL.md steps 3, 4 and 6). For Terraform, `core/scripts/dependency-audit.py audit
--ecosystem terraform` is a static supply-chain audit: it reads the provider requirements, provider
blocks, module calls and dependency lock files as data and checks them against the rules IAC-DEP-01 to
IAC-DEP-10. Its gate, report, attribution, acceptance and fix-round handling are the ones the Python and
Java reviews use, so the procedure is theirs. This file does not copy it: it says where each part lives
and what the Terraform review does differently.

## Contents

1. The shared procedure
2. What the audit reads, and the results you act on
3. Entries become IAC-SEC-81 findings
4. Accepting an entry
5. Fix rounds

## 1. The shared procedure

Read in place under `${CLAUDE_PLUGIN_ROOT}/skills/`:

- The registration lines the preparation prints, and what each one means: step 1 of
  `reviewing-python-changes/SKILL.md`, the paragraph that opens "The last line registers the gate
  `dependency-audit`"
- Which report is authoritative (the one the latest `dependency-audit` result names, never simply the
  highest attempt number), the five blocks and how attribution, `Attribution unknown` included, decides
  what is the change's: section 1 and the first bullet of section 2 of
  `reviewing-python-changes/references/dependency-audit.md`

Read them with these substitutions: their `Quality gate:` line is this report's `Read-only checks:` line,
whose last entry is the audit's status line character for character; an advisory is an IAC-DEP entry; their
PY-DEP and JAVA-DEP checks and the Safety/security dimension are section 3 below; their step numbers are
theirs. Their remarks on advisory data, a dataset digest, an import or a refresh do not apply: the
Terraform audit uses no advisory data, and its `refresh` has no Terraform form. Everything else holds as
written: the audit runs in every review and every fix round, a failed audit is a red gate that keeps the
review Blocked, an audit that did not run or whose coverage was partial leaves verification incomplete, and a
not-run audit is never replaced by another tool, a Terraform command or a registry lookup.

## 2. What the audit reads, and the results you act on

- **What it reads**: every directory of the project directory (the repository root unless `--project-dir`
  names another) that holds a `.tf` or `.tf.json` file, outside `.terraform/`, and every directory a local
  module source names inside the repository; in each, `terraform { required_providers }`, `provider`
  blocks, `module` blocks, backend and cloud blocks (which make it a root module, as a provider block or a
  lock file does; a directory no module call of the repository names is a root module too, inferred),
  whether it declares a resource or data source of an installed provider (the built-in `terraform_data` and
  `terraform_remote_state` need none), the run-block modules and provider credentials of its `.tftest.hcl`
  and `.tftest.json` files (beside it and in its `tests` directory), the provider credentials of its
  `.tfquery.hcl` and `.tfquery.json` files, override files merged in Terraform's order, `.terraform.lock.hcl`,
  and any `.terraform/modules`, `.terraform/providers`, `.terraform/plugins` or `terraform.d/plugins`
  directory committed to the repository (IAC-DEP-10: Terraform reads such a cache instead of the pinned
  release). Terraform never
  runs (`init`, `providers lock` and `show` download providers and modules, and a provider is code), and no
  variable, local value, function or template is evaluated
- **What it does not read**: providers that only a resource or data source implies, the providers and
  modules a remote module declares, and what a remote module holds. The security reviewer's Supply chain
  and deployment group covers what the repository shows of those; a remote module's content is a
  coverage limitation (`unsure`), never clean
- **What it does not judge**: vulnerabilities. Provider advisory coverage is not available in this
  release and module vulnerability coverage is not available; the report says so on its `Data:` and
  `Inventory:` lines and in the status line's data field. An entry means a declaration breaks an IAC-DEP
  rule; no entry never means that no advisory affects a provider or a module, so the report never says
  "no known vulnerabilities"
- **Not run**, with the category the status line names:
  - `no Terraform file`: no `.tf` or `.tf.json` file in the project directory. When the configuration
    lives in a directory the user names, run the audit once more with `--project-dir <that directory>`,
    and every later run of this review carries it; otherwise the remedy is the user's
  - `time limit`: `--total-timeout <seconds>` with the value the user gives, kept below 600, the Bash limit
  - `too many Terraform files`: the remedy as printed is the user's (a narrower `--project-dir` only on
    their word)
  - `attachment failed` and `gate not recorded`: run the audit once more on the same snapshot; a second
    not run stands
  - `snapshot does not cover the build` and `pasted diff`: SKILL.md step 1; a review of the working tree or
    of a commit range is what audits the declarations
- **Partial** (coverage partial: never a pass, and a fail stays a fail): `declarations not read` (a
  source, version or provider requirement outside the literal subset the audit reads: an interpolation, a
  function call, a variable or local value, a heredoc, a duplicate argument, block or declaration, an
  override of nothing, invalid JSON or a duplicate JSON key), `file not read`, `file over a limit`, `lock
  file not read`, `local module not read`, `module source not recognised`, `version constraint not read`,
  `too many declarations`, `too many entries` (more than the audit's entry limit: a smaller `--project-dir`
  is the user's remedy; the entries already found still stand), `test file not read` (a test file no
  configuration directory runs), `query file not read` (a `.tfquery.hcl` or `.tfquery.json` file in a
  directory with no configuration file, so its provider blocks were not read) and `root
  module not established` (a directory that would be a root only because nothing calls it, while a module
  call the audit could not read may name it). Each remedy is the user's change to the configuration; the entries the
  audit found are findings all the same, and the declarations it could not read are yours to judge under
  IAC-SEC-81 (SKILL.md step 4, item 8). A module source built from a variable or a function names no
  code the review can see: report it as IAC-SEC-81 Major `unsure` with what decides it, never as clean

## 3. Entries become IAC-SEC-81 findings

An entry line reads:

    - module <directory>; <coordinate> <version phrase> (<scope>); at: <file> > line <n> > <declaration>; rule: <IAC-DEP-nn> (<occurrence id>) <class>: <title>; remedy: <what to do>

A `.tf.json` entry has no line. Every entry of the four blocks *Introduced by this change*, *Attribution
unknown*, *Accepted by the user* and *Pre-existing* is one finding (a not-run result's entries included;
none is dropped), under group 4 (Exposure and data protection, where the catalogue's Supply chain and
deployment group reports), rule IAC-SEC-81 with the entry's rule id, source `dependency audit` (an
IAC-DEP-09 entry is rule IAC-SEC-80, static credentials in a provider block; every other IAC-DEP entry is
IAC-SEC-81):

    F<n> [<severity>] <file>:<line> - 4 Exposure and data protection (<IAC-SEC-81, or IAC-SEC-80 for IAC-DEP-09>; IAC-DEP-<nn>) - <coordinate and what breaks the rule>. Why: ... Evidence: <the declaring line; the report line>. Fix: <the remedy, or the question>

- **Location**: the `at:` file and line. For a `.tf.json` entry, find the declaration's line by reading
  the file, never invent one; for IAC-DEP-01 (no lock file) the location is the root module's file the
  entry names, and the Fix names the lock file to commit
- **Severity**: the catalogue rule's, set from the code, never the audit's class alone. For the cases the
  audit can tell apart the two agree (IAC-SEC-81's Severity: Major for IAC-DEP-01 to IAC-DEP-07, Blocker
  for a module archive over plain http (IAC-DEP-06), Minor for a provider without a source address
  (IAC-DEP-08); IAC-DEP-02 also covers a lock entry with no `h1:` or `zh:` checksum, Major; IAC-DEP-01 is
  Minor for an inferred root, a directory with no provider, backend or cloud block that no module call
  names, which a reusable module published on its own also is: its remedy reads "if this directory is
  deployed as a root module, commit its lock file; a reusable module does not need one", and a Minor never
  fails the audit, so report it Minor with that question as the Fix unless the repository shows the
  directory is deployed as a root (a pipeline, a backend configuration file, a README that applies it),
  then Major; once a provider, backend or cloud block establishes the root the audit reports Major, and a
  change that adds that block makes the Major introduced; IAC-DEP-05 fires on a git source with `depth` in
  its query (ref then names a branch or tag to git, whatever it looks like) or with other than exactly one
  decoded `ref` that is a full commit hash, and on a Mercurial source with other than exactly one decoded
  `rev` that is a full 40-hex changeset id; IAC-DEP-09, static credentials in a provider block, follows IAC-SEC-80's: Blocker for a
  literal `secret_key` or `token`, Minor for a literal `access_key` alone with no `secret_key` or `token`
  literal in the same block; IAC-DEP-10, a committed `.terraform/modules`, `.terraform/providers`,
  `.terraform/plugins` or `terraform.d/plugins` directory, is Blocker, under IAC-SEC-81 like every IAC-DEP
  entry but IAC-DEP-09). Where the code decides a case the audit cannot see, the finding takes the
  catalogue's severity and its Why names both: IAC-SEC-81 grades a tag ref on a module the organisation
  owns, where the repository's rules are silent, Minor, while the audit, which cannot see who owns a
  module, reports it under IAC-DEP-05 as Major. When the repository shows the module is the
  organisation's own, report it Minor, say in the Why that the audit's class is Major, and make the Fix
  the question: pin the commit hash, or accept the entry (section 4). Raise the severity when the code
  shows an exposure the entry alone does not (a module from an archive any party on the path can change,
  applied with the deployer's credentials, is already the Blocker case), as the catalogue's severity
  classes say
- **Gate**: the finding's severity never changes the gate. A failed audit stays red, and the review
  Blocked, until the code is fixed or the user accepts the entry (section 4), also when the catalogue
  grades the finding below the audit's class: the report says both, the finding at its severity and the
  `Dependency audit: fail` line as printed
- **Fix**: the remedy as the report gives it. A remedy that names `terraform providers lock` or
  `terraform init -upgrade` is a command for the user (or the operator) to run, which downloads every
  provider from its registry: write it as the user's step and never run it from the review. A
  version or a commit hash the Fix names comes from the module's registry page or repository as the user
  confirms it, never from memory
- **Merge**: a security reviewer's IAC-SEC-81 finding on the same declaration is the same finding, source
  `dependency audit, Claude`, its Evidence the reviewer's path (an IAC-DEP-09 entry merges the same way
  with an IAC-SEC-80 finding on the same provider argument); a code reviewer's TF-MOD-09 or TF-PRV-03
  finding on it (a `version` on a local path, a constraint style) stays its own finding, because it is a
  correctness defect and not the supply-chain hazard
- **Disposition**: *Introduced by this change* and *Attribution unknown* are findings of the change (an
  unknown attribution counts as the change's because nothing shows the base had it); *Pre-existing* goes
  under *Pre-existing*, with an escalation note on a Blocker, unless the change makes the declaration
  reachable from a root it applies (a new call of a module that already held it); *Accepted by the user* is
  `deferred: <the user's words>`, its severity kept. An entry is never `covered by gate`
- **Not findings**: the *Could not be evaluated* lines, which are notes (each has already kept the result
  from passing with complete coverage), a lock entry with `zh:` hashes only, and a child module's provider
  constraint without an upper bound

An IAC-DEP finding counts as a security finding in this review, like groups 3 and 4: it sets the
recommendation as they do (SKILL.md step 5), and a Blocker or Major among them is deferred only by the
user, who accepts the entry as section 4 says.

## 4. Accepting an entry

Accepting is the user's alone, in this conversation, never your judgment, because it keeps a declaration
whose code can change after review. The shared section 3 of
`reviewing-python-changes/references/dependency-audit.md` holds, with Terraform's ids: run the audit again
with `--accept <occurrence id>` (the id printed in parentheses after the rule id, such as
`IAC-DEP-05-440807e475d7`, accepts that one entry) for every entry the user has accepted so far in this
review, or with the rule id alone (`--accept IAC-DEP-05`) only when the user accepts every entry of the
rule in those words. Acceptance is an argument of each run, not a record, so a fix round's audit carries
every one. The new result supersedes the failed one; the accepted entries move to *Accepted by the user*;
then save the findings, print the state block and send the report again, its `Read-only checks:` line
carrying the new status line. An occurrence id is bound to its directory and declaration: an edit that moves
or renames the module call gives it a new id, which the user accepts again or the fix removes.

## 5. Fix rounds

Each round's audit runs on the round's snapshot with `--ecosystem terraform` and every other option this
review's first run carried (every `--accept` the user gave, and any `--project-dir`, `--total-timeout` and
`--dependency-audit on`), by the same interpreter, against the same base. A dependency finding is `closed`
only when the round's report has complete coverage (the status line's last field begins `coverage
complete`) and no longer lists the entry, and the declaration itself changed: a pinned version, a full
commit hash, a committed lock file, an explicit source address, or a module moved into the repository. A
partial or not-run result cannot show the entry is gone. The fix is the remedy in the file that declares it;
from `implementing-terraform-from-spec`, a fix outside the approved plan's *Owns* (a lock file the plan does
not own, a module source another task owns) is an amendment (contract section 5).
