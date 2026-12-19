# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""A rhythm of one period, fitted to the whole recording: period, amplitude, phase.

Once a rhythm is suspected near a period (from *Rhythm search*, or from
what is known of the organism), this node measures it: the period to a
precision a single segment could never give, its amplitude, and the time
of its maximum.

**The model.** One oscillation, with a **phase common to the whole
recording**, and a free level for each piece (each stretch between gaps,
whose baseline may differ for reasons of the instrument). A piece needs
to hold only part of a cycle (*Shortest piece*, a third by default): it
is the agreement of phase between many pieces, days apart, that fixes the
period. Letting the phase free in each piece throws that away: the model
then explains more and estimates the period worse (on the station's
synthetic test, 24.48 h for a true 24.07 h with the phase free, 24.07 h
with it common).

With *Search* above 0 the period is sought from *Period* - *Search* to
*Period* + *Search*, on a grid five times finer than the resolution; a
best period at the edge of that range is not an estimate (``at_edge``).
With *Search* at 0 the period is fixed and only amplitude and phase are
measured.

**What says it is real.** The share of variance the oscillation explains
is compared with what it explains, after the same search, in *Surrogates*
series of the continuum alone (same spectral shape, random phases, no
line). The interval of the period comes from resampling blocks of the
recording (*Bootstrap* times): pieces, or stretches of three cycles, are
the units of independent information, not single values. With several
channels the p values are corrected together (Benjamini-Hochberg).

**The phase.** ``first_maximum`` is the first maximum of the fitted
oscillation after the start of the recording; for periods between 20 and
28 hours, ``clock_hour_of_maximum`` is its time of day in *Time zone*. With
a period other than 24 hours the maximum moves through the day, by the
difference every day.

The table, one row per channel, also feeds *Average cycle* with the
period of each channel.

Review of the station's ``global_phase.py``: the same model and the same
two lessons (common phase; a null with the same structure of pieces).
Changed: the null is the continuum without lines rather than
phase-randomised pieces, which keep a rhythm that lives inside each piece;
and the bootstrap cuts a continuous recording into blocks, so that it gives
an interval even when there are few pieces.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, PowerResult, Table, Verdict
from mycelia_sdk import wording as plain
from mycelia_sdk.activity import Activity, series_of
from mycelia_sdk.nulls import benjamini_hochberg, empirical_p
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

from ._spectra import (
    blocks,
    common_phase_fit,
    continuum_surrogate,
    pack,
    usable_pieces,
    zone_of,
)
from ._words import BACKGROUND

NODE = {
    "id": "mycelia.rhythms.rhythm_fit",
    "name": "Rhythm fit",
    "category": "Rhythms",
    "summary": {
        "does": "Fits a rhythm of one period to the whole recording.",
        "when": "When you know the period to look for, such as 24 h.",
        "gives": (
            "Period, size and phase per channel, and whether the rhythm beats chance."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "cornelissen2014",
            "role": "adapted",
            "note": (
                "the cosinor fit; here with a phase common to the whole recording "
                "and a level per piece"
            ),
        },
        {
            "key": "kunsch1989",
            "role": "method",
            "note": "the interval of the period by resampling blocks of the recording",
        },
        {
            "key": "theiler1992",
            "role": "background",
            "note": (
                "phase-randomised pieces keep a rhythm living inside each piece, so"
                " the null is the continuum"
            ),
        },
        {
            "key": "benjamini1995",
            "role": "method",
            "note": "the correction across channels",
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": "the p value from surrogate series, counting the observed one",
        },
    ],
    "inputs": {
        "activity": {
            "type": "Table",
            "label": "Activity",
            "optional": True,
            "description": (
                "How active the signal is, window by window, as Activity "
                "index gives it (State index works too). Link this, or "
                "the signal itself."
            ),
        },
        "recordings": {
            "type": "RecordingSet",
            "label": "Signals",
            "optional": True,
            "description": (
                "Several channels to work on together; link this or Signal."
            ),
        },
        "recording": {
            "type": "Recording",
            "label": "Signal",
            "optional": True,
            "description": (
                "One channel to work on, if you have no activity table; "
                "link this or Signals."
            ),
        },
    },
    "outputs": {
        "channels": {
            "type": "Table",
            "label": "Channel by channel",
            "description": (
                "One row per channel: period, size, phase, and whether "
                "the rhythm beats chance. For Average cycle."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether a rhythm of the chosen period is there, beyond chance."
            ),
            "answers": {
                "a rhythm beyond the continuum in k of n channels": (
                    "A rhythm stronger than the "
                    "background of slow fluctuations "
                    "would give, in k of the n "
                    "channels."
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
        "period_h": {
            "type": "float",
            "default": 24.0,
            "min": 0.0001,
            "unit": "h",
            "label": "Period",
            "description": "The period of the rhythm.",
        },
        "search_h": {
            "type": "float",
            "default": 1.0,
            "min": 0.0,
            "unit": "h",
            "label": "Search (± around the period; 0: fixed)",
            "description": (
                "How far around the period to search for the best one; 0: fixed."
            ),
        },
        "min_cycle_fraction": {
            "type": "float",
            "default": 0.33,
            "min": 0.05,
            "max": 3.0,
            "label": "Shortest piece (cycles)",
            "description": (
                "Pieces of recording shorter than this many cycles are left out."
            ),
        },
        "surrogates": {
            "type": "int",
            "default": 200,
            "min": 0,
            "label": "Surrogates for the null",
            "description": (
                "How many shuffled copies of the data make the chance to "
                "beat. More: a finer p value, a longer run."
            ),
        },
        "bootstrap": {
            "type": "int",
            "default": 200,
            "min": 0,
            "label": "Bootstrap",
            "description": (
                "How many resamplings give the uncertainty of the "
                "estimates. More: steadier error bars, a longer run."
            ),
        },
        "alpha": {
            "type": "float",
            "default": 0.05,
            "min": 0.0,
            "max": 1.0,
            "label": "Significance (after correction)",
            "description": (
                "How small the chance must be to call a result real: 0.05"
                " means less than one time in twenty by chance."
            ),
        },
        "fdr": {
            "type": "bool",
            "default": True,
            "label": "Correct for several tests (Benjamini-Hochberg)",
            "description": (
                "With several tests at once, keep the share of false "
                "findings under the significance (Benjamini-Hochberg). "
                "Leave it on."
            ),
        },
        "zone": {
            "type": "str",
            "default": "",
            "label": "Time zone of the clock hour (empty: the computer's)",
            "description": (
                "The time zone in which days and hours are counted; "
                "empty: the computer's own."
            ),
        },
    },
    "guardrails": ["rhythm.cycles", "fdr.default", "segments.declared"],
    "power_check": "power",
    "example": "example",
}

GRID_MAX = 2000
"""Periods tried at most."""


def grid_of(series: Activity, period_s: float, search_s: float) -> np.ndarray:
    """Periods to try: five per resolution element, within the search."""
    if search_s <= 0:
        return np.array([period_s])
    resolution = period_s**2 / max(series.span_s, period_s)
    n = int(np.clip(np.ceil(2 * search_s / (resolution / 5)), 101, GRID_MAX))
    return np.linspace(
        max(period_s - search_s, period_s * 0.05), period_s + search_s, n
    )


def best_of(packed: Any, periods: np.ndarray) -> tuple[int, np.ndarray]:
    """The index of the best period and the explained share at each."""
    scores = np.array([common_phase_fit(packed, p)[0] for p in periods])
    return int(np.argmax(scores)), scores


def fit_one(
    series: Activity, params: dict[str, Any], rng: np.random.Generator, zone: Any
) -> dict[str, Any]:
    """One channel: best period, amplitude, phase, null and interval."""
    period_s = params["period_h"] * 3600
    search_s = params["search_h"] * 3600
    row: dict[str, Any] = {
        "channel": series.channel,
        "pieces": 0,
        "period_h": np.nan,
        "period_low_h": np.nan,
        "period_high_h": np.nan,
        "at_edge": False,
        "amplitude": np.nan,
        "peak_to_trough": np.nan,
        "explained": np.nan,
        "null_p95": np.nan,
        "p": np.nan,
        "first_maximum": np.nan,
        "clock_hour_of_maximum": np.nan,
        "note": "",
    }
    pieces = usable_pieces(series, period_s, params["min_cycle_fraction"])
    row["pieces"] = len(pieces)
    if not pieces:
        row["note"] = "no piece holds enough of a cycle"
        return row
    periods = grid_of(series, period_s, search_s)
    # each piece on its own level, as in the model: the steps between the
    # levels of pieces are the instrument's, and would otherwise fill the
    # continuum of the surrogates with power the model never sees
    levelled = np.full(len(series.values), np.nan)
    for piece in pieces:
        levelled[piece] = series.values[piece] - np.mean(series.values[piece])
    series = Activity(
        series.channel, series.t, levelled, series.segment, series.step, series.unit
    )
    packed = pack(series, series.values, pieces)
    best, _ = best_of(packed, periods)
    chosen = float(periods[best])
    explained, a, b = common_phase_fit(packed, chosen)
    at_edge = len(periods) > 1 and best in (0, len(periods) - 1)
    omega = 2 * np.pi / chosen
    shift = float(np.arctan2(b, a) / omega)  # a·cos + b·sin peaks at ω t = atan2(b, a)
    first = series.t[pieces[0][0]]
    first_max = shift + np.ceil((first - shift) / chosen) * chosen
    row.update(
        {
            "period_h": chosen / 3600 if not at_edge else np.nan,
            "at_edge": bool(at_edge),
            "amplitude": float(np.hypot(a, b)),
            "peak_to_trough": float(2 * np.hypot(a, b)),
            "explained": explained,
            "first_maximum": float(first_max),
        }
    )
    if 20 * 3600 <= chosen <= 28 * 3600:
        from datetime import UTC, datetime

        moment = datetime.fromtimestamp(first_max, tz=UTC).astimezone(zone)
        row["clock_hour_of_maximum"] = moment.hour + moment.minute / 60
    if params["surrogates"]:
        null = np.empty(params["surrogates"])
        for k in range(params["surrogates"]):
            copy = continuum_surrogate(series, rng)
            null[k] = best_of(pack(series, copy, pieces), periods)[1].max()
        row["p"] = empirical_p(explained, null)
        row["null_p95"] = float(np.percentile(null, 95))
    if params["bootstrap"] and len(periods) > 1:
        units = blocks(pieces, series, 3 * chosen)
        coarse = periods[:: max(1, len(periods) // 200)]
        found = []
        for _ in range(params["bootstrap"]):
            drawn = [units[i] for i in rng.integers(0, len(units), len(units))]
            k, _ = best_of(pack(series, series.values, drawn), coarse)
            if 0 < k < len(coarse) - 1:
                found.append(coarse[k])
        if len(found) >= 0.5 * params["bootstrap"]:
            row["period_low_h"] = float(np.percentile(found, 5)) / 3600
            row["period_high_h"] = float(np.percentile(found, 95)) / 3600
        else:
            row["note"] = "the period wanders to the edge of the search when resampled"
    return row


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Fit the rhythm to every channel."""
    series = series_of(
        inputs.get("activity"), inputs.get("recordings"), inputs.get("recording")
    )
    span_h = min(s.span_s for s in series) / 3600
    longest = params["period_h"] + params["search_h"]
    ctx.guard(
        "rhythm.cycles",
        longest <= span_h / 3,
        f"the recording spans {span_h:.4g} h, less than three cycles of "
        f"{longest:.4g} h: the period is poorly fixed",
    )
    ctx.guard(
        "fdr.default",
        params["fdr"] or len(series) == 1,
        f"{len(series)} channels tested without correcting for their number",
    )
    zone = zone_of(params["zone"])
    rng = np.random.default_rng(ctx.seed)
    rows = []
    for k, one in enumerate(series):
        ctx.progress(k / len(series), one.channel)
        ctx.check_cancelled()
        rows.append(fit_one(one, params, rng, zone))
        if rows[-1]["note"]:
            ctx.log(f"{one.channel}: {rows[-1]['note']}")
    table = pd.DataFrame(rows)
    tested = table["p"].notna()
    table["q"] = np.nan
    if tested.any():
        p = table.loc[tested, "p"].to_numpy()
        table.loc[tested, "q"] = benjamini_hochberg(p) if params["fdr"] else p
    table["rhythm"] = tested & (table["q"] < params["alpha"])
    found, judged = int(table["rhythm"].sum()), int(tested.sum())
    outcome = (
        "not tested"
        if judged == 0
        else f"a rhythm beyond the continuum in {found} of {judged} channel(s)"
    )
    edges = int((table["rhythm"] & table["at_edge"]).sum())
    verdict = Verdict(
        test="oscillation with a common phase, against continuum surrogates",
        outcome=outcome,
        statistic=float(table.loc[tested, "explained"].max()) if judged else None,
        p=float(table.loc[tested, "q"].min()) if judged else None,
        caveats=(f"{edges} channel(s) at the edge of the search: no period",)
        if edges
        else (),
        power_checked=True,
        correction="Benjamini-Hochberg" if params["fdr"] and len(series) > 1 else "",
    )
    paragraphs = [
        say(
            "An oscillation with a phase common to the whole recording, near "
            "{period:g} h (± {search:g} h), compared with {n} series of the "
            "continuum alone: {outcome}.",
            period=params["period_h"],
            search=params["search_h"],
            n=params["surrogates"],
            outcome=say("not tested")
            if judged == 0
            else say(
                "a rhythm beyond the continuum in {found} of {judged} channel(s)",
                found=found,
                judged=judged,
            ),
        )
    ]
    for _, row in table[table["rhythm"]].iterrows():
        if row["at_edge"]:
            paragraphs.append(
                say(
                    "{channel}: the best period is at the edge of the search, not an "
                    "estimate; widen the search.",
                    channel=row["channel"],
                )
            )
            continue
        paragraphs.append(
            say(
                "{channel}: period {period:.4g} h (90% from {low:.4g} to "
                "{high:.4g} h), "
                "peak to trough {size:.4g} {unit}, {share:.1%} of the variance "
                "(q = {q:.3g}).",
                channel=row["channel"],
                period=row["period_h"],
                low=row["period_low_h"],
                high=row["period_high_h"],
                size=row["peak_to_trough"],
                unit=next((s.unit for s in series if s.channel == row["channel"]), ""),
                share=row["explained"],
                q=row["q"],
            )
        )
    label = series[0].channel if len(series) == 1 else f"{len(series)} channels"
    section = report_section(
        ctx,
        NODE,
        params,
        say("Rhythm fit: {label}", label=label),
        subject=", ".join(s.channel for s in series),
        paragraphs=paragraphs,
        numbers=[
            number(
                say("Channels with a rhythm"),
                say("{found} of {judged}", found=found, judged=judged),
                key=True,
            )
        ],
        verdict=verdict,
        data={"channels": table.replace({np.nan: None}).to_dict("records")},
    )
    ctx.log(outcome)
    ctx.headline(
        "Not tested: no channel long enough to fit"
        if judged == 0
        else f"A rhythm of {plain.periods(table.loc[table['rhythm'], 'period_h'])} in "
        f"{plain.share(found, judged, 'channel')}, {BACKGROUND}"
        if found
        else f"No rhythm {BACKGROUND} ({plain.counted(judged, 'channel')} fitted)"
    )
    unit = series[0].unit
    return {
        "channels": Table.of(
            table,
            {
                "period_h": "h",
                "period_low_h": "h",
                "period_high_h": "h",
                "amplitude": unit,
                "peak_to_trough": unit,
                "first_maximum": "s",
                "clock_hour_of_maximum": "h",
            },
            label=label,
        ),
        "verdict": verdict,
        "section": section,
    }


def synthetic(period_h: float, amplitude: float, seed: int, days: int = 20) -> Table:
    """Activity every 10 minutes in pieces of 6 to 15 hours, red noise, a sinusoid."""
    rng = np.random.default_rng(seed)
    step = 600.0
    n = int(days * 86400 / step)
    t = 1_764_547_200.0 + step / 2 + step * np.arange(n)
    noise = np.zeros(n)
    shocks = rng.normal(0, 1, n)
    for i in range(1, n):
        noise[i] = 0.9 * noise[i - 1] + shocks[i]
    values = noise + amplitude * np.cos(
        2 * np.pi * (t - 1_764_547_200.0 - 3600 * 15) / (3600 * period_h)
    )
    segment = np.full(n, -1, dtype=np.int64)
    i, k = 0, 0
    while i < n:
        length = int(rng.integers(36, 90))
        segment[i : i + length] = k
        values[i + length : i + length + int(rng.integers(6, 40))] = np.nan
        i += length + int(rng.integers(6, 40))
        k += 1
    values[segment < 0] = np.nan
    values = values + np.where(
        segment >= 0, rng.normal(0, 3, k + 1)[segment.clip(0)], 0
    )
    frame = pd.DataFrame(
        {"t": t, "activity": values, "segment": segment, "channel": "channel"}
    )
    return Table.of(frame, {"activity": "µV"}, label="synthetic", step_s=step)


def power(ctx: Context) -> PowerResult:
    """A 24.3-hour rhythm in short pieces is found and measured; noise is not."""
    found = 0
    params = {
        "period_h": 24.0,
        "search_h": 2.0,
        "min_cycle_fraction": 0.33,
        "surrogates": 40,
        "bootstrap": 0,
    }
    for seed in range(3):
        rng = np.random.default_rng(seed)
        for amplitude in (2.0, 0.0):
            series = series_of(synthetic(24.3, amplitude, seed))[0]
            row = fit_one(series, params, rng, zone_of("UTC"))
            if amplitude:
                found += int(row["p"] < 0.05 and abs(row["period_h"] - 24.3) < 0.3)
            else:
                found += int(row["p"] >= 0.05)
    return ctx.power_result(6, found, minimum=5, detail="rhythm measured, noise not")


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Twenty days in pieces of 6 to 15 hours, a 24.3-hour rhythm, red noise."""
    return {"activity": synthetic(24.3, 2.0, 1)}, {
        "search_h": 2.0,
        "surrogates": 40,
        "bootstrap": 60,
        "zone": "UTC",
    }
