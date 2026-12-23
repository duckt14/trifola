# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The layers of TRIFOLA never reach upwards, and this test proves it.

The design document (section 14) fixes which package may import which. A rule
written only in a document erodes the first time a deadline is close; written
here, it fails the build instead.

Imports are read from the source with :mod:`ast`, without importing anything,
so the check also covers code paths that never run in the tests.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "src" / "trifola"
SDK = ROOT / "sdk" / "src" / "trifola_sdk"

QT = ("PySide6", "shiboken6", "pyqtgraph")

FORBIDDEN: dict[str, tuple[str, ...]] = {
    "trifola.core": (
        *QT,
        "trifola.engine",
        "trifola.library",
        "trifola.cli",
        "trifola.gui",
    ),
    "trifola.engine": (*QT, "trifola.library", "trifola.cli", "trifola.gui"),
    "trifola.library": (
        *QT,
        "trifola.core",
        "trifola.engine",
        "trifola.cli",
        "trifola.gui",
    ),
    "trifola.cli": (*QT, "trifola.gui"),
    # prepares the manual: reads the interface's typeface by path, never imports it
    "trifola.manual": (*QT, "trifola.gui"),
    "trifola.gui": (),
    "trifola_sdk": (*QT, "trifola"),
}
"""Package -> import prefixes it must never use."""


def _module_name(path: Path) -> str:
    base = SDK.parent if path.is_relative_to(SDK) else APP.parent
    parts = list(path.relative_to(base).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _imports(source: str, module: str, is_package: bool) -> list[str]:
    """Every module imported by ``source``, relative imports made absolute."""
    found: list[str] = []
    package = module if is_package else module.rpartition(".")[0]
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0:
                base = node.module or ""
            else:
                anchor = package.split(".")
                anchor = anchor[: len(anchor) - (node.level - 1)]
                base = ".".join([*anchor, *([node.module] if node.module else [])])
            found.append(base)
            found += [f"{base}.{alias.name}" for alias in node.names]
    return found


def _owner(module: str) -> str:
    """The package of ``FORBIDDEN`` a module belongs to (longest match)."""
    owners = [p for p in FORBIDDEN if module == p or module.startswith(p + ".")]
    return max(owners, key=len) if owners else ""


def _violates(name: str, prefixes: tuple[str, ...]) -> bool:
    return any(name == p or name.startswith(p + ".") for p in prefixes)


def _violations(path: Path) -> list[str]:
    module = _module_name(path)
    prefixes = FORBIDDEN.get(_owner(module), ())
    names = _imports(path.read_text(), module, path.name == "__init__.py")
    return [f"{module} imports {name}" for name in names if _violates(name, prefixes)]


SOURCES = sorted([*APP.rglob("*.py"), *SDK.rglob("*.py")])


def test_sources_are_found() -> None:
    # A test that scans nothing passes for the wrong reason.
    assert len(SOURCES) >= 10


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: str(p.relative_to(ROOT)))
def test_layer_boundaries(path: Path) -> None:
    assert _violations(path) == []


def test_every_subpackage_has_a_rule() -> None:
    # A new subpackage without a rule would escape the check silently.
    subpackages = {
        f"trifola.{p.name}" for p in APP.iterdir() if (p / "__init__.py").exists()
    }
    assert subpackages <= set(FORBIDDEN), sorted(subpackages - set(FORBIDDEN))


HEADLESS_TESTS = sorted(
    p
    for p in [
        *(ROOT / "tests").rglob("*.py"),
        *(ROOT / "sdk" / "tests").rglob("*.py"),
    ]
    if not p.name.startswith("test_gui")
)
"""The tests that run where the interface is not installed (the headless job
of CI): every one but those of the interface, which skip themselves."""


@pytest.mark.parametrize("path", HEADLESS_TESTS, ids=lambda p: str(p.relative_to(ROOT)))
def test_tests_without_the_interface_do_not_import_it(path: Path) -> None:
    # tests/test_templates.py once imported the gallery, and with it Qt: the
    # headless job failed to collect it
    names = _imports(path.read_text(), "tests", is_package=False)
    assert [n for n in names if _violates(n, (*QT, "trifola.gui"))] == []


def test_the_headless_check_sees_an_import_of_the_interface() -> None:
    names = _imports("from trifola.gui.patch import gallery", "tests", False)
    assert any(_violates(n, (*QT, "trifola.gui")) for n in names)


# ------------------------------------------------------------ power check --
# The checker must be shown able to find a violation before its silence on
# the real code means anything.


@pytest.mark.parametrize(
    ("source", "module", "expected"),
    [
        ("import PySide6.QtWidgets", "trifola.core.model", True),
        ("from trifola.gui import app", "trifola.engine.graph", True),
        ("from ..gui.app import main", "trifola.cli.main", True),
        ("from trifola.core import revisions", "trifola.library.noise", True),
        ("import trifola", "trifola_sdk.context", True),
        ("from trifola.core import revisions", "trifola.engine.graph", False),
        ("import numpy as np", "trifola.core.model", False),
        ("from . import revisions", "trifola.core.model", False),
    ],
)
def test_checker_detects_violations(source: str, module: str, expected: bool) -> None:
    prefixes = FORBIDDEN[_owner(module)]
    names = _imports(source, module, is_package=False)
    assert any(_violates(n, prefixes) for n in names) is expected
