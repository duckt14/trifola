# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Run a library node in this process, as the worker would, for the tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mycelia.cli.commands import LIBRARY
from mycelia_sdk import Context
from mycelia_sdk.declaration import coerce, read_declaration
from mycelia_sdk.loader import load_node


def run_node(
    relative: str,
    inputs: dict[str, Any],
    params: dict[str, Any] | None = None,
    workdir: Path | None = None,
) -> tuple[dict[str, Any], Context]:
    """Run ``LIBRARY/relative`` with defaults filled in; return outputs and context."""
    path = LIBRARY / relative
    declaration = read_declaration(path)
    given = dict(params or {})
    resolved = {
        name: coerce(param, given.get(name, param.default), declaration.id)
        for name, param in declaration.params.items()
    }
    ctx = Context(workdir or Path(), 0)
    module = load_node(path)
    return module.run(inputs, resolved, ctx), ctx
