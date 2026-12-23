# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Integrity of a recording: how much of it exists, and what its disturbances are.

Three questions, as the October integrity script asked them:

1. **What exists.** Gaps longer than five usual steps, the longest
   unbroken stretch, the share of expected samples present.
2. **What the jumps are.** Jumps between consecutive samples beyond six
   robust sigmas; a jump on a gap's edge is the seam between two pieces and
   is counted apart; the two crossings of a one-sample disturbance are one
   event. Each event's duration (until the signal is back within half the
   jump) tells a disturbance (one sample) from a contact step (it stays).
3. **Whether they sit at the gaps.** Disturbances caused by the computer's
   standby cluster at the gaps' edges; a permutation test over the instants
   really recorded says whether they do.

This detector looks at consecutive differences: it is blind to slow
biological spikes by construction (its power check shows it). It can
recognise disturbances; it cannot say a specimen is silent.
"""

from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, Events, PowerResult, Recording, Table, Verdict
from trifola_sdk import wording as plain
from trifola_sdk.methods import NOT_A_DISTURBANCE_S, integrity
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section
from trifola_sdk.series import recording_from_arrays

NODE = {
    "id": "trifola.quality.integrity",
    "name": "Recording integrity",
    "category": "Quality",
    "summary": {
        "does": "Measures how much of a recording exists, and its disturbances.",
        "when": "As a first look at a new recording.",
        "gives": (
            "A summary, the gaps, the disturbances, and whether they "
            "gather near the gaps."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "hampel1974",
            "role": "method",
            "note": "the robust spread of the differences that sets the jump threshold",
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": (
                "the p value of drawing instants at random, counting the observed draw"
            ),
        },
    ],
    "inputs": {"recording": {"type": "Recording", "label": "Recording"}},
    "outputs": {
        "summary": {
            "type": "Table",
            "label": "Summary",
            "description": (
                "The recording in one row: how much exists, the gaps, the disturbances."
            ),
        },
        "gaps": {
            "type": "Table",
            "label": "Gaps",
            "description": "One row per gap: when it starts and how long it lasts.",
        },
        "events": {
            "type": "Events",
            "label": "Disturbances",
            "description": "Every disturbance: when, how large, how long.",
        },
        "near_gaps": {
            "type": "Verdict",
            "label": "Disturbances at the gaps",
            "description": "Whether the disturbances gather near the gaps.",
            "answers": {
                "near": "The disturbances gather near the gaps.",
                "not near": "The disturbances do not gather near the gaps.",
                "inconclusive": (
                    "Undecided: no effect was found, "
                    "but the test was not shown able to"
                    " find one of the size that "
                    "matters."
                ),
                "not tested": (
                    "Not tested: there was too little "
                    "to test (too few events, cycles or"
                    " windows)."
                ),
            },
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "check_power": {
            "type": "bool",
            "default": True,
            "label": "Run the power check with the test",
            "description": (
                "Also check that the test could have found an effect, so "
                "that a 'no' is a real no and not a test too weak to see."
            ),
        },
    },
    "requires": ["pandas"],
    "guardrails": ["power.checked"],
    "power_check": "power",
    "example": "example",
}


def analyse(
    time: np.ndarray, values: np.ndarray, step: float | None = None
) -> dict[str, Any]:
    """The integrity of a series whose time starts at zero."""
    return integrity(time, values, step)


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Gaps, disturbances, nearness."""
    recording: Recording = inputs["recording"]
    t, values = recording.arrays()
    time = t - t[0]
    ctx.progress(0.1, "gaps and jumps")
    found = analyse(time, values)
    step = found["step_s"]
    gaps = found["gaps"]
    lengths = found["gap_lengths_s"]
    cuts = np.concatenate([[0], gaps + 1, [len(time)]])
    stretches = np.diff(cuts)
    longest = int(np.argmax(stretches))
    expected = round((time[-1] - time[0]) / step) + 1
    events = found["events"]
    durations = found["durations_s"]
    nearness = found["nearness"]
    summary = {
        "samples": len(values),
        "hours": float(time[-1] / 3600),
        "expected_samples": expected,
        "present_share": len(values) / max(expected, 1),
        "step_s": step,
        "gaps": len(gaps),
        "lost_hours": float(lengths.sum() / 3600) if len(gaps) else 0.0,
        "longest_stretch_h": float(stretches[longest] * step / 3600),
        "sigma_uv": found["sigma"],
        "threshold_uv": found["threshold"],
        "jumps_on_seams": found["seams"],
        "crossings": found["crossings"],
        "events": len(events),
        "median_duration_s": float(np.median(durations)) if len(events) else None,
        "short_share": float(np.mean(durations < NOT_A_DISTURBANCE_S))
        if len(events)
        else None,
        "median_amplitude_uv": float(np.median(found["amplitudes_uv"]))
        if len(events)
        else None,
        "p_near_gaps": nearness["p"] if nearness else None,
    }
    units = {
        "hours": "h",
        "step_s": "s",
        "lost_hours": "h",
        "longest_stretch_h": "h",
        "sigma_uv": "uV",
        "threshold_uv": "uV",
        "median_duration_s": "s",
        "median_amplitude_uv": "uV",
    }
    gap_table = pd.DataFrame(
        {"start_s": time[gaps] if len(gaps) else [], "duration_s": lengths}
    )
    event_table = Events.of(
        pd.DataFrame(
            {
                "t_start": t[events] if len(events) else np.array([]),
                "t_end": (t[events] + durations) if len(events) else np.array([]),
                "amplitude_uv": found["amplitudes_uv"],
                "duration_s": durations,
            }
        ),
        label=recording.label,
        threshold_uv=found["threshold"],
        method="consecutive differences beyond 6 robust sigmas",
        hours=summary["hours"],
    )
    ctx.progress(0.7, "nearness to gaps")
    verdict = verdict_of(nearness, params["check_power"], ctx)
    ctx.log(
        f"{recording.label}: {summary['samples']} samples, {summary['hours']:.2f} h, "
        f"{summary['gaps']} gap(s), {summary['events']} event(s) beyond "
        f"{summary['threshold_uv']:.2f} uV"
    )
    ctx.headline(
        f"{plain.percent(summary['present_share'])} of the samples present"
        + (
            f", {plain.counted(summary['gaps'], 'gap')} "
            f"({plain.duration(lengths.sum())} lost)"
            if summary["gaps"]
            else ", no gaps"
        )
        + f"; {plain.counted(summary['events'], 'disturbance')}"
        + (
            ", gathered near the gaps"
            if verdict.outcome == "near"
            else ", not gathered near the gaps"
            if verdict.outcome == "not near"
            else "; whether they gather near the gaps is undecided"
            if verdict.outcome == "inconclusive"
            else ""
        )
    )
    name = recording.label
    numbers = [
        number(
            say("{label}: useful duration", label=name),
            say("{hours} h", hours=round(summary["hours"], 2)),
            key=True,
        ),
        number(
            say("{label}: gaps in the recording", label=name),
            say("{count}", count=summary["gaps"]),
            key=True,
        ),
        number(
            say("{label}: samples present", label=name),
            say("{share:.1%}", share=summary["present_share"]),
        ),
        number(
            say("{label}: hours lost in gaps", label=name),
            say("{hours:.2f} h", hours=summary["lost_hours"]),
        ),
    ]
    if summary["median_duration_s"] is not None:
        numbers.append(
            number(
                say("{label}: median duration of the disturbances", label=name),
                say(
                    "{duration:.2f} s over {count} events, threshold "
                    "{threshold:.2f} µV",
                    duration=summary["median_duration_s"],
                    count=summary["events"],
                    threshold=summary["threshold_uv"],
                ),
                key=True,
            )
        )
    caveats = (
        [say(c) for c in verdict.caveats]
        if verdict.p is None
        else [
            say("expected by chance {expected:.1f} s", expected=nearness["expected_s"])
        ]
    )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Recording integrity: {label}", label=name),
        subject=name,
        paragraphs=[
            say(
                "{samples} samples over {hours:.2f} h, a sample every {step:.2f} s; "
                "{gaps} gap(s), {events} disturbance(s) beyond {threshold:.2f} µV.",
                samples=summary["samples"],
                hours=summary["hours"],
                step=step,
                gaps=summary["gaps"],
                events=summary["events"],
                threshold=summary["threshold_uv"],
            )
        ],
        numbers=numbers,
        verdict=verdict,
        caveats=caveats,
        data={"summary": summary},
    )
    return {
        "summary": Table.of(pd.DataFrame([summary]), units, label=name),
        "gaps": Table.of(gap_table, {"start_s": "s", "duration_s": "s"}, label=name),
        "events": event_table,
        "near_gaps": verdict,
        "section": section,
    }


def verdict_of(
    nearness: dict[str, float] | None, check_power: bool, ctx: Context
) -> Verdict:
    """The verdict on nearness, inconclusive when a negative lacks its power check."""
    if nearness is None:
        return Verdict(
            "disturbances near gaps",
            "not applicable",
            caveats=("no gaps, or fewer than three events",),
        )
    near = nearness["p"] < 0.05
    powered = False
    if check_power and not near:
        result = power(ctx)
        powered = result.found >= result.minimum
    outcome = "near" if near else "not near"
    if not near and not ctx.guard(
        "power.checked",
        powered,
        "the nearness test was not shown able to find a cluster",
    ):
        outcome = "inconclusive"
    return Verdict(
        "disturbances near gaps",
        outcome,
        statistic=nearness["observed_s"],
        p=nearness["p"],
        caveats=(f"expected by chance {nearness['expected_s']:.1f} s",),
        power_checked=powered or near,
    )


def synthetic(case: str, seed: int = 11) -> tuple[np.ndarray, np.ndarray, float]:
    """A recording of known nature: 0.4 uV noise, 20 uV drift, six 10-minute gaps."""
    fs, step = 5.0, 0.2
    n = int(2.5 * 3600 * fs)
    rng = np.random.default_rng(seed)
    t = np.arange(n) / fs
    s = 100.0 + 20.0 * t / t[-1] + rng.normal(0, 0.4, n)
    gap = int(600 * fs)
    edges = [int(x) for x in np.linspace(0.08, 0.88, 6) * n]
    keep = np.ones(n, dtype=bool)
    for b in edges:
        keep[b : b + gap] = False
    if case == "at edges":
        for b in edges:
            for off in (-8, -5):
                s[b + off] += 20.0
    elif case == "scattered":
        for i in rng.choice(np.flatnonzero(keep)[5:-5], 12, replace=False):
            s[i] += 20.0
    time = t[keep]
    return time - time[0], s[keep], step


def power(ctx: Context) -> PowerResult:
    """Twelve disturbances at the gaps must be found near them; scattered ones not."""
    at_edges = analyse(*synthetic("at edges"))
    scattered = analyse(*synthetic("scattered"))
    found = 0
    near = at_edges["nearness"]
    if near is not None and near["p"] < 0.05:
        found += 1
    apart = scattered["nearness"]
    if apart is not None and apart["p"] >= 0.05:
        found += 1
    return ctx.power_result(
        2, found, detail="clustered disturbances found near gaps, scattered ones not"
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """The synthetic with disturbances scattered in time."""
    time, values, _step = synthetic("scattered")
    return {"recording": recording_from_arrays(time, values, label="synthetic")}, {
        "check_power": False
    }
