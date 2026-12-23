# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Polish R3.2: routers and viewers, nodes that compute nothing.

The promise checked here: a patch with routers and viewers plans, runs and
fingerprints exactly as the same patch without them, and its results are
the very same files in the cache.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from trifola.engine import editing, passive
from trifola.engine.editing import EditError
from trifola.engine.patch import Link, Patch, PatchNode
from trifola.engine.registry import Registry
from trifola.engine.runner import Engine, State
from trifola_sdk.declaration import Declaration

NODES = Path(__file__).parent / "support" / "nodes"


@pytest.fixture(scope="module")
def registry() -> Registry:
    return Registry([NODES])


def lookup_in(registry: Registry) -> editing.Lookup:
    def lookup(node: PatchNode) -> Declaration | None:
        try:
            return registry.resolve(node.node, node.version).declaration
        except LookupError:
            return None

    return lookup


def node(key: str, name: str, **params: float) -> PatchNode:
    return PatchNode(key, f"tests.basic.{name}", "1.0.0", dict(params))


PLAIN = Patch(
    "sum",
    (
        node("a", "constant", value=2.0),
        node("b", "constant", value=5.0),
        node("add", "add"),
        PatchNode("triple", "tests.basic.triple", "1.0.0", {}),
    ),
    (
        Link("a", "value", "add", "a"),
        Link("b", "value", "add", "b"),
        Link("add", "total", "triple", "value"),
    ),
)


def routed(registry: Registry) -> Patch:
    """PLAIN with a's link through two routers and a viewer on the total."""
    lookup = lookup_in(registry)
    patch, first = editing.insert_router(
        PLAIN, Link("a", "value", "add", "a"), (100, 0), lookup
    )
    patch, second = editing.insert_router(
        patch, Link(first, "out_1", "add", "a"), (150, 0), lookup
    )
    patch, viewer = editing.add_node(patch, passive.VIEWER_DECLARATION, (400, 0))
    patch = editing.add_link(patch, Link("add", "total", viewer, "in"), lookup)
    assert (first, second, viewer) == ("router", "router_2", "viewer")
    return patch


def test_flattening_gives_back_the_plain_patch(registry: Registry) -> None:
    patch = routed(registry)
    assert len(patch.nodes) == 7
    flat = passive.flatten(patch)
    assert {n.key for n in flat.nodes} == {n.key for n in PLAIN.nodes}
    assert set(flat.links) == set(PLAIN.links)
    assert editing.same_computation(patch, PLAIN)
    assert passive.flatten(PLAIN) is PLAIN
    # and the file says so: revision 1.2, the nodes with their own identifiers
    document = patch.to_json()
    assert document["revision"] == "1.2"
    kinds = {n["key"]: n["node"] for n in document["nodes"]}
    assert kinds["router"] == passive.ROUTER and kinds["viewer"] == passive.VIEWER
    assert Patch.from_json(document) == patch


def test_routers_and_viewers_change_nothing_in_a_run(
    registry: Registry, tmp_path: Path
) -> None:
    engine = Engine(tmp_path, registry, workers=2)
    patch = routed(registry)
    plan, plain = engine.plan(patch), engine.plan(PLAIN)
    assert plan.order == plain.order
    assert {k: n.fingerprint for k, n in plan.nodes.items()} == {
        k: n.fingerprint for k, n in plain.nodes.items()
    }
    first = engine.run(PLAIN)
    assert first.ok and first.output("triple", "value").value == 21.0
    second = engine.run(patch)  # the same results, from the cache
    assert {o.state for o in second.outcomes.values()} == {State.CACHED}
    assert set(second.outcomes) == {"a", "b", "add", "triple"}


def test_a_router_carries_the_type_that_reaches_it(registry: Registry) -> None:
    lookup = lookup_in(registry)
    patch, router = editing.add_node(PLAIN, passive.ROUTER_DECLARATION, (0, 0))
    empty = passive.lookup_in(patch, lookup)(patch.node(router))  # type: ignore[arg-type]
    assert empty is not None
    assert empty.inputs["in"].type == passive.ANY
    assert list(empty.outputs) == ["out_1"]
    patch = editing.add_link(patch, Link("a", "value", router, "in"), lookup)
    patch = editing.add_link(patch, Link(router, "out_1", "triple", "value"), lookup)
    found = passive.lookup_in(patch, lookup)(patch.node(router))  # type: ignore[arg-type]
    assert found is not None
    assert found.inputs["in"].type == "Scalar"
    assert list(found.outputs) == ["out_1", "out_2"]  # always one free
    assert {p.type for p in found.outputs.values()} == {"Scalar"}
    # the free output takes a link, and another free one appears
    patch = editing.add_link(patch, Link(router, "out_2", "add", "b"), lookup)
    assert passive.output_names(patch, router) == ["out_1", "out_2", "out_3"]
    # a gap left by a removed link is the next free one
    patch = editing.remove_links(patch, [Link(router, "out_1", "triple", "value")])
    assert passive.output_names(patch, router) == ["out_2", "out_1"]
    assert passive.ends(patch, router) == [("add", "b")]


def test_a_router_refuses_a_type_its_inputs_would_refuse(
    registry: Registry, tmp_path: Path
) -> None:
    lookup = lookup_in(registry)
    patch = routed(registry)
    # a viewer takes anything; a router fed by a Scalar keeps feeding Scalars
    assert (
        editing.link_problem(patch, Link("a", "value", "viewer", "in"), lookup) is None
    )
    assert passive.carried(patch, "router_2", "out_1", lookup) == "Scalar"
    with pytest.raises(EditError, match="has no output"):
        editing.add_link(patch, Link("router", "out_9", "triple", "value"), lookup)
    # an input of one link: the router's input is replaced, not doubled
    patch = editing.add_link(patch, Link("b", "value", "router", "in"), lookup)
    assert passive.origin(patch, "router_2", "out_1") == ("b", "value")
    assert sum(1 for k in patch.links if k.target == "router") == 1


def test_removing_a_router_keeps_the_links_joined(registry: Registry) -> None:
    patch = routed(registry)
    without = editing.remove_nodes(patch, ["router"])
    assert Link("a", "value", "router_2", "in") in without.links
    assert editing.same_computation(without, PLAIN)
    both = editing.remove_nodes(patch, ["router", "router_2", "viewer"])
    assert set(both.links) == set(PLAIN.links)
    # a router whose source goes takes its links with it
    gone = editing.remove_nodes(patch, ["a"])
    assert not any(k.target == "router" for k in gone.links)
    assert passive.flatten(gone).links == tuple(
        k for k in PLAIN.links if k.source != "a"
    )


def test_a_router_with_nothing_arriving_leaves_its_input_unlinked(
    registry: Registry, tmp_path: Path
) -> None:
    lookup = lookup_in(registry)
    patch, router = editing.add_node(PLAIN, passive.ROUTER_DECLARATION, (0, 0))
    patch = editing.remove_links(patch, [Link("add", "total", "triple", "value")])
    patch = editing.add_link(patch, Link(router, "out_1", "triple", "value"), lookup)
    assert passive.carried(patch, router, "out_1", lookup) == passive.ANY
    flat = passive.flatten(patch)
    assert not any(k.target == "triple" for k in flat.links)
    problems = []
    try:
        Engine(tmp_path, registry).plan(patch)
    except Exception as problem:
        problems.append(str(problem))
    assert problems and "triple: required input 'value' is not linked" in problems[0]
