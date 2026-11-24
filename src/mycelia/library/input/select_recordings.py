"""Choose recordings by role, organism or node.

Keeps the recordings of a set that match every condition given; an empty
condition matches everything. The first match is also handed on alone, for
nodes that work on one recording. Finding nothing is an error, said as such,
never an empty result passed on in silence.
"""

from typing import Any

import numpy as np

from mycelia_sdk import Context, RecordingSet
from mycelia_sdk.series import Segment, recording_from_arrays

NODE = {
    "id": "mycelia.input.select_recordings",
    "name": "Select recordings",
    "category": "Input",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {"recordings": {"type": "RecordingSet", "label": "Recordings"}},
    "outputs": {
        "selected": {"type": "RecordingSet", "label": "Selected"},
        "first": {"type": "Recording", "label": "First selected"},
    },
    "params": {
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
        },
        "organism": {"type": "str", "default": "", "label": "Organism (empty: any)"},
        "node": {"type": "int", "default": 0, "min": 0, "label": "Node (0: any)"},
        "reviewed_only": {
            "type": "bool",
            "default": False,
            "label": "Only confirmed sheets",
        },
    },
    "example": "example",
}


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Keep the matching recordings."""
    source: RecordingSet = inputs["recordings"]
    kept = []
    for recording in source.recordings:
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
        raise ValueError(
            f"no recording matches ({conditions or 'no condition'}) among "
            + ", ".join(f"{r.label} ({r.role})" for r in source.recordings)
        )
    ctx.log("selected: " + ", ".join(r.label for r in kept))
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
