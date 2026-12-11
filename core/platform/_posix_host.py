# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""_posix_host.py: the POSIX facts of host.py. WSL is read from the kernel's own release string
(/proc/sys/kernel/osrelease holds "microsoft" on a WSL kernel), not from WSL_DISTRO_NAME, which a repository's
settings could set."""

import os
import sys

from . import host

ARCH_NAMES = {"x86_64": "x64", "amd64": "x64", "arm64": "arm64", "aarch64": "arm64"}


def is_wsl(osrelease_path="/proc/sys/kernel/osrelease"):
    if not sys.platform.startswith("linux"):
        return False
    try:
        with open(osrelease_path, encoding="ascii", errors="replace") as fh:
            return "microsoft" in fh.read(256).lower()
    except OSError:
        return False


def facts():
    uname = os.uname()
    system = "macos" if sys.platform == "darwin" else "linux" if sys.platform.startswith("linux") else sys.platform
    python3 = host.find_on_path("python3", os.environ.get("PATH", ""))
    return {"system": system, "version": uname.release, "build": None,
            "arch": ARCH_NAMES.get(uname.machine.lower(), uname.machine), "wsl": is_wsl(), "powershell": (),
            "git_bash": None, "python3": python3, "python3_alias": False}
