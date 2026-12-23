# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""How active a signal is, window after window: a series to set beside anything.

Many questions are not about single events but about how much is going on,
and when: is the specimen more active when it is warm, at night, after
watering? This node turns one recording, or several channels, into an
*activity index*: one value per window, on a regular grid of times, with
the share of the window actually observed.

Choose what "active" means (*Measure*):

* **dispersion (MAD)**: the robust spread of the signal in the window
  (1.4826 times the median absolute deviation), insensitive to a few large
  spikes. With *Remove a line first* the slope inside the window is taken
  away, so a slow drift does not count as activity. Link a signal already
  cleaned of its baseline (*Remove baseline*), or filtered to a band
  (*Band events*, output *Band-filtered*), to measure activity at one time
  scale.
* **RMS about the mean**: the root mean square after removing the mean (or
  the line): like the dispersion, but every spike counts in full.
* **level (median)**: the median of the window: the slow potential itself,
  to compare with the environment (a potential that follows temperature,
  for instance).
* **events per hour**: the events of the channel (link *Events*) in each
  window, divided by the hours actually observed in it.

The windows are laid on a grid of the clock (multiples of *Step* since
1970 on the wall clock), so different channels, sessions and the
environment fall on the same instants and can be compared row by row. A
window is left empty, never estimated, when less than *Least share
observed* of its samples are there, or when it straddles a gap between
segments; samples the review sheet sets aside (the settling hours,
excluded windows) count as missing.

The output is a table with one row per window and channel: ``t`` (the
middle of the window), ``t_start``, ``t_end``, ``activity``, ``coverage``,
``segment`` (the recording's segment, -1 for an empty window) and
``channel``. *Environmental coupling*, *Joint regression*, *Response
around events* and *Remove environment* read it, and so will the rhythm
nodes.

Review of the station's ``environmental_coupling_week.py``: its activity was
the dispersion of the band signal in windows, kept only when 90% observed;
the same rule is here, for any signal and any measure, on a grid shared
between channels.
"""

from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, Events, Problem, Recording, Table
from trifola_sdk import wording as plain
from trifola_sdk.report import say
from trifola_sdk.report import section as report_section
from trifola_sdk.series import Segment, recording_from_arrays

NODE = {
    "id": "trifola.activity.activity_index",
    "name": "Activity index",
    "category": "Activity",
    "summary": {
        "does": "Turns a signal into one number per window: how active it is there.",
        "when": (
            "When you want activity over time, to compare with the "
            "environment, find rhythms or states."
        ),
        "gives": "A table of windows with their activity, for every channel.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "hampel1974",
            "role": "method",
            "note": "the dispersion: 1.4826 times the median absolute deviation",
        },
    ],
    "inputs": {
        "recording": {
            "type": "Recording",
            "label": "Signal",
            "optional": True,
            "description": (
                "One channel whose activity to measure; link this, Signals or Events."
            ),
        },
        "recordings": {
            "type": "RecordingSet",
            "label": "Signals",
            "optional": True,
            "description": (
                "Several channels whose activity to measure, each on its own."
            ),
        },
        "events": {
            "type": "Events",
            "label": "Events",
            "optional": True,
            "description": (
                "Events whose number in each window becomes the activity "
                "(Measure: events)."
            ),
        },
    },
    "outputs": {
        "activity": {
            "type": "Table",
            "label": "Activity",
            "description": (
                "The activity window by window: when each window starts "
                "and ends, its value and how much of it had samples, for "
                "every channel."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "measure": {
            "type": "choice",
            "default": "dispersion (MAD)",
            "choices": [
                "dispersion (MAD)",
                "RMS about the mean",
                "level (median)",
                "events per hour",
            ],
            "label": "Measure",
            "description": (
                "What 'active' means: the spread of the signal (robust), "
                "its RMS, its level, or the number of events per hour."
            ),
        },
        "window_s": {
            "type": "float",
            "default": 600.0,
            "min": 1.0,
            "unit": "s",
            "label": "Window",
            "description": (
                "How long each window is. Longer: smoother, fewer windows."
            ),
        },
        "step_s": {
            "type": "float",
            "default": 600.0,
            "min": 1.0,
            "unit": "s",
            "label": "Step",
            "description": (
                "How far one window starts after the previous; equal to "
                "the window: windows side by side, shorter: overlapping."
            ),
        },
        "detrend": {
            "type": "bool",
            "default": True,
            "label": "Remove a line first",
            "description": (
                "Take a straight line out of each window first, so a slow"
                " slope does not count as activity."
            ),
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
    },
    "guardrails": ["segments.declared"],
    "example": "example",
}

ROBUST = 1.4826
"""MAD to standard deviation, for a normal distribution."""

COLUMNS = ("t", "t_start", "t_end", "activity", "coverage", "segment", "channel")
"""The columns of an activity table."""


def grid(first: float, last: float, window_s: float, step_s: float) -> np.ndarray:
    """Window starts: multiples of ``step_s`` whose window ends by ``last``."""
    begin = np.floor(first / step_s) * step_s
    starts = begin + step_s * np.arange(int(np.floor((last - begin) / step_s)) + 1)
    return np.asarray(starts[starts + window_s <= last + 1e-9 * max(1.0, abs(last))])


def measure_window(t: np.ndarray, x: np.ndarray, measure: str, detrend: bool) -> float:
    """One window's activity (dispersion, RMS or level)."""
    if measure == "level (median)":
        return float(np.median(x))
    if detrend and len(x) >= 3 and np.ptp(t) > 0:
        slope, intercept = np.polyfit(t - t[0], x, 1)
        rest = x - (intercept + slope * (t - t[0]))
    else:
        rest = x - np.mean(x)
    if measure == "RMS about the mean":
        return float(np.sqrt(np.mean(rest**2)))
    return float(ROBUST * np.median(np.abs(rest - np.median(rest))))


def index_of(
    recording: Recording,
    params: dict[str, Any],
    event_times: np.ndarray | None = None,
) -> pd.DataFrame:
    """The activity of one recording on the clock's grid."""
    t, values = recording.arrays()
    segment = recording.column("segment")
    usable = recording.usable_mask() & np.isfinite(values)
    window, step_s = float(params["window_s"]), float(params["step_s"])
    measure = params["measure"]
    if len(t) < 2:
        return pd.DataFrame(columns=list(COLUMNS))
    spacing = float(np.median(np.diff(t)))
    expected = max(window / spacing, 1.0)
    starts = grid(float(t[0]), float(t[-1]) + spacing, window, step_s)
    rows = []
    for start in starts:
        a = int(np.searchsorted(t, start, side="left"))
        b = int(np.searchsorted(t, start + window, side="left"))
        keep = usable[a:b]
        observed = int(keep.sum())
        coverage = min(observed / expected, 1.0)
        value = np.nan
        own = -1
        if (
            b > a
            and coverage >= params["min_coverage"]
            and observed >= 3
            and segment[a] == segment[b - 1]
        ):
            own = int(segment[a])
            if measure == "events per hour" and event_times is not None:
                inside = (event_times >= start) & (event_times < start + window)
                hours = observed * spacing / 3600
                value = float(np.sum(inside) / hours)
            else:
                value = measure_window(
                    t[a:b][keep], values[a:b][keep], measure, params["detrend"]
                )
        rows.append(
            (
                start + window / 2,
                start,
                start + window,
                value,
                coverage,
                own,
                recording.label,
            )
        )
    return pd.DataFrame(rows, columns=list(COLUMNS))


def event_times_of(events: Events, channel: str, several: bool) -> np.ndarray:
    """The times of the events of one channel (their peak, else their start)."""
    names = events.data.column_names
    column = "t_peak" if "t_peak" in names else "t_start"
    times = events.column(column).astype(float)
    if "channel" in names:
        mine = np.array([str(c) == channel for c in events.column("channel")])
        if several or mine.any():
            return np.asarray(times[mine])
    elif several:
        raise Problem(
            "The events do not say which channel they belong to.",
            why="With several channels the node must tell whose events are "
            "whose; these events have no column 'channel'.",
            fix="Link a single signal together with its events.",
        )
    return np.asarray(times)


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """The activity of every channel linked."""
    channels: list[Recording] = []
    if inputs.get("recordings") is not None:
        channels.extend(inputs["recordings"].recordings)
    if inputs.get("recording") is not None:
        channels.append(inputs["recording"])
    if not channels:
        raise Problem(
            "Nothing to analyse: no signal is linked.",
            why="This node works on the samples of a signal.",
            fix="Link a signal (from Load session or Select recordings) to "
            "Signal, or several to Signals.",
        )
    names = [c.label for c in channels]
    if len(set(names)) < len(names):
        raise Problem(
            "Two of the signals linked have the same name.",
            why="The results are given channel by channel, by name: two with "
            "one name could not be told apart.",
            fix="Link each signal once, or give one another name with Select "
            "recordings.",
        )
    events: Events | None = inputs.get("events")
    counting = params["measure"] == "events per hour"
    if counting and events is None:
        raise Problem(
            "Events are linked, but not the signal they were found in.",
            why="To count events per hour the node must know which hours were "
            "observed: the signal says so, gaps included.",
            fix="Link the signal the events were found in as well.",
        )
    if events is not None and not counting:
        ctx.log("events linked but not used: the measure is not 'events per hour'")
    if params["step_s"] > params["window_s"]:
        ctx.log(
            "the step is longer than the window: part of the signal is not looked at"
        )
    frames = []
    for k, recording in enumerate(channels):
        ctx.progress(k / len(channels), recording.label)
        times = (
            event_times_of(events, recording.label, len(channels) > 1)
            if counting and events is not None
            else None
        )
        frames.append(index_of(recording, params, times))
    frame = pd.concat(frames, ignore_index=True)
    frame["segment"] = frame["segment"].astype(np.int64)
    filled = frame.groupby("channel", sort=False)["activity"].apply(
        lambda v: float(np.mean(np.isfinite(v))) if len(v) else 0.0
    )
    unit = "events/h" if counting else "µV"
    label = channels[0].label if len(channels) == 1 else f"{len(channels)} channels"
    ctx.log(
        f"{len(frame)} windows; filled: "
        + ", ".join(f"{name} {share:.0%}" for name, share in filled.items())
    )
    least = float(filled.min()) if len(filled) else 0.0
    ctx.headline(
        f"Activity as {params['measure']} in windows of "
        f"{plain.duration(params['window_s'])}, on "
        f"{plain.counted(len(channels), 'channel')}"
        + (
            ""
            if least >= 0.95
            else f"; only {plain.percent(least)} of the windows filled"
        )
    )
    table = Table.of(
        frame,
        {"t": "s", "t_start": "s", "t_end": "s", "activity": unit},
        label=label,
        kind="activity",
        measure=params["measure"],
        window_s=params["window_s"],
        step_s=params["step_s"],
        unit=unit,
        clock=channels[0].meta.get("clock", "unix"),
    )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Activity index: {label}", label=label),
        subject=label,
        paragraphs=[
            say(
                "Activity measured as {measure} in windows of {window:g} s every "
                "{step:g} s; a window less than {coverage:.0%} observed, or across a "
                "gap, is left empty. Windows filled: {filled:.0%}.",
                measure=params["measure"],
                window=params["window_s"],
                step=params["step_s"],
                coverage=params["min_coverage"],
                filled=float(filled.mean()) if len(filled) else 0.0,
            )
        ],
        data={"filled": {str(k): float(v) for k, v in filled.items()}},
    )
    return {"activity": table, "section": section}


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """A day at one sample a second, livelier by day, with an hour missing."""
    rng = np.random.default_rng(0)
    start = 1_764_547_200.0
    t = start + np.arange(86400.0)
    keep = (t < start + 40000) | (t >= start + 43600)
    lively = 2 + 1.5 * np.sin(2 * np.pi * (t - start) / 86400)
    values = rng.normal(0, 1, len(t)) * lively + 0.0005 * (t - start)
    first, second = int(np.sum(t < start + 40000)), int(np.sum(t >= start + 43600))
    recording = recording_from_arrays(
        t[keep],
        values[keep],
        [
            Segment(float(t[0]), start + 39999, first),
            Segment(start + 43600, float(t[-1]), second, "undeclared gap"),
        ],
        label="example",
    )
    return {"recording": recording}, {}
