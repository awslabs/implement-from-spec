# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""_posix_locations.py: the POSIX implementation of locations.py, the plugin's existing XDG and HOME layout.

    state_root()       <$XDG_STATE_HOME, else ~/.local/state>/implement-from-spec
    home_state_root()  ~/.local/state/implement-from-spec from HOME alone
    review_root()      <$CLAUDE_PLUGIN_DATA, else $XDG_STATE_HOME, else ~/.local/state>/spec-external-review
"""

import os


def _xdg_state():
    return os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")


def state_root():
    return os.path.join(_xdg_state(), "implement-from-spec")


def home_state_root():
    return os.path.join(os.path.expanduser("~"), ".local", "state", "implement-from-spec")


def review_root():
    return os.path.join(os.environ.get("CLAUDE_PLUGIN_DATA") or _xdg_state(), "spec-external-review")
