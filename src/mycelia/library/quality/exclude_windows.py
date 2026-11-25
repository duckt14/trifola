"""Leave out the windows the review sheet excludes.

Each excluded window (a touched electrode, a watering, a door left open) is
removed; the segment it falls in is split, and the piece after the cut says
it begins after an excluded window. Analyses then never cross the window as
if nothing had happened.
"""

from typing import Any

import numpy as np

from mycelia_sdk import Context, Recording
from mycelia_sdk.series import recording_from_arrays

NODE = {
    "id": "mycelia.quality.exclude_windows",
    "name": "Exclude windows",
    "category": "Quality",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {"recording": {"type": "Recording", "label": "Recording"}},
    "outputs": {"recording": {"type": "Recording", "label": "Without the windows"}},
    "params": {},
    "example": "example",
}


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Remove every excluded window."""
    recording: Recording = inputs["recording"]
    t = recording.column("t")
    keep = np.ones(len(t), dtype=bool)
    for start, end, reason in recording.excluded:
        inside = (t >= start) & (t <= end)
        ctx.log(f"{recording.label}: {int(inside.sum())} samples out ({reason})")
        keep &= ~inside
    if not keep.any():
        raise ValueError(f"the excluded windows cover all of {recording.label}")
    return {"recording": recording.subset(keep, "excluded", excluded=[])}


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Ten minutes with one minute excluded in the middle."""
    t = 1_700_000_000.0 + np.arange(3000) * 0.2
    recording = recording_from_arrays(
        t, np.zeros(len(t)), label="example", excluded=[[t[1000], t[1300], "touched"]]
    )
    return {"recording": recording}, {}
