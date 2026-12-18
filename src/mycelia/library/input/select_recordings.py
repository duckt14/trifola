# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Choose recordings by name, role, organism or node.

Keeps the recordings of a set that match every condition given; an empty
condition matches everything. The first match is also handed on alone, for
nodes that work on one recording. Finding nothing is an error, said as such,
never an empty result passed on in silence.

**By name.** *Names* takes one name or several, separated by commas, as
the recording structure calls them: a channel's name (``channel_0``), or a
point on the organism (``A1``). A name matches a recording's name or its
point exactly, upper and lower case included, so that ``channel_1`` never
picks ``channel_10``. The recordings come out in the order the names are
written, and a name that matches nothing stops the node, listing the
names there are: a typing slip is never mistaken for a missing channel.
"""

from typing import Any

import numpy as np

from mycelia_sdk import Context, Problem, Recording, RecordingSet
from mycelia_sdk import wording as plain
from mycelia_sdk.series import Segment, recording_from_arrays

NODE = {
    "id": "mycelia.input.select_recordings",
    "name": "Select recordings",
    "category": "Input",
    "summary": {
        "does": "Chooses recordings from a set by name, role, organism or node.",
        "when": "When a node should work on some channels only.",
        "gives": "The recordings chosen, and the first of them alone.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {"recordings": {"type": "RecordingSet", "label": "Recordings"}},
    "outputs": {
        "selected": {
            "type": "RecordingSet",
            "label": "Selected",
            "description": "The recordings that match the choice, as a set.",
        },
        "first": {
            "type": "Recording",
            "label": "First selected",
            "description": (
                "The first recording that matches, alone, for nodes that "
                "take one channel."
            ),
        },
    },
    "params": {
        "names": {
            "type": "str",
            "default": "",
            "label": "Names, separated by commas (empty: any)",
            "description": (
                "Recording names to keep, separated by commas; empty: any."
            ),
        },
        "role": {
            "type": "choice",
            "default": "any",
            "choices": [
                "any",
                "living specimen",
                "shorted input",
                "inert substrate",
                "killed specimen",
                "environment",
                "other",
            ],
            "label": "Role",
            "description": "Keep only recordings of this role; any: all.",
        },
        "organism": {
            "type": "str",
            "default": "",
            "label": "Organism (empty: any)",
            "description": (
                "Keep only recordings of this organism, as the review "
                "sheet names it; empty: any."
            ),
        },
        "node": {
            "type": "int",
            "default": 0,
            "min": 0,
            "label": "Node (0: any)",
            "description": "Keep only recordings from this acquisition node; 0: any.",
        },
        "reviewed_only": {
            "type": "bool",
            "default": False,
            "label": "Only confirmed sheets",
            "description": (
                "Keep only recordings whose review sheet has been confirmed."
            ),
        },
    },
    "example": "example",
}


def names_of(text: str) -> list[str]:
    """The names written in a parameter, in order, without repeats."""
    names: list[str] = []
    for part in text.split(","):
        name = part.strip()
        if name and name not in names:
            names.append(name)
    return names


def by_name(recordings: tuple[Recording, ...], names: list[str]) -> list[Recording]:
    """The recordings with each name (or point), in the order of the names.

    Raises:
        ValueError: If a name matches no recording, listing the names there are.
    """
    chosen: list[Recording] = []
    for name in names:
        found = [
            r
            for r in recordings
            if r.label == name or str(r.meta.get("point", "")) == name
        ]
        if not found:
            there = ", ".join(r.label for r in recordings) or "none"
            near = [r.label for r in recordings if r.label.lower() == name.lower()]
            hint = f" (did you mean {near[0]}?)" if near else ""
            raise Problem(
                f"No recording is called {name!r}{hint}.",
                why=f"The recordings are: {there}.",
                fix="Write the names exactly as they appear here, separated by commas.",
            )
        chosen.extend(r for r in found if r not in chosen)
    return chosen


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Keep the matching recordings."""
    source: RecordingSet = inputs["recordings"]
    names = names_of(params.get("names", ""))
    candidates = by_name(source.recordings, names) if names else source.recordings
    kept = []
    for recording in candidates:
        meta = recording.meta
        if params["role"] != "any" and recording.role != params["role"]:
            continue
        if params["organism"] and meta.get("organism") != params["organism"]:
            continue
        if params["node"] and meta.get("node") != params["node"]:
            continue
        if params["reviewed_only"] and not recording.reviewed:
            continue
        kept.append(recording)
    if not kept:
        conditions = ", ".join(
            f"{k} = {v!r}" for k, v in params.items() if v not in ("any", "", 0, False)
        )
        raise Problem(
            f"No recording matches the conditions ({conditions or 'no condition'}).",
            why="The recordings are: "
            f"{', '.join(f'{r.label} ({r.role})' for r in source.recordings)}.",
            fix="Change the conditions (role, channel, name) to match one of them.",
        )
    ctx.log("selected: " + ", ".join(r.label for r in kept))
    ctx.headline(
        f"{plain.counted(len(kept), 'recording')} of {len(source.recordings)} kept: "
        f"{plain.listing(r.label for r in kept)}"
    )
    return {"selected": RecordingSet(tuple(kept)), "first": kept[0]}


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two recordings, one specimen and one shorted input."""
    t = 1_700_000_000.0 + np.arange(20) * 0.5
    make = recording_from_arrays
    one = make(
        t, np.zeros(20), [Segment(t[0], t[-1], 20)], label="a", role="living specimen"
    )
    two = make(
        t, np.zeros(20), [Segment(t[0], t[-1], 20)], label="b", role="shorted input"
    )
    return {"recordings": RecordingSet((one, two))}, {"role": "shorted input"}
