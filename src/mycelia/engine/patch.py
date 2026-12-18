# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The patch file (design, section 9): nodes, links and their parameters.

A patch says *what* to compute: which nodes, with which parameters, linked
how. It never holds results. On disk it is JSON with ``"format":
"mycelia-patch"`` and the revision of :data:`mycelia.core.revisions.PATCH`;
unknown keys of a newer minor revision are ignored, an unknown major is
refused.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from mycelia.core import revisions
from mycelia.core.revisions import Revision, RevisionError

FORMAT_NAME = "mycelia-patch"


class PatchError(ValueError):
    """A patch file that cannot be read."""


@dataclass(frozen=True)
class PatchNode:
    """One node of a patch.

    Attributes:
        key: Unique within the patch, used by links.
        node: The node's identifier, for example ``"mycelia.noise.allan"``.
        version: The node version the patch was saved with.
        params: Parameter values; missing ones take the node's default.
        position: Where the node sits in the editor.
        environment: A Python interpreter for this node only, if any.
        comment: A short line shown above the node; never part of what it
            computes (revision 1.1).
    """

    key: str
    node: str
    version: str
    params: dict[str, Any] = field(default_factory=dict)
    position: tuple[float, float] = (0.0, 0.0)
    environment: str | None = None
    comment: str = ""


@dataclass(frozen=True)
class Link:
    """A link from an output pin to an input pin."""

    source: str
    source_pin: str
    target: str
    target_pin: str


@dataclass(frozen=True)
class Override:
    """A guardrail overridden on one node, with the reason in writing."""

    node: str
    rule: str
    reason: str


@dataclass(frozen=True)
class Patch:
    """A whole patch."""

    name: str
    nodes: tuple[PatchNode, ...]
    links: tuple[Link, ...] = ()
    seed: int = 0
    view: dict[str, Any] = field(default_factory=dict)
    overrides: tuple[Override, ...] = ()

    def overrides_of(self, key: str) -> dict[str, str]:
        """The guardrails overridden on a node, with their reasons."""
        return {o.rule: o.reason for o in self.overrides if o.node == key}

    def node(self, key: str) -> PatchNode | None:
        """The node with this key, if any."""
        return next((n for n in self.nodes if n.key == key), None)

    def with_params(self, key: str, **values: Any) -> Patch:
        """A copy with some parameters of one node changed."""
        if self.node(key) is None:
            raise PatchError(f"the patch has no node '{key}'")
        nodes = tuple(
            replace(n, params={**n.params, **values}) if n.key == key else n
            for n in self.nodes
        )
        return replace(self, nodes=nodes)

    # ------------------------------------------------------------- disk --

    def to_json(self) -> dict[str, Any]:
        """The patch as a JSON-serialisable mapping."""
        return {
            "format": FORMAT_NAME,
            "revision": str(revisions.PATCH),
            "name": self.name,
            "seed": self.seed,
            "nodes": [
                {
                    "key": n.key,
                    "node": n.node,
                    "version": n.version,
                    "params": n.params,
                    "position": list(n.position),
                    **({"environment": n.environment} if n.environment else {}),
                    **({"comment": n.comment} if n.comment else {}),
                }
                for n in self.nodes
            ],
            "links": [
                {"from": [k.source, k.source_pin], "to": [k.target, k.target_pin]}
                for k in self.links
            ],
            "overrides": [
                {"node": o.node, "rule": o.rule, "reason": o.reason}
                for o in self.overrides
            ],
            "view": self.view,
        }

    @classmethod
    def from_json(cls, document: Any) -> Patch:
        """Read a patch, by the rule of revisions."""
        if not isinstance(document, dict) or document.get("format") != FORMAT_NAME:
            raise PatchError("not a MYCELIA patch (format must be 'mycelia-patch')")
        try:
            found = Revision.parse(str(document.get("revision")))
        except RevisionError as problem:
            raise PatchError(str(problem)) from None
        if not revisions.is_readable(found, revisions.PATCH):
            raise PatchError(
                f"patch revision {found} cannot be read by this build "
                f"(major {revisions.PATCH.major} only)"
            )
        try:
            nodes = tuple(
                PatchNode(
                    key=str(n["key"]),
                    node=str(n["node"]),
                    version=str(n["version"]),
                    params=dict(n.get("params", {})),
                    position=tuple(n.get("position", (0.0, 0.0)))[:2],
                    environment=n.get("environment"),
                    comment=str(n.get("comment") or ""),
                )
                for n in document["nodes"]
            )
            links = tuple(
                Link(
                    str(k["from"][0]),
                    str(k["from"][1]),
                    str(k["to"][0]),
                    str(k["to"][1]),
                )
                for k in document.get("links", [])
            )
            patch = cls(
                name=str(document.get("name", "")),
                nodes=nodes,
                links=links,
                seed=int(document.get("seed", 0)),
                view=dict(document.get("view", {})),
                overrides=tuple(
                    Override(str(o["node"]), str(o["rule"]), str(o["reason"]))
                    for o in document.get("overrides", [])
                ),
            )
        except (KeyError, TypeError, ValueError, IndexError) as problem:
            raise PatchError(f"malformed patch: {problem}") from None
        keys = [n.key for n in nodes]
        duplicates = sorted({k for k in keys if keys.count(k) > 1})
        if duplicates:
            raise PatchError(f"node keys used twice: {duplicates}")
        return patch

    @classmethod
    def load(cls, path: Path) -> Patch:
        """Read a patch file."""
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as problem:
            raise PatchError(f"cannot read {path}: {problem}") from None
        patch = cls.from_json(document)
        return patch if patch.name else replace(patch, name=path.stem)

    def save(self, path: Path) -> None:
        """Write the patch atomically."""
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(self.to_json(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)
