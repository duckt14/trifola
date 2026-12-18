# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Remove the slow drift of the electrodes with a moving median.

Electrodes polarise and drift, over hours and days, on any organism and
with any instrument, and the drift is not a straight line: removing a line
leaves a remainder larger than the events looked for. A moving median
follows the drift and ignores short events.

Its window decides what counts as drift: whatever is slower than the window
is removed with it. The window must therefore be longer than the slowest
activity to be kept, which depends on the organism and the question: the
variation potentials of plants last minutes, the slowest family of activity
of *S. commune* lasts hours (Adamatzky and others, 2023). Set
``slowest_activity_h`` to the slowest activity you want to keep: a window
not longer than it is said (guardrail ``baseline.slow_family``). The
defaults (window 12 h, slowest activity 2 h) keep every family known in
fungi.

A median follows a drift that bends slowly compared with its window. A
drift that turns within the window (a swing of hours, as the window) is
followed late near its turns, by part of its height: there the window must
be shorter, at the price said above.

The median is computed inside each segment, never across a gap. Near the
ends of a segment, and in a segment shorter than the window, it uses the
samples there are (the window shrinks); the meta says how many segments
were shorter than the window.

Review of ``core/fungal_preprocessing.py`` (station), what changed: there
the gaps were filled by interpolation before the median, so the window ran
across gaps on invented values; here every segment has its own baseline.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Recording, TimeSeries
from mycelia_sdk import wording as plain
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section
from mycelia_sdk.series import Segment, recording_from_arrays

NODE = {
    "id": "mycelia.quality.remove_baseline",
    "name": "Remove baseline",
    "category": "Quality",
    "summary": {
        "does": "Removes the slow drift of the electrodes.",
        "when": "Before finding events or measuring activity.",
        "gives": "The recording without its drift, and the drift itself.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "tukey1977",
            "role": "method",
            "note": (
                "the running median that follows the drift and ignores short events"
            ),
        },
        {
            "key": "adamatzky2023",
            "role": "background",
            "note": (
                "the slowest family of activity of S. commune, of hours, that the "
                "window must exceed"
            ),
        },
        {
            "key": "vodeneev2015",
            "role": "background",
            "note": "variation potentials of plants, of a minute to several minutes",
        },
    ],
    "inputs": {"recording": {"type": "Recording", "label": "Recording"}},
    "outputs": {
        "recording": {
            "type": "Recording",
            "label": "Without the baseline",
            "description": "The recording without its slow drift.",
        },
        "baseline": {
            "type": "TimeSeries",
            "label": "The baseline removed",
            "description": "The drift that was removed, to look at.",
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "slowest_activity_h": {
            "type": "float",
            "default": 2.0,
            "min": 0.0,
            "unit": "h",
            "label": "Slowest activity to keep",
            "description": (
                "The slowest activity you want to keep: the node warns if"
                " the window is not longer."
            ),
        },
        "window_h": {
            "type": "float",
            "default": 12.0,
            "min": 0.01,
            "unit": "h",
            "label": "Moving median window",
            "description": (
                "How slow a change must be to count as drift. Longer: "
                "keeps slower activity, but follows the drift less "
                "closely."
            ),
        },
    },
    "guardrails": ["baseline.slow_family", "segments.declared"],
    "example": "example",
}


def moving_median(values: np.ndarray, window: int) -> np.ndarray:
    """A centred moving median of ``window`` samples (odd), shrinking at the ends."""
    window = max(3, int(window) | 1)
    series = pd.Series(values)
    return series.rolling(window, center=True, min_periods=1).median().to_numpy()


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Subtract each segment's moving median."""
    recording: Recording = inputs["recording"]
    window_h = float(params["window_h"])
    ctx.guard(
        "baseline.slow_family",
        window_h > params["slowest_activity_h"],
        f"a {window_h:g} h window removes activity slower than about {window_h:g} h "
        f"together with the drift, and the activity to keep lasts up to "
        f"{params['slowest_activity_h']:g} h",
    )
    t, values = recording.arrays()
    index = recording.column("segment")
    baseline = np.empty_like(values)
    shorter = 0
    for number_, segment in enumerate(recording.segments):
        inside = index == number_
        seg_t = t[inside]
        if len(seg_t) < 2:
            baseline[inside] = values[inside]
            continue
        step = float(np.median(np.diff(seg_t)))
        window = round(window_h * 3600 / step) if step > 0 else len(seg_t)
        if segment.end_t - segment.start_t < window_h * 3600:
            shorter += 1
        baseline[inside] = moving_median(values[inside], window)
    corrected = values - baseline
    if shorter:
        ctx.log(
            f"{recording.label}: {shorter} of {len(recording.segments)} segment(s) "
            f"shorter than {window_h:g} h; their median uses the samples there are"
        )
    segments = [
        Segment(s.start_t, s.end_t, s.rows, s.after) for s in recording.segments
    ]
    result = recording_from_arrays(
        t,
        corrected,
        segments,
        recording.column("quality"),
        **{
            **{k: v for k, v in recording.meta.items() if k != "segments"},
            "baseline": {"method": "moving median", "window_h": window_h},
        },
    )
    drift = TimeSeries.of(
        {"t": t, "value": baseline},
        label=f"{recording.label}: baseline",
        unit="uV",
        band=[None, 1 / (window_h * 3600)],
        source=recording.label,
    )
    spread = float(np.percentile(baseline, 99) - np.percentile(baseline, 1))
    ctx.log(
        f"{recording.label}: moving median over {window_h:g} h removed; the "
        f"baseline spans {spread:.4g} µV (1st to 99th percentile)"
    )
    ctx.headline(
        f"Slow drift removed (median over {plain.duration(window_h * 3600)}); it "
        f"wandered over {spread:.0f} µV"
    )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Baseline removed: {label}", label=recording.label),
        subject=recording.label,
        paragraphs=[
            say(
                "A moving median over {window:g} h was subtracted, segment by "
                "segment; the drift it removed spans {spread:.4g} µV between its "
                "1st and 99th percentiles.",
                window=window_h,
                spread=spread,
            )
        ],
        numbers=[
            number(
                say(
                    "{label}: drift removed (1st-99th percentile)",
                    label=recording.label,
                ),
                say("{spread:.4g} µV", spread=spread),
            )
        ],
        data={"window_h": window_h, "drift_span_uv": spread, "shorter": shorter},
    )
    return {"recording": result, "baseline": drift, "section": section}


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """A day at one sample a second: a drift over days and a ten-minute rhythm."""
    t = np.arange(86400.0)
    drift = 2000 * np.sin(2 * np.pi * t / (10 * 86400)) + 0.01 * t
    rhythm = 30 * np.sin(2 * np.pi * t / 600)
    recording = recording_from_arrays(t, drift + rhythm, label="example")
    return {"recording": recording}, {"window_h": 12.0}
