# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Resample a recording onto an even grid, segment by segment.

Many analyses (spectra, filters by band, events by band) want samples
evenly spaced, and slow electrophysiology rarely needs as many samples as
it was recorded with. Choose the new rate from the fastest activity to
keep: a few samples per period of it are needed (at one sample a second,
an activity of half a minute, as the fastest family of *S. commune*, has
thirty). Every later step costs as much less as the rate is lower.

Each continuous segment is handled on its own: a zero-phase low-pass filter
first (Butterworth, fourth order, at ``cutoff_fraction`` of the new Nyquist
frequency), then linear interpolation onto ``t0 + k / rate``. Nothing is
ever interpolated across a gap: a gap stays a gap, and the segments of the
result are those of the recording.

The filter is set from the rate *measured* from the samples' times, never
from a declared one: a declared rate that differs is said (guardrail
``rate.measured``). The monitoring station's scripts declared 20 samples a
second, its files held about 5, and their filter meant for 0.4 Hz cut at
0.1 Hz.

Review of ``core/fungal_preprocessing.py`` (station), what changed:

* the rate is measured, segment by segment (guardrail ``rate.measured``);
* the result keeps the recording's segments and its quality flags (each
  new sample takes the flag of the original sample at or just after it);
* segments too short for the filter are resampled without it, and said.
"""

from typing import Any

import numpy as np
from scipy import signal

from trifola_sdk import Context, Problem, Recording
from trifola_sdk import wording as plain
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section
from trifola_sdk.series import Segment, recording_from_arrays

NODE = {
    "id": "trifola.quality.resample",
    "name": "Resample",
    "category": "Quality",
    "summary": {
        "does": "Resamples a recording onto an even grid, segment by segment.",
        "when": "When a node needs evenly spaced samples, or fewer of them.",
        "gives": "The recording at the new rate.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "butterworth1930",
            "role": "method",
            "note": "the low-pass filter before resampling",
        },
        {
            "key": "kormylo1974",
            "role": "method",
            "note": (
                "the filter applied forwards and backwards, without shifting the phase"
            ),
        },
        {
            "key": "shannon1949",
            "role": "background",
            "note": "why frequencies above half the new rate must be removed first",
        },
        {
            "key": "adamatzky2023",
            "role": "background",
            "note": (
                "the fastest family of activity of S. commune, of about half a minute"
            ),
        },
    ],
    "inputs": {"recording": {"type": "Recording", "label": "Recording"}},
    "outputs": {
        "recording": {
            "type": "Recording",
            "label": "Resampled",
            "description": "The recording on an even grid, at the rate asked.",
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "rate_sps": {
            "type": "float",
            "default": 1.0,
            "min": 0.001,
            "unit": "samples/s",
            "label": "New rate",
            "description": "The new rate, in samples a second.",
        },
        "anti_alias": {
            "type": "bool",
            "default": True,
            "label": "Low-pass filter first",
            "description": (
                "Filter first, so faster changes do not fold back into slower ones."
            ),
        },
        "cutoff_fraction": {
            "type": "float",
            "default": 0.8,
            "min": 0.1,
            "max": 1.0,
            "label": "Filter cut-off (fraction of the new Nyquist frequency)",
            "description": (
                "Where the filter cuts, as a share of the highest "
                "frequency the new rate holds."
            ),
        },
        "declared_tolerance": {
            "type": "float",
            "default": 0.05,
            "min": 0.0,
            "max": 1.0,
            "label": "Declared rate may differ from the measured by",
            "description": (
                "The node warns if the declared rate differs from the "
                "measured by more than this."
            ),
        },
    },
    "guardrails": ["rate.measured", "segments.declared"],
    "example": "example",
}

ORDER = 4
"""Order of the Butterworth low-pass."""


def measured_rate(t: np.ndarray) -> float | None:
    """Samples per second from the median step between times."""
    steps = np.diff(t)
    steps = steps[steps > 0]
    return 1.0 / float(np.median(steps)) if len(steps) else None


def declared_rate(recording: Recording) -> float | None:
    """The rate the instrument declared, if it declared one."""
    instrument = recording.meta.get("instrument") or {}
    for value in (instrument.get("declared_rate_sps"), instrument.get("rate_sps")):
        if value:
            return float(value)
    return None


def resample_segment(
    t: np.ndarray,
    values: np.ndarray,
    rate_out: float,
    cutoff_hz: float | None,
) -> tuple[np.ndarray, np.ndarray, bool]:
    """One segment on the even grid; whether the filter could be applied."""
    count = int(np.floor((t[-1] - t[0]) * rate_out)) + 1
    grid = t[0] + np.arange(count) / rate_out
    filtered, applied = values, False
    rate_in = measured_rate(t)
    if cutoff_hz is not None and rate_in is not None and cutoff_hz < rate_in / 2:
        sos = signal.butter(ORDER, cutoff_hz / (rate_in / 2), output="sos")
        pad = 3 * (2 * len(sos) + 1)
        if len(values) > pad:
            filtered, applied = signal.sosfiltfilt(sos, values), True
    return grid, np.interp(grid, t, filtered), applied


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Resample every segment onto the even grid."""
    recording: Recording = inputs["recording"]
    rate_out = float(params["rate_sps"])
    t, values = recording.arrays()
    flags = recording.column("quality")
    index = recording.column("segment")
    rate_in = measured_rate(t)
    if rate_in is None:
        raise Problem(
            f"{recording.label} has too few samples to measure its rate.",
            why="Resampling needs the rate it starts from.",
            fix="Check the recording, or link another channel.",
        )
    if rate_out >= rate_in:
        raise Problem(
            f"{recording.label} has {rate_in:.3g} samples/s; resampling to "
            f"{rate_out:g} would invent samples.",
            why="Resampling here only reduces the rate: more samples would be "
            "made up between the real ones.",
            fix=f"Choose a rate below {rate_in:.3g} samples/s, or leave the "
            "recording as it is.",
        )
    declared = declared_rate(recording)
    if declared is not None:
        ctx.guard(
            "rate.measured",
            abs(declared - rate_in) <= params["declared_tolerance"] * rate_in,
            f"{recording.label}: declared {declared:g} samples/s, measured "
            f"{rate_in:.4g}; the filter follows the measured rate",
        )
    cutoff = params["cutoff_fraction"] * rate_out / 2 if params["anti_alias"] else None
    times, out, quality, segments = [], [], [], []
    unfiltered, dropped = 0, 0
    originals = recording.segments
    for number_, original in enumerate(originals):
        inside = index == number_
        if inside.sum() < 2:
            dropped += 1
            continue
        seg_t, seg_v = t[inside], values[inside]
        grid, resampled, applied = resample_segment(seg_t, seg_v, rate_out, cutoff)
        if len(grid) < 2:
            dropped += 1
            continue
        if cutoff is not None and not applied:
            unfiltered += 1
        nearest = np.clip(np.searchsorted(seg_t, grid), 0, len(seg_t) - 1)
        times.append(grid)
        out.append(resampled)
        quality.append(flags[inside][nearest])
        segments.append(
            Segment(float(grid[0]), float(grid[-1]), len(grid), original.after)
        )
    if not segments:
        raise Problem(
            f"{recording.label}: no segment is long enough to resample.",
            why="Each segment is resampled on its own grid.",
            fix="Use a higher rate, or a longer recording.",
        )
    if unfiltered:
        ctx.warn(
            "resample.unfiltered",
            f"{recording.label}: {unfiltered} segment(s) too short for the filter "
            "were resampled without it",
        )
    if dropped:
        ctx.log(f"{recording.label}: {dropped} segment(s) shorter than one new step")
    result = recording_from_arrays(
        np.concatenate(times),
        np.concatenate(out),
        segments,
        np.concatenate(quality),
        **{
            **{k: v for k, v in recording.meta.items() if k != "segments"},
            "rate_sps": rate_out,
            "resampled": {
                "measured_sps": round(rate_in, 6),
                "declared_sps": declared,
                "cutoff_hz": cutoff,
                "order": ORDER if cutoff is not None else None,
            },
        },
    )
    ctx.log(
        f"{recording.label}: {len(t)} samples at {rate_in:.4g}/s → "
        f"{result.data.num_rows} at {rate_out:g}/s in {len(segments)} segment(s)"
        + (f", low-pass at {cutoff:.3g} Hz" if cutoff is not None else "")
    )
    ctx.headline(
        f"Resampled from {rate_in:.3g} to {rate_out:g} "
        + ("sample" if rate_out == 1 else "samples")
        + " a second"
        + (", filtered first so nothing folds back" if cutoff is not None else "")
        + (f"; {plain.counted(dropped, 'short segment')} dropped" if dropped else "")
    )
    filtered = (
        say("after a zero-phase low-pass at {cutoff:.3g} Hz", cutoff=cutoff)
        if cutoff is not None
        else say("without a filter first")
    )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Resampled: {label}", label=recording.label),
        subject=recording.label,
        paragraphs=[
            say(
                "{before} samples at {rate_in:.4g} per second (measured) became "
                "{after} at {rate_out:g} per second, {filtered}, segment by segment.",
                before=len(t),
                rate_in=rate_in,
                after=result.data.num_rows,
                rate_out=rate_out,
                filtered=filtered,
            )
        ],
        numbers=[
            number(
                say("{label}: measured rate", label=recording.label),
                say("{rate:.4g} samples/s", rate=rate_in),
            )
        ],
        data={"measured_sps": rate_in, "rate_sps": rate_out, "cutoff_hz": cutoff},
    )
    return {"recording": result, "section": section}


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """An hour at 5 samples a second that declares 20, with a gap in the middle."""
    rng = np.random.default_rng(1)
    first = np.arange(9000) * 0.2
    second = first[-1] + 300 + np.arange(9000) * 0.2
    t = np.concatenate([first, second])
    values = np.sin(2 * np.pi * t / 30) * 20 + rng.normal(0, 2, len(t))
    recording = recording_from_arrays(
        t,
        values,
        [
            Segment(float(first[0]), float(first[-1]), 9000),
            Segment(float(second[0]), float(second[-1]), 9000, "undeclared gap"),
        ],
        label="example",
        instrument={"declared_rate_sps": 20.0},
    )
    return {"recording": recording}, {"rate_sps": 1.0}
