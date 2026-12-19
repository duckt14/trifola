# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The state of a signal, window by window: a vector of numbers that describe it.

A *state* is not a waveform but a persistent condition: how much energy
there is at each time scale, at what level, how steady, what colour the
noise has. This node describes each window (*Window*, every *Step*) of
one or several recordings with such a vector:

* **level**: median and range (5th to 95th percentile) of the signal, its
  robust spread, and the noise of its sample-to-sample differences;
* **bands**: the robust spread of the signal filtered to each band of
  *Bands*, written ``name: shortest-longest`` (periods in seconds,
  separated by semicolons; *Preset* fills them for *S. commune*);
* **shares and ratios**: the share of the energy in each band, and the
  ratio of each band to the next. They have no units, so they survive any
  change that scales every level together, such as an electrode slowly
  degrading or a change of gain: the main defence against describing the
  apparatus rather than the organism;
* **stationarity**: how much the spread varies among *Sub-windows*
  (a steady regime, or one in transition); the trend within the window;
* **colour and shape**: the spectral slope alpha (power as 1/f^alpha,
  fitted over the window's middle frequencies), skewness and kurtosis
  (sparse events give heavy tails, steady noise none).

Each window also carries what is needed to unmask false states:
``days_since_start`` (states ordered in time rather than recurring describe
an ageing apparatus), the segment it comes from, and, with an *Environment*
linked, the mean of each of *Environment variables* in it, kept apart from
the signal's features.

Windows are laid on a grid of the clock shared by every channel, and a
window less than *Least share observed* present, or across a gap, is left
out. Each band is filtered on the signal averaged down to a rate the band
needs; a band longer than a segment can hold gives no value in it.

Review of the station's ``state_features.py``: the same families of
features, computable in a stream with constant memory (the condition for a
device to reproduce them). Changed: the shares are of energy (squared
spreads), as their name says; bands are any the user writes, not three
fixed ones; the noise of differences replaces the station's segment
quality, which needed its own harvest of segments.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Problem, Recording, Table
from mycelia_sdk import wording as plain
from mycelia_sdk.filters import even_rate, segments_of
from mycelia_sdk.report import say
from mycelia_sdk.report import section as report_section
from mycelia_sdk.series import Segment, recording_from_arrays

from ._features import band_features, band_series, bands_of, mad, window_features

NODE = {
    "id": "mycelia.states.state_features",
    "name": "State features",
    "category": "States",
    "summary": {
        "does": "Describes the signal window by window with a set of numbers.",
        "when": "Before State classes or State index.",
        "gives": "A row per window: level, range, noise, trend, spectrum and more.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "hampel1974",
            "role": "method",
            "note": "the robust spreads",
        },
        {
            "key": "butterworth1930",
            "role": "method",
            "note": "the band filters",
        },
        {
            "key": "kormylo1974",
            "role": "method",
            "note": (
                "the band filters applied forwards and backwards, without shifting "
                "the phase"
            ),
        },
        {
            "key": "welch1967",
            "role": "method",
            "note": "the spectrum whose slope is the colour of the window",
        },
    ],
    "inputs": {
        "recording": {
            "type": "Recording",
            "label": "Signal",
            "optional": True,
            "description": "One channel to describe; link this or Signals.",
        },
        "recordings": {
            "type": "RecordingSet",
            "label": "Signals",
            "optional": True,
            "description": "Several channels to describe; link this or Signal.",
        },
        "environment": {
            "type": "Table",
            "label": "Environment",
            "optional": True,
            "description": (
                "Readings of the surroundings, as Load environment gives "
                "them; optional, to set the result beside the conditions."
            ),
        },
    },
    "outputs": {
        "features": {
            "type": "Table",
            "label": "Window by window",
            "description": (
                "One row per window: level, range, noise, trend, spectrum"
                " and more, for State classes and State index."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "preset": {
            "type": "choice",
            "default": "custom",
            "choices": ["custom", "S. commune (Adamatzky 2023)"],
            "fills": {
                "S. commune (Adamatzky 2023)": {
                    "bands": "very slow: 1800-86400; slow: 120-7200; fast: 10-300",
                },
            },
            "label": "Preset",
            "description": (
                "Bands known for an organism; choosing one fills in the bands."
            ),
        },
        "bands": {
            "type": "str",
            "default": "hours: 3600-43200; minutes: 60-3600",
            "label": "Bands (name: shortest-longest, in seconds; separated by ;)",
            "description": (
                "Bands of the spectrum to measure, as name: shortest-"
                "longest in seconds, separated by ;."
            ),
        },
        "window_s": {
            "type": "float",
            "default": 3600.0,
            "min": 10.0,
            "unit": "s",
            "label": "Window",
            "description": "How long each window is.",
        },
        "step_s": {
            "type": "float",
            "default": 1800.0,
            "min": 1.0,
            "unit": "s",
            "label": "Step",
            "description": "How far one window starts after the previous.",
        },
        "min_coverage": {
            "type": "float",
            "default": 0.9,
            "min": 0.0,
            "max": 1.0,
            "label": "Least share observed",
            "description": (
                "The least share of a window that must have samples; "
                "emptier windows are left out."
            ),
        },
        "subwindows": {
            "type": "int",
            "default": 6,
            "min": 3,
            "max": 60,
            "label": "Sub-windows",
            "description": (
                "Into how many pieces each window is cut for its trend and spread."
            ),
        },
        "variables": {
            "type": "str",
            "default": "temperature_c, humidity_pct, light_lux",
            "label": "Environment variables (separated by commas)",
            "description": (
                "Which environmental readings to use, separated by "
                "commas, by column name."
            ),
        },
    },
    "guardrails": ["band.underdetermined", "segments.declared"],
    "example": "example",
}


def grid(first: float, last: float, window: float, step: float) -> np.ndarray:
    """Window starts on multiples of the step, ending by ``last``."""
    begin = np.floor(first / step) * step
    starts = begin + step * np.arange(int(np.floor((last - begin) / step)) + 1)
    return np.asarray(starts[starts + window <= last + 1e-9 * max(1.0, abs(last))])


def describe(
    recording: Recording,
    params: dict[str, Any],
    ctx: Context,
    origin: float,
) -> pd.DataFrame:
    """Every window of one recording."""
    bands = bands_of(params["bands"])
    t, values = recording.arrays()
    segment = recording.column("segment")
    usable = recording.usable_mask() & np.isfinite(values)
    rate = even_rate(t)
    pieces = segments_of(recording)
    longest_piece = max((t[p[-1]] - t[p[0]] for p in pieces if len(p)), default=0.0)
    filtered = {}
    for band in bands:
        ctx.guard(
            "band.underdetermined",
            band.longest_s <= longest_piece,
            f"{recording.label}: the band {band.name} reaches {band.longest_s:g} s, "
            f"longer than any segment ({longest_piece:.0f} s): it gives no value",
        )
        filtered[band.key] = band_series(t, values, rate, pieces, band)
    window, step = float(params["window_s"]), float(params["step_s"])
    expected = window * rate
    rows = []
    for start in grid(float(t[0]), float(t[-1]) + 1 / rate, window, step):
        a = int(np.searchsorted(t, start))
        b = int(np.searchsorted(t, start + window))
        keep = usable[a:b]
        if b - a < 8 or keep.sum() < params["min_coverage"] * expected:
            continue
        if segment[a] != segment[b - 1]:
            continue
        x, tx = values[a:b][keep], t[a:b][keep]
        row: dict[str, Any] = {
            "channel": recording.label,
            "t": start + window / 2,
            "t_start": start,
            "t_end": start + window,
            "segment": int(segment[a]),
            "coverage": float(min(keep.sum() / expected, 1.0)),
            "days_since_start": (start - origin) / 86400,
        }
        row.update(window_features(tx, x, rate, params["subwindows"]))
        spreads = {}
        for band in bands:
            tb, vb = filtered[band.key]
            inside = (tb >= start) & (tb < start + window)
            spreads[band.key] = mad(vb[inside]) if inside.any() else np.nan
            row[f"band_{band.key}_mad_uv"] = spreads[band.key]
        row.update(band_features(spreads, [b.key for b in bands]))
        rows.append(row)
    return pd.DataFrame(rows)


def environment_means(
    frame: pd.DataFrame, environment: Table, names: list[str], ctx: Context
) -> pd.DataFrame:
    """The mean of each environmental variable in each window."""
    readings = environment.data.to_pandas()
    if "t" not in readings:
        raise Problem(
            "The table linked as the environment is not one.",
            why="An environment is a table of readings with their time in a "
            "column 't'.",
            fix="Link the output of Load environment (or Derived environment).",
        )
    readings = readings.sort_values("t")
    times = readings["t"].to_numpy(float)
    present = [n for n in names if n in readings]
    if len(present) < len(names):
        ctx.log(
            "not in the environment: "
            + ", ".join(n for n in names if n not in readings)
        )
    for name in present:
        values = readings[name].to_numpy(float)
        means = []
        for a, b in zip(frame["t_start"], frame["t_end"], strict=True):
            lo, hi = np.searchsorted(times, a), np.searchsorted(times, b)
            chunk = values[lo:hi]
            chunk = chunk[np.isfinite(chunk)]
            means.append(float(chunk.mean()) if len(chunk) else np.nan)
        frame[f"env_{name}"] = means
    return frame


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Describe every window of every recording."""
    recordings: list[Recording] = []
    if inputs.get("recordings") is not None:
        recordings.extend(inputs["recordings"].recordings)
    if inputs.get("recording") is not None:
        recordings.append(inputs["recording"])
    if not recordings:
        raise Problem(
            "Nothing to analyse: no signal is linked.",
            why="This node works on the samples of a signal.",
            fix="Link a signal (from Load session or Select recordings) to "
            "Signal, or several to Signals.",
        )
    names = [r.label for r in recordings]
    if len(set(names)) < len(names):
        raise Problem(
            "Two of the signals linked have the same name.",
            why="The results are given channel by channel, by name: two with "
            "one name could not be told apart.",
            fix="Link each signal once, or give one another name with Select "
            "recordings.",
        )
    bands = bands_of(params["bands"])
    origin = min(float(r.arrays()[0][0]) for r in recordings)
    frames = []
    for k, recording in enumerate(recordings):
        ctx.progress(k / len(recordings), recording.label)
        ctx.check_cancelled()
        frames.append(describe(recording, params, ctx, origin))
    frame = (
        pd.concat([f for f in frames if len(f)], ignore_index=True)
        if any(len(f) for f in frames)
        else pd.DataFrame(columns=["channel", "t", "t_start", "t_end", "segment"])
    )
    if inputs.get("environment") is not None and len(frame):
        variables = [v.strip() for v in params["variables"].split(",") if v.strip()]
        frame = environment_means(frame, inputs["environment"], variables, ctx)
    features = [
        c
        for c in frame.columns
        if c not in ("channel", "t", "t_start", "t_end", "segment", "coverage")
        and not c.startswith("env_")
        and c != "days_since_start"
    ]
    label = (
        recordings[0].label if len(recordings) == 1 else f"{len(recordings)} channels"
    )
    ctx.log(f"{len(frame)} windows of {len(features)} features")
    ctx.headline(
        f"{plain.counted(len(features), 'feature')} measured in "
        f"{plain.counted(len(frame), 'window')} of {plain.duration(params['window_s'])}"
    )
    units = {"t": "s", "t_start": "s", "t_end": "s", "days_since_start": "day"}
    units.update({c: "µV" for c in features if c.endswith("_uv")})
    units["trend_uv_per_h"] = "µV/h"
    table = Table.of(
        frame,
        units,
        label=label,
        kind="state features",
        features=features,
        bands=[
            {
                "name": b.name,
                "key": b.key,
                "shortest_s": b.shortest_s,
                "longest_s": b.longest_s,
            }
            for b in bands
        ],
        window_s=params["window_s"],
        step_s=params["step_s"],
    )
    section = report_section(
        ctx,
        NODE,
        params,
        say("State features: {label}", label=label),
        subject=label,
        paragraphs=[
            say(
                "{windows} windows of {window:g} s every {step:g} s, each described by "
                "{features} features: level, energy in {bands} bands and their shares, "
                "stationarity, spectral slope, skewness and kurtosis.",
                windows=len(frame),
                window=params["window_s"],
                step=params["step_s"],
                features=len(features),
                bands=len(bands),
            )
        ],
        data={"windows": len(frame), "features": features},
    )
    return {"features": table, "section": section}


def synthetic(seed: int, days: float = 4.0, rate: float = 0.2) -> Recording:
    """A recording every 5 s that alternates between two states for hours.

    In one state the energy lies in waves of minutes, in the other in waves of
    hours; a gap of an hour on the second day, when there is one.
    """
    rng = np.random.default_rng(seed)
    step = 1 / rate
    t = 1_764_547_200.0 + step * np.arange(int(days * 86400 * rate))
    hours = (t - t[0]) / 3600
    state = (np.floor(hours / 6) % 2).astype(int)
    minutes = np.convolve(rng.normal(0, 1, len(t)), np.ones(24) / 5, "same")
    slow = np.convolve(rng.normal(0, 1, len(t)), np.ones(720) / 30, "same")
    values = np.where(state == 0, 6 * minutes + slow, minutes + 6 * slow)
    values = values + rng.normal(0, 0.5, len(t))
    if hours[-1] < 31:  # too short for the gap: one piece
        return recording_from_arrays(
            t, values, [Segment(float(t[0]), float(t[-1]), len(t))], label="example"
        )
    keep = (hours < 30) | (hours >= 31)
    first = int(np.sum(hours < 30))
    return recording_from_arrays(
        t[keep],
        values[keep],
        [
            Segment(float(t[0]), float(t[first - 1]), first),
            Segment(
                float(t[keep][first]),
                float(t[-1]),
                int(keep.sum()) - first,
                "undeclared gap",
            ),
        ],
        label="example",
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Four days that alternate every six hours between two states."""
    return {"recording": synthetic(0)}, {"bands": "hours: 1800-14400; minutes: 30-600"}
