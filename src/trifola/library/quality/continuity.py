# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""How continuous a recording really is: what is missing, and what was discarded.

Two very different things look alike once a recording has been cleaned:

* data **absent** — the recorder stopped, a file is missing: nothing to
  recover;
* data **discarded** — the recording is there, judged too poor: perhaps
  usable with less weight.

This node measures the first from the samples themselves: the hours
covered, the gaps (longer than ``gap_factor`` typical steps) with their
length, and day by day the share of the day that holds samples. Linked to
the blocks of *Block quality*, it adds the second: the hours discarded,
and why (only noisy, artefact, flat), so that the two are never confused.

Days are calendar days in ``zone`` (by default the computer's time zone).

Review of the station's ``continuity_audit.py``: each file is no longer
anchored on its own name (the importer sets the clock from the sensors);
gaps are measured on the samples, not inferred from blocks.
"""

from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, Problem, Recording, Table
from trifola_sdk import wording as plain
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section
from trifola_sdk.series import Segment, recording_from_arrays

from ._differences import zone_of

NODE = {
    "id": "trifola.quality.continuity",
    "name": "Continuity",
    "category": "Quality",
    "summary": {
        "does": (
            "Shows how continuous a recording is: what is missing, "
            "and what was discarded."
        ),
        "when": "To know how much of the recording you really have.",
        "gives": "Coverage day by day, and every gap.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "recording": {"type": "Recording", "label": "Recording"},
        "blocks": {
            "type": "Table",
            "label": "Blocks (from Block quality)",
            "optional": True,
            "description": (
                "Blocks from Block quality, to count what was discarded as well."
            ),
        },
    },
    "outputs": {
        "days": {
            "type": "Table",
            "label": "Day by day",
            "description": "One row per day: hours recorded and coverage.",
        },
        "gaps": {
            "type": "Table",
            "label": "Gaps",
            "description": "One row per gap: when it starts, when it ends, how long.",
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "gap_factor": {
            "type": "float",
            "default": 5.0,
            "min": 1.5,
            "label": "A gap: more than this many typical steps",
            "description": (
                "A pause longer than this many typical steps between samples is a gap."
            ),
        },
        "zone": {
            "type": "str",
            "default": "",
            "label": "Time zone of the days (empty: the computer's)",
            "description": (
                "The time zone in which days and hours are counted; "
                "empty: the computer's own."
            ),
        },
    },
    "example": "example",
}


def wall_clock(recording: Recording) -> np.ndarray:
    """The samples' times on the wall clock (seconds since 1970)."""
    t = recording.column("t")
    if recording.meta.get("clock", "unix") == "unix" or not len(t):
        return t
    anchor = recording.meta.get("t0_unix")
    return t - t[0] + float(anchor) if anchor is not None else t


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Measure coverage and gaps; add what was discarded when blocks are given."""
    recording: Recording = inputs["recording"]
    zone = zone_of(params["zone"])
    t = wall_clock(recording)
    if len(t) < 2:
        raise Problem(
            f"{recording.label} has too few samples.",
            why="Continuity is judged on the steps between samples.",
            fix="Check the recording, or link another channel.",
        )
    steps = np.diff(t)
    typical = float(np.median(steps[steps > 0]))
    where = np.flatnonzero(steps > params["gap_factor"] * typical)
    gaps = pd.DataFrame(
        {
            "t_start": t[where],
            "t_end": t[where + 1],
            "seconds": steps[where],
        }
    )
    present = np.where(steps > params["gap_factor"] * typical, 0.0, steps)
    covered_h = float(present.sum()) / 3600.0
    span_h = float(t[-1] - t[0]) / 3600.0
    # day by day, in the zone
    days = (
        pd.to_datetime(t[:-1], unit="s", utc=True).tz_convert(zone).strftime("%Y-%m-%d")
    )
    per_day = (
        pd.DataFrame({"day": days, "seconds": present})
        .groupby("day", sort=True)["seconds"]
        .sum()
    )
    day_table = pd.DataFrame(
        {
            "day": per_day.index,
            "hours": (per_day.to_numpy() / 3600.0).round(4),
            "coverage": (per_day.to_numpy() / 86400.0).round(4),
        }
    )
    discarded: dict[str, float] = {}
    blocks: Table | None = inputs.get("blocks")
    if blocks is not None:
        frame = blocks.data.to_pandas()
        block_h = float(blocks.meta.get("block_s", 1800.0)) / 3600.0
        if "verdict" in frame:
            hours = frame.groupby("verdict")["coverage"].sum() * block_h
            discarded = {k: round(float(v), 3) for k, v in hours.items() if k != "good"}
    longest = max((s.end_t - s.start_t for s in recording.segments), default=0.0) / 3600
    ctx.log(
        f"{recording.label}: {covered_h:.1f} h of samples over {span_h:.1f} h, "
        f"{len(gaps)} gap(s), the longest segment {longest:.1f} h"
    )
    ctx.headline(
        f"Samples cover {plain.percent(covered_h / span_h if span_h else 0.0)} of "
        f"{plain.duration(span_h * 3600)}"
        + (
            f": {plain.counted(len(gaps), 'gap')}, the longest unbroken stretch "
            f"{plain.duration(longest * 3600)}"
            if len(gaps)
            else ", without gaps"
        )
    )
    paragraphs = [
        say(
            "Samples cover {covered:.1f} h of the {span:.1f} h from the first to "
            "the last ({share:.1%}); {count} gap(s) longer than {factor:g} typical "
            "steps, the longest {longest_gap:.0f} s. The longest continuous segment "
            "lasts {longest:.1f} h.",
            covered=covered_h,
            span=span_h,
            share=covered_h / span_h if span_h else 0.0,
            count=len(gaps),
            factor=params["gap_factor"],
            longest_gap=float(gaps["seconds"].max()) if len(gaps) else 0.0,
            longest=longest,
        )
    ]
    if discarded:
        paragraphs.append(
            say(
                "Of the hours present, the blocks judged discard {total:.1f} h: "
                "{detail}. Discarded is not absent: only noisy hours may be usable "
                "with less weight.",
                total=sum(discarded.values()),
                detail=", ".join(
                    f"{k} {v:.1f} h" for k, v in sorted(discarded.items())
                ),
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Continuity: {label}", label=recording.label),
        subject=recording.label,
        paragraphs=paragraphs,
        numbers=[
            number(
                say("{label}: hours with samples", label=recording.label),
                say("{covered:.1f} h of {span:.1f} h", covered=covered_h, span=span_h),
                key=True,
            )
        ],
        data={
            "covered_h": covered_h,
            "span_h": span_h,
            "gaps": len(gaps),
            "discarded_h": discarded,
        },
    )
    return {
        "days": Table.of(day_table, {"hours": "h"}, label=recording.label),
        "gaps": Table.of(
            gaps, {"t_start": "s", "t_end": "s", "seconds": "s"}, label=recording.label
        ),
        "section": section,
    }


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two days at one sample a second, with a two-hour stop on the first."""
    start = 1_764_543_600.0  # 1 December 2025, midnight in Rome
    first = start + np.arange(36000.0)
    second = start + 43200 + np.arange(129600.0)
    t = np.concatenate([first, second])
    recording = recording_from_arrays(
        t,
        np.zeros(len(t)),
        [
            Segment(float(first[0]), float(first[-1]), len(first)),
            Segment(float(second[0]), float(second[-1]), len(second), "undeclared gap"),
        ],
        label="example",
    )
    return {"recording": recording}, {}
