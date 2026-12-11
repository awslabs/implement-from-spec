# Standalone Terraform review

What the review skill adds to `implementing-terraform-from-spec`'s `review.md`,
`terraform-practices.md` and `review-focus.md` (read in place; this file does not restate them). It
applies standalone and when the implementing skill calls the review. The snapshot, the review state and
the fix rounds are contract section 9 and SKILL.md steps 1, 5 and 6.

## Contents

1. What counts as a Terraform change
2. Read-only checks (the quality gate)
3. Check groups without a plan or specification
4. Rollback evidence

## 1. What counts as a Terraform change

- In scope: `*.tf`, `*.tf.json`, `*.tftest.hcl`, `*.tfvars.example`, backend configuration files
  (`*.hcl` passed to `-backend-config`), `.terraform.lock.hcl`, `.tflint.hcl`, and policy or template
  files the configuration reads (`file()`, `templatefile()`, `jsondecode(file(...))` targets)
- Findings by path alone, never opened: a `*.tfstate` or `*.tfstate.backup` file, a real `*.tfvars` or
  `*.auto.tfvars` file, anything under `.terraform/`. Adding one to version control is a Blocker
  (`terraform-practices.md` section 3: no secrets in HCL or example tfvars; state holds secrets in plain
  text)
- Root modules: the directories the project's CLAUDE.md names as roots; otherwise the directories that
  hold a `backend` block or a `provider` block. A changed child module is validated through the roots
  that call it, and on its own when no root in the repository calls it
- Change modes map to the external script's arguments exactly as SKILL.md step 1 lists them. For a pull
  request: the user checks out the branch; the range is `$(git -C <repo> merge-base <target> HEAD)..HEAD`
  with `<target>` the branch the PR merges into. Never fetch, pull or check out a branch yourself

## 2. Read-only checks (the quality gate)

Run from the main conversation while the stages work; the reviewers never run them. Each command below
changes nothing in the repository and, but `fmt`, runs only in check 3's scratch copy; anything that
would write there (an `init` in place, `fmt` without `-check`, `tflint --fix`) is not run, and a check
that wrote there would change the candidate, so `record-gate` would refuse its result. Write each output to `<work>/<name>.txt` (SKILL.md step 1, the review's scratch
directory) and attach it as `<DIR>/gates/<name>.txt` (never redirect into `<DIR>`: in the implementing
skill's gated session the approval gate denies every write there), and record checks 2 and 3 with
`record-gate` (SKILL.md step 3) under the names `terraform-fmt` and `terraform-validate:<root>`: `pass`
when green as defined below, `fail` when red, and `not-run` with `--reason` when the check could not run
to a result (binary missing or too old, download declined, the sandbox blocking the provider plugin),
never `fail`. Checks 2 and 3 are the quality gate; check 4 is an advisory tool outside it, not recorded,
whose findings go into the triage; check 5 is the Checkov gate, which records itself.

1. **Binaries**, read-only:

       python3 -I "${CLAUDE_PLUGIN_ROOT}/core/deps/doctor.py" --stack terraform --project <repo> --json

   Exit 69 names the gap (terraform missing or older than the plugin's minimum). In a review that is not
   a stop: the checks that need the binary are recorded as `not-run` with that reason (below), and the
   review continues. Point the user to `/implement-from-spec:setup`; never install anything. Also compare
   `terraform version` with the roots' `required_version`: an older binary cannot validate them, which
   is "not run: terraform <v> is older than required_version <c>", not a red result

2. **Format**: `fmt` only parses text, so it runs in place, under check 3's environment (step b, with
   `<work>/tf/home` as `HOME` and no CLI configuration) so no inherited `TF_CLI_ARGS` changes it:
   `python3 -I "${CLAUDE_PLUGIN_ROOT}/core/scripts/tf-scratch.py" fmt --repo <repo> --tfwork <work>/tf --out <work>/terraform-fmt.txt`.
   Its JSON `exit` is terraform's (`fmt -check -recursive -diff`): 0 is green; 3 lists the
   files that are not formatted (red, with the diff as evidence); any other exit is a parse error,
   reported as red with its message

3. **Validate**: "Validation requires an initialized working directory with any referenced plugins and
   modules installed", and it "does not validate remote services, such as remote state or provider
   APIs" (developer.hashicorp.com/terraform/cli/commands/validate). For each affected root:
   - **Never in place.** `validate` starts the provider plugins the root's `.terraform/providers` holds,
     and `init` installs from `.terraform/modules` and from a `terraform.d/plugins` directory: "If a
     `terraform.d/plugins` directory exists in the current working directory then Terraform will also
     include that directory, regardless of your operating system"
     (developer.hashicorp.com/terraform/cli/config/config-file, "Implied Local Mirror Directories"). A
     repository can commit all three, and Terraform then runs the repository's code on this machine
     (tested with Terraform 1.16.6: `validate` in a root with a committed
     `.terraform/providers/registry.terraform.io/hashicorp/aws/<version>/<platform>/terraform-provider-aws`
     and a matching lock file ran that file; `init` offline installed a committed
     `terraform.d/plugins/.../terraform-provider-aws` as `hashicorp/aws (unauthenticated)`, and with
     `-chdir` it reads the `terraform.d/plugins` of the shell's own working directory, not the root's).
     The review cannot tell a `.terraform/` the user's own `init` wrote from one the repository supplied,
     so a root is never validated in place, initialised or not, and no `init`, `plan` or `test` ever runs
     in the repository (check 6). `init -backend=false` and `validate` run in a scratch copy under
     `<work>` (steps a to f below) that holds only regular files git tracks, and none under a `.terraform`,
     `terraform.d` or `.tflint.d` directory in any ASCII letter case: the default macOS and Windows file
     systems ignore case, so Terraform opens a committed `.TERRAFORM` as `.terraform`. Four more levers
     are closed there, each seen with Terraform 1.16.6:
     - **The environment.** A `TF_CLI_CONFIG_FILE` the project's shell setup exports can hold
       `dev_overrides`, with which commands other than `init` "will disregard the lock file's entry ...
       and will use the given directory instead" (config-file, "Development Overrides for Provider Developers"), a
       directory of the repository; `TF_CLI_ARGS*`, `TF_DATA_DIR`, `TF_PLUGIN_CACHE_DIR` and
       `TF_REATTACH_PROVIDERS` change what runs or where it is read from. Every command runs in an
       environment built from nothing with a fixed allowlist (step b), so none of them is inherited
     - **The CLI configuration.** Only one the review writes: its explicit `provider_installation` block
       switches every implied mirror off, the shell's working directory included ("If your CLI
       configuration does not include a `provider_installation` block at all, Terraform produces an
       _implied_ configuration", same page). A `filesystem_mirror` path is written only as an absolute
       resolved path outside the repository: Terraform expands neither `~` nor `$HOME` there and resolves a
       relative path against the `-chdir` directory, the copy, so `~/.terraform.d/plugins` written as
       text reads a committed `<root>/~/.terraform.d/plugins`
     - **Symlinks.** A committed symlink, a parent component of `<root>` included, can take `-chdir` out
       of the copy into the checkout: the copy holds none (a tracked symlink makes validate not run), and
       the resolved path of `<root>` must lie under the copy
     - **Export attributes.** `git archive` leaves out files a committed `.gitattributes` marks
       `export-ignore`, so a configuration that does not validate passes: the copy reads every blob from
       git directly and never uses `git archive` or `rsync`
   - **A Terraform working directory or provider mirror in the repository is a finding.** List what is
     under version control, in any letter case (staged and working-tree modes read the index; in the
     committed-range mode add `--rev <b>`, which lists the tree of `<b>` instead):

         python3 -I "${CLAUDE_PLUGIN_ROOT}/core/scripts/tf-scratch.py" check-repo --repo <repo> [--rev <b>]

     Its `tracked_directories` are the `.terraform` and `terraform.d` directories git tracks (`tracked`, the
     entries under them; the git pathspec `:(icase,glob)**/.terraform/**`), and an `errors` entry means the
     listing did not complete: the check is then not run with that line.

     Every listed directory is an IAC-SEC-81 finding by path alone, never opened (section 1), and the
     dependency audit's IAC-DEP-10 entry for it when the audit reports one (merged with it,
     `references/dependency-audit.md` section 3): Terraform installs the modules and providers it holds
     and runs them in place of the pinned releases, on every machine that runs `init`, `validate` or
     `plan` in that directory. Without an audit entry: Blocker when the change adds it (section 1),
     pre-existing otherwise. A `.terraform/` that git ignores is the user's own working directory: no
     finding, and still never used by this check
   - **a. The scratch copy**, built once per review under `<work>/tf` (`<work>` is SKILL.md step 1's
     scratch directory, outside the repository) and shared by checks 3 and 4. It holds the files git
     tracks at the reviewed revision, each copied as a regular file without its executable bit, minus
     state, real tfvars and the three directories above, compared in lower case (`*/.git/*`, `*/.claude/*`,
     `*/.terraform/*`, `*/terraform.d/*`, `*/.tflint.d/*`, `*.tfstate*`, `*.tfvars`, `*.tfvars.json`
     against `/` and the lower-cased path). Working-tree, staged and explicit-files modes take the working
     tree's content of the tracked files and of the untracked files git does not ignore (the change's new
     files; `git ls-files -z --cached --others --exclude-standard`), so an ignored `.env` or key is never
     copied; a file deleted in the working tree is not part of the candidate. The committed-range mode
     always builds from `<b>`, never from the working tree, reading each blob from git (`git ls-tree -r -z
     --full-tree <b>`, which lists a symlink as mode `120000` and a submodule as `160000`, then
     `git cat-file blob`). One call builds it (`--working-tree`, or `--rev <b>` for a committed range;
     `--root` once per affected root):

         python3 -I "${CLAUDE_PLUGIN_ROOT}/core/scripts/tf-scratch.py" copy --repo <repo> --tfwork <work>/tf --working-tree --root <root>

     A symlink (a parent directory of a file included), a submodule or any other entry that is not a
     regular file is refused (`refused`: `symlink: <path>`, `not a regular file: <path>`, `<mode> <type>:
     <path>`), never copied. Then three checks run on what was built: the refused list, a search of the
     copy for any link and any `.terraform`, `terraform.d` or `.tflint.d` name in any case (`unsafe`), and
     whether each `<root>` resolves to the copy itself (a root at the top of the repository, `<root>` = `.`)
     or below it (`roots.<root>.ok`, otherwise "<root> resolves outside the scratch copy"). `ok` false, or
     any `errors` entry, makes validate (and check 4) not run with the JSON's `reason` ("the scratch copy
     cannot be built safely: <the line>"); a copy that is not safe is removed at once (`removed`), so no
     later command can run in it. Exit 2 is a failure before the copy was complete (its `error` is the
     reason; nothing is left behind)
   - **b. The environment.** The script resolves the binary first: the first `terraform` on `PATH` whose
     path and target lie outside the repository and the working directory (a project's shell setup can
     put its own directory first on `PATH`); `<terraform>` is that absolute resolved path (the JSON's
     `terraform`), and `<tfdir>` its directory. Every Terraform command of checks 2 and 3 runs in an
     environment built from nothing, with only these variables: `PATH` (`<tfdir>`, then the system
     directories: `/usr/bin` and `/bin`; on Windows `System32` and the Windows directory, with the
     `SystemRoot` Windows needs), `HOME=<work>/tf/home` (on Windows `USERPROFILE`, `APPDATA` and
     `LOCALAPPDATA` inside it), the temporary directory (`TMPDIR`, the caller's, else `/tmp`; on Windows a
     private `TEMP` and `TMP`), `CHECKPOINT_DISABLE=1` and `TF_CLI_CONFIG_FILE=<work>/tf/cli.tfrc`:

         python3 -I "${CLAUDE_PLUGIN_ROOT}/core/scripts/tf-scratch.py" terraform --tfwork <work>/tf --root <root> --repo <repo> [--proxies] [--out <work>/<name>.txt] <providers|get|init|validate>

     After the user's yes to a download (steps c and d), and only then, `--proxies` adds the proxy
     variables the user's environment sets (`HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY`) with their values.
     The script runs nothing else: `plan`, `test`, `apply` and every other subcommand are refused, and it
     never runs Terraform outside `<work>/tf/src`. Exit 2 means it did not start (the binary missing,
     inside the repository, or not trusted): not run with its `error`. `HOME` is the
     copy's own empty directory, so no `~/.terraformrc`, credentials file or plugin cache of the user's is
     read: a private registry then fails to authenticate and the check is not run with init's message.
     `TMPDIR` stays the caller's short temporary directory: Terraform and TFLint talk to their plugins
     over Unix sockets created there, and a socket path is limited to about 104 bytes on macOS (with
     `TMPDIR` under `<work>/tf`, TFLint's bundled ruleset failed to start: "Unrecognized remote plugin
     message").
     Before the first command, write `<work>/tf/cli.tfrc` in its offline form, once: the mirror form of
     step d when a mirror qualifies, otherwise an empty `provider_installation {}` block, which gives
     Terraform no installation method at all (tested: init then finds "no available releases"):
     `python3 -I "${CLAUDE_PLUGIN_ROOT}/core/scripts/tf-scratch.py" cli-config --tfwork <work>/tf --repo <repo> --offline`.
     Only a yes in step d replaces it, with the `direct {}` form
   - **c and d. Downloads.** `init` in the scratch copy runs without a question only when both of these
     hold, which together rule out a download:
     - **No module at all.** `init` installs every module a `module` block names: "During init,
       Terraform searches the configuration for `module` blocks, and retrieves the source code for
       referenced modules from the locations given in their `source` arguments"
       (developer.hashicorp.com/terraform/cli/commands/init, "Child Module Installation"), and neither
       `-backend=false` nor a provider mirror stops that (tested with Terraform 1.16.6: `init -backend=false`
       with only a `filesystem_mirror` tried to download a `git::https://` and a registry module source;
       `-get=false` is no way around it, since `init` then fails on any module, a local one included). A
       text search cannot tell reliably which sources download: Terraform also reads `.tf.json` files ("a
       JSON-based variant of the language ... named with the `.tf.json` file extension",
       developer.hashicorp.com/terraform/language/files), a block's `source` can sit any number of lines
       below `module`, and a local module can call remote ones, live outside the copy or be a symlink. In
       the JSON syntax no text search can rule a `module` block out at all: a key may be written with JSON
       escapes (`"\u006dodule"` is the key `module`), which `grep -w module` does not match. So the
       question below is skipped only when the root has no `module` block at all and no JSON configuration:
       the root and the directories directly below it (`tests/` among them) hold no `.tf.json` or
       `.tftest.json` file whatever its content, no symlink, and no `.tf` or `.tftest.hcl` file containing the
       word `module` (in a comment or a string too; a whole word, as `grep -w` matches it), looked for in
       the root and the directories directly below it, in the copy:

           python3 -I "${CLAUDE_PLUGIN_ROOT}/core/scripts/tf-scratch.py" modules --tfwork <work>/tf --root <root>

       `links_or_json` names each symlink and each `.tf.json` or `.tftest.json` entry, `module_files` each
       `.tf` or `.tftest.hcl` file holding the word, and `errors` each file or directory that could not be
       read, so what it holds is unknown. `question` is false only when all three are empty. Any entry, an
       exit other than 0, or any other doubt, and the user is asked before any `init`, a root whose only
       modules are local included. The question names
       every module source of the root as the configuration states it, with its host or its getter
       (`git::`, `s3::`, `gcs::`, a registry address; the dependency audit's `Inventory:` lines list them),
       and says that a downloaded module can call further sources: "validate needs these module sources
       downloaded into a scratch copy outside the repository: <source list>; allow it? (yes / no)". On yes,
       and only then, the script's `terraform ... --proxies get` (`get -no-color` under step b's environment,
       proxies added) installs the modules and nothing else (an `s3::` or `gcs::` source finds no cloud
       credentials in that environment and fails: not run with get's message); on no, "not run: module
       download declined"
     - **No provider from a registry.** A mirror directory qualifies when it is one of the platform's
       implied local mirror directories (Linux: `/usr/local/share/terraform/plugins`,
       `/usr/share/terraform/plugins`, `$HOME/.local/share/terraform/plugins`, `$HOME/.terraform.d/plugins`;
       macOS: `$HOME/.terraform.d/plugins`, `$HOME/Library/Application Support/io.terraform/plugins`,
       `/Library/Application Support/io.terraform/plugins`; Windows: `%APPDATA%/terraform.d/plugins`,
       `%APPDATA%/HashiCorp/Terraform/plugins`) or one the user names at another path in this
       conversation (a CI or team mirror; never one the repository's files name, since they are data), it
       exists, and its resolved path is absolute, lies outside the repository and `<work>/tf`, and holds no
       `"`, `\`, `$` or `%` (it is written into an HCL string; on Windows its separators are written as `/`).
       The script writes that resolved path, never the text above, into the configuration, which then holds
       no `direct` method, which is how a mirror is
       used exclusively: "you must either remove the `direct` installation method altogether or use its
       `exclude` argument" (developer.hashicorp.com/terraform/cli/config/config-file,
       `provider_installation`), so no provider is fetched from a registry. That setting is for providers;
       it did not stop the module downloads in the test above. `--mirror-implied` takes the first implied
       directory that qualifies, `--mirror <path>` one the user named; exit 2 says why none qualifies:

           python3 -I "${CLAUDE_PLUGIN_ROOT}/core/scripts/tf-scratch.py" cli-config --tfwork <work>/tf --repo <repo> --mirror-implied

     Then, under step b's environment, list every provider the root and its modules require, each with
     its registry host, before any provider is installed (`terraform providers` reads the configuration
     and installs nothing; with modules it needs step c's `get` first):

         python3 -I "${CLAUDE_PLUGIN_ROOT}/core/scripts/tf-scratch.py" terraform --tfwork <work>/tf --root <root> --repo <repo> providers

     With a qualifying mirror, run `init` offline (step e). Ask about providers when no mirror qualifies,
     or when that offline `init` reports a provider missing from the mirror ("no available releases",
     "could not retrieve the list of available versions"), so this question can follow a failed offline
     `init`: "validate needs these providers downloaded into a scratch copy outside the repository:
     <every line of `terraform providers`, a host other than registry.terraform.io named as such>; allow
     it? (yes / no)". On yes, replace the configuration with the `direct {}` form, so the providers come
     from their origin registries and still no implied mirror is read, add the proxy variables (step b)
     and run `init` again; on no, "not run: provider download declined":

         python3 -I "${CLAUDE_PLUGIN_ROOT}/core/scripts/tf-scratch.py" cli-config --tfwork <work>/tf --repo <repo> --direct

     Both questions are asked one at a time and name exactly what the listing printed; the report's
     validate line repeats the sources downloaded
   - **e. Init and validate**, under step b's environment, with `-lockfile=readonly` when the copy has a
     `.terraform.lock.hcl` (the script adds it then), so the check uses the locked provider versions
     ("suppress the lockfile changes, but verify checksums against the information already recorded",
     developer.hashicorp.com/terraform/cli/commands/init); `-backend=false` never touches the remote
     state (`init` is `init -backend=false -input=false [-lockfile=readonly]`, `validate` is
     `validate -no-color`, both with `-chdir=<work>/tf/src/<root>`; the JSON's `command` is the command as run):

         python3 -I "${CLAUDE_PLUGIN_ROOT}/core/scripts/tf-scratch.py" terraform --tfwork <work>/tf --root <root> --repo <repo> init
         python3 -I "${CLAUDE_PLUGIN_ROOT}/core/scripts/tf-scratch.py" terraform --tfwork <work>/tf --root <root> --repo <repo> --out <work>/terraform-validate-<n>.txt validate

     An `init` (or `get`) that fails on the configuration itself (a parse error such as "Unclosed
     configuration block" in the copy's files) is a red validate result with that message, since the
     copy holds exactly the reviewed files. An `init` that fails on a checksum (the lock file records no
     checksum that matches the mirror's or the registry's package for this platform) is not run with
     init's message, never a reason to drop
     `-lockfile=readonly`. When `validate` fails with "Failed to load plugin schemas" while `init`
     succeeded, the provider plugin did not start. Name Claude Code's macOS sandbox (it blocks Unix
     sockets) only when the message says so (a socket, "operation not permitted"); otherwise the reason
     is "provider plugin could not start" with the first error line. Either way record it as not run,
     never as `fail`, which makes verification incomplete and leaves the recommendation to the findings;
     never report it as passed or as a defect in the change:

         python3 -I "${CLAUDE_PLUGIN_ROOT}/core/scripts/review-snapshot.py" record-gate <DIR> \
             --name "terraform-validate:<root>" --status not-run \
             --command "<the validate command as run>" \
             --reason "<the sandbox blocks the provider plugin's local socket | provider plugin could not start: <line>>"
   - **f. Not run, and the end.** When no provider source outside the repository is available (no
     qualifying mirror, a download declined, the session unable to ask, or `init` unable to install a
     provider from the source configured), `validate` is recorded as not run with that reason, never
     `fail`: that makes verification incomplete, never Blocked by itself. After check 4, once every
     output is attached, remove the copy and everything it downloaded:
     `python3 -I "${CLAUDE_PLUGIN_ROOT}/core/scripts/tf-scratch.py" clean --tfwork <work>/tf`. A fix round
     builds it again from its own snapshot

4. **TFLint**, when installed and the project configures it (`.tflint.hcl` or `.tflint.json`) or its CI
   runs it, never in place: every ruleset other than the bundled Terraform one is a plugin binary TFLint
   starts, and it takes them from the `plugin_dir` of its configuration first, then `TFLINT_PLUGIN_DIR`,
   then `./.tflint.d/plugins`, then `~/.tflint.d/plugins` (`getPluginDir`,
   github.com/terraform-linters/tflint `plugin/discovery.go`; "Plugins are usually installed under
   `~/.tflint.d/plugins`. Exceptionally, if you already have `./.tflint.d/plugins` in your working
   directory, it will be installed there", docs/user-guide/plugins.md), and from the first configuration
   file it finds: "File passed by the `--config` option", then `TFLINT_CONFIG_FILE`, then
   `./.tflint.hcl` (docs/user-guide/config.md). A repository can commit both a configuration naming a
   plugin and the binary (tested with TFLint 0.60.0: `tflint` in place, and `tflint --chdir=<root>` from
   any directory, started a committed `.tflint.d/plugins/tflint-ruleset-<name>`, and one under a
   committed `plugin_dir = "./tools"`). TFLint also joins a plugin's label into the binary's path, so a
   label holding `../` starts a file outside any plugin directory (r12 probe: `plugin "x/../../outside/f"`
   made TFLint start `.../outside/f`). So TFLint runs only in check 3's copy (step a, no `.tflint.d`;
   when check 3 found the copy unsafe, check 4 is not run too), never in place, under step b's
   environment with `HOME=<work>/tf/home` (no `TFLINT_*` variable and no `~/.tflint.hcl` reach it), the
   binary's resolved path outside the repository (`<tflint>`), and a configuration of the review's own,
   `<work>/tf/tflint.hcl`, passed by its absolute path (a relative `--config` resolves against the
   `--chdir` directory, so it would pick up the copy's own file). The script writes it; the repository's
   `.tflint.hcl` or `.tflint.json` (the root's, else the repository's top) is read as data only; the
   review's file holds:
   - A `config` block with only `plugin_dir`: the absolute resolved path of an existing directory outside
     the repository and `<work>/tf`, written as that path and never as `~`: the user's own
     `$HOME/.tflint.d/plugins` for plugins already installed (`--plugin-dir user`), or
     `<work>/tf/tflint-plugins` (new, empty; `--plugin-dir own`) when the user allows a download below.
     The repository's `config` block is never copied (its
     `plugin_dir`, `varfile`, `call_module_type` and other settings are the repository's choices)
   - Each repository `plugin` block whose label matches `^[a-z0-9][a-z0-9_-]*$`, with only these
     attributes: `enabled` (a literal `true` or `false`), `preset` (a literal string of letters),
     `version` matching `^[0-9]+\.[0-9]+\.[0-9]+$` and `source` matching
     `^github\.com/[A-Za-z0-9_-][A-Za-z0-9_.-]*/tflint-ruleset-[a-z0-9_-]+$` with no `.` or `..` component;
     the bundled `terraform` plugin needs neither `version` nor `source`. Everything else is dropped
     (`deep_check`, `signing_key`, `profile`, `assume_role`, `shared_credentials_file`, `region`, any
     credential or network setting: `deep_check` makes the AWS ruleset call AWS with the credentials it
     is given). A block whose label, `source` or `version` does not match is not copied: its plugin is
     not run, and the block is the finding below
   - Each `rule` block whose label matches `^[a-z0-9_]+$` and whose attributes are literals (strings,
     numbers, booleans, lists of them; no `${` and no function call)

   The report line names each plugin the repository declares and which were copied (the JSON's
   `plugins_declared`, `plugins_copied`, `plugins_dropped`, `attributes_dropped`). A `.tflint.d/` under
   version control, in any ASCII letter case (check-repo's `tflint_tracked`), a `plugin_dir` in the
   repository's configuration (`repository_plugin_dir`), or a plugin block that fails the patterns becomes
   an IAC-SEC-81 finding, Minor, Major when the change adds it: "committed lint plugin: runs for anyone
   who lints the repository in place; the review never runs it". A configuration the script cannot read
   as data (`repository_config_unreadable`, a heredoc say) copies nothing of it. The command runs
   `<tflint> --chdir=<work>/tf/src/<root> --config=<work>/tf/tflint.hcl`:

       python3 -I "${CLAUDE_PLUGIN_ROOT}/core/scripts/tf-scratch.py" tflint --repo <repo> --tfwork <work>/tf --root <root> --plugin-dir <user|own|<path>> [--init] [--proxies] --out <work>/tflint-<n>.txt

   A plugin missing from that directory ("Plugin "<name>" not found in <dir>") needs `tflint --init`,
   which downloads it ("running `tflint --init` automatically downloads and installs the plugin") and so
   runs code the repository chose: ask once, naming each `source` and `version`, and on yes point
   `plugin_dir` at `<work>/tf/tflint-plugins` (`--plugin-dir own`), never at the user's
   `~/.tflint.d/plugins`, add the proxy variables (`--proxies`), and run the same command with `--init`,
   which runs `tflint --init` first (the script refuses `--init` with any other plugin directory). A plugin without a `source` cannot be
   downloaded. On no, or with no plugin directory outside the repository: "not run: rulesets not
   installed" (advisory, as before). Never pass `--fix`

5. **Checkov**, in every review, only through SKILL.md step 3's command
   (`iac-scan.py scan --snapshot <DIR> --stack terraform`), which finds the root modules above itself
   (`checkov-gate.md` beside this file). Never run
   `checkov` directly: on the repository it applies the project's own `.checkov.yaml` and its skips,
   reads `.terraform/` and module sources outside the root, that configuration or the environment can
   switch on external module downloads, and its result would not be this gate's. A Checkov that is missing or outside the supported range is "not
   run" with the install remedy the script prints, never "clean"

6. **Never in the repository, whatever the user answers**: `terraform init`, `plan`, `test`, `providers
   lock`, `get`, `validate` or `tflint`. Each starts or installs what the root's `.terraform/`, the
   working directory's `terraform.d/plugins` or `.tflint.d/plugins` and the inherited CLI configuration
   hold, which a repository controls (check 3). Plan evidence is a plan output the user runs and pastes
   (attached under `<DIR>/input/`, SKILL.md standing rules); give the user the exact command, the AWS
   profile the project's CLAUDE.md names, and the warning that it starts the providers the root holds.
   Never at all in this skill: `apply`, `destroy`, `import`, `taint`, `untaint`, `state` subcommands,
   `force-unlock`, `init -migrate-state`, `workspace new|delete`, mutating `aws` calls

A check of the gate that could not run is recorded the same way, `--status not-run --command "<the
command>" --reason "<the reason quoted above>"` ("terraform <v> is older than required_version <c>",
"provider or module download declined"): `state` then reports verification incomplete with `<name> not run:
<reason>`, never Blocked by itself. A result recorded by mistake stays in `gates.json`: record the right
one after it (`state` reads each name's latest result), never edit, rewrite or delete the file. A missing
optional tool is "not run: not installed", never "clean". When a check runs against a scratch copy, say
so in its report line.

## 3. Check groups without a plan or specification

When neither a plan nor specification files are in scope, this rule holds verbatim
(`references/dispatch.json` copies this section into every reviewer's brief):

    No plan and no specification are in scope. Group 1 (Specification fidelity): review the change
    against what it claims to do (commit messages, PR description, comments and names, read after the
    code) and against the project's documented contracts when they exist (CLAUDE.md, README,
    docs/); report anything added that nothing asks for and anything that silently changes an existing
    output, variable or resource; write "not applicable: no plan or specification" only when nothing
    states an intent. Group 6 (Invariants): the CLAUDE.md architecture invariants when the file exists;
    otherwise the defaults in terraform-practices.md, and write "no project invariants documented". All
    other groups apply unchanged.

With a plan or specification, `review.md` applies unchanged.

## 4. Rollback evidence

The report's `Rollback:` line rests on the code and on plan output, never on the author's word, and
states code rollback and data recovery separately: reverting the configuration and applying it again
restores configuration, not the data a destroy or a replacement removed. A report never says the change
destroys nothing: without a plan, the destroy and replacement analysis is from the code, and the report
says so.

- **Evidence that counts**: a plan the user pasted or approved (`terraform show` lines with `# forces
  replacement`, `-/+` or `+/-`, and the destroy count); the change's `moved`, `removed` (with
  `lifecycle { destroy = false }`) and `import` blocks; `lifecycle { prevent_destroy = true }` and
  `create_before_destroy` on the touched resources; arguments that force replacement on the provider page;
  data protection settings such as `deletion_protection`, `skip_final_snapshot` with
  `final_snapshot_identifier`, `force_destroy` on buckets, versioning, backup and point-in-time recovery
- **not applicable**: the change alters no managed object (tests, documentation, `.tflint.hcl`, an
  example tfvars, a module no root calls yet)
- **supported (<evidence>)**: code: revert the commit and the operator applies the previous configuration;
  data: no existing stateful resource is destroyed or replaced, shown by a plan or by the code (renames
  carry `moved`, no forced-replacement argument changes on a data store), and the touched data stores keep
  `prevent_destroy` or deletion protection. Name the evidence, for example `supported (code: revert and
  apply; data: plan 2 to add, 1 to change, 0 to destroy; aws_dynamodb_table.orders prevent_destroy)`. A
  change that only adds objects is supported: a revert destroys those objects with what was written to
  them after the apply, which is the inverse of the change, not stranded writes; say so in the evidence
  (`data: plan 3 to add, 0 to destroy; a revert destroys the two new queues and their messages`). A
  change that alters the shape of persisted data or a contract the previous configuration reads (a key,
  attribute or field moved, renamed, nested or retyped; an item, message or output format) is never
  additive, even when it also adds objects: it is judged under unsafe below
- **unsafe (<finding>)**: a finding shows a stateful resource destroyed or replaced without a protection
  that stops it (`prevent_destroy` does not survive a deleted block), `force_destroy = true` or
  `skip_final_snapshot = true` on data the change can remove, or a change whose revert strands writes made
  after it (the previous configuration cannot read data in an object that survives the revert, or a revert
  destroys data that the items, the plan or the project's rules require to survive a rollback); name the
  F-number and the data recovery it needs (a final snapshot, a backup, PITR), or "no recovery path" when
  none exists
- **unknown (<what settles it>)**: a forced-replacement argument may change on an existing object and no
  plan is available, or the provider page does not say whether the argument forces replacement: name the
  operator's `terraform plan` command for the root
