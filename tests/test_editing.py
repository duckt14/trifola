# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Editing a patch without a window: every gesture of the node editor."""

from __future__ import annotations

from pathlib import Path

import pytest

from trifola.cli.commands import LIBRARY
from trifola.engine import editing
from trifola.engine.editing import EditError
from trifola.engine.patch import Link, Patch, PatchNode
from trifola.engine.reference import module_name, new_node_source, node_reference
from trifola.engine.registry import Registry
from trifola_sdk.check import check_node
from trifola_sdk.declaration import Declaration, read_declaration

NODES = Path(__file__).parent / "support" / "nodes"


@pytest.fixture(scope="module")
def registry() -> Registry:
    return Registry([NODES])


def decl(registry: Registry, node_id: str) -> Declaration:
    versions = registry.nodes[node_id]
    return versions[max(versions)]


def lookup_in(registry: Registry) -> editing.Lookup:
    def lookup(node: PatchNode) -> Declaration | None:
        try:
            return registry.resolve(node.node, node.version).declaration
        except LookupError:
            return None

    return lookup


def two_constants_and_add(registry: Registry) -> Patch:
    patch = Patch("t", ())
    patch, a = editing.add_node(patch, decl(registry, "tests.basic.constant"), (0, 0))
    patch, b = editing.add_node(patch, decl(registry, "tests.basic.constant"), (0, 100))
    patch, c = editing.add_node(patch, decl(registry, "tests.basic.add"), (300, 50))
    assert (a, b, c) == ("constant", "constant_2", "add")
    return patch


def test_keys_are_free_and_well_formed(registry: Registry) -> None:
    patch = two_constants_and_add(registry)
    assert editing.free_key(patch, "add") == "add_2"
    assert editing.free_key(patch, "add", taken=["add_2"]) == "add_3"
    with pytest.raises(EditError, match="lower-case"):
        editing.add_node(
            patch, decl(registry, "tests.basic.add"), (0, 0), key="Bad key"
        )
    with pytest.raises(EditError, match="already"):
        editing.add_node(patch, decl(registry, "tests.basic.add"), (0, 0), key="add")


def test_links_are_checked_with_reasons(registry: Registry) -> None:
    lookup = lookup_in(registry)
    patch = two_constants_and_add(registry)
    patch = editing.add_link(patch, Link("constant", "value", "add", "a"), lookup)
    reasons = {
        "itself": Link("add", "total", "add", "a"),
        "no output": Link("constant", "nothing", "add", "b"),
        "no input": Link("constant", "value", "add", "zzz"),
        "already": Link("constant", "value", "add", "a"),
        "not in the patch": Link("ghost", "value", "add", "a"),
    }
    for words, link in reasons.items():
        problem = editing.link_problem(patch, link, lookup)
        assert problem is not None and words.split()[-1] in problem, (words, problem)
    # a second link into a single input replaces the first
    replaced = editing.add_link(patch, Link("constant_2", "value", "add", "a"), lookup)
    assert [k.source for k in replaced.links if k.target_pin == "a"] == ["constant_2"]
    with pytest.raises(EditError, match="itself"):
        editing.add_link(patch, reasons["itself"], lookup)


def test_loops_and_types_are_refused(registry: Registry) -> None:
    lookup = lookup_in(registry)
    patch = two_constants_and_add(registry)
    patch, add2 = editing.add_node(patch, decl(registry, "tests.basic.add"), (600, 50))
    patch = editing.add_link(patch, Link("add", "total", add2, "a"), lookup)
    loop = Link(add2, "total", "add", "a")
    assert "loop" in (editing.link_problem(patch, loop, lookup) or "")
    patch, collect = editing.add_node(
        patch, decl(registry, "tests.basic.collect"), (0, 300)
    )
    wrong = Link(collect, "table", "add", "b")
    assert editing.link_problem(patch, wrong, lookup) == (
        "'table' of Collect gives a table, but 'b' of Add takes a number; "
        "look for a node that gives a number (Help, Pin types lists them)"
    )
    # an input that takes several links keeps them all
    patch = editing.add_link(
        patch, Link("constant", "value", collect, "values"), lookup
    )
    patch = editing.add_link(
        patch, Link("constant_2", "value", collect, "values"), lookup
    )
    assert len([k for k in patch.links if k.target == collect]) == 2
    missing = editing.add_node(
        patch, decl(registry, "tests.basic.add"), (0, 0), key="ghost"
    )[0]
    missing = Patch(
        missing.name,
        tuple(
            PatchNode(n.key, "tests.not.installed", "1.0.0") if n.key == "ghost" else n
            for n in missing.nodes
        ),
    )
    assert "not installed" in (
        editing.link_problem(missing, Link("ghost", "total", "add", "b"), lookup) or ""
    )


def test_removing_renaming_moving(registry: Registry) -> None:
    lookup = lookup_in(registry)
    patch = two_constants_and_add(registry)
    patch = editing.add_link(patch, Link("constant", "value", "add", "a"), lookup)
    renamed = editing.rename_node(patch, "constant", "source")
    assert renamed.links[0].source == "source" and renamed.node("constant") is None
    with pytest.raises(EditError):
        editing.rename_node(patch, "constant", "add")
    assert editing.rename_node(patch, "constant", "constant") is patch
    moved = editing.move_nodes(patch, {"add": (8, 16)})
    assert moved.node("add").position == (8.0, 16.0)  # type: ignore[union-attr]
    gone = editing.remove_nodes(patch, ["constant"])
    assert gone.node("constant") is None and gone.links == ()
    assert editing.remove_links(patch, patch.links).links == ()


def test_parameters_and_environment(registry: Registry) -> None:
    patch = two_constants_and_add(registry)
    patch = editing.set_param(patch, "constant", "value", 3.5)
    assert patch.node("constant").params == {"value": 3.5}  # type: ignore[union-attr]
    patch = editing.reset_param(patch, "constant", "value")
    assert patch.node("constant").params == {}  # type: ignore[union-attr]
    with pytest.raises(EditError):
        editing.set_param(patch, "ghost", "value", 1)
    with pytest.raises(EditError):
        editing.reset_param(patch, "ghost", "value")
    patch = editing.set_environment(patch, "add", "/opt/python")
    assert patch.node("add").environment == "/opt/python"  # type: ignore[union-attr]
    assert editing.set_environment(patch, "add", "").node("add").environment is None  # type: ignore[union-attr]


def test_a_node_dropped_on_a_link_goes_in_the_middle(registry: Registry) -> None:
    lookup = lookup_in(registry)
    patch = two_constants_and_add(registry)
    link = Link("constant", "value", "add", "a")
    patch = editing.add_link(patch, link, lookup)
    patch, middle = editing.add_node(patch, decl(registry, "tests.basic.add"), (150, 0))
    inserted = editing.insert_on_link(patch, link, middle, lookup)
    assert set(inserted.links) == {
        Link("constant", "value", middle, "a"),
        Link(middle, "total", "add", "a"),
    }
    patch, counter = editing.add_node(
        patch, decl(registry, "tests.basic.slow"), (150, 0)
    )
    with pytest.raises(EditError, match="middle"):
        editing.insert_on_link(patch, link, counter, lookup)


def test_ancestors_and_run_to_here(registry: Registry) -> None:
    lookup = lookup_in(registry)
    patch = two_constants_and_add(registry)
    patch = editing.add_link(patch, Link("constant", "value", "add", "a"), lookup)
    patch, other = editing.add_node(patch, decl(registry, "tests.basic.add"), (600, 0))
    patch = editing.add_link(patch, Link("add", "total", other, "a"), lookup)
    assert editing.ancestors(patch, other) == {"add", "constant"}
    assert editing.downstream(patch, "constant") == {"add", other}
    part = editing.up_to(patch, "add")
    assert {n.key for n in part.nodes} == {"constant", "add"}
    assert part.links == (Link("constant", "value", "add", "a"),)


def test_copy_and_paste_rename_and_shift(registry: Registry) -> None:
    lookup = lookup_in(registry)
    patch = two_constants_and_add(registry)
    patch = editing.add_link(patch, Link("constant", "value", "add", "a"), lookup)
    patch = editing.set_param(patch, "constant", "value", 7.0)
    fragment = editing.copy_fragment(patch, ["constant", "add"])
    assert len(fragment["links"]) == 1
    pasted, keys = editing.paste_fragment(patch, fragment)
    assert keys == ["constant_3", "add_2"]
    assert Link("constant_3", "value", "add_2", "a") in pasted.links
    copy = pasted.node("constant_3")
    assert copy is not None and copy.params == {"value": 7.0}
    assert copy.position == (32.0, 32.0)
    with pytest.raises(EditError):
        editing.paste_fragment(patch, {"format": "something else"})
    with pytest.raises(EditError):
        editing.paste_fragment(
            patch, {"format": editing.FRAGMENT_FORMAT, "nodes": [{}]}
        )


def test_frames_live_in_the_view(registry: Registry) -> None:
    patch = two_constants_and_add(registry)
    patch, first = editing.add_frame(patch, "Sources", (0, 0, 300, 200))
    patch, second = editing.add_frame(patch, "Sum", (300, 0, 300, 200))
    assert (first, second) == ("frame_1", "frame_2")
    patch = editing.change_frame(patch, first, title="Inputs", rect=(8, 8, 320, 200))
    found = editing.frames(patch)
    assert found[0].title == "Inputs" and found[0].rect == (8.0, 8.0, 320.0, 200.0)
    again = Patch.from_json(patch.to_json())
    assert editing.frames(again) == found
    patch = editing.remove_frames(patch, [second])
    assert [f.id for f in editing.frames(patch)] == [first]
    damaged = Patch(
        "d", (), view={"frames": [{"id": "x"}, {"id": "y", "rect": [1, 2, 3, 4]}]}
    )
    assert [f.id for f in editing.frames(damaged)] == ["y"]
    assert editing.same_computation(patch, two_constants_and_add(registry))


def test_arrange_puts_nodes_in_columns(registry: Registry) -> None:
    lookup = lookup_in(registry)
    patch = two_constants_and_add(registry)
    patch = editing.add_link(patch, Link("constant", "value", "add", "a"), lookup)
    patch = editing.move_nodes(patch, {"add": (-500, 900)})
    laid = editing.arrange(patch, lambda node: 100.0, width=200, gap_x=40, gap_y=20)
    positions = {n.key: n.position for n in laid.nodes}
    assert positions["add"][0] > positions["constant"][0]
    assert positions["constant"][0] == positions["constant_2"][0]
    assert editing.same_computation(patch, laid)
    tall = editing.arrange(patch, lambda node: 600.0, tallest=900)
    xs = {n.position[0] for n in tall.nodes if n.key.startswith("constant")}
    assert len(xs) == 2  # the column went on in a second one


def test_a_node_carries_its_comment_everywhere(registry: Registry) -> None:
    lookup = lookup_in(registry)
    patch = two_constants_and_add(registry)
    patch = editing.add_link(patch, Link("constant", "value", "add", "a"), lookup)
    commented = editing.set_comment(
        patch, "constant", "  windows of 5 s,\n as in  October "
    )
    node = commented.node("constant")
    assert node is not None and node.comment == "windows of 5 s, as in October"
    # what the patch computes is the same, and the comment goes to disk and back
    assert editing.same_computation(patch, commented)
    document = commented.to_json()
    assert document["nodes"][0]["comment"] == "windows of 5 s, as in October"
    assert "comment" not in document["nodes"][1]  # none: nothing written
    assert Patch.from_json(document) == commented
    # renamed, copied and pasted, the comment follows the node
    renamed = editing.rename_node(commented, "constant", "source")
    source = renamed.node("source")
    assert source is not None and source.comment == node.comment
    fragment = editing.copy_fragment(commented, ["constant"])
    pasted, keys = editing.paste_fragment(commented, fragment)
    copy = pasted.node(keys[0])
    assert copy is not None and copy.comment == node.comment
    # emptied, it is gone; too long, it is refused with the reason
    cleared = editing.set_comment(commented, "constant", "   ")
    assert cleared.node("constant").comment == ""  # type: ignore[union-attr]
    with pytest.raises(EditError, match="at most 160 characters"):
        editing.set_comment(patch, "constant", "x" * 161)
    with pytest.raises(EditError, match="no node"):
        editing.set_comment(patch, "nothing", "hello")


def test_notes_live_in_the_view(registry: Registry) -> None:
    patch = two_constants_and_add(registry)
    patch, first = editing.add_note(patch, "**Sources**", (0, 0, 240, 120))
    patch, second = editing.add_note(patch, "", (300, 0, 240, 120))
    assert (first, second) == ("note_1", "note_2")
    patch = editing.change_note(
        patch, second, text="- one\n- two", rect=(8, 8, 260, 140)
    )
    found = editing.notes(patch)
    assert found[1].text == "- one\n- two" and found[1].rect == (8.0, 8.0, 260.0, 140.0)
    assert editing.notes(Patch.from_json(patch.to_json())) == found
    patch = editing.remove_notes(patch, [first])
    assert [n.id for n in editing.notes(patch)] == [second]
    assert editing.same_computation(patch, two_constants_and_add(registry))
    with pytest.raises(EditError, match="no note"):
        editing.change_note(patch, "note_9", text="x")
    with pytest.raises(EditError, match="at most"):
        editing.add_note(patch, "x" * (editing.NOTE_LIMIT + 1), (0, 0, 1, 1))
    damaged = Patch(
        "d", (), view={"notes": [{"id": "x"}, {"id": "y", "rect": [1, 2, 3, 4]}]}
    )
    assert [n.id for n in editing.notes(damaged)] == ["y"]
    # a patch of revision 1.0 has neither, and reads as before
    old = Patch.from_json({**patch.to_json(), "revision": "1.0", "view": {}})
    assert editing.notes(old) == [] and all(n.comment == "" for n in old.nodes)


def test_arrange_leaves_room_for_comments(registry: Registry) -> None:
    lookup = lookup_in(registry)
    patch = two_constants_and_add(registry)
    patch = editing.add_link(patch, Link("constant", "value", "add", "a"), lookup)
    patch = editing.set_comment(patch, "constant_2", "the second source")

    def above(node: PatchNode) -> float:
        return 24.0 if node.comment else 0.0

    laid = editing.arrange(patch, lambda node: 100.0, gap_y=20, above=above)
    first, second = laid.node("constant"), laid.node("constant_2")
    assert first is not None and second is not None
    # the second node sits lower by its height, the gap and its comment's room
    assert second.position[1] - first.position[1] == 100.0 + 20.0 + 24.0
    # arranging again does not creep upwards or downwards
    again = editing.arrange(laid, lambda node: 100.0, gap_y=20, above=above)
    assert {n.key: n.position for n in again.nodes} == {
        n.key: n.position for n in laid.nodes
    }


def test_node_reference_and_new_node_template(tmp_path: Path) -> None:
    figure = read_declaration(LIBRARY / "figures" / "noise_figure.py")
    page = node_reference(figure)
    assert page.startswith("# Noise figure")
    assert "## Inputs" in page and "## Parameters" in page and "`dpi`" in page
    assert module_name("Pulse rate (µV)") == "pulse_rate_v"
    assert module_name("3 phases") == "node_3_phases"
    path = tmp_path / "pulse_rate.py"
    path.write_text(new_node_source("Pulse rate", "My nodes", "Test project"), "utf-8")
    report = check_node(path)
    assert report.errors == [] and report.example == "ran"
    assert report.node_id == "test_project.nodes.pulse_rate"


def test_overrides_need_a_block_and_a_reason(registry: Registry) -> None:
    patch = two_constants_and_add(registry)
    patch = editing.set_override(patch, "add", "threshold.common", "  same band  ")
    assert patch.overrides_of("add") == {"threshold.common": "same band"}
    again = Patch.from_json(patch.to_json())
    assert again.overrides == patch.overrides
    for rule_id, reason, words in (
        ("threshold.common", " ", "reason"),
        ("band.same", "x", "warning"),
        ("made.up", "x", "no guardrail"),
    ):
        with pytest.raises(EditError, match=words):
            editing.set_override(patch, "add", rule_id, reason)
    with pytest.raises(EditError):
        editing.set_override(patch, "ghost", "threshold.common", "x")
    renamed = editing.rename_node(patch, "add", "sum")
    assert renamed.overrides_of("sum") == {"threshold.common": "same band"}
    assert editing.remove_nodes(patch, ["add"]).overrides == ()
    assert editing.clear_override(patch, "add", "threshold.common").overrides == ()
