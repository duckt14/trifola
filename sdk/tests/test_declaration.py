# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Reading and checking NODE declarations."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from trifola_sdk.declaration import (
    DeclarationError,
    parse_declaration,
    read_declaration,
)
from trifola_sdk.types import compatible, is_known_type


def declaration(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "someone.events.find",
        "name": "Find",
        "category": "Events",
        "version": "1.2.3",
        "sdk": ">=0.1.dev0,<1",
        "inputs": {"recording": {"type": "Recording"}},
        "outputs": {"events": {"type": "Events"}},
        "params": {
            "sigma": {
                "type": "float",
                "default": 8.0,
                "min": 3.0,
                "max": 20.0,
                "label": "Threshold",
            },
            "mode": {
                "type": "choice",
                "default": "local",
                "choices": ["local", "global"],
                "label": "Mode",
            },
            "data": {"type": "path", "required": True, "source": True, "label": "Data"},
        },
    }
    base.update(changes)
    return base


def test_a_valid_declaration() -> None:
    parsed = parse_declaration(declaration(), "Doc.")
    assert parsed.major == 1 and parsed.supports_sdk()
    assert parsed.inputs["recording"].type == "Recording"
    assert parsed.params["data"].source and parsed.params["data"].required


@pytest.mark.parametrize(
    ("changes", "problem"),
    [
        ({"id": "Find"}, "'id'"),
        ({"version": "1.2"}, "'version'"),
        ({"sdk": "not a range"}, "'sdk'"),
        ({"inputs": {"x": {"type": "Banana"}}}, "unknown type"),
        ({"inputs": {"Bad Name": {"type": "Table"}}}, "pin names"),
        ({"outputs": {"v": {"type": "Verdict"}}}, "power_check"),
        ({"params": {"s": {"type": "float"}}}, "'default'"),
        ({"params": {"s": {"type": "complex", "default": 1}}}, "'type'"),
        ({"params": {"s": {"type": "float", "default": 50, "max": 20}}}, "maximum"),
        ({"params": {"s": {"type": "choice", "default": "a"}}}, "choices"),
        ({"params": {"s": {"type": "str", "default": "", "source": True}}}, "source"),
        ({"power_check": "not a name!"}, "power_check"),
        ({"requires": "numpy"}, "requires"),
        ({"colour": "red"}, "unknown keys"),
    ],
)
def test_problems_are_reported(changes: dict[str, Any], problem: str) -> None:
    with pytest.raises(DeclarationError, match=problem):
        parse_declaration(declaration(**changes))


def test_missing_keys_are_all_reported() -> None:
    with pytest.raises(DeclarationError) as raised:
        parse_declaration({"id": "a.b.c"})
    assert len(raised.value.problems) == 6


def test_parameters_are_resolved_and_checked() -> None:
    parsed = parse_declaration(declaration())
    resolved = parsed.resolve_params({"sigma": 10, "data": "x"})
    assert resolved == {"sigma": 10.0, "mode": "local", "data": "x"}
    assert isinstance(resolved["sigma"], float)
    cases: list[tuple[dict[str, Any], str]] = [
        ({"data": "x", "sigma": 2.0}, "minimum"),
        ({"data": "x", "sigma": "8"}, "number"),
        ({"data": "x", "mode": "other"}, "one of"),
        ({"data": "x", "unknown": 1}, "unknown"),
        ({}, "needs a value"),
        ({"data": 3}, "text"),
    ]
    for given, problem in cases:
        with pytest.raises(ValueError, match=problem):
            parsed.resolve_params(given)


def test_int_and_bool_parameters() -> None:
    parsed = parse_declaration(
        declaration(
            params={
                "n": {"type": "int", "default": 3, "label": "N"},
                "flag": {"type": "bool", "default": False, "label": "Flag"},
            }
        )
    )
    assert parsed.resolve_params({"n": 4.0}) == {"n": 4, "flag": False}
    with pytest.raises(ValueError, match="whole"):
        parsed.resolve_params({"n": 4.5})
    with pytest.raises(ValueError, match="true or false"):
        parsed.resolve_params({"flag": 1})
    with pytest.raises(ValueError, match="number"):
        parsed.resolve_params({"n": True})


def test_a_declaration_is_read_without_importing(tmp_path: Path) -> None:
    node = tmp_path / "node.py"
    node.write_text(
        f'"""A node."""\nimport not_installed_anywhere\nNODE = {declaration()!r}\n'
    )
    parsed = read_declaration(node)
    assert parsed.doc == "A node." and parsed.path == node


@pytest.mark.parametrize(
    ("source", "problem"),
    [
        ("x = 1\n", "no NODE"),
        ("NODE = dict(a=1)\n", "literal"),
        ("NODE = [1]\n", "dictionary"),
        ("NODE = {\n", "never closed"),
    ],
)
def test_unreadable_declarations(tmp_path: Path, source: str, problem: str) -> None:
    node = tmp_path / "node.py"
    node.write_text(source)
    with pytest.raises(DeclarationError, match=problem):
        read_declaration(node)


def test_annotated_declarations_are_read(tmp_path: Path) -> None:
    node = tmp_path / "node.py"
    node.write_text(f"NODE: dict = {declaration()!r}\n")
    assert read_declaration(node).id == "someone.events.find"


def test_pin_types() -> None:
    assert is_known_type("Recording") and is_known_type("author.pkg.Thing")
    assert not is_known_type("thing") and not is_known_type("Author.Thing")
    assert compatible("Table", "Table") and not compatible("Table", "Scalar")
