# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Editing a patch: every change the node editor can make, without Qt.

A :class:`~mycelia.engine.patch.Patch` is immutable; each function here takes
one and returns a changed copy. The editor keeps the copies for undo, and the
tests can drive every edit without a window. Links are checked here the way
the plan checks them, so a link the editor accepts is one the engine will
run, and a link it refuses comes with the reason, in words.

Comment frames live in ``patch.view["frames"]`` and notes in
``patch.view["notes"]``; a node's short comment is the node's ``comment``.
All three are part of how a patch reads, never of what it computes.
"""

from __future__ import annotations

import copy
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from typing import Any

from mycelia.engine import passive
from mycelia.engine.patch import Link, Override, Patch, PatchError, PatchNode
from mycelia_sdk.declaration import Declaration
from mycelia_sdk.types import compatible, type_phrase

FRAGMENT_FORMAT = "mycelia-fragment"
"""What the editor puts on the clipboard: some nodes and the links among them."""

_KEY = re.compile(r"^[a-z][a-z0-9_]*$")

Lookup = Callable[[PatchNode], Declaration | None]
"""Finds the declaration of a patch node, or ``None`` if it is not installed."""


class EditError(ValueError):
    """An edit that cannot be made, with the reason for people."""


COMMENT_LIMIT = 160
"""The longest comment above a node: one short line."""

NOTE_LIMIT = 10_000
"""The longest note: a few paragraphs, not a document."""


@dataclass(frozen=True)
class Frame:
    """A comment frame on the canvas."""

    id: str
    title: str
    rect: tuple[float, float, float, float]
    text: str = ""
    """What the step in the frame does and why, under the title."""


@dataclass(frozen=True)
class Note:
    """A free note on the canvas, written in light Markdown."""

    id: str
    text: str
    rect: tuple[float, float, float, float]


# ------------------------------------------------------------------- keys --


def base_key(node_id: str) -> str:
    """The key a new node starts from: the last part of its identifier."""
    return node_id.rsplit(".", 1)[-1]


def free_key(patch: Patch, base: str, taken: Iterable[str] = ()) -> str:
    """``base`` if unused, else ``base_2``, ``base_3`` and so on."""
    used = {n.key for n in patch.nodes} | set(taken)
    if base not in used:
        return base
    number = 2
    while f"{base}_{number}" in used:
        number += 1
    return f"{base}_{number}"


def check_key(patch: Patch, key: str, current: str | None = None) -> None:
    """Refuse a key that is malformed or already used by another node."""
    if not _KEY.match(key):
        raise EditError(
            "a key starts with a lower-case letter and has only lower-case "
            "letters, digits and underscores"
        )
    if key != current and patch.node(key) is not None:
        raise EditError(f"another node is already called '{key}'")


# ------------------------------------------------------------------ nodes --


def add_node(
    patch: Patch,
    declaration: Declaration,
    position: tuple[float, float],
    key: str | None = None,
    params: dict[str, Any] | None = None,
) -> tuple[Patch, str]:
    """A copy with a new node; returns it with the node's key."""
    chosen = key or free_key(patch, base_key(declaration.id))
    check_key(patch, chosen)
    node = PatchNode(
        chosen,
        declaration.id,
        declaration.version,
        dict(params or {}),
        (float(position[0]), float(position[1])),
    )
    return replace(patch, nodes=(*patch.nodes, node)), chosen


def remove_nodes(patch: Patch, keys: Iterable[str]) -> Patch:
    """A copy without some nodes and every link that touches them.

    A router that goes leaves its links joined: what it fed is fed again
    from where its input came, so that removing it changes nothing in what
    the patch computes.
    """
    gone = set(keys)
    return replace(
        patch,
        nodes=tuple(n for n in patch.nodes if n.key not in gone),
        links=passive.dissolve(patch, gone),
        overrides=tuple(o for o in patch.overrides if o.node not in gone),
    )


def insert_router(
    patch: Patch, link: Link, position: tuple[float, float], lookup: Lookup
) -> tuple[Patch, str]:
    """A copy where a router cuts ``link`` in two at ``position``."""
    changed, key = add_node(patch, passive.ROUTER_DECLARATION, position)
    return insert_on_link(changed, link, key, lookup), key


def move_nodes(patch: Patch, positions: dict[str, tuple[float, float]]) -> Patch:
    """A copy with some nodes elsewhere on the canvas."""
    return replace(
        patch,
        nodes=tuple(
            replace(
                n, position=(float(positions[n.key][0]), float(positions[n.key][1]))
            )
            if n.key in positions
            else n
            for n in patch.nodes
        ),
    )


def rename_node(patch: Patch, old: str, new: str) -> Patch:
    """A copy where a node has another key; its links follow it.

    The key enters the node's seed, so renaming a node that draws random
    numbers changes its results: the editor says so.
    """
    if patch.node(old) is None:
        raise EditError(f"the patch has no node '{old}'")
    if old == new:
        return patch
    check_key(patch, new, current=old)
    return replace(
        patch,
        nodes=tuple(replace(n, key=new) if n.key == old else n for n in patch.nodes),
        links=tuple(
            replace(
                k,
                source=new if k.source == old else k.source,
                target=new if k.target == old else k.target,
            )
            for k in patch.links
        ),
        overrides=tuple(
            replace(o, node=new) if o.node == old else o for o in patch.overrides
        ),
    )


def set_comment(patch: Patch, key: str, text: str) -> Patch:
    """A copy where a node has another short comment (empty: none).

    Line breaks become spaces: the comment is one line above the node.

    Raises:
        EditError: If the node is missing or the comment too long.
    """
    if patch.node(key) is None:
        raise EditError(f"the patch has no node '{key}'")
    line = " ".join(text.split())
    if len(line) > COMMENT_LIMIT:
        raise EditError(
            f"a comment above a node holds at most {COMMENT_LIMIT} characters; "
            "a longer text belongs in a note"
        )
    return replace(
        patch,
        nodes=tuple(
            replace(n, comment=line) if n.key == key else n for n in patch.nodes
        ),
    )


def set_override(patch: Patch, key: str, rule_id: str, reason: str) -> Patch:
    """A copy where a ``block`` guardrail is overridden on a node, with a reason.

    Raises:
        EditError: If the node or the rule is unknown, the rule is not a
            block, or the reason is empty.
    """
    from mycelia_sdk.guardrails import RULES

    if patch.node(key) is None:
        raise EditError(f"the patch has no node '{key}'")
    found = RULES.get(rule_id)
    if found is None:
        raise EditError(f"there is no guardrail '{rule_id}'")
    if found.grade != "block":
        raise EditError(
            f"'{found.title}' is a {found.grade}: there is nothing to override"
        )
    if not reason.strip():
        raise EditError("overriding a guardrail needs a reason in writing")
    kept = tuple(
        o for o in patch.overrides if not (o.node == key and o.rule == rule_id)
    )
    return replace(patch, overrides=(*kept, Override(key, rule_id, reason.strip())))


def clear_override(patch: Patch, key: str, rule_id: str) -> Patch:
    """A copy where a node respects a guardrail again."""
    return replace(
        patch,
        overrides=tuple(
            o for o in patch.overrides if not (o.node == key and o.rule == rule_id)
        ),
    )


def set_param(patch: Patch, key: str, name: str, value: Any) -> Patch:
    """A copy with one parameter of one node set."""
    try:
        return patch.with_params(key, **{name: value})
    except PatchError as problem:
        raise EditError(str(problem)) from None


def set_params(patch: Patch, key: str, values: dict[str, Any]) -> Patch:
    """A copy with several parameters of one node set at once (a preset)."""
    try:
        return patch.with_params(key, **values)
    except PatchError as problem:
        raise EditError(str(problem)) from None


def reset_param(patch: Patch, key: str, name: str) -> Patch:
    """A copy where a parameter goes back to the node's default."""
    node = patch.node(key)
    if node is None:
        raise EditError(f"the patch has no node '{key}'")
    params = {k: v for k, v in node.params.items() if k != name}
    return replace(
        patch,
        nodes=tuple(
            replace(n, params=params) if n.key == key else n for n in patch.nodes
        ),
    )


def set_environment(patch: Patch, key: str, python: str | None) -> Patch:
    """A copy where a node runs in its own interpreter (``None``: the usual one)."""
    return replace(
        patch,
        nodes=tuple(
            replace(n, environment=python or None) if n.key == key else n
            for n in patch.nodes
        ),
    )


# ------------------------------------------------------------------ links --


def downstream(patch: Patch, key: str) -> set[str]:
    """Every node fed, directly or not, by ``key``."""
    found: set[str] = set()
    frontier = [key]
    while frontier:
        current = frontier.pop()
        for link in patch.links:
            if link.source == current and link.target not in found:
                found.add(link.target)
                frontier.append(link.target)
    return found


def ancestors(patch: Patch, key: str) -> set[str]:
    """Every node that feeds, directly or not, ``key``."""
    found: set[str] = set()
    frontier = [key]
    while frontier:
        current = frontier.pop()
        for link in patch.links:
            if link.target == current and link.source not in found:
                found.add(link.source)
                frontier.append(link.source)
    return found


def link_problem(patch: Patch, link: Link, lookup: Lookup) -> str | None:
    """Why a link cannot be made, or ``None`` if it can.

    The reason is written for the person dragging the link: what each pin
    carries, in the names the interface shows, and what to link instead when
    one of the two nodes has a pin that fits. Routers and viewers take any
    type; a router then carries the type that reaches it, and cannot be
    given another one that an input it already feeds would refuse.
    """
    source, target = patch.node(link.source), patch.node(link.target)
    if source is None or target is None:
        return "one of the two nodes is no longer in the patch"
    if link.source == link.target:
        return "a node cannot take its own result: it would depend on itself"
    lookup = passive.lookup_in(patch, lookup)
    out_decl, in_decl = lookup(source), lookup(target)
    if out_decl is None or in_decl is None:
        return "one of the two nodes is not installed, so its pins are unknown"
    out = out_decl.outputs.get(link.source_pin)
    into = in_decl.inputs.get(link.target_pin)
    if out is None:
        return f"'{link.source}' has no output '{link.source_pin}'"
    if into is None:
        return f"'{link.target}' has no input '{link.target_pin}'"
    if not passive.accepts(out.type, into.type) and not passive.is_passive(target):
        return mismatch(link, out_decl, in_decl)
    if passive.is_router(target) and out.type != passive.ANY:
        for key, pin in passive.ends(patch, link.target):
            end = patch.node(key)
            end_decl = lookup(end) if end is not None else None
            wanted = end_decl.inputs.get(pin) if end_decl is not None else None
            if wanted is not None and not passive.accepts(out.type, wanted.type):
                return (
                    f"the router already passes its input on to '{key}', which "
                    f"takes {type_phrase(wanted.type)}, not {type_phrase(out.type)}: "
                    "a router carries one type only"
                )
    if link.source in downstream(patch, link.target):
        return "the link would close a loop: a result would depend on itself"
    if link in patch.links:
        return "these two pins are already linked"
    return None


def mismatch(link: Link, out_decl: Declaration, in_decl: Declaration) -> str:
    """Why an output cannot feed an input of another type, and what would.

    "'Counts and rates' of Rate comparison gives a table, but 'Pulses' of
    Polarity takes events; look for a node that gives events (Help, Pin
    types lists them)". When one of the two nodes has a pin that fits, the advice
    names it.
    """
    out = out_decl.outputs[link.source_pin]
    into = in_decl.inputs[link.target_pin]
    gives = f"'{out.label or out.name}' of {out_decl.name}"
    gives += f" gives {type_phrase(out.type)}"
    takes = f"'{into.label or into.name}' of {in_decl.name}"
    takes += f" takes {type_phrase(into.type)}"
    other_out = next(
        (
            pin
            for pin in out_decl.outputs.values()
            if passive.accepts(pin.type, into.type)
        ),
        None,
    )
    other_in = next(
        (pin for pin in in_decl.inputs.values() if passive.accepts(out.type, pin.type)),
        None,
    )
    if other_out is not None:
        advice = (
            f"its output '{other_out.label or other_out.name}' gives "
            f"{type_phrase(other_out.type)}: link that one instead"
        )
    elif other_in is not None:
        advice = (
            f"{in_decl.name}'s input '{other_in.label or other_in.name}' takes "
            f"{type_phrase(other_in.type)}: link to that one instead"
        )
    else:
        advice = (
            f"look for a node that gives {type_phrase(into.type)} (Help, Pin "
            "types lists them)"
        )
    return f"{gives}, but {takes}; {advice}"


def add_link(patch: Patch, link: Link, lookup: Lookup) -> Patch:
    """A copy with a new link.

    An input that takes one link only loses the link it had, as in every node
    editor: the new link replaces it.

    Raises:
        EditError: With the reason, if the link cannot be made.
    """
    problem = link_problem(patch, link, lookup)
    if problem:
        raise EditError(problem)
    target = patch.node(link.target)
    assert target is not None
    declaration = passive.lookup_in(patch, lookup)(target)
    assert declaration is not None
    links = patch.links
    if not declaration.inputs[link.target_pin].multiple:
        links = tuple(
            k
            for k in links
            if not (k.target == link.target and k.target_pin == link.target_pin)
        )
    return replace(patch, links=(*links, link))


def remove_links(patch: Patch, links: Iterable[Link]) -> Patch:
    """A copy without some links."""
    gone = set(links)
    return replace(patch, links=tuple(k for k in patch.links if k not in gone))


def insert_on_link(patch: Patch, link: Link, key: str, lookup: Lookup) -> Patch:
    """A copy where node ``key`` sits in the middle of ``link``.

    The node's first input of the link's type takes the link's source, and
    its first output of the type the link's target expects feeds the target.

    Raises:
        EditError: If the node has no such input or output.
    """
    node, source, target = (
        patch.node(key),
        patch.node(link.source),
        patch.node(link.target),
    )
    if node is None or source is None or target is None:
        raise EditError("the node or the link is no longer in the patch")
    if passive.is_router(node):
        changed = remove_links(patch, [link])
        changed = add_link(
            changed, Link(link.source, link.source_pin, key, passive.INPUT), lookup
        )
        free = passive.output_names(changed, key)[-1]
        return add_link(changed, Link(key, free, link.target, link.target_pin), lookup)
    lookup = passive.lookup_in(patch, lookup)
    declaration, out_decl, in_decl = lookup(node), lookup(source), lookup(target)
    if declaration is None or out_decl is None or in_decl is None:
        raise EditError("one of the nodes is not installed")
    carried = out_decl.outputs[link.source_pin].type
    expected = in_decl.inputs[link.target_pin].type
    into = next(
        (n for n, p in declaration.inputs.items() if compatible(carried, p.type)), None
    )
    out = next(
        (n for n, p in declaration.outputs.items() if compatible(p.type, expected)),
        None,
    )
    if into is None or out is None:
        raise EditError(
            f"'{key}' cannot go in the middle: it needs an input for a {carried} "
            f"and an output for a {expected}"
        )
    changed = remove_links(patch, [link])
    changed = add_link(changed, Link(link.source, link.source_pin, key, into), lookup)
    return add_link(changed, Link(key, out, link.target, link.target_pin), lookup)


def links_of(patch: Patch, key: str) -> list[Link]:
    """Every link that touches a node."""
    return [k for k in patch.links if key in (k.source, k.target)]


def subpatch(patch: Patch, keys: Iterable[str]) -> Patch:
    """A copy with only some nodes and the links among them (for *Run to here*)."""
    kept = set(keys)
    return replace(
        patch,
        nodes=tuple(n for n in patch.nodes if n.key in kept),
        links=tuple(k for k in patch.links if k.source in kept and k.target in kept),
    )


def up_to(patch: Patch, key: str) -> Patch:
    """The part of the patch a node needs: itself and what feeds it."""
    return subpatch(patch, {key} | ancestors(patch, key))


# ------------------------------------------------------- copy and paste --


def copy_fragment(patch: Patch, keys: Iterable[str]) -> dict[str, Any]:
    """Some nodes and the links among them, as JSON for the clipboard."""
    part = subpatch(patch, keys)
    document = part.to_json()
    return {
        "format": FRAGMENT_FORMAT,
        "nodes": document["nodes"],
        "links": document["links"],
    }


def paste_fragment(
    patch: Patch, fragment: Any, offset: tuple[float, float] = (32.0, 32.0)
) -> tuple[Patch, list[str]]:
    """A copy with a fragment added, keys renamed where taken, nodes shifted.

    Raises:
        EditError: If the fragment is not one.
    """
    if not isinstance(fragment, dict) or fragment.get("format") != FRAGMENT_FORMAT:
        raise EditError("the clipboard holds no MYCELIA nodes")
    try:
        part = Patch.from_json(
            {
                "format": "mycelia-patch",
                "revision": "1.0",
                "nodes": fragment["nodes"],
                "links": fragment.get("links", []),
            }
        )
    except (PatchError, KeyError) as problem:
        raise EditError(f"the clipboard holds damaged nodes: {problem}") from None
    renamed: dict[str, str] = {}
    for node in part.nodes:
        base = re.sub(r"_\d+$", "", node.key) or node.key
        renamed[node.key] = free_key(patch, base, renamed.values())
    nodes = tuple(
        replace(
            n,
            key=renamed[n.key],
            params=copy.deepcopy(n.params),
            position=(n.position[0] + offset[0], n.position[1] + offset[1]),
        )
        for n in part.nodes
    )
    links = tuple(
        Link(renamed[k.source], k.source_pin, renamed[k.target], k.target_pin)
        for k in part.links
    )
    changed = replace(patch, nodes=(*patch.nodes, *nodes), links=(*patch.links, *links))
    return changed, [n.key for n in nodes]


# ----------------------------------------------------------------- frames --


def frames(patch: Patch) -> list[Frame]:
    """The comment frames of a patch."""
    found = []
    for raw in patch.view.get("frames", []):
        try:
            x, y, w, h = (float(v) for v in raw["rect"])
            found.append(
                Frame(
                    str(raw["id"]),
                    str(raw.get("title", "")),
                    (x, y, w, h),
                    str(raw.get("text", "")),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return found


def _with_frames(patch: Patch, items: list[Frame]) -> Patch:
    view = {
        **patch.view,
        "frames": [
            {
                "id": f.id,
                "title": f.title,
                "rect": list(f.rect),
                **({"text": f.text} if f.text else {}),
            }
            for f in items
        ],
    }
    return replace(patch, view=view)


def add_frame(
    patch: Patch, title: str, rect: tuple[float, float, float, float]
) -> tuple[Patch, str]:
    """A copy with a new comment frame; returns it with the frame's id."""
    existing = {f.id for f in frames(patch)}
    number = 1
    while f"frame_{number}" in existing:
        number += 1
    frame = Frame(f"frame_{number}", title, rect)
    return _with_frames(patch, [*frames(patch), frame]), frame.id


def change_frame(
    patch: Patch,
    frame_id: str,
    title: str | None = None,
    rect: tuple[float, float, float, float] | None = None,
    text: str | None = None,
) -> Patch:
    """A copy where a frame has another title, place or text."""
    return _with_frames(
        patch,
        [
            replace(
                f,
                title=f.title if title is None else title,
                rect=f.rect if rect is None else rect,
                text=f.text if text is None else text,
            )
            if f.id == frame_id
            else f
            for f in frames(patch)
        ],
    )


def remove_frames(patch: Patch, ids: Iterable[str]) -> Patch:
    """A copy without some frames (the nodes inside stay)."""
    gone = set(ids)
    return _with_frames(patch, [f for f in frames(patch) if f.id not in gone])


# ------------------------------------------------------------------ notes --


def notes(patch: Patch) -> list[Note]:
    """The notes of a patch."""
    found = []
    for raw in patch.view.get("notes", []):
        try:
            x, y, w, h = (float(v) for v in raw["rect"])
            found.append(Note(str(raw["id"]), str(raw.get("text", "")), (x, y, w, h)))
        except (KeyError, TypeError, ValueError):
            continue
    return found


def _with_notes(patch: Patch, items: list[Note]) -> Patch:
    view = {
        **patch.view,
        "notes": [{"id": n.id, "text": n.text, "rect": list(n.rect)} for n in items],
    }
    return replace(patch, view=view)


def _check_note(text: str) -> None:
    if len(text) > NOTE_LIMIT:
        raise EditError(
            f"a note holds at most {NOTE_LIMIT} characters; "
            "a longer text belongs in the project's description or a document"
        )


def add_note(
    patch: Patch, text: str, rect: tuple[float, float, float, float]
) -> tuple[Patch, str]:
    """A copy with a new note; returns it with the note's id."""
    _check_note(text)
    existing = {n.id for n in notes(patch)}
    number = 1
    while f"note_{number}" in existing:
        number += 1
    note = Note(f"note_{number}", text, rect)
    return _with_notes(patch, [*notes(patch), note]), note.id


def change_note(
    patch: Patch,
    note_id: str,
    text: str | None = None,
    rect: tuple[float, float, float, float] | None = None,
) -> Patch:
    """A copy where a note has another text or place."""
    if text is not None:
        _check_note(text)
    if all(n.id != note_id for n in notes(patch)):
        raise EditError(f"the patch has no note '{note_id}'")
    return _with_notes(
        patch,
        [
            replace(
                n,
                text=n.text if text is None else text,
                rect=n.rect if rect is None else rect,
            )
            if n.id == note_id
            else n
            for n in notes(patch)
        ],
    )


def remove_notes(patch: Patch, ids: Iterable[str]) -> Patch:
    """A copy without some notes."""
    gone = set(ids)
    return _with_notes(patch, [n for n in notes(patch) if n.id not in gone])


def arrange(
    patch: Patch,
    height: Callable[[PatchNode], float],
    width: float = 216.0,
    gap_x: float = 80.0,
    gap_y: float = 24.0,
    grid: float = 8.0,
    tallest: float = 960.0,
    above: Callable[[PatchNode], float] | None = None,
) -> Patch:
    """A copy with the nodes laid out in columns, left to right along the links.

    Each node goes in the column after the deepest node feeding it; within a
    column, nodes follow the average height of what feeds them, which keeps
    links short and crossings few. A column taller than ``tallest`` goes on
    in a second one beside it. ``above`` is the room a node needs over
    itself (its comment). Frames and notes are left where they are.
    """

    def room(node: PatchNode) -> float:
        return above(node) if above is not None else 0.0

    depth: dict[str, int] = {}

    def level(key: str, seen: frozenset[str] = frozenset()) -> int:
        if key in depth:
            return depth[key]
        feeders = [
            k.source for k in patch.links if k.target == key and k.source not in seen
        ]
        value = 1 + max((level(f, seen | {key}) for f in feeders), default=-1)
        depth[key] = value
        return value

    for node in patch.nodes:
        level(node.key)
    columns: dict[int, list[PatchNode]] = {}
    for node in patch.nodes:
        columns.setdefault(depth[node.key], []).append(node)
    placed: dict[str, tuple[float, float]] = {}
    left = min((n.position[0] for n in patch.nodes), default=0.0)
    top = min((n.position[1] - room(n) for n in patch.nodes), default=0.0)

    def snapped(value: float) -> float:
        return round(value / grid) * grid

    x = left
    for column in sorted(columns):
        nodes = columns[column]

        def centre(node: PatchNode) -> float:
            ys = [
                placed[k.source][1]
                for k in patch.links
                if k.target == node.key and k.source in placed
            ]
            return sum(ys) / len(ys) if ys else float(patch.nodes.index(node)) * 1e-3

        if column > 0:
            nodes = sorted(nodes, key=centre)
        y = top
        for node in nodes:
            over = room(node)
            tall = over + height(node)
            if y > top and y + tall - top > tallest:
                x += width + gap_x / 2
                y = top
            placed[node.key] = (snapped(x), snapped(y + over))
            y += tall + gap_y
        x += width + gap_x
    return move_nodes(patch, placed)


def same_computation(a: Patch, b: Patch) -> bool:
    """Whether two patches compute the same thing.

    Positions, frames, notes, comments, routers and viewers aside.
    """

    def essence(patch: Patch) -> tuple[Any, ...]:
        patch = passive.flatten(patch)  # routers and viewers compute nothing
        return (
            patch.seed,
            sorted(
                (
                    n.key,
                    n.node,
                    n.version,
                    repr(sorted(n.params.items())),
                    n.environment,
                )
                for n in patch.nodes
            ),
            sorted(
                (k.source, k.source_pin, k.target, k.target_pin) for k in patch.links
            ),
        )

    return essence(a) == essence(b)
