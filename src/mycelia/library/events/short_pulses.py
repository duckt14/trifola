# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Short pulses: rare, large, brief excursions from the local baseline.

The baseline is an 11 s rolling median; a pulse is where the residual
exceeds a threshold, and its duration is the time it stays beyond half its
peak. Pulses longer than two seconds are left to *Slow events*: beyond that
it is no longer an instrumental pulse but something the signal did.

**The threshold.** Three ways, and the choice changes the counts:

- *local* (the default, as October): eight times the dispersion of the ten
  minutes around each point. With one threshold for the whole recording,
  where the baseline is restless noise crosses it by itself and the
  detector counts "pulses" where there is drift: on a synthetic with sixty
  pulses inside an episodic drift it found 221.
- *global*: eight times the dispersion of the whole recording.
- *fixed*: the same amplitude in microvolts, for every recording. Counts are
  comparable between recordings only at the same amplitude (the
  ``threshold.common`` guardrail): the October comparison at eight sigmas
  each put the specimen at 4.75 µV and the instrument at 0.19 µV.

The threshold used is written in the events' meta and in the summary: "a
pulse beyond eight sigmas" alone says nothing.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Events, PowerResult, Problem, Recording, Table
from mycelia_sdk import wording as plain
from mycelia_sdk.events import (
    PULSE_MAX_S,
    find_pulses,
)
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section
from mycelia_sdk.series import recording_from_arrays

from ._tables import to_events

NODE = {
    "id": "mycelia.events.short_pulses",
    "name": "Short pulses",
    "category": "Events",
    "summary": {
        "does": (
            "Finds short pulses: rare, large, brief departures from the local baseline."
        ),
        "when": "To count spikes, or to compare the specimen's with a control's.",
        "gives": "Every pulse with its size, direction and duration, and a summary.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "tukey1977",
            "role": "method",
            "note": "the running median that is the local baseline",
        },
        {
            "key": "hampel1974",
            "role": "method",
            "note": (
                "the dispersion, from the median absolute deviation, that sets the "
                "threshold"
            ),
        },
    ],
    "inputs": {"recording": {"type": "Recording", "label": "Recording"}},
    "outputs": {
        "pulses": {
            "type": "Events",
            "label": "Pulses",
            "description": (
                "Every short pulse: when, how large, which way, how long,"
                " how far above the noise."
            ),
        },
        "summary": {
            "type": "Table",
            "label": "Summary",
            "description": (
                "The recording in one row: how many pulses, how often, "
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
        "threshold": {
            "type": "choice",
            "default": "local",
            "choices": ["local", "global", "fixed"],
            "label": "Threshold",
            "description": (
                "How the size limit is set: from the local noise, from "
                "the noise of the whole recording, or a fixed amplitude."
            ),
        },
        "sigmas": {
            "type": "float",
            "default": 8.0,
            "min": 1.0,
            "label": "Robust sigmas (local and global)",
            "description": (
                "With a local or global threshold: how many robust "
                "standard deviations above the noise."
            ),
        },
        "threshold_uv": {
            "type": "float",
            "default": None,
            "min": 0.0,
            "unit": "uV",
            "label": "Amplitude (fixed)",
            "description": (
                "With a fixed threshold: the amplitude a pulse must exceed, in µV."
            ),
        },
        "baseline_s": {
            "type": "float",
            "default": 11.0,
            "min": 0.5,
            "unit": "s",
            "label": "Baseline median",
            "description": (
                "The length of the moving median the pulses stand out from."
            ),
        },
        "max_duration_s": {
            "type": "float",
            "default": 2.0,
            "min": 0.0,
            "unit": "s",
            "label": "Longest pulse (0: keep all)",
            "description": "Longer departures are not pulses; 0: keep all.",
        },
    },
    "requires": ["pandas"],
    "power_check": "power",
    "example": "example",
}


def detect(
    recording: Recording, params: dict[str, Any]
) -> tuple[list[dict[str, Any]], float, float, float]:
    """Pulses, the detector's scale, the threshold used (µV) and the hours searched."""
    t, values = recording.arrays()
    time = t - t[0]
    mode = params["threshold"]
    given = params.get("threshold_uv")
    if mode == "fixed" and not given:
        raise Problem(
            "The threshold is fixed, but no amplitude is given.",
            why="A fixed threshold is an amplitude in microvolts.",
            fix="Write it in Amplitude (fixed), or choose a threshold relative "
            "to the noise.",
        )
    fixed = float(given) if given else 0.0
    found, scale, step = find_pulses(
        time,
        values,
        float(params["sigmas"]),
        float(params["baseline_s"]),
        local=mode == "local",
        threshold_uv=fixed if mode == "fixed" else None,
    )
    longest = float(params["max_duration_s"])
    if longest > 0:
        found = [p for p in found if p["duration_s"] <= longest]
    threshold = fixed if mode == "fixed" else float(params["sigmas"]) * scale
    hours = len(values) * step / 3600.0
    return found, scale, threshold, hours


def summarise(
    found: list[dict[str, Any]], threshold: float, hours: float, label: str = ""
) -> Table:
    """Count, rate, threshold and amplitudes, as the October summary."""
    amplitudes = np.abs([p["amplitude"] for p in found])
    row = {
        "hours": hours,
        "events": len(found),
        "per_hour": len(found) / hours if hours > 0 else None,
        "threshold_uv": threshold,
        "amplitude_min_uv": float(amplitudes.min()) if len(found) else None,
        "amplitude_median_uv": float(np.median(amplitudes)) if len(found) else None,
        "amplitude_max_uv": float(amplitudes.max()) if len(found) else None,
        "duration_median_s": float(np.median([p["duration_s"] for p in found]))
        if found
        else None,
    }
    units = {
        "hours": "h",
        "per_hour": "1/h",
        "threshold_uv": "uV",
        "amplitude_min_uv": "uV",
        "amplitude_median_uv": "uV",
        "amplitude_max_uv": "uV",
        "duration_median_s": "s",
    }
    return Table.of(pd.DataFrame([row]), units, label=label)


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """The pulses and their summary."""
    recording: Recording = inputs["recording"]
    found, scale, threshold, hours = detect(recording, params)
    if not np.isfinite(scale):
        raise Problem(
            f"{recording.label} has too few samples, or none that varies.",
            why="The threshold is set from the signal's own spread: a flat "
            "signal has none.",
            fix="Check the recording (Signal strips), or link another channel.",
        )
    pulses: Events = to_events(
        recording,
        found,
        threshold_uv=threshold,
        threshold_mode=params["threshold"],
        local_threshold=params["threshold"] == "local",
        scale_uv=scale,
        method=f"residual from a {params['baseline_s']:g} s rolling median",
        hours=hours,
    )
    ctx.log(
        f"{recording.label}: {len(found)} pulse(s) in {hours:.2f} h beyond "
        f"{threshold:.3f} uV ({params['threshold']} threshold)"
    )
    ctx.headline(
        f"{plain.counted(len(found), 'short pulse')} in {plain.duration(hours * 3600)}"
        + (
            f", about {len(found) / hours:.3g} an hour"
            if hours > 0 and len(found)
            else ""
        )
        + f", beyond {threshold:.3g} µV"
    )
    summary = summarise(found, threshold, hours, recording.label)
    row = summary.data.to_pylist()[0]
    name = recording.label
    numbers = [
        number(
            say("{label}: short pulses", label=name),
            say(
                "{count} in {hours} h (threshold {threshold:.2f} µV)",
                count=len(found),
                hours=round(hours, 2),
                threshold=threshold,
            ),
            key=True,
        )
    ]
    if found:
        numbers += [
            number(
                say("{label}: pulse amplitudes", label=name),
                say(
                    "from {low} to {high} µV, median {median}",
                    low=round(row["amplitude_min_uv"], 2),
                    high=round(row["amplitude_max_uv"], 2),
                    median=round(row["amplitude_median_uv"], 2),
                ),
                key=True,
            ),
            number(
                say("{label}: median duration of the pulses", label=name),
                say("{duration:.2f} s", duration=row["duration_median_s"]),
                key=True,
            ),
        ]
    mode = {
        "local": say("a local threshold, eight times the dispersion around each point"),
        "global": say("one threshold for the whole recording"),
        "fixed": say("a fixed amplitude"),
    }[params["threshold"]]
    section = report_section(
        ctx,
        NODE,
        params,
        say("Short pulses: {label}", label=name),
        subject=name,
        paragraphs=[
            say(
                "Pulses of {longest:g} s or less beyond {threshold:.2f} µV, with "
                "{mode}.",
                longest=float(params["max_duration_s"]),
                threshold=threshold,
                mode=mode,
            )
        ],
        numbers=numbers,
        data={
            "threshold_uv": threshold,
            "hours": hours,
            "count": len(found),
            "counts": True,
        },
    )
    return {"pulses": pulses, "summary": summary, "section": section}


def synthetic(count: int = 20, seed: int = 13) -> tuple[np.ndarray, np.ndarray]:
    """Two hours of 30 nV noise at 4.99 Hz with ``count`` pulses of 20 µV."""
    fs = 4.99
    n = int(2 * 3600 * fs)
    rng = np.random.default_rng(seed)
    values = 100.0 + rng.normal(0, 0.03, n)
    for i in rng.choice(np.arange(50, n - 50), count, replace=False):
        values[i] += 20.0 * rng.choice([-1, 1])
    return np.arange(n) / fs, values


def power(ctx: Context) -> PowerResult:
    """Twenty known pulses must be found, with either threshold."""
    time, values = synthetic()
    found = 0
    for local in (True, False):
        pulses, _, _ = find_pulses(time, values, local=local)
        found += sum(1 for p in pulses if p["duration_s"] <= PULSE_MAX_S)
    return ctx.power_result(40, found, minimum=38, detail="injected pulses found")


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """The synthetic with twenty pulses."""
    time, values = synthetic()
    return {"recording": recording_from_arrays(time, values, label="synthetic")}, {}
