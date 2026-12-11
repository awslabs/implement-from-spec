#!/usr/bin/env python3
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""core/deps/session-notice.py — the optional SessionStart notice of the implement-from-spec plugin.

Registered in hooks/hooks.json for SessionStart (matcher `startup`). When the plugin's dependency
check (core/deps/doctor.py) has never run on this machine, or its last result had a required gap, it
prints one line of additionalContext suggesting /implement-from-spec:setup. Otherwise it prints nothing.

Cheap by design on macOS, Linux and WSL: it runs no tool and no version probe. It reads the doctor's saved result,
${XDG_STATE_HOME:-~/.local/state}/implement-from-spec/setup/doctor-last.json, resolved by
depslib.data_dir exactly as the doctor resolves it, so a doctor run from a skill's Bash command and this
hook agree with no flag ($CLAUDE_PLUGIN_DATA, which only the hook sees, is not consulted).

On native Windows it also checks the two things a hook launch there depends on, and adds a sentence for each that
fails (windows_findings): the `python3` that PATH finds is missing, a Microsoft Store placeholder (an App Execution
Alias that runs no interpreter) or does not run, so the skills' `python3 -I ...` commands would fail even though
this hook started, or it is a python3.exe that is no longer the same file as the python.exe beside it (setup's link,
kept after an upgrade replaced python.exe); each names the fix, skills/setup/scripts/bootstrap.py --link-python3 run
from the user's own terminal. When python3 does not start at all this hook does not run either (it is started as
python3), so the doctor and the setup skill's text carry that case; and the running Claude Code is older than the
release that honours the hooks' `"onFailure": "block"` (the recommended minimum of `claude` in
core/deps/dependencies.json, "Requires Claude Code v2.1.295 or later" on code.claude.com/docs/en/hooks, read
2026-12-02), so a guard hook that cannot start would not stop the tool call. No hook input field or environment
variable carries the Claude Code version, so the notice runs `claude --version`; both probes go through
core/platform (host.detect, commands.resolve, childenv.build, process.run), with fixed arguments and short time
limits, and an unknown version adds nothing.

It never blocks and never fails a session: every error ends in silence and exit 0. SessionStart cannot
block anyway (code.claude.com/docs/en/hooks, "SessionStart": exit 2 only shows stderr to the user).

Opt-out: the plugin option `setup_session_notice` (userConfig in .claude-plugin/plugin.json, default
on), resolved like core/scripts/spec-external-review.py resolves its settings: the environment,
IMPLEMENT_FROM_SPEC_SETUP_SESSION_NOTICE, then EVAL_IMPLEMENT_FROM_SPEC_SETUP_SESSION_NOTICE, then
CLAUDE_PLUGIN_OPTION_SETUP_SESSION_NOTICE (what Claude Code exports to plugin hooks); then the saved
plugin options (pluginConfigs in the managed or user settings file); then the default, on. false, 0,
no and off turn it off.

Output (code.claude.com/docs/en/hooks, SessionStart "JSON Output Format", read 2026-10-16):
  {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "<one line>"}}

Usage (Claude Code runs it as hooks/hooks.json does, in isolated mode; by hand for a check):
  python3 -I <plugin-root>/core/deps/session-notice.py

Python 3.9 compatible, standard library only.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent


def _load_source(name, path):
    """The module at path (resolved) as `name`, compiled from its source: no bytecode is read or written, so no .pyc
    file can stand in for it and no __pycache__ is written into the plugin's tree. Setup's scripts run as
    `python3 -I`, which keeps their directory off sys.path, and nothing is added back (TM-40). The one hand-written
    loader of doctor.py, install.py, install-ask-hook.py and session-notice.py, identical in all four: it loads
    depslib.py (and, in the ask hook, install_triggers.py and core/gate/ifs_paths.py), and depslib.load_sibling
    loads the rest. A module of that name already loaded from the same file is reused; one that cannot be read or
    compiled raises as before and is removed from sys.modules again."""
    loaded = sys.modules.get(name)
    if loaded is not None and Path(getattr(loaded, "__file__", "") or ".").resolve() == path:
        return loaded
    try:
        import _frozen_importlib as bootstrap
        import _frozen_importlib_external as external
    except ImportError:
        import importlib._bootstrap as bootstrap
        import importlib._bootstrap_external as external

    class SourceOnly(external.SourceFileLoader):
        def get_code(self, fullname):
            return self.source_to_code(self.get_data(self.path), self.path)

    spec = bootstrap.spec_from_loader(name, SourceOnly(name, str(path)))
    mod = sys.modules[name] = bootstrap.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return mod


dl = _load_source("depslib", HERE / "depslib.py")

KEY = "setup_session_notice"
DEFAULT_ON = True
OFF_VALUES = ("false", "0", "no", "off")
ON_VALUES = ("true", "1", "yes", "on")
SETTINGS_SCRIPT = HERE.parent / "scripts" / "spec-external-review.py"
SETUP_COMMAND = "/implement-from-spec:setup"
WINDOWS = sys.platform == "win32"
# The python3 fix the Windows findings name: run from the user's own terminal with an interpreter that starts.
BOOTSTRAP = str(HERE.parent.parent / "skills" / "setup" / "scripts" / "bootstrap.py")
# `claude --version`: bounded so the notice stays inside the SessionStart timeout in hooks/hooks.json (the python3
# probe in core/platform/host.py has its own ten-second limit).
CLAUDE_PROBE_SECONDS = 5
CLAUDE_PROBE_OUTPUT = 4096
# The first dotted triple of the first line: distributions of Claude Code print different suffixes after it.
VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def _settings_module():
    """core/scripts/spec-external-review.py, imported for its settings readers (no side effects on import),
    through depslib.load_sibling: compiled from its source (no bytecode read or written), loaded once per process,
    and removed from sys.modules again when its code fails. enabled() turns any failure into the default."""
    return dl.load_sibling("spec_external_review_settings", SETTINGS_SCRIPT.name, directory=SETTINGS_SCRIPT.parent)


def _as_bool(value: object) -> Optional[bool]:
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in OFF_VALUES:
        return False
    if text in ON_VALUES:
        return True
    return None


def enabled(environ: Dict[str, str]) -> Tuple[bool, str]:
    """(on or off, where the value came from). An unrecognised value keeps the default."""
    mod = None
    try:
        mod = _settings_module()
        prefixes = (mod.ENV_PREFIX, mod.EVAL_ENV_PREFIX, mod.PLUGIN_OPTION_PREFIX)
    except Exception:  # noqa: BLE001 - a broken settings reader never breaks a session start
        prefixes = ("IMPLEMENT_FROM_SPEC_", "EVAL_IMPLEMENT_FROM_SPEC_", "CLAUDE_PLUGIN_OPTION_")
    for prefix in prefixes:
        var = prefix + KEY.upper()
        if environ.get(var, "").strip():
            value = _as_bool(environ[var])
            return (DEFAULT_ON, f"default ({var} is not a boolean)") if value is None else (value, var)
    if mod is not None:
        try:
            saved = mod.saved_options(mod.Config())
        except Exception:  # noqa: BLE001 - unreadable saved options fall back to the default, never break a session start
            saved = None
        if saved and str(saved[0].get(KEY, "")).strip():
            value = _as_bool(saved[0][KEY])
            if value is not None:
                return value, saved[1]
    return DEFAULT_ON, "default"


def last_result(system: dl.System) -> Optional[dict]:
    """The doctor's saved result; None when the doctor has never run (or left nothing readable)."""
    try:
        data = json.loads(dl.doctor_cache_path(system).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and isinstance(data.get("at"), str) else None


def message(result: Optional[dict]) -> Optional[str]:
    if result is None:
        return (f"implement-from-spec: its dependency check has never run on this machine. If the user starts "
                f"one of its skills, mention once that {SETUP_COMMAND} checks and installs the tools the skills "
                "need (it installs nothing without their approval)")
    gaps = [g for g in result.get("required_gaps") or [] if isinstance(g, str)]
    if not gaps and result.get("exit", 0) == 0:
        return None
    stacks = ", ".join(s for s in result.get("stacks") or [] if isinstance(s, str)) or "unknown"
    found = ", ".join(gaps) if gaps else "a problem (exit code " + str(result.get("exit")) + ")"
    return (f"implement-from-spec: its last dependency check ({result['at'][:10]}, stacks: {stacks}) found "
            f"required tools missing, too old, unsupported or unusable: {found}. If the user starts one of its skills, "
            f"mention once that {SETUP_COMMAND} can install them (only with their approval)")


def _platform(concern: Optional[str] = None):
    """core/platform, or its public module `concern`, through depslib (platform_layer, platform_module), so this hook
    and setup's other scripts load the layer with the one loader the whole plugin uses (core/platform/_loader.py).
    Only native Windows needs it here."""
    return dl.platform_module(concern) if concern else dl.platform_layer()


def onfailure_minimum() -> Optional[Tuple[int, int, int]]:
    """The Claude Code release that honours onFailure: the recommended minimum of `claude` in dependencies.json."""
    try:
        text = dl.load_manifest()["dependencies"]["claude"]["minimum"]["recommended"]["version"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return parse_version(text)


def parse_version(text: object) -> Optional[Tuple[int, int, int]]:
    if not isinstance(text, str):
        return None
    lines = text.strip().splitlines()
    match = VERSION_RE.search(lines[0]) if lines else None
    return tuple(int(g) for g in match.groups()) if match else None  # type: ignore[return-value]


def claude_version(environ: Dict[str, str]) -> Optional[Tuple[int, int, int]]:
    """The running Claude Code's version from `claude --version`, or None when it cannot be told (claude_probe)."""
    return claude_probe(environ)[0]


# The name the probe's leftover warning gives the program (process.leftover_warning).
PROBE_TOOL = "claude (the `claude --version` probe)"


def claude_probe(environ: Dict[str, str]) -> Tuple[Optional[Tuple[int, int, int]], Optional[str]]:
    """(version, warning) of `claude --version`: the version or None when it cannot be told, and the warning
    sentence for what the run's teardown could not end or check (process.Outcome.leftover, worded by
    process.leftover_warning under the name PROBE_TOOL) or None. The executable is resolved through PATH's
    absolute entries outside the working directory and the project, and accepted only when ownership.trusted_file
    accepts it (commands.resolve); the child gets a minimal environment and a time limit. A warning is returned
    whatever the version, so the notice reports it even when the probe told nothing."""
    commands, childenv, locations, process = (_platform(m) for m in ("commands", "childenv", "locations", "process"))
    dirs = commands.path_entries(environ.get("PATH", ""))[0]  # unquoted, absolute entries only
    cwd = os.getcwd()
    try:
        tool = commands.resolve("claude", dirs, repo=environ.get("CLAUDE_PROJECT_DIR") or None, cwd=cwd)
        temp = locations.temp_root(create=True)
        # A Claude Code installed with npm is a batch wrapper that needs node from PATH; the same absolute entries.
        env = childenv.build("claude", dirs, temp, home=environ.get("USERPROFILE") or None)
        outcome = process.run(commands.argv(tool, ["--version"]), cwd=temp, env=env, timeout=CLAUDE_PROBE_SECONDS,
                              output_limit=CLAUDE_PROBE_OUTPUT)
    except (OSError, ValueError):
        return None, None
    warning = process.leftover_warning(PROBE_TOOL, outcome)
    if outcome.status != "exited" or outcome.returncode != 0:
        return None, warning
    return parse_version(outcome.stdout.decode("utf-8", "replace")), warning


def windows_facts(environ: Dict[str, str]) -> dict:
    """What windows_findings judges, probed on this host: the python3 PATH finds and the Claude Code version."""
    host = _platform("host").detect(probe_python=True)
    version, warning = claude_probe(environ)
    return {"python3": host.python3, "python3_status": host.python3_status,
            "python3_link_state": dl.python3_link_state(host.python3), "claude": version,
            "claude_warning": warning, "minimum": onfailure_minimum()}


def _dotted(version: Tuple[int, ...]) -> str:
    return ".".join(str(n) for n in version)


def windows_findings(facts: dict) -> List[str]:
    """Sentences for the Windows launch problems in facts (pure; windows_facts gives the facts). An unknown status or
    version adds nothing: the notice reports what it saw, never a guess."""
    out = []
    status, path = facts.get("python3_status"), facts.get("python3")
    # The fix runs from the user's own terminal: with python3 unusable, the hooks that would run it cannot start.
    # A PowerShell single-quoted path: inside double quotes a `$` or backtick in the plugin's directory would expand.
    fix = (f"to fix it, the user runs, in their own PowerShell: py -3 -I {dl._ps_quote(BOOTSTRAP)} --link-python3 "
           "(the README's Windows section)")
    if status == "missing":
        out.append("implement-from-spec on Windows: no python3 is on PATH, so the plugin's scripts cannot start; tell "
                   f"the user the plugin needs a python3 that runs a supported Python; {fix}")
    elif status == "store-placeholder":
        out.append(f"implement-from-spec on Windows: the python3 on PATH ({path}) is the Microsoft Store placeholder, "
                   "not an interpreter, so the plugin's scripts cannot start; tell the user the plugin needs a "
                   f"python3 that runs a supported Python; {fix}")
    elif status == "broken":
        out.append(f"implement-from-spec on Windows: the python3 on PATH ({path}) does not run, so the plugin's "
                   f"scripts cannot start; tell the user; {fix}")
    elif facts.get("python3_link_state") == "stale":
        out.append(f"implement-from-spec on Windows: the python3 on PATH ({path}) is not the same file as the "
                   "python.exe beside it (kept after an upgrade replaced python.exe?); tell the user to delete it "
                   f"and create it again: {fix}")
    running, minimum = facts.get("claude"), facts.get("minimum")
    if running and minimum and tuple(running) < tuple(minimum):
        out.append(f"implement-from-spec on Windows: Claude Code {_dotted(running)} is older than "
                   f"{_dotted(minimum)}, the first release that honours the hooks' onFailure setting, so a guard "
                   "hook that cannot start does not stop the tool call; tell the user to update Claude Code")
    if facts.get("claude_warning"):
        # A warning, never a launch problem of its own: the probe's result above stands as it is.
        warning = " ".join(str(facts["claude_warning"]).split())  # one line of additionalContext
        out.append(f"implement-from-spec on Windows: warning: {warning}; tell the user")
    return out


def notice_text(result: Optional[dict], findings: List[str]) -> Optional[str]:
    """The one line of additionalContext: the setup suggestion, then the Windows findings; None when both are empty."""
    parts = [m for m in [message(result)] + list(findings) if m]
    return ". ".join(p.rstrip(".") for p in parts) if parts else None


def main(environ: Optional[Dict[str, str]] = None, out=None) -> int:
    out = out or sys.stdout
    try:
        env = dict(os.environ if environ is None else environ)
        on, _source = enabled(env)
        if not on:
            return 0
        findings = []
        if WINDOWS:
            try:
                findings = windows_findings(windows_facts(env))
            except Exception:  # noqa: BLE001 - a failed probe drops the findings, never the setup suggestion
                findings = []
        text = notice_text(last_result(dl.System(env)), findings)
        if text:
            out.write(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart",
                                                         "additionalContext": text}}) + "\n")
    except Exception:  # noqa: BLE001 - the notice is optional; silence beats a broken session start
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
