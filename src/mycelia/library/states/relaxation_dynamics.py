# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""How the state moves: its equilibrium, how fast it returns, how hard it is pushed.

The simplest process with a memory is the Ornstein-Uhlenbeck process,
dx = -theta (x - mu) dt + sigma dW: a level μ the system tends towards, a strength θ
with which it is pulled back after a deviation (its **relaxation time**
τ = 1/θ, the system's own time scale), and random pushes of intensity sigma.
It is the continuous counterpart of a chain of discrete states, and the
right description when the states form a continuum (*State classes* says
when). The node estimates the three for each channel of an activity
(the *State index*, an *Activity index*, any such series).

**The trap of the obvious estimate.** Regressing each value on the one
before gives exp(-θ dt), but noise of measurement lowers the correlation
between neighbours and makes the system look far stiffer than it is. The
node fits instead the whole autocorrelation, r(k) = A exp(-k dt/τ) for
k ≥ 1, where A < 1 is the share of variance that is the process and not
the noise: the two are separated. The naive estimate is reported beside
it, to show how much the noise would have misled.

**Is one process enough?** An Ornstein-Uhlenbeck process has a purely
exponential autocorrelation. The node also fits two exponentials, and
says *two time scales* when they fit clearly better (Akaike's criterion
lower by more than 10 and the misfit at least halved, since the lags of an
autocorrelation are not independent; time scales at least three apart,
each carrying a tenth of the variance or more); and
*a plateau* when the autocorrelation stops falling (a rhythm, or a drift,
that a single relaxation cannot hold). Then the three numbers are reported
with that warning, not as a description.

**By condition.** With *Compare* the parameters are estimated separately
for stretches of time (*Periods*) or for bands of an environmental
*Variable* (does the system grow stiffer when warm? more agitated?), each
with an interval from resampling blocks of the series; the autocorrelation
of a band uses only pairs of windows both in it.

Correlations are computed over pairs of windows present and in the same
segment, never across a gap. A lag counts only with 30 pairs or more, and lags
are fitted up to half the windows at most: a group without enough pairs is
*not estimated*.

Review of the station's ``ou_dynamics.py``: the same model, the same fit
of the autocorrelation with the noise share, the same adequacy check.
Added: the second time scale fitted rather than read, intervals by block
resampling, and comparison by any variable.
"""

from typing import Any

import numpy as np
import pandas as pd
from scipy import optimize

from mycelia_sdk import Context, Problem, Table
from mycelia_sdk import wording as plain
from mycelia_sdk.activity import Activity, series_of
from mycelia_sdk.report import say
from mycelia_sdk.report import section as report_section

NODE = {
    "id": "mycelia.states.relaxation_dynamics",
    "name": "Relaxation dynamics",
    "category": "States",
    "summary": {
        "does": (
            "Measures how the state moves: its level, how fast it "
            "returns, how hard it is pushed."
        ),
        "when": (
            "To describe the dynamics, or compare them between periods or conditions."
        ),
        "gives": (
            "Level, return time and push per channel, and the fitted correlation."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "uhlenbeck1930",
            "role": "method",
            "note": (
                "the Ornstein-Uhlenbeck process: a level, a pull back and random pushes"
            ),
        },
        {
            "key": "akaike1974",
            "role": "method",
            "note": "whether two time scales fit clearly better than one",
        },
        {
            "key": "kunsch1989",
            "role": "method",
            "note": "the intervals by resampling blocks of the series",
        },
    ],
    "inputs": {
        "activity": {
            "type": "Table",
            "label": "Activity (or index)",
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
        "environment": {
            "type": "Table",
            "label": "Environment",
            "optional": True,
            "description": (
                "Readings of the surroundings, as Load environment gives "
                "them; optional, to set the result beside the conditions."
            ),
        },
    },
    "outputs": {
        "parameters": {
            "type": "Table",
            "label": "Parameters",
            "description": (
                "One row per channel and group: the level, how fast it "
                "returns, how hard it is pushed."
            ),
        },
        "autocorrelation": {
            "type": "Table",
            "label": "Autocorrelation",
            "description": "The correlation at each delay, with the fitted curve.",
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "max_lag_h": {
            "type": "float",
            "default": 24.0,
            "min": 0.001,
            "unit": "h",
            "label": "Longest lag fitted",
            "description": "The longest delay fitted.",
        },
        "compare": {
            "type": "choice",
            "default": "none",
            "choices": ["none", "periods", "variable"],
            "label": "Compare",
            "description": (
                "Compare nothing, consecutive periods, or bands of a reading."
            ),
        },
        "periods": {
            "type": "int",
            "default": 3,
            "min": 2,
            "max": 20,
            "label": "Periods",
            "description": "Into how many consecutive periods the recording is cut.",
        },
        "variable": {
            "type": "str",
            "default": "temperature_c",
            "label": "Variable",
            "description": "The reading whose bands to compare.",
        },
        "bands": {
            "type": "int",
            "default": 3,
            "min": 2,
            "max": 8,
            "label": "Bands of the variable",
            "description": (
                "Into how many bands of the reading the windows are sorted."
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
    },
    "guardrails": ["segments.declared"],
    "example": "example",
}

LEAST_PAIRS = 30
"""Pairs a lag needs to count."""
NOT_ESTIMATED = "not estimated: too few pairs of windows"


def autocorrelation(
    series: Activity, lags: int, member: np.ndarray | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """r(k) for k = 0..lags over pairs present, in one segment, and both members."""
    x = series.values
    good = np.isfinite(x) & (series.segment >= 0)
    if member is not None:
        good &= member
    values = x[good]
    if len(values) < 3:
        return np.full(lags + 1, np.nan), np.zeros(lags + 1, dtype=int)
    mean, var = float(values.mean()), float(values.var())
    r = np.full(lags + 1, np.nan)
    counts = np.zeros(lags + 1, dtype=int)
    # a lag as long as the series has no pairs: it stays NaN
    for k in range(min(lags, len(x) - 1) + 1):
        both = (
            good[: len(x) - k]
            & good[k:]
            & (series.segment[: len(x) - k] == series.segment[k:])
        )
        counts[k] = int(both.sum())
        if counts[k] >= LEAST_PAIRS and var > 0:
            r[k] = float(
                np.mean((x[: len(x) - k][both] - mean) * (x[k:][both] - mean)) / var
            )
    return r, counts


def fit_one(r: np.ndarray, step: float) -> dict[str, float]:
    """One exponential (with the noise share A) and two, by least squares, with AIC."""
    k = np.arange(1, len(r))
    y = r[1:]
    keep = np.isfinite(y)
    k, y = k[keep], y[keep]
    out = {
        "A": np.nan,
        "tau_s": np.nan,
        "A1": np.nan,
        "tau1_s": np.nan,
        "A2": np.nan,
        "tau2_s": np.nan,
        "aic_one": np.nan,
        "aic_two": np.nan,
        "sse_one": np.nan,
        "sse_two": np.nan,
    }
    if len(k) < 5:
        return out
    lag = k * step

    def one(t: np.ndarray, a: float, tau: float) -> np.ndarray:
        return a * np.exp(-t / tau)

    def two(
        t: np.ndarray, a1: float, tau1: float, a2: float, tau2: float
    ) -> np.ndarray:
        return a1 * np.exp(-t / tau1) + a2 * np.exp(-t / tau2)

    span = float(lag[-1])
    guess = float(lag[np.argmin(np.abs(y - y[0] / np.e))]) if y[0] > 0 else span / 4
    try:
        (a, tau), _ = optimize.curve_fit(
            one,
            lag,
            y,
            p0=[max(y[0], 0.05), max(guess, step)],
            bounds=([0, step / 10], [1.5, 100 * span]),
            maxfev=5000,
        )
        sse = float(np.sum((one(lag, a, tau) - y) ** 2))
        out.update(
            {
                "A": float(a),
                "tau_s": float(tau),
                "sse_one": sse,
                "aic_one": len(y) * np.log(max(sse, 1e-300) / len(y)) + 4,
            }
        )
    except (RuntimeError, ValueError):
        return out
    try:
        (a1, t1, a2, t2), _ = optimize.curve_fit(
            two,
            lag,
            y,
            p0=[a * 0.6, tau / 3, a * 0.4, tau * 3],
            bounds=([0, step / 10, 0, step / 10], [1.5, 100 * span, 1.5, 100 * span]),
            maxfev=10000,
        )
        if t1 > t2:
            a1, t1, a2, t2 = a2, t2, a1, t1
        sse2 = float(np.sum((two(lag, a1, t1, a2, t2) - y) ** 2))
        out.update(
            {
                "A1": float(a1),
                "tau1_s": float(t1),
                "A2": float(a2),
                "tau2_s": float(t2),
                "sse_two": sse2,
                "aic_two": len(y) * np.log(max(sse2, 1e-300) / len(y)) + 8,
            }
        )
    except (RuntimeError, ValueError):
        pass
    return out


def adequacy(r: np.ndarray, fit: dict[str, float]) -> str:
    """One relaxation, two time scales, a plateau, or too few windows."""
    if not np.isfinite(fit["tau_s"]):
        return NOT_ESTIMATED
    tail = r[len(r) * 3 // 4 :]
    tail = tail[np.isfinite(tail)]
    first = r[1] if len(r) > 1 and np.isfinite(r[1]) else np.nan
    if len(tail) and np.isfinite(first) and np.mean(tail) > max(0.1, 0.3 * first):
        return "a plateau: a slower process (a rhythm or a drift) remains"
    # the lags of an autocorrelation are not independent, so Akaike's
    # criterion alone flatters the richer model: two scales must also halve
    # the misfit, with both parts of weight
    if (
        np.isfinite(fit["aic_two"])
        and fit["aic_one"] - fit["aic_two"] > 10
        and fit["sse_two"] < 0.5 * fit["sse_one"]
        and fit["tau2_s"] > 3 * fit["tau1_s"]
        and min(fit["A1"], fit["A2"]) > 0.1
    ):
        return "two time scales"
    return "one relaxation"


def estimate(
    series: Activity, lags: int, member: np.ndarray | None = None
) -> tuple[dict[str, Any], np.ndarray]:
    """The parameters of one series (or of its members), and its autocorrelation."""
    r, _ = autocorrelation(series, lags, member)
    fit = fit_one(r, series.step)
    good = np.isfinite(series.values) & (series.segment >= 0)
    if member is not None:
        good &= member
    values = series.values[good]
    variance = float(values.var()) if len(values) else np.nan
    tau = fit["tau_s"]
    row: dict[str, Any] = {
        "windows": int(good.sum()),
        "mu": float(values.mean()) if len(values) else np.nan,
        "tau_h": tau / 3600 if np.isfinite(tau) else np.nan,
        "theta_per_h": 3600 / tau if np.isfinite(tau) and tau > 0 else np.nan,
        "sigma_per_sqrt_h": float(np.sqrt(2 * fit["A"] * variance / (tau / 3600)))
        if np.isfinite(tau) and tau > 0 and np.isfinite(fit["A"])
        else np.nan,
        "signal_share": fit["A"],
        "naive_tau_h": float(-series.step / np.log(r[1]) / 3600)
        if len(r) > 1 and np.isfinite(r[1]) and 0 < r[1] < 1
        else np.nan,
        "tau_fast_h": fit["tau1_s"] / 3600,
        "tau_slow_h": fit["tau2_s"] / 3600,
        "model": adequacy(r, fit),
    }
    return row, r


def blocks_of(series: Activity, length: int) -> list[np.ndarray]:
    """Pieces cut into blocks of ``length`` windows: the units to resample."""
    out: list[np.ndarray] = []
    for piece in series.pieces():
        out.extend(piece[k : k + length] for k in range(0, len(piece), length))
    return [b for b in out if len(b) >= 4]


def interval(
    series: Activity,
    lags: int,
    member: np.ndarray | None,
    times: int,
    rng: np.random.Generator,
) -> tuple[float, float]:
    """A 90% interval of τ (hours) from resampling blocks of the series."""
    if times == 0:
        return np.nan, np.nan
    units = blocks_of(series, max(4 * lags, 20))
    if len(units) < 4:
        return np.nan, np.nan
    found = []
    for _ in range(times):
        picked = [units[i] for i in rng.integers(0, len(units), len(units))]
        values = np.concatenate([series.values[u] for u in picked])
        segment = np.concatenate([np.full(len(u), j) for j, u in enumerate(picked)])
        mine = (
            np.concatenate([member[u] for u in picked]) if member is not None else None
        )
        copy = Activity(
            series.channel,
            np.arange(len(values)) * series.step,
            values,
            segment,
            series.step,
        )
        tau = fit_one(autocorrelation(copy, lags, mine)[0], series.step)["tau_s"]
        if np.isfinite(tau):
            found.append(tau / 3600)
    if len(found) < times // 2:
        return np.nan, np.nan
    low, high = np.percentile(found, [5, 95])
    return float(low), float(high)


def groups_of(
    series: Activity, params: dict[str, Any], environment: Table | None
) -> list[tuple[str, np.ndarray | None]]:
    """The members of each group compared: all, periods of time, or bands."""
    if params["compare"] == "none":
        return [("all", None)]
    if params["compare"] == "periods":
        known = np.flatnonzero(np.isfinite(series.values))
        cuts = np.array_split(known, params["periods"])
        out: list[tuple[str, np.ndarray | None]] = []
        for k, part in enumerate(cuts):
            member = np.zeros(len(series.values), dtype=bool)
            if len(part):
                member[part[0] : part[-1] + 1] = True
            out.append((f"period {k + 1}", member))
        return out
    if environment is None:
        raise Problem(
            "To compare by a variable, the environment is needed.",
            why="The relaxation is measured in bands of that variable.",
            fix="Link the environment, or choose another way to compare.",
        )
    frame = environment.data.to_pandas()
    variable = params["variable"].strip()
    if variable not in frame or "t" not in frame:
        raise Problem(
            f"The environment has no {variable}.",
            why="The relaxation is compared in bands of the variable chosen.",
            fix="Choose a variable the environment has.",
        )
    frame = frame[["t", variable]].dropna().sort_values("t")
    value = np.interp(
        series.t,
        frame["t"].to_numpy(float),
        frame[variable].to_numpy(float),
        left=np.nan,
        right=np.nan,
    )
    known = np.isfinite(value) & np.isfinite(series.values)
    edges = np.quantile(value[known], np.linspace(0, 1, params["bands"] + 1))
    bands: list[tuple[str, np.ndarray | None]] = []
    for k in range(params["bands"]):
        low, high = edges[k], edges[k + 1]
        member = (
            known
            & (value >= low)
            & ((value <= high) if k == params["bands"] - 1 else (value < high))
        )
        bands.append((f"{variable} {low:.4g} to {high:.4g}", member))
    return bands


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Estimate the dynamics of every channel, by group if asked."""
    series = series_of(
        inputs.get("activity"), inputs.get("recordings"), inputs.get("recording")
    )
    rng = np.random.default_rng(ctx.seed)
    rows, curves = [], []
    for k, one in enumerate(series):
        ctx.progress(k / len(series), one.channel)
        ctx.check_cancelled()
        lags = max(round(params["max_lag_h"] * 3600 / one.step), 5)
        filled = int(np.isfinite(one.values).sum())
        if lags > filled // 2:
            # the longest lags of a short series rest on too few pairs
            ctx.log(
                f"{one.channel}: {filled} windows; lags fitted up to "
                f"{max(filled // 2, 1) * one.step / 3600:g} h instead of "
                f"{params['max_lag_h']:g} h"
            )
            lags = max(filled // 2, 1)
        for name, member in groups_of(one, params, inputs.get("environment")):
            row, r = estimate(one, lags, member)
            low, high = interval(one, lags, member, params["bootstrap"], rng)
            row = {
                "channel": one.channel,
                "group": name,
                **row,
                "tau_low_h": low,
                "tau_high_h": high,
            }
            rows.append(row)
            fitted = (
                row["signal_share"]
                * np.exp(-np.arange(len(r)) * one.step / 3600 / row["tau_h"])
                if np.isfinite(row["tau_h"])
                else np.full(len(r), np.nan)
            )
            curves.append(
                pd.DataFrame(
                    {
                        "channel": one.channel,
                        "group": name,
                        "lag_h": np.arange(len(r)) * one.step / 3600,
                        "r": r,
                        "fitted": fitted,
                    }
                )
            )
            if row["model"] != "one relaxation":
                ctx.log(f"{one.channel}, {name}: {row['model']}")
    table = pd.DataFrame(rows)
    paragraphs = [
        say(
            "An Ornstein-Uhlenbeck process fitted to the whole autocorrelation (lags "
            "up to {lag:g} h), its noise of measurement apart.",
            lag=params["max_lag_h"],
        )
    ]
    for _, line in table.iterrows():
        paragraphs.append(
            say(
                "{channel}, {group}: relaxation time {tau:.3g} h (90% from {low:.3g} "
                "to {high:.3g}; the naive estimate would say {naive:.3g} h), "
                "{share:.0%} of the variance is the process; {model}.",
                channel=line["channel"],
                group=line["group"],
                tau=line["tau_h"],
                low=line["tau_low_h"],
                high=line["tau_high_h"],
                naive=line["naive_tau_h"],
                share=line["signal_share"]
                if np.isfinite(line["signal_share"])
                else 0.0,
                model=model_words(line["model"]),
            )
        )
    label = series[0].channel if len(series) == 1 else f"{len(series)} channels"
    section = report_section(
        ctx,
        NODE,
        params,
        say("Relaxation dynamics: {label}", label=label),
        subject=label,
        paragraphs=paragraphs,
        data={"parameters": table.replace({np.nan: None}).to_dict("records")},
    )
    taus = table["tau_h"].dropna()
    ctx.headline(
        "After a disturbance the activity returns to its level in about "
        f"{plain.duration(float(taus.median()) * 3600)}"
        + (f" (median of {len(taus)} groups)" if len(taus) > 1 else "")
        if len(taus)
        else "Not estimated: too few pairs of windows"
    )
    return {
        "parameters": Table.of(
            table,
            {
                "tau_h": "h",
                "tau_low_h": "h",
                "tau_high_h": "h",
                "naive_tau_h": "h",
                "tau_fast_h": "h",
                "tau_slow_h": "h",
                "theta_per_h": "1/h",
            },
            label=label,
        ),
        "autocorrelation": Table.of(
            pd.concat(curves, ignore_index=True), {"lag_h": "h"}, label=label
        ),
        "section": section,
    }


def model_words(model: str) -> Any:
    """The adequacy verdict as words the report can translate."""
    words = {
        "one relaxation": say("one relaxation is enough"),
        NOT_ESTIMATED: say(
            "not estimated: too few pairs of windows (a lag needs {least})",
            least=LEAST_PAIRS,
        ),
        "two time scales": say("two time scales: one process is not enough"),
        "a plateau: a slower process (a rhythm or a drift) remains": say(
            "a plateau: a slower process (a rhythm or a drift) remains"
        ),
    }
    return words.get(model, model)


def synthetic(
    tau_h: float, noise: float, seed: int, days: int = 30, step: float = 600.0
) -> Table:
    """An Ornstein-Uhlenbeck process every ``step`` seconds, with noise on top."""
    rng = np.random.default_rng(seed)
    n = int(days * 86400 / step)
    t = 1_764_547_200.0 + step / 2 + step * np.arange(n)
    phi = np.exp(-step / (tau_h * 3600))
    x = np.zeros(n)
    shocks = rng.normal(0, np.sqrt(1 - phi**2), n)
    for i in range(1, n):
        x[i] = phi * x[i - 1] + shocks[i]
    values = 0.5 + 0.1 * x + rng.normal(0, 0.1 * noise, n)
    segment = np.zeros(n, dtype=np.int64)
    values[n // 3 : n // 3 + 30] = np.nan
    segment[n // 3 + 30 :] = 1
    segment[~np.isfinite(values)] = -1
    frame = pd.DataFrame(
        {"t": t, "activity": values, "segment": segment, "channel": "index"}
    )
    return Table.of(frame, label="synthetic", step_s=step)


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """A month of an index relaxing in three hours, under as much noise as signal."""
    return {"activity": synthetic(3.0, 1.0, 1)}, {"bootstrap": 50}
