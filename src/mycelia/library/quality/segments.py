# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The continuous segments of a recording, as a table.

A segment ends at a gap (samples missing), a reboot, or a cut made by a
quality node. Seeing them is the first defence against crossing a gap
without knowing.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Recording, Table
from mycelia_sdk import wording as plain
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section
from mycelia_sdk.series import Segment, recording_from_arrays

NODE = {
    "id": "mycelia.quality.segments",
    "name": "Segments",
    "category": "Quality",
    "summary": {
        "does": "Lists the unbroken segments of a recording.",
        "when": "To see where the gaps cut it.",
        "gives": "A row per segment, with its start, end and length.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {"recording": {"type": "Recording", "label": "Recording"}},
    "outputs": {
        "segments": {
            "type": "Table",
            "label": "Segments",
            "description": (
                "One row per unbroken segment: when it starts and ends, "
                "how long, how many samples."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {},
    "requires": ["pandas"],
    "example": "example",
}


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """One row per segment."""
    recording: Recording = inputs["recording"]
    t0 = float(recording.column("t")[0]) if recording.data.num_rows else 0.0
    rows: list[dict[str, Any]] = [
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
    longest = max((row["duration_s"] for row in rows), default=0.0)
    ctx.headline(
        f"{plain.counted(len(rows), 'unbroken segment')}, the longest "
        f"{plain.duration(longest)}"
        if len(rows) > 1
        else f"One unbroken segment of {plain.duration(longest)}"
        if rows
        else "No segment: the recording is empty"
    )
    units = {"start_s": "s", "end_s": "s", "duration_s": "s"}
    section = report_section(
        ctx,
        NODE,
        params,
        say("Segments: {label}", label=recording.label),
        subject=recording.label,
        paragraphs=[
            say("{count} continuous segment(s).", count=len(rows)),
            *[
                say(
                    "Segment {number} begins after {after}: {hours:.2f} h, "
                    "{samples} samples.",
                    number=row["segment"],
                    after=say(row["begins_after"]),
                    hours=row["duration_s"] / 3600,
                    samples=row["samples"],
                )
                for row in rows
                if row["segment"] > 0
            ],
        ],
        numbers=[
            number(
                say("{label}: continuous segments", label=recording.label),
                say("{count}", count=len(rows)),
            )
        ],
    )
    return {
        "segments": Table.of(pd.DataFrame(rows), units, label=recording.label),
        "section": section,
    }


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two segments around a gap."""
    t = np.concatenate([np.arange(100) * 0.2, 60 + np.arange(100) * 0.2])
    segments = [Segment(t[0], t[99], 100), Segment(t[100], t[199], 100, "gap")]
    return {"recording": recording_from_arrays(t, np.zeros(200), segments)}, {}
