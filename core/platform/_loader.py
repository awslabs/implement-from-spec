# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""core/platform/_loader.py: the one loader of the plugin's platform layer, the core.platform package.

Owner: the implement-from-spec plugin. Standard library only (Python 3.9+). It imports only os and sys, both loaded
at interpreter start-up, so a hook can load it without paying for any other module.

It sits in the package's directory, so every copy of the layer carries it, but it is not a module of the package:
it loads the package and so cannot be imported through it. The package never imports it, and _PlatformFinder
refuses the name core.platform._loader. Every module of the plugin that needs the layer reaches it through load()
below: the gate, the dispatcher and the isolation hook through core/gate/ifs_paths.py, the scripts under
core/scripts/ and setup's core/deps/depslib.py directly. None of them can import this file by name: the plugin's
scripts run as `python3 -I`, which keeps their directory off sys.path, and core/ itself must never be on sys.path
(its platform/ would shadow the standard library's platform module). Each of those modules therefore holds the same
short `_platform_loader(platform_dir)` function, which compiles this file from its source and registers it as
ifs_platform_loader, once per process; the tests check that the copies are identical.

The contract:
    load(concern=None)  the package, or its public module `concern` ("locking", "secure_fs", ...)

    - One name. The package is registered in sys.modules as core.platform, its documented import name, by every
      caller, so a process that runs several of the plugin's modules (the dispatcher running the gate and the
      setup ask hook, a script and its siblings) holds one copy of the layer and one set of its locks and caches
    - No bytecode, read or written. Every module of the package, the ones the layer imports lazily included, is
      compiled from its source by _PlatformFinder, which answers only for core.platform and its modules and stands
      first on sys.meta_path. No .pyc file anywhere can stand in for the plugin's code, and none is written into
      the plugin's tree, which is read-only content once installed. sys.dont_write_bytecode is not touched, so the
      host process's own imports behave as before
    - One copy. A core.platform already in sys.modules is reused only when it was loaded from this file's own
      directory; one from anywhere else (another copy of the plugin, an installed package of that name) is refused
      rather than mixed with this one's modules or replaced under the modules that hold it
    - One error type. Every failure to load, a refusal included, is a PlatformLoadError, an ImportError subclass,
      which the callers already fail closed on; what the package itself raised is its __cause__. A package whose
      code failed is removed from sys.modules again, so the next call starts afresh
"""

import os
import sys

PACKAGE = "core.platform"
DIRECTORY = os.path.dirname(os.path.realpath(__file__))
# This file: in the package's directory, never one of its modules.
LOADER = "_loader"


class PlatformLoadError(ImportError):
    """core/platform could not be loaded, or a core.platform from another directory is already loaded."""


_MACHINERY = []


def _machinery():
    """(bootstrap, a SourceFileLoader subclass that compiles from source and never reads or writes bytecode)."""
    if _MACHINERY:
        return _MACHINERY[0]
    try:
        import _frozen_importlib as bootstrap
        import _frozen_importlib_external as external
    except ImportError:  # an interpreter without the frozen names: the same classes through importlib
        import importlib._bootstrap as bootstrap
        import importlib._bootstrap_external as external

    class SourceOnly(external.SourceFileLoader):
        def get_code(self, fullname):
            return self.source_to_code(self.get_data(self.path), self.path)

    _MACHINERY.append((bootstrap, SourceOnly))
    return _MACHINERY[0]


class _PlatformFinder:
    """Finds core.platform and its modules in DIRECTORY only, compiled from source, ahead of every other finder, so
    neither a .pyc nor another installed package can stand in for them. A name under core.platform that is not a
    source file of DIRECTORY (this file, the tests directory, a planted extension module or subpackage) is refused
    with ModuleNotFoundError rather than left to the finders after this one, which would search the package's
    directory with the standard rules (bytecode, extension modules, namespace packages)."""

    directory = DIRECTORY

    def find_spec(self, fullname, path=None, target=None):
        if fullname != PACKAGE and not fullname.startswith(PACKAGE + "."):
            return None
        bootstrap, SourceOnly = _machinery()
        if fullname == PACKAGE:
            location = os.path.join(DIRECTORY, "__init__.py")
            spec = bootstrap.spec_from_loader(fullname, SourceOnly(fullname, location), is_package=True)
            spec.submodule_search_locations = [DIRECTORY]
        else:
            leaf = fullname[len(PACKAGE) + 1:]
            location = os.path.join(DIRECTORY, leaf + ".py")
            if "." in leaf or not leaf.isidentifier() or leaf == LOADER or not os.path.isfile(location):
                raise ModuleNotFoundError(f"{fullname} is not a module of {DIRECTORY}", name=fullname)
            spec = bootstrap.spec_from_loader(fullname, SourceOnly(fullname, location))
        spec.has_location = True
        return spec


def _finder():
    """The finder for DIRECTORY on sys.meta_path, put first when it is not there yet. It is recognised by class name
    and directory rather than by class, since this file may be compiled more than once in a process (a caller that
    names it by another path); a finder for another directory (another copy of the plugin) stays where it is, and
    _own refuses what it finds."""
    for finder in sys.meta_path:
        if type(finder).__name__ == "_PlatformFinder" and getattr(finder, "directory", None) == DIRECTORY:
            return finder
    finder = _PlatformFinder()
    sys.meta_path.insert(0, finder)
    return finder


def _directory(module):
    return os.path.dirname(os.path.realpath(getattr(module, "__file__", None) or ""))


def _own(module, name):
    """module, when it was loaded from DIRECTORY; PlatformLoadError otherwise."""
    if _directory(module) != DIRECTORY:
        raise PlatformLoadError(f"another {name} ({getattr(module, '__file__', None)}) is loaded; this plugin's is "
                                f"in {DIRECTORY}")
    return module


def _load_package():
    if "core" not in sys.modules:
        # A package's `from . import submodule` imports the submodule through __import__, which also returns the
        # top-level package and so needs "core" in sys.modules. An empty package with no search location stands in
        # for it: nothing can be imported through it, and core.platform comes from the finder.
        top = type(sys)("core")
        top.__path__ = []
        sys.modules["core"] = top
    # The package is made here rather than imported: importing core.platform would import a package named core
    # first, which is nowhere on sys.path (and must not be).
    bootstrap, _loader = _machinery()
    spec = _finder().find_spec(PACKAGE)
    module = bootstrap.module_from_spec(spec)
    sys.modules[PACKAGE] = module
    try:
        spec.loader.exec_module(module)
    except BaseException as exc:
        for name in [n for n in sys.modules if n == PACKAGE or n.startswith(PACKAGE + ".")]:
            del sys.modules[name]
        if isinstance(exc, Exception):
            raise PlatformLoadError(f"cannot load {PACKAGE} from {DIRECTORY}: {exc}") from exc
        raise
    return module


def load(concern=None):
    """The core/platform package of the plugin this file belongs to, or its public module `concern`, loaded once per
    process under the name core.platform (module docstring). Raises PlatformLoadError when it cannot load or when a
    core.platform from another directory is loaded already; the callers fail closed."""
    module = sys.modules.get(PACKAGE)
    module = _load_package() if module is None else _own(module, PACKAGE)
    if concern is None:
        return module
    name = f"{PACKAGE}.{concern}"
    sub = sys.modules.get(name)
    if sub is None:
        _finder()
        try:
            __import__(name)
        except Exception as exc:
            raise PlatformLoadError(f"cannot load {name} from {DIRECTORY}: {exc}") from exc
        sub = sys.modules[name]
    return _own(sub, name)
