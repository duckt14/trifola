# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The nodes the open project can use: the standard library and its own.

One index is shared by the Patch and Library sections, so a node added to
the project's ``nodes/`` folder appears in both after *Reload*. (It is not
the catalogue of motifs: that is :mod:`trifola.core.catalogue` and the
Motif catalogue section.)
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal

from trifola.cli.commands import LIBRARY, bundled_patches
from trifola.engine import passive
from trifola.engine.patch import PatchNode
from trifola.engine.registry import Registry, RegistryError
from trifola_sdk.declaration import Declaration, DeclarationError


class NodeIndex(QObject):
    """Every installed node, by identifier, newest version first."""

    changed = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.project: Path | None = None
        self.registry = Registry([LIBRARY])

    @property
    def own_folder(self) -> Path | None:
        """The project's ``nodes/`` folder, if a project is open."""
        return self.project / "nodes" if self.project is not None else None

    def set_project(self, project: Path | None) -> None:
        """Follow another project (or none) and read the nodes again."""
        self.project = project
        self.reload()

    def reload(self) -> None:
        """Read every declaration again (after a node was added or edited)."""
        roots = [LIBRARY]
        if self.own_folder is not None:
            roots.append(self.own_folder)
        self.registry = Registry(roots)
        self.changed.emit()

    @property
    def problems(self) -> list[DeclarationError]:
        """Files that look like nodes but cannot be read, with the reasons."""
        return list(self.registry.problems)

    def latest(self) -> list[Declaration]:
        """The newest version of every node, by category and name.

        The router and the viewer, which compute nothing, are among them, in
        the category *Patch*.
        """
        newest = [
            max(
                versions.values(),
                key=lambda d: tuple(int(p) for p in d.version.split(".")),
            )
            for versions in self.registry.nodes.values()
        ]
        newest += list(passive.DECLARATIONS.values())
        return sorted(newest, key=lambda d: (d.category.lower(), d.name.lower()))

    def is_own(self, declaration: Declaration) -> bool:
        """Whether a node lives in the project's own ``nodes/`` folder."""
        folder = self.own_folder
        return (
            folder is not None
            and declaration.path is not None
            and declaration.path.resolve().is_relative_to(folder.resolve())
        )

    def lookup(self, node: PatchNode) -> Declaration | None:
        """The declaration a patch node runs with, or ``None`` if not installed.

        A router or a viewer gets its general declaration; its pins in a
        given patch come from :func:`trifola.engine.passive.lookup_in`.
        """
        if passive.is_passive(node):
            return passive.DECLARATIONS[node.node]
        try:
            return self.registry.resolve(node.node, node.version).declaration
        except RegistryError:
            return None

    def note(self, node: PatchNode) -> str:
        """Why a patch node runs another version, or why it cannot run."""
        if passive.is_passive(node):
            return ""
        try:
            return self.registry.resolve(node.node, node.version).note
        except RegistryError as problem:
            return str(problem)

    def bundled(self) -> dict[str, Path]:
        """Patches that come with the library, by name."""
        return bundled_patches()
