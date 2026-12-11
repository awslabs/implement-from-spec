# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""locations.py: the plugin's own directories on this host.

    state_root(create=False)       the plugin's state: POSIX <$XDG_STATE_HOME, else ~/.local/state>/implement-from-spec,
                                   Windows <LocalAppData>\\implement-from-spec
    home_state_root(create=False)  the same root located from HOME alone on POSIX (the dependency audit's, the IaC
                                   scan's and the activation records' base); the same as state_root on Windows
    plugin_state_root(create=False) $CLAUDE_PLUGIN_DATA when Claude Code sets it (it does for hooks), else state_root
    review_root(create=False)      the external reviewer's records: POSIX <$CLAUDE_PLUGIN_DATA, else
                                   $XDG_STATE_HOME, else ~/.local/state>/spec-external-review, Windows
                                   <$CLAUDE_PLUGIN_DATA, else LocalAppData>\\spec-external-review
    cache_root(create=False)       <home_state_root>/cache
    temp_root(create=False)        <home_state_root>/tmp: the parent of every private temporary directory the layer
                                   makes (tool homes, output files, scratch copies)

create=True makes the directory with owner-only protection (secure_fs.make_private_dir) and refuses one that exists but
is not private. A root named for the plugin (every one but plugin_state_root, whose directory Claude Code chooses) is
made with tighten=True: older releases created the state root's parents with os.makedirs, which gives them 0755, so on
POSIX an existing root of the user's own that no one else can write is narrowed to 0700 rather than refused, and one
that others can write is still refused (they could have put entries in it). Its contents were always made 0700 and 0600
and are checked on their own. Paths are computed from the environment when called; on Windows the base is the known
folder, never an environment variable (_windows_locations).
"""

import os

from . import implementation

_impl = implementation("locations")


def _maybe(path, create, tighten=True):
    if create:
        from . import secure_fs
        return secure_fs.make_private_dir(path, tighten=tighten)
    return path


def state_root(create=False):
    return _maybe(_impl.state_root(), create)


def home_state_root(create=False):
    return _maybe(_impl.home_state_root(), create)


def plugin_state_root(create=False):
    data = os.environ.get("CLAUDE_PLUGIN_DATA")
    return _maybe(data or _impl.state_root(), create, tighten=not data)


def review_root(create=False):
    # Under CLAUDE_PLUGIN_DATA too, the directory itself is the plugin's own spec-external-review.
    return _maybe(_impl.review_root(), create)


def cache_root(create=False):
    if create:
        home_state_root(create=True)
    return _maybe(os.path.join(_impl.home_state_root(), "cache"), create)


def temp_root(create=False):
    if create:
        home_state_root(create=True)
    return _maybe(os.path.join(_impl.home_state_root(), "tmp"), create)
