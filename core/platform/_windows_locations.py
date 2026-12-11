# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""_windows_locations.py: the Windows implementation of locations.py, under the user's local application data.

The base is FOLDERID_LocalAppData as SHGetKnownFolderPath returns it, not the LOCALAPPDATA variable, so no
environment variable a repository's settings could set moves the plugin's state. Every root is the same on Windows
whether a POSIX caller would have read XDG_STATE_HOME or HOME: neither exists there. A folder that cannot be resolved
raises Refused (local_app_data).

    state_root()       <LocalAppData>\\implement-from-spec
    home_state_root()  the same
    review_root()      $CLAUDE_PLUGIN_DATA\\spec-external-review when Claude Code sets it, else
                       <LocalAppData>\\spec-external-review
"""

import os

from . import Refused
from . import _win32 as w


def local_app_data():
    """The LocalAppData known folder. Windows derives it from the user's profile, so a profile whose folder does not
    exist (USERPROFILE naming an empty directory, a profile not loaded) cannot be resolved: that is a Refused with
    the reason, which callers report as a readable refusal like any other, never a crash."""
    try:
        return w.known_folder(w.FOLDERID_LocalAppData)
    except OSError as exc:
        raise Refused(f"the local application data folder, where the plugin keeps its state, cannot be resolved: "
                      f"{exc}") from exc


def state_root():
    return os.path.join(local_app_data(), "implement-from-spec")


home_state_root = state_root


def review_root():
    return os.path.join(os.environ.get("CLAUDE_PLUGIN_DATA") or local_app_data(), "spec-external-review")
