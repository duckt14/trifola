# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The mean of several channels recorded together, sample by sample.

Several electrodes on one organism, recorded together by one converter,
share every sample time. Their mean has the noise that is independent from
channel to channel reduced by the square root of their number, and the
crosstalk of a multiplexed converter cancelled. It suits judging the
quality of a recording as a whole, or following what the electrodes have
in common; for what differs between them (where an event starts, how it
travels) use the channels themselves, or *Remove common mode*. (The
monitoring station judged its quality on the mean of its four channels,
which there moved together with correlations up to 0.97.)

The channels must share their sample times exactly: averaging channels
recorded at different instants would need interpolation, which is not
what this node does. Segments are those of the first channel (they are the
same for all when the times are).
"""

from typing import Any

import numpy as np

from trifola_sdk import Context, Problem, RecordingSet
from trifola_sdk import wording as plain
from trifola_sdk.report import say
from trifola_sdk.report import section as report_section
from trifola_sdk.series import recording_from_arrays

NODE = {
    "id": "trifola.quality.average_channels",
    "name": "Average channels",
    "category": "Quality",
    "summary": {
        "does": "Averages several channels recorded together, sample by sample.",
        "when": (
            "When several electrodes measure the same thing and you "
            "want one cleaner signal."
        ),
        "gives": "One recording, the mean of the channels.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {"recordings": {"type": "RecordingSet", "label": "Channels"}},
    "outputs": {
        "recording": {
            "type": "Recording",
            "label": "Their mean",
            "description": (
                "One recording, the mean of the channels sample by sample."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "label": {
            "type": "str",
            "default": "",
            "label": "Name of the mean",
            "description": (
                "The name of the mean; empty: made from the channels' names."
            ),
        },
    },
    "example": "example",
}


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Average the channels sample by sample."""
    channels: RecordingSet = inputs["recordings"]
    recordings = list(channels.recordings)
    if len(recordings) < 2:
        raise Problem(
            "Fewer than two channels are linked.",
            why="A mean of channels needs two at least.",
            fix="Link a set of channels (Gather recordings, Select recordings).",
        )
    first = recordings[0]
    t = first.column("t")
    for other in recordings[1:]:
        times = other.column("t")
        if len(times) != len(t) or not np.array_equal(times, t):
            raise Problem(
                f"{other.label} and {first.label} do not share their sample times.",
                why="Only channels recorded together can be averaged sample by sample.",
                fix="Link channels of one session, sampled together (Resample them "
                "first if their rates differ).",
            )
    stack = np.vstack([r.column("value_uv") for r in recordings])
    mean = stack.mean(axis=0)
    names = [r.label for r in recordings]
    label = params["label"] or f"mean of {len(recordings)} channels"
    quality = np.bitwise_or.reduce(np.vstack([r.column("quality") for r in recordings]))
    result = recording_from_arrays(
        t,
        mean,
        list(first.segments),
        quality,
        **{
            **{k: v for k, v in first.meta.items() if k != "segments"},
            "label": label,
            "point": label,
            "averaged": names,
        },
    )
    correlation = np.corrcoef(stack[:, :: max(1, len(t) // 20000)])
    upper = correlation[np.triu_indices(len(recordings), 1)]
    ctx.log(
        f"{label}: {', '.join(names)}; correlation between channels from "
        f"{upper.min():.2f} to {upper.max():.2f}"
    )
    agreement = (
        "move closely together"
        if upper.min() >= 0.8
        else "move partly together"
        if upper.min() >= 0.5
        else "move little together: check that they measure the same thing"
    )
    ctx.headline(
        f"{plain.counted(len(recordings), 'channel')} averaged into one; they "
        f"{agreement} (correlation {upper.min():.2f} to {upper.max():.2f})"
    )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Channels averaged: {label}", label=label),
        subject=label,
        paragraphs=[
            say(
                "{count} channels recorded together were averaged sample by sample "
                "({names}); the correlation between pairs of them goes from "
                "{low:.2f} to {high:.2f}.",
                count=len(recordings),
                names=", ".join(names),
                low=float(upper.min()),
                high=float(upper.max()),
            )
        ],
        data={"channels": names, "correlation": correlation.round(4).tolist()},
    )
    return {"recording": result, "section": section}


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Four channels sharing a common signal, each with its own noise."""
    rng = np.random.default_rng(3)
    t = np.arange(3600) * 0.2
    common = 50 * np.sin(2 * np.pi * t / 120)
    channels = tuple(
        recording_from_arrays(
            t, common + rng.normal(0, 10, len(t)), label=f"channel_{k}"
        )
        for k in range(4)
    )
    return {"recordings": RecordingSet(channels)}, {}
