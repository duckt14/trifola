# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""From a patch to a plan: checked links, resolved parameters, fingerprints.

Planning happens before anything runs. It resolves each node in the registry,
fills in default parameters, checks every link (pins exist, types match, one
link per single input, every required input fed, no cycles) and orders the
graph. Then it computes every node's fingerprint, which depends only on what
the node is given, never on what it produces, so the whole plan, including
which nodes are already in the cache, is known before the first job starts.

A node's fingerprint covers (design, section 7):

* the content of the node file, or of its whole package when the node sits in
  a folder with an ``__init__.py`` (helpers count as much as the file);
* the parameters, in a normalised form;
* the content of every file or folder a ``source`` parameter points to;
* the fingerprints of all its inputs, so a change upstream reaches every node
  downstream;
* the versions of the review sheets involved, the format reader and the kit;
* its seed.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mycelia.core import fingerprint
from mycelia.core.usnea import READER_VERSION
from mycelia.engine import passive
from mycelia.engine.patch import Patch, PatchNode
from mycelia.engine.registry import Registry, RegistryError
from mycelia_sdk import __version__ as SDK_VERSION  # noqa: N812
from mycelia_sdk.declaration import Declaration
from mycelia_sdk.guardrails import RULES
from mycelia_sdk.types import compatible, type_phrase

ENGINE_VERSION = "1"
"""Raise when the engine changes how results are produced or stored."""


class PlanError(ValueError):
    """A patch that cannot run, with every problem found."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


@dataclass(frozen=True)
class Source:
    """One upstream output feeding an input pin."""

    node: str
    pin: str


@dataclass
class PlannedNode:
    """A node ready to run."""

    key: str
    declaration: Declaration
    params: dict[str, Any]
    inputs: dict[str, list[Source]]
    seed: int
    environment: str | None = None
    note: str = ""
    fingerprint: str = ""
    upstream: set[str] = field(default_factory=set)
    overrides: dict[str, str] = field(default_factory=dict)
    sessions: dict[str, tuple[str, str]] = field(default_factory=dict)
    """``session`` parameters: name -> (session name, content token)."""
    catalogues: dict[str, tuple[str, str]] = field(default_factory=dict)
    """``catalogue`` parameters: name -> (the value chosen, content token)."""


@dataclass
class Plan:
    """The checked patch, in execution order."""

    patch: Patch
    nodes: dict[str, PlannedNode]
    order: list[str]
    notes: list[str] = field(default_factory=list)

    def downstream(self, key: str) -> set[str]:
        """Every node that depends, directly or not, on ``key``."""
        found: set[str] = set()
        frontier = {key}
        while frontier:
            current = frontier.pop()
            for other in self.nodes.values():
                if current in other.upstream and other.key not in found:
                    found.add(other.key)
                    frontier.add(other.key)
        return found


def node_seed(patch_seed: int, key: str) -> int:
    """A seed per node, stable across runs and different between nodes."""
    digest = hashlib.blake2b(f"{patch_seed}:{key}".encode(), digest_size=4).digest()
    return int.from_bytes(digest, "big") & 0x7FFFFFFF


def _canonical(value: Any) -> Any:
    """Parameters in a form whose JSON text depends only on their meaning."""
    if isinstance(value, float):
        if math.isnan(value):
            return "nan"
        if value.is_integer():
            return int(value)
        return float.hex(value)
    if isinstance(value, dict):
        return {str(k): _canonical(v) for k, v in sorted(value.items())}
    if isinstance(value, list | tuple):
        return [_canonical(v) for v in value]
    return value


def canonical_params(params: dict[str, Any]) -> str:
    """Normalised parameter text: key order and ``1`` versus ``1.0`` do not matter."""
    return json.dumps(_canonical(params), sort_keys=True, separators=(",", ":"))


_code_cache: dict[Path, str] = {}


def code_fingerprint(path: Path) -> str:
    """The content of a node file, or of its package, as one fingerprint."""
    path = path.resolve()
    package = path.parent if (path.parent / "__init__.py").is_file() else None
    key = package or path
    if key not in _code_cache:
        if package is None:
            _code_cache[key] = fingerprint.of_file(path)
        else:
            _code_cache[key] = folder_fingerprint(package)
    return _code_cache[key]


def clear_code_cache() -> None:
    """Forget code fingerprints, after editing node files in the same process."""
    _code_cache.clear()


def folder_fingerprint(folder: Path) -> str:
    """Every file under ``folder``, by relative path and content."""
    parts: list[str] = []
    for file in sorted(folder.rglob("*")):
        relative = file.relative_to(folder)
        if (
            not file.is_file()
            or any(p.startswith(".") or p == "__pycache__" for p in relative.parts)
            or file.suffix == ".pyc"
        ):
            continue
        parts.append(f"{relative.as_posix()}={fingerprint.of_file(file)}")
    return fingerprint.combine(parts)


def source_fingerprint(path: Path) -> str:
    """A file or a folder named by a ``source`` parameter."""
    if path.is_dir():
        return folder_fingerprint(path)
    return fingerprint.of_file(path)


def build_plan(
    patch: Patch,
    registry: Registry,
    base: Path,
    review_versions: dict[str, int] | None = None,
) -> Plan:
    """Check a patch and compute its plan.

    Args:
        patch: The patch.
        registry: Where nodes are looked up.
        base: The folder relative paths in parameters are relative to: the
            project folder.
        review_versions: Versions of the review sheets the run depends on;
            they enter every fingerprint.

    Raises:
        PlanError: With every problem found.
    """
    patch = passive.flatten(patch)  # routers and viewers compute nothing
    problems: list[str] = []
    notes: list[str] = []
    nodes: dict[str, PlannedNode] = {}
    tokens: dict[str, str] = {}
    for entry in patch.nodes:
        planned = _plan_node(entry, patch, registry, base, problems)
        if planned is not None:
            if planned.note:
                notes.append(f"{entry.key}: {planned.note}")
            _resolve_sessions(planned, base, tokens, problems)
            _resolve_catalogues(planned, problems)
            nodes[entry.key] = planned

    for link in patch.links:
        source, target = nodes.get(link.source), nodes.get(link.target)
        where = (
            f"link {link.source}.{link.source_pin} -> {link.target}.{link.target_pin}"
        )
        if patch.node(link.source) is None or patch.node(link.target) is None:
            problems.append(f"{where}: unknown node")
            continue
        if source is None or target is None:
            continue  # the node's own problem is already reported
        out = source.declaration.outputs.get(link.source_pin)
        into = target.declaration.inputs.get(link.target_pin)
        if out is None:
            problems.append(
                f"{where}: '{link.source}' has no output '{link.source_pin}'"
            )
            continue
        if into is None:
            problems.append(
                f"{where}: '{link.target}' has no input '{link.target_pin}'"
            )
            continue
        if not compatible(out.type, into.type):
            problems.append(
                f"{where}: '{link.source_pin}' gives {type_phrase(out.type)}, but "
                f"'{link.target_pin}' takes {type_phrase(into.type)}"
            )
            continue
        feeds = target.inputs.setdefault(link.target_pin, [])
        if feeds and not into.multiple:
            problems.append(f"{where}: input '{link.target_pin}' takes one link only")
            continue
        feeds.append(Source(link.source, link.source_pin))
        target.upstream.add(link.source)

    for planned in nodes.values():
        for name, pin in planned.declaration.inputs.items():
            if not pin.optional and not planned.inputs.get(name):
                problems.append(f"{planned.key}: required input '{name}' is not linked")

    order = _order(patch, nodes, problems)
    if problems:
        raise PlanError(problems)
    plan = Plan(patch, nodes, order, notes)
    _fingerprints(plan, base, review_versions or {})
    return plan


def _resolve_sessions(
    node: PlannedNode, base: Path, tokens: dict[str, str], problems: list[str]
) -> None:
    """Give each ``session`` parameter the token of the session's content."""
    wanted = {
        name: str(node.params.get(name) or "")
        for name, param in node.declaration.params.items()
        if param.type == "session"
    }
    if not wanted:
        return
    from mycelia.core.project import Project, ProjectError
    from mycelia.engine.sessions import SessionInputError, session_token

    for name, session in wanted.items():
        if not session:
            problems.append(f"{node.key}: '{name}' names no session")
            continue
        if session not in tokens:
            try:
                tokens[session] = session_token(Project.open(base), session)
            except (ProjectError, SessionInputError) as problem:
                problems.append(f"{node.key}: '{name}': {problem}")
                continue
        node.sessions[name] = (session, tokens[session])


def _resolve_catalogues(node: PlannedNode, problems: list[str]) -> None:
    """Give each ``catalogue`` parameter the token of the catalogues' content."""
    wanted = {
        name: str(node.params.get(name) or "all")
        for name, param in node.declaration.params.items()
        if param.type == "catalogue"
    }
    if not wanted:
        return
    from mycelia.engine.catalogue_input import CatalogueError, chosen, token

    for name, choice in wanted.items():
        try:
            node.catalogues[name] = (choice, token(chosen(choice)))
        except CatalogueError as problem:
            problems.append(f"{node.key}: '{name}': {problem}")


def _plan_node(
    entry: PatchNode, patch: Patch, registry: Registry, base: Path, problems: list[str]
) -> PlannedNode | None:
    try:
        resolution = registry.resolve(entry.node, entry.version)
    except RegistryError as problem:
        problems.append(f"{entry.key}: {problem}")
        return None
    declaration = resolution.declaration
    try:
        params = declaration.resolve_params(entry.params)
    except ValueError as problem:
        problems.append(f"{entry.key}: {problem}")
        return None
    for name, param in declaration.params.items():
        if param.type == "path" and params.get(name):
            resolved = (base / str(params[name])).resolve()
            params[name] = str(resolved)
            if param.source and not resolved.exists():
                problems.append(
                    f"{entry.key}: '{name}' points to {resolved}, which does not exist"
                )
    overrides = patch.overrides_of(entry.key)
    for rule_id, reason in overrides.items():
        if rule_id not in RULES:
            problems.append(f"{entry.key}: overrides an unknown guardrail '{rule_id}'")
        elif RULES[rule_id].grade != "block":
            problems.append(
                f"{entry.key}: '{rule_id}' is a {RULES[rule_id].grade}, not a block: "
                "there is nothing to override"
            )
        elif not reason.strip():
            problems.append(
                f"{entry.key}: overriding '{rule_id}' needs a reason in writing"
            )
    return PlannedNode(
        key=entry.key,
        declaration=declaration,
        params=params,
        inputs={},
        seed=node_seed(patch.seed, entry.key),
        environment=entry.environment,
        note=resolution.note,
        overrides=overrides,
    )


def _order(
    patch: Patch, nodes: dict[str, PlannedNode], problems: list[str]
) -> list[str]:
    """Topological order, stable in the order nodes appear in the patch."""
    position = {n.key: i for i, n in enumerate(patch.nodes)}
    remaining = {k: set(n.upstream) for k, n in nodes.items()}
    order: list[str] = []
    while remaining:
        ready = sorted(
            (k for k, up in remaining.items() if not up), key=position.__getitem__
        )
        if not ready:
            problems.append(f"the patch has a cycle among {sorted(remaining)}")
            break
        for key in ready:
            order.append(key)
            del remaining[key]
        for up in remaining.values():
            up.difference_update(ready)
    return order


def _fingerprints(plan: Plan, base: Path, review_versions: dict[str, int]) -> None:
    reviews = canonical_params(review_versions)
    for key in plan.order:
        node = plan.nodes[key]
        declaration = node.declaration
        assert declaration.path is not None
        parts = [
            f"engine {ENGINE_VERSION}",
            f"sdk {SDK_VERSION}",
            f"reader {READER_VERSION}",
            f"node {declaration.id} {declaration.version}",
            f"code {code_fingerprint(declaration.path)}",
            f"params {canonical_params(_relative_params(node, base))}",
            f"seed {node.seed}",
            f"reviews {reviews}",
        ]
        for name, (session, token) in sorted(node.sessions.items()):
            parts.append(f"session {name}={session}:{token}")
        for name, (choice, token) in sorted(node.catalogues.items()):
            parts.append(f"catalogue {name}={choice}:{token}")
        if node.overrides:  # absent when none, so older fingerprints stay valid
            parts.append(f"overrides {canonical_params(node.overrides)}")
        for name, param in sorted(declaration.params.items()):
            if param.source and node.params.get(name):
                parts.append(
                    f"source {name}={source_fingerprint(Path(node.params[name]))}"
                )
        for pin in sorted(node.inputs):
            feeds = ",".join(
                f"{plan.nodes[s.node].fingerprint}:{s.pin}" for s in node.inputs[pin]
            )
            parts.append(f"input {pin}=[{feeds}]")
        node.fingerprint = fingerprint.combine(parts)


def _relative_params(node: PlannedNode, base: Path) -> dict[str, Any]:
    """Path parameters relative to the project, so a moved project keeps its cache."""
    params = dict(node.params)
    for name, param in node.declaration.params.items():
        if param.type == "path" and params.get(name):
            path = Path(params[name])
            try:
                params[name] = path.relative_to(base.resolve()).as_posix()
            except ValueError:
                params[name] = path.as_posix()
    return params
