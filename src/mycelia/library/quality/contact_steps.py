# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Contact steps: abrupt jumps of the electrode-tissue contact, one by one.

Electrodes in living tissue move with it, and the contact between metal
and tissue jumps: abrupt steps, from one sample to the next, much larger
than the noise around them. A step is here a jump larger than ``step_k``
robust sigmas of the differences around it (in its block of ``block_min``
minutes, inside its segment, never across a gap). Steps are rarely the
organism's impulses: on the monitoring station they had a median size of
about 2 mV, against the 0.03 mV reported for the spikes of *S. commune*.
They say how the contact behaves, and the contact moves because the
organism does.

The node finds them as events (``t_start`` = ``t_end``, the signed jump as
``amplitude_uv``) and measures:

* how many a day, and how that changes from day to day;
* whether they come at random or in bursts: the coefficient of variation of
  the intervals is about 1 for random arrivals, larger for bursts;
* how many are small (under ``small_uv``, 100 µV by default): if a fair
  share were tens of microvolts they would be of the size of the spikes
  looked for, and rejecting blocks for their steps would have thrown away
  the signal (the check the station's harvest asked for and never made).

With ``target_per_day`` set, it proposes the amplitude above which a
typical day holds that many steps, and says how many each day would hold
with it (the station's installation needed a rate that stays readable when
the contact gets worse, not only on average).
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Events, Recording
from mycelia_sdk import wording as plain
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section
from mycelia_sdk.series import recording_from_arrays

from ._differences import blocks_of, step_threshold, within_segments, zone_of

NODE = {
    "id": "mycelia.quality.contact_steps",
    "name": "Contact steps",
    "category": "Quality",
    "summary": {
        "does": "Finds abrupt jumps of the electrode contact, one by one.",
        "when": "To see how stable the contact was, and when it moved.",
        "gives": "Every step, with its time, size and direction.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "hampel1974",
            "role": "method",
            "note": "the robust spread of the differences a step is measured against",
        },
        {
            "key": "cox1966",
            "role": "method",
            "note": (
                "the coefficient of variation of the intervals: about 1 for random "
                "arrivals, more for bursts"
            ),
        },
        {
            "key": "adamatzky2022",
            "role": "background",
            "note": (
                "spikes of S. commune of about 0.03 mV, against which step sizes are "
                "compared"
            ),
        },
    ],
    "inputs": {"recording": {"type": "Recording", "label": "Recording"}},
    "outputs": {
        "steps": {
            "type": "Events",
            "label": "Steps",
            "description": (
                "Every abrupt jump of the contact: when, how large, which way."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "step_k": {
            "type": "float",
            "default": 8.0,
            "min": 1.0,
            "label": "Step: jump over this many robust sigmas",
            "description": (
                "A jump larger than this many robust standard deviations "
                "counts as a step."
            ),
        },
        "block_min": {
            "type": "float",
            "default": 30.0,
            "min": 1.0,
            "unit": "min",
            "label": "Noise measured over blocks of",
            "description": "The noise is measured over blocks of this length.",
        },
        "small_uv": {
            "type": "float",
            "default": 100.0,
            "min": 0.0,
            "unit": "µV",
            "label": "A step smaller than this is small",
            "description": "A step smaller than this is called small.",
        },
        "target_per_day": {
            "type": "float",
            "default": 0.0,
            "min": 0.0,
            "unit": "/day",
            "label": "Steps a day wanted (0: no proposal)",
            "description": (
                "Propose the threshold that gives about this many steps a"
                " day; 0: no proposal."
            ),
        },
        "zone": {
            "type": "str",
            "default": "",
            "label": "Time zone of the days (empty: the computer's)",
            "description": (
                "The time zone in which days and hours are counted; "
                "empty: the computer's own."
            ),
        },
    },
    "guardrails": ["segments.declared"],
    "example": "example",
}


def find_steps(recording: Recording, k: float, block_min: float) -> pd.DataFrame:
    """Every step: its time (the sample after the jump) and its signed size."""
    differences, at = within_segments(recording)
    if not len(differences):
        return pd.DataFrame(columns=["t", "jump_uv"])
    blocks = blocks_of(at, block_min * 60.0)
    found_t, found_jump = [], []
    for number_ in np.unique(blocks.which):
        inside = blocks.which == number_
        jumps = differences[inside]
        threshold = step_threshold(jumps, k)
        big = np.abs(jumps) > threshold
        found_t.append(at[inside][big])
        found_jump.append(jumps[big])
    return pd.DataFrame(
        {"t": np.concatenate(found_t), "jump_uv": np.concatenate(found_jump)}
    )


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Find the steps and say how they come."""
    recording: Recording = inputs["recording"]
    zone = zone_of(params["zone"])
    found = find_steps(recording, params["step_k"], params["block_min"])
    t = recording.column("t")
    hours = float(t[-1] - t[0]) / 3600.0 if len(t) > 1 else 0.0
    sizes = np.abs(found["jump_uv"].to_numpy())
    clock_unix = recording.meta.get("clock", "unix") == "unix"
    anchor = recording.meta.get("t0_unix")
    wall = (
        found["t"].to_numpy()
        if clock_unix or anchor is None
        else found["t"].to_numpy() - t[0] + float(anchor)
    )
    days = (
        pd.to_datetime(wall, unit="s", utc=True).tz_convert(zone).strftime("%Y-%m-%d")
        if len(wall)
        else pd.Index([])
    )
    per_day = (
        pd.Series(sizes).groupby(np.asarray(days)).size()
        if len(sizes)
        else pd.Series(dtype=int)
    )
    intervals = np.diff(np.sort(found["t"].to_numpy()))
    cv = (
        float(np.std(intervals) / np.mean(intervals))
        if len(intervals) > 2 and np.mean(intervals) > 0
        else float("nan")
    )
    small = float(np.mean(sizes < params["small_uv"])) if len(sizes) else 0.0
    median_size = float(np.median(sizes)) if len(sizes) else float("nan")
    proposal: dict[str, Any] = {}
    target = params["target_per_day"]
    if target > 0 and len(sizes):
        by_day = pd.Series(sizes).groupby(np.asarray(days))
        thresholds = [
            float(np.sort(day_sizes.to_numpy())[::-1][int(target) - 1])
            if len(day_sizes) >= target
            else 0.0
            for _, day_sizes in by_day
        ]
        amplitude = float(np.median(thresholds))
        counts = by_day.apply(lambda v: int(np.sum(v.to_numpy() >= amplitude)))
        proposal = {
            "amplitude_uv": amplitude,
            "fewest_a_day": int(counts.min()),
            "most_a_day": int(counts.max()),
        }
    events = Events.of(
        {
            "t_start": found["t"].to_numpy(),
            "t_end": found["t"].to_numpy(),
            "amplitude_uv": found["jump_uv"].to_numpy(),
            "polarity": np.sign(found["jump_uv"].to_numpy()).astype(np.int8),
            "duration_s": np.zeros(len(found)),
        },
        label=recording.label,
        method="contact steps",
        step_k=params["step_k"],
        hours=hours,
    )
    ctx.log(
        f"{recording.label}: {len(found)} step(s) in {hours:.1f} h, median size "
        f"{median_size:.4g} µV, {small:.1%} under {params['small_uv']:g} µV, "
        f"interval CV {cv:.2f}"
    )
    ctx.headline(
        f"{plain.counted(len(found), 'contact step')} in {plain.duration(hours * 3600)}"
        + (
            f", typically of {median_size:.0f} µV"
            + (f"; {plain.percent(small)} are small" if small else "")
            if len(sizes)
            else ""
        )
    )
    paragraphs = [
        say(
            "{count} steps in {hours:.1f} h ({rate:.1f} an hour); their median size "
            "is {size:.4g} µV, and {small:.1%} are under {limit:g} µV.",
            count=len(found),
            hours=hours,
            rate=len(found) / hours if hours else 0.0,
            size=median_size,
            small=small,
            limit=params["small_uv"],
        ),
        say(
            "The intervals between steps have a coefficient of variation of {cv:.2f} "
            "({how}).",
            cv=cv,
            how=say("they come in bursts")
            if cv > 1.5
            else say("they come about at random")
            if np.isfinite(cv)
            else say("too few to tell"),
        ),
    ]
    if len(per_day):
        paragraphs.append(
            say(
                "Day by day: from {low} to {high} steps (median {median:g}).",
                low=int(per_day.min()),
                high=int(per_day.max()),
                median=float(per_day.median()),
            )
        )
    if proposal:
        paragraphs.append(
            say(
                "For about {target:g} a day: steps above {amplitude:.4g} µV; with it "
                "the days would hold from {fewest} to {most}.",
                target=target,
                amplitude=proposal["amplitude_uv"],
                fewest=proposal["fewest_a_day"],
                most=proposal["most_a_day"],
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Contact steps: {label}", label=recording.label),
        subject=recording.label,
        paragraphs=paragraphs,
        numbers=[
            number(
                say("{label}: contact steps", label=recording.label),
                say(
                    "{count} ({size:.4g} µV median)", count=len(found), size=median_size
                ),
            )
        ],
        data={
            "steps": len(found),
            "median_size_uv": median_size,
            "small_share": small,
            "interval_cv": cv,
            "per_day": {str(k): int(v) for k, v in per_day.items()},
            "proposal": proposal,
        },
    )
    return {"steps": events, "section": section}


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two days at one sample a second, with steps of about 2 mV in bursts."""
    rng = np.random.default_rng(5)
    start = 1_764_543_600.0
    t = start + np.arange(2 * 86400.0)
    values = rng.normal(0, 20, len(t))
    bursts = np.concatenate(
        [rng.integers(a, a + 600, 8) for a in range(0, len(t), 7200)]
    )
    jumps = np.zeros(len(t))
    jumps[bursts] = rng.choice([-1.0, 1.0], len(bursts)) * rng.normal(
        2000, 300, len(bursts)
    )
    recording = recording_from_arrays(t, values + np.cumsum(jumps), label="example")
    return {"recording": recording}, {"target_per_day": 20.0}
