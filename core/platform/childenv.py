# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""childenv.py: the minimal environment a tool child starts with, built from nothing (the `env -i` of the skills).

    build(tool, tool_dirs, temp_dir, home=None, extra=None)
        the environment for `tool`: the host's base (POSIX PATH, TMPDIR and HOME; Windows SystemRoot, SystemDrive,
        ComSpec, PATHEXT, PATH, TEMP, TMP and the home variables), the tool's fixed variables (TOOL_VARIABLES),
        then `extra` (the run's own values, such as TF_CLI_CONFIG_FILE or a proxy after the user's yes).
        Nothing is inherited from the parent, so no TF_*, CKV_*, PYTHONPATH or credential variable reaches the
        child unless a caller names it in extra. Refused for a tool directory, temp directory or home that is not
        an absolute path or holds NUL, a tool directory holding the PATH separator (";" on Windows, ":" on POSIX:
        joined into PATH it would read as two entries, the second possibly relative, and the emitted PATH would no
        longer name the directory that was checked), a name that is empty or holds "=" or NUL, a value that is not
        a string or holds NUL, an extra name that would replace a base variable, and two extra names that are the
        same variable (both compared without case on Windows, where variable names are case-insensitive, so the
        mapping cannot show one value while the child reads another). tool_dirs may be any iterable; it is read
        once. The finished environment is checked again as a whole before it is returned

TOOL_VARIABLES are the stack rules' fixed settings: Terraform's CHECKPOINT_DISABLE=1 (no version check call), and
Checkov's three (no package update check, no external module download, no module source prefix allowed).
"""

import os

from . import WINDOWS, Refused, implementation

_impl = implementation("childenv")

TOOL_VARIABLES = {
    "terraform": {"CHECKPOINT_DISABLE": "1"},
    "checkov": {"CKV_SKIP_PACKAGE_UPDATE_CHECK": "true", "DOWNLOAD_EXTERNAL_MODULES": "false",
                "CHECKOV_TERRAFORM_ALLOWED_MODULE_PREFIXES": "none"},
}


def _key(name):
    return name.upper() if WINDOWS else name


def merge(env, more, protected):
    """env with more added; Refused for a bad name or value or one that replaces a key of protected."""
    out = dict(env)
    taken = {_key(k) for k in protected}
    given = {}
    for name, value in (more or {}).items():
        _check_entry(name, value)
        if _key(name) in taken:
            raise Refused(f"{name} is part of the minimal environment and cannot be replaced")
        if _key(name) in given:
            raise Refused(f"{given[_key(name)]} and {name} are the same environment variable on this host")
        given[_key(name)] = name
        out[name] = value
    return out


def _check_entry(name, value):
    if not isinstance(name, str) or not name or "=" in name or "\0" in name:
        raise Refused(f"{name!r} is not a valid environment variable name")
    if not isinstance(value, str) or "\0" in value:
        raise Refused(f"the value of {name} is not a string without NUL")


def _check_directory(directory, tool_dir):
    if not isinstance(directory, str) or "\0" in directory or not os.path.isabs(directory):
        raise Refused(f"{directory!r} is not an absolute directory without NUL")
    separator = ";" if WINDOWS else ":"
    if tool_dir and separator in directory:
        raise Refused(f"{directory!r} holds {separator!r}, the PATH separator, so PATH could not name it as one entry")


def build(tool, tool_dirs, temp_dir, home=None, extra=None):
    tool_dirs = list(tool_dirs)  # read once: an iterator would be empty by the time the base is built
    for directory in tool_dirs:
        _check_directory(directory, True)
    for directory in [temp_dir] + ([home] if home is not None else []):
        _check_directory(directory, False)
    env = _impl.base(tool_dirs, temp_dir, home)
    env = merge(env, TOOL_VARIABLES.get(tool, {}), env)
    env = merge(env, extra, env)
    for name, value in env.items():
        _check_entry(name, value)
    return env
