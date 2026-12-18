# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Nodes that compute nothing: the router and the viewer (R3.2).

Both sit in a patch like any node, so that links, selection, undo, copy and
paste treat them as nodes; but neither ever runs.

* The **router** tidies links. It has one input and as many outputs as the
  links leaving it, plus one free: each output carries what arrives at the
  input, whatever its type. Routers may follow one another.
* The **viewer** shows a result on the canvas. It has one input, of any
  type, and no output.

Before a patch is planned it is *flattened*: each link that passes through
routers becomes the link from where it really starts to where it really
ends, and routers and viewers go. A patch with routers and viewers therefore
plans, runs and fingerprints exactly as the same patch without them, and its
results are the same files in the cache.

The pins of a router depend on the patch (how many links leave it, what type
arrives), so its declaration is made on demand by :func:`lookup_in`.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import replace

from mycelia.engine.patch import Link, Patch, PatchNode
from mycelia_sdk import __version__ as SDK_VERSION  # noqa: N812
from mycelia_sdk.declaration import Declaration, Pin
from mycelia_sdk.types import ANY as TYPE_ANY

ROUTER = "mycelia.patch.router"
VIEWER = "mycelia.patch.viewer"
VERSION = "1.0.0"
ANY = TYPE_ANY
"""The type of a pin that takes whatever comes: a viewer's input, a router
before anything reaches it."""
INPUT = "in"

_OUTPUT = re.compile(r"^out_([1-9][0-9]*)$")

Lookup = Callable[[PatchNode], Declaration | None]


def is_passive(node: PatchNode | None) -> bool:
    """Whether a node is a router or a viewer."""
    return node is not None and node.node in (ROUTER, VIEWER)


def is_router(node: PatchNode | None) -> bool:
    """Whether a node is a router."""
    return node is not None and node.node == ROUTER


def is_viewer(node: PatchNode | None) -> bool:
    """Whether a node is a viewer."""
    return node is not None and node.node == VIEWER


def accepts(source: str, target: str) -> bool:
    """Whether a type may feed another, with :data:`ANY` taking anything."""
    return ANY in (source, target) or source == target


# ---------------------------------------------------------------- routing --


def feeding(patch: Patch, key: str) -> Link | None:
    """The link arriving at a router's or a viewer's input."""
    return next(
        (k for k in patch.links if k.target == key and k.target_pin == INPUT), None
    )


def origin(patch: Patch, key: str, pin: str) -> tuple[str, str] | None:
    """Where what leaves ``key.pin`` really comes from, through any routers.

    ``None`` if a router on the way has nothing arriving.
    """
    seen: set[str] = set()
    while True:
        node = patch.node(key)
        if not is_router(node):
            return (key, pin)
        if key in seen:  # pragma: no cover - links never close a loop
            return None
        seen.add(key)
        link = feeding(patch, key)
        if link is None:
            return None
        key, pin = link.source, link.source_pin


def ends(patch: Patch, key: str) -> list[tuple[str, str]]:
    """The inputs a router feeds in the end, through any routers after it."""
    found: list[tuple[str, str]] = []
    frontier = [key]
    seen: set[str] = set()
    while frontier:
        current = frontier.pop()
        if current in seen:
            continue
        seen.add(current)
        for link in patch.links:
            if link.source != current:
                continue
            target = patch.node(link.target)
            if is_router(target):
                frontier.append(link.target)
            else:
                found.append((link.target, link.target_pin))
    return found


def carried(patch: Patch, key: str, pin: str, lookup: Lookup) -> str:
    """The type that leaves ``key.pin``; :data:`ANY` if nothing arrives yet."""
    start = origin(patch, key, pin)
    if start is None:
        return ANY
    node = patch.node(start[0])
    declaration = lookup(node) if node is not None and not is_passive(node) else None
    if declaration is None or start[1] not in declaration.outputs:
        return ANY
    return declaration.outputs[start[1]].type


def output_names(patch: Patch, key: str) -> list[str]:
    """A router's outputs: those with links leaving them, then one free."""
    used = {k.source_pin for k in patch.links if k.source == key}
    numbers = sorted(int(m.group(1)) for p in used if (m := _OUTPUT.match(p)))
    free = 1
    while free in numbers:
        free += 1
    return [f"out_{n}" for n in numbers] + [f"out_{free}"]


# ---------------------------------------------------------- declarations --


ROUTER_IN = "What arrives here leaves, unchanged, from every output."
ROUTER_OUT = "A copy of what arrives at the input; one link each, one always free."
VIEWER_IN = "The result to show inside the viewer, of any type."


SUMMARIES = {
    ROUTER: {
        "does": "Passes what arrives at its input on to several links, unchanged.",
        "when": "To tidy a patch where one result goes to many nodes.",
        "gives": "Nothing new: the same value, on each of its outputs.",
    },
    VIEWER: {
        "does": "Shows a result on the canvas, beside the patch.",
        "when": "To keep an eye on a result while you work.",
        "gives": "Nothing to link: it only shows.",
    },
}
"""The three plain lines of the passive nodes."""


def _base(node_id: str, name: str, doc: str, incoming: str) -> Declaration:
    return Declaration(
        id=node_id,
        name=name,
        category="Patch",
        version=VERSION,
        sdk=SDK_VERSION,
        inputs={
            INPUT: Pin(INPUT, ANY, optional=True, label="In", description=incoming)
        },
        outputs={},
        doc=doc,
        summary=SUMMARIES[node_id],
    )


ROUTER_DECLARATION = replace(
    _base(
        ROUTER,
        "Router",
        "Tidies links: what arrives at its input leaves from each of its "
        "outputs, one link each, with always one free. It computes nothing, "
        "and the run passes through it as if it were not there.",
        ROUTER_IN,
    ),
    outputs={"out_1": Pin("out_1", ANY, description=ROUTER_OUT)},
)
VIEWER_DECLARATION = _base(
    VIEWER,
    "Viewer",
    "Shows a result on the canvas: a figure, a number, a verdict, the first "
    "rows of a table, a recording, a section of the report. It computes "
    "nothing; after a run it shows what arrived, faded when the patch has "
    "changed since.",
    VIEWER_IN,
)
DECLARATIONS = {ROUTER: ROUTER_DECLARATION, VIEWER: VIEWER_DECLARATION}


def declaration(patch: Patch, node: PatchNode, lookup: Lookup) -> Declaration:
    """The pins a router or a viewer has in this patch."""
    if is_viewer(node):
        link = feeding(patch, node.key)
        kind = carried(patch, link.source, link.source_pin, lookup) if link else ANY
        return replace(
            VIEWER_DECLARATION,
            inputs={INPUT: Pin(INPUT, kind, optional=True, description=VIEWER_IN)},
        )
    kind = carried(patch, node.key, "out_1", lookup)
    return replace(
        ROUTER_DECLARATION,
        inputs={INPUT: Pin(INPUT, kind, optional=True, description=ROUTER_IN)},
        outputs={
            name: Pin(name, kind, description=ROUTER_OUT)
            for name in output_names(patch, node.key)
        },
    )


def lookup_in(patch: Patch, lookup: Lookup) -> Lookup:
    """``lookup``, which also knows the routers and viewers of ``patch``."""

    def find(node: PatchNode) -> Declaration | None:
        if is_passive(node):
            return declaration(patch, node, lookup)
        return lookup(node)

    return find


# ------------------------------------------------------------- flattening --


def flatten(patch: Patch) -> Patch:
    """The patch as the engine sees it: no routers, no viewers.

    A link leaving a router becomes a link from the router's origin; a link
    whose router has nothing arriving is dropped (its input is then simply
    not linked); links into routers and viewers go with them.
    """
    if not any(is_passive(n) for n in patch.nodes):
        return patch
    links: list[Link] = []
    for link in patch.links:
        target = patch.node(link.target)
        if target is None or is_passive(target):
            continue
        start = origin(patch, link.source, link.source_pin)
        if start is None:
            continue
        direct = Link(start[0], start[1], link.target, link.target_pin)
        if direct not in links:
            links.append(direct)
    return replace(
        patch,
        nodes=tuple(n for n in patch.nodes if not is_passive(n)),
        links=tuple(links),
    )


def dissolve(patch: Patch, keys: set[str]) -> tuple[Link, ...]:
    """The links that keep the run unchanged when the routers in ``keys`` go.

    Each link leaving a router that goes is made again from the router's
    origin, unless the origin or the target goes too.
    """
    kept: list[Link] = []
    for link in patch.links:
        if link.source in keys or link.target in keys:
            source = patch.node(link.source)
            if link.source in keys and is_router(source) and link.target not in keys:
                start = origin(patch, link.source, link.source_pin)
                if start is not None and start[0] not in keys:
                    direct = Link(start[0], start[1], link.target, link.target_pin)
                    if direct not in kept and direct not in patch.links:
                        kept.append(direct)
            continue
        kept.append(link)
    return tuple(kept)


__all__ = [
    "ANY",
    "DECLARATIONS",
    "INPUT",
    "ROUTER",
    "ROUTER_DECLARATION",
    "VERSION",
    "VIEWER",
    "VIEWER_DECLARATION",
    "accepts",
    "carried",
    "declaration",
    "dissolve",
    "ends",
    "feeding",
    "flatten",
    "is_passive",
    "is_router",
    "is_viewer",
    "lookup_in",
    "origin",
    "output_names",
]
