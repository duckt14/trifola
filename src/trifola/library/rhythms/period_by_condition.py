# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Does the rhythm's own period change with the conditions? Temperature compensation.

A clock keeps its period whatever the temperature: its Q10 (how much faster
it runs ten degrees warmer) is close to 1. A chemical reaction speeds up
with warmth, with a Q10 of 2 to 3. Temperature compensation is one of the
defining properties of a circadian clock, and out of doors a recording
crosses a wide range of temperatures that a laboratory would need months of
climate chambers to give.

**How the period is measured in a band.** Not by a periodogram of the
warm windows: selecting them creates gaps with their own periods, and
warm hours fall by day, which alone would impose 24 hours. The node uses
the **phase advance from one cycle to the next** (the cycles table of
*Phase over time*): if the maximum comes later every cycle, the rhythm's
own period is longer than the reference, by exactly that delay. Each pair
of consecutive cycles gives one advance and one value of the condition
(*Variable*, averaged over the two cycles, from the environment; or a
value per day, such as ``day_length_h`` from the day-by-day table of
*Derived environment*). The pairs are split in *Bands* of equal size by
the condition, and in each band the advances are averaged on the circle:
one own period per band, with an interval from resampling its pairs.

**Is the difference real?** The slope of the advance against the
condition, over all the pairs (the bands are for reading it), is compared
with the slopes obtained with the condition shuffled among the pairs
(*Permutations*): with few pairs, any two groups differ somewhat.
For temperature, the **Q10** between the coldest and the warmest band,
with its interval. The two answer different questions: the test says
whether the period changes at all, the Q10 how much. Clocks are called
compensated with a Q10 from about 0.8 to 1.2, and a change from 23.8 to
24.3 hours over eighteen degrees, real and detectable, is a Q10 of 0.99:
compensation is a matter of degree.

**Seasons.** Bands of temperature are also bands of the year. The node
measures the dependence again within each half of the recording: if it
holds in both, it is the temperature, not the season.

**The method's limit, said beforehand.** Phases are measured against the
reference period, so only periods near it can be followed: a period of 10
hours in one band and 65 in another would leave no coherent phase at 24,
and the test would see nothing. Such a change is excluded beforehand by
the spectrum (*Rhythm search* would find no line at the reference);
what remains to decide is a moderate one, 23.8 against 24.3 hours, which
this method sees.

Review of the station's ``temperature_compensation.py`` and
``thermal_compensation_drift.py``: the second's idea (the period from the
phase, not from a spectral peak per window, whose scatter on a weak
rhythm was hours) and its null; the seasonal control. Changed: the advance
is measured between consecutive cycles, so that cycles of one band
scattered through the year are not joined across the cycles of other
bands; any variable may define the bands, day length included.
"""

from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, PowerResult, Problem, Table, Verdict
from trifola_sdk import wording as plain
from trifola_sdk.nulls import empirical_p
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section

from ._phase import cycles_of, weights_of
from ._spectra import zone_of

NODE = {
    "id": "trifola.rhythms.period_by_condition",
    "name": "Period by condition",
    "category": "Rhythms",
    "summary": {
        "does": "Checks whether the rhythm's own period changes with the conditions.",
        "when": "To test temperature compensation, as in circadian clocks.",
        "gives": "The period in each band of conditions, and whether it changes.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "pittendrigh1954",
            "role": "background",
            "note": (
                "temperature compensation: a clock keeps its period whatever the "
                "temperature"
            ),
        },
        {
            "key": "efron1979",
            "role": "method",
            "note": (
                "the interval of each band's period, by resampling its pairs of cycles"
            ),
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": "the p value of the slope against the condition shuffled",
        },
    ],
    "inputs": {
        "cycles": {
            "type": "Table",
            "label": "Cycles (Phase over time)",
            "description": "The rhythm cycle by cycle, as Phase over time gives it.",
        },
        "condition": {
            "type": "Table",
            "label": "Environment, or days",
            "description": "The environment (or the days) whose bands to compare.",
        },
    },
    "outputs": {
        "bands": {
            "type": "Table",
            "label": "Band by band",
            "description": (
                "One row per band of conditions: the rhythm's own period there."
            ),
        },
        "channels": {
            "type": "Table",
            "label": "Channel by channel",
            "description": (
                "One row per channel: how much the period changes, and "
                "its Q10 for temperature."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": "Whether the rhythm's period changes with the conditions.",
            "answers": {
                "the period depends on … in k of n channels": (
                    "The period changes with the conditions in k of the n channels."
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
        "variable": {
            "type": "str",
            "default": "temperature_c",
            "label": "Variable",
            "description": "The reading whose bands to compare, by column name.",
        },
        "bands": {
            "type": "int",
            "default": 3,
            "min": 2,
            "max": 8,
            "label": "Bands",
            "description": (
                "Into how many bands of the reading the cycles are sorted."
            ),
        },
        "weighted": {
            "type": "bool",
            "default": True,
            "label": "Weigh the advances by the cycles' amplitudes",
            "description": "Count larger cycles more.",
        },
        "permutations": {
            "type": "int",
            "default": 500,
            "min": 0,
            "label": "Permutations",
            "description": (
                "How many shuffled versions of the data make the chance "
                "to beat. More: a finer p value, a longer run."
            ),
        },
        "bootstrap": {
            "type": "int",
            "default": 300,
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
            "label": "Significance",
            "description": (
                "How small the chance must be to call a result real: 0.05"
                " means less than one time in twenty by chance."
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
    "guardrails": [],
    "power_check": "power",
    "example": "example",
}

LEAST_PAIRS = 6
"""Pairs of cycles a band needs."""


def condition_of(
    cycles: pd.DataFrame, table: Table, variable: str, zone: Any
) -> np.ndarray:
    """The condition during each cycle: the variable's mean, or the day's value.

    Raises:
        ValueError: If the table has neither the variable nor a way to place it.
    """
    frame = table.data.to_pandas()
    if variable not in frame:
        raise Problem(
            f"The table has no {variable}.",
            why="It has "
            f"{', '.join(c for c in frame.columns if c not in ('t', 'node', 'day'))}.",
            fix="Choose one of those in Variable.",
        )
    if "t" in frame:
        frame = frame[["t", variable]].dropna().sort_values("t")
        times = frame["t"].to_numpy(float)
        values = frame[variable].to_numpy(float)
        out = np.full(len(cycles), np.nan)
        for i, (a, b) in enumerate(
            zip(cycles["t_start"], cycles["t_end"], strict=True)
        ):
            lo, hi = np.searchsorted(times, a), np.searchsorted(times, b)
            if hi - lo >= 6:
                out[i] = float(np.mean(values[lo:hi]))
        return out
    if "day" in frame:
        by_day = dict(
            zip(frame["day"].astype(str), frame[variable].astype(float), strict=True)
        )
        days = pd.to_datetime(cycles["t_max"].to_numpy(float), unit="s", utc=True)
        names = days.tz_convert(zone).strftime("%Y-%m-%d")
        return np.array([by_day.get(d, np.nan) for d in names])
    raise Problem(
        "The table linked has neither times ('t') nor days ('day').",
        why="Conditions are read for each cycle, by time or by day.",
        fix="Link the environment, or the days of Derived environment.",
    )


def pairs_of(
    cycles: pd.DataFrame, condition: np.ndarray, weighted: bool
) -> pd.DataFrame:
    """Consecutive cycles: the phase advance between them and their condition."""
    order = np.argsort(cycles["cycle"].to_numpy())
    number_ = cycles["cycle"].to_numpy()[order]
    phase = cycles["phase"].to_numpy(float)[order]
    weight = weights_of(cycles["amplitude"].to_numpy(float)[order], weighted)
    value = condition[order]
    t = cycles["t_max"].to_numpy(float)[order]
    next_ = np.flatnonzero(np.diff(number_) == 1)
    advance = np.angle(np.exp(1j * (phase[next_ + 1] - phase[next_])))
    return pd.DataFrame(
        {
            "t": (t[next_] + t[next_ + 1]) / 2,
            "advance": advance,
            "weight": np.sqrt(weight[next_] * weight[next_ + 1]),
            "condition": (value[next_] + value[next_ + 1]) / 2,
        }
    ).dropna()


def own_period(advance: np.ndarray, weight: np.ndarray, period_s: float) -> float:
    """The own period from the mean advance on the circle (seconds)."""
    mean = np.angle(np.sum(weight * np.exp(1j * advance)))
    return float(period_s * (1 + mean / (2 * np.pi)))


def banded(pairs: pd.DataFrame, bands: int) -> np.ndarray:
    """Band of each pair: equal counts by the condition."""
    ranks = pairs["condition"].rank(method="first").to_numpy()
    return np.minimum((ranks - 1) * bands // len(pairs), bands - 1).astype(int)


def periods_by_band(
    pairs: pd.DataFrame, labels: np.ndarray, bands: int, period_s: float
) -> np.ndarray:
    """The own period of each band (seconds)."""
    advance, weight = pairs["advance"].to_numpy(), pairs["weight"].to_numpy()
    return np.array(
        [
            own_period(advance[labels == b], weight[labels == b], period_s)
            for b in range(bands)
        ]
    )


def advance_slope(pairs: pd.DataFrame, condition: np.ndarray | None = None) -> float:
    """Weighted least-squares slope of the advance on the condition (rad per unit)."""
    x = pairs["condition"].to_numpy() if condition is None else condition
    y, w = pairs["advance"].to_numpy(), pairs["weight"].to_numpy()
    xm, ym = np.average(x, weights=w), np.average(y, weights=w)
    spread = np.sum(w * (x - xm) ** 2)
    return float(np.sum(w * (x - xm) * (y - ym)) / spread) if spread > 0 else 0.0


def q10(period_cold: float, period_warm: float, cold: float, warm: float) -> float:
    """Q10 of a rate from two periods: (P_cold / P_warm) ** (10 / (T_warm - T_cold))."""
    if warm <= cold or period_cold <= 0 or period_warm <= 0:
        return float("nan")
    return float((period_cold / period_warm) ** (10 / (warm - cold)))


def examine(
    cycles: pd.DataFrame,
    condition: np.ndarray,
    params: dict[str, Any],
    rng: np.random.Generator,
    temperature: bool,
) -> tuple[dict[str, Any], pd.DataFrame]:
    """One channel: periods by band, their spread against shuffles, Q10, halves."""
    period_s = float(cycles["period_h"].median()) * 3600
    pairs = pairs_of(cycles, condition, params["weighted"])
    bands = params["bands"]
    cell: dict[str, Any] = {
        "channel": str(cycles["channel"].iloc[0]),
        "pairs": len(pairs),
        "spread_h": np.nan,
        "p": np.nan,
        "depends": False,
        "slope_h_per_unit": np.nan,
        "q10": np.nan,
        "q10_low": np.nan,
        "q10_high": np.nan,
        "slope_first_half": np.nan,
        "slope_second_half": np.nan,
    }
    if len(pairs) < LEAST_PAIRS * bands:
        cell["note"] = f"fewer than {LEAST_PAIRS} pairs of cycles per band"
        return cell, pd.DataFrame()
    cell["note"] = ""
    labels = banded(pairs, bands)
    periods = periods_by_band(pairs, labels, bands, period_s)
    middles = np.array([pairs["condition"][labels == b].median() for b in range(bands)])
    spread = float(periods.max() - periods.min())
    observed = advance_slope(pairs)
    # hours of period per unit of the condition
    slope = float(observed / (2 * np.pi) * period_s / 3600)
    cell.update({"spread_h": spread / 3600, "slope_h_per_unit": slope})
    lows, highs = np.full(bands, np.nan), np.full(bands, np.nan)
    boot_q10 = []
    if params["bootstrap"]:
        found = np.empty((params["bootstrap"], bands))
        for k in range(params["bootstrap"]):
            for b in range(bands):
                mine = np.flatnonzero(labels == b)
                pick = rng.choice(mine, len(mine), replace=True)
                found[k, b] = own_period(
                    pairs["advance"].to_numpy()[pick],
                    pairs["weight"].to_numpy()[pick],
                    period_s,
                )
            if temperature:
                boot_q10.append(q10(found[k, 0], found[k, -1], middles[0], middles[-1]))
        lows, highs = np.percentile(found, [5, 95], axis=0) / 3600
    if params["permutations"]:
        null = np.empty(params["permutations"])
        values = pairs["condition"].to_numpy()
        for k in range(params["permutations"]):
            null[k] = abs(advance_slope(pairs, rng.permutation(values)))
        cell["p"] = empirical_p(abs(observed), null)
        cell["depends"] = bool(cell["p"] < params["alpha"])
    if temperature:
        cell["q10"] = q10(periods[0], periods[-1], middles[0], middles[-1])
        if boot_q10:
            cell["q10_low"], cell["q10_high"] = (
                float(x) for x in np.nanpercentile(boot_q10, [5, 95])
            )
    halfway = float(np.median(pairs["t"]))
    for name, part in (
        ("slope_first_half", pairs[pairs["t"] <= halfway]),
        ("slope_second_half", pairs[pairs["t"] > halfway]),
    ):
        if len(part) >= 2 * LEAST_PAIRS:
            two = banded(part, 2)
            p2 = periods_by_band(part, two, 2, period_s)
            m2 = np.array([part["condition"][two == b].median() for b in range(2)])
            if m2[1] > m2[0]:
                cell[name] = float((p2[1] - p2[0]) / 3600 / (m2[1] - m2[0]))
    frame = pd.DataFrame(
        {
            "channel": cell["channel"],
            "band": np.arange(bands),
            "condition_low": [
                pairs["condition"][labels == b].min() for b in range(bands)
            ],
            "condition_high": [
                pairs["condition"][labels == b].max() for b in range(bands)
            ],
            "condition_median": middles,
            "pairs": [int((labels == b).sum()) for b in range(bands)],
            "own_period_h": periods / 3600,
            "own_period_low_h": lows,
            "own_period_high_h": highs,
        }
    )
    return cell, frame


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """The own period of each channel, band by band of the condition."""
    cycles = cycles_of(inputs["cycles"])
    variable = params["variable"].strip()
    table: Table = inputs["condition"]
    unit = str(table.units.get(variable, ""))
    temperature = variable.startswith("temperature") or unit in ("°C", "C", "degC")
    zone = zone_of(params["zone"])
    rng = np.random.default_rng(ctx.seed)
    cells, frames = [], []
    channels = sorted(set(cycles["channel"]))
    for k, channel in enumerate(channels):
        ctx.progress(k / len(channels), channel)
        mine = cycles[cycles["channel"] == channel].reset_index(drop=True)
        condition = condition_of(mine, table, variable, zone)
        cell, frame = examine(mine, condition, params, rng, temperature)
        cells.append(cell)
        if len(frame):
            frames.append(frame)
        if cell["note"]:
            ctx.log(f"{channel}: {cell['note']} ({cell['pairs']} pairs)")
    result = pd.DataFrame(cells)
    tested = result["p"].notna()
    found, judged = int(result["depends"].sum()), int(tested.sum())
    outcome = (
        "not tested"
        if judged == 0
        else f"the period depends on {variable} in {found} of {judged} channel(s)"
    )
    caveats = []
    if temperature:
        for _, row in result[tested].iterrows():
            caveats.append(
                f"{row['channel']}: Q10 {row['q10']:.3g} (90% {row['q10_low']:.3g} to "
                f"{row['q10_high']:.3g})"
            )
    verdict = Verdict(
        test="own period from the phase advance per band, spread against shuffled "
        "conditions",
        outcome=outcome,
        statistic=float(result.loc[tested, "spread_h"].max()) if judged else None,
        p=float(result.loc[tested, "p"].min()) if judged else None,
        caveats=tuple(caveats),
        power_checked=True,
        correction="",
    )
    paragraphs = [
        say(
            "The rhythm's own period, from the phase advance between consecutive "
            "cycles, in {bands} bands of {variable}: {outcome}.",
            bands=params["bands"],
            variable=variable,
            outcome=say("not tested")
            if judged == 0
            else say(
                "the period depends on {variable} in {found} of {judged} channel(s)",
                variable=variable,
                found=found,
                judged=judged,
            ),
        )
    ]
    for _, row in result[tested].iterrows():
        paragraphs.append(
            say(
                "{channel}: periods spread over {spread:.3g} h between the bands "
                "(p = {p:.3g}); {slope:+.3g} h per unit of {variable}, "
                "{first:+.3g} in the first half of the recording and {second:+.3g} "
                "in the second.",
                channel=row["channel"],
                spread=row["spread_h"],
                p=row["p"],
                slope=row["slope_h_per_unit"],
                variable=variable,
                first=row["slope_first_half"],
                second=row["slope_second_half"],
            )
        )
        if temperature and np.isfinite(row["q10"]):
            paragraphs.append(
                say(
                    "{channel}: Q10 = {q10:.3g} (90% from {low:.3g} to {high:.3g}); a "
                    "clock is near 1, a chemical reaction between 2 and 3.",
                    channel=row["channel"],
                    q10=row["q10"],
                    low=row["q10_low"],
                    high=row["q10_high"],
                )
            )
    section = report_section(
        ctx,
        NODE,
        params,
        say(
            "Period by {variable}: {label}",
            variable=variable,
            label=", ".join(channels),
        ),
        subject=", ".join(channels),
        paragraphs=paragraphs,
        numbers=[
            number(
                say("Channels whose period depends on {variable}", variable=variable),
                say("{found} of {judged}", found=found, judged=judged),
                key=True,
            )
        ],
        verdict=verdict,
        data={"channels": result.replace({np.nan: None}).to_dict("records")},
    )
    ctx.log(outcome)
    named = plain.reading(variable)
    ctx.headline(
        "Not tested: too few cycles in each band of conditions"
        if judged == 0
        else f"The rhythm's period changes with {named} in "
        f"{plain.share(found, judged, 'channel')}, beyond chance"
        + (
            f" (Q10 {float(result.loc[result['depends'], 'q10'].median()):.2g})"
            if temperature and found
            else ""
        )
        if found
        else f"The rhythm's period does not change with {named} beyond chance "
        f"({plain.counted(judged, 'channel')})"
    )
    bands = (
        pd.concat(frames, ignore_index=True)
        if frames
        else pd.DataFrame(columns=["channel", "band", "own_period_h"])
    )
    return {
        "bands": Table.of(
            bands,
            {
                "own_period_h": "h",
                "own_period_low_h": "h",
                "own_period_high_h": "h",
                "condition_low": unit,
                "condition_high": unit,
                "condition_median": unit,
            },
            label=", ".join(channels),
        ),
        "channels": Table.of(result, {"spread_h": "h"}, label=", ".join(channels)),
        "verdict": verdict,
        "section": section,
    }


def synthetic(compensated: bool, seed: int, days: int = 200) -> tuple[Table, Table]:
    """Cycles whose own period is steady, or grows from 23.8 to 24.3 h with warmth."""
    rng = np.random.default_rng(seed)
    start = 1_767_225_600.0
    day = 86400.0
    temperature = (
        12
        + 9 * np.sin(2 * np.pi * (np.arange(days) - 100) / 365)
        + np.convolve(rng.normal(0, 4, days + 6), np.ones(7) / 7, "same")[3:-3]
    )
    rows, readings = [], []
    t_max = start + 14 * 3600
    for k in range(days):
        own = 24.05 if compensated else 23.8 + 0.5 * (temperature[k] - 3) / 18
        t_max += own * 3600
        observed = t_max + rng.normal(0, 0.5 * 3600)
        cycle = int(np.floor((observed - start) / day))
        phase = 2 * np.pi * np.mod(observed - start, day) / day
        if rng.random() > 0.1:
            rows.append(
                {
                    "channel": "channel",
                    "cycle": cycle,
                    "t_start": start + cycle * day,
                    "t_end": start + (cycle + 1) * day,
                    "t_max": observed,
                    "phase": phase,
                    "phase_h": phase / (2 * np.pi) * 24,
                    "amplitude": 1.0,
                    "coverage": 1.0,
                    "period_h": 24.0,
                }
            )
        for h in range(0, 24, 2):
            readings.append(
                {
                    "t": start + k * day + h * 3600,
                    "temperature_c": temperature[k]
                    + 4 * np.sin(2 * np.pi * (h - 9) / 24),
                }
            )
    frame = pd.DataFrame(rows).drop_duplicates("cycle")
    return Table.of(frame, label="synthetic"), Table.of(
        pd.DataFrame(readings), {"t": "s", "temperature_c": "°C"}, label="synthetic"
    )


def power(ctx: Context) -> PowerResult:
    """23.8 to 24.3 h over 200 days is seen; a compensated clock is not."""
    params = {
        "bands": 3,
        "weighted": True,
        "permutations": 200,
        "bootstrap": 0,
        "alpha": 0.05,
    }
    found = 0
    for seed in range(3):
        rng = np.random.default_rng(seed)
        for compensated in (False, True):
            cycles, environment = synthetic(compensated, seed)
            frame = cycles_of(cycles)
            condition = condition_of(frame, environment, "temperature_c", "UTC")
            cell, _ = examine(frame, condition, params, rng, True)
            found += int(cell["depends"] != compensated)
    return ctx.power_result(
        6, found, minimum=5, detail="dependence seen, compensation kept"
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two hundred days of a rhythm whose own period grows with warmth."""
    cycles, environment = synthetic(False, 1)
    return {"cycles": cycles, "condition": environment}, {
        "permutations": 200,
        "bootstrap": 100,
        "zone": "UTC",
    }
