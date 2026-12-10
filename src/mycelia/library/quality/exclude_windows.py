"""Leave out the windows the review sheet excludes.

Each excluded window (a touched electrode, a watering, a door left open) is
removed; the segment it falls in is split, and the piece after the cut says
it begins after an excluded window. Analyses then never cross the window as
if nothing had happened.
"""

from typing import Any

import numpy as np

from mycelia_sdk import Context, Problem, Recording
from mycelia_sdk import wording as plain
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section
from mycelia_sdk.series import recording_from_arrays

NODE = {
    "id": "mycelia.quality.exclude_windows",
    "name": "Exclude windows",
    "category": "Quality",
    "summary": {
        "does": "Leaves out the windows the review sheet excludes.",
        "when": "After reviewing a recording and marking what to leave out.",
        "gives": "The recording without those windows.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {"recording": {"type": "Recording", "label": "Recording"}},
    "outputs": {
        "recording": {
            "type": "Recording",
            "label": "Without the windows",
            "description": (
                "The recording without the windows the review sheet excludes."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {},
    "example": "example",
}


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Remove every excluded window."""
    recording: Recording = inputs["recording"]
    t = recording.column("t")
    keep = np.ones(len(t), dtype=bool)
    lines = []
    for start, end, reason in recording.excluded:
        inside = (t >= start) & (t <= end)
        ctx.log(f"{recording.label}: {int(inside.sum())} samples out ({reason})")
        keep &= ~inside
        lines.append(
            say(
                "From {start:.0f} s to {end:.0f} s, {samples} samples: {reason}",
                start=start - t[0],
                end=end - t[0],
                samples=int(inside.sum()),
                reason=reason,
            )
        )
    if not keep.any():
        raise Problem(
            f"The excluded windows cover all of {recording.label}.",
            why="Nothing would be left to analyse.",
            fix="Check the windows written in Exclude windows.",
        )
    removed = int((~keep).sum())
    ctx.headline(
        f"{plain.counted(len(recording.excluded), 'window')} excluded: "
        f"{plain.counted(removed, 'sample')} removed "
        f"({plain.percent(removed / len(t))})"
        if recording.excluded
        else "No window to exclude: the recording passes unchanged"
    )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Windows excluded: {label}", label=recording.label),
        subject=recording.label,
        paragraphs=[
            say(
                "{count} window(s) excluded by the review sheet, "
                "{samples} samples out.",
                count=len(lines),
                samples=int((~keep).sum()),
            ),
            *lines,
        ],
        numbers=[
            number(
                say("{label}: windows excluded", label=recording.label),
                say("{count}", count=len(lines)),
            )
        ],
    )
    return {
        "recording": recording.subset(keep, "excluded", excluded=[]),
        "section": section,
    }


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Ten minutes with one minute excluded in the middle."""
    t = 1_700_000_000.0 + np.arange(3000) * 0.2
    recording = recording_from_arrays(
        t, np.zeros(len(t)), label="example", excluded=[[t[1000], t[1300], "touched"]]
    )
    return {"recording": recording}, {}
