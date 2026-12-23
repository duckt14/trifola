# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The average cycle: what one turn of the rhythm looks like, and whether it is real.

Every cycle of the recording is laid over the others, aligned on the
period, and the median taken in each part of the cycle (*Bins*): the shape
of the rhythm, with its uncertainty. The alignment uses the **period
measured** (*Period*, or each channel's from *Rhythm fit* on *Periods*), not
the clock: with a rhythm of 24.1 hours, folding on 24 would mix phases a
little more every day and flatten any shape.

The phase axis starts at midnight of *Time zone* when the period is 24
hours (the first bin is the hour after midnight); for any other period it
counts from the same origin, and moves through the day.

**Is there a cycle at all?** Its size (peak to trough) is compared with
the sizes of the cycles folded, the same way, from *Surrogates* series of
the continuum alone (same spectral shape, random phases, no line): slow
noise folded on any period makes a cycle too, and only one larger than
those counts. The band chance gives, bin by bin, comes with the profile.

**What shape?** Three measures, each read only when the cycle is real:

* the harmonic content: the amplitudes of the first three harmonics, and
  ``non_sinusoidality``, the second and third against the first (0 for a
  sinusoid, about 0.5 for a sawtooth). A linear response to a sinusoidal
  forcing (a daily temperature, say) is sinusoidal; harmonics mean
  something nonlinear, or a forcing that is not a sinusoid;
* ``rise_fraction``, the share of the cycle spent rising from minimum to
  maximum (0.5 for a sinusoid), and ``asymmetry``, rise over fall;
* whether the harmonics exceed what folding alone makes: a pure sinusoid
  of the same amplitude, under noise with the spectrum of the data's own
  residual, at the same instants and with the same gaps, folded the same
  way (``shape_p``). White noise would not do: slow noise folded makes
  more apparent harmonics. Phase-randomised
  surrogates would not do: they keep the harmonics being tested.

With several channels the p values of the cycles are corrected together
(Benjamini-Hochberg).

Review of the station's ``waveform_amplitude.py``: the same folding on the
measured period, the harmonic content preferred to the rise/fall ratio
(coarse: it read 2.0 for a sawtooth of 3.0) and the sinusoidal null for
the shape. Changed: the sinusoid's noise has the residual's spectrum, not
a white one of the same size (with slow noise the white null called a
sinusoid "not a sinusoid"). Added: a null for the cycle's existence, the
continuum folded the same way.
"""

from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, PowerResult, Problem, Table, Verdict
from trifola_sdk import wording as plain
from trifola_sdk.activity import Activity, series_of
from trifola_sdk.nulls import benjamini_hochberg, empirical_p
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section

from ._spectra import (
    asymmetry,
    component,
    continuum_surrogate,
    fold,
    harmonics,
    utc_offset_s,
    zone_of,
)
from ._words import BACKGROUND

NODE = {
    "id": "trifola.rhythms.average_cycle",
    "name": "Average cycle",
    "category": "Rhythms",
    "summary": {
        "does": "Shows what one turn of the rhythm looks like on average.",
        "when": "After finding a rhythm, to see its shape.",
        "gives": "The average cycle, and whether it beats chance.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "theiler1992",
            "role": "background",
            "note": (
                "phase-randomised surrogates keep the harmonics being tested, so "
                "the shape is tested otherwise"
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
            "note": "p values from the surrogates, counting the observed series",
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
        "periods": {
            "type": "Table",
            "label": "Periods (Rhythm fit)",
            "optional": True,
            "description": (
                "The periods found by Rhythm fit; optional, else the "
                "node's own setting."
            ),
        },
    },
    "outputs": {
        "cycle": {
            "type": "Table",
            "label": "Average cycle",
            "description": (
                "One turn of the rhythm, point by point, with the band "
                "chance would give."
            ),
        },
        "channels": {
            "type": "Table",
            "label": "Channel by channel",
            "description": (
                "One row per channel: the cycle's size, its shape, and "
                "whether it beats chance."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": "Whether there is an average cycle beyond chance.",
            "answers": {
                "a cycle beyond the continuum in k of n channels": (
                    "An average cycle stronger than the"
                    " background of slow fluctuations "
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
            "label": "Period (when no Periods are linked)",
            "description": "The period, when no periods from Rhythm fit are linked.",
        },
        "bins": {
            "type": "int",
            "default": 24,
            "min": 6,
            "max": 360,
            "label": "Bins",
            "description": "How many points the cycle is drawn with.",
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
            "label": "Time zone of midnight (empty: the computer's)",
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


def periods_from(
    table: Table | None, series: list[Activity], default_h: float
) -> dict[str, float]:
    """Each channel's period: Rhythm fit's when linked, else the parameter."""
    out = {s.channel: default_h for s in series}
    if table is None:
        return out
    frame = table.data.to_pandas()
    if not {"channel", "period_h"} <= set(frame.columns):
        raise Problem(
            "The periods linked lack the columns 'channel' and 'period_h'.",
            why="The average cycle is drawn on each channel's measured period.",
            fix="Link the Periods output of Rhythm fit.",
        )
    given = dict(
        zip(frame["channel"].astype(str), frame["period_h"].astype(float), strict=True)
    )
    for channel in out:
        value = given.get(channel)
        if value is not None and np.isfinite(value):
            out[channel] = float(value)
    return out


def measure(
    t: np.ndarray, y: np.ndarray, period_s: float, bins: int, origin_s: float
) -> dict[str, Any]:
    """The folded profile and its shape."""
    profile, error, counts = fold(t, y, period_s, bins, origin_s)
    centred = profile - np.nanmean(profile)
    amps = harmonics(profile)
    rise, ratio = asymmetry(profile)
    size = (
        float(np.nanmax(profile) - np.nanmin(profile))
        if np.isfinite(profile).any()
        else np.nan
    )
    return {
        "profile": centred,
        "error": error,
        "counts": counts,
        "size": size,
        "harmonics": amps,
        "non_sinusoidality": float(np.hypot(amps[1], amps[2]) / amps[0])
        if amps[0] > 0
        else np.nan,
        "rise_fraction": rise,
        "asymmetry": ratio,
    }


def cycle_of(
    series: Activity,
    period_s: float,
    bins: int,
    origin_s: float,
    surrogates: int,
    rng: np.random.Generator,
) -> tuple[dict[str, Any], pd.DataFrame]:
    """One channel: profile, size against the continuum, shape against a sinusoid."""
    known = np.isfinite(series.values)
    t, y = series.t[known], series.values[known]
    observed = measure(t, y, period_s, bins, origin_s)
    sizes, profiles, shapes = [], [], []
    amplitude, phase = component(t, y, period_s)
    sinusoid = amplitude * np.cos(2 * np.pi * t / period_s - phase)
    residual = np.full(len(series.values), np.nan)
    residual[known] = y - sinusoid
    rest = Activity(series.channel, series.t, residual, series.segment, series.step)
    for _ in range(surrogates):
        copy = continuum_surrogate(series, rng)[known]
        other = measure(t, copy, period_s, bins, origin_s)
        sizes.append(other["size"])
        profiles.append(other["profile"])
        # a pure sinusoid under noise of the data's own spectrum (red noise
        # folded makes more apparent harmonics than white noise would)
        noise = continuum_surrogate(rest, rng)[known]
        shapes.append(
            measure(t, sinusoid + noise, period_s, bins, origin_s)["non_sinusoidality"]
        )
    cell = {
        "channel": series.channel,
        "period_h": period_s / 3600,
        "cycles": float((t[-1] - t[0]) / period_s) if len(t) > 1 else 0.0,
        "peak_to_trough": observed["size"],
        "null_p95": float(np.percentile(sizes, 95)) if surrogates else np.nan,
        "p": empirical_p(observed["size"], np.asarray(sizes)) if surrogates else np.nan,
        "first_harmonic": observed["harmonics"][0],
        "second_over_first": observed["harmonics"][1] / observed["harmonics"][0]
        if observed["harmonics"][0] > 0
        else np.nan,
        "third_over_first": observed["harmonics"][2] / observed["harmonics"][0]
        if observed["harmonics"][0] > 0
        else np.nan,
        "non_sinusoidality": observed["non_sinusoidality"],
        "shape_p": empirical_p(observed["non_sinusoidality"], np.asarray(shapes))
        if surrogates and np.isfinite(observed["non_sinusoidality"])
        else np.nan,
        "rise_fraction": observed["rise_fraction"],
        "asymmetry": observed["asymmetry"],
    }
    band = np.vstack(profiles) if profiles else np.full((1, bins), np.nan)
    frame = pd.DataFrame(
        {
            "channel": series.channel,
            "bin": np.arange(bins),
            "phase": (np.arange(bins) + 0.5) / bins,
            "hour": (np.arange(bins) + 0.5) / bins * period_s / 3600,
            "median": observed["profile"],
            "error": observed["error"],
            "count": observed["counts"],
            "chance_low": np.nanpercentile(band, 2.5, axis=0),
            "chance_high": np.nanpercentile(band, 97.5, axis=0),
        }
    )
    return cell, frame


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Fold every channel on its period."""
    series = series_of(
        inputs.get("activity"), inputs.get("recordings"), inputs.get("recording")
    )
    periods = periods_from(inputs.get("periods"), series, params["period_h"])
    ctx.guard(
        "fdr.default",
        params["fdr"] or len(series) == 1,
        f"{len(series)} channels tested without correcting for their number",
    )
    zone = zone_of(params["zone"])
    rng = np.random.default_rng(ctx.seed)
    cells, frames = [], []
    for k, one in enumerate(series):
        ctx.progress(k / len(series), one.channel)
        ctx.check_cancelled()
        period_s = periods[one.channel] * 3600
        cycles = one.span_s / period_s
        ctx.guard(
            "rhythm.cycles",
            cycles >= 3,
            f"{one.channel} spans {cycles:.1f} cycles of {period_s / 3600:.4g} h: the "
            "average cycle rests on fewer than three",
        )
        origin = utc_offset_s(zone, float(np.nanmedian(one.t)))
        cell, frame = cycle_of(
            one, period_s, params["bins"], origin, params["surrogates"], rng
        )
        cells.append(cell)
        frames.append(frame)
    table = pd.DataFrame(cells)
    tested = table["p"].notna()
    table["q"] = np.nan
    if tested.any():
        p = table.loc[tested, "p"].to_numpy()
        table.loc[tested, "q"] = benjamini_hochberg(p) if params["fdr"] else p
    table["cycle"] = tested & (table["q"] < params["alpha"])
    table["non_sinusoidal"] = table["cycle"] & (table["shape_p"] < params["alpha"])
    found, judged = int(table["cycle"].sum()), int(tested.sum())
    outcome = (
        "not tested"
        if judged == 0
        else f"a cycle beyond the continuum in {found} of {judged} channel(s)"
    )
    verdict = Verdict(
        test="folded cycle size against the continuum folded the same way",
        outcome=outcome,
        statistic=float(table.loc[tested, "peak_to_trough"].max()) if judged else None,
        p=float(table.loc[tested, "q"].min()) if judged else None,
        caveats=(),
        power_checked=True,
        correction="Benjamini-Hochberg" if params["fdr"] and len(series) > 1 else "",
    )
    unit = series[0].unit
    paragraphs = [
        say(
            "Cycles folded on the period measured, in {bins} parts; the size of each "
            "channel's cycle compared with that of {n} series of the continuum folded "
            "the same way: {outcome}.",
            bins=params["bins"],
            n=params["surrogates"],
            outcome=say("not tested")
            if judged == 0
            else say(
                "a cycle beyond the continuum in {found} of {judged} channel(s)",
                found=found,
                judged=judged,
            ),
        )
    ]
    for _, row in table[table["cycle"]].iterrows():
        paragraphs.append(
            say(
                "{channel}: a cycle of {size:.4g} {unit} peak to trough at "
                "{period:.4g} "
                "h, rising for {rise:.0%} of it; harmonics {harm:.2f} of the "
                "fundamental, {shape} (p = {p:.3g}).",
                channel=row["channel"],
                size=row["peak_to_trough"],
                unit=unit,
                period=row["period_h"],
                rise=row["rise_fraction"] if np.isfinite(row["rise_fraction"]) else 0.0,
                harm=row["non_sinusoidality"],
                shape=say("not a sinusoid")
                if row["non_sinusoidal"]
                else say("as a sinusoid would give"),
                p=row["shape_p"],
            )
        )
    label = series[0].channel if len(series) == 1 else f"{len(series)} channels"
    section = report_section(
        ctx,
        NODE,
        params,
        say("Average cycle: {label}", label=label),
        subject=", ".join(s.channel for s in series),
        paragraphs=paragraphs,
        numbers=[
            number(
                say("Channels with a cycle"),
                say("{found} of {judged}", found=found, judged=judged),
                key=True,
            )
        ],
        verdict=verdict,
        data={"channels": table.replace({np.nan: None}).to_dict("records")},
    )
    ctx.log(outcome)
    ctx.headline(
        "Not tested: no channel spans enough cycles"
        if judged == 0
        else "An average cycle of "
        f"{plain.periods(table.loc[table['cycle'], 'period_h'])} in "
        f"{plain.share(found, judged, 'channel')}, {BACKGROUND}"
        if found
        else f"No average cycle {BACKGROUND} ({plain.counted(judged, 'channel')})"
    )
    return {
        "cycle": Table.of(
            pd.concat(frames, ignore_index=True),
            {
                "hour": "h",
                "median": unit,
                "error": unit,
                "chance_low": unit,
                "chance_high": unit,
            },
            label=label,
        ),
        "channels": Table.of(
            table, {"period_h": "h", "peak_to_trough": unit}, label=label
        ),
        "verdict": verdict,
        "section": section,
    }


def synthetic(amplitude: float, seed: int, days: int = 14) -> Table:
    """Activity every 10 minutes: red noise, a daily sawtooth rising for a fifth."""
    rng = np.random.default_rng(seed)
    step = 600.0
    n = int(days * 86400 / step)
    t = 1_764_547_200.0 + step / 2 + step * np.arange(n)
    noise = np.zeros(n)
    shocks = rng.normal(0, 1, n)
    for i in range(1, n):
        noise[i] = 0.8 * noise[i - 1] + shocks[i]
    phase = np.mod((t - 1_764_547_200.0) / 86400, 1.0)
    saw = np.where(phase < 0.2, phase / 0.2, 1 - (phase - 0.2) / 0.8)
    values = noise + amplitude * saw
    values[int(n * 0.4) : int(n * 0.45)] = np.nan
    segment = np.where(np.isfinite(values), (np.arange(n) > n * 0.45).astype(int), -1)
    frame = pd.DataFrame(
        {"t": t, "activity": values, "segment": segment, "channel": "channel"}
    )
    return Table.of(frame, {"activity": "µV"}, label="synthetic", step_s=step)


def power(ctx: Context) -> PowerResult:
    """A daily sawtooth is found, and not a sinusoid; noise is not a cycle."""
    found = 0
    for seed in range(3):
        rng = np.random.default_rng(seed)
        for amplitude in (3.0, 0.0):
            series = series_of(synthetic(amplitude, seed))[0]
            cell, _ = cycle_of(series, 86400.0, 24, 0.0, 60, rng)
            if amplitude:
                found += int(cell["p"] < 0.05 and cell["shape_p"] < 0.05)
            else:
                found += int(cell["p"] >= 0.05)
    return ctx.power_result(6, found, minimum=5, detail="cycle and its shape found")


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two weeks of activity with a daily sawtooth that rises for a fifth of the day."""
    return {"activity": synthetic(3.0, 1)}, {"surrogates": 60, "zone": "UTC"}
