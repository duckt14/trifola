# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Temperature, humidity, light together: which one carries information of its own?

Environmental variables move together: warm air holds more water, so
relative humidity falls when temperature rises, and both follow the light.
Tested one at a time, each of them correlates with an activity that answers
to only one: the others borrow its correlation, with the sign that their
own link to it gives. The question that decides is another: **with the
others held still, does this variable still explain anything?**

The node fits the activity of each channel (from *Activity index*) with
all the variables together, each at the delays in *Delays* (in hours: 0 is
the same instant, 3 the variable three hours before), so that any linear
response with inertia can be represented. For each variable it reports:

* ``unique_r2``, its **unique contribution**: the variance lost when it
  alone (with all its delays) is taken out of the full model, the part no
  other variable can replace;
* ``partial_r``, its **partial correlation**, with a sign: the square root
  of the unique contribution over what the others leave unexplained, signed
  like ``gain``, the sum of its coefficients (the response, in standard
  deviations of activity, to a lasting change of one standard deviation);
* ``collinearity_r2``, how well the other variables predict it. A variable
  predicted at 90% or more has a small unique contribution *by
  construction*: the table says so (``collinear``), and its small number
  is not evidence of no effect.

**The null.** Slow series make any model look good. The whole fit is
repeated on *Surrogates* copies of the activity with its own spectrum and
random phases (drawn across gaps, so that rhythms keep their phase): the p
value of the full model and of each unique contribution is how often the
copies do as well. Unique contributions of several variables and channels
are corrected together (Benjamini-Hochberg; guardrail ``fdr.default``).

Rows where any variable is missing at any delay are left out, never
filled; a model with fewer than ten rows per coefficient is not fitted.
A variable that does not vary is left out (guardrail
``environment.saturated``). As with any correlation, what is found is a
coupling, not a cause: the electrodes themselves answer to temperature.

Review of the station's ``environmental_regression.py``: the same three
measures and the same null. Changed: the delays are taken on the readings'
own times, so they no longer had to be shortened to fit the activity's
segments (the readings lagged three hours are simply the readings of three
hours before); the partial correlation keeps its sign from the gain over
all delays, not from the coefficient of a single one.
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
    activity_of,
    basis,
    design,
    lag_list,
    overlap_guard,
    r_squared,
    readings_of,
    surrogate,
    usable_variables,
    variables_of,
)

NODE = {
    "id": "mycelia.environment.joint_regression",
    "name": "Joint regression",
    "category": "Environment",
    "summary": {
        "does": (
            "Takes all readings together and asks which one tells "
            "something the others do not."
        ),
        "when": (
            "When readings move together (warm days are dry) and you "
            "want to tell them apart."
        ),
        "gives": (
            "What the environment explains together, and what each "
            "reading adds on its own."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "dormann2013",
            "role": "background",
            "note": (
                "collinear variables share their effect, and a small unique "
                "contribution is not evidence of none"
            ),
        },
        {
            "key": "ebisuzaki1997",
            "role": "method",
            "note": (
                "the significance of a fit to serially correlated series, by random"
                " phases"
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
            "note": "the correction across variables and channels",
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
        "variables": {
            "type": "Table",
            "label": "Variable by variable",
            "description": (
                "One row per channel and variable: what it explains on "
                "its own, beyond the others, and whether that is real."
            ),
        },
        "channels": {
            "type": "Table",
            "label": "Channel by channel",
            "description": (
                "One row per channel: how much the environment explains "
                "together, against chance."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether the environment, all variables together, "
                "explains the activity beyond chance."
            ),
            "answers": {
                "beyond … in k of n channels": (
                    "The environment explains the "
                    "activity beyond chance in k of the"
                    " n channels (0 of n: in none)."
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
                "Which readings to use, separated by commas; empty: every"
                " reading that varies."
            ),
        },
        "lags_h": {
            "type": "str",
            "default": "0, 1, 3, 6",
            "label": "Delays, in hours, separated by commas",
            "description": (
                "The delays, in hours, at which each reading is allowed to act."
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
        "collinear_r2": {
            "type": "float",
            "default": 0.9,
            "min": 0.0,
            "max": 1.0,
            "label": "Collinear when the others predict it at",
            "description": (
                "A reading the others predict this well is flagged: what "
                "it adds cannot be told from theirs."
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

ROWS_PER_COEFFICIENT = 10
"""Fewer complete rows than this per coefficient: the model is not fitted."""


def fit(
    series: Activity,
    readings: pd.DataFrame,
    variables: list[str],
    lags_h: list[float],
    params: dict[str, Any],
    rng: np.random.Generator,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """One channel: the full model, each variable's own share, their nulls."""
    x, names = design(readings, variables, lags_h, series.t, params["max_gap_s"])
    rows = np.isfinite(series.values) & np.all(np.isfinite(x), axis=1)
    n = int(rows.sum())
    channel: dict[str, Any] = {
        "channel": series.channel,
        "rows": n,
        "coefficients": x.shape[1],
        "r2": np.nan,
        "null_r2_p95": np.nan,
        "p": np.nan,
    }
    cells = [
        {
            "channel": series.channel,
            "variable": v,
            "unique_r2": np.nan,
            "partial_r": np.nan,
            "gain": np.nan,
            "collinearity_r2": np.nan,
            "collinear": False,
            "p": np.nan,
        }
        for v in variables
    ]
    if n < ROWS_PER_COEFFICIENT * (x.shape[1] + 1):
        channel["note"] = "too few complete rows for the model"
        return channel, cells
    channel["note"] = ""
    xs = x[rows]
    xs = (xs - xs.mean(axis=0)) / np.where(xs.std(axis=0) > 0, xs.std(axis=0), 1.0)
    y = series.values[rows]
    ys = (y - y.mean()) / (y.std() or 1.0)
    full = basis(xs)
    owned = [
        np.array([k for k, (v, _) in enumerate(names) if v == var]) for var in variables
    ]
    without = [basis(np.delete(xs, cols, axis=1)) for cols in owned]
    copies = [ys]
    for _ in range(params["surrogates"]):
        shuffled = surrogate(series.values, rng)[rows]
        copies.append((shuffled - shuffled.mean()) / (shuffled.std() or 1.0))
    ymat = np.column_stack(copies)
    r2_full = r_squared(full, ymat)
    channel["r2"] = float(r2_full[0])
    if params["surrogates"]:
        channel["p"] = empirical_p(r2_full[0], r2_full[1:])
        channel["null_r2_p95"] = float(np.percentile(r2_full[1:], 95))
    coefficients, *_ = np.linalg.lstsq(
        np.column_stack([np.ones(n), xs]), ys, rcond=None
    )
    for cell, cols, rest in zip(cells, owned, without, strict=True):
        r2_rest = r_squared(rest, ymat)
        unique = r2_full - r2_rest
        gain = float(np.sum(coefficients[1:][cols]))
        partial = unique[0] / (1 - r2_rest[0]) if r2_rest[0] < 1 else np.nan
        own_column = xs[:, cols[np.argmin(np.abs([names[c][1] for c in cols]))]]
        others = basis(np.delete(xs, cols, axis=1))
        cell.update(
            {
                "unique_r2": float(unique[0]),
                "partial_r": float(np.sign(gain) * np.sqrt(max(partial, 0.0))),
                "gain": gain,
                "collinearity_r2": float(r_squared(others, own_column[:, None])[0])
                if others.shape[1]
                else 0.0,
                "p": empirical_p(unique[0], unique[1:])
                if params["surrogates"]
                else np.nan,
            }
        )
        cell["collinear"] = bool(cell["collinearity_r2"] >= params["collinear_r2"])
    return channel, cells


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Fit every channel with every usable variable together."""
    activity: Table = inputs["activity"]
    readings = readings_of(inputs["environment"], params["environment_node"])
    series = activity_of(activity)
    overlap_guard(ctx, readings, series, params["min_overlap"])
    lags_h = lag_list(params["lags_h"])
    variables, _ = usable_variables(
        readings, variables_of(readings, params["variables"]), ctx
    )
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
        f"{tests} unique contributions tested without correcting for their number",
    )
    if len(variables) == 1:
        ctx.log("one variable only: its unique contribution is the whole model")
    rng = np.random.default_rng(ctx.seed)
    channels, cells = [], []
    for k, one in enumerate(series):
        ctx.progress(k / len(series), one.channel)
        ctx.check_cancelled()
        channel, rows = fit(one, readings, variables, lags_h, params, rng)
        channels.append(channel)
        cells.extend(rows)
        if channel["note"]:
            ctx.log(f"{one.channel}: {channel['note']} ({channel['rows']})")
    table = pd.DataFrame(cells)
    by_channel = pd.DataFrame(channels)
    tested = table["p"].notna()
    table["q"] = np.nan
    if tested.any():
        p = table.loc[tested, "p"].to_numpy()
        table.loc[tested, "q"] = benjamini_hochberg(p) if params["fdr"] else p
    table["own_information"] = tested & (table["q"] < params["alpha"])
    by_channel["beyond_null"] = by_channel["p"] < params["alpha"]
    fitted = int(by_channel["p"].notna().sum())
    beyond = int(by_channel["beyond_null"].sum())
    owners = sorted(set(table.loc[table["own_information"], "variable"]))
    collinear = sorted(set(table.loc[table["collinear"], "variable"]))
    outcome = (
        "not tested"
        if fitted == 0
        else f"beyond the autocorrelated null in {beyond} of {fitted} channel(s)"
    )
    verdict = Verdict(
        test="multiple regression with delays against phase-randomised surrogates",
        outcome=outcome,
        statistic=float(by_channel["r2"].max()) if fitted else None,
        p=float(by_channel["p"].min()) if fitted else None,
        caveats=tuple(
            [f"own information: {', '.join(owners) or 'none'}"]
            + ([f"collinear: {', '.join(collinear)}"] if collinear else [])
        ),
        power_checked=True,
        correction="Benjamini-Hochberg" if params["fdr"] and tests > 1 else "",
    )
    paragraphs = [
        say(
            "All the variables together ({variables}), each at delays of {lags} h, "
            "compared with {n} surrogates of the activity: {outcome}.",
            variables=", ".join(variables),
            lags=", ".join(f"{x:g}" for x in lags_h),
            n=params["surrogates"],
            outcome=say("not tested")
            if fitted == 0
            else say(
                "beyond the autocorrelated null in {beyond} of {fitted} channel(s)",
                beyond=beyond,
                fitted=fitted,
            ),
        )
    ]
    for _, row in table[tested].iterrows():
        paragraphs.append(
            say(
                "{channel}, {variable}: unique contribution {unique:.1%}, partial r "
                "{partial:+.2f}, predicted by the others at {collinear:.0%} "
                "(q = {q:.3g}).",
                channel=row["channel"],
                variable=row["variable"],
                unique=row["unique_r2"],
                partial=row["partial_r"],
                collinear=row["collinearity_r2"],
                q=row["q"],
            )
        )
    caveats = []
    if collinear:
        caveats.append(
            say(
                "{names}: predicted by the other variables at {limit:.0%} or more; a "
                "small unique contribution is then expected, and is not evidence of "
                "no effect.",
                names=", ".join(collinear),
                limit=params["collinear_r2"],
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Joint regression on the environment: {label}", label=activity.label),
        subject=activity.label,
        paragraphs=paragraphs,
        numbers=[
            number(
                say("Joint regression: variables with information of their own"),
                say("{names}", names=", ".join(owners) or "-"),
                key=True,
            )
        ],
        caveats=caveats,
        verdict=verdict,
        data={
            "variables": table.replace({np.nan: None}).to_dict("records"),
            "channels": by_channel.replace({np.nan: None}).to_dict("records"),
        },
    )
    ctx.log(f"{outcome}; own information: {', '.join(owners) or 'none'}")
    ctx.headline(
        "Not tested: no channel had enough complete windows"
        if fitted == 0
        else f"The environment explains the activity beyond chance in "
        f"{plain.share(beyond, fitted, 'channel')}"
        + (
            "; "
            + plain.listing(plain.reading(v) for v in owners)
            + " adds information "
            "of its own"
            if owners
            else "; no single variable adds information of its own"
        )
        if beyond
        else "The environment does not explain the activity beyond chance "
        f"({plain.counted(fitted, 'channel')} tested)"
    )
    return {
        "variables": Table.of(table, label=activity.label),
        "channels": Table.of(by_channel, label=activity.label),
        "verdict": verdict,
        "section": section,
    }


def synthetic(seed: int, days: int = 14) -> tuple[Table, Table]:
    """Activity that follows temperature an hour late; humidity only mirrors it."""
    rng = np.random.default_rng(seed)
    step = 600.0
    start = 1_764_547_200.0
    n = int(days * 86400 / step)
    t = start + step / 2 + step * np.arange(n)
    hours = (t - start) / 3600
    weather = 3 * np.convolve(rng.normal(0, 1, n), np.ones(36) / 6, "same")
    temperature = 8 + 4 * np.sin(2 * np.pi * (hours - 9) / 24) + weather
    humidity = (
        80
        - 3 * (temperature - 8)
        + 10 * np.convolve(rng.normal(0, 1, n), np.ones(36) / 6, "same")
    )
    light = np.clip(1000 * np.sin(2 * np.pi * (hours - 6) / 24), 0, None) + rng.normal(
        0, 20, n
    )
    noise = np.zeros(n)
    shocks = rng.normal(0, 1, n)
    for i in range(1, n):
        noise[i] = 0.9 * noise[i - 1] + shocks[i]
    lagged = np.interp(t - 3600, t, temperature)
    values = 0.8 * (lagged - lagged.mean()) / lagged.std() + 0.25 * noise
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
    readings = pd.DataFrame(
        {
            "t": t,
            "temperature_c": np.round(temperature, 2),
            "humidity_pct": np.round(humidity, 1),
            "light_lux": np.round(light, 0),
        }
    )
    return (
        Table.of(activity, {"activity": "µV"}, label="synthetic", step_s=step),
        Table.of(readings, {"t": "s"}, label="synthetic"),
    )


def power(ctx: Context) -> PowerResult:
    """Temperature's own share is found; humidity's borrowed one is not."""
    found = 0
    params = {"max_gap_s": 900.0, "surrogates": 60, "collinear_r2": 0.9}
    variables = ["temperature_c", "humidity_pct", "light_lux"]
    for seed in range(3):
        activity, environment = synthetic(seed)
        _, cells = fit(
            activity_of(activity)[0],
            readings_of(environment),
            variables,
            [0.0, 1.0, 3.0],
            params,
            np.random.default_rng(seed),
        )
        by = {c["variable"]: c for c in cells}
        found += int(
            by["temperature_c"]["p"] < 0.05 and by["temperature_c"]["gain"] > 0
        )
        found += int(by["humidity_pct"]["p"] >= 0.05)
    return ctx.power_result(6, found, minimum=5, detail="own share found, borrowed not")


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two weeks: activity follows temperature; humidity and light only come along."""
    activity, environment = synthetic(1)
    return {"activity": activity, "environment": environment}, {"surrogates": 60}
