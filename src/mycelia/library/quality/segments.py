"""The continuous segments of a recording, as a table.

A segment ends at a gap (samples missing), a reboot, or a cut made by a
quality node. Seeing them is the first defence against crossing a gap
without knowing.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Recording, Table
from mycelia_sdk.series import Segment, recording_from_arrays

NODE = {
    "id": "mycelia.quality.segments",
    "name": "Segments",
    "category": "Quality",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {"recording": {"type": "Recording", "label": "Recording"}},
    "outputs": {"segments": {"type": "Table", "label": "Segments"}},
    "params": {},
    "requires": ["pandas"],
    "example": "example",
}


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """One row per segment."""
    recording: Recording = inputs["recording"]
    t0 = float(recording.column("t")[0]) if recording.data.num_rows else 0.0
    rows = [
        {
            "segment": i,
            "begins_after": s.after,
            "start_s": s.start_t - t0,
            "end_s": s.end_t - t0,
            "duration_s": s.end_t - s.start_t,
            "samples": s.rows,
        }
        for i, s in enumerate(recording.segments)
    ]
    ctx.log(f"{recording.label}: {len(rows)} segment(s)")
    units = {"start_s": "s", "end_s": "s", "duration_s": "s"}
    return {"segments": Table.of(pd.DataFrame(rows), units)}


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two segments around a gap."""
    t = np.concatenate([np.arange(100) * 0.2, 60 + np.arange(100) * 0.2])
    segments = [Segment(t[0], t[99], 100), Segment(t[100], t[199], 100, "gap")]
    return {"recording": recording_from_arrays(t, np.zeros(200), segments)}, {}
