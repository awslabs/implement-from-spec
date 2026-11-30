# CDK review: the dependency audit

Read this when the audit's status line is not a pass, when its report lists an entry, or when the user
accepts an advisory (SKILL.md steps 3, 4 and 6). To the audit a CDK app is a Python or a Java project:
the review names the ecosystem by the app's language (section 2), and `core/scripts/dependency-audit.py`
reads PyPI from the app's requirements, lock and declaration files and Maven or Gradle from its
`pom.xml` or Gradle build, exactly as in the Python and Java reviews, so the procedure is theirs. This file does not copy it: it says where each part lives and what the CDK review
does differently.

## Contents

1. The shared procedure
2. What the audit covers in a CDK app
3. Entries become CDK findings
4. Fix rounds

## 1. The shared procedure

Read in place under `${CLAUDE_PLUGIN_ROOT}/skills/`, for the ecosystem the report names (both for an app
that holds both):

- The registration lines the preparation prints, and what each one means: step 1 of
  `reviewing-python-changes/SKILL.md` or `reviewing-java-changes/SKILL.md`, the paragraph that opens "The
  last line registers the gate `dependency-audit`"
- The status lines, what pass, fail, not run and off mean for the review, the not-run categories you act
  on yourself and those whose remedy is the user's, and the options allowed only on the user's word:
  the "Dependency audit" paragraphs of step 3 of `reviewing-python-changes/SKILL.md` (PyPI) or
  `reviewing-java-changes/SKILL.md` (Maven, Gradle)
- Reading the report, entries becoming findings, accepting an advisory and fix rounds: sections 1 to 4
  of `reviewing-python-changes/references/dependency-audit.md` or
  `reviewing-java-changes/references/dependency-audit.md`

Read them with these substitutions, because the CDK report has its own form (SKILL.md step 5): their
`Quality gate:` line is the CDK report's `Read-only checks:` line, whose last entry is the audit's status
line character for character; their tests are the CDK gate `tests` (`standalone-review.md` section 3);
their Safety/security dimension is section 3 below; their step numbers are theirs, and this skill's
steps are named where this file uses them. Everything else holds as written: the audit runs in every
review and every fix round, a failed audit is a red gate that keeps the review Blocked, an audit that
did not run or whose coverage was partial leaves verification incomplete, and a not-run audit is never
replaced by another tool, an installer or a web lookup.

## 2. What the audit covers in a CDK app

- **A Python app**: every lock, pin and requirements file under the project directory, outside virtual
  environments and build output, each one module: the app's `requirements.txt` and
  `requirements-dev.txt` and the requirements files of the Lambda asset directories the app bundles
  alike. The CDK Developer Guide recommends the `==` operator "to specify exact versions for all
  dependencies" (`implementing-cdk-from-spec/references/cdk-practices.md` section 8); a requirement given
  as a range (`constructs>=10.0.0,<11.0.0`) names no version the advisory data can place, so the audit
  reads `not run (requirements not pinned: ...)` and verification stays incomplete until the user pins
  it or commits a lock file. The pin is the user's change, never the review's
- **A Java app**: the app's Maven or Gradle build, resolved by the build tool offline from what the
  tests fetched, with the user's permissions, as the Java review's audit does: the project's build
  executes at review time and offline is requested, not enforced (threat model TM-74, accepted there).
  The CDK review inherits that treatment unchanged and adds no executing step of its own beyond the
  synthesis it already runs (TM-38). Run the audit after the tests, as for Java, so the build tool finds
  what the tests fetched. A Python app's audit runs nothing: its files are read as data
- **Where the app lives**: the audit's project directory is the repository root. When `cdk.json` is not
  there and the first run reads `not run (no build file: ...)` or `not run (no Python dependency file:
  ...)`, the directory holding `cdk.json` is the app's project directory: run the audit once more with
  `--project-dir <that directory>`, and every later run of this review carries it
- **The ecosystem**: the preparation registers the gate for `--ecosystem maven,pypi --for-stack cdk`
  (`register_args` of `dispatch.json`, the ecosystems a CDK app can be audited in), so an audit of the
  snapshot that covers neither records `not run (registered ecosystem not audited: ...)`, never a pass of
  an audit that did not cover the app — a repository with Terraform files and no Python or Java dependency
  file is the case this catches: without the explicit `--ecosystem` the audit's own selection would take
  the Terraform files and pass on them with the app unaudited. `--for-stack cdk` catches a second case the
  ecosystem list alone cannot: a PyPI side whose project declares no Python dependency passes with
  nothing to match, which is right for a project with no third-party package but wrong for a CDK app
  (it always depends on `aws-cdk-lib` somewhere the audit does not read, such as `package.json` for a
  TypeScript app), so that case also records `not run (registered ecosystem not audited: the gate was
  registered for a CDK app's Maven or PyPI dependencies, and the project declares no Python dependency in
  a file the audit reads, so the app's dependencies are not audited: ...)`. SKILL.md step 3 then names the
  ecosystem to audit from the app's language (`--ecosystem pypi` or `maven`). A status line or a
  `Data:` line that names Terraform is never this app's audit: verification is incomplete; run it again
  with the app's `--ecosystem` (and `--project-dir`, above)
- **What it does not cover**: the app's Node.js side (the CDK CLI, `package.json`, the packages of a
  TypeScript app) is no ecosystem of the audit. An app in another language is audited with
  `--ecosystem pypi`: its Python Lambda assets are audited, and with none the audit reads `not run (no
  Python dependency file: ...)`, which leaves verification incomplete like any audit that did not run
  (its `--project-dir` remedy applies only to an app outside the repository root, above); either way the report says the
  app's own dependencies were not audited, and why. Files the repository ignores are never
  read; a `cdk.out/` it does not ignore holds staged copies of asset directories whose requirements files
  are read as modules of their own, and a finding's line is then the source file the asset was staged
  from, never the copy

## 3. Entries become CDK findings

Every entry of the four blocks the shared section 2 names is one finding, with this CDK form: group 6
(CDK mechanics, which owns the app's dependencies), check PY-DEP-01 for a PyPI entry and JAVA-DEP-01 for
a Maven or Gradle one, source `dependency audit`, the class the report gives. It goes under the report
template's heading for that class (SKILL.md, section 5 Report), in that heading's form: a Blocker or Major
carries no severity tag, the heading gives it, and *Pre-existing* and *Minor and Nit* add theirs:

    F<n> <file>:<line> - 6 CDK mechanics (PY-DEP-01) - <name>==<version> matches <advisory ids> (<item ID or none>). Why: ... Evidence: <the declaring line; the report line>. Fix: <the reported fix | the question> Source: dependency audit.

A dependency finding carries a dependency rule id, PY-DEP-nn for Python and JAVA-DEP-nn for Java, never
an IAC-SEC id: the IaC catalogue's rules are for the stacks the app defines, not for its own packages.

The class is the script's and is not re-graded, a build-time library included: `aws-cdk-lib`,
`constructs`, cdk-nag and the test tools run at synthesis on the machines that synthesise and deploy,
with their credentials, so "it does not ship in a Lambda function" never lowers it. A dependency
finding counts as a security finding in this review, like groups 4 and 5: it sets the recommendation as
they do (SKILL.md step 5), and a Blocker or Major among them is deferred only by the user, who accepts
the advisory as the shared section 3 says, because a failed audit stays a red gate whatever is deferred.
Never accept one yourself.

## 4. Fix rounds

Each round's audit runs on the round's snapshot with every option this review's first run carried
(every `--accept` the user gave, and any `--project-dir`, `--ecosystem`, `--profile`, `--build-tool`,
`--timeout`, `--total-timeout` and `--dependency-audit on`), by the same interpreter, as the shared
section 4 says, and a dependency finding closes only as that section says. Its fix is the version the
Fix names, in the file that declares it (the app's requirements or lock file, a Lambda asset
directory's requirements file, or the `pom.xml` or Gradle build); from `implementing-cdk-from-spec` it is
an amendment when the approved plan names another version.
