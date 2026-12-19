# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Does the rhythm grow stronger when the environment's cycle is wider?

Even when the environment does not explain the activity hour by hour, the
*size* of the rhythm may follow the *size* of the environment's cycle: a
wider daily swing of temperature, a stronger rhythm. The node measures,
window by window (*Window* cycles every *Step* cycles), the amplitude of
the activity at *Period* and the amplitude of *Variable*'s cycle at the
same period, and correlates them (Spearman).

**Two traps the station fell into.** Both amplitudes may grow together
towards summer: two series with a shared trend correlate without any
relation, so with *Remove the trend* each is first freed of its straight
line in time. And overlapping windows are not independent points: the p
value comes from shifting one series against the other by whole windows
(never by less than a window's length, so that no window meets itself),
not from the textbook formula.

**Modulation or broadband effect?** If the coupling is real, the
environment may make the oscillator itself more vigorous (it concerns *the
rhythm*, the component at *Period*), or it may raise the signal's level
of fluctuation at every period (noisier contacts in wide swings, for
instance). The node measures the same correlation with the amplitude at
*Control periods*, where there is no rhythm (by default 0.79 and 1.25
times the period: 19 and 30 hours for 24), taken together: a broadband
effect raises them too, a modulation of the rhythm does not. ``kind`` says
which the data look like: *broadband* whenever the control periods follow
the variable (whatever the rhythm does), *specific to the rhythm* when only
the rhythm does.

What the controls cannot see: a component the environment adds at the
period itself (electrode potentials following the temperature, hour by
hour). That one is phase-locked to the variable: look for it with
*Environmental coupling*, or *Phase anchors* with the variable's peak.

Review of the station's ``amplitude_coupling.py``: the detrending, the
shift null and the control periods are its corrections of its own first
test (a plain Spearman, rho = +0.43 on 46 overlapping windows), made here
for any variable and any period.
"""

from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from mycelia_sdk import Context, PowerResult, Problem, Table, Verdict
from mycelia_sdk import wording as plain
from mycelia_sdk.activity import Activity, series_of
from mycelia_sdk.nulls import empirical_p
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

from ._spectra import component

NODE = {
    "id": "mycelia.rhythms.amplitude_coupling",
    "name": "Amplitude coupling",
    "category": "Rhythms",
    "summary": {
        "does": (
            "Checks whether the rhythm grows when the environment's cycle is wider."
        ),
        "when": (
            "After finding a rhythm, to see whether the conditions drive its size."
        ),
        "gives": "Window by window sizes, and whether they follow each other.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "spearman1904",
            "role": "method",
            "note": (
                "whether the rhythm's amplitude follows the environment's, window "
                "by window"
            ),
        },
        {
            "key": "granger1974",
            "role": "background",
            "note": (
                "two series with a shared trend correlate without any relation: "
                "each is detrended first"
            ),
        },
        {
            "key": "ebisuzaki1997",
            "role": "background",
            "note": (
                "serially correlated series make the textbook p value wrong; here "
                "the null shifts whole windows"
            ),
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": "the p value of the shifted series, counting the observed one",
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
        "environment": {"type": "Table", "label": "Environment"},
    },
    "outputs": {
        "windows": {
            "type": "Table",
            "label": "Window by window",
            "description": (
                "One row per window: the rhythm's size and the environment's swing."
            ),
        },
        "channels": {
            "type": "Table",
            "label": "Channel by channel",
            "description": (
                "One row per channel: how closely the two follow each "
                "other, at the rhythm and at control periods."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether the rhythm grows when the environment's cycle is wider."
            ),
            "answers": {
                "amplitudes coupled in k of n channels": (
                    "The rhythm grows with the "
                    "environment's swing in k of the n "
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
        "variable": {
            "type": "str",
            "default": "temperature_c",
            "label": "Variable",
            "description": (
                "The reading whose daily swing to compare, by column name."
            ),
        },
        "window_cycles": {
            "type": "int",
            "default": 10,
            "min": 2,
            "label": "Window (cycles)",
            "description": "How many cycles each window holds.",
        },
        "step_cycles": {
            "type": "int",
            "default": 5,
            "min": 1,
            "label": "Step (cycles)",
            "description": "How many cycles one window starts after the previous.",
        },
        "control_periods_h": {
            "type": "str",
            "default": "",
            "label": "Control periods, in hours (empty: 0.79 and 1.25 periods)",
            "description": (
                "Periods to test as controls, in hours; empty: 0.79 and "
                "1.25 times the period."
            ),
        },
        "detrend": {
            "type": "bool",
            "default": True,
            "label": "Remove the trend",
            "description": "Remove the slow trend of both sizes first.",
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
    },
    "guardrails": ["rhythm.cycles", "segments.declared"],
    "power_check": "power",
    "example": "example",
}


def readings(
    environment: Table, variable: str, node: int
) -> tuple[np.ndarray, np.ndarray]:
    """The variable's readings of one environmental node, sorted by time.

    Raises:
        ValueError: If the variable is missing, or several nodes need a choice.
    """
    frame = environment.data.to_pandas()
    if variable not in frame or "t" not in frame:
        raise Problem(
            f"The environment has no {variable}.",
            why="It has "
            f"{', '.join(c for c in frame.columns if c not in ('t', 'node'))}.",
            fix="Choose one of those in Variable.",
        )
    if "node" in frame and frame["node"].nunique() > 1:
        if node == 0:
            raise Problem(
                "The environment holds the readings of several sensors.",
                why="Two sensors are never averaged: their calibrations differ.",
                fix="Choose one in Environment node.",
            )
        frame = frame[frame["node"] == node]
    frame = frame[["t", variable]].dropna().sort_values("t")
    return frame["t"].to_numpy(float), frame[variable].to_numpy(float)


def controls_of(text: str, period_h: float) -> list[float]:
    """Control periods from the parameter, or 0.79 and 1.25 times the period."""
    if not text.strip():
        return [round(0.79 * period_h, 6), round(1.25 * period_h, 6)]
    try:
        return [float(x) for x in text.replace(";", ",").split(",") if x.strip()]
    except ValueError:
        raise Problem(
            f"The control periods '{text}' are not numbers.",
            why="They are periods in hours, separated by commas.",
            fix="Write them like 12, 8, or leave the field empty.",
        ) from None


def beside(t: np.ndarray, y: np.ndarray, period_s: float, control_s: float) -> float:
    """The amplitude at a control period, fitted together with the rhythm.

    Fitted alone, the control would pick up the rhythm's leakage (over a
    window of a few cycles, two periods are never quite orthogonal), and a
    stronger rhythm would look like a broadband rise.
    """
    columns = [np.ones(len(t))]
    for period in (period_s, control_s):
        omega = 2 * np.pi / period
        columns.extend([np.cos(omega * t), np.sin(omega * t)])
    coefficients, *_ = np.linalg.lstsq(np.column_stack(columns), y, rcond=None)
    return float(np.hypot(coefficients[3], coefficients[4]))


def windows_of(
    series: Activity,
    times: np.ndarray,
    values: np.ndarray,
    period_s: float,
    controls_s: list[float],
    params: dict[str, Any],
) -> pd.DataFrame:
    """Amplitudes of the activity and of the variable, window by window."""
    known = np.isfinite(series.values)
    t, y = series.t[known], series.values[known]
    length = params["window_cycles"] * period_s
    step = params["step_cycles"] * period_s
    spacing = float(np.median(np.diff(times))) if len(times) > 1 else np.inf
    rows = []
    start = float(t[0]) if len(t) else 0.0
    while len(t) and start + length <= t[-1] + series.step:
        inside = (t >= start) & (t < start + length)
        env = (times >= start) & (times < start + length)
        if (
            inside.sum() >= 0.5 * length / series.step
            and env.sum() >= 0.5 * length / spacing
        ):
            row = {
                "channel": series.channel,
                "t_start": start,
                "t_end": start + length,
                "amplitude": component(t[inside] - start, y[inside], period_s)[0],
                "environment_amplitude": component(
                    times[env] - start, values[env], period_s
                )[0],
            }
            for k, control in enumerate(controls_s):
                row[f"control_{k}"] = beside(
                    t[inside] - start, y[inside], period_s, control
                )
            rows.append(row)
        start += step
    return pd.DataFrame(rows)


def detrended(t: np.ndarray, x: np.ndarray) -> np.ndarray:
    """``x`` less its straight line in time."""
    if len(x) < 3:
        return x
    slope, intercept = np.polyfit(t - t[0], x, 1)
    return np.asarray(x - (intercept + slope * (t - t[0])))


def shifted_rho(a: np.ndarray, b: np.ndarray, least: int) -> tuple[float, float]:
    """Spearman's rho, and its p against b shifted by at least ``least`` windows."""
    rho = float(stats.spearmanr(a, b)[0])
    n = len(a)
    shifts = range(least, n - least + 1)
    null = [abs(float(stats.spearmanr(a, np.roll(b, k))[0])) for k in shifts]
    if not null:
        return rho, float("nan")
    return rho, empirical_p(abs(rho), np.asarray(null))


def couple(
    series: Activity,
    times: np.ndarray,
    values: np.ndarray,
    params: dict[str, Any],
) -> tuple[dict[str, Any], pd.DataFrame]:
    """One channel: the coupling at the period and at the control periods."""
    period_s = params["period_h"] * 3600
    controls = controls_of(params["control_periods_h"], params["period_h"])
    windows = windows_of(
        series, times, values, period_s, [c * 3600 for c in controls], params
    )
    least = int(np.ceil(params["window_cycles"] / params["step_cycles"]))
    cell: dict[str, Any] = {
        "channel": series.channel,
        "windows": len(windows),
        "independent_windows": len(windows) // max(least, 1),
        "rho": np.nan,
        "p": np.nan,
        "coupled": False,
        "control_rho": np.nan,
        "control_p": np.nan,
        "kind": "",
    }
    if len(windows) < 2 * least + 4:
        cell["kind"] = "too few windows"
        return cell, windows
    middle = ((windows["t_start"] + windows["t_end"]) / 2).to_numpy()
    a = windows["amplitude"].to_numpy()
    b = windows["environment_amplitude"].to_numpy()
    if params["detrend"]:
        a, b = detrended(middle, a), detrended(middle, b)
    rho, p = shifted_rho(a, b, least)
    cell.update({"rho": rho, "p": p, "coupled": bool(p < params["alpha"])})
    # the control periods together: one amplitude at a single period, in a
    # window of a few cycles, scatters too much to be read alone
    c = windows[[f"control_{k}" for k in range(len(controls))]].mean(axis=1).to_numpy()
    if params["detrend"]:
        c = detrended(middle, c)
    control_rho, control_p = shifted_rho(c, b, least)
    cell.update({"control_rho": control_rho, "control_p": control_p})
    broadband = control_p < params["alpha"] and control_rho > 0
    if broadband:
        cell["kind"] = "broadband: also at the control periods"
    elif cell["coupled"]:
        cell["kind"] = "specific to the rhythm"
    return cell, windows


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Correlate the rhythm's amplitude with the environment's, window by window."""
    series = series_of(
        inputs.get("activity"), inputs.get("recordings"), inputs.get("recording")
    )
    variable = params["variable"].strip()
    times, values = readings(
        inputs["environment"], variable, params["environment_node"]
    )
    period_s = params["period_h"] * 3600
    cells, frames = [], []
    for k, one in enumerate(series):
        ctx.progress(k / len(series), one.channel)
        spanned = one.span_s / period_s
        ctx.guard(
            "rhythm.cycles",
            spanned >= 4 * params["window_cycles"],
            f"{one.channel} spans {spanned:.1f} cycles: fewer than four independent "
            f"windows of {params['window_cycles']} cycles to correlate",
        )
        cell, windows = couple(one, times, values, params)
        cells.append(cell)
        frames.append(windows)
    table = pd.DataFrame(cells)
    tested = table["p"].notna()
    found, judged = int(table["coupled"].sum()), int(tested.sum())
    specific = int((table["kind"] == "specific to the rhythm").sum())
    outcome = (
        "not tested"
        if judged == 0
        else f"amplitudes coupled in {found} of {judged} channel(s), {specific} "
        "specific to the rhythm"
    )
    verdict = Verdict(
        test="Spearman of detrended amplitudes, against shifts of whole windows, "
        "with control periods",
        outcome=outcome,
        statistic=float(table.loc[tested, "rho"].abs().max()) if judged else None,
        p=float(table.loc[tested, "p"].min()) if judged else None,
        caveats=tuple(
            f"{r['channel']}: {r['kind']}"
            for _, r in table[table["coupled"]].iterrows()
            if r["kind"].startswith("broadband")
        ),
        power_checked=True,
        correction="",
    )
    paragraphs = [
        say(
            "The amplitude of the rhythm at {period:g} h against that of {variable}'s "
            "cycle, window by window ({cycles} cycles), each freed of its trend: "
            "{outcome}.",
            period=params["period_h"],
            variable=variable,
            cycles=params["window_cycles"],
            outcome=say("not tested")
            if judged == 0
            else say(
                "amplitudes coupled in {found} of {judged} channel(s), {specific} "
                "specific to the rhythm",
                found=found,
                judged=judged,
                specific=specific,
            ),
        )
    ]
    for _, row in table[tested].iterrows():
        paragraphs.append(
            say(
                "{channel}: rho = {rho:+.2f} (p = {p:.3g}, from shifts of whole "
                "windows); at the control periods rho = {control:+.2f} (p = "
                "{control_p:.3g}).",
                channel=row["channel"],
                rho=row["rho"],
                p=row["p"],
                control=row["control_rho"],
                control_p=row["control_p"],
            )
        )
    label = series[0].channel if len(series) == 1 else f"{len(series)} channels"
    section = report_section(
        ctx,
        NODE,
        params,
        say(
            "Amplitude coupling with {variable}: {label}",
            variable=variable,
            label=label,
        ),
        subject=", ".join(s.channel for s in series),
        paragraphs=paragraphs,
        numbers=[
            number(
                say(
                    "Channels whose rhythm follows {variable}'s cycle",
                    variable=variable,
                ),
                say("{found} of {judged}", found=found, judged=judged),
                key=True,
            )
        ],
        verdict=verdict,
        data={"channels": table.replace({np.nan: None}).to_dict("records")},
    )
    ctx.log(outcome)
    rhythm = f"the {plain.duration(params['period_h'] * 3600)} rhythm"
    swing = plain.reading(str(params["variable"]))
    ctx.headline(
        "Not tested: too few windows"
        if judged == 0
        else f"{rhythm.capitalize()} grows with the swing of {swing} in "
        f"{plain.share(found, judged, 'channel')}"
        + (
            "; the rhythm alone, not the whole signal"
            if specific == found
            else f"; the rhythm alone in {specific} of them"
            if specific
            else "; but the whole signal grows too, not the rhythm alone"
        )
        if found
        else f"{rhythm.capitalize()} does not grow with the swing of {swing} "
        f"({plain.counted(judged, 'channel')})"
    )
    windows_frame = (
        pd.concat([f for f in frames if len(f)], ignore_index=True)
        if any(len(f) for f in frames)
        else pd.DataFrame(columns=["channel", "t_start", "t_end", "amplitude"])
    )
    return {
        "windows": Table.of(windows_frame, {"t_start": "s", "t_end": "s"}, label=label),
        "channels": Table.of(table, label=label),
        "verdict": verdict,
        "section": section,
    }


def synthetic(kind: str, seed: int, days: int = 240) -> tuple[Table, Table]:
    """Activity and temperature every 10 minutes over months.

    The daily swing of temperature wanders and grows towards summer.
    ``modulated``: the rhythm's amplitude follows the swing; ``contaminated``:
    the swing raises broadband noise over a weak rhythm; ``independent``:
    the rhythm's amplitude wanders on its own, with the same seasonal growth.
    """
    rng = np.random.default_rng(seed)
    step = 600.0
    n = int(days * 86400 / step)
    t = 1_767_225_600.0 + step / 2 + step * np.arange(n)
    day = ((t - t[0]) // 86400).astype(int)
    season = np.linspace(0, 1, days)
    swing_daily = (
        3
        + 3 * season
        + np.convolve(rng.normal(0, 1.5, days + 20), np.ones(10) / 3, "same")[10:-10]
    )
    swing_daily = np.clip(swing_daily, 0.5, None)
    hours = (t - t[0]) / 3600
    temperature = 10 + swing_daily[day] * np.sin(2 * np.pi * (hours - 9) / 24)
    own_daily = (
        1
        + 0.5 * season
        + np.convolve(rng.normal(0, 0.4, days + 20), np.ones(10) / 3, "same")[10:-10]
    )
    if kind == "modulated":
        amplitude = 0.4 * swing_daily[day]
    else:
        amplitude = np.clip(own_daily, 0.2, None)[day]
    noise = np.zeros(n)
    shocks = rng.normal(0, 1, n)
    for i in range(1, n):
        noise[i] = 0.8 * noise[i - 1] + shocks[i]
    if kind == "contaminated":
        noise = noise * (0.1 + 0.8 * swing_daily[day])
        amplitude = amplitude * 0.3
    values = noise + amplitude * np.cos(2 * np.pi * (hours - 15) / 24)
    activity = pd.DataFrame(
        {"t": t, "activity": values, "segment": 0, "channel": "channel"}
    )
    readings_ = pd.DataFrame({"t": t[::6], "temperature_c": temperature[::6]})
    return (
        Table.of(activity, {"activity": "µV"}, label=f"synthetic {kind}", step_s=step),
        Table.of(readings_, {"t": "s", "temperature_c": "°C"}, label="synthetic"),
    )


def power(ctx: Context) -> PowerResult:
    """Modulation is called specific, broadband noise broadband, the rest nothing."""
    params = {
        "period_h": 24.0,
        "window_cycles": 10,
        "step_cycles": 5,
        "control_periods_h": "",
        "detrend": True,
        "alpha": 0.05,
    }
    expected = {
        "modulated": "specific to the rhythm",
        "contaminated": "broadband: also at the control periods",
        "independent": "",
    }
    found = 0
    for seed in range(3):
        for kind, answer in expected.items():
            activity, environment = synthetic(kind, seed)
            times, values = readings(environment, "temperature_c", 0)
            cell, _ = couple(series_of(activity)[0], times, values, params)
            found += int(cell["kind"] == answer)
    return ctx.power_result(
        9, found, minimum=7, detail="modulation and broadband told apart"
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Eight months: the rhythm grows with the daily swing of temperature."""
    activity, environment = synthetic("modulated", 1)
    return {"activity": activity, "environment": environment}, {}
