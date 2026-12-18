# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Join good blocks into stretches long enough to analyse.

From the blocks judged by *Block quality*, contiguous good blocks make a
stretch. Two rules decide how much disturbance a stretch tolerates, and
they govern different things:

* **consecutive** — a run of bad blocks longer than ``max_consecutive_bad``
  ends the stretch; a shorter one is carried inside it (a disturbance of
  half an hour interrupts nothing, a fault of hours does). The count starts
  again at every good block.
* **overall** — a stretch where more than ``max_bad_fraction`` of the
  blocks are bad is not a good stretch with some disturbance: it is dropped.

A stretch never ends on bad blocks (they are trimmed), never crosses a
missing block (a gap in the recording), and must last ``min_hours``. The
bad blocks carried inside are listed, not hidden: a later analysis can take
them as missing, or weigh them less.

With the recording linked as well, the node also hands it on cut to the
stretches (the bad blocks carried inside are kept or removed, as
``drop_carried`` says).

Review of the station's ``segment_harvest.py``: its first version broke a
stretch at the second bad block found anywhere (it counted them all, not
the consecutive ones), so the longest stretch harvested was 71 hours where
the recording held 250 clean ones. The rules above are its corrected
version, kept; what changes here is that a stretch also ends at a missing
block (the station joined blocks less than one and a half blocks apart).
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Problem, Recording, Table
from mycelia_sdk import wording as plain
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

NODE = {
    "id": "mycelia.quality.good_stretches",
    "name": "Good stretches",
    "category": "Quality",
    "summary": {
        "does": "Joins good blocks into stretches long enough to analyse.",
        "when": "After Block quality, when the good parts are scattered.",
        "gives": "The stretches, and the recording reduced to them.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "blocks": {
            "type": "Table",
            "label": "Blocks (from Block quality)",
            "description": "Blocks from Block quality.",
        },
        "recording": {
            "type": "Recording",
            "label": "Recording",
            "optional": True,
            "description": (
                "The recording the blocks come from, to cut out the stretches."
            ),
        },
    },
    "outputs": {
        "stretches": {
            "type": "Table",
            "label": "Stretches",
            "description": (
                "One row per stretch: when, how long, how many good and bad blocks."
            ),
        },
        "recording": {
            "type": "Recording",
            "label": "Only the stretches",
            "optional": True,
            "description": "The recording reduced to the stretches.",
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "min_hours": {
            "type": "float",
            "default": 6.0,
            "min": 0.0,
            "unit": "h",
            "label": "Shortest stretch",
            "description": "The shortest stretch kept.",
        },
        "max_consecutive_bad": {
            "type": "int",
            "default": 4,
            "min": 0,
            "label": "Most bad blocks in a row carried inside",
            "description": "The most bad blocks in a row a stretch may carry inside.",
        },
        "max_bad_fraction": {
            "type": "float",
            "default": 0.2,
            "min": 0.0,
            "max": 1.0,
            "label": "Largest share of bad blocks in a stretch",
            "description": "The largest share of bad blocks a stretch may hold.",
        },
        "drop_carried": {
            "type": "bool",
            "default": True,
            "label": "Leave out the bad blocks carried inside",
            "description": "Leave out the bad blocks carried inside the stretches.",
        },
    },
    "example": "example",
}


def stretches(
    frame: pd.DataFrame, block_s: float, params: dict[str, Any]
) -> list[dict[str, Any]]:
    """Good stretches from judged blocks (columns ``t_start``, ``good``)."""
    frame = frame.sort_values("t_start").reset_index(drop=True)
    found: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    bad_run = 0

    def close(stretch: dict[str, Any] | None) -> None:
        if stretch is None:
            return
        while stretch["trailing_bad"]:
            stretch["bad"].pop()
            stretch["trailing_bad"] -= 1
            stretch["t_end"] -= block_s
        found.append(stretch)

    previous_start: float | None = None
    for _, row in frame.iterrows():
        start = float(row["t_start"])
        follows = (
            previous_start is not None and abs(start - previous_start - block_s) < 1e-6
        )
        previous_start = start
        if current is not None and not follows:
            close(current)
            current, bad_run = None, 0
        if bool(row["good"]):
            bad_run = 0
            if current is None:
                current = {
                    "t_start": start,
                    "t_end": start + block_s,
                    "good": 1,
                    "bad": [],
                    "trailing_bad": 0,
                    "sigma": [float(row["sigma_uv"])],
                    "steps": [float(row["steps_per_hour"])],
                }
            else:
                current["t_end"] = start + block_s
                current["good"] += 1
                current["trailing_bad"] = 0
                current["sigma"].append(float(row["sigma_uv"]))
                current["steps"].append(float(row["steps_per_hour"]))
        else:
            bad_run += 1
            if current is not None and bad_run <= params["max_consecutive_bad"]:
                current["bad"].append(start)
                current["trailing_bad"] += 1
                current["t_end"] = start + block_s
            else:
                close(current)
                current = None
    close(current)
    kept = []
    for item in found:
        hours = (item["t_end"] - item["t_start"]) / 3600.0
        total = item["good"] + len(item["bad"])
        share = len(item["bad"]) / total if total else 0.0
        if hours < params["min_hours"] or share > params["max_bad_fraction"]:
            continue
        kept.append(
            {
                "t_start": item["t_start"],
                "t_end": item["t_end"],
                "hours": round(hours, 4),
                "good_blocks": item["good"],
                "bad_blocks": len(item["bad"]),
                "bad_fraction": round(share, 4),
                "bad_block_starts": ";".join(f"{v:.0f}" for v in item["bad"]),
                "median_sigma_uv": float(np.median(item["sigma"])),
                "median_steps_per_hour": float(np.median(item["steps"])),
            }
        )
    return kept


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Join the good blocks; cut the recording to the stretches if given."""
    blocks: Table = inputs["blocks"]
    frame = blocks.data.to_pandas()
    if "good" not in frame or "t_start" not in frame:
        raise Problem(
            "These blocks do not come from Block quality.",
            why="Good stretches are made of the blocks judged good.",
            fix="Link the Blocks output of Block quality.",
        )
    block_s = float(blocks.meta.get("block_s", 1800.0))
    found = stretches(frame, block_s, params)
    table = pd.DataFrame(
        found,
        columns=[
            "t_start",
            "t_end",
            "hours",
            "good_blocks",
            "bad_blocks",
            "bad_fraction",
            "bad_block_starts",
            "median_sigma_uv",
            "median_steps_per_hour",
        ],
    )
    total = float(table["hours"].sum()) if len(table) else 0.0
    longest = float(table["hours"].max()) if len(table) else 0.0
    label = blocks.label
    ctx.log(
        f"{label}: {len(table)} stretch(es) of at least {params['min_hours']:g} h, "
        f"{total:.1f} h in all, the longest {longest:.1f} h"
    )
    ctx.headline(
        f"{plain.counted(len(table), 'good stretch', 'good stretches')} of at least "
        f"{plain.duration(params['min_hours'] * 3600)}: "
        f"{plain.duration(total * 3600)} in all, the longest "
        f"{plain.duration(longest * 3600)}"
        if len(table)
        else f"No good stretch of at least {plain.duration(params['min_hours'] * 3600)}"
    )
    out: dict[str, Any] = {
        "stretches": Table.of(
            table,
            {"t_start": "s", "t_end": "s", "hours": "h", "median_sigma_uv": "µV"},
            label=label,
            block_s=block_s,
            min_hours=params["min_hours"],
        )
    }
    recording: Recording | None = inputs.get("recording")
    if recording is not None:
        t = recording.column("t")
        keep = np.zeros(len(t), dtype=bool)
        for item in found:
            keep |= (t >= item["t_start"]) & (t < item["t_end"])
            if params["drop_carried"]:
                for start in item["bad_block_starts"].split(";"):
                    if start:
                        keep &= ~((t >= float(start)) & (t < float(start) + block_s))
        if not keep.any():
            raise Problem(
                f"{recording.label}: no stretch is long enough to keep.",
                why="Good blocks are kept only in stretches of at least the length "
                "asked.",
                fix="Lower Shortest stretch, or loosen Block quality.",
            )
        out["recording"] = recording.subset(
            keep, "quality", stretches=[[i["t_start"], i["t_end"]] for i in found]
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Good stretches: {label}", label=label),
        subject=label,
        paragraphs=[
            say(
                "{count} stretch(es) of at least {minimum:g} h, {total:.1f} h in all; "
                "the longest lasts {longest:.1f} h. Up to {consecutive} bad blocks in "
                "a row are carried inside a stretch, and at most {share:.0%} of its "
                "blocks may be bad.",
                count=len(table),
                minimum=params["min_hours"],
                total=total,
                longest=longest,
                consecutive=params["max_consecutive_bad"],
                share=params["max_bad_fraction"],
            )
        ],
        numbers=[
            number(
                say("{label}: hours in good stretches", label=label),
                say("{total:.1f} h ({count} stretches)", total=total, count=len(table)),
                key=True,
            )
        ],
        data={"stretches": len(table), "hours": total, "longest_h": longest},
    )
    out["section"] = section
    return out


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two days of half hours with a fault of three hours and two short disturbances."""
    starts = np.arange(96) * 1800.0
    good = np.ones(96, dtype=bool)
    good[[10, 30, 31]] = False  # short disturbances: carried inside
    good[50:56] = False  # three hours: the stretch ends
    frame = pd.DataFrame(
        {
            "t_start": starts,
            "good": good,
            "sigma_uv": np.full(96, 20.0),
            "steps_per_hour": np.zeros(96),
        }
    )
    return {"blocks": Table.of(frame, label="example", block_s=1800.0)}, {}
