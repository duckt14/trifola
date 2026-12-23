# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Discard the first hours of a recording: the settling after the electrodes go in.

Inserting electrodes produces a transient that lasts up to an hour or more.
By default the hours come from the recording's review sheet (*Initial hours
to discard*); they can be given here instead. What remains keeps its
segments, and its meta says how much was discarded.

A shorted input has no electrode to settle: discarding hours from it, but
not from the specimen it is compared with, is the right choice there, and
the comparison nodes know it.

**Several channels.** Linked to a set, each recording's hours come from
its own sheet. By default every recording then starts at the same instant,
the latest of their own starts after settling: channels recorded together
keep sharing their sample times, which the nodes that compare them sample by
sample (*Propagation*, *Common mode*) need. Turned off, each recording loses
only its own hours.
"""

from typing import Any

import numpy as np

from trifola_sdk import Context, Problem, Recording, RecordingSet
from trifola_sdk import wording as plain
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section
from trifola_sdk.series import recording_from_arrays

NODE = {
    "id": "trifola.quality.discard_transient",
    "name": "Discard transient",
    "category": "Quality",
    "summary": {
        "does": "Discards the first hours, while the electrodes settle.",
        "when": "At the start of nearly every analysis.",
        "gives": "The recording without its first hours.",
    },
    "version": "1.1.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "mousavi2014",
            "role": "background",
            "note": "inserting electrodes causes a wound reaction in plant tissue",
        },
    ],
    "inputs": {
        "recording": {
            "type": "Recording",
            "label": "Recording",
            "optional": True,
            "description": (
                "One recording whose first hours to discard; link this or Recordings."
            ),
        },
        "recordings": {
            "type": "RecordingSet",
            "label": "Recordings",
            "optional": True,
            "description": (
                "Several recordings, each losing its own first hours, from its "
                "own review sheet."
            ),
        },
    },
    "outputs": {
        "recording": {
            "type": "Recording",
            "label": "Without the transient",
            "optional": True,
            "description": "The recording without its first hours.",
        },
        "recordings": {
            "type": "RecordingSet",
            "label": "All without the transient",
            "optional": True,
            "description": "The recordings, each without its first hours.",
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
        "same_start": {
            "type": "bool",
            "default": True,
            "label": "On a set: the same start for all",
            "description": (
                "On a set, start every recording at the latest end of settling "
                "among them, so channels recorded together keep sharing their "
                "sample times."
            ),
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
    """Keep what comes after the transient, channel by channel."""
    one: Recording | None = inputs.get("recording")
    many: RecordingSet | None = inputs.get("recordings")
    if (one is None) == (many is None):
        raise Problem(
            "This node takes one recording or one set of recordings."
            if one is not None
            else "Nothing is linked to this node.",
            why="It discards the first hours of what it is given, one way or the "
            "other.",
            fix="Link either Recording or Recordings, not both.",
        )
    channels = [one] if one is not None else list(many.recordings)  # type: ignore[union-attr]
    if not channels:
        raise Problem(
            "The set of recordings is empty.",
            why="There is nothing to discard hours from.",
            fix="Check the selection before this node.",
        )
    until = None
    if many is not None and params["same_start"]:
        until = max(float(r.column("t")[0]) + _hours(r, params) for r in channels)
    done = [_discard(recording, params, ctx, until) for recording in channels]
    seconds = [d[1] for d in done]
    kept_share = sum(d[2] for d in done) / max(1, sum(d[3] for d in done))
    sheet = " (as the review sheet says)" if params["from_sheet"] else ""
    if len(done) == 1:
        ctx.headline(
            f"The first {plain.duration(seconds[0])} discarded{sheet}; "
            f"{plain.percent(kept_share)} of the samples kept"
            if seconds[0] > 0
            else "Nothing discarded: the review sheet marks no transient"
        )
    elif any(s > 0 for s in seconds) and until is not None:
        ctx.headline(
            f"{plain.counted(len(done), 'recording')} start together, after the "
            f"longest settling{sheet} ({plain.duration(max(seconds))}); "
            f"{plain.percent(kept_share)} of the samples kept"
        )
    elif any(s > 0 for s in seconds):
        hours = ", ".join(
            f"{r.label} {plain.duration(s)}"
            for r, s in zip(channels, seconds, strict=True)
        )
        ctx.headline(
            f"First hours discarded from {plain.counted(len(done), 'recording')}"
            f"{sheet}: {hours}; {plain.percent(kept_share)} of the samples kept"
        )
    else:
        ctx.headline(
            f"Nothing discarded: no review sheet of the "
            f"{plain.counted(len(done), 'recording')} marks a transient"
        )
    source = (
        say("from the review sheet")
        if params["from_sheet"]
        else say("as set on the node")
    )
    labels = plain.listing([r.label for r in channels])
    section = report_section(
        ctx,
        NODE,
        params,
        say("Settling time discarded: {label}", label=labels),
        subject=labels,
        paragraphs=[
            say(
                "{hours:.2f} h discarded at the start ({source}); {kept} of "
                "{total} samples kept.",
                hours=gone / 3600,
                source=source,
                kept=kept,
                total=total,
            )
            if len(done) == 1
            else say(
                "{label}: {hours:.2f} h discarded at the start ({source}); {kept} "
                "of {total} samples kept.",
                label=recording.label,
                hours=gone / 3600,
                source=source,
                kept=kept,
                total=total,
            )
            for recording, (_, gone, kept, total) in zip(channels, done, strict=True)
        ],
        numbers=[
            number(
                say("{label}: hours discarded at the start", label=recording.label),
                say("{hours:.2f} h", hours=gone / 3600),
            )
            for recording, (_, gone, _k, _t) in zip(channels, done, strict=True)
        ],
        data={"discarded_s": seconds[0] if len(seconds) == 1 else seconds},
    )
    if one is not None:
        return {"recording": done[0][0], "section": section}
    return {"recordings": RecordingSet(tuple(d[0] for d in done)), "section": section}


def _hours(recording: Recording, params: dict[str, Any]) -> float:
    """The seconds of settling to discard from a recording."""
    if params["from_sheet"]:
        return float(recording.transient_s)
    return float(params["hours"]) * 3600.0


def _discard(
    recording: Recording,
    params: dict[str, Any],
    ctx: Context,
    until: float | None = None,
) -> tuple[Recording, float, int, int]:
    """The recording without its first hours, the seconds gone, kept and total.

    ``until``, when given, is the instant every recording of a set starts at.
    """
    t = recording.column("t")
    seconds = _hours(recording, params) if until is None else max(0.0, until - t[0])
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
    done = float(recording.meta.get("discarded_s", 0.0)) + seconds
    kept = recording.subset(keep, "transient", transient_s=0.0, discarded_s=done)
    return kept, seconds, int(keep.sum()), len(t)


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two hours at 5 samples a second; the first hour goes."""
    t = np.arange(36000) * 0.2
    recording = recording_from_arrays(
        t, np.zeros(len(t)), label="example", transient_s=3600.0
    )
    return {"recording": recording}, {"from_sheet": True}
