#!/usr/bin/env python3
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""
tf-scratch.py — the Terraform skills' repository-code procedure as one script: what git tracks that Terraform or
TFLint would run, a private scratch copy of the reviewed files, the run's own CLI and TFLint configurations, and
Terraform and TFLint started there under an environment built from nothing.

Owns one thing: running no provider, module or plugin a repository supplies while the skills format, initialise,
validate and lint its Terraform. A repository can commit a `.terraform/` (provider binaries `validate` starts), a
`terraform.d/plugins` (an implied mirror `init` installs from, read from the working directory even with
`-chdir`), a `.tflint.d/plugins` or a configuration naming a plugin binary, a symlink out of a copy, and its shell
setup can export `TF_CLI_CONFIG_FILE` with `dev_overrides`, `TF_CLI_ARGS*`, `TF_DATA_DIR`, `TF_PLUGIN_CACHE_DIR` or
`TF_REATTACH_PROVIDERS`. The procedure, with its reasons and sources, is
skills/reviewing-terraform-changes/references/standalone-review.md section 2, checks 2 to 4, and the Terraform
implementing skill's standing rule; this script performs it step for step, so the same line works from Bash and
from PowerShell. The skills read its JSON and decide; every question to the user stays the skill's.

Subcommands (every one prints one JSON object on standard output):
  new --slug S [--subdir NAME ...]
        a new private directory under the system's temporary directory (TMPDIR, else /tmp, on POSIX; the user's
        TEMP on Windows), named <S>-<random>, and the named subdirectories in it. Its path is printed so the skill
        writes it out literally in every later command (the approval gate cannot resolve a shell variable set in
        another call). The review skills use it for their scratch directory too
  check-repo --repo R [--rev B]
        the listings that decide whether Terraform may run in the project: tracked entries under a `.terraform`
        or `terraform.d` directory in any ASCII letter case, every tracked symlink or submodule, every
        `.terraform` that is a symlink or, on Windows, a junction or other reparse point (tracked or not; working
        tree only), and tracked `.tflint.d` entries.
        With --rev the committed tree of B is listed instead of the index. `in_place` is true only when the first
        three listed nothing and nothing failed
  cli-config --tfwork T (--offline | --mirror PATH | --mirror-implied | --direct) [--repo R]
        writes <T>/cli.tfrc: an empty `provider_installation {}` (no installation method at all), a
        `filesystem_mirror` at the resolved absolute path of a mirror outside the repository and <T> holding no
        `"`, `\\`, `$` or `%` (on Windows its backslashes are written as forward slashes, which Terraform reads
        there), the first of the platform's implied mirror directories that qualifies, or `direct {}` (only after
        the user's yes to a download)
  copy --repo R --tfwork T (--working-tree | --rev B) --root ROOT [--root ...]
        builds <T>/src once: every regular file git tracks (working tree: plus the untracked files git does not ignore;
        --rev: each blob of B read from git, never `git archive`), copied one by one without an executable bit (on
        Windows with a deny-execute entry for the user instead), minus `.git`, `.claude`, `.terraform`, `terraform.d`
        and `.tflint.d` directories (compared in lower case), state and real tfvars, each read through the platform
        layer's open_below. A symlink or (on Windows) a junction or other reparse point (a parent directory
        included), a submodule or another non-regular entry is refused; then the copy is searched for links and for
        those three directory names, and each root must resolve inside the copy. `ok` false means the check does not
        run, and a copy that is not safe is removed at once, so no later step can use it. --only FILE (repeatable,
        relative to the repository) copies just those files under the same rules: the implementing skill's throwaway
        root for provider schemas holds only the root's versions.tf
  modules --tfwork T --root ROOT
        whether the root can be initialised without a question: no symlink and no `.tf.json` or `.tftest.json`
        file in the root or the directories directly below it, and no `.tf` or `.tftest.hcl` file there holding the
        word `module`. Any hit or any unreadable entry sets `question` to true
  terraform --tfwork T --root ROOT --repo R [--proxies] [--out FILE] ACTION
        one Terraform command in <T>/src/<ROOT>, never elsewhere: providers (`providers -no-color`), get
        (`get -no-color`), init (`init -backend=false -input=false`, with `-lockfile=readonly` whenever the copy's
        root has a `.terraform.lock.hcl`), validate (`validate -no-color`) or schema (`providers schema -json`).
        The binary is the first `terraform` on PATH outside the repository and the working directory; the
        environment is built from nothing (childenv): PATH to that binary's directory and the system directories,
        HOME the copy's own empty <T>/home, the temporary directory, CHECKPOINT_DISABLE=1,
        TF_CLI_CONFIG_FILE=<T>/cli.tfrc, and with --proxies (after the user's yes to a download) the HTTPS_PROXY,
        HTTP_PROXY and NO_PROXY values the caller's environment sets. --out FILE (new) receives the output instead
        of the JSON (standard output then standard error; for schema the JSON document alone, standard error staying
        in the JSON). Nothing that changes live state runs here:
        plan, test, apply and every other subcommand are refused, because the approval gate cannot see a command
        a script starts and asks before them
  fmt --repo R --tfwork T [--out FILE]
        `fmt -check -recursive -diff` on the repository in place (it only parses), under the same environment
        without a CLI configuration file
  tflint --repo R --tfwork T --root ROOT --plugin-dir (PATH | user | own) [--init] [--proxies] [--out FILE]
        TFLint in the copy's root with <T>/tflint.hcl, a configuration of the run's own passed by its absolute
        path: a `config` block with only `plugin_dir` (an existing directory outside the repository and <T>, the
        user's ~/.tflint.d/plugins for `user`, or <T>/tflint-plugins, new and empty, for `own`), each repository
        `plugin` block whose label, `source` and `version` match strict patterns with only `enabled`, `preset`,
        `version` and `source`, and each `rule` block whose label matches and whose attributes are literals. An
        attribute name that is not an HCL identifier refuses its block and is a finding (`rules_refused`, or
        `plugins_dropped` failing "attribute name"); the written configuration must read back as written. The
        repository's `.tflint.hcl` or `.tflint.json` (in the root, else at the repository's top) is read as data.
        --init (only with `own`, after the user's yes naming each source and version) runs `--init` first.
        `--fix` is never passed
  env-prefix --tfwork T --repo R [--aws-profile P] [--proxies]
        POSIX only: the `env` prefix, quoted for a POSIX shell, under which the implementing skill runs
        `init -backend=false`, `validate`, the targeted plan and `terraform test` in the project when nothing is
        listed, ending in the resolved terraform binary. It runs nothing: the command stays one the approval gate
        reads (and asks before plan and test). With --proxies, a proxy value holding user information
        (`user:password@`) is refused, since the prefix is printed and run as text. Refused on Windows, where no
        single command clears the environment of a child that the gate can analyse
  clean --tfwork T
        removes T and everything in it (downloads included); only a directory that passes the --tfwork checks
        (absolute, private to the user, no link or reparse point) and holds its own private marker file, so a
        repository that commits a `.tf-scratch` file is never removed

Exit status: 0 the step ran (read the JSON: `ok`, and for terraform, fmt and tflint the tool's own `exit`); 2 the
step was refused or failed before the tool ran (`error` says why: record the check as not run with it); 64 usage.
`warnings`, in every step's JSON (an empty list when there is nothing), lists per run of git, Terraform or TFLint
what its process teardown could not end or check (on Windows; POSIX reports none), as "<tool>: not every process of
the run could be ended or checked: <what>": show each to the user; it does not change `ok` or the exit status.
"""

import argparse
import contextlib
import fnmatch
import json
import math
import os
import re
import secrets
import shlex
import shutil
import stat
import sys
import tempfile
import unicodedata

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
PLUGIN_ROOT = os.path.dirname(os.path.dirname(SCRIPTS_DIR))
PLATFORM_DIR = os.path.join(PLUGIN_ROOT, "core", "platform")
EXIT_REFUSED, EXIT_USAGE = 2, 64
MARKER = ".tf-scratch"
GIT_TIMEOUT, TOOL_TIMEOUT, INIT_TIMEOUT = 300, 900, 1800
# The names a copy never holds and the files it leaves out, matched against "/" + the lower-cased path as the
# shell `case` of the documented procedure matched them (`*` crosses "/").
SKIP_PATTERNS = ("*/.git/*", "*/.claude/*", "*/.terraform/*", "*/terraform.d/*", "*/.tflint.d/*", "*.tfstate*",
                 "*.tfvars", "*.tfvars.json")
EXCLUDED_DIRS = (".terraform", "terraform.d", ".tflint.d")
TRACKED_DIR_RE = re.compile(r"(?:^|/)(\.terraform|terraform\.d)/", re.I)
TFLINT_DIR_RE = re.compile(r"(?:^|/)\.tflint\.d/", re.I)
LINK_MODES = ("120000", "160000")
FILE_MODES = ("100644", "100755")
HCL_UNSAFE = frozenset('"\\$%')
MODULE_WORD_RE = re.compile(rb"(?<![A-Za-z0-9_])module(?![A-Za-z0-9_])")
PROXY_VARIABLES = ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY")
AWS_PROFILE_RE = re.compile(r"^[A-Za-z0-9_.+=,@-]{1,128}\Z")
SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
TERRAFORM_ACTIONS = {
    "providers": ["providers", "-no-color"],
    "get": ["get", "-no-color"],
    "init": ["init", "-backend=false", "-input=false"],
    "validate": ["validate", "-no-color"],
    "schema": ["providers", "schema", "-json"],
}
# TFLint configuration rules (standalone-review.md section 2, check 4).
PLUGIN_LABEL_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*\Z")
PLUGIN_VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+\Z")
PLUGIN_SOURCE_RE = re.compile(r"^github\.com/[A-Za-z0-9_-][A-Za-z0-9_.-]*/tflint-ruleset-[a-z0-9_-]+\Z")
PRESET_RE = re.compile(r"^[A-Za-z]+\Z")
RULE_LABEL_RE = re.compile(r"^[a-z0-9_]+\Z")
# An attribute name written into the run's configuration: HCL's identifier, ASCII only (the TOKEN_RE `ident` the
# HCL reader accepts). A `.tflint.json` key is any JSON string, so a key holding a newline, a brace or `=` would
# otherwise add blocks of its own, a `plugin` among them, to the configuration TFLint runs.
ATTRIBUTE_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*\Z", re.ASCII)
PLUGIN_ATTRIBUTES = ("enabled", "preset", "version", "source")


class Refusal(Exception):
    """A step the procedure does not allow, or one that failed before the tool ran; exit 2 with the reason."""


def _platform_loader(platform_dir):
    """core/platform/_loader.py, the plugin's one loader of the core.platform package, read from platform_dir,
    compiled from its source (no bytecode read or written) and registered as ifs_platform_loader, once per process.
    Identical in every module that loads the platform layer. A loader that cannot be read raises ImportError, as does
    every failure of its load() (PlatformLoadError), and the callers fail closed on it."""
    path = os.path.realpath(os.path.join(platform_dir, "_loader.py"))
    loader = sys.modules.get("ifs_platform_loader")
    if loader is not None and getattr(loader, "__file__", None) == path:
        return loader
    try:
        import _frozen_importlib as bootstrap
        import _frozen_importlib_external as external
    except ImportError:
        import importlib._bootstrap as bootstrap
        import importlib._bootstrap_external as external

    class SourceOnly(external.SourceFileLoader):
        def get_code(self, fullname):
            return self.source_to_code(self.get_data(self.path), self.path)

    spec = bootstrap.spec_from_loader("ifs_platform_loader", SourceOnly("ifs_platform_loader", path))
    loader = bootstrap.module_from_spec(spec)
    try:
        spec.loader.exec_module(loader)
    except (OSError, SyntaxError) as exc:
        raise ImportError(f"cannot load {path}: {exc}") from exc
    sys.modules["ifs_platform_loader"] = loader
    return loader


def load_platform():
    """core/platform with the public modules this script uses imported, through core/platform/_loader.py, the loader
    every module of the plugin uses: loaded by its path once per process under the name core.platform, compiled
    from source with no bytecode written (an installed plugin is read-only). Under python3 -I neither this directory
    nor the plugin root is on sys.path, and putting core/ there would shadow the standard library's platform module.
    A failure is an ImportError at import time: the script stops before it does anything."""
    loader = _platform_loader(PLATFORM_DIR)
    for sub in ("childenv", "commands", "process", "safe_open", "secure_fs"):
        loader.load(sub)
    return loader.load()


platform = load_platform()
childenv, commands, process, secure_fs = platform.childenv, platform.commands, platform.process, platform.secure_fs
safe_open = platform.safe_open
WINDOWS = platform.WINDOWS


# ----------------------------------------------------------------------------------------------------------------
# Paths and tools

def real(path):
    return os.path.realpath(os.path.abspath(path))


def inside(path, root):
    return commands.inside(real(path), real(root))


def is_link(path):
    """True when the entry at path is a symbolic link or, on Windows, a reparse point of any kind (a junction, a
    mount point, a symbolic link, another tag), read from the entry itself (lstat). os.path.islink is false for a
    junction and Windows has no O_NOFOLLOW, so without the attribute a junction would be followed out of the
    repository (TM-97 refuses every reparse point). The rule is the platform layer's
    (secure_fs.stat_is_link_or_reparse); unlike secure_fs.is_link_or_reparse, only a missing entry is False here, and
    any other failure raises OSError, which the callers turn into a refusal or a listed error (fail closed)."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return False
    return secure_fs.stat_is_link_or_reparse(st)


def read_below(root, rel):
    """The bytes of root/rel, opened through the platform layer (safe_open.open_below): no component between root
    and the file, the file included, is followed when it is a link or (on Windows) a reparse point, and the file
    must be regular. rel is "/"-separated; a backslash, an empty, "." or ".." component is refused (Refused, an
    OSError)."""
    with safe_open.open_below(root, rel, "rb") as fh:
        return fh.read()


def path_dirs():
    """PATH's absolute entries in order, each unquoted as the platform layer reads PATH (commands.path_entries), so
    a quoted directory, which Windows allows, is searched; a relative or empty entry never is."""
    return commands.path_entries(os.environ.get("PATH", ""))[0]


def resolve_tool(name, repo):
    """The first `name` on PATH that lies, with its target, outside the repository and the working directory, as
    an absolute path (the documented `realpath "$(command -v terraform)"` check, made by commands.resolve)."""
    try:
        tool = commands.resolve(name, path_dirs(), repo=repo, cwd=os.getcwd())
    except OSError as exc:
        raise Refusal(f"{name}: {exc}") from exc
    return commands.Tool(real(tool.path), commands.batch_kind(real(tool.path)))


def temp_dir():
    """The child's temporary directory: the caller's TMPDIR, else /tmp, on POSIX (Terraform and TFLint talk to their
    plugins over Unix sockets there, and a socket path is limited to about 104 bytes on macOS, so it stays short);
    the system's temporary directory on Windows, where plugins use local TCP instead."""
    if WINDOWS:
        return tempfile.gettempdir()
    return os.environ.get("TMPDIR") or "/tmp"  # nosec B108 - the documented ${TMPDIR:-/tmp}, not a file name


def proxies(enabled):
    if not enabled:
        return {}
    return {name: os.environ[name] for name in PROXY_VARIABLES if os.environ.get(name)}


def credential_free(values):
    """values unchanged, or Refusal when one carries user information (`user:password@` before the host). Used
    where the values are written out as text (env-prefix's command); the message names the variable, never its
    value. Any `@` counts: no host, port or NO_PROXY entry holds one, and a userinfo is the only reading of it."""
    for name, value in values.items():
        if "@" in value:
            raise Refusal(f"{name} holds a user name or password (user information before '@'): env-prefix would "
                          "write it into the printed command and every record of it; use a proxy that needs no "
                          "credentials in its URL, or run without --proxies")
    return values


def check_tfwork(tfwork, create=False):
    """The run's private Terraform directory, absolute; created (with its marker) when asked and missing."""
    if not os.path.isabs(tfwork):
        raise Refusal(f"{tfwork} is not an absolute path")
    if os.path.lexists(tfwork):
        if is_link(tfwork) or not os.path.isdir(tfwork):
            raise Refusal(f"{tfwork} is a link or not a directory")
    elif not create:
        raise Refusal(f"{tfwork} does not exist")
    else:
        secure_fs.make_private_dir(tfwork)
        write_new(os.path.join(tfwork, MARKER), b"created by tf-scratch.py\n")
    try:
        secure_fs.verify_private(tfwork, directory=True)
    except OSError as exc:
        raise Refusal(f"{tfwork}: {exc}") from exc
    return tfwork


def write_new(path, data):
    with secure_fs.create_private_file(path) as fh:
        fh.write(data)


def hcl_path(path):
    """A resolved absolute path as an HCL string body; Refusal when it holds a character the string would read
    as an escape, a template or a variable, or a control character (a newline would end the string's line)."""
    unsafe = HCL_UNSAFE - {"\\"} if WINDOWS else HCL_UNSAFE  # Windows separators become "/" below
    if not os.path.isabs(path) or set(path) & unsafe or any(unicodedata.category(c) == "Cc" for c in path):
        raise Refusal(f"{path!r} holds \", \\, $, % or a control character or is not absolute; it cannot be written "
                      "into the configuration")
    return path.replace("\\", "/") if WINDOWS else path


def shown(argv):
    """A command as one line for a report or a gate record."""
    if WINDOWS:
        return " ".join(f'"{a}"' if (not a or set(a) & set(" \t&|<>^")) else a for a in argv)
    return shlex.join(argv)


# ----------------------------------------------------------------------------------------------------------------
# git

# One sentence per run whose teardown left something (process.Outcome.leftover), collected over the step and put
# in its JSON by main, the success and the refusal alike: a git call raises Refusal or returns bytes, so the step's
# result is the only place that reaches the skill. One step runs per process.
WARNINGS = []


def run_child(argv, **kwargs):
    """process.run(argv, **kwargs), with the outcome's leftover, when there is one, added to WARNINGS under the
    tool's name (process.leftover_warning). The outcome is returned as it is: a leftover never changes what the step
    reports as its result."""
    outcome = process.run(argv, **kwargs)
    message = process.leftover_warning(os.path.basename(argv[0]), outcome)
    if message:
        WARNINGS.append(message)
    return outcome


def git_env():
    """The caller's environment without GIT_* variables: git keeps the user's own configuration (its global
    excludes decide what "untracked, not ignored" means), while no variable can point it at another repository."""
    return {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}


def git(repo, *args):
    tool = resolve_tool("git", repo)
    argv = commands.argv(tool, ["-c", "core.fsmonitor=false", "-c", "core.quotePath=false", "-C", repo, *args])
    try:
        out = run_child(argv, cwd=repo, env=git_env(), timeout=GIT_TIMEOUT)
    except OSError as exc:
        raise Refusal(f"git {args[0]}: {exc}") from exc
    if out.status != "exited" or out.returncode != 0:
        raise Refusal(f"git {' '.join(args[:2])} failed ({out.status}, exit {out.returncode}): "
                      f"{out.stderr.decode('utf-8', 'replace').strip()[:500]}")
    return out.stdout


def decode_path(raw):
    return os.fsdecode(raw) if not WINDOWS else raw.decode("utf-8", "surrogateescape")


def nul_split(data):
    return [decode_path(p) for p in data.split(b"\0") if p]


def tracked_terraform_dirs(paths):
    """The `.terraform` and `terraform.d` directories that hold the listed paths, each named once."""
    dirs = set()
    for p in paths:
        parts = p.split("/")
        for i, part in enumerate(parts[:-1]):
            if part.lower() in (".terraform", "terraform.d"):
                dirs.add("/".join(parts[:i + 1]))
                break
    return sorted(dirs)


def ls_tree(repo, rev):
    """(mode, type, object, path) for every entry of rev's tree."""
    entries = []
    for line in git(repo, "ls-tree", "-r", "-z", "--full-tree", rev).split(b"\0"):
        if not line:
            continue
        meta, _tab, raw = line.partition(b"\t")
        mode, kind, obj = meta.decode("ascii", "replace").split(" ", 2)
        entries.append((mode, kind, obj, decode_path(raw)))
    return entries


# ----------------------------------------------------------------------------------------------------------------
# Subcommands

def cmd_new(args):
    if not SLUG_RE.match(args.slug):
        raise Refusal(f"{args.slug!r} is not a slug (letters, digits, dot, dash, underscore)")
    base = real(tempfile.gettempdir() if WINDOWS else temp_dir())
    path = os.path.join(base, f"{args.slug}-{secrets.token_hex(6)}")
    secure_fs.make_private_dir(path)
    write_new(os.path.join(path, MARKER), b"created by tf-scratch.py\n")
    subdirs = {}
    for name in args.subdir or []:
        if not SLUG_RE.match(name):
            raise Refusal(f"{name!r} is not a subdirectory name")
        subdirs[name] = secure_fs.make_private_dir(os.path.join(path, name))
    return {"ok": True, "dir": path, "subdirs": subdirs}


def terraform_symlinks(repo):
    """Every `.terraform` (any letter case) below the repository that is a symlink or (on Windows) a junction or
    another reparse point, `.git` at the top pruned; no link or reparse point is descended into. The walk's errors
    are returned too, since an unreadable directory may hide one."""
    found, errors = [], []
    top_git = os.path.join(repo, ".git")
    for dirpath, dirnames, filenames in os.walk(repo, onerror=lambda e: errors.append(str(e))):
        if dirpath == repo:
            dirnames[:] = [d for d in dirnames if os.path.join(dirpath, d) != top_git]
        linked = set()
        for name in dirnames + filenames:
            full = os.path.join(dirpath, name)
            try:
                if not is_link(full):
                    continue
            except OSError as exc:
                errors.append(str(exc))
                continue
            linked.add(name)
            if name.lower() == ".terraform":
                found.append(os.path.relpath(full, repo).replace(os.sep, "/"))
        dirnames[:] = [d for d in dirnames if d not in linked]
    return sorted(found), errors


def cmd_check_repo(args):
    repo = real(args.repo)
    result = {"repo": repo, "rev": args.rev, "errors": []}
    try:
        if args.rev:
            entries = ls_tree(repo, args.rev)
            names = [e[3] for e in entries]
            tracked = [p for p in names if TRACKED_DIR_RE.search(p)]
            links = [f"{e[0]} {e[1]}: {e[3]}" for e in entries if e[0] in LINK_MODES]
            tflint = [p for p in names if TFLINT_DIR_RE.search(p)]
            symlinked = []
        else:
            tracked = nul_split(git(repo, "ls-files", "-z", "--", ":(icase,glob)**/.terraform/**",
                                    ":(icase,glob)**/terraform.d/**"))
            links = []
            for line in git(repo, "ls-files", "-s", "-z").split(b"\0"):
                meta, _tab, raw = line.partition(b"\t")
                mode = meta.split(b" ", 1)[0].decode("ascii", "replace")
                if line and mode in LINK_MODES:
                    links.append(f"{mode}: {decode_path(raw)}")
            tflint = nul_split(git(repo, "ls-files", "-z", "--", ":(icase,glob)**/.tflint.d/**"))
            symlinked, walk_errors = terraform_symlinks(repo)
            result["errors"].extend(walk_errors)
    except Refusal as exc:
        result["errors"].append(str(exc))
        tracked, links, tflint, symlinked = [], [], [], []
    result.update(tracked=tracked, tracked_directories=tracked_terraform_dirs(tracked), links=links,
                  terraform_symlinks=symlinked, tflint_tracked=tflint)
    result["in_place"] = not (tracked or links or symlinked or result["errors"])
    result["ok"] = not result["errors"]
    return result


def implied_mirrors():
    """The platform's implied local mirror directories (developer.hashicorp.com/terraform/cli/config/config-file,
    "Implied Local Mirror Directories"), in the order the documentation lists them."""
    home = os.path.expanduser("~")
    if WINDOWS:
        appdata = os.environ.get("APPDATA", "")
        return [os.path.join(appdata, "terraform.d", "plugins"),
                os.path.join(appdata, "HashiCorp", "Terraform", "plugins")] if appdata else []
    if sys.platform == "darwin":
        return [os.path.join(home, ".terraform.d", "plugins"),
                os.path.join(home, "Library", "Application Support", "io.terraform", "plugins"),
                "/Library/Application Support/io.terraform/plugins"]
    return ["/usr/local/share/terraform/plugins", "/usr/share/terraform/plugins",
            os.path.join(home, ".local", "share", "terraform", "plugins"),
            os.path.join(home, ".terraform.d", "plugins")]


def qualify_mirror(path, repo, tfwork):
    """The resolved mirror path written into the configuration, or Refusal saying why it does not qualify."""
    if not os.path.isdir(path):
        raise Refusal(f"mirror {path} does not exist or is not a directory")
    resolved = real(path)
    if repo and inside(resolved, repo):
        raise Refusal(f"mirror {path} resolves to {resolved}, inside the repository")
    if inside(resolved, tfwork):
        raise Refusal(f"mirror {path} resolves to {resolved}, inside the run's own directory")
    return resolved, hcl_path(resolved)


def cmd_cli_config(args):
    tfwork = check_tfwork(args.tfwork, create=True)
    result = {"tfwork": tfwork}
    if args.offline:
        body, result["form"] = "provider_installation {}\n", "offline"
    elif args.direct:
        body, result["form"] = "provider_installation {\n  direct {}\n}\n", "direct"
    else:
        candidates = implied_mirrors() if args.mirror_implied else [args.mirror]
        reasons, chosen = [], None
        for candidate in candidates:
            try:
                chosen = qualify_mirror(candidate, args.repo and real(args.repo), tfwork)
                break
            except Refusal as exc:
                reasons.append(str(exc))
        if chosen is None:
            raise Refusal("no mirror qualifies: " + "; ".join(reasons or ["no implied mirror on this platform"]))
        resolved, text = chosen
        body = f'provider_installation {{\n  filesystem_mirror {{\n    path = "{text}"\n  }}\n}}\n'
        result.update(form="mirror", mirror=resolved,
                      implied=any(os.path.isdir(m) and real(m) == resolved for m in implied_mirrors()))
    path = os.path.join(tfwork, "cli.tfrc")
    secure_fs.write_private_atomic(path, body.encode("utf-8"))
    result.update(ok=True, path=path)
    return result


def skipped(path):
    low = "/" + path.lower()
    return any(fnmatch.fnmatchcase(low, pattern) for pattern in SKIP_PATTERNS)


def link_on_the_way(repo, rel):
    """The first component of rel (a parent directory included) that is a symlink or (on Windows) a junction or
    another reparse point in the working tree, or None: reading through a linked parent would copy a file from
    outside the repository. The read itself goes through read_below, which refuses the same again on the open."""
    current = repo
    for part in rel.split("/"):
        current = os.path.join(current, part)
        if is_link(current):
            return os.path.relpath(current, repo).replace(os.sep, "/")
    return None


def place(src, rel, data):
    """data written as <src>/<rel>, a new private file that cannot be started as a program (no executable bit on
    POSIX; on Windows, where mode bits do not restrict execution, a deny-execute entry for the user in its
    descriptor), its directories made private. The directories keep execute (traverse), and what Terraform itself
    writes below them, the providers `init` installs, can run."""
    target = os.path.join(src, *rel.split("/"))
    if not commands.inside(os.path.abspath(target), src):
        raise Refusal(f"{rel} leaves the copy")
    secure_fs.make_private_dir(os.path.dirname(target))
    with secure_fs.create_private_file(target, deny_execute=True) as fh:
        fh.write(data)


def cmd_copy(args):
    repo, tfwork = real(args.repo), check_tfwork(args.tfwork, create=True)
    src, home = os.path.join(tfwork, "src"), os.path.join(tfwork, "home")
    if os.path.lexists(src):
        raise Refusal(f"{src} exists: the copy is built once; run clean and build it again from the snapshot")
    secure_fs.make_private_dir(src)
    if not os.path.lexists(home):
        secure_fs.make_private_dir(home)
    try:
        result = build_copy(repo, src, args)
    except BaseException:
        shutil.rmtree(src, ignore_errors=True)  # a part-built copy is never left for a later command to use
        raise
    result.update(tfwork=tfwork, home=home)
    if result["refused"] or result["unsafe"] or result["errors"]:
        # Not safe: nothing may run in it, so it is removed now rather than left for a command that ignores `ok`.
        shutil.rmtree(src, ignore_errors=True)
        result["removed"] = True
    return result


def build_copy(repo, src, args):
    """The copy's files, then the checks on what was built (cmd_copy's JSON, without tfwork and home)."""
    refused, copied = [], 0
    only = {p.replace(os.sep, "/").removeprefix("./") for p in args.only} if args.only else None
    if args.rev:
        for mode, kind, obj, rel in ls_tree(repo, args.rev):
            if skipped(rel) or (only is not None and rel not in only):
                continue
            if mode in FILE_MODES:
                place(src, rel, git(repo, "cat-file", "blob", obj))
                copied += 1
            else:
                refused.append(f"{mode} {kind}: {rel}")
    else:
        for rel in nul_split(git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard")):
            if skipped(rel) or (only is not None and rel not in only):
                continue
            linked = link_on_the_way(repo, rel)
            full = os.path.join(repo, *rel.split("/"))
            if linked:
                refused.append(f"symlink: {linked}")
            elif not os.path.lexists(full):
                continue  # deleted in the working tree: not part of the candidate
            elif not stat.S_ISREG(os.lstat(full).st_mode):
                refused.append(f"not a regular file: {rel}")
            else:
                try:
                    place(src, rel, read_below(repo, rel))
                    copied += 1
                except OSError as exc:
                    refused.append(f"cannot be copied: {rel}: {exc}")
    unsafe, errors = [], []
    for dirpath, dirnames, filenames in os.walk(src, onerror=lambda e: errors.append(str(e))):
        for name in dirnames + filenames:
            full = os.path.join(dirpath, name)
            if is_link(full) or name.lower() in EXCLUDED_DIRS:
                unsafe.append(os.path.relpath(full, src).replace(os.sep, "/"))
    roots = {}
    for root in args.root:
        target = os.path.join(src, root)
        if not os.path.isdir(target):
            roots[root] = {"ok": False, "reason": f"{root} is not a directory of the copy"}
        elif not commands.inside(real(target), real(src)):
            roots[root] = {"ok": False, "reason": f"{root} resolves outside the scratch copy"}
        else:
            roots[root] = {"ok": True, "path": real(target)}
    problems = sorted(set(refused)) + unsafe + errors
    result = {"src": src, "copied": copied, "refused": sorted(set(refused)),
              "unsafe": unsafe, "errors": errors, "roots": roots,
              "ok": not problems and all(r["ok"] for r in roots.values())}
    if problems:
        result["reason"] = f"the scratch copy cannot be built safely: {problems[0]}"
    elif not result["ok"]:
        result["reason"] = next(r["reason"] for r in roots.values() if not r["ok"])
    return result


def copy_root(tfwork, root):
    src = os.path.join(tfwork, "src")
    target = os.path.join(src, root)
    if not os.path.isdir(target) or not commands.inside(real(target), real(src)):
        raise Refusal(f"{root} is not a directory inside the copy {src}")
    return real(target)


def cmd_modules(args):
    tfwork = check_tfwork(args.tfwork)
    root = copy_root(tfwork, args.root)
    hits, modules, errors = [], [], []
    if is_link(root):
        hits.append(".")
    for dirpath, dirnames, filenames in os.walk(root, onerror=lambda e: errors.append(str(e))):
        depth = 0 if dirpath == root else os.path.relpath(dirpath, root).count(os.sep) + 1
        names = dirnames + filenames
        if depth >= 1:
            dirnames[:] = []  # entries of the root and of the directories directly below it (find -maxdepth 2)
        for name in names:
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            low = name.lower()
            if is_link(full) or low.endswith((".tf.json", ".tftest.json")):
                hits.append(rel)
            elif name in filenames and low.endswith((".tf", ".tftest.hcl")) and os.path.isfile(full):
                try:
                    if MODULE_WORD_RE.search(read_below(root, rel)):
                        modules.append(rel)
                except OSError as exc:
                    errors.append(f"{rel}: {exc}")
    return {"ok": True, "root": root, "links_or_json": sorted(hits), "module_files": sorted(modules),
            "errors": errors, "question": bool(hits or modules or errors)}


def run_tool(tool, args, cwd, env, out_path, timeout, stdout_only=False):
    """Terraform or TFLint through process.run. The file-size limit is off (file_size_limit=False): `init` and
    `tflint --init` write provider and plugin binaries far larger than the output limit, which on POSIX would
    otherwise also cap every file the tool writes; the outputs stay bounded by the limit's checks."""
    argv = commands.argv(tool, args)
    try:
        outcome = run_child(argv, cwd=cwd, env=env, timeout=timeout, file_size_limit=False)
    except OSError as exc:
        raise Refusal(f"{os.path.basename(tool.path)} did not start: {exc}") from exc
    stdout, stderr = outcome.stdout.decode("utf-8", "replace"), outcome.stderr.decode("utf-8", "replace")
    result = {"command": shown(argv), "status": outcome.status, "exit": outcome.returncode}
    if out_path and stdout_only:
        write_new(out_path, outcome.stdout)
        result.update(out=out_path, stderr=stderr)
    elif out_path:
        write_new(out_path, outcome.stdout + outcome.stderr)
        result["out"] = out_path
    else:
        result.update(stdout=stdout, stderr=stderr)
    result["ok"] = outcome.status == "exited" and outcome.returncode == 0
    return result


def check_out(path, tfwork):
    if path is None:
        return None
    if not os.path.isabs(path) or os.path.lexists(path):
        raise Refusal(f"--out {path} must be an absolute path that does not exist yet")
    return path


def terraform_env(terraform, tfwork, cli_config=True, use_proxies=False):
    extra = {"TF_CLI_CONFIG_FILE": os.path.join(tfwork, "cli.tfrc")} if cli_config else {}
    extra.update(proxies(use_proxies))
    temp = temp_dir() if not WINDOWS else secure_fs.make_private_dir(os.path.join(tfwork, "tmp"))
    return childenv.build("terraform", [os.path.dirname(terraform.path)], temp, home=os.path.join(tfwork, "home"),
                          extra=extra)


def cmd_terraform(args):
    tfwork = check_tfwork(args.tfwork)
    if not os.path.isfile(os.path.join(tfwork, "cli.tfrc")):
        raise Refusal(f"{tfwork}/cli.tfrc is missing: write the run's CLI configuration first (cli-config)")
    root = copy_root(tfwork, args.root)
    terraform = resolve_tool("terraform", real(args.repo))
    action = list(TERRAFORM_ACTIONS[args.action])
    if args.action == "init" and os.path.isfile(os.path.join(root, ".terraform.lock.hcl")):
        action.append("-lockfile=readonly")
    result = run_tool(terraform, [f"-chdir={root}", *action], tfwork,
                      terraform_env(terraform, tfwork, use_proxies=args.proxies), check_out(args.out, tfwork),
                      INIT_TIMEOUT if args.action in ("init", "get") else TOOL_TIMEOUT,
                      stdout_only=args.action == "schema")
    result.update(action=args.action, terraform=terraform.path, root=root)
    return result


def cmd_fmt(args):
    repo, tfwork = real(args.repo), check_tfwork(args.tfwork, create=True)
    home = os.path.join(tfwork, "home")
    if not os.path.lexists(home):
        secure_fs.make_private_dir(home)
    terraform = resolve_tool("terraform", repo)
    result = run_tool(terraform, [f"-chdir={repo}", "fmt", "-check", "-recursive", "-diff"], tfwork,
                      terraform_env(terraform, tfwork, cli_config=False), check_out(args.out, tfwork), TOOL_TIMEOUT)
    result.update(terraform=terraform.path)
    return result


def cmd_env_prefix(args):
    if WINDOWS:
        raise platform.Unsupported(
            "no single command clears a child's environment on Windows in a form the approval gate can analyse: "
            "validate in the scratch copy; the targeted plan and terraform test are the operator's step")
    tfwork, repo = check_tfwork(args.tfwork), real(args.repo)
    if not os.path.isfile(os.path.join(tfwork, "cli.tfrc")):
        raise Refusal(f"{tfwork}/cli.tfrc is missing: write the run's CLI configuration first (cli-config)")
    terraform = resolve_tool("terraform", repo)
    extra = {"TF_CLI_CONFIG_FILE": os.path.join(tfwork, "cli.tfrc")}
    if args.aws_profile:
        if not AWS_PROFILE_RE.match(args.aws_profile):
            raise Refusal(f"{args.aws_profile!r} is not an AWS profile name")
        extra["AWS_PROFILE"] = args.aws_profile
    # The prefix is printed and then run as text, so a proxy credential would land in the JSON, the command and
    # every record of it; the tool-running steps pass proxies through the child's environment instead.
    extra.update(credential_free(proxies(args.proxies)))
    # The implementing skill's in-place commands keep the user's HOME (the documented HOME="$HOME").
    env = childenv.build("terraform", [os.path.dirname(terraform.path)], temp_dir(),
                         home=os.path.expanduser("~"), extra=extra)
    order = ["PATH", "HOME", "TMPDIR", "CHECKPOINT_DISABLE", "TF_CLI_CONFIG_FILE", "AWS_PROFILE", *PROXY_VARIABLES]
    words = ["env", "-i"] + [f"{k}={env[k]}" for k in order if k in env] + [terraform.path]
    return {"ok": True, "prefix": shlex.join(words), "terraform": terraform.path}


def cmd_clean(args):
    """The marker alone does not authorise the removal: any repository can commit a `.tf-scratch` file. The
    directory must pass check_tfwork (absolute, an existing directory, no link or reparse point, private to the
    user through the platform layer, which on Windows also refuses a reparse point anywhere on the path) and the
    marker must be a private regular file of its own, as `new` and check_tfwork create them."""
    tfwork, marker = args.tfwork, os.path.join(args.tfwork, MARKER)
    try:
        check_tfwork(tfwork)
        if is_link(marker) or not os.path.isfile(marker):
            raise Refusal("no marker file")
        secure_fs.verify_private(marker)
    except (Refusal, OSError) as exc:
        raise Refusal(f"{tfwork} was not created by this script; nothing removed ({exc})") from exc
    shutil.rmtree(tfwork)
    return {"ok": True, "removed": tfwork}


# ----------------------------------------------------------------------------------------------------------------
# TFLint configuration, read as data

class HclError(ValueError):
    """The repository's TFLint configuration is not in the subset read here; nothing of it is copied."""


TOKEN_RE = re.compile(r"""
    (?P<ws>[ \t\r]+) | (?P<nl>\n) | (?P<comment>\#[^\n]*|//[^\n]*|/\*.*?\*/)
  | (?P<string>"(?:[^"\\\n]|\\.)*") | (?P<number>-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)
  | (?P<ident>[A-Za-z_][A-Za-z0-9_-]*) | (?P<punct>[{}\[\]=,])
  | (?P<other>.)""", re.X | re.S)
STRING_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}


def tokens(text):
    """The configuration's tokens. A heredoc (`<<`) or an unterminated string is refused as a whole: its body
    would otherwise be read as attributes and blocks the file does not hold."""
    out = []
    for m in TOKEN_RE.finditer(text):
        kind = m.lastgroup
        if kind == "other" and (m.group() == '"' or (m.group() == "<" and out and out[-1] == ("other", "<"))):
            raise HclError("a heredoc or an unterminated string")
        if kind in ("ws", "comment"):
            if kind == "comment" and "\n" in m.group():
                out.append(("nl", "\n"))
            continue
        out.append((kind, m.group()))
    return out


def unquote(token):
    """An HCL string token's value, or None when it is a template (`${`, `%{`) or holds an escape not read here."""
    body, out, i = token[1:-1], [], 0
    if "${" in body or "%{" in body:
        return None
    while i < len(body):
        ch = body[i]
        if ch == "\\":
            nxt = body[i + 1:i + 2]
            if nxt not in STRING_ESCAPES:
                return None
            out.append(STRING_ESCAPES[nxt])
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def literal(toks):
    """(True, value) when the value tokens are a literal (string, number, boolean, or a list of those), else
    (False, None)."""
    toks = [t for t in toks if t[0] != "nl"]
    if len(toks) == 1:
        kind, text = toks[0]
        if kind == "string":
            value = unquote(text)
            return (value is not None, value)
        if kind == "number":
            value = float(text) if any(c in text for c in ".eE") else int(text)
            return (json_scalar(value), value if json_scalar(value) else None)  # 1e999 reads as inf
        if kind == "ident" and text in ("true", "false"):
            return True, text == "true"
        return False, None
    if len(toks) >= 2 and toks[0] == ("punct", "[") and toks[-1] == ("punct", "]"):
        items, expect_value = [], True
        for tok in toks[1:-1]:
            if tok == ("punct", ","):
                if expect_value:
                    return False, None
                expect_value = True
                continue
            if not expect_value:
                return False, None
            ok, value = literal([tok])
            if not ok:
                return False, None
            items.append(value)
            expect_value = False
        return True, items
    return False, None


def parse_body(toks, i, depth):
    """(attributes {name: (literal?, value)}, nested block count, index after the closing brace)."""
    attrs, nested = {}, 0
    while True:
        if i >= len(toks):
            if depth:
                raise HclError("a block is not closed")
            return attrs, nested, i
        kind, text = toks[i]
        if kind == "nl":
            i += 1
            continue
        if (kind, text) == ("punct", "}"):
            if not depth:
                raise HclError("a closing brace without a block")
            return attrs, nested, i + 1
        if kind != "ident":
            raise HclError(f"unexpected {text!r}")
        j = i + 1
        if j < len(toks) and toks[j] == ("punct", "="):
            k, level, value = j + 1, 0, []
            while k < len(toks):
                tok = toks[k]
                if tok[1] in ("[", "{", "(") and tok[0] in ("punct", "other"):
                    level += 1
                elif tok[1] in ("]", "}", ")") and tok[0] in ("punct", "other"):
                    if level == 0:
                        break
                    level -= 1
                elif tok[0] == "nl" and level == 0:
                    break
                value.append(tok)
                k += 1
            if level:
                raise HclError(f"the value of {text} is not closed")
            attrs[text] = literal(value)
            i = k
            continue
        while j < len(toks) and toks[j][0] == "string":
            j += 1
        if j < len(toks) and toks[j] == ("punct", "{"):
            _a, _n, i = parse_body(toks, j + 1, depth + 1)
            nested += 1
            continue
        raise HclError(f"{text} is neither an attribute nor a block")


def parse_hcl(text):
    """The top-level blocks of a TFLint configuration: a list of (type, [labels] or None when a label is not a
    plain string, attributes, nested block count)."""
    toks, i, blocks = tokens(text), 0, []
    while i < len(toks):
        kind, text = toks[i]
        if kind == "nl":
            i += 1
            continue
        if kind != "ident":
            raise HclError(f"unexpected {text!r} at the top level")
        j, labels = i + 1, []
        while j < len(toks) and toks[j][0] == "string":
            labels.append(unquote(toks[j][1]))
            j += 1
        if j >= len(toks) or toks[j] != ("punct", "{"):
            raise HclError(f"{text} at the top level is not a block")
        attrs, nested, i = parse_body(toks, j + 1, 1)
        blocks.append((text, None if None in labels else labels, attrs, nested))
    return blocks


def json_blocks(data):
    """The same list from a `.tflint.json` file (HCL's JSON syntax, the object form)."""
    if not isinstance(data, dict):
        raise HclError("the JSON configuration is not an object")
    blocks = []
    for kind, value in data.items():
        if kind == "config":
            blocks.append(("config", [], {k: (False, None) for k in value} if isinstance(value, dict) else {}, 0))
            continue
        if kind not in ("plugin", "rule") or not isinstance(value, dict):
            blocks.append((kind, None, {}, 1))
            continue
        for label, body in value.items():
            if not isinstance(body, dict):
                blocks.append((kind, None, {}, 1))
                continue
            attrs, nested = {}, 0
            for name, item in body.items():
                # The name is kept as it is; tflint_config refuses a block with a name that is not an identifier.
                if isinstance(item, dict):
                    nested += 1
                elif isinstance(item, str):
                    templ = "${" in item or "%{" in item
                    attrs[name] = (not templ, None if templ else item)
                elif json_scalar(item) or (isinstance(item, list) and all(
                        json_scalar(x) and not (isinstance(x, str) and ("${" in x or "%{" in x)) for x in item)):
                    attrs[name] = (True, item)
                else:
                    attrs[name] = (False, None)
            blocks.append((kind, [label], attrs, nested))
    return blocks


def json_scalar(value):
    """A string, a boolean or a finite number: Python's json reads NaN and Infinity, which HCL has no literal for
    (repr would write the identifiers `nan` and `inf`, references rather than values)."""
    if isinstance(value, float):
        return math.isfinite(value)
    return isinstance(value, (str, bool, int))


def hcl_value(value):
    """A literal as HCL text. A number must be finite; a string is written with `\\`, `"`, `\\n`, `\\r` and `\\t`
    escaped, every other control, format or line-separator character as `\\uNNNN` (`\\UNNNNNNNN` above the
    BMP), and `${` and `%{` doubled, so a value can neither end its string nor its line."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            raise Refusal("a number that is not finite cannot be written into the configuration")
        return repr(value)
    if isinstance(value, list):
        return "[" + ", ".join(hcl_value(v) for v in value) + "]"
    out = []
    for ch in value:
        if ch in HCL_STRING_ESCAPES:
            out.append(HCL_STRING_ESCAPES[ch])
        elif unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Zl", "Zp"):
            out.append(f"\\u{ord(ch):04x}" if ord(ch) <= 0xFFFF else f"\\U{ord(ch):08x}")
        else:
            out.append(ch)
    escaped = "".join(out).replace("${", "$${").replace("%{", "%%{")
    return f'"{escaped}"'


HCL_STRING_ESCAPES = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\r": "\\r", "\t": "\\t"}


def bad_names(attrs):
    """The attribute names of a block that are not HCL identifiers (ATTRIBUTE_NAME_RE)."""
    return [n for n in attrs if not (isinstance(n, str) and ATTRIBUTE_NAME_RE.match(n))]


def tflint_config(blocks, plugin_dir):
    """(the review's tflint.hcl text, the report: declared, copied and dropped plugins, rules, findings)."""
    report = {"plugins_declared": [], "plugins_copied": [], "plugins_dropped": [], "attributes_dropped": [],
              "rules_copied": [], "rules_dropped": [], "rules_refused": [], "repository_plugin_dir": False}
    lines = ["config {", f'  plugin_dir = "{plugin_dir}"', "}"]
    written = [("config", [], ["plugin_dir"])]  # what lines holds, block by block, for reads_back
    for kind, labels, attrs, nested in blocks:
        if kind == "config":
            report["repository_plugin_dir"] = report["repository_plugin_dir"] or "plugin_dir" in attrs
            continue
        label = labels[0] if labels and len(labels) == 1 else None
        if kind == "plugin":
            report["plugins_declared"].append(label if label is not None else "<unreadable label>")
            source, version = attrs.get("source", (True, None)), attrs.get("version", (True, None))
            reasons = []
            if label is None or not PLUGIN_LABEL_RE.match(label):
                reasons.append("label")
            if bad_names(attrs):
                reasons.append("attribute name")
            if "source" in attrs and not (source[0] and isinstance(source[1], str) and
                                          PLUGIN_SOURCE_RE.match(source[1]) and
                                          not any(c in (".", "..") for c in source[1].split("/"))):
                reasons.append("source")
            if "version" in attrs and not (version[0] and isinstance(version[1], str) and
                                           PLUGIN_VERSION_RE.match(version[1])):
                reasons.append("version")
            if reasons:
                report["plugins_dropped"].append({"plugin": label, "fails": reasons})
                continue
            body, names = [], []
            for name in PLUGIN_ATTRIBUTES:
                if name not in attrs:
                    continue
                ok, value = attrs[name]
                if name == "enabled" and not (ok and isinstance(value, bool)):
                    ok = False
                if name == "preset" and not (ok and isinstance(value, str) and PRESET_RE.match(value)):
                    ok = False
                if ok:
                    body.append(f"  {name} = {hcl_value(value)}")
                    names.append(name)
                else:
                    report["attributes_dropped"].append(f"plugin {label}: {name}")
            report["attributes_dropped"].extend(f"plugin {label}: {n}" for n in attrs if n not in PLUGIN_ATTRIBUTES)
            if nested:
                report["attributes_dropped"].append(f"plugin {label}: {nested} nested block(s)")
            lines += [f'plugin "{label}" {{', *body, "}"]
            written.append(("plugin", [label], names))
            report["plugins_copied"].append(label)
        elif kind == "rule":
            if label is not None and bad_names(attrs):
                # Not an identifier: written out, the name would be configuration of its own (a block, a plugin),
                # so it is a finding like a plugin that fails the patterns, never a quietly dropped rule.
                report["rules_dropped"].append(label)
                report["rules_refused"].append({"rule": label, "fails": ["attribute name"]})
                continue
            if label is None or not RULE_LABEL_RE.match(label) or nested or not all(ok for ok, _v in attrs.values()):
                report["rules_dropped"].append(label if label is not None else "<unreadable label>")
                continue
            lines += [f'rule "{label}" {{', *(f"  {n} = {hcl_value(v)}" for n, (_ok, v) in attrs.items()), "}"]
            written.append(("rule", [label], list(attrs)))
            report["rules_copied"].append(label)
        else:
            report["rules_dropped"].append(f"{kind} block")
    report["findings"] = bool(report["plugins_dropped"] or report["rules_refused"] or report["repository_plugin_dir"])
    text = "\n".join(lines) + "\n"
    reads_back(text, written)
    return text, report


def reads_back(text, written):
    """Refusal unless the configuration, read again, holds exactly the blocks, labels and attribute names written,
    in order and with no nested block: a second guard that nothing taken from the repository's data (a name, a
    label, a value) became a block or an attribute of its own."""
    try:
        blocks = parse_hcl(text)
    except HclError as exc:
        raise Refusal(f"the written TFLint configuration does not read back: {exc}") from exc
    if any(nested for *_rest, nested in blocks) or [(k, labels, list(a)) for k, labels, a, _n in blocks] != written:
        raise Refusal("the written TFLint configuration does not read back as the blocks it was written from")


def repository_tflint_config(tfwork, root):
    """The repository's own TFLint configuration as found in the copy (the root first, then the top), or None."""
    src = os.path.join(tfwork, "src")
    for base in (os.path.join(src, root), src):
        for name in (".tflint.hcl", ".tflint.json"):
            path = os.path.join(base, name)
            if os.path.isfile(path) and not is_link(path):
                return path
    return None


def cmd_tflint(args):
    repo, tfwork = real(args.repo), check_tfwork(args.tfwork)
    root = copy_root(tfwork, args.root)
    if args.plugin_dir == "own":
        plugin_dir = os.path.join(tfwork, "tflint-plugins")
        if not os.path.lexists(plugin_dir):
            secure_fs.make_private_dir(plugin_dir)
        plugin_text = hcl_path(real(plugin_dir))
    else:
        if args.init:
            raise Refusal("--init downloads plugins only into the run's own directory: use --plugin-dir own")
        wanted = os.path.join(os.path.expanduser("~"), ".tflint.d", "plugins") if args.plugin_dir == "user" \
            else args.plugin_dir
        if not os.path.isabs(wanted) or not os.path.isdir(wanted):
            raise Refusal(f"plugin directory {wanted} does not exist or is not absolute")
        resolved = real(wanted)
        if inside(resolved, repo) or inside(resolved, tfwork):
            raise Refusal(f"plugin directory {wanted} resolves to {resolved}, inside the repository or the run's "
                          "own directory")
        plugin_text = hcl_path(resolved)
    source = repository_tflint_config(tfwork, args.root)
    blocks, unreadable = [], None
    if source:
        try:
            src = os.path.join(tfwork, "src")
            text = read_below(src, os.path.relpath(source, src).replace(os.sep, "/")).decode("utf-8")
            blocks = json_blocks(json.loads(text)) if source.endswith(".json") else parse_hcl(text)
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            unreadable = f"{os.path.relpath(source, os.path.join(tfwork, 'src'))}: {exc}"
            blocks = []
    text, report = tflint_config(blocks, plugin_text)
    config_path = os.path.join(tfwork, "tflint.hcl")
    secure_fs.write_private_atomic(config_path, text.encode("utf-8"))
    tflint = resolve_tool("tflint", repo)
    try:
        terraform_dir = os.path.dirname(resolve_tool("terraform", repo).path)
    except Refusal:
        terraform_dir = os.path.dirname(tflint.path)
    temp = temp_dir() if not WINDOWS else secure_fs.make_private_dir(os.path.join(tfwork, "tmp"))
    env = childenv.build("tflint", [terraform_dir], temp, home=os.path.join(tfwork, "home"),
                         extra=proxies(args.proxies))
    base = [f"--chdir={root}", f"--config={config_path}"]
    out = check_out(args.out, tfwork)
    result = {"config": config_path, "repository_config": source, "repository_config_unreadable": unreadable,
              **report}
    if args.init:
        result["init"] = run_tool(tflint, base + ["--init"], tfwork, env, None, INIT_TIMEOUT)
        if not result["init"]["ok"]:
            result.update(ok=False, exit=result["init"]["exit"], command=result["init"]["command"])
            return result
    result.update(run_tool(tflint, base, tfwork, env, out, TOOL_TIMEOUT))
    result["tflint"] = tflint.path
    return result


# ----------------------------------------------------------------------------------------------------------------

class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"{self.prog}: error: {message}", file=sys.stderr)
        sys.exit(EXIT_USAGE)


def build_parser():
    parser = Parser(prog="tf-scratch.py", description=__doc__.split("\n\n")[1],
                    formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True, parser_class=Parser)
    p = sub.add_parser("new")
    p.add_argument("--slug", required=True)
    p.add_argument("--subdir", action="append")
    p = sub.add_parser("check-repo")
    p.add_argument("--repo", required=True)
    p.add_argument("--rev")
    p = sub.add_parser("cli-config")
    p.add_argument("--tfwork", required=True)
    p.add_argument("--repo")
    form = p.add_mutually_exclusive_group(required=True)
    form.add_argument("--offline", action="store_true")
    form.add_argument("--direct", action="store_true")
    form.add_argument("--mirror")
    form.add_argument("--mirror-implied", action="store_true")
    p = sub.add_parser("copy")
    p.add_argument("--repo", required=True)
    p.add_argument("--tfwork", required=True)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--working-tree", action="store_true")
    mode.add_argument("--rev")
    p.add_argument("--root", action="append", required=True)
    p.add_argument("--only", action="append")
    p = sub.add_parser("modules")
    p.add_argument("--tfwork", required=True)
    p.add_argument("--root", required=True)
    p = sub.add_parser("terraform")
    p.add_argument("--tfwork", required=True)
    p.add_argument("--root", required=True)
    p.add_argument("--repo", required=True)
    p.add_argument("--proxies", action="store_true")
    p.add_argument("--out")
    p.add_argument("action", choices=sorted(TERRAFORM_ACTIONS))
    p = sub.add_parser("fmt")
    p.add_argument("--repo", required=True)
    p.add_argument("--tfwork", required=True)
    p.add_argument("--out")
    p = sub.add_parser("tflint")
    p.add_argument("--repo", required=True)
    p.add_argument("--tfwork", required=True)
    p.add_argument("--root", required=True)
    p.add_argument("--plugin-dir", required=True)
    p.add_argument("--init", action="store_true")
    p.add_argument("--proxies", action="store_true")
    p.add_argument("--out")
    p = sub.add_parser("env-prefix")
    p.add_argument("--tfwork", required=True)
    p.add_argument("--repo", required=True)
    p.add_argument("--aws-profile")
    p.add_argument("--proxies", action="store_true")
    p = sub.add_parser("clean")
    p.add_argument("--tfwork", required=True)
    return parser


HANDLERS = {"new": cmd_new, "check-repo": cmd_check_repo, "cli-config": cmd_cli_config, "copy": cmd_copy,
            "modules": cmd_modules, "terraform": cmd_terraform, "fmt": cmd_fmt, "tflint": cmd_tflint,
            "env-prefix": cmd_env_prefix, "clean": cmd_clean}


def main(argv=None):
    args = build_parser().parse_args(argv)
    for name in ("repo", "tfwork"):
        value = getattr(args, name, None)
        if value is not None and not os.path.isabs(value):
            setattr(args, name, os.path.abspath(value))
    del WARNINGS[:]
    if getattr(args, "repo", None) is not None and not os.path.isdir(args.repo):
        print(json.dumps(with_warnings({"ok": False, "error": f"{args.repo} is not a directory"})))
        return EXIT_REFUSED
    try:
        result = HANDLERS[args.command](args)
    except (Refusal, OSError) as exc:
        print(json.dumps(with_warnings({"ok": False, "command": args.command, "error": str(exc)}), ensure_ascii=True))
        return EXIT_REFUSED
    print(json.dumps(with_warnings(result), ensure_ascii=True, indent=1))
    return 0


def with_warnings(result):
    """The step's JSON with the WARNINGS of its runs under `warnings`, an empty list when there is none: every
    report the plugin writes that can carry a leftover has the key, so a reader never has to test for it."""
    return dict(result, warnings=list(WARNINGS))


if __name__ == "__main__":
    with contextlib.suppress(BrokenPipeError):
        sys.exit(main())
