#!/usr/bin/env python3
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""core/deps/doctor.py — reports the binary dependencies the plugin's skills need. Never installs.

Detects the platform and the package managers present, then checks each dependency the chosen stacks
need: present, missing, too old or unsupported (at or above a dependency's exclusive maximum, for a consumer
that accepts only the releases it was tested against), with the version found, the supported range and where
its bounds come from, and for every gap the recipe setup would offer. A version at or above the minimum but below a
dependency's recommended version is reported as a warning and does not change the exit code. Project-local tools (./mvnw, ./gradlew,
node_modules/.bin/cdk) are reported and preferred; nothing is ever installed into a project.

Reads only: PATH, the version output of each tool, /etc/os-release, /proc/version and the project's
cdk.json, pom.xml and build.gradle(.kts). On native Windows it also reports the host as the platform layer
(core/platform/host.py) sees it: the Windows version and build, the architecture, the PowerShell editions
installed, Git Bash, and whether python3 is a working interpreter, the Microsoft Store placeholder or missing;
and the LongPathsEnabled machine setting, which setup reports and never changes. WSL is Linux here and takes
the Linux path. Writes one file: its result summary,
<data>/setup/doctor-last.json (the stacks checked, the required gaps, the time), which the optional
SessionStart notice (session-notice.py) reads instead of probing tools; --no-cache skips it.

Usage:
  python3 -I <plugin-root>/core/deps/doctor.py --stack cdk --json
  python3 -I <plugin-root>/core/deps/doctor.py --stack all
  python3 -I <plugin-root>/core/deps/doctor.py --stack java --project ~/src/service --java-major 25

Warnings: when a detect command's process teardown could not end or check every process of its run
(Windows; POSIX reports none; core/platform/process.py), the text report has a "Warning: ..." line
before the final status line and the JSON result a top-level "warnings" list (empty otherwise); each
is also written to standard error as it happens (depslib.System.warn). A warning changes no status or
exit code.

Exit codes: 0 every required dependency is present; 69 a required dependency is missing, too old,
unsupported or unusable; 2 invalid arguments; 1 the manifest is invalid.

Python 3.9 compatible, standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional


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


dl = _load_source("depslib", Path(__file__).resolve().parent / "depslib.py")

GAP_STATUSES = ("missing", "too-old", "unsupported", "unusable")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="doctor.py", allow_abbrev=False,
                                 description="Report the binary dependencies of the implement-from-spec skills; installs nothing.")
    ap.add_argument("--stack", action="append", choices=list(dl.STACKS) + ["all"],
                    help="stack to check (repeatable); default all")
    ap.add_argument("--project", default=".", help="project directory to read for wrappers and CDK app language (default: the current directory)")
    ap.add_argument("--review-auth", choices=dl.REVIEW_AUTH, default="off",
                    help="external reviewer authentication: off (default, the reviewer is off by default) needs nothing, aws-profile needs the AWS CLI, api-key needs curl and jq")
    ap.add_argument("--if", dest="conditions", action="append", default=[], metavar="CONDITION",
                    help="force a condition: cdk-java, cdk-python, build-maven, build-gradle")
    ap.add_argument("--java-major", default="21", choices=["17", "21", "25"], help="the Corretto major version setup offers")
    ap.add_argument("--data-dir", default="", help="override the state directory (default: ${XDG_STATE_HOME:-~/.local/state}/implement-from-spec, the only place the session notice reads)")
    ap.add_argument("--json", action="store_true", help="print one JSON object")
    ap.add_argument("--quiet", action="store_true", help="print one line, only when a required dependency is missing")
    ap.add_argument("--no-cache", action="store_true",
                    help=f"do not save the result summary to <data>/setup/{dl.DOCTOR_CACHE} (the session notice reads it)")
    return ap


def write_cache(setup: Path, res: dict, args: argparse.Namespace) -> None:
    """Saves the result summary for the SessionStart notice. Best effort: a read-only or missing data
    directory never changes the doctor's output or exit code."""
    record = {"schema": 1, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "exit": res["exit"], "stacks": res["stacks"], "review_auth": args.review_auth,
              "platform": res["platform"]["name"], "required_gaps": res["summary"]["required_gaps"],
              "too_old": res["summary"]["too_old"], "unsupported": res["summary"]["unsupported"],
              "optional_missing": res["summary"]["optional_missing"]}
    try:
        dl.private_dir(setup)
        tmp = setup / f".{dl.DOCTOR_CACHE}.{os.getpid()}.tmp"
        dl.write_private(tmp, json.dumps(record, indent=2, sort_keys=True) + "\n")
        os.replace(tmp, setup / dl.DOCTOR_CACHE)
    except OSError:
        pass


def report(system: dl.System, args: argparse.Namespace, manifest: dict) -> dict:
    project = Path(args.project).expanduser().resolve() if args.project else None
    if project is not None and not project.is_dir():
        project = None
    plat = dl.detect_platform(system.facts())
    host = windows_host(system) if plat["os"] == "windows" else None
    conds = dl.active_conditions(args, project)
    ev = dl.evaluate(manifest, system, args.stack or ["all"], conds, project)
    setup = dl.data_dir(args.data_dir, system)
    rows = ev["rows"]
    out_rows = []
    for name in sorted(rows, key=lambda n: (_rank(rows[n]["level"]), n)):
        row = dict(rows[name])
        if row["level"] == "prerequisite":
            continue
        row["offer"] = None
        if host is not None and name == "python3":
            python3_on_windows(row, host)
        if row["status"] in GAP_STATUSES:
            row["offer"] = offer(manifest, name, row, plat, rows, system, setup, args.java_major)
        if host is not None and name == "python3" and row["status"] in GAP_STATUSES:
            link = host.get("python3_link") or {}
            if link.get("action") in ("link", "present"):
                # A Python is installed but answers only to python or py: link it rather than install another.
                row["offer"] = {"action": "link-python3", "text": (
                    "every hook and skill command starts python3; make it name the installed Python by running, "
                    f"in your own PowerShell (not through Claude Code): {link['command']}")}
        out_rows.append(row)
    required_gaps = [r["name"] for r in out_rows if r["level"] == "required" and r["status"] in GAP_STATUSES]
    on_path = set(system.path.split(os.pathsep))
    path_hint = [d for d in dl.extra_bin_dirs(manifest, system) if d not in on_path]
    result = {
        "platform": plat,
        "package_managers": dl.package_managers(system),
        "stacks": ev["stacks"], "conditions": ev["conditions"],
        "project": str(project) if project else None,
        "dependencies": out_rows,
        "summary": {
            "required_gaps": required_gaps,
            "too_old": [r["name"] for r in out_rows if r["status"] == "too-old"],
            "unsupported": [r["name"] for r in out_rows if r["status"] == "unsupported"],
            "below_recommended": [r["name"] for r in out_rows if r.get("warnings")],
            "optional_missing": [r["name"] for r in out_rows if r["level"] != "required" and r["status"] in GAP_STATUSES],
            "project_local": [r["name"] for r in out_rows if r["status"] == "project-local"],
        },
        "dirs_not_on_path": path_hint,
        # What a Windows run's process teardown could not end or check (process.Outcome.leftover, module docstring):
        # system.leftovers already holds each one, worded by process.leftover_warning, for every detect command run
        # above; POSIX never adds one. A Warning: line for each precedes the final status line in print_text; it
        # changes no status or exit code.
        "warnings": list(system.leftovers),
        "exit": dl.EX_UNAVAILABLE if required_gaps else 0,
    }
    if host is not None:
        result["host"] = host
    return result


def windows_host(system: dl.System) -> dict:
    """The Windows facts the doctor reports, as a JSON-ready object. A host the platform layer cannot read is
    reported as unknown, never guessed; the dependency checks still run."""
    facts: dict = {}
    try:
        h = system.host_facts()
        facts = {"version": h.version, "build": h.build, "arch": h.arch,
                 "powershell": [{"edition": e, "path": p} for e, p in h.powershell],
                 "git_bash": h.git_bash, "python3": h.python3, "python3_alias": h.python3_alias,
                 "python3_version": h.python3_version, "python3_status": h.python3_status,
                 "python3_link_state": dl.python3_link_state(h.python3)}
    except (OSError, AttributeError, ValueError) as exc:
        facts = {"error": f"host facts unavailable: {exc}"}
    if facts.get("python3_status") in ("missing", "store-placeholder", "broken"):
        facts["python3_link"] = dl.python3_link_offer(system.path)
    facts.update(system.windows_settings())
    return facts


def python3_on_windows(row: dict, host: dict) -> None:
    """python3 on Windows, which every hook and skill command starts. The Microsoft Store placeholder answers to
    python3 but runs no interpreter: a gap, told apart by running it (core/platform/host.py), not by its location.
    When python3 does not resolve to a working interpreter and host["python3_link"] says setup cannot link it, the
    note says why (report() turns a linkable one into the row's offer). A python3.exe beside
    a python.exe that is another file (kept after an upgrade replaced python.exe) is a warning."""
    status = host.get("python3_status")
    if status == "store-placeholder":
        row.update(status="missing", path=None, version=None)
        row["notes"].append(f"{host.get('python3')} is the Microsoft Store placeholder (an App Execution Alias that "
                            "runs no interpreter); install Python and turn the python3 alias off or put the real "
                            "interpreter first on PATH")
    link = host.get("python3_link")
    if link and status in ("missing", "store-placeholder", "broken"):
        if link["action"] not in ("link", "present"):
            row["notes"].append(f"every hook and skill command starts python3, and setup cannot link it: "
                                f"{link['reason']}")
    if host.get("python3_link_state") == "stale":
        row.setdefault("warnings", []).append(
            f"{host.get('python3')} is not the same file as the python.exe beside it (kept after an upgrade "
            "replaced python.exe?); delete it and create it again with bootstrap.py --link-python3")


def _rank(level: str) -> int:
    return {"required": 0, "alternative": 1, "optional": 2, "conditional": 3}.get(level, 4)


def offer(manifest: dict, name: str, row: dict, plat: dict, rows: dict, system: dl.System,
          setup: Path, java_major: str) -> dict:
    if row["status"] == "too-old":
        return {"action": "not-replaced",
                "text": f"{name} {row['version']} at {row['path']} is older than {row['minimum']}; setup never "
                        "replaces or downgrades an existing install. Upgrade it through the channel that installed it"}
    if row["status"] == "unsupported":
        span = dl.supported_range(row["minimum"], row["maximum_exclusive"])
        return {"action": "not-replaced",
                "text": f"{name} {row['version']} at {row['path']} is outside the supported range {span}; setup "
                        "never replaces or downgrades an existing install. Install a release of that range through "
                        "the channel that installed it"}
    if row["status"] == "unusable":
        return {"action": "not-replaced",
                "text": f"{row['path']} is on PATH but does not run; fix or remove it, then run the doctor again"}
    recipe, prereqs, reason = dl.choose_recipe(manifest, name, plat, rows, system)
    if recipe is None:
        return {"action": "blocked", "text": reason}
    variables = dl.platform_variables(plat, system, str(dl.staging_root(setup) / name), java_major)
    plan = dl.expand_recipe(manifest, name, recipe, variables)
    return {"action": "install", "recipe": plan["recipe"], "label": plan["label"], "admin": plan["admin"],
            "scope": plan["scope"], "source": plan["source"], "integrity": plan["integrity"]["detail"],
            "prerequisites": prereqs, "commands": [dl.describe_step(s) for s in plan["steps"]]}


def print_text(res: dict) -> None:
    plat = res["platform"]
    wsl = " (WSL2)" if plat.get("wsl") else ""
    print(f"platform: {plat['name']}{wsl}, {plat['arch']}")
    if res.get("host"):
        for line in host_lines(res["host"]):
            print(line)
    pms = ", ".join(sorted(res["package_managers"])) or "none found"
    print(f"package managers: {pms}")
    print(f"stacks: {', '.join(res['stacks'])}" + (f"; conditions: {', '.join(res['conditions'])}" if res["conditions"] else ""))
    print()
    for r in res["dependencies"]:
        ver = r["version"] or ""
        span = dl.supported_range(r["minimum"], r.get("maximum_exclusive"))
        need = f" (needs {span})" if span else ""
        where = f" {r['path']}" if r["path"] else ""
        print(f"{r['status']:<16}{r['name']:<24}{r['level']:<12}{ver}{need}{where}")
        for note in r["notes"]:
            print(f"{'':16}  {note}")
        for warning in r.get("warnings", []):
            print(f"{'':16}  warning: {r['name']} {ver}: {warning}")
        off = r.get("offer")
        if off:
            if off["action"] == "install":
                adm = "needs admin" if off["admin"] else "no admin"
                print(f"{'':16}  offer: {off['recipe']} [{off['label']}, {off['scope']} scope, {adm}] {off['source']}")
                if off["prerequisites"]:
                    print(f"{'':16}  first: {', '.join(off['prerequisites'])}")
                for c in off["commands"]:
                    print(f"{'':16}    {c}")
            else:
                print(f"{'':16}  {off['text']}")
    s = res["summary"]
    print()
    for warning in res.get("warnings", []):
        print(f"Warning: {warning}")
    if s["required_gaps"]:
        print(f"required gaps: {', '.join(s['required_gaps'])}")
    else:
        print("every required dependency is present")
    if s["optional_missing"]:
        print(f"optional or alternative, missing: {', '.join(s['optional_missing'])}")
    if res["dirs_not_on_path"]:
        print(f"not on PATH (setup installs here): {', '.join(res['dirs_not_on_path'])}")


def host_lines(host: dict) -> List[str]:
    if host.get("error"):
        lines = [host["error"]]
    else:
        build = f" (build {host['build']})" if host.get("build") else ""
        shells = ", ".join(f"{s['edition']} {s['path']}" for s in host.get("powershell", [])) or "none found"
        py = host.get("python3_status")
        py_text = {"working": f"{host.get('python3')} ({host.get('python3_version')})",
                   "store-placeholder": f"{host.get('python3')} is the Microsoft Store placeholder, not an interpreter",
                   "broken": f"{host.get('python3')} does not run",
                   "missing": "not on PATH"}.get(py, f"{host.get('python3')} ({py})")
        lines = [f"windows: {host.get('version')}{build}, {host.get('arch')}",
                 f"powershell: {shells}",
                 f"git bash: {host.get('git_bash') or 'not found'}",
                 f"python3: {py_text}"]
    if "long_paths_enabled" in host:
        state = {True: "enabled", False: "disabled", None: "unknown"}[host["long_paths_enabled"]]
        lines.append(f"long paths (LongPathsEnabled): {state}; reported, never changed by setup")
    return lines


def main(argv: Optional[List[str]] = None, system: Optional[dl.System] = None,
         manifest: Optional[dict] = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    manifest = manifest if manifest is not None else dl.load_manifest()
    errors = dl.validate_manifest(manifest)
    if errors:
        print("doctor.py: dependencies.json is invalid:\n  " + "\n  ".join(errors), file=sys.stderr)
        return 1
    system = system or dl.System()
    res = report(system, args, manifest)
    if not args.no_cache:
        write_cache(dl.data_dir(args.data_dir, system), res, args)
    if args.json:
        print(json.dumps(res, indent=2))
    elif args.quiet:
        if res["summary"]["required_gaps"]:
            print(f"implement-from-spec: missing {', '.join(res['summary']['required_gaps'])}; run /implement-from-spec:setup")
    else:
        print_text(res)
    return res["exit"]


if __name__ == "__main__":
    sys.exit(main())
