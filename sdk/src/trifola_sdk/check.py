# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Checking a node: ``trifola node check`` (design, sections 6 and 16).

A node passes when its declaration is valid, its documentation is in place,
its ``run`` exists, its example (if it declares one) runs and returns the
outputs it promises, and its power check (if it declares one) finds what it
should. The check runs in the Python environment it is started in, so::

    python -m trifola_sdk.check path/to/node.py --json

checks a node in exactly the environment that will run it.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from trifola_sdk.context import Context, PowerResult
from trifola_sdk.declaration import Declaration, DeclarationError, read_declaration
from trifola_sdk.loader import load_node
from trifola_sdk.references import (
    BIBLIOGRAPHY,
    bibliography_for,
    item_problems,
    resolve,
)
from trifola_sdk.values import StorageError, check
from trifola_sdk.worker import missing_requirements


@dataclass
class CheckReport:
    """What checking a node found."""

    path: str
    node_id: str = ""
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    example: str = "not declared"
    power: str = "not declared"

    @property
    def passed(self) -> bool:
        """Whether the node may be used."""
        return not self.errors

    def to_json(self) -> dict[str, Any]:
        """The report as a JSON-serialisable mapping."""
        return {
            "path": self.path,
            "node_id": self.node_id,
            "passed": self.passed,
            "errors": self.errors,
            "warnings": self.warnings,
            "example": self.example,
            "power": self.power,
        }


def _documentation(declaration: Declaration, report: CheckReport) -> None:
    if not declaration.doc.strip():
        report.errors.append("the file has no docstring: it is the node's page")
    for name, param in declaration.params.items():
        if not param.label:
            report.warnings.append(f"parameter '{name}' has no label")
    if not declaration.supports_sdk():
        report.errors.append(f"the node asks for kit {declaration.sdk}, not this one")
    bibliography, _where = bibliography_for(declaration.path)
    for citation, work in resolve(declaration.references, bibliography):
        if work is None:
            report.warnings.append(
                f"reference '{citation.key}' is in no {BIBLIOGRAPHY} above the node "
                "and carries no 'work'"
            )
        else:
            report.warnings.extend(
                f"reference '{citation.key}': {problem}"
                for problem in item_problems(work)
            )


def check_node(path: Path) -> CheckReport:
    """Check the node file at ``path`` in the current environment."""
    report = CheckReport(str(path))
    try:
        declaration = read_declaration(path)
    except DeclarationError as problem:
        report.errors.extend(problem.problems)
        return report
    report.node_id = declaration.id
    _documentation(declaration, report)
    missing = missing_requirements(list(declaration.requires))
    if missing:
        report.errors.append(f"missing packages in this environment: {missing}")
        return report
    try:
        module = load_node(path)
    except Exception:
        report.errors.append("the file cannot be loaded:\n" + traceback.format_exc())
        return report
    if not callable(getattr(module, "run", None)):
        report.errors.append("the file has no run(inputs, params, ctx) function")
        return report
    with tempfile.TemporaryDirectory(prefix="trifola-check-") as scratch:
        if declaration.example:
            report.example = _example(module, declaration, Path(scratch), report)
        if declaration.power_check:
            report.power = _power(module, declaration, Path(scratch), report)
    return report


def _example(
    module: Any, declaration: Declaration, scratch: Path, report: CheckReport
) -> str:
    function = getattr(module, str(declaration.example), None)
    if not callable(function):
        report.errors.append(f"example function '{declaration.example}' not found")
        return "missing"
    try:
        ctx = Context(scratch / "example", seed=0)
        ctx.workdir.mkdir(parents=True, exist_ok=True)
        inputs, params = function(ctx)
        result = module.run(inputs, declaration.resolve_params(params), ctx) or {}
        for name, pin in declaration.outputs.items():
            if name in result and result[name] is not None:
                check(pin.type, result[name])
            elif not pin.optional:
                raise KeyError(f"the example did not produce '{name}'")
    except (StorageError, KeyError, ValueError, TypeError) as problem:
        report.errors.append(f"the example fails: {problem}")
        return "failed"
    except Exception:
        report.errors.append("the example fails:\n" + traceback.format_exc())
        return "failed"
    return "ran"


def _power(
    module: Any, declaration: Declaration, scratch: Path, report: CheckReport
) -> str:
    function = getattr(module, str(declaration.power_check), None)
    if not callable(function):
        report.errors.append(f"power check '{declaration.power_check}' not found")
        return "missing"
    try:
        ctx = Context(scratch / "power", seed=0)
        ctx.workdir.mkdir(parents=True, exist_ok=True)
        result = function(ctx)
    except Exception:
        report.errors.append("the power check fails:\n" + traceback.format_exc())
        return "failed"
    if not isinstance(result, PowerResult):
        report.errors.append("the power check must return ctx.power_result(...)")
        return "failed"
    summary = f"found {result.found} of {result.expected} (needed {result.minimum})"
    if not result.passed:
        report.errors.append(f"the power check does not pass: {summary}")
        return f"failed: {summary}"
    return f"passed: {summary}"


def main(argv: list[str] | None = None) -> int:
    """Entry point of ``python -m trifola_sdk.check``."""
    parser = argparse.ArgumentParser(prog="trifola_sdk.check")
    parser.add_argument("node", type=Path)
    parser.add_argument("--json", action="store_true")
    arguments = parser.parse_args(argv)
    report = check_node(arguments.node)
    if arguments.json:
        print(json.dumps(report.to_json()))
    else:
        print(json.dumps(report.to_json(), indent=2))
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
