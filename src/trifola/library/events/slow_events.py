# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Slow events: changes of level at the minute's scale.

The second pass of the October pulse count. A residual against a rolling
median cannot see what lasts as long as the median's window: with an 11 s
base an event rising in a minute is flattened, and widening the base to two
minutes the median starts following the event. Verified on a synthetic with
twenty known 25 µV events: none found either way. Here the medians of two
adjacent one-minute windows are compared instead (the detector of *Level
changes*), with the drift removed and the threshold at eight robust sigmas
of the quietest quarter of the changes.

Each event's duration is the run of samples above the threshold; its
amplitude is the change of level at its peak (signed).
"""

from typing import Any

import numpy as np

from trifola_sdk import Context, Events, PowerResult, Problem, Recording
from trifola_sdk import wording as plain
from trifola_sdk.events import find_slow_events
from trifola_sdk.methods import median_step
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section
from trifola_sdk.series import recording_from_arrays

from ._tables import to_events
from .short_pulses import summarise

NODE = {
    "id": "trifola.events.slow_events",
    "name": "Slow events",
    "category": "Events",
    "summary": {
        "does": "Finds slow events: changes of level that last minutes.",
        "when": "When the activity of interest is slower than spikes.",
        "gives": "Every event with its size, direction and duration, and a summary.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "hampel1974",
            "role": "method",
            "note": "the robust sigmas that set the threshold",
        },
    ],
    "inputs": {"recording": {"type": "Recording", "label": "Recording"}},
    "outputs": {
        "events": {
            "type": "Events",
            "label": "Slow events",
            "description": (
                "Every slow event: when, how large, which way, how long, "
                "how far above the noise."
            ),
        },
        "summary": {
            "type": "Table",
            "label": "Summary",
            "description": (
                "The recording in one row: how many events, how often, "
                "their typical size."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "sigmas": {
            "type": "float",
            "default": 8.0,
            "min": 1.0,
            "label": "Robust sigmas",
            "description": (
                "How far above the noise a change must rise to count, in "
                "robust standard deviations. Higher: fewer, surer events."
            ),
        },
        "window_s": {
            "type": "float",
            "default": 60.0,
            "min": 1.0,
            "unit": "s",
            "label": "Window",
            "description": "How long the detector looks on each side.",
        },
    },
    "requires": ["pandas"],
    "power_check": "power",
    "example": "example",
}


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """The slow events and their summary."""
    recording: Recording = inputs["recording"]
    t, values = recording.arrays()
    time = t - t[0]
    sigmas, window = float(params["sigmas"]), float(params["window_s"])
    found, scale = find_slow_events(time, values, sigmas, window)
    if not np.isfinite(scale):
        raise Problem(
            f"{recording.label} is too short for windows of {window:g} s.",
            why="Slow events are found by comparing windows of that length.",
            fix="Use shorter windows, or a longer recording.",
        )
    threshold = sigmas * scale
    hours = len(values) * median_step(time) / 3600.0
    events: Events = to_events(
        recording,
        found,
        threshold_uv=threshold,
        threshold_mode="global",
        local_threshold=False,
        scale_uv=scale,
        method=f"adjacent {window:g} s windows",
        hours=hours,
    )
    ctx.log(
        f"{recording.label}: {len(found)} slow event(s) in {hours:.2f} h beyond "
        f"{threshold:.3f} uV"
    )
    ctx.headline(
        f"{plain.counted(len(found), 'slow event')} in {plain.duration(hours * 3600)}"
        + (
            f", about {len(found) / hours:.3g} an hour"
            if hours > 0 and len(found)
            else ""
        )
        + f", beyond {threshold:.3g} µV"
    )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Slow events: {label}", label=recording.label),
        subject=recording.label,
        paragraphs=[
            say(
                "Changes of level between adjacent {window:g} s windows beyond "
                "{threshold:.2f} µV.",
                window=window,
                threshold=threshold,
            )
        ],
        numbers=[
            number(
                say("{label}: slow events", label=recording.label),
                say(
                    "{count} in {hours} h (threshold {threshold:.2f} µV)",
                    count=len(found),
                    hours=round(hours, 2),
                    threshold=threshold,
                ),
            )
        ],
        data={"threshold_uv": threshold, "hours": hours, "count": len(found)},
    )
    return {
        "events": events,
        "summary": summarise(found, threshold, hours, recording.label),
        "section": section,
    }


def synthetic(
    count: int = 20, seed: int = 13
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Ten hours of 30 nV noise with ``count`` events rising in a minute, 25 µV.

    Returns the times, the values and the samples where the events start.
    """
    fs = 4.99
    n = int(10 * 3600 * fs)
    rng = np.random.default_rng(seed)
    values = 100.0 + rng.normal(0, 0.03, n)
    starts = rng.choice(np.arange(1000, n - 9000, 8000), count, replace=False)
    for c in starts:
        d = np.arange(n) - c
        values += 25.0 * np.where(
            d < 0, 0, np.where(d < 300, d / 300.0, np.exp(-(d - 300) / 1500.0))
        )
    return np.arange(n) / fs, values, np.sort(starts)


def power(ctx: Context) -> PowerResult:
    """Twenty known slow events must be found where they are, and nothing else.

    A short-pulse pass finds none of them. An event counts as found when the
    detector puts one within two minutes of its start (its rise alone lasts
    one); every event the detector reports elsewhere counts against it.
    """
    time, values, starts = synthetic()
    found, _ = find_slow_events(time, values)
    reach = int(60 * 4.99)
    hits = {s for s in starts for e in found if abs(e["index"] - s) <= 2 * reach}
    stray = sum(1 for e in found if min(abs(e["index"] - starts)) > 2 * reach)
    return ctx.power_result(
        20,
        max(0, len(hits) - stray),
        minimum=18,
        detail=f"slow events found where they were ({stray} elsewhere)",
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """The synthetic with twenty slow events."""
    time, values, _ = synthetic()
    return {"recording": recording_from_arrays(time, values, label="synthetic")}, {}
