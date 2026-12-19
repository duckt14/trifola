# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Level changes: where the level moves, and whether it comes back.

Finds the instants where the medians of two adjacent windows differ by more
than six robust sigmas (the slow drift removed first), keeps the point of
greatest change of each group, and measures each event against the trend
*before* it, prolonged after it: a drying specimen drifts by hundreds of
microvolts an hour, and against a fixed level every event would seem not to
return only because the signal slides by itself.

For each event: the jump right after it (median of the first 20 s), the
local noise before it, their ratio, the trend, the share of the jump lost
after ten minutes (*return*), and how long it stays beyond twice the noise.

**What it decides.** An event can be classified only if its jump is at least
four local noises. With five classifiable events or more, the share that
returns (loses at least half the jump) says what they are:

- under 20% return: *steps* — permanent shifts, the behaviour of a moving
  contact;
- over 60%: *pulses* — they go and come back (their duration and amplitude
  are given; whether they are biological is not for this node to say);
- in between: *mixed*.

With fewer, nothing is concluded, and the summary says why: too few events,
too few measurable, or no stable baseline to measure against.

The window comes from a linked *Scale scan* suggestion, or from the
parameter. **Short windows measure best.** An event is placed where the
change between the two windows peaks, which is about one window before the
jump itself; the jump is then read on the 20 s after that point. With a
window longer than that stretch the reading starts before the jump, the jump
looks smaller than the noise and the event cannot be classified. This is
the October method, kept as it was; its power check is made at 5 s, the
window the October scan suggested.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Events, PowerResult, Recording, Table, Verdict
from mycelia_sdk import wording as plain
from mycelia_sdk.events import find_changes, measure_change
from mycelia_sdk.methods import median_step
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section
from mycelia_sdk.series import recording_from_arrays

NODE = {
    "id": "mycelia.events.level_changes",
    "name": "Level changes",
    "category": "Events",
    "summary": {
        "does": "Finds where the level moves and whether it comes back.",
        "when": "When you want to tell pulses (they return) from steps (they stay).",
        "gives": (
            "Every change of level, a summary, and whether they are "
            "pulses, steps or a mix."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "hampel1974",
            "role": "method",
            "note": "the robust sigma of the changes that sets the threshold",
        },
    ],
    "inputs": {
        "recording": {"type": "Recording", "label": "Recording"},
        "suggestion": {
            "type": "Table",
            "optional": True,
            "label": "Suggested window (Scale scan)",
            "description": (
                "The window Scale scan suggests; optional, else the node's own setting."
            ),
        },
    },
    "outputs": {
        "events": {
            "type": "Events",
            "label": "Events, measured",
            "description": (
                "Each change of level, measured: size, direction, "
                "duration, how far it rose above the local noise, and "
                "whether it came back."
            ),
        },
        "summary": {
            "type": "Table",
            "label": "Summary",
            "description": (
                "The whole recording in one row: how many changes, how "
                "many returned, and why."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Steps or pulses",
            "description": (
                "Whether the changes are pulses (they come back) or steps"
                " (they stay), or a mix."
            ),
            "answers": {
                "pulses": "Most changes return to the baseline: they are pulses.",
                "steps": "Most changes stay at the new level: they are steps.",
                "mixed": "Some changes return, some stay: a mix.",
                "inconclusive": "Too few changes to say which kind they are.",
            },
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "window_s": {
            "type": "float",
            "default": 30.0,
            "min": 1.0,
            "unit": "s",
            "label": "Window (if no suggestion is linked)",
            "description": (
                "How long the detector looks on each side; Scale scan can suggest it."
            ),
        },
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
    },
    "requires": ["pandas"],
    "power_check": "power",
    "example": "example",
}

TOO_FEW = "too few events to conclude"
NOT_MEASURABLE = "too few measurable events"
NO_BASELINE = "no stable baseline to measure against"


def window_of(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> float:
    """The window: the linked suggestion's, else the parameter."""
    suggestion: Table | None = inputs.get("suggestion")
    if suggestion is not None and suggestion.data.num_rows:
        value = suggestion.data.column("window_s")[0].as_py()
        if value is not None:
            ctx.log(f"window {value:g} s, from the scale scan")
            return float(value)
        ctx.log("the scale scan suggested no window: the parameter is used")
    return float(params["window_s"])


def assess(
    time: np.ndarray, values: np.ndarray, window: float, sigmas: float
) -> tuple[dict[str, Any], list[int], list[dict[str, Any] | None]]:
    """The summary, the events found and each one's measures (None if unmeasurable)."""
    step = median_step(time)
    indices, threshold = find_changes(time, values, sigmas, window_s=window)
    summary: dict[str, Any] = {
        "hours": float(time[-1] / 3600),
        "window_s": window,
        "threshold_uv": threshold if np.isfinite(threshold) else None,
        "events": len(indices),
        "measurable": None,
        "classifiable": None,
        "return_share": None,
        "median_duration_s": None,
        "median_amplitude_uv": None,
        "concluded": False,
        "reason": "",
    }
    if len(indices) < 5:
        summary["reason"] = TOO_FEW
        return summary, indices, [None] * len(indices)
    measures = [measure_change(time, values, i, step) for i in indices]
    measured = [m for m in measures if m]
    summary["measurable"] = len(measured)
    if len(measured) < 5:
        summary["reason"] = NOT_MEASURABLE
        return summary, indices, measures
    good = [m for m in measured if m["classifiable"]]
    summary["classifiable"] = len(good)
    if len(good) < 5:
        summary["reason"] = NO_BASELINE
        return summary, indices, measures
    back = [m for m in good if m["returns"]]
    summary["return_share"] = len(back) / len(good)
    if back:
        summary["median_duration_s"] = float(np.median([m["duration_s"] for m in back]))
        summary["median_amplitude_uv"] = float(
            np.median([m["amplitude_uv"] for m in back])
        )
    summary["concluded"] = True
    return summary, indices, measures


def verdict_of(summary: dict[str, Any]) -> Verdict:
    """Steps, pulses or mixed; inconclusive with the reason."""
    if not summary["concluded"]:
        return Verdict(
            "return to baseline", "inconclusive", caveats=(summary["reason"],)
        )
    share = summary["return_share"]
    if share < 0.2:
        outcome = "steps"
    elif share > 0.6 and summary["median_duration_s"] is not None:
        outcome = "pulses"
    else:
        outcome = "mixed"
    caveats = [f"{100 * share:.0f}% of {summary['classifiable']} events return"]
    if outcome == "pulses":
        caveats.append(
            f"median duration {summary['median_duration_s']:.1f} s, median "
            f"amplitude {summary['median_amplitude_uv']:.1f} uV; returning is "
            "not evidence of a biological origin"
        )
    return Verdict(
        "return to baseline", outcome, statistic=share, caveats=tuple(caveats)
    )


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Events, their measures, the summary and the verdict."""
    recording: Recording = inputs["recording"]
    t, values = recording.arrays()
    time = t - t[0]
    window = window_of(inputs, params, ctx)
    summary, indices, measures = assess(time, values, window, float(params["sigmas"]))

    def column(key: str) -> list[Any]:
        return [None if m is None else m[key] for m in measures]

    signed = column("signed_uv")
    table = Events.of(
        pd.DataFrame(
            {
                "t_start": t[indices] if indices else np.array([]),
                "t_end": t[indices] if indices else np.array([]),
                "t_peak": t[indices] if indices else np.array([]),
                "amplitude_uv": pd.array(signed, dtype="Float64"),
                "polarity": pd.array(
                    [None if s is None else (1 if s > 0 else -1) for s in signed],
                    dtype="Int8",
                ),
                "duration_s": pd.array(column("duration_s"), dtype="Float64"),
                "local_noise_uv": pd.array(column("local_noise_uv"), dtype="Float64"),
                "ratio_to_noise": pd.array(column("ratio_to_noise"), dtype="Float64"),
                "trend_uv_per_h": pd.array(column("trend_uv_per_h"), dtype="Float64"),
                "return_fraction": pd.array(column("return_fraction"), dtype="Float64"),
                "classifiable": pd.array(column("classifiable"), dtype="boolean"),
                "returns": pd.array(column("returns"), dtype="boolean"),
            }
        ),
        label=recording.label,
        role=recording.role,
        threshold_uv=summary["threshold_uv"],
        method=f"adjacent {window:g} s windows, drift removed",
        hours=summary["hours"],
        discarded_s=recording.meta.get("discarded_s", 0.0),
    )
    verdict = verdict_of(summary)
    ctx.log(
        f"{recording.label}: {summary['events']} event(s) at {window:g} s; "
        + (
            verdict.outcome
            if summary["concluded"]
            else f"not concluded: {summary['reason']}"
        )
    )
    changes = plain.counted(summary["events"], "change of level", "changes of level")
    ctx.headline(
        {
            "pulses": f"{changes}; most return to the baseline: pulses",
            "steps": f"{changes}; most stay at the new level: steps",
            "mixed": f"{changes}; some return to the baseline, some stay: mixed",
        }.get(
            verdict.outcome, f"{changes}; their kind is undecided: {summary['reason']}"
        )
    )
    units = {
        "hours": "h",
        "window_s": "s",
        "threshold_uv": "uV",
        "median_duration_s": "s",
        "median_amplitude_uv": "uV",
    }
    numbers = []
    if summary["threshold_uv"] is not None:
        numbers.append(
            number(
                say("event search: window and threshold"),
                say(
                    "{window} s, {threshold} µV",
                    window=window,
                    threshold=round(summary["threshold_uv"], 2),
                ),
                key=True,
            )
        )
    if summary["concluded"]:
        numbers.append(
            number(
                say("events that return to the baseline"),
                say("{share:.0f}%", share=100 * summary["return_share"]),
                key=True,
            )
        )
    else:
        numbers.append(
            number(
                say("event search: outcome"),
                say("not concluded — {reason}", reason=say(summary["reason"])),
                key=True,
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Level changes: {label}", label=recording.label),
        subject=recording.label,
        paragraphs=[
            say(
                "{events} events at {window:g} s windows; {measurable} measurable, "
                "{classifiable} with a jump of at least four local noises.",
                events=summary["events"],
                window=window,
                measurable=summary["measurable"] or 0,
                classifiable=summary["classifiable"] or 0,
            )
        ],
        numbers=numbers,
        verdict=verdict,
        data=summary,
    )
    return {
        "events": table,
        "summary": Table.of(pd.DataFrame([summary]), units, label=recording.label),
        "verdict": verdict,
        "section": section,
    }


def synthetic(kind: str, seed: int = 8) -> tuple[np.ndarray, np.ndarray]:
    """Four hours of noise with twelve 30 µV events that return, or stay."""
    fs = 5.0
    n = int(4 * 3600 * fs)
    rng = np.random.default_rng(seed)
    values = rng.normal(0, 0.5, n)
    for c in np.linspace(3000, n - 6000, 12).astype(int):
        d = np.arange(n) - c
        if kind == "pulses":
            values += np.where(d < 0, 0.0, 30.0 * np.exp(-d / (200.0 * fs)))
        else:
            values += np.where(d < 0, 0.0, 30.0)
    return np.arange(n) / fs, values


def power(ctx: Context) -> PowerResult:
    """Events that return must read as pulses, permanent shifts as steps."""
    found = 0
    for kind in ("pulses", "steps"):
        time, values = synthetic(kind)
        summary, _, _ = assess(time, values, 5.0, 6.0)
        found += int(verdict_of(summary).outcome == kind)
    return ctx.power_result(2, found, detail="returning events and steps told apart")


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Twelve 30 µV events that return within ten minutes, at 5 s windows."""
    time, values = synthetic("pulses")
    return {"recording": recording_from_arrays(time, values, label="synthetic")}, {
        "window_s": 5.0
    }
