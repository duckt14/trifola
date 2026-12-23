# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Loading a node file by its path, in a fresh module.

A node is a file, not an installed package: the worker loads it from where
it is. When the file sits in a folder with an ``__init__.py``, that folder is
loaded as a private package first, so the node may import its neighbours
with relative imports (``from ._helpers import x``) even in an environment
where nothing of TRIFOLA but the kit is installed.

Every load gets new module names, so two versions of the same node, or a
node edited between two runs, never share state.
"""

from __future__ import annotations

import hashlib
import importlib.util
import itertools
import sys
from pathlib import Path
from types import ModuleType

_counter = itertools.count()


def _unique(path: Path) -> str:
    digest = hashlib.blake2b(str(path).encode(), digest_size=6).hexdigest()
    return f"_trifola_node_{digest}_{next(_counter)}"


def _load(name: str, path: Path, package_dir: Path | None = None) -> ModuleType:
    locations = [str(package_dir)] if package_dir is not None else None
    spec = importlib.util.spec_from_file_location(
        name, path, submodule_search_locations=locations
    )
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


def load_node(path: Path) -> ModuleType:
    """Execute the node file at ``path`` and return its module."""
    path = path.resolve()
    package_init = path.parent / "__init__.py"
    if path.name != "__init__.py" and package_init.is_file():
        package = _unique(path.parent)
        _load(package, package_init, path.parent)
        return _load(f"{package}.{path.stem}", path)
    return _load(_unique(path), path)
