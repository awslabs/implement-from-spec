# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""_posix_childenv.py: the POSIX minimal environment, the `env -i` allowlist the skills and the IaC scan use:
PATH (the tool's directories, then /usr/bin and /bin), TMPDIR, and HOME when the tool needs one. Pure: it reads
nothing from the system."""

SYSTEM_DIRS = ("/usr/bin", "/bin")


def base(tool_dirs, temp_dir, home=None):
    env = {"PATH": ":".join(dict.fromkeys(list(tool_dirs) + list(SYSTEM_DIRS))), "TMPDIR": temp_dir}
    if home is not None:
        env["HOME"] = home
    return env
