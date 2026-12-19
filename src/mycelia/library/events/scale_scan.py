# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Scale scan: the change detector at every window length, to choose one.

The change detector compares the medians of two adjacent windows, and sees
well only the events that last about as long as the window. Not knowing how
long a specimen's events last, every scale is tried: for each window length
the table gives the noise (one robust sigma), the threshold, the events and
their rate.

**The suggestion.** Averaging, sigma falls while noise dominates and rises
again when drift does: the minimum of sigma is the boundary. Up to it the
threshold is made of noise and the counts are honest; beyond it the
threshold is made of drift and its zeros say nothing. Among the scales up
to the minimum, the one with most events is suggested. The suggestion is
*weak* when counts are small (under ten, or within the Poisson fluctuation
of the runner-up): between 6 and 3 events, "the scale with most events" is
"the scale that was lucky". With no event at the credible scales no window
is suggested: an empty suggestion is better than a misleading one.

Link the suggestion to *Level changes* to search at that window.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Problem, Recording, Table
from mycelia_sdk import wording as plain
from mycelia_sdk.events import recommend_window, scan_scales
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section
from mycelia_sdk.series import recording_from_arrays

NODE = {
    "id": "mycelia.events.scale_scan",
    "name": "Scale scan",
    "category": "Events",
    "summary": {
        "does": "Runs the change detector at many window lengths, to choose one.",
        "when": (
            "Before Level changes, when you do not know which window suits your signal."
        ),
        "gives": "How many events each window finds, and the window suggested.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "allan1966",
            "role": "background",
            "note": (
                "averaging longer lowers the noise until drift takes over: the "
                "minimum marks the boundary"
            ),
        },
        {
            "key": "hampel1974",
            "role": "method",
            "note": "the robust sigma at each window length",
        },
    ],
    "inputs": {"recording": {"type": "Recording", "label": "Recording"}},
    "outputs": {
        "scan": {
            "type": "Table",
            "label": "Scales",
            "description": (
                "One row per window length: the threshold and how many events it finds."
            ),
        },
        "suggestion": {
            "type": "Table",
            "label": "Suggested window",
            "description": (
                "The window that finds events most credibly, for Level changes."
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
            "default": 6.0,
            "min": 1.0,
            "label": "Robust sigmas",
            "description": (
                "How far above the noise a change must rise to count, in "
                "robust standard deviations. Higher: fewer, surer events."
            ),
        },
        "scales": {
            "type": "str",
            "default": "5, 10, 20, 30, 60, 120, 300, 600",
            "label": "Window lengths (s)",
            "description": (
                "The window lengths to try, in seconds, separated by commas."
            ),
        },
    },
    "requires": ["pandas"],
    "example": "example",
}


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """One row per scale, and the suggestion."""
    recording: Recording = inputs["recording"]
    t, values = recording.arrays()
    time = t - t[0]
    scales = tuple(
        float(x)
        for x in str(params["scales"]).replace(";", ",").split(",")
        if x.strip()
    )
    if not scales:
        raise Problem(
            "No window length is given.",
            why="The scan measures the events at each window length written.",
            fix="Write some lengths in seconds, separated by commas (for "
            "example 5, 10, 20).",
        )
    rows = scan_scales(time, values, float(params["sigmas"]), scales)
    if not rows:
        raise Problem(
            f"{recording.label} is too short for any of the windows.",
            why="Each window must fit in the recording several times.",
            fix="Use shorter windows, or a longer recording.",
        )
    suggestion = recommend_window(rows)
    hours = float(time[-1] / 3600)
    suggestion["hours"] = hours
    if suggestion["window_s"] is None:
        ctx.log(
            f"{recording.label}: no credible scale finds events; no window suggested"
        )
    else:
        ctx.log(
            f"{recording.label}: {suggestion['window_s']:g} s suggested "
            f"({suggestion['events']} events"
            + (", weak: small counts)" if suggestion["weak"] else ")")
        )
    ctx.headline(
        "No window finds events credibly: nothing to suggest"
        if suggestion["window_s"] is None
        else f"A window of {plain.duration(suggestion['window_s'])} is suggested; "
        f"it finds {plain.counted(suggestion['events'], 'event')}"
        + (", too few to be sure" if suggestion["weak"] else "")
    )
    units = {
        "window_s": "s",
        "sigma_uv": "uV",
        "threshold_uv": "uV",
        "events_per_hour": "1/h",
    }
    numbers = []
    if suggestion["window_s"] is not None:
        numbers.append(
            number(
                say("{label}: suggested window", label=recording.label),
                say("{window:g} s", window=suggestion["window_s"]),
            )
        )
    if suggestion["weak"]:
        numbers.append(
            number(
                say("choice of the time scale"),
                say(
                    "weak suggestion: the counts are too small for one scale to be "
                    "better than the others"
                ),
                key=True,
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Scale scan: {label}", label=recording.label),
        subject=recording.label,
        paragraphs=[
            say(
                "{window:g} s: sigma {sigma:.3f} µV, threshold {threshold:.2f} µV, "
                "{events} events.",
                window=r["window_s"],
                sigma=r["sigma_uv"],
                threshold=r["threshold_uv"],
                events=r["events"],
            )
            for r in rows
        ]
        + (
            [say("No credible scale finds events: no window is suggested.")]
            if suggestion["window_s"] is None
            else []
        ),
        numbers=numbers,
        data={"suggestion": suggestion},
    )
    return {
        "scan": Table.of(pd.DataFrame(rows), units, label=recording.label),
        "suggestion": Table.of(
            pd.DataFrame([suggestion]),
            {"window_s": "s", "hours": "h"},
            label=recording.label,
        ),
        "section": section,
    }


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Three hours of white noise with twelve 10 s steps up and back."""
    fs = 5.0
    n = int(3 * 3600 * fs)
    rng = np.random.default_rng(4)
    values = rng.normal(0, 0.5, n)
    for c in rng.choice(np.arange(5000, n - 5000, 3000), 12, replace=False):
        values[c : c + 50] += 8.0
    time = np.arange(n) / fs
    return {"recording": recording_from_arrays(time, values, label="synthetic")}, {}
