# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Gather recordings worked on separately into one set, to analyse them together.

A channel can be taken out of its session (*Select recordings* by name),
cleaned and transformed on its own, and then needs to come back with the
others: *Band events*, *Coincidence*, *Propagation* or *Remove common mode*
look at several channels at once. Link here the single recordings (on
*Recordings*, as many as wanted) and whole sets (on *Sets*): they come out
as one set, in the order they were linked, single recordings first.

Channels are told apart by their names everywhere downstream (an event
says which channel it belongs to by name), so two recordings with the same
name stop the node: one of them would silently take the other's place. A
recording linked twice, by two paths, is kept once and said in the log.

Nothing is changed in the recordings: their samples, segments and review
sheets travel as they are. Recordings on different clocks, or with
different sampling, may be gathered; the nodes that need them aligned say
so themselves.
"""

from typing import Any

import numpy as np

from trifola_sdk import Context, Problem, Recording, RecordingSet
from trifola_sdk import wording as plain
from trifola_sdk.series import recording_from_arrays

NODE = {
    "id": "trifola.input.gather_recordings",
    "name": "Gather recordings",
    "category": "Input",
    "summary": {
        "does": "Gathers recordings worked on separately into one set.",
        "when": "After treating channels one by one, to analyse them together.",
        "gives": "One set of recordings.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "recording": {
            "type": "Recording",
            "label": "Recordings",
            "multiple": True,
            "optional": True,
            "description": (
                "Recordings worked on one by one; link as many as you like."
            ),
        },
        "recordings": {
            "type": "RecordingSet",
            "label": "Sets",
            "multiple": True,
            "optional": True,
            "description": "Sets of recordings; link as many as you like.",
        },
    },
    "outputs": {
        "recordings": {
            "type": "RecordingSet",
            "label": "Together",
            "description": (
                "All of them in one set, without repeats, to analyse together."
            ),
        }
    },
    "params": {},
    "example": "example",
}


def gather(singles: list[Recording], sets: list[RecordingSet]) -> list[Recording]:
    """Every recording once, in the order linked.

    Raises:
        ValueError: If two different recordings share a name.
    """
    out: list[Recording] = []
    for recording in [*singles, *(r for s in sets for r in s.recordings)]:
        same = next((r for r in out if r.label == recording.label), None)
        if same is None:
            out.append(recording)
        elif same.data is not recording.data and not same.data.equals(recording.data):
            raise Problem(
                f"Two different recordings are called {recording.label!r}.",
                why="Channels are told apart by name in every node after this one: "
                "one would take the other's place.",
                fix="Rename one (Select recordings), or link only one of them.",
            )
    return out


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Put the linked recordings into one set."""
    singles = [r for r in (inputs.get("recording") or []) if r is not None]
    sets = [s for s in (inputs.get("recordings") or []) if s is not None]
    linked = len(singles) + sum(len(s) for s in sets)
    together = gather(singles, sets)
    if not together:
        raise Problem(
            "Nothing is linked.",
            why="This node gathers recordings into one set.",
            fix="Link at least one recording, or one set of recordings.",
        )
    if linked > len(together):
        ctx.log(f"{linked - len(together)} recording(s) linked twice, kept once")
    ctx.log("together: " + ", ".join(r.label for r in together))
    twice = linked - len(together)
    ctx.headline(
        f"{plain.counted(len(together), 'recording')} in one set "
        f"({plain.by_role(r.role for r in together)})"
        + (f"; {plain.counted(twice, 'duplicate')} left out" if twice else "")
    )
    return {"recordings": RecordingSet(tuple(together))}


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two channels cleaned one by one, and a set holding a third."""
    t = np.arange(600.0)
    make = recording_from_arrays
    zero, one, two = (make(t, np.zeros(600), label=f"channel_{k}") for k in range(3))
    return {"recording": [zero, one], "recordings": [RecordingSet((two,))]}, {}
