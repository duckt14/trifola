# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Leave out the windows the review sheet excludes.

Each excluded window (a touched electrode, a watering, a door left open) is
removed; the segment it falls in is split, and the piece after the cut says
it begins after an excluded window. Analyses then never cross the window as
if nothing had happened.

**Several channels.** Linked to a set, by default every recording loses
the windows of every sheet: channels recorded together keep sharing their
sample times, which the nodes that compare them sample by sample
(*Propagation*, *Common mode*) need, and a knock marked on one electrode
moved the others too. Turned off, each recording loses only the windows of
its own sheet.
"""

from typing import Any

import numpy as np

from trifola_sdk import Context, Problem, Recording, RecordingSet
from trifola_sdk import wording as plain
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section
from trifola_sdk.series import recording_from_arrays

NODE = {
    "id": "trifola.quality.exclude_windows",
    "name": "Exclude windows",
    "category": "Quality",
    "summary": {
        "does": "Leaves out the windows the review sheet excludes.",
        "when": "After reviewing a recording and marking what to leave out.",
        "gives": "The recording without those windows.",
    },
    "version": "1.1.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "recording": {
            "type": "Recording",
            "label": "Recording",
            "optional": True,
            "description": (
                "One recording to leave the excluded windows out of; link this "
                "or Recordings."
            ),
        },
        "recordings": {
            "type": "RecordingSet",
            "label": "Recordings",
            "optional": True,
            "description": (
                "Several recordings, each losing the windows of its own review sheet."
            ),
        },
    },
    "outputs": {
        "recording": {
            "type": "Recording",
            "label": "Without the windows",
            "optional": True,
            "description": (
                "The recording without the windows the review sheet excludes."
            ),
        },
        "recordings": {
            "type": "RecordingSet",
            "label": "All without the windows",
            "optional": True,
            "description": (
                "The recordings, each without the windows its review sheet excludes."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "together": {
            "type": "bool",
            "default": True,
            "label": "On a set: every window from every recording",
            "description": (
                "On a set, leave the windows of every sheet out of every "
                "recording, so channels recorded together keep sharing their "
                "sample times."
            ),
        },
    },
    "example": "example",
}


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Remove every excluded window, channel by channel."""
    one: Recording | None = inputs.get("recording")
    many: RecordingSet | None = inputs.get("recordings")
    if (one is None) == (many is None):
        raise Problem(
            "This node takes one recording or one set of recordings."
            if one is not None
            else "Nothing is linked to this node.",
            why="It leaves the excluded windows out of what it is given, one way "
            "or the other.",
            fix="Link either Recording or Recordings, not both.",
        )
    channels = [one] if one is not None else list(many.recordings)  # type: ignore[union-attr]
    if not channels:
        raise Problem(
            "The set of recordings is empty.",
            why="There is nothing to leave windows out of.",
            fix="Check the selection before this node.",
        )
    shared = None
    if many is not None and params["together"]:
        shared = [
            [start, end, f"{reason} ({r.label})"]
            for r in channels
            for start, end, reason in r.excluded
        ]
    done = [_exclude(recording, ctx, shared) for recording in channels]
    windows = sum(len(r.excluded) for r in channels)
    removed = sum(d[2] for d in done)
    total = sum(d[3] for d in done)
    marked = sum(1 for r in channels if r.excluded)
    where = (
        ""
        if len(done) == 1
        else (
            f" from all {plain.counted(len(done), 'recording')}"
            if shared is not None
            else f" from {plain.share(marked, len(done), 'recording')}"
        )
    )
    ctx.headline(
        f"{plain.counted(windows, 'window')} excluded{where}: "
        f"{plain.counted(removed, 'sample')} removed "
        f"({plain.percent(removed / total)})"
        if windows
        else (
            "No window to exclude: the recording passes unchanged"
            if len(done) == 1
            else "No window to exclude: the recordings pass unchanged"
        )
    )
    paragraphs = []
    for recording, (_, lines, out, _n) in zip(channels, done, strict=True):
        paragraphs.append(
            say(
                "{count} window(s) excluded by the review sheet, "
                "{samples} samples out.",
                count=len(lines),
                samples=out,
            )
            if len(done) == 1
            else say(
                "{label}: {count} window(s) excluded by the review sheet, "
                "{samples} samples out.",
                label=recording.label,
                count=len(lines),
                samples=out,
            )
        )
        paragraphs.extend(lines)
    labels = plain.listing([r.label for r in channels])
    section = report_section(
        ctx,
        NODE,
        params,
        say("Windows excluded: {label}", label=labels),
        subject=labels,
        paragraphs=paragraphs,
        numbers=[
            number(
                say("{label}: windows excluded", label=recording.label),
                say("{count}", count=len(lines)),
            )
            for recording, (_, lines, _o, _n) in zip(channels, done, strict=True)
        ],
    )
    if one is not None:
        return {"recording": done[0][0], "section": section}
    return {"recordings": RecordingSet(tuple(d[0] for d in done)), "section": section}


def _exclude(
    recording: Recording, ctx: Context, windows: list[Any] | None = None
) -> tuple[Recording, list[Any], int, int]:
    """The recording without its windows, the report lines, removed and total.

    ``windows``, when given, replaces the recording's own (a set's, together).
    """
    t = recording.column("t")
    keep = np.ones(len(t), dtype=bool)
    lines = []
    for start, end, reason in recording.excluded if windows is None else windows:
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
    kept = recording.subset(keep, "excluded", excluded=[])
    return kept, lines, int((~keep).sum()), len(t)


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Ten minutes with one minute excluded in the middle."""
    t = 1_700_000_000.0 + np.arange(3000) * 0.2
    recording = recording_from_arrays(
        t, np.zeros(len(t)), label="example", excluded=[[t[1000], t[1300], "touched"]]
    )
    return {"recording": recording}, {}
