#!/usr/bin/env python3
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""core/deps/depslib.py — shared code for doctor.py, install.py and their tests.

Owns: loading and validating dependencies.json; platform and package-manager detection; version
detection and comparison; requirement evaluation per stack; recipe selection; variable expansion;
the setup data directory. Everything that touches the machine goes through one System object, so the
tests inject a fake command runner, a fake PATH and a fake downloader and nothing is ever installed or
fetched.

Native Windows is a platform like the others: its recipes live under `recipes.windows`, its chain falls
through to `any`, and every recipe offered there carries the facts an install has on Windows (whether it
can need a restart, when a PATH change takes effect, how it fails without a console). A dependency setup
does not install on Windows carries a `windows_note` instead. On Windows the System runs commands through
the plugin's platform layer (core/platform: a trusted absolute executable, batch-wrapper argument checks,
a child that ends with its whole process tree); POSIX hosts keep subprocess.run.

Python 3.9 compatible, standard library only.
"""
from __future__ import annotations

import hashlib
import json
import ntpath
import os
import platform as _platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

HERE = Path(__file__).resolve().parent
MANIFEST_PATH = HERE / "dependencies.json"
KEYS_DIR = HERE / "keys"
PROBES_DIR = HERE / "probes"
# Placeholders a detect command may carry, expanded by detect_argv (never by the shell).
DETECT_VARIABLES = {"deps_dir": str(HERE)}

USER_AGENT = "implement-from-spec-setup (python-urllib)"
EX_UNAVAILABLE = 69          # a required dependency is missing, too old or unsupported (the core scripts' convention)
STACKS = ("terraform", "cdk", "cloudformation", "java", "python", "external-review")
LEVELS = ("required", "optional")
LABELS = ("official", "community")
PLATFORM_KEYS = ("macos", "debian", "rhel", "amzn", "fedora", "linux", "unix", "windows", "any")
DISTROS = ("macos", "debian", "rhel", "amzn", "fedora")
STUB_OSES = ("macos",)
STEP_KINDS = ("run", "manual", "download", "sha256", "sha512", "gpg_key", "gpg_verify", "gpg_dearmor",
              "write_file", "script", "note", "resolve", "extract", "copy")
# Checksum steps: the digest each one computes, and the hex length of a digest in a sums file. sha512 exists for
# vendors that publish only SHA-512 (Apache Maven's .sha512 files).
CHECKSUM_KINDS = {"sha256": 64, "sha512": 128}
# extract unpacks a zip archive with Python's zipfile (no unzip or tar needed, the same on every host), refusing any
# member that would land outside the target; strip_root drops the one top-level directory vendors wrap their
# archives in, so the target path is fixed and can be recorded as owned before the version is known. copy puts one
# unpacked file in place. Both refuse to overwrite: setup never replaces an install.
# A resolve step reads a file an earlier step downloaded (a checksum list) and binds one name from it, for
# releases whose file names carry the version behind a "latest" directory (Node.js). The later steps of the
# same recipe use it as {name}; the plan shows the placeholder and the pattern, the run shows the value.
RESOLVE_VAR_RE = re.compile(r"^[a-z][a-z_]*$")
# Variables a step may set for its own process (run and script steps), such as an installer's switch to
# leave shell profiles alone. Never a credential: the names are checked like install.py's scrubber.
STEP_ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
STEP_ENV_DENY_RE = re.compile(r"TOKEN|SECRET|PASSW|CREDENTIAL|KEY|AUTH|^AWS_|^ANTHROPIC_|^CLAUDE_|^PATH$|^HOME$|^LD_|^DYLD_", re.I)
INTEGRITY_METHODS = ("gpg-signature", "gpg-signed-repository", "sha256", "sha512", "pkg-signature",
                     "authenticode-signature", "release-signature", "package-manager", "vendor-script",
                     "none-documented")
# The facts every recipe offered on Windows records: whether it can need a
# restart, when a PATH change it makes takes effect, how it fails when nobody can answer a prompt, and when its
# vendor page was read. pending_verification marks a method taken from the vendor's documentation that has not yet
# run end to end on a supported Windows host; the plan says so.
PATH_EFFECTS = ("new-session", "immediate", "none")
WINDOWS_RECIPE_FIELDS = ("reboot", "path_effect", "noninteractive_failure", "read_date")
READ_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# Windows Installer's "success, restart required" exit code (ERROR_SUCCESS_REBOOT_REQUIRED). An msiexec step that
# ends with it succeeded; the restart is reported, never performed. Every msiexec step carries /qn (no dialog to
# answer) and /norestart (Windows Installer may otherwise restart the machine on its own).
MSI_REBOOT_EXIT = 3010
MSIEXEC_REQUIRED = ("/qn", "/norestart")
# winget is not a dependency setup installs (App Installer may be absent on a fresh Windows Server): a recipe that
# runs it is offered only when it is on PATH, so the vendor fallbacks after it are chosen instead.
HOST_ONLY_TOOLS = ("winget",)
# Commands that elevate: never a run step (setup never elevates), never the prefix of a Windows admin step.
ELEVATORS = ("sudo", "doas", "su", "runas", "gsudo")
REVIEW_AUTH = ("aws-profile", "api-key", "off")
OK_STATUSES = ("ok", "project-local", "unknown-version")
# How many levels of prerequisites (a recipe's `requires`, whose recipes may require more) choose_recipe follows
# to decide that a missing one is installable: the manifest's deepest chain (taskcat's) has three, and the bound
# ends a `requires` cycle.
MAX_PREREQUISITE_DEPTH = 3

# Dependencies native Windows does not need, with the reason the doctor reports. bash: the hooks run in exec form
# (python3, no shell) and the external reviewer calls Bedrock without the bash wrapper there; Claude Code's own Bash
# tool needs Git Bash, but that is Claude Code's prerequisite, and a PowerShell-only setup has no bash at all.
WINDOWS_NOT_NEEDED = {
    "bash": "native Windows: the hooks run in exec form and the external reviewer needs no bash wrapper; Git Bash is "
            "used only where Claude Code's Bash tool runs it",
}

# Dependencies native Windows looks for at Git Bash's install location when PATH does not name them: Git for Windows
# puts only its cmd directory on PATH (System.git_bash).
WINDOWS_GIT_BASH = ("bash",)

PACKAGE_MANAGERS = ("brew", "apt-get", "dnf", "yum", "pipx", "uv", "npm", "cargo", "winget", "winget.exe")
WINDOWS = sys.platform == "win32"
PLATFORM_DIR = HERE.parent / "platform"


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


def platform_layer():
    """core/platform, through core/platform/_loader.py, the loader every module of the plugin uses: loaded by file path
    once per process under the name core.platform, every module compiled from source, so nothing is added to
    sys.path (TM-40), core/ never shadows the standard library's platform module, and no __pycache__ is written into
    the plugin. Loaded only where it is used (native Windows commands, the doctor's host facts), so the SessionStart
    notice, which imports this module, stays cheap. A failure is an ImportError."""
    return _platform_loader(str(PLATFORM_DIR)).load()


def platform_module(name: str):
    """One public module of core/platform (host, commands, process)."""
    return _platform_loader(str(PLATFORM_DIR)).load(name)


# --------------------------------------------------------------------------- the machine
class System:
    """The only gateway to the machine. Tests subclass it (see tests/fakes.py)."""

    def __init__(self, environ: Optional[Dict[str, str]] = None):
        self.environ = dict(os.environ if environ is None else environ)
        self.path = self.environ.get("PATH", os.defpath)
        self.home = Path(self.environ.get("HOME") or os.path.expanduser("~"))
        # What a Windows run's teardown could not end or check (process.Outcome.leftover), one sentence per run
        # worded by process.leftover_warning; warn() also writes each to standard error as it happens, since run's (exit code,
        # output) contract has no place for it and a leftover is never dropped.
        self.leftovers: List[str] = []

    def which(self, name: str, extra_dirs: Sequence[str] = ()) -> Optional[str]:
        search = os.pathsep.join([str(d) for d in extra_dirs] + [self.path])
        if WINDOWS:
            # shutil.which on Windows looks in the working directory first and takes its suffixes from PATHEXT, which a
            # repository's settings could set: absolute PATH entries only, the platform layer's fixed suffix list.
            commands = platform_module("commands")
            candidates = commands.candidates(name)
            for entry in commands.path_entries(search)[0]:  # unquoted, absolute entries only
                for cand in candidates:
                    if os.path.isfile(os.path.join(entry, cand)):
                        return os.path.join(entry, cand)
            return None
        return shutil.which(name, path=search)

    def run(self, argv: Sequence[str], timeout: int = 30, cwd: Optional[str] = None,
            env: Optional[Dict[str, str]] = None) -> Tuple[int, str]:
        """Runs an argument array (never a shell string); returns (exit code, stdout+stderr). An absolute argv[0]
        (what which() found, a vendor installer unpacked into staging) is trust-checked first on every host, the
        same test a bare name gets on Windows (trusted_tool_problem): 126 with the reason when it is refused."""
        if WINDOWS:
            return self._run_windows(argv, timeout, cwd, env)
        if argv and os.path.isabs(str(argv[0])) and os.path.isfile(str(argv[0])):
            problem = self.trusted_tool_problem(str(argv[0]))
            if problem:
                return 126, f"{argv[0]}: refused: {problem}"
        try:
            # Argument array from the manifest and resolved tool paths, no shell: nothing to inject into
            # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit
            proc = subprocess.run(list(argv), cwd=cwd, env=env if env is not None else self.environ,  # nosec B603 - argument array, no shell
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, timeout=timeout, check=False)
        except FileNotFoundError:
            return 127, f"{argv[0]}: not found"
        except subprocess.TimeoutExpired:
            return 124, f"{argv[0]}: timed out after {timeout}s"
        except OSError as exc:
            return 126, f"{argv[0]}: {exc}"
        return proc.returncode, proc.stdout.decode("utf-8", errors="replace")

    def _run_windows(self, argv: Sequence[str], timeout: int, cwd: Optional[str],
                     env: Optional[Dict[str, str]]) -> Tuple[int, str]:
        """The Windows path of run: the executable resolved by the platform layer to a trusted absolute path that is
        not in the working directory (Windows' own lookup searches it first), a .cmd or .bat wrapper (npm) given only
        arguments cmd.exe cannot reinterpret, and the child run in a job object that ends with its whole tree at the
        time limit. The same (exit code, output) contract and the same 127/124/126 codes as the POSIX path; what the
        job's teardown left (Outcome.leftover) goes to warn, never into the output a version is parsed from."""
        commands, process = platform_module("commands"), platform_module("process")
        layer = platform_layer()
        argv = [str(a) for a in argv]
        child_env = dict(env if env is not None else self.environ)
        origin = os.getcwd()
        try:
            if os.path.isabs(argv[0]):
                if not os.path.isfile(argv[0]):
                    return 127, f"{argv[0]}: not found"
                problem = self.trusted_tool_problem(argv[0])
                if problem:
                    return 126, f"{argv[0]}: refused: {problem}"
                tool = commands.Tool(argv[0], commands.batch_kind(argv[0]))
            else:
                # The PATH the child gets, not this process's: setup puts the directories it installs into first
                # (install_env), so a tool one step installed (uv by pipx) is found by the next step's bare name.
                # A child environment without PATH has nothing to search. Both the step's working directory and
                # the one setup started in are excluded (staging is the step's; the user's project the other).
                dirs = commands.path_entries(child_env.get("PATH", "") if env is not None else self.path)[0]
                tool = commands.resolve(argv[0], dirs, repo=origin, cwd=cwd or origin)
            full = commands.argv(tool, argv[1:])
            outcome = process.run(full, cwd, child_env, timeout)
        except layer.Refused as exc:
            return 126, f"{argv[0]}: {exc}"
        except layer.PlatformError as exc:
            return (127 if str(exc).endswith("not found") else 126), f"{argv[0]}: {exc}"
        except OSError as exc:
            return 126, f"{argv[0]}: {exc}"
        # Reported whatever the result: the run's own outcome stands, the leftover only adds to it.
        # ntpath: this path runs on Windows only, and so splits a Windows path the same on every test host.
        leftover = process.leftover_warning(ntpath.basename(full[0]), outcome)
        if leftover:
            self.warn(leftover)
        text = (outcome.stdout + outcome.stderr).decode("utf-8", errors="replace")
        if outcome.status == "time limit":
            return 124, f"{argv[0]}: timed out after {timeout}s"
        if outcome.status != "exited":
            # The output reached the layer's limit and may be cut: never read as a success or as a version.
            return 126, f"{argv[0]}: {outcome.status}\n{text}"
        return outcome.returncode, text

    def trusted_tool_problem(self, path: str) -> Optional[str]:
        """Why an absolute executable path cannot be run, or None: core.platform.commands.trust_problem, the test
        resolve() gives every candidate of a bare name (a file or directory someone other than the user or an
        administrator can change, or a path inside the project, CLAUDE_PROJECT_DIR, or the working directory setup
        started in), the exclusions the plugin's other scripts give it. The step's own working directory is not
        excluded here: an absolute path into it is a vendor installer setup unpacked into its private staging
        directory on purpose. A platform layer that cannot be loaded refuses the run."""
        try:
            return platform_module("commands").trust_problem(
                path, repo=self.environ.get("CLAUDE_PROJECT_DIR") or None, cwd=os.getcwd())
        except ImportError as exc:
            return f"the platform layer could not be loaded to check it ({exc})"

    def warn(self, message: str) -> None:
        """Records a warning about a run (self.leftovers) and writes it to standard error at once."""
        self.leftovers.append(message)
        print(f"warning: {message}", file=sys.stderr, flush=True)

    def git_bash(self) -> Optional[str]:
        """Git Bash as core.platform.host finds it, the way Claude Code does: CLAUDE_CODE_GIT_BASH_PATH when it names
        bash.exe or sh.exe, else <Program Files>\\Git\\bin\\bash.exe, else beside the git.exe PATH finds. Git for
        Windows puts only its cmd directory on PATH, so bash.exe is not found there. None off Windows (no python3
        probe: host.detect without probe_python)."""
        if not WINDOWS:
            return None
        return platform_module("host").detect().git_bash

    def windows_settings(self) -> Dict[str, Optional[bool]]:
        """Machine-wide settings setup reports on Windows and never changes: LongPathsEnabled (None when unreadable).
        Read-only registry access; a POSIX host has none."""
        if not WINDOWS:
            return {}
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as key:
                value, _kind = winreg.QueryValueEx(key, "LongPathsEnabled")
            return {"long_paths_enabled": bool(value)}
        except OSError:
            return {"long_paths_enabled": None}

    def host_facts(self):
        """core.platform.host.detect(probe_python=True): Windows version and build, architecture, PowerShell editions,
        Git Bash, and whether python3 is a working interpreter, a Store placeholder or missing."""
        return platform_module("host").detect(probe_python=True)

    def fetch(self, url: str, dest: Path) -> None:
        """Downloads one https URL to dest. Raises on any failure."""
        if not url.startswith("https://"):
            raise ValueError(f"refusing a non-https download: {url}")
        import urllib.request  # here, not at the top: the SessionStart notice imports this module and stays cheap
        dest.parent.mkdir(parents=True, exist_ok=True)
        # https-only is enforced above (the scheme check B310 asks for); urllib verifies certificates by default.
        # A named User-Agent: some vendor CDNs (astral.sh for the uv installer) answer urllib's default one
        # with 403 Forbidden.
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as out:  # noqa: S310  # nosec B310 - https-only URL
            shutil.copyfileobj(resp, out)

    def facts(self) -> Dict[str, str]:
        def read(path: str) -> str:
            try:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    return fh.read()
            except OSError:
                return ""
        return {"sys_platform": sys.platform, "machine": _platform.machine(),
                "os_release": read("/etc/os-release"), "proc_version": read("/proc/version"),
                "wsl_distro": self.environ.get("WSL_DISTRO_NAME", "")}


# --------------------------------------------------------------------------- manifest
def load_manifest(path: Path = MANIFEST_PATH) -> dict:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _is_url(value: object) -> bool:
    return isinstance(value, str) and value.startswith("https://")


def _str_list(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) and v for v in value)


def _env_map(value: object) -> bool:
    """True when value is absent, or an object of upper-case names to string values that are safe to add
    to a subprocess's environment (no credential, PATH or HOME variable — same rule as a recipe step's
    own `env`, STEP_ENV_NAME_RE/STEP_ENV_DENY_RE). A detect or verify command never inherits anything new
    beyond this: callers merge it onto a copy of the current environment, they never replace it."""
    if value is None:
        return True
    return isinstance(value, dict) and all(
        isinstance(k, str) and isinstance(v, str) and STEP_ENV_NAME_RE.match(k) and not STEP_ENV_DENY_RE.search(k)
        for k, v in value.items())


def validate_manifest(data: dict, keys_dir: Path = KEYS_DIR) -> List[str]:
    """Returns every schema problem; an empty list means the manifest is valid."""
    errs: List[str] = []
    if data.get("schema") != 1:
        errs.append("schema must be 1")
    stacks = data.get("stacks")
    if not isinstance(stacks, dict) or set(stacks) != set(STACKS):
        errs.append(f"stacks must name exactly {', '.join(STACKS)}")
    keys = data.get("pinned_keys")
    if not isinstance(keys, dict):
        errs.append("pinned_keys must be an object")
        keys = {}
    for kid, key in keys.items():
        fpr = key.get("fingerprint", "")
        long_id = key.get("long_id", "")
        if not re.fullmatch(r"[0-9A-F]{40}", fpr) and not re.fullmatch(r"[0-9A-F]{16}", long_id):
            errs.append(f"pinned_keys.{kid}: needs a 40-hex fingerprint or a 16-hex long_id (upper case, no spaces)")
        if fpr and long_id and not fpr.endswith(long_id):
            errs.append(f"pinned_keys.{kid}: long_id is not the fingerprint's suffix")
        if not _is_url(key.get("source")):
            errs.append(f"pinned_keys.{kid}: source must be the https page that publishes it")
        if not key.get("uid"):
            errs.append(f"pinned_keys.{kid}: uid missing")
        if key.get("file") and not (keys_dir / key["file"]).is_file():
            errs.append(f"pinned_keys.{kid}: file keys/{key['file']} not found")
        if not key.get("file") and not _is_url(key.get("url")):
            errs.append(f"pinned_keys.{kid}: needs a bundled file or an https url")
    deps = data.get("dependencies")
    if not isinstance(deps, dict) or not deps:
        return errs + ["dependencies must be a non-empty object"]
    for name, dep in deps.items():
        errs.extend(_validate_dependency(f"dependencies.{name}", dep, keys, deps))
    return errs


def _validate_dependency(p: str, dep: dict, keys: dict, deps: dict) -> List[str]:
    """One dependency's schema (p is its path in the manifest, for the messages): what needs it, how it is
    detected, its version bounds, its recipes on every platform and its form on native Windows."""
    errs: List[str] = []
    for field in ("purpose",):
        if not isinstance(dep.get(field), str) or not dep[field]:
            errs.append(f"{p}.{field} missing")
    nb = dep.get("needed_by")
    if not isinstance(nb, list) or not nb:
        errs.append(f"{p}.needed_by must be a non-empty list")
        nb = []
    for i, entry in enumerate(nb):
        if entry.get("stack") not in STACKS + ("core", "setup"):
            errs.append(f"{p}.needed_by[{i}].stack invalid: {entry.get('stack')}")
        if entry.get("level") not in LEVELS:
            errs.append(f"{p}.needed_by[{i}].level must be required or optional")
        if not entry.get("skill") or not entry.get("when"):
            errs.append(f"{p}.needed_by[{i}] needs skill and when")
    det = dep.get("detect", {})
    if not _str_list(det.get("command")):
        errs.append(f"{p}.detect.command must be a non-empty argument array")
    else:
        try:
            argv = detect_argv(dep)
        except KeyError as exc:
            errs.append(f"{p}.detect.command: {exc.args[0]}")
        else:
            for raw, arg in zip(det["command"], argv):
                if "{deps_dir}" in raw and not Path(arg).is_file():
                    errs.append(f"{p}.detect.command: bundled file {raw} not found")
    if not _env_map(det.get("env")):
        errs.append(f"{p}.detect.env must be an object of upper-case names to string values, "
                    "no credential, PATH or HOME variables")
    stub = dep.get("stub")
    if stub is not None:
        if not _str_list(stub.get("paths")) or not _str_list(stub.get("probe")):
            errs.append(f"{p}.stub needs paths and a probe argument array")
        if stub.get("os", "macos") not in STUB_OSES:
            errs.append(f"{p}.stub.os must be one of {', '.join(STUB_OSES)}")
    rx = det.get("version_regex")
    if rx is not None:
        try:
            if re.compile(rx).groups < 1:
                errs.append(f"{p}.detect.version_regex needs one capture group")
        except re.error as exc:
            errs.append(f"{p}.detect.version_regex: {exc}")
    errs.extend(_validate_version_bounds(p, dep))
    if not _str_list(dep.get("verify", ["x"])):
        errs.append(f"{p}.verify must be an argument array")
    if "windows" in dep:
        errs.append(f"{p}.windows is no longer read: Windows install methods go in recipes.windows, "
                    "a dependency setup does not install there gets a windows_note")
    recipes = dep.get("recipes", {})
    if not isinstance(recipes, dict):
        errs.append(f"{p}.recipes must be an object")
        recipes = {}
    if dep.get("installable", True) and not recipes:
        errs.append(f"{p}: installable dependency without recipes")
    for pkey, lst in recipes.items():
        if pkey not in PLATFORM_KEYS:
            errs.append(f"{p}.recipes.{pkey}: unknown platform key")
            continue
        if not isinstance(lst, list) or not lst:
            errs.append(f"{p}.recipes.{pkey} must be a non-empty list")
            continue
        for r in lst:
            errs.extend(_validate_recipe(f"{p}.recipes.{pkey}.{r.get('id', '?')}", r, keys, deps,
                                         windows=pkey == "windows"))
    errs.extend(_validate_windows(p, dep, recipes))
    return errs


def _validate_version_bounds(p: str, dep: dict) -> List[str]:
    """minimum (with its optional recommended version) and maximum_exclusive: dotted digits, each with the source
    that sets it, and consistent with one another."""
    errs: List[str] = []
    mn = dep.get("minimum")
    if mn is not None:
        if not re.fullmatch(r"\d+(\.\d+)*", str(mn.get("version", ""))):
            errs.append(f"{p}.minimum.version must be dotted digits")
        if not mn.get("source"):
            errs.append(f"{p}.minimum.source missing (the page or decision that sets it)")
        rec = mn.get("recommended")
        if rec is not None:
            if not re.fullmatch(r"\d+(\.\d+)*", str(rec.get("version", ""))):
                errs.append(f"{p}.minimum.recommended.version must be dotted digits")
            elif re.fullmatch(r"\d+(\.\d+)*", str(mn.get("version", ""))) and \
                    not version_at_least(rec["version"], mn["version"]):
                errs.append(f"{p}.minimum.recommended.version is below minimum.version")
            if not rec.get("source"):
                errs.append(f"{p}.minimum.recommended.source missing (the page or decision that sets it)")
            if not rec.get("why"):
                errs.append(f"{p}.minimum.recommended.why missing (what an older release lacks)")
    mx = dep.get("maximum_exclusive")
    if mx is not None:
        if not re.fullmatch(r"\d+(\.\d+)*", str(mx.get("version", ""))):
            errs.append(f"{p}.maximum_exclusive.version must be dotted digits")
        elif mn is not None and re.fullmatch(r"\d+(\.\d+)*", str(mn.get("version", ""))) and \
                version_at_least(mn["version"], mx["version"]):
            errs.append(f"{p}.maximum_exclusive.version must be above minimum.version")
        if not mx.get("source"):
            errs.append(f"{p}.maximum_exclusive.source missing (the page or decision that sets it)")
    return errs


def _validate_windows(p: str, dep: dict, recipes: dict) -> List[str]:
    """Every dependency reaches native Windows in exactly one form: recipes on the Windows chain (recipes.windows,
    then recipes.any, a more specific recipe hiding a generic one of the same id) or a windows_note saying why setup
    installs nothing there. An installable dependency with recipes elsewhere must have recipes on Windows too. Every
    recipe offered on Windows records the Windows facts (WINDOWS_RECIPE_FIELDS), wherever it is declared."""
    errs: List[str] = []
    try:
        offered = candidate_recipes(dep, WINDOWS_PLATFORM)
    except (AttributeError, TypeError):
        return errs  # the recipes' own shape errors are reported above
    note = dep.get("windows_note")
    if offered and note is not None:
        errs.append(f"{p}: has both recipes on Windows and a windows_note; keep one")
    elif not offered and note is None:
        if dep.get("installable", True) and recipes:
            errs.append(f"{p}: installable with recipes on other platforms but none on Windows "
                        "(recipes.windows or recipes.any)")
        else:
            errs.append(f"{p}: needs recipes.windows or a windows_note")
    if note is not None:
        q = f"{p}.windows_note"
        if not isinstance(note, dict):
            return errs + [f"{q} must be an object"]
        if not isinstance(note.get("supported"), bool):
            errs.append(f"{q}.supported must be true or false")
        if not isinstance(note.get("note"), str) or not note.get("note"):
            errs.append(f"{q}.note missing")
        if not READ_DATE_RE.match(str(note.get("read_date", ""))):
            errs.append(f"{q}.read_date must be YYYY-MM-DD (when the source was read)")
        if "source" in note and not _is_url(note["source"]):
            errs.append(f"{q}.source must be an https page")
        if "pending_verification" in note and note["pending_verification"] is not True:
            errs.append(f"{q}.pending_verification is true when present")
    for r in offered:
        q = f"{p}.recipes(windows).{r.get('id', '?')}"
        if not isinstance(r.get("reboot"), bool):
            errs.append(f"{q}: reboot must be true or false")
        if r.get("path_effect") not in PATH_EFFECTS:
            errs.append(f"{q}: path_effect must be one of {', '.join(PATH_EFFECTS)}")
        if not isinstance(r.get("noninteractive_failure"), str) or not r.get("noninteractive_failure"):
            errs.append(f"{q}: noninteractive_failure missing (how the method fails when nobody can answer a prompt)")
        if not READ_DATE_RE.match(str(r.get("read_date", ""))):
            errs.append(f"{q}: read_date must be YYYY-MM-DD (when the source was read)")
        if "pending_verification" in r and r["pending_verification"] is not True:
            errs.append(f"{q}: pending_verification is true when present")
        for i, s in enumerate(r.get("steps", [])):
            errs.extend(_validate_windows_step(f"{q}.steps[{i}]", s))
        for i, s in enumerate(r.get("uninstall", [])):
            errs.extend(_validate_windows_step(f"{q}.uninstall[{i}]", s))
    return errs


def _validate_windows_step(q: str, s: dict) -> List[str]:
    """The Windows rules for one command: Windows Installer never shows a dialog or restarts the machine on its own,
    a winget install setup runs itself stays in the user's scope (no elevation prompt), and nothing setup runs
    elevates."""
    errs: List[str] = []
    argv = s.get("argv") if isinstance(s.get("argv"), list) else []
    if not argv:
        return errs
    exe = tool_name(argv[0])
    lowered = [str(a).lower() for a in argv[1:]]
    if exe == "msiexec" and ("/i" in lowered or "/x" in lowered):
        missing = [flag for flag in MSIEXEC_REQUIRED if flag not in lowered]
        if missing:
            errs.append(f"{q}: msiexec needs {' and '.join(missing)} (no dialog, no restart setup did not ask for)")
    if exe == "winget" and s.get("kind") == "run" and argv[1:2] == ["install"]:
        at = argv.index("--scope") if "--scope" in argv else -1
        if at < 0 or argv[at + 1:at + 2] != ["user"]:
            errs.append(f"{q}: a winget install setup runs itself uses --scope user; a machine-wide one is a manual step")
        if not ({"-e", "--exact"} & set(argv)) or "--id" not in argv:
            errs.append(f"{q}: winget install names the package by --id with -e (exact match)")
    if s.get("kind") == "run" and exe in ELEVATORS:
        errs.append(f"{q}: an elevated command must be a manual step, never run")
    return errs


def tool_name(arg: str) -> str:
    """The executable's base name without directory or a Windows executable suffix, lower case (msiexec.exe and
    MSIEXEC both name msiexec)."""
    base = re.split(r"[\\/]", str(arg))[-1].lower()
    for suffix in (".exe", ".com", ".cmd", ".bat"):
        if base.endswith(suffix):
            return base[: -len(suffix)]
    return base


def _validate_recipe(p: str, r: dict, keys: dict, deps: dict, windows: bool = False) -> List[str]:
    """One recipe's schema. windows: declared under recipes.windows, where a step that needs administrator rights is
    run by the user from an elevated prompt rather than prefixed with sudo, and says why it needs them."""
    errs: List[str] = []
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", str(r.get("id", ""))):
        errs.append(f"{p}: id must be kebab-case")
    if "distros" in r and not (_str_list(r["distros"]) and all(d in DISTROS for d in r["distros"])):
        errs.append(f"{p}: distros must list some of {', '.join(DISTROS)}")
    if r.get("label") not in LABELS:
        errs.append(f"{p}: label must be official or community")
    if not isinstance(r.get("admin"), bool):
        errs.append(f"{p}: admin must be true or false")
    if r.get("scope") not in ("user", "system"):
        errs.append(f"{p}: scope must be user or system")
    if not _is_url(r.get("source")):
        errs.append(f"{p}: source must be the vendor's https page")
    integ = r.get("integrity", {})
    if integ.get("method") not in INTEGRITY_METHODS:
        errs.append(f"{p}: integrity.method must be one of {', '.join(INTEGRITY_METHODS)}")
    if not integ.get("detail"):
        errs.append(f"{p}: integrity.detail missing")
    if integ.get("key") and integ["key"] not in keys:
        errs.append(f"{p}: integrity.key {integ['key']} is not in pinned_keys")
    for req in r.get("requires", []):
        if req not in deps:
            errs.append(f"{p}: requires unknown dependency {req}")
    steps = r.get("steps")
    if not isinstance(steps, list) or not steps:
        return errs + [f"{p}: steps must be a non-empty list"]
    for i, s in enumerate(steps):
        errs.extend(_validate_step(f"{p}.steps[{i}]", s, r, keys, windows))
    has_admin = any(s.get("kind") == "manual" and bool(s.get("admin")) for s in steps)
    first_manual = next((i for i, s in enumerate(steps) if s.get("kind") == "manual"), None)
    if first_manual is not None and any(s.get("kind") not in ("manual", "note") for s in steps[first_manual:]):
        errs.append(f"{p}: steps after the first manual step must be manual or note steps (install.py hands off there)")
    if r.get("admin") != has_admin:
        errs.append(f"{p}: admin is {r.get('admin')} but the steps {'do' if has_admin else 'do not'} include an admin step")
    if r.get("scope") == "user" and has_admin:
        errs.append(f"{p}: a user-scope recipe cannot need admin")
    for path in r.get("owns", []):
        if not str(path).startswith(("{home}/", "{user_bin}/")):
            errs.append(f"{p}: owns paths must be under {{home}} or {{user_bin}}")
    all_manual = all(s.get("kind") in ("manual", "note") for s in steps)
    if "uninstall_note" in r and (not isinstance(r["uninstall_note"], str) or not r["uninstall_note"]):
        errs.append(f"{p}: uninstall_note is the vendor's removal instruction, a non-empty string")
    records = r.get("owns") or r.get("uninstall") or r.get("uninstall_note")
    if r.get("scope") == "user" and not all_manual and not records:
        errs.append(f"{p}: a user-scope recipe records owns paths, uninstall steps or an uninstall_note")
    for s in r.get("uninstall", []):
        if s.get("kind") != "run" or not _str_list(s.get("argv")) or s["argv"][0] == "sudo" or \
                tool_name(s["argv"][0]) in ELEVATORS:
            errs.append(f"{p}: uninstall steps are unelevated run steps")
    errs.extend(_validate_placeholders(p, r))
    return errs


def _validate_step(q: str, s: dict, r: dict, keys: dict, windows: bool) -> List[str]:
    """One install step of recipe r (q is its path, for the messages): the checks of its kind (_STEP_CHECKS) in
    order, then the env rule every kind shares."""
    kind = s.get("kind")
    if kind not in STEP_KINDS:
        return [f"{q}: unknown kind {kind}"]
    errs: List[str] = []
    for check in _STEP_CHECKS[kind]:
        errs.extend(check(q, s, r, keys, windows))
    return errs + _check_step_env(q, s)


def _check_argv(q: str, s: dict, r: dict, keys: dict, windows: bool) -> List[str]:
    return [] if _str_list(s.get("argv")) else [f"{q}: argv must be a non-empty argument array"]


def _check_run(q: str, s: dict, r: dict, keys: dict, windows: bool) -> List[str]:
    if s.get("argv", [""])[0] in ("sudo", "doas", "su"):
        return [f"{q}: an elevated command must be a manual step, never run"]
    return []


def _check_manual(q: str, s: dict, r: dict, keys: dict, windows: bool) -> List[str]:
    """A manual step states whether it needs administrator rights; on Windows such a step says why and is run from
    an elevated prompt with no prefix, elsewhere it starts with sudo."""
    errs: List[str] = []
    if not isinstance(s.get("admin"), bool):
        errs.append(f"{q}: manual steps state admin true or false")
    if s.get("admin") and windows:
        if not s.get("why"):
            errs.append(f"{q}: an admin step on Windows says why it needs an elevated prompt")
        if tool_name(s.get("argv", [""])[0]) in ELEVATORS:
            errs.append(f"{q}: an admin step on Windows is run from an elevated prompt, without a prefix")
    elif s.get("admin") and s.get("argv", [""])[0] != "sudo":
        errs.append(f"{q}: an admin step starts with sudo")
    return errs


def _check_url(q: str, s: dict, r: dict, keys: dict, windows: bool) -> List[str]:
    return [] if _is_url(s.get("url")) else [f"{q}: url must be https"]


def _check_staging_target(q: str, s: dict, r: dict, keys: dict, windows: bool) -> List[str]:
    return [] if str(s.get("to", "")).startswith("{staging}/") else [f"{q}: to must be under {{staging}}/"]


def _check_interpreter(q: str, s: dict, r: dict, keys: dict, windows: bool) -> List[str]:
    return [] if _str_list(s.get("interpreter")) else [f"{q}: script needs an interpreter argument array"]


def _check_pinned_key(q: str, s: dict, r: dict, keys: dict, windows: bool) -> List[str]:
    return [] if s.get("key") in keys else [f"{q}: key must name a pinned key"]


def _check_checksum(q: str, s: dict, r: dict, keys: dict, windows: bool) -> List[str]:
    kind = s["kind"]
    errs: List[str] = []
    if not (s.get("file") and (s.get("sums") or s.get("expected"))):
        errs.append(f"{q}: {kind} needs file and sums or expected")
    if s.get("expected") and not re.fullmatch(r"[0-9a-fA-F]{%d}" % CHECKSUM_KINDS[kind], str(s["expected"])):
        errs.append(f"{q}: {kind} expected must be {CHECKSUM_KINDS[kind]} hex digits")
    return errs


def _check_extract_or_copy(q: str, s: dict, r: dict, keys: dict, windows: bool) -> List[str]:
    """extract and copy read a staged file and write under {staging}, {home} or {user_bin}; a target outside
    {staging} is one the recipe owns, so uninstall removes it."""
    kind = s["kind"]
    errs: List[str] = []
    if not str(s.get("file", "")).startswith("{staging}/"):
        errs.append(f"{q}: {kind} reads a file under {{staging}}/")
    to = str(s.get("to", ""))
    if not to.startswith(("{staging}/", "{home}/", "{user_bin}/")):
        errs.append(f"{q}: {kind} writes under {{staging}}, {{home}} or {{user_bin}}")
    elif not to.startswith("{staging}/") and to not in r.get("owns", []):
        errs.append(f"{q}: {kind} to {to} outside {{staging}} must be listed in owns")
    if "strip_root" in s and (kind != "extract" or not isinstance(s["strip_root"], bool)):
        errs.append(f"{q}: strip_root is an extract option, true or false")
    return errs


def _check_content(q: str, s: dict, r: dict, keys: dict, windows: bool) -> List[str]:
    return [] if isinstance(s.get("content"), str) else [f"{q}: write_file needs content"]


def _check_text(q: str, s: dict, r: dict, keys: dict, windows: bool) -> List[str]:
    return [] if s.get("text") else [f"{q}: note needs text"]


def _check_resolve(q: str, s: dict, r: dict, keys: dict, windows: bool) -> List[str]:
    """A resolve step binds one lower-case name, never a platform variable, to the one group its pattern captures
    in a staged file."""
    errs: List[str] = []
    if not str(s.get("file", "")).startswith("{staging}/"):
        errs.append(f"{q}: resolve reads a file under {{staging}}/")
    if not RESOLVE_VAR_RE.match(str(s.get("var", ""))) or s.get("var") in PLATFORM_VARIABLE_NAMES:
        errs.append(f"{q}: resolve needs a var name (lower case) that is not a platform variable")
    try:
        if re.compile(str(s.get("pattern", ""))).groups != 1:
            errs.append(f"{q}: resolve pattern needs exactly one capture group")
    except re.error as exc:
        errs.append(f"{q}: resolve pattern: {exc}")
    return errs


def _check_step_env(q: str, s: dict) -> List[str]:
    """env, on any kind: only run and script steps take one, of upper-case names to string values, no credential
    or path variables."""
    if "env" not in s:
        return []
    env = s["env"]
    if s.get("kind") not in ("run", "script") or not isinstance(env, dict) or not all(
            isinstance(k, str) and isinstance(v, str) and STEP_ENV_NAME_RE.match(k) and not STEP_ENV_DENY_RE.search(k)
            for k, v in env.items()):
        return [f"{q}: env is only for run and script steps: upper-case names, string values, no credential or path variables"]
    return []


# The checks of each step kind, in the order their messages are reported; every kind of STEP_KINDS has an entry.
_STEP_CHECKS = {
    "run": (_check_argv, _check_run),
    "manual": (_check_argv, _check_manual),
    "download": (_check_url, _check_staging_target),
    "script": (_check_url, _check_staging_target, _check_interpreter),
    "write_file": (_check_staging_target, _check_content),
    "gpg_dearmor": (_check_staging_target,),
    "gpg_key": (_check_pinned_key,),
    "gpg_verify": (_check_pinned_key,),
    **{kind: (_check_checksum,) for kind in CHECKSUM_KINDS},
    "extract": (_check_extract_or_copy,),
    "copy": (_check_extract_or_copy,),
    "note": (_check_text,),
    "resolve": (_check_resolve,),
}


def _validate_placeholders(p: str, r: dict) -> List[str]:
    """Every {placeholder} in a recipe names a platform variable or a name one of its own resolve steps binds, so a
    plan never stops on an unknown variable; a bundled {deps_dir} file exists. A value the user fills in by hand is
    written <like-this> and makes the step instructions only."""
    errs: List[str] = []
    known = set(PLATFORM_VARIABLE_NAMES) | {s.get("var") for s in r.get("steps", []) if s.get("kind") == "resolve"}

    def strings(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, list):
            for v in value:
                yield from strings(v)
        elif isinstance(value, dict):
            for v in value.values():
                yield from strings(v)
    for text in strings([r.get("steps", []), r.get("owns", []), r.get("uninstall", [])]):
        for name in re.findall(r"\{([a-z_]+)\}", text):
            if name not in known:
                errs.append(f"{p}: unknown variable {{{name}}} in {text!r}")
        if "{deps_dir}/" in text and not (HERE / text.split("{deps_dir}/", 1)[1].split()[0]).is_file():
            errs.append(f"{p}: bundled file {text} not found")
    return errs


# --------------------------------------------------------------------------- platform
def _os_release(text: str) -> Dict[str, str]:
    out = {}
    for line in text.splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def detect_platform(facts: Dict[str, str]) -> dict:
    sp = facts.get("sys_platform", "")
    machine = (facts.get("machine") or "").lower()
    arch = {"x86_64": "x86_64", "amd64": "x86_64", "arm64": "arm64", "aarch64": "arm64"}.get(machine, machine or "unknown")
    info = {"os": "unknown", "distro": "unknown", "arch": arch, "wsl": False, "name": sp,
            "codename": "", "chain": []}
    if sp.startswith("darwin"):
        info.update(os="macos", distro="macos", name="macOS", chain=["macos", "unix", "any"])
    elif sp.startswith("linux"):
        rel = _os_release(facts.get("os_release", ""))
        ids = [rel.get("ID", "").lower()] + rel.get("ID_LIKE", "").lower().split()
        if "amzn" in ids:
            distro = "amzn"
        elif ids[0] == "fedora":
            distro = "fedora"
        elif any(i in ("rhel", "centos", "rocky", "almalinux", "ol", "fedora") for i in ids):
            distro = "rhel"
        elif any(i in ("debian", "ubuntu") for i in ids):
            distro = "debian"
        else:
            distro = "linux"
        chain = {"amzn": ["amzn", "rhel"], "fedora": ["fedora", "rhel"], "rhel": ["rhel"],
                 "debian": ["debian"], "linux": []}[distro] + ["linux", "unix", "any"]
        wsl = "microsoft" in facts.get("proc_version", "").lower() or bool(facts.get("wsl_distro"))
        info.update(os="linux", distro=distro, wsl=wsl, name=rel.get("PRETTY_NAME", "Linux"),
                    codename=rel.get("UBUNTU_CODENAME") or rel.get("VERSION_CODENAME", ""), chain=chain)
    elif sp in ("win32", "cygwin", "msys"):
        # WSL reports linux above and stays on the Linux path. The Windows chain falls through to "any": the
        # platform-neutral recipes (uv tool, pipx) are offered there too, each carrying the Windows facts.
        info.update(os="windows", distro="windows", name="Windows", chain=list(WINDOWS_CHAIN))
    return info


WINDOWS_CHAIN = ("windows", "any")
# The platform record validate_manifest checks the Windows offer against (the arch does not change which recipes
# exist).
WINDOWS_PLATFORM = {"os": "windows", "distro": "windows", "arch": "x86_64", "wsl": False, "name": "Windows",
                    "codename": "", "chain": list(WINDOWS_CHAIN)}


def package_managers(system: System) -> Dict[str, str]:
    found = {}
    for pm in PACKAGE_MANAGERS:
        path = system.which(pm)
        if path:
            found[pm.replace(".exe", "")] = path
    return found


# --------------------------------------------------------------------------- versions
def parse_version(text: str) -> Tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", text))


def version_at_least(have: str, need: str) -> bool:
    a, b = list(parse_version(have)), list(parse_version(need))
    width = max(len(a), len(b))
    return a + [0] * (width - len(a)) >= b + [0] * (width - len(b))


def supported_range(minimum: Optional[str], maximum_exclusive: Optional[str]) -> str:
    """The versions a dependency accepts, as the doctor and setup print them (">= 1.6.0", ">= 3.3.19, < 3.5");
    empty when the manifest sets neither bound."""
    return ", ".join(part for part in (f">= {minimum}" if minimum else "",
                                       f"< {maximum_exclusive}" if maximum_exclusive else "") if part)


def extract_version(regex: Optional[str], output: str) -> Optional[str]:
    if not regex:
        return None
    m = re.search(regex, output, re.M)
    return m.group(1) if m else None


# --------------------------------------------------------------------------- detection
def user_dirs(system: System) -> Dict[str, str]:
    home = str(system.home)
    return {"home": home, "user_local": f"{home}/.local", "user_bin": f"{home}/.local/bin"}


def extra_bin_dirs(manifest: dict, system: System) -> List[str]:
    """Directories setup installs into that may not be on PATH yet (reported, never edited). On Windows also
    windows_extra_bin_dirs: the unpacked vendor archives (Node.js, Maven), which cannot be linked into user_bin
    because a symbolic link there needs a privilege a standard user lacks."""
    dirs = user_dirs(system)
    out = [dirs["user_bin"]]
    keys = ["extra_bin_dirs"]
    if detect_platform(system.facts())["os"] == "windows":
        keys.append("windows_extra_bin_dirs")
    for key in keys:
        for d in manifest.get(key, []):
            out.append(expand(d, dirs))
    return out


def check_dep(system: System, name: str, dep: dict, project: Optional[Path],
              extra_dirs: Sequence[str] = ()) -> dict:
    det = dep["detect"]
    rec = (dep.get("minimum") or {}).get("recommended") or {}
    res = {"name": name, "status": "missing", "path": None, "version": None,
           "minimum": (dep.get("minimum") or {}).get("version"), "recommended": rec.get("version"),
           "maximum_exclusive": (dep.get("maximum_exclusive") or {}).get("version"),
           "notes": [], "warnings": []}
    if project is not None:
        for rel in dep.get("project_local", []):
            cand = project / rel
            if cand.is_file() and os.access(str(cand), os.X_OK):
                res.update(status="project-local", path=str(cand))
                res["notes"].append(f"the project's own {rel} is used; setup installs nothing for it")
                return res
    argv = detect_argv(dep)
    host_os = detect_platform(system.facts())["os"]
    path = system.which(argv[0], extra_dirs)
    if not path and name in WINDOWS_GIT_BASH and host_os == "windows":
        path = system.git_bash()
    if not path:
        return res
    res["path"] = path
    stub = (dep.get("stub") or {})
    # The placeholder stubs (/usr/bin/git, python3, java without the Command Line Tools or a JDK) exist
    # only on macOS, and their probes (xcode-select, /usr/libexec/java_home) only there: elsewhere the
    # same path is the real tool and a failed probe means nothing.
    if path in stub.get("paths", []) and host_os == stub.get("os", "macos"):
        rc, _ = system.run(stub["probe"], timeout=10)
        if rc != 0:
            res["notes"].append(f"{path} is a placeholder, not an installation ({' '.join(stub['probe'])} exited {rc})")
            res["path"] = None
            return res
    # Checkov's `--version` imports its update_checker, which otherwise reaches out to pypi.org on every
    # detect and verify call (install.py's post-install verify is the same check_dep call, since `verify`
    # falls back to `detect.command` and no dependency sets a different one). `detect.env` lets the manifest
    # ask for a variable here without the gate's every other command inheriting it: this is the one place
    # detect/verify commands run, and the merge adds to env_for_detect_or_verify's copy of the process
    # environment rather than replacing it.
    env = env_for_detect_or_verify(system, det.get("env"))
    rc, out = system.run([path] + argv[1:], timeout=30, env=env)
    version = extract_version(det.get("version_regex"), out)
    res["version"] = version
    if version is None:
        if rc != 0:
            res["status"] = "unusable"
            res["notes"].append(f"`{render_argv(det['command'])}` exited {rc}: {out.strip()[:200]}")
        elif det.get("version_regex"):
            res["status"] = "unknown-version"
            res["notes"].append("present, version unknown (its output carries no version setup recognises)")
        else:
            res["status"] = "unknown-version"
            res["notes"].append("present; the tool reports no version setup can check")
        return res
    if res["minimum"] and not version_at_least(version, res["minimum"]):
        res["status"] = "too-old"
        return res
    # An exclusive upper bound is for a consumer that accepts only the releases it was tested against (the
    # Checkov scan gate): a newer release is not a better one there, so it is a gap like a too-old one, and
    # setup never replaces it (the user installs a release of the range through the channel they used).
    if res["maximum_exclusive"] and version_at_least(version, res["maximum_exclusive"]):
        res["status"] = "unsupported"
        res["notes"].append(f"{version} is outside the supported range "
                            f"{supported_range(res['minimum'], res['maximum_exclusive'])}")
        return res
    res["status"] = "ok"
    # Below the recommended version the tool works, with a weaker guarantee: a warning, never a gap.
    if res["recommended"] and not version_at_least(version, res["recommended"]):
        res["warnings"].append(f"below recommended {res['recommended']}: {rec['why']}")
    return res


def detect_argv(dep: dict) -> List[str]:
    """The detect command with its {deps_dir} placeholders expanded (a probe file bundled under
    core/deps/, such as the template cloudformation-validate validates because it has no --version)."""
    return [expand(a, DETECT_VARIABLES) for a in dep["detect"]["command"]]


def env_for_detect_or_verify(system: System, extra: Optional[Dict[str, str]]) -> Dict[str, str]:
    """The environment for a detect command (also the environment check_dep's verify call runs with,
    since `verify` is never a separate execution — see check_dep). Adds `detect.env` on top of a copy of
    the process environment; it never replaces it, so a dependency's env entry cannot drop or narrow
    anything the command would otherwise inherit."""
    env = dict(system.environ)
    env.update(extra or {})
    return env


def is_ok(result: Optional[dict]) -> bool:
    return bool(result) and result["status"] in OK_STATUSES


# --------------------------------------------------------------------------- requirements
def project_conditions(project: Optional[Path]) -> List[str]:
    """Conditions read from the project's own files (read-only)."""
    conds: List[str] = []
    if project is None:
        return conds
    cdk = project / "cdk.json"
    if cdk.is_file():
        try:
            app = str(json.loads(cdk.read_text(encoding="utf-8")).get("app", ""))
        except (OSError, ValueError):
            app = ""
        if re.search(r"\b(mvn|mvnw|gradle|gradlew|java)\b", app) or (project / "pom.xml").is_file():
            conds.append("cdk-java")
        if re.search(r"\bpython3?\b", app):
            conds.append("cdk-python")
    if (project / "pom.xml").is_file():
        conds.append("build-maven")
    if (project / "build.gradle").is_file() or (project / "build.gradle.kts").is_file():
        conds.append("build-gradle")
    return conds


# The condition each external-reviewer authentication adds (--review-auth): the tools only that method needs.
REVIEW_AUTH_CONDITIONS = {"aws-profile": "review-aws-profile", "api-key": "review-api-key"}


def active_conditions(args, project: Optional[Path]) -> List[str]:
    """The conditions in force for the doctor's and install.py's parsed arguments (both define --if as
    `conditions` and --review-auth): the project's own (project_conditions), the forced ones, and the one the
    review authentication adds; sorted, each once."""
    conds = set(project_conditions(project)) | set(args.conditions)
    if args.review_auth in REVIEW_AUTH_CONDITIONS:
        conds.add(REVIEW_AUTH_CONDITIONS[args.review_auth])
    return sorted(conds)


def expand_stacks(stacks: Sequence[str]) -> List[str]:
    if not stacks or "all" in stacks:
        return list(STACKS)
    return [s for s in STACKS if s in stacks]


def evaluate(manifest: dict, system: System, stacks: Sequence[str], conditions: Sequence[str],
             project: Optional[Path]) -> dict:
    """Detects every dependency the stacks touch and decides what each stack needs."""
    stacks = expand_stacks(stacks)
    deps = manifest["dependencies"]
    extra = extra_bin_dirs(manifest, system)
    windows = detect_platform(system.facts())["os"] == "windows"
    conds = set(conditions)
    rows: Dict[str, dict] = {}
    for name, dep in deps.items():
        entries = [e for e in dep["needed_by"] if e["stack"] in stacks or e["stack"] == "core"]
        if not entries:
            continue
        level = None
        reasons = []
        for e in entries:
            active = not e.get("if") or e["if"] in conds
            eff = e["level"] if active else "conditional"
            reasons.append({"stack": e["stack"], "skill": e["skill"], "level": eff, "when": e["when"],
                            "if": e.get("if")})
            rank = {"required": 3, "optional": 2, "conditional": 1}
            if level is None or rank[eff] > rank[level]:
                level = eff
        if windows and name in WINDOWS_NOT_NEEDED:
            level = "optional"
            reasons = [dict(r, level="optional", when=WINDOWS_NOT_NEEDED[name]) for r in reasons]
        row = check_dep(system, name, dep, project, extra)
        row.update(level=level, purpose=dep["purpose"], needed_for=reasons,
                   group=dep.get("group"), installable=dep.get("installable", True),
                   minimum_source=(dep.get("minimum") or {}).get("source"),
                   maximum_exclusive_source=(dep.get("maximum_exclusive") or {}).get("source"))
        rows[name] = row
    # Alternatives: one member of a group satisfies it (Maven or Gradle; pipx or uv).
    groups: Dict[str, List[str]] = {}
    for name, row in rows.items():
        if row["group"]:
            groups.setdefault(row["group"], []).append(name)
    prefer = manifest.get("group_preference", {})
    for gname, members in groups.items():
        order = sorted(members, key=lambda m: _group_rank(m, prefer.get(gname, {}), conds))
        satisfied = [m for m in order if is_ok(rows[m])]
        lead = satisfied[0] if satisfied else order[0]
        for m in members:
            if m != lead and rows[m]["level"] == "required":
                rows[m]["level"] = "alternative"
                rows[m]["notes"].append(f"one of {', '.join(order)} is needed; {lead} "
                                        f"{'is present' if satisfied else 'is the one offered'}")
    return {"stacks": stacks, "conditions": sorted(conds), "rows": rows}


def _group_rank(member: str, prefs: dict, conds: set) -> int:
    """0 when a project condition names this member (pom.xml prefers Maven), else its default order."""
    for cond, first in prefs.items():
        if cond != "order" and cond in conds and first == member:
            return 0
    order = prefs.get("order", [])
    return 1 + order.index(member) if member in order else 99


# --------------------------------------------------------------------------- recipes
def expand(value: str, variables: Dict[str, str]) -> str:
    def sub(m: "re.Match[str]") -> str:
        key = m.group(1)
        if key not in variables:
            raise KeyError(f"unknown variable {{{key}}} in {value!r}")
        return variables[key]
    return re.sub(r"\{([a-z_]+)\}", sub, value)


PLATFORM_VARIABLE_NAMES = ("home", "user_local", "user_bin", "staging", "arch", "arch_aws", "arch_go", "arch_sam",
                           "arch_corretto", "arch_node", "deb_arch", "codename", "rpm_pm", "java_major", "deps_dir")


def platform_variables(plat: dict, system: System, staging: str, java_major: str = "21") -> Dict[str, str]:
    arch = plat["arch"]
    is_arm = arch == "arm64"
    v = dict(user_dirs(system))
    rpm_pm = "dnf" if system.which("dnf") else "yum"
    v.update(staging=staging, arch=arch,
             arch_aws="aarch64" if is_arm else "x86_64",
             arch_go="arm64" if is_arm else "amd64",
             arch_sam="arm64" if is_arm else "x86_64",
             arch_corretto="aarch64" if is_arm else "x64",
             arch_node="arm64" if is_arm else "x64",
             deb_arch="arm64" if is_arm else "amd64",
             codename=plat.get("codename") or "CODENAME-UNKNOWN",
             rpm_pm=rpm_pm, java_major=str(java_major), deps_dir=str(HERE))
    return v


def candidate_recipes(dep: dict, plat: dict) -> List[dict]:
    """The recipes for this platform, most specific first. A recipe with `distros` is offered only on
    those distributions, so a RHEL-only repository never reaches Amazon Linux or Fedora through the
    chain's rhel fallback. A recipe id already offered by a more specific key hides a later recipe of the
    same id (on Windows, a recipes.windows entry overrides the recipes.any one it is a Windows form of); no POSIX
    chain repeats an id, so this changes nothing there."""
    out: List[dict] = []
    seen = set()
    for key in plat["chain"]:
        for r in dep.get("recipes", {}).get(key, []):
            if "distros" in r and plat.get("distro") not in r["distros"]:
                continue
            if r.get("id") in seen:
                continue
            seen.add(r.get("id"))
            out.append(r)
    return out


def host_tools_missing(recipe: dict, system: System) -> List[str]:
    """The HOST_ONLY_TOOLS (winget) a recipe's setup-run steps start that are not on PATH: such a recipe is skipped,
    so a host without App Installer gets the vendor fallback instead of a failing step."""
    used = {tool_name(s["argv"][0]) for s in recipe.get("steps", [])
            if s.get("kind") == "run" and s.get("argv")}
    return sorted(t for t in used if t in HOST_ONLY_TOOLS and not system.which(t))


PLACEHOLDER_RE = re.compile(r"<[a-z][a-z-]*>")


def instructions_only(recipe: dict) -> bool:
    """True when setup cannot run any step of the recipe: notes, and manual steps still carrying a
    <placeholder> the user has to fill in (a release name that carries the version)."""
    return all(s.get("kind") == "note" or (s.get("kind") == "manual" and any(PLACEHOLDER_RE.search(a) for a in s.get("argv", [])))
               for s in recipe.get("steps", []))


def choose_recipe(manifest: dict, name: str, plat: dict, rows: Dict[str, dict], system: System,
                  override: Optional[str] = None, _depth: int = 0) -> Tuple[Optional[dict], List[str], str]:
    """Picks the first viable recipe. Returns (recipe, missing installable prerequisites, reason)."""
    dep = manifest["dependencies"][name]
    if not dep.get("installable", True):
        return None, [], dep.get("install_note", "setup does not install this; see its documentation")
    cands = candidate_recipes(dep, plat)
    if override:
        cands = [r for r in cands if r["id"] == override]
        if not cands:
            return None, [], f"recipe {override} does not exist for {plat['distro']}"
    if not cands:
        return None, [], f"no recipe for {plat['name']}"
    unusable = {r["id"]: host_tools_missing(r, system) for r in cands}
    if not override:
        cands = [r for r in cands if not unusable[r["id"]]]
        if not cands:
            tools = sorted({t for ts in unusable.values() for t in ts})
            return None, [], f"every recipe for {plat['name']} needs {', '.join(tools)}, which is not on PATH"
    elif unusable[override]:
        return None, [], f"recipe {override} needs {', '.join(unusable[override])}, which is not on PATH"
    # A recipe setup can run (even one that first needs a prerequisite installed) beats one that only
    # prints instructions: Node.js on Linux is unpacked by setup once tar is there, not handed to the user.
    for group in ([r for r in cands if not instructions_only(r)], [r for r in cands if instructions_only(r)]):
        fallback = None
        for r in group:
            missing = [t for t in r.get("requires", []) if not is_ok(_status(manifest, t, rows, system))]
            if not missing:
                return r, [], ""
            installable = all(_depth < MAX_PREREQUISITE_DEPTH and choose_recipe(manifest, t, plat, rows, system, None, _depth + 1)[0]
                              for t in missing)
            if installable and fallback is None:
                fallback = (r, missing)
        if fallback:
            return fallback[0], fallback[1], ""
    need = sorted({t for r in cands for t in r.get("requires", [])})
    return None, [], f"every recipe needs a tool that is missing and that setup cannot install ({', '.join(need)})"


def _status(manifest: dict, name: str, rows: Dict[str, dict], system: System) -> dict:
    if name not in rows:
        rows[name] = check_dep(system, name, manifest["dependencies"][name], None,
                               extra_bin_dirs(manifest, system))
        rows[name].setdefault("level", "prerequisite")
    return rows[name]


def render_argv(argv: Sequence[str]) -> str:
    import shlex
    return " ".join(shlex.quote(a) for a in argv)


def describe_step(step: dict) -> str:
    kind = step["kind"]
    env = "".join(f"{k}={v} " for k, v in sorted((step.get("env") or {}).items()))
    if kind == "run":
        return f"run:      {env}{render_argv(step['argv'])}"
    if kind == "manual":
        who = "YOU RUN (admin)" if step.get("admin") else "YOU RUN"
        return f"{who}: {render_argv(step['argv'])}"
    if kind == "download":
        return f"download: {step['url']} -> {step['to']}"
    if kind in CHECKSUM_KINDS:
        src = step.get("sums") or step.get("expected")
        return f"{kind}:   {step['file']} against {src}"
    if kind == "extract":
        strip = ", its top-level directory dropped" if step.get("strip_root") else ""
        return f"extract:  {step['file']} -> {step['to']}{strip} (zip; no member may land outside it)"
    if kind == "copy":
        return f"copy:     {step['file']} -> {step['to']} (refused if it exists)"
    if kind == "gpg_key":
        return f"gpg key:  import {step.get('file') or 'the bundled key'} into a private keyring; require fingerprint {step.get('fingerprint', '?')}"
    if kind == "gpg_verify":
        return f"gpg sig:  {step['signature']} over {step['file']}, signed by {step.get('fingerprint', '?')}"
    if kind == "gpg_dearmor":
        return f"gpg:      dearmor {step['file']} -> {step['to']}"
    if kind == "write_file":
        return f"write:    {step['to']} ({len(step['content'])} bytes): {step['content'].strip()}"
    if kind == "script":
        return (f"script:   {step['url']} (piped remote script; downloaded, shown, sha256 {step.get('sha256', '?')[:16]}…) "
                f"run as {env}{render_argv(step['interpreter'] + [step['to']] + step.get('args', []))}")
    if kind == "resolve":
        return (f"resolve:  {{{step['var']}}} = the name in {Path(step['file']).name} matching {step['pattern']} "
                "(read when the step runs)")
    if kind == "note":
        return f"note:     {step['text']}"
    return kind


# --------------------------------------------------------------------------- data directory
def data_dir(cli_value: Optional[str], system: System) -> Path:
    """The setup state directory: <--data-dir>/setup when given, else
    ${XDG_STATE_HOME:-~/.local/state}/implement-from-spec/setup.

    $CLAUDE_PLUGIN_DATA is deliberately not consulted. Claude Code exports it to hook commands but not to
    the Bash tool (plugins reference, "Where each variable resolves"), so a script run from a skill's Bash
    call cannot read it, and a resolution that read it would put the doctor's result in one place when a
    skill runs the doctor and look for it in another when the SessionStart hook reads it. HOME and
    XDG_STATE_HOME are the same in both, so every script resolves the same directory with no flag. On native
    Windows the base is the plugin's state root from the platform layer (the LocalAppData known folder, never an
    environment variable): <LocalAppData>/implement-from-spec/setup."""
    if cli_value:
        return Path(cli_value).expanduser() / "setup"
    if WINDOWS:
        return Path(platform_module("locations").state_root()) / "setup"
    state = system.environ.get("XDG_STATE_HOME") or str(system.home / ".local" / "state")
    return Path(state) / "implement-from-spec" / "setup"


# The doctor's last result, read by the SessionStart notice (session-notice.py) so a session start never
# probes a tool. One small JSON object under <data>/setup/.
DOCTOR_CACHE = "doctor-last.json"


def doctor_cache_path(system: System) -> Path:
    """Where a doctor run without --data-dir saves its result, and the only place the notice reads it."""
    return data_dir("", system) / DOCTOR_CACHE


def sha256_file(path: Path) -> str:
    return digest_file(path, "sha256")


def digest_file(path: Path, algorithm: str) -> str:
    """The hex digest of a file with one of CHECKSUM_KINDS."""
    if algorithm not in CHECKSUM_KINDS:
        raise ValueError(f"unknown checksum {algorithm}")
    h = hashlib.new(algorithm)
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


Runner = Callable[[Sequence[str]], Tuple[int, str]]


def expand_recipe(manifest: dict, name: str, recipe: dict, variables: Dict[str, str]) -> dict:
    """The recipe with every {placeholder} expanded and the pinned trust material copied into its
    steps, so the plan (and so the digest) carries the exact URLs, commands and fingerprints."""
    keys = manifest.get("pinned_keys", {})
    # A resolve step's name is bound when the step runs: until then it stays {name} in the plan.
    variables = dict(variables, **{s["var"]: "{" + s["var"] + "}" for s in recipe["steps"] if s.get("kind") == "resolve"})

    def ex(value):
        if isinstance(value, str):
            return expand(value, variables)
        if isinstance(value, list):
            return [ex(v) for v in value]
        if isinstance(value, dict):
            return {k: ex(v) for k, v in value.items()}
        return value

    steps = []
    for step in recipe["steps"]:
        s = ex(step)
        if s["kind"] in ("gpg_key", "gpg_verify"):
            key = keys[s["key"]]
            s["fingerprint"] = key.get("fingerprint") or key["long_id"]
            s["pin"] = "fingerprint" if key.get("fingerprint") else "long_id"
            if s["kind"] == "gpg_key" and not s.get("file"):
                s["file"] = str(KEYS_DIR / key["file"])
                s["bundled"] = True
        steps.append(s)
    integrity = dict(recipe["integrity"])
    if integrity.get("key"):
        key = keys[integrity["key"]]
        integrity["pinned"] = key.get("fingerprint") or key["long_id"]
        integrity["key_source"] = key["source"]
    action = {"dep": name, "recipe": recipe["id"], "label": recipe["label"], "admin": recipe["admin"],
              "scope": recipe["scope"], "source": recipe["source"], "integrity": integrity,
              "requires": list(recipe.get("requires", [])), "steps": steps,
              "owns": ex(list(recipe.get("owns", []))), "uninstall": ex(list(recipe.get("uninstall", [])))}
    # The Windows facts enter the plan (and so the digest) only when the recipe records them, so a POSIX plan and its
    # digest are what they were.
    windows = {k: recipe[k] for k in WINDOWS_RECIPE_FIELDS + ("pending_verification",) if k in recipe}
    if windows:
        action["windows"] = windows
    if recipe.get("uninstall_note"):
        action["uninstall_note"] = recipe["uninstall_note"]
    return action


def staging_root(setup_dir: Path) -> Path:
    return setup_dir / "staging"


def private_dir(path: Path) -> None:
    """Create path (and its parents) and make the directory itself 0700, as the gate's state directory is: the
    setup state (plans, journal, owned.json, downloaded scripts, the doctor's result) is the user's alone.
    An existing directory is tightened too, so state from an earlier version becomes private (G8). On Windows, where
    a mode sets only the read-only flag, the platform layer creates it with an owner-only security descriptor and
    refuses an existing one that is not private (it is never silently repaired)."""
    if WINDOWS:
        platform_module("secure_fs").make_private_dir(str(path))
        return
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path, 0o700)


def write_private(path: Path, text: str, append: bool = False) -> None:
    """Write (or append to) a file created 0600; an existing file is tightened to 0600 first (G8). On Windows a new
    file is created with the owner-only descriptor and an existing one must already be private."""
    if WINDOWS:
        secure_fs = platform_module("secure_fs")
        if os.path.lexists(str(path)):
            secure_fs.verify_private(str(path))
            with open(path, "a" if append else "w", encoding="utf-8") as fh:
                fh.write(text)
            return
        with secure_fs.create_private_file(str(path)) as fh:
            fh.write(text.encode("utf-8"))
        return
    flags = os.O_WRONLY | os.O_CREAT | (os.O_APPEND if append else os.O_TRUNC)
    fd = os.open(str(path), flags, 0o600)
    try:
        os.fchmod(fd, 0o600)
    except OSError:
        os.close(fd)
        raise
    with os.fdopen(fd, "a" if append else "w", encoding="utf-8") as fh:
        fh.write(text)


# --------------------------------------------------------------------------- python3 on Windows
# Every hook in hooks/hooks.json and every command the skills give Claude starts `python3`, on every platform: one
# interpreter name, resolved by PATH alone (Claude Code's exec-form lookup does not search the working directory).
# Claude Code offers no per-platform hook command: a command hook has one `command`, and `if` takes only a permission
# rule (code.claude.com/docs/en/hooks, "Command hook fields" and "Common fields", read 2026-12-03). The python.org
# full installer provides python.exe and py.exe but no python3, so setup names the interpreter itself: a hard link
# python3.exe beside the installed python.exe. Beside it, not elsewhere, because Python on Windows finds its standard
# library and DLL from the executable's own directory; a hard link because it needs no administrator rights or
# developer mode (a symbolic link does), takes no space and is undone by deleting it. Setup never replaces a file,
# never elevates, and never links an interpreter that lives inside the project the working directory belongs to or
# under the plugin, so no repository can choose the interpreter the hooks run. The Python install manager provides
# python3 itself.
PYTHON3_LINK = "python3.exe"
PYTHON3_NAME = "python3"
PYTHON_EXE = "python.exe"
PYTHON_LANDMARK = ("Lib", "os.py")   # a full install's standard library, beside python.exe
# What makes a directory a project for the working-directory refusal: a git checkout (.git, a directory or, in a
# worktree or submodule, a file) or Claude Code project settings (.claude). Checked from the working directory up to
# but excluding the user's home: Windows Terminal starts in %USERPROFILE%, whose .claude is Claude Code's user
# settings, and the python.org per-user install lies below it (%LOCALAPPDATA%\Programs\Python\PythonXY), so
# refusing everything under the working directory refused the standard install from a fresh terminal, and a drive
# root refused every interpreter on that drive.
PROJECT_MARKERS = (".git", ".claude")


def base_interpreter() -> str:
    """The installed interpreter this process runs on: sys._base_executable (the base python.exe when a virtual
    environment's redirector started it), else sys.executable."""
    return getattr(sys, "_base_executable", None) or sys.executable


def _norm(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def _inside(path: str, root: str) -> bool:
    try:
        return os.path.commonpath([_norm(path), _norm(root)]) == _norm(root)
    except ValueError:  # different drives, or a relative and an absolute path
        return False


def _in_windowsapps(path: str) -> bool:
    """Whether path is in a WindowsApps directory, where App Execution Aliases live (any letter case)."""
    return "windowsapps" in path.lower().replace("\\", "/").split("/")


def _samefile(a: str, b: str) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def python3_link_state(python3: Optional[str]) -> str:
    """What the python3 PATH finds is: "link" (python3.exe, the same file as the python.exe beside it), "stale"
    (python3.exe beside a python.exe that is another file: a link or copy kept after an upgrade replaced python.exe)
    or "other" (anything else, the install manager's python3 included)."""
    if not python3 or os.path.basename(python3).lower() != PYTHON3_LINK:
        return "other"
    sibling = os.path.join(os.path.dirname(python3), PYTHON_EXE)
    if not os.path.isfile(sibling):
        return "other"
    return "link" if _samefile(python3, sibling) else "stale"


def project_roots(cwd: str, home: Optional[str]) -> List[str]:
    """The projects the working directory belongs to: cwd and each ancestor holding one of PROJECT_MARKERS, nearest
    first, stopping before home (the user's home is never a project, whatever it holds) and at the file system root.
    Every one is returned, not only the nearest, so a .claude in a subdirectory of a checkout does not hide the
    checkout around it."""
    roots: List[str] = []
    stop = _norm(home) if home else None
    current = os.path.abspath(cwd)
    while True:
        if stop is not None and _norm(current) == stop:
            break
        if any(os.path.lexists(os.path.join(current, marker)) for marker in PROJECT_MARKERS):
            roots.append(current)
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return roots


def python3_link_plan(interpreter: str, path_value: str, cwd: str, plugin_root: str,
                      user_home: Optional[str] = None) -> dict:
    """Whether setup can make `python3` name this interpreter, as {"action", "source", "target", "reason"}:
    "present" (python3.exe beside it is already the same file), "link" (create it) or "refuse" (reason says why
    and what the user can do). user_home is the user's home directory (default: os.path.expanduser("~"),
    %USERPROFILE% on Windows), where the search for the working directory's project stops. Pure apart from reading
    the file system; the caller acts (make_python3_link)."""
    source = os.path.abspath(interpreter)
    user_home = os.path.expanduser("~") if user_home is None else user_home
    home = os.path.dirname(source)   # the interpreter's directory, where python3.exe goes
    target = os.path.join(home, PYTHON3_LINK)
    plan = {"action": "refuse", "source": source, "target": target, "reason": ""}

    def refuse(reason: str) -> dict:
        plan["reason"] = reason
        return plan

    if os.path.basename(source).lower() != PYTHON_EXE or not os.path.isfile(source):
        return refuse(f"{source} is not the python.exe of an installed Python")
    # The working directory counts only through the project it belongs to (PROJECT_MARKERS says why); the plugin
    # root always counts.
    projects = project_roots(cwd, user_home) if cwd else []
    excluded = [("the working directory's project", root) for root in projects] + [("the plugin", plugin_root)]
    for label, root in excluded:
        if root and _inside(home, root):
            return refuse(f"{source} lives under {label} ({root}); setup links only an installed Python, never one "
                          "a repository or the plugin provides")
    if _in_windowsapps(home):
        return refuse(f"{source} is an App Execution Alias, which cannot be linked; the Python install manager "
                      "provides python3 itself (open a new terminal after installing it)")
    if not os.path.isfile(os.path.join(home, *PYTHON_LANDMARK)):
        return refuse(f"{home} holds no standard library (Lib\\os.py), so it is a virtual environment or an "
                      "embeddable package, not an installed Python; run this with the installed interpreter "
                      "(py -3, or the python.exe the installer put on PATH)")
    # PATH read as every other search of the plugin reads it (the platform layer: one pair of quotes removed,
    # relative entries skipped as Claude Code's lookup skips them), so the directory counted here and an earlier
    # python3.exe refused here are the ones those searches reach. Without the platform layer nothing is linked.
    try:
        commands = platform_module("commands")
    except ImportError as exc:
        return refuse(f"cannot read PATH: {exc}")
    entries = [_norm(e) for e in commands.path_entries(path_value, absolute=True)[0]]
    if _norm(home) not in entries:
        return refuse(f"{home} is not on PATH, so a python3.exe there would not be found; reinstall Python with "
                      "\"Add python.exe to PATH\" (PrependPath=1), or add that directory to your user PATH, then "
                      "open a new terminal and run this again")
    position = entries.index(_norm(home))
    # Every name the plugin's own search tries for python3 (commands.candidates on Windows: each of
    # BATCH_AND_EXE_SUFFIXES), plus the bare name, which a POSIX-style shell such as Git Bash runs; first_match is the
    # walk commands.resolve makes, so a shadow found here is the one that search would reach.
    names = [PYTHON3_NAME + suffix for suffix in commands.BATCH_AND_EXE_SUFFIXES] + [PYTHON3_NAME]
    shadow = commands.first_match(names, entries[:position])
    if shadow:
        hint = (" (turn the python3 App Execution Alias off in Settings, Apps, Advanced app settings, App "
                "execution aliases)" if _in_windowsapps(os.path.dirname(shadow)) else "")
        return refuse(f"{shadow} comes earlier on PATH than {home} and would still answer to python3{hint}; "
                      "remove it from the lookup, then run this again")
    if os.path.lexists(target):
        if _samefile(target, source):
            plan.update(action="present", reason=f"{target} is already the same file as {source}")
            return plan
        return refuse(f"{target} exists and is not the same file as {source} (a copy kept after an upgrade?); setup "
                      "never replaces a file: delete it yourself and run this again")
    plan.update(action="link", reason=f"create {target} as a hard link to {source}")
    return plan


def _ps_quote(path: str) -> str:
    """A PowerShell single-quoted string: quotes doubled, nothing expanded."""
    return "'" + path.replace("'", "''") + "'"


def make_python3_link(plan: dict) -> Tuple[bool, str]:
    """Carries out a python3_link_plan: (True, what now holds) or (False, why not and what the user can do)."""
    if plan["action"] == "present":
        return True, plan["reason"]
    if plan["action"] != "link":
        return False, plan["reason"]
    source, target = plan["source"], plan["target"]
    try:
        os.link(source, target)
    except FileExistsError:
        return False, f"{target} appeared while setup was checking; run this again"
    except PermissionError:
        return False, (f"{os.path.dirname(target)} is not writable by this user (Python installed for all users), "
                       "and setup never elevates. Install Python for your user only (the installer's default "
                       "\"Install Now\"), or create the link yourself in a PowerShell started as administrator: "
                       f"New-Item -ItemType HardLink -Path {_ps_quote(target)} -Target {_ps_quote(source)}")
    except OSError as exc:
        return False, f"could not create {target}: {exc}"
    return True, (f"created {target}, a hard link to {source}; open a new terminal and a new Claude Code session. "
                  "Delete that file to undo it")


def link_python3_command(interpreter: str, plugin_root: str) -> str:
    """The command a user runs in their own terminal to create the link: hooks that cannot start block every tool
    call, so the fix never depends on them."""
    boot = os.path.join(plugin_root, "skills", "setup", "scripts", "bootstrap.py")
    return f"& {_ps_quote(interpreter)} -I {_ps_quote(boot)} --link-python3"


def python3_link_offer(path_value: Optional[str] = None, interpreter: Optional[str] = None,
                       cwd: Optional[str] = None, user_home: Optional[str] = None) -> dict:
    """python3_link_plan for the installed interpreter running this process (setup starts its scripts with py -3 or
    python when python3 does not resolve), plus "command", the line that carries it out. path_value, interpreter,
    cwd and user_home default to this process's PATH, base interpreter, working directory and home. The one entry
    point of the doctor's offer, install.py (which links rather than installs a second Python) and the bootstrap's
    --link-python3, so all three take the plugin root from this file's resolved location and give one verdict."""
    root = str(HERE.parent.parent)
    plan = python3_link_plan(interpreter or base_interpreter(),
                             os.environ.get("PATH", "") if path_value is None else path_value,
                             os.getcwd() if cwd is None else cwd, root, user_home)
    plan["command"] = link_python3_command(plan["source"], root)
    return plan


# --------------------------------------------------------------------------- sibling modules
def load_sibling(name: str, file: str, directory: Optional[Path] = None):
    """<directory>/<file> (core/deps/ by default) as module `name`, loaded by file path, adding nothing to sys.path.

    Setup's scripts run as `python3 -I`, which keeps the script's directory, PYTHONPATH and the user's
    site-packages off sys.path, so no file next to them can stand in for a standard-library module (TM-40);
    they reach the plugin's other modules only through this function and the `_load_source` bootstrap that
    loads this module the same way (doctor.py, install.py, install-ask-hook.py, session-notice.py). directory
    is for a module of the plugin outside core/deps (the notice's settings reader in core/scripts); it must be
    a resolved path. A module of that name already loaded from the same file (the tests import depslib) is
    reused.

    The module is compiled from its source: no bytecode is read or written, so no .pyc file, a planted one
    included, can stand in for it and no __pycache__ is written into the plugin's tree (the `_load_source`
    bootstrap's shape). A file that cannot be read or compiled raises as before (OSError, SyntaxError), and the
    half-run module is removed from sys.modules again, so it is never reused."""
    # here, not at the top: the SessionStart notice imports this module and stays cheap
    import importlib.machinery
    import importlib.util
    path = (HERE if directory is None else directory) / file
    loaded = sys.modules.get(name)
    if loaded is not None and Path(getattr(loaded, "__file__", "") or ".").resolve() == path:
        return loaded

    class SourceOnly(importlib.machinery.SourceFileLoader):
        def get_code(self, fullname):
            return self.source_to_code(self.get_data(self.path), self.path)

    spec = importlib.util.spec_from_loader(name, SourceOnly(name, str(path)))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return mod
