# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Take away from the activity what the environment explains, and keep the rest.

Out of doors, and in any room that is not climate-controlled, the
environment moves with the day: a rhythm of the activity may be the
organism's, or the temperature acting on the electrodes (half-cell
potentials change by hundreds of microvolts per degree). This node fits
the activity of each channel (from *Activity index*) with the variables in
*Variables*, each at the delays in *Delays* (hours; 0 is the same instant),
and hands on the **residual**: the activity with that part taken away, its
level kept, in the same format, so that any later node (a rhythm test, a
coupling with another variable) can ask whether something survives.

Alongside, the share of each channel's variance the environment explained
(``r2``), and the part removed, window by window (column ``removed`` of
the output). When the environment explains most of the activity (*Most
explained*), the node warns: what remains is small, and should be read
with care.

Two cautions, said in the report:

* the fit takes away **everything that moves with the variables**,
  including a part of the activity that may be the organism's own and
  merely coincide with them: what survives is not the environment, but
  what is removed is not proven to be the environment either;
* windows where a variable is missing at any delay cannot be cleaned, and
  are left empty, never filled.

A variable that does not vary is left out (guardrail
``environment.saturated``). With no test of its own, the node needs no
null: it describes. *Joint regression* says whether the environment
explains more than chance.

Review of the station's ``thermal_confound_test.py`` (its decisive test):
there the activity was regressed on the temperature at the single delay
of strongest correlation; here on any variables at several delays, which
represent a response with inertia, and the residual is handed on instead
of being tested in the same script.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Problem, Table
from mycelia_sdk import wording as plain
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

from ._shared import (
    activity_of,
    design,
    lag_list,
    overlap_guard,
    readings_of,
    usable_variables,
    variables_of,
)

NODE = {
    "id": "mycelia.environment.remove_environment",
    "name": "Remove environment",
    "category": "Environment",
    "summary": {
        "does": "Takes away from the activity the part the environment explains.",
        "when": (
            "When you want to study what the organism does beyond "
            "following the conditions."
        ),
        "gives": (
            "The activity without that part, in the same form, and how much was taken."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "dormann2013",
            "role": "background",
            "note": (
                "variables that move together: what the fit removes is not proven "
                "to be the environment's"
            ),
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
        "activity": {
            "type": "Table",
            "label": "Activity without the environment",
            "description": (
                "The activity with the environment's part taken away, in "
                "the same form, ready for any node that takes activity."
            ),
        },
        "channels": {
            "type": "Table",
            "label": "Channel by channel",
            "description": (
                "One row per channel: the share the environment "
                "explained, the windows lost."
            ),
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
            "default": "temperature_c",
            "label": "Variables, separated by commas",
            "description": (
                "Which readings to remove the effect of, separated by commas."
            ),
        },
        "lags_h": {
            "type": "str",
            "default": "0, 1, 2, 3, 4, 6",
            "label": "Delays, in hours, separated by commas",
            "description": (
                "The delays, in hours, at which each reading is allowed to act."
            ),
        },
        "most_explained": {
            "type": "float",
            "default": 0.9,
            "min": 0.0,
            "max": 1.0,
            "label": "Most explained",
            "description": (
                "If the environment explains more than this share, the "
                "node warns: little of the activity would be left."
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
    "guardrails": ["environment.overlap", "environment.saturated"],
    "example": "example",
}

ROWS_PER_COEFFICIENT = 10
"""Fewer complete rows than this per coefficient: the channel is not cleaned."""


def clean(
    values: np.ndarray, x: np.ndarray
) -> tuple[np.ndarray, np.ndarray, float, int]:
    """Residual (level kept), removed part, R², rows used."""
    rows = np.isfinite(values) & np.all(np.isfinite(x), axis=1)
    n = int(rows.sum())
    residual = np.full(len(values), np.nan)
    removed = np.full(len(values), np.nan)
    if n < ROWS_PER_COEFFICIENT * (x.shape[1] + 1):
        return residual, removed, float("nan"), n
    xs = x[rows] - x[rows].mean(axis=0)
    y = values[rows]
    coefficients, *_ = np.linalg.lstsq(np.column_stack([np.ones(n), xs]), y, rcond=None)
    part = xs @ coefficients[1:]
    residual[rows] = y - part
    removed[rows] = part
    total = float(np.sum((y - y.mean()) ** 2))
    r2 = float(1 - np.sum((y - coefficients[0] - part) ** 2) / total) if total else 0.0
    return residual, removed, r2, n


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Fit every channel on the variables and hand on the residual."""
    activity: Table = inputs["activity"]
    readings = readings_of(inputs["environment"], params["environment_node"])
    series = activity_of(activity)
    overlap_guard(ctx, readings, series, params["min_overlap"])
    lags_h = lag_list(params["lags_h"])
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
    original = activity.data.to_pandas()
    if "channel" not in original:
        original["channel"] = series[0].channel
    pieces, rows = [], []
    for k, one in enumerate(series):
        ctx.progress(k / len(series), one.channel)
        x, _ = design(readings, variables, lags_h, one.t, params["max_gap_s"])
        residual, removed, r2, n = clean(one.values, x)
        before = int(np.isfinite(one.values).sum())
        lost = before - int(np.isfinite(residual).sum())
        rows.append(
            {
                "channel": one.channel,
                "r2": r2,
                "rows": n,
                "windows_lost": lost if np.isfinite(r2) else before,
            }
        )
        if not np.isfinite(r2):
            ctx.log(f"{one.channel}: too few complete windows ({n}); left empty")
        elif lost:
            ctx.log(f"{one.channel}: {lost} windows had no reading at some delay")
        if np.isfinite(r2) and r2 >= params["most_explained"]:
            ctx.warn(
                "environment.explains_most",
                f"{one.channel}: the environment explains {r2:.0%} of the activity; "
                "what remains is small and should be read with care",
            )
        mine = original[original["channel"].astype(str) == one.channel].copy()
        position = np.rint((mine["t"].to_numpy(float) - one.t[0]) / one.step).astype(
            int
        )
        mine["activity"] = residual[position]
        mine["removed"] = removed[position]
        mine.loc[~np.isfinite(mine["activity"]), "segment"] = -1
        pieces.append(mine)
    out = pd.concat(pieces, ignore_index=True)
    table = pd.DataFrame(rows)
    unit = activity.units.get("activity", "")
    section = report_section(
        ctx,
        NODE,
        params,
        say("Environment removed from the activity: {label}", label=activity.label),
        subject=activity.label,
        paragraphs=[
            say(
                "The part of the activity that follows {variables} (delays of {lags} "
                "h) was taken away; the environment explained {low:.0%} to "
                "{high:.0%} of the variance of the channels.",
                variables=", ".join(variables),
                lags=", ".join(f"{x:g}" for x in lags_h),
                low=float(table["r2"].min()) if table["r2"].notna().any() else 0.0,
                high=float(table["r2"].max()) if table["r2"].notna().any() else 0.0,
            )
        ],
        numbers=[
            number(
                say("Variance explained by the environment"),
                say(
                    "{share:.0%} (median of the channels)",
                    share=float(table["r2"].median())
                    if table["r2"].notna().any()
                    else 0.0,
                ),
            )
        ],
        caveats=[
            say(
                "Everything that moves with the variables is taken away, including "
                "any activity of the organism's own that coincides with them: what "
                "survives is not the environment, but what was removed is not proven "
                "to be the environment."
            )
        ],
        data={"channels": table.replace({np.nan: None}).to_dict("records")},
    )
    shares = table["r2"].dropna()
    ctx.headline(
        "The environment's share removed from "
        f"{plain.counted(len(shares), 'channel')}: "
        f"it accounted for {plain.percent(shares.median())} of the activity"
        + (" (median)" if len(shares) > 1 else "")
        if len(shares)
        else "Nothing removed: too few windows with both activity and readings"
    )
    return {
        "activity": Table.of(
            out,
            {**activity.units, "removed": unit},
            **{**activity.meta, "environment_removed": variables, "lags_h": lags_h},
        ),
        "channels": Table.of(table, label=activity.label),
        "section": section,
    }


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two weeks: a 15-hour rhythm of its own, and temperature two hours late."""
    rng = np.random.default_rng(2)
    step = 600.0
    start = 1_764_547_200.0
    n = int(14 * 86400 / step)
    t = start + step / 2 + step * np.arange(n)
    hours = (t - start) / 3600
    weather = 3 * np.convolve(rng.normal(0, 1, n), np.ones(36) / 6, "same")
    temperature = 8 + 4 * np.sin(2 * np.pi * (hours - 9) / 24) + weather
    own = 0.8 * np.sin(2 * np.pi * (hours - 5) / 15)
    values = (
        10 + 0.15 * np.interp(t - 7200, t, temperature) + own + rng.normal(0, 0.1, n)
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
    readings = pd.DataFrame({"t": t, "temperature_c": np.round(temperature, 2)})
    return {
        "activity": Table.of(
            activity, {"activity": "µV"}, label="example", step_s=step
        ),
        "environment": Table.of(readings, {"t": "s"}, label="example"),
    }, {}
