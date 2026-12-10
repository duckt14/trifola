"""Discard the first hours of a recording: the settling after the electrodes go in.

Inserting electrodes produces a transient that lasts up to an hour or more.
By default the hours come from the recording's review sheet (*Initial hours
to discard*); they can be given here instead. What remains keeps its
segments, and its meta says how much was discarded.

A shorted input has no electrode to settle: discarding hours from it, but
not from the specimen it is compared with, is the right choice there, and
the comparison nodes know it.
"""

from typing import Any

import numpy as np

from mycelia_sdk import Context, Problem, Recording
from mycelia_sdk import wording as plain
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section
from mycelia_sdk.series import recording_from_arrays

NODE = {
    "id": "mycelia.quality.discard_transient",
    "name": "Discard transient",
    "category": "Quality",
    "summary": {
        "does": "Discards the first hours, while the electrodes settle.",
        "when": "At the start of nearly every analysis.",
        "gives": "The recording without its first hours.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {"recording": {"type": "Recording", "label": "Recording"}},
    "outputs": {
        "recording": {
            "type": "Recording",
            "label": "Without the transient",
            "description": "The recording without its first hours.",
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "from_sheet": {
            "type": "bool",
            "default": True,
            "label": "Hours from the review sheet",
            "description": "Take the hours to discard from the review sheet.",
        },
        "hours": {
            "type": "float",
            "default": 0.0,
            "min": 0.0,
            "unit": "h",
            "label": "Hours to discard (when not from the sheet)",
            "description": "When not from the sheet: how many hours to discard.",
        },
        "minimum_samples": {
            "type": "int",
            "default": 100,
            "min": 1,
            "label": "Fewest samples that must remain",
            "description": (
                "Stop with a problem if fewer samples than this would remain."
            ),
        },
    },
    "example": "example",
}


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Keep what comes after the transient."""
    recording: Recording = inputs["recording"]
    seconds = (
        recording.transient_s if params["from_sheet"] else params["hours"] * 3600.0
    )
    t = recording.column("t")
    relative = t - t[0]
    keep = relative >= seconds
    if int(keep.sum()) < params["minimum_samples"]:
        raise Problem(
            f"Discarding {seconds / 3600:.2f} h from {recording.label} "
            f"leaves {int(keep.sum())} samples of {len(t)}.",
            why="Too little would be left to analyse.",
            fix="Discard fewer hours (Hours to discard), or use a longer recording.",
        )
    ctx.log(
        f"{recording.label}: {seconds / 3600:.2f} h discarded, "
        f"{int(keep.sum())} of {len(t)} samples kept"
    )
    ctx.headline(
        f"The first {plain.duration(seconds)} discarded"
        + (" (as the review sheet says)" if params["from_sheet"] else "")
        + f"; {plain.percent(float(keep.mean()))} of the samples kept"
        if seconds > 0
        else "Nothing discarded: the review sheet marks no transient"
    )
    done = float(recording.meta.get("discarded_s", 0.0)) + seconds
    kept = recording.subset(keep, "transient", transient_s=0.0, discarded_s=done)
    source = (
        say("from the review sheet")
        if params["from_sheet"]
        else say("as set on the node")
    )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Settling time discarded: {label}", label=recording.label),
        subject=recording.label,
        paragraphs=[
            say(
                "{hours:.2f} h discarded at the start ({source}); {kept} of "
                "{total} samples kept.",
                hours=seconds / 3600,
                source=source,
                kept=int(keep.sum()),
                total=len(t),
            )
        ],
        numbers=[
            number(
                say("{label}: hours discarded at the start", label=recording.label),
                say("{hours:.2f} h", hours=seconds / 3600),
            )
        ],
        data={"discarded_s": seconds},
    )
    return {"recording": kept, "section": section}


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two hours at 5 samples a second; the first hour goes."""
    t = np.arange(36000) * 0.2
    recording = recording_from_arrays(
        t, np.zeros(len(t)), label="example", transient_s=3600.0
    )
    return {"recording": recording}, {"from_sheet": True}
