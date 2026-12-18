# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Finding nodes: the standard library, the project's own, the user's.

The registry reads declarations from source without importing anything
(:func:`mycelia_sdk.declaration.read_declaration`). Files and folders whose
names begin with an underscore are private helpers, never nodes.

A patch names a node by identifier and the version it was saved with. The
registry gives the newest available version with the same major: a minor or
patch increase keeps meanings (the same rule as the file formats), a major
increase may change them and is never substituted silently.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

from mycelia_sdk.declaration import Declaration, DeclarationError, read_declaration


@dataclass(frozen=True)
class Resolution:
    """The declaration chosen for a patch node, and how."""

    declaration: Declaration
    note: str = ""


class RegistryError(LookupError):
    """A node that cannot be found in a usable version."""


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def _candidate_files(root: Path) -> Iterator[Path]:
    for path in sorted(root.rglob("*.py")):
        relative = path.relative_to(root)
        if any(part.startswith("_") for part in relative.parts):
            continue
        yield path


def _declares_node(path: Path) -> bool:
    """A cheap test before full parsing: is ``NODE`` assigned at top level?"""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return True  # let read_declaration report it
    return any(
        isinstance(statement, ast.Assign | ast.AnnAssign)
        and any(
            isinstance(t, ast.Name) and t.id == "NODE"
            for t in (
                statement.targets
                if isinstance(statement, ast.Assign)
                else [statement.target]
            )
        )
        for statement in tree.body
    )


class Registry:
    """Every node found under some folders, by identifier and version."""

    def __init__(self, roots: Iterable[Path]) -> None:
        self.roots = [Path(r) for r in roots]
        self.nodes: dict[str, dict[str, Declaration]] = {}
        self.problems: list[DeclarationError] = []
        for root in self.roots:
            if root.is_dir():
                self._scan(root)

    def _scan(self, root: Path) -> None:
        for path in _candidate_files(root):
            if not _declares_node(path):
                continue
            try:
                declaration = read_declaration(path)
            except DeclarationError as problem:
                self.problems.append(problem)
                continue
            versions = self.nodes.setdefault(declaration.id, {})
            if declaration.version in versions:
                first = versions[declaration.version].path
                self.problems.append(
                    DeclarationError(
                        path,
                        [
                            f"{declaration.id} {declaration.version} is also "
                            f"declared in {first}; the first one found is used"
                        ],
                    )
                )
                continue
            versions[declaration.version] = declaration

    def __contains__(self, node_id: object) -> bool:
        return node_id in self.nodes

    def resolve(self, node_id: str, version: str) -> Resolution:
        """The declaration to use for a node saved at ``version``.

        Raises:
            RegistryError: If the node is unknown, or no version with the same
                major exists.
        """
        versions = self.nodes.get(node_id)
        if not versions:
            raise RegistryError(f"no node '{node_id}' is installed")
        try:
            major = _version_key(version)[0]
        except ValueError:
            raise RegistryError(f"'{version}' is not a node version") from None
        same = [v for v in versions if _version_key(v)[0] == major]
        if not same:
            raise RegistryError(
                f"'{node_id}' {version} is not available; installed: "
                f"{', '.join(sorted(versions, key=_version_key))}. A different major "
                "version may change results, so it is not used in its place."
            )
        chosen = max(same, key=_version_key)
        note = ""
        if chosen != version:
            direction = (
                "newer" if _version_key(chosen) > _version_key(version) else "older"
            )
            note = f"saved with {version}, running the {direction} {chosen}"
        return Resolution(versions[chosen], note)
