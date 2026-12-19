# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Does the activity follow the environment, and with what delay?

For each channel of an activity table (from *Activity index*) and each
environmental variable, the node computes the correlation between the two
at every delay from -*Longest delay* to +*Longest delay*: positive delays
mean that the environment comes first. It reports the correlation at the
same instant, the strongest one with its delay, and whether that is more
than the two series' own slowness can produce.

**The null.** Two slow series correlate strongly by chance: neighbouring
values are alike, so there are far fewer independent values than points,
and the usual p values are wrong by orders of magnitude. Each channel's
activity is therefore compared with *Surrogates* copies of itself with the
same power spectrum (its autocorrelation, its daily cycle) and random
phases, drawn once for the whole series so that a rhythm keeps its phase
across a gap, as it does in the data (the gaps stay empty and never enter a
correlation); the environment is kept as it is. The statistic is the
strongest correlation over all the delays, in the copies as in the data, so
searching for the best delay is paid for. Two daily cycles always meet at
some delay: the null knows it, and a shared period alone is not a coupling. With several
channels or variables, the p values are corrected together
(Benjamini-Hochberg; guardrail ``fdr.default``).

**What is measured, and what is not.** Correlations are computed only over
the windows where both series are present, exactly at every delay, never
across a gap; the longest delay is shortened when fewer than half the
pairs would remain. A strongest correlation at the edge of the delays
searched is **not an estimate of delay** (the correlation was still
growing): the table says so (``at_edge``), and the delay is not reported
as found. A variable that does not vary (guardrail
``environment.saturated``) is left out.

A coupling is not a cause, and not necessarily biology: temperature changes
the potentials of the electrodes themselves, by hundreds of microvolts per
degree, with the period of the day. An inert control (an electrode in
uncolonised substrate, in the same place) answering the same way would
show it. The verdict says *coupled*, never *responds*.

Review of the station's ``environmental_coupling_week.py``: the same null
and the same statistic. Corrected: it dropped the missing windows and
joined what remained, so after every gap the delays paired windows hours or
days apart; here the holes stay holes. Its edge flag is kept, and the
search is limited by the pairs left, not by a quarter of the length.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, PowerResult, Problem, Table, Verdict
from mycelia_sdk import wording as plain
from mycelia_sdk.nulls import benjamini_hochberg, empirical_p
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

from ._shared import (
    Activity,
    LaggedPair,
    activity_of,
    on_grid,
    overlap_guard,
    readings_of,
    surrogate,
    usable_lag,
    usable_variables,
    variables_of,
)

NODE = {
    "id": "mycelia.environment.environmental_coupling",
    "name": "Environmental coupling",
    "category": "Environment",
    "summary": {
        "does": (
            "Checks whether the activity follows each environmental "
            "reading, and with what delay."
        ),
        "when": "When you suspect temperature, humidity or light drive what you see.",
        "gives": (
            "For each channel and reading: how strong the link is, at"
            " what delay, and whether it beats chance."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "ebisuzaki1997",
            "role": "method",
            "note": (
                "the significance of a correlation between serially correlated "
                "series, by random phases"
            ),
        },
        {
            "key": "theiler1992",
            "role": "method",
            "note": "surrogates with the activity's own spectrum and random phases",
        },
        {
            "key": "benjamini1995",
            "role": "method",
            "note": "the correction across channels and variables",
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
            "description": (
                "How active the signal is, window by window, as Activity "
                "index gives it."
            ),
        },
        "environment": {"type": "Table", "label": "Environment"},
    },
    "outputs": {
        "pairs": {
            "type": "Table",
            "label": "Channel and variable",
            "description": (
                "One row per channel and variable: the strongest "
                "correlation, at what delay, who leads, and whether it "
                "beats chance."
            ),
        },
        "profiles": {
            "type": "Table",
            "label": "Correlation by delay",
            "description": (
                "The correlation at every delay, for drawing how it rises and falls."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether the activity follows the environment more than "
                "chance would give, for any channel and variable."
            ),
            "answers": {
                "coupled … in k of n pairs": (
                    "The activity follows a reading "
                    "more than chance would give, in k "
                    "of the n pairs of channel and "
                    "reading (0 of n: in none)."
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
        "variables": {
            "type": "str",
            "default": "",
            "label": "Variables, separated by commas (empty: all that vary)",
            "description": (
                "Which readings to test, separated by commas; empty: "
                "every reading that varies."
            ),
        },
        "max_lag_h": {
            "type": "float",
            "default": 12.0,
            "min": 0.0,
            "unit": "h",
            "label": "Longest delay",
            "description": (
                "The longest delay between a change of the environment "
                "and the activity looked at."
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
        "environment_node": {
            "type": "int",
            "default": 0,
            "min": 0,
            "label": "Environment node (0: the only one)",
            "description": (
                "Which environment to use when several are linked: 1 the "
                "first, 2 the second; 0 when there is only one."
            ),
        },
        "max_gap_s": {
            "type": "float",
            "default": 900.0,
            "min": 1.0,
            "unit": "s",
            "label": "Never interpolate across more than",
            "description": (
                "Readings further apart than this are never joined by a "
                "line: the instants between them count as without a "
                "reading."
            ),
        },
        "min_overlap": {
            "type": "float",
            "default": 0.5,
            "min": 0.0,
            "max": 1.0,
            "label": "Least share of activity within the readings",
            "description": (
                "The least share of the activity that must fall within "
                "the readings; below it the channel is not judged."
            ),
        },
    },
    "guardrails": [
        "environment.overlap",
        "environment.saturated",
        "fdr.default",
        "segments.declared",
    ],
    "power_check": "power",
    "example": "example",
}

MIN_PAIRS = 30
"""Fewer windows present on both sides than this: not tested."""


def couple(
    series: Activity,
    environment: np.ndarray,
    max_lag_h: float,
    surrogates: int,
    rng: np.random.Generator,
) -> tuple[dict[str, Any], pd.DataFrame]:
    """One channel against one variable: profile, peak, edge, empirical p."""
    known = np.isfinite(series.values)
    pair = LaggedPair.of(known, environment)
    wanted = int(np.floor(max_lag_h * 3600 / series.step))
    longest = usable_lag(pair, wanted)
    keep = np.abs(pair.lags) <= longest
    lags = pair.lags[keep]
    zero_pairs = int(pair.count[pair.lags == 0][0]) if (pair.lags == 0).any() else 0
    cell: dict[str, Any] = {
        "channel": series.channel,
        "pairs": zero_pairs,
        "max_lag_h": longest * series.step / 3600,
        "r_zero": np.nan,
        "r_peak": np.nan,
        "lag_h": np.nan,
        "at_edge": False,
        "environment_leads": False,
        "null_p95": np.nan,
        "p": np.nan,
    }
    if zero_pairs < MIN_PAIRS:
        return cell, pd.DataFrame()
    profile = pair.r(series.values)[keep]
    if not np.isfinite(profile).any():
        return cell, pd.DataFrame()
    peak = int(np.nanargmax(np.abs(profile)))
    at_edge = bool(longest > 0 and abs(lags[peak]) >= longest - 1 and longest >= 2)
    cell.update(
        {
            "r_zero": float(profile[lags == 0][0]),
            "r_peak": float(profile[peak]),
            "lag_h": float(lags[peak] * series.step / 3600) if not at_edge else np.nan,
            "at_edge": at_edge,
            "environment_leads": bool(lags[peak] > 0 and not at_edge),
        }
    )
    null = np.empty(surrogates)
    null_profiles = []
    for i in range(surrogates):
        shuffled = surrogate(series.values, rng)
        r = pair.r(shuffled)[keep]
        null[i] = np.nanmax(np.abs(r)) if np.isfinite(r).any() else 0.0
        if i < 200:
            null_profiles.append(np.abs(r))
    if surrogates:
        cell["p"] = empirical_p(abs(cell["r_peak"]), null)
        cell["null_p95"] = float(np.percentile(null, 95))
    band = (
        np.nanpercentile(np.vstack(null_profiles), 95, axis=0)
        if null_profiles
        else np.full(len(lags), np.nan)
    )
    profiles = pd.DataFrame(
        {
            "channel": series.channel,
            "lag_h": lags * series.step / 3600,
            "r": profile,
            "null_abs_p95": band,
        }
    )
    return cell, profiles


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Correlate every channel with every usable variable, against surrogates."""
    activity: Table = inputs["activity"]
    readings = readings_of(inputs["environment"], params["environment_node"])
    series = activity_of(activity)
    overlap_guard(ctx, readings, series, params["min_overlap"])
    named = variables_of(readings, params["variables"])
    variables, _ = usable_variables(readings, named, ctx)
    if not variables:
        raise Problem(
            "No environmental variable varies enough to be used.",
            why="A variable that stays (almost) constant, or saturates its "
            "sensor, cannot explain anything that changes.",
            fix="Look at Sensor check to see which variables move, or use a "
            "longer stretch of the recording.",
        )
    tests = len(series) * len(variables)
    ctx.guard(
        "fdr.default",
        params["fdr"] or tests == 1,
        f"{tests} pairs of channel and variable tested without correcting for their "
        "number",
    )
    rng = np.random.default_rng(ctx.seed)
    cells, curves = [], []
    for k, one in enumerate(series):
        for j, variable in enumerate(variables):
            ctx.progress(
                (k * len(variables) + j) / tests, f"{one.channel} · {variable}"
            )
            ctx.check_cancelled()
            values = on_grid(readings, variable, one.t, params["max_gap_s"])
            cell, profile = couple(
                one, values, params["max_lag_h"], params["surrogates"], rng
            )
            cell["variable"] = variable
            cells.append(cell)
            if len(profile):
                profile.insert(1, "variable", variable)
                curves.append(profile)
            if cell["max_lag_h"] + 1e-9 < params["max_lag_h"] and cell["pairs"]:
                ctx.log(
                    f"{one.channel} · {variable}: delays searched up to "
                    f"{cell['max_lag_h']:.3g} h (beyond, fewer than half the pairs)"
                )
    table = pd.DataFrame(cells)
    order = ["channel", "variable"] + [
        c for c in table.columns if c not in ("channel", "variable")
    ]
    table = table[order]
    tested = table["p"].notna()
    table["q"] = np.nan
    if tested.any():
        p = table.loc[tested, "p"].to_numpy()
        table.loc[tested, "q"] = benjamini_hochberg(p) if params["fdr"] else p
    table["coupled"] = tested & (table["q"] < params["alpha"])
    coupled, judged = int(table["coupled"].sum()), int(tested.sum())
    edges = int((table["coupled"] & table["at_edge"]).sum())
    outcome = (
        "not tested"
        if judged == 0
        else f"coupled beyond the autocorrelated null in {coupled} of {judged} pair(s)"
    )
    in_words = (
        say("not tested")
        if judged == 0
        else say(
            "coupled beyond the autocorrelated null in {coupled} of {judged} pair(s)",
            coupled=coupled,
            judged=judged,
        )
    )
    caveats = [
        "a coupling is not a cause: an inert control would show the electrodes' own"
    ]
    if edges:
        caveats.append(f"{edges} coupled pair(s) peak at the edge: no delay estimated")
    verdict = Verdict(
        test="lagged correlation against phase-randomised surrogates, empirical p",
        outcome=outcome,
        statistic=float(table.loc[tested, "r_peak"].abs().max()) if judged else None,
        p=float(table.loc[tested, "q"].min()) if judged else None,
        caveats=tuple(caveats),
        power_checked=True,
        correction="Benjamini-Hochberg" if params["fdr"] and tests > 1 else "",
    )
    paragraphs = [
        say(
            "Correlation of the activity with the environment at delays up to "
            "{lag:g} h, compared with {n} surrogates of the activity (same spectrum, "
            "random phases): {outcome}.",
            lag=params["max_lag_h"],
            n=params["surrogates"],
            outcome=in_words,
        )
    ]
    for _, row in table[tested].iterrows():
        if row["at_edge"]:
            paragraphs.append(
                say(
                    "{channel} and {variable}: strongest r = {r:+.2f} at the edge of "
                    "the delays searched, not an estimate of delay (q = {q:.3g}).",
                    channel=row["channel"],
                    variable=row["variable"],
                    r=row["r_peak"],
                    q=row["q"],
                )
            )
        else:
            paragraphs.append(
                say(
                    "{channel} and {variable}: r = {r0:+.2f} at the same instant, "
                    "strongest r = {r:+.2f} with the environment {lag:+.2f} h ahead "
                    "(q = {q:.3g}).",
                    channel=row["channel"],
                    variable=row["variable"],
                    r0=row["r_zero"],
                    r=row["r_peak"],
                    lag=row["lag_h"],
                    q=row["q"],
                )
            )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Environmental coupling: {label}", label=activity.label),
        subject=activity.label,
        paragraphs=paragraphs,
        numbers=[
            number(
                say("Environmental coupling: pairs coupled"),
                say("{coupled} of {judged}", coupled=coupled, judged=judged),
                key=True,
            )
        ],
        caveats=[
            say(
                "A coupling is not a cause: temperature also changes the potentials "
                "of the electrodes. An inert control in the same place would tell."
            )
        ],
        verdict=verdict,
        data={"pairs": table.replace({np.nan: None}).to_dict("records")},
    )
    ctx.log(outcome)
    found = table[table["coupled"]]
    ctx.headline(
        "Not tested: no channel and variable overlap long enough"
        if judged == 0
        else "The activity follows "
        + plain.listing(plain.reading(v) for v in dict.fromkeys(found["variable"]))
        + " more than chance would give "
        + f"({coupled} of {plain.counted(judged, 'pair')})"
        if coupled
        else f"No coupling with the environment beyond chance ({judged} pairs tested)"
    )
    profiles = (
        pd.concat(curves, ignore_index=True)
        if curves
        else pd.DataFrame(columns=["channel", "variable", "lag_h", "r", "null_abs_p95"])
    )
    return {
        "pairs": Table.of(
            table, {"lag_h": "h", "max_lag_h": "h"}, label=activity.label
        ),
        "profiles": Table.of(profiles, {"lag_h": "h"}, label=activity.label),
        "verdict": verdict,
        "section": section,
    }


def synthetic(coupled: bool, seed: int, days: int = 14) -> tuple[Table, Table]:
    """Activity every 10 minutes and a temperature with a daily cycle.

    Coupled: the activity follows the temperature two hours later, under red
    noise. Not coupled: red noise with a daily cycle of its own.
    """
    rng = np.random.default_rng(seed)
    step = 600.0
    start = 1_764_547_200.0
    n = int(days * 86400 / step)
    t = start + step / 2 + step * np.arange(n)
    hours = (t - start) / 3600
    weather = np.convolve(rng.normal(0, 1, n + 200), np.ones(72) / 8, "same")[:n]
    temperature = 8 + 4 * np.sin(2 * np.pi * (hours - 9) / 24) + weather
    noise = np.zeros(n)
    shocks = rng.normal(0, 1, n)
    for i in range(1, n):
        noise[i] = 0.9 * noise[i - 1] + shocks[i]
    if coupled:
        lagged = np.interp(t - 7200, t, temperature)
        values = 0.8 * (lagged - lagged.mean()) / lagged.std() + 0.25 * noise
    else:
        values = (
            0.5 * np.sin(2 * np.pi * (hours - rng.uniform(0, 24)) / 24) + 0.25 * noise
        )
    activity = pd.DataFrame(
        {
            "t": t,
            "t_start": t - step / 2,
            "t_end": t + step / 2,
            "activity": values,
            "coverage": 1.0,
            "segment": 0,
            "channel": "channel",
        }
    )
    activity.loc[900:960, ["activity", "coverage", "segment"]] = [np.nan, 0.0, -1]
    activity.loc[961:, "segment"] = 1
    readings = pd.DataFrame({"t": t, "temperature_c": np.round(temperature, 2)})
    return (
        Table.of(activity, {"activity": "µV"}, label="synthetic", step_s=step),
        Table.of(readings, {"t": "s", "temperature_c": "°C"}, label="synthetic"),
    )


def power(ctx: Context) -> PowerResult:
    """A coupling two hours late is found with its delay; a shared period is not."""
    found = 0
    for seed in range(3):
        rng = np.random.default_rng(seed)
        for coupled in (True, False):
            activity, environment = synthetic(coupled, seed)
            one = activity_of(activity)[0]
            readings = readings_of(environment)
            values = on_grid(readings, "temperature_c", one.t, 900.0)
            cell, _ = couple(one, values, 12.0, 60, rng)
            if coupled:
                found += int(cell["p"] < 0.05 and abs(cell["lag_h"] - 2) <= 0.5)
            else:
                found += int(cell["p"] >= 0.05)
    return ctx.power_result(
        6, found, minimum=5, detail="coupling found, period alone not"
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two weeks of activity that follows the temperature two hours later."""
    activity, environment = synthetic(True, 1)
    return {"activity": activity, "environment": environment}, {"surrogates": 60}
