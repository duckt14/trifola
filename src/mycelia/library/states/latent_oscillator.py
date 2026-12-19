# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""A hidden oscillator, estimated from all observations at once (state space).

A rhythm can be clear in a spectrum, which gathers coherence over thousands
of windows, and yet invisible in any stretch of hours: then every method
that fits within pieces fails. This node propagates a hidden state through
the whole recording instead, updating it where there are observations and
letting it evolve where there are none; a gap is only time without
measurement.

**The model.** The activity (the *State index*, an *Activity index*, any
such series) is the sum of three hidden parts and a noise of measurement:

* an **oscillator**: two coordinates that turn once per period and fade
  towards zero with a *coherence time*, kicked by noise: an oscillation
  whose amplitude and phase may drift slowly;
* a **relaxation**: an Ornstein-Uhlenbeck process, the memory of hours that
  *Relaxation dynamics* measures;
* a **level** that wanders freely, and starts afresh at every segment (a new
  installation may change it).

Seven numbers, each with a meaning: the period, two times, three variances
and the noise. They are found by maximum likelihood with a Kalman filter.

**Three checks, all required.** A model with free parameters always finds a
maximum; the danger is a maximum without meaning.

* **The period is identified**: the period is fixed on a grid between
  *Shortest period* and *Longest period* (*Profile points*) and the rest is
  fitted at each; the 95% interval of the period (the periods whose
  likelihood lies within 1.92 of the best) must close inside the range. A
  flat profile, or a best at an edge, means the period is arbitrary.
* **The oscillator is needed**: the same model without it must fit worse by
  more than its three extra parameters cost (Akaike). Alone this proves
  little: two damped coordinates can absorb a slow memory without
  oscillating (the station measured it), so it never decides alone.
* **Nothing predictable is left**: the one-step prediction errors
  (innovations), divided by their standard error, must be white: no
  autocorrelation above 0.1 at lags up to one period. With thousands of
  windows any trace of correlation is significant; what matters is whether
  the model leaves a predictable share (0.1 is 1% of the variance).

Long recordings are averaged into blocks of whole windows (at most *Most
points* on the grid, and never coarser than a 24th of the shortest period).

Review of the station's ``state_space_model.py``: the same model (damped
oscillator, relaxation, level), the same three checks with the innovations
rather than the residuals of the filtered state. Changed: the profile's
contrast becomes the period's likelihood interval (the station's threshold
of 2 was its approximation); the level starts afresh at every segment, so
that all the recording is used rather than only its longest pieces; the
noise of each part is that of a continuous process over the step (its
variance does not depend on how finely it is sampled); the whiteness of the
innovations is judged by size (the station allowed three times the formal
threshold).
"""

from typing import Any

import numpy as np
import pandas as pd
from scipy import optimize

from mycelia_sdk import Context, PowerResult, Problem, Table, Verdict
from mycelia_sdk import wording as plain
from mycelia_sdk.activity import Activity, series_of
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

from ._grid import coarser

NODE = {
    "id": "mycelia.states.latent_oscillator",
    "name": "Latent oscillator",
    "category": "States",
    "summary": {
        "does": "Estimates a hidden oscillation behind the activity.",
        "when": "When a rhythm may be there but buried in noise.",
        "gives": (
            "The oscillation's period, size and duration, and whether it is needed."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "harvey1989",
            "role": "method",
            "note": (
                "a structural model: a damped stochastic cycle, a relaxation and a "
                "level, by the Kalman filter"
            ),
        },
        {
            "key": "kalman1960",
            "role": "method",
            "note": "the filter that gives the likelihood and the innovations",
        },
        {
            "key": "uhlenbeck1930",
            "role": "method",
            "note": "the relaxation: an Ornstein-Uhlenbeck process",
        },
        {
            "key": "akaike1974",
            "role": "method",
            "note": "whether the oscillator is worth its extra parameters",
        },
        {
            "key": "venzon1988",
            "role": "method",
            "note": "the interval of the period from its profile likelihood",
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
    },
    "outputs": {
        "parameters": {
            "type": "Table",
            "label": "Parameters",
            "description": (
                "One row per channel: the hidden oscillation's period, "
                "size and how long it lasts."
            ),
        },
        "profile": {
            "type": "Table",
            "label": "Profile",
            "description": "How well each period fits, for drawing.",
        },
        "components": {
            "type": "Table",
            "label": "Components",
            "description": (
                "The activity split into oscillation, return to the level, and level."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether a hidden oscillation is needed to describe the activity."
            ),
            "answers": {
                "a latent oscillator": (
                    "A hidden oscillation is needed to describe the activity."
                ),
                "no latent oscillator": (
                    "A plain return to the level describes the activity."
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
        "preset": {
            "type": "choice",
            "default": "circadian (20-28 h)",
            "choices": ["custom", "circadian (20-28 h)", "ultradian (1-20 h)"],
            "fills": {
                "circadian (20-28 h)": {"period_min_h": 20.0, "period_max_h": 28.0},
                "ultradian (1-20 h)": {"period_min_h": 1.0, "period_max_h": 20.0},
            },
            "label": "Preset",
            "description": (
                "Ranges of periods known in biology; choosing one fills in the range."
            ),
        },
        "period_min_h": {
            "type": "float",
            "default": 20.0,
            "min": 0.01,
            "unit": "h",
            "label": "Shortest period",
            "description": "The shortest period tried.",
        },
        "period_max_h": {
            "type": "float",
            "default": 28.0,
            "min": 0.01,
            "unit": "h",
            "label": "Longest period",
            "description": "The longest period tried.",
        },
        "profile_points": {
            "type": "int",
            "default": 15,
            "min": 5,
            "max": 61,
            "label": "Profile points",
            "description": "How many periods in the range are tried.",
        },
        "max_points": {
            "type": "int",
            "default": 3000,
            "min": 200,
            "max": 20000,
            "label": "Most points",
            "description": "Longer series are thinned to this many points first.",
        },
    },
    "guardrails": ["segments.declared"],
    "power_check": "power",
    "example": "example",
}

DIFFUSE = 1e4
"""Variance given to the level at each new segment, in units of the series'."""
INTERVAL = 1.92
"""Half the 95% quantile of chi-squared with one degree of freedom."""
WHITE = 0.1
"""Largest autocorrelation of the innovations a good model may leave."""
EXTRA = 3
"""Parameters the oscillator adds: its period, coherence time and variance."""
STEP = 1e-4
"""Finite-difference step for the gradient, in log units."""


# --------------------------------------------------------------- the model --


class Series:
    """One series ready for the filter: centred values on a regular grid."""

    def __init__(self, series: Activity):
        values = np.where(series.segment >= 0, series.values, np.nan)
        known = np.flatnonzero(np.isfinite(values))
        if len(known) < 30:
            raise Problem(
                f"{series.channel} has too few windows for a model.",
                why="The model has seven numbers to find: thirty windows at least.",
                fix="Use a longer recording, or shorter windows.",
            )
        first, last = known[0], known[-1] + 1
        self.t = series.t[first:last]
        self.y = values[first:last] - float(np.nanmean(values))
        self.known = np.isfinite(self.y)
        segment = series.segment[first:last]
        restart = np.zeros(len(self.y), dtype=bool)
        previous = None
        for i in np.flatnonzero(self.known):
            if segment[i] != previous:
                restart[i] = True
                previous = segment[i]
        self.restart = restart
        self.segment = segment
        self.step_h = series.step / 3600
        self.variance = float(np.nanvar(self.y))


def unpack(theta: np.ndarray, oscillator: bool) -> dict[str, np.ndarray]:
    """Named parameters (hours and variances) from log-parameters (B, d)."""
    e = np.exp(theta)
    if oscillator:
        return {
            "tau_o": e[:, 0],
            "var_o": e[:, 1],
            "tau_r": e[:, 2],
            "var_r": e[:, 3],
            "q_l": e[:, 4],
            "r": e[:, 5],
        }
    zero = np.zeros(len(theta))
    return {
        "tau_o": np.ones(len(theta)),
        "var_o": zero,
        "tau_r": e[:, 0],
        "var_r": e[:, 1],
        "q_l": e[:, 2],
        "r": e[:, 3],
    }


def matrices(
    period: np.ndarray, named: dict[str, np.ndarray], step: float
) -> tuple[np.ndarray, np.ndarray]:
    """Transition and process noise over one step, for each member (B, 4, 4).

    Each part is a continuous process: over a step its variance grows by its
    stationary variance times (1 - exp(-2 step / tau)), and the level by its
    rate times the step.
    """
    b = len(period)
    decay_o = np.exp(-step / named["tau_o"])
    decay_r = np.exp(-step / named["tau_r"])
    angle = 2 * np.pi * step / period
    f = np.zeros((b, 4, 4))
    f[:, 0, 0] = decay_o * np.cos(angle)
    f[:, 0, 1] = -decay_o * np.sin(angle)
    f[:, 1, 0] = decay_o * np.sin(angle)
    f[:, 1, 1] = decay_o * np.cos(angle)
    f[:, 2, 2] = decay_r
    f[:, 3, 3] = 1.0
    q = np.zeros((b, 4, 4))
    q[:, 0, 0] = q[:, 1, 1] = named["var_o"] * (1 - decay_o**2)
    q[:, 2, 2] = named["var_r"] * (1 - decay_r**2)
    q[:, 3, 3] = named["q_l"] * step
    return f, q


def filtered(
    data: Series,
    period: np.ndarray,
    theta: np.ndarray,
    oscillator: bool,
    keep: bool = False,
) -> dict[str, Any]:
    """Kalman filter for B members at once: minus the log-likelihood, and more."""
    named = unpack(theta, oscillator)
    f, q = matrices(period, named, data.step_h)
    ft = np.transpose(f, (0, 2, 1))
    b = len(period)
    diffuse = DIFFUSE * max(data.variance, 1e-12)
    x = np.zeros((b, 4))
    p = np.zeros((b, 4, 4))
    p[:, 0, 0] = p[:, 1, 1] = named["var_o"]
    p[:, 2, 2] = named["var_r"]
    r = named["r"]
    total = np.zeros(b)
    n = len(data.y)
    innovations = np.full((b, n), np.nan) if keep else None
    store = keep and b == 1
    if store:
        xp_all = np.empty((n, 4))
        pp_all = np.empty((n, 4, 4))
        xf_all = np.empty((n, 4))
        pf_all = np.empty((n, 4, 4))
    for i in range(n):
        if i:
            x = np.einsum("bij,bj->bi", f, x)
            p = f @ p @ ft + q
        if store:
            xp_all[i], pp_all[i] = x[0], p[0]
        if data.known[i]:
            if data.restart[i]:
                p[:, 3, 3] += diffuse
            ph = p[:, :, 0] + p[:, :, 2] + p[:, :, 3]
            s = ph[:, 0] + ph[:, 2] + ph[:, 3] + r
            v = data.y[i] - (x[:, 0] + x[:, 2] + x[:, 3])
            gain = ph / s[:, None]
            x = x + gain * v[:, None]
            p = p - gain[:, :, None] * ph[:, None, :]
            if not data.restart[i]:
                total += 0.5 * (np.log(2 * np.pi * s) + v**2 / s)
                if keep:
                    innovations[:, i] = v / np.sqrt(s)  # type: ignore[index]
        if store:
            xf_all[i], pf_all[i] = x[0], p[0]
    total[~np.isfinite(total)] = 1e300
    out: dict[str, Any] = {"nll": total, "innovations": innovations}
    if store:
        out.update(xp=xp_all, pp=pp_all, xf=xf_all, pf=pf_all, f=f[0])
    return out


def smoothed(data: Series, period: float, theta: np.ndarray) -> np.ndarray:
    """The hidden state at every window, using all observations (RTS smoother)."""
    run = filtered(data, np.array([period]), theta[None, :], True, keep=True)
    xs: np.ndarray = run["xf"].copy()
    ps: np.ndarray = run["pf"].copy()
    f = run["f"]
    for i in range(len(xs) - 2, -1, -1):
        c = run["pf"][i] @ f.T @ np.linalg.pinv(run["pp"][i + 1])
        xs[i] = run["xf"][i] + c @ (xs[i + 1] - run["xp"][i + 1])
        ps[i] = run["pf"][i] + c @ (ps[i + 1] - run["pp"][i + 1]) @ c.T
    return xs


# ------------------------------------------------------------------ fitting --


def bounds_for(
    data: Series, period: float, oscillator: bool
) -> list[tuple[float, float]]:
    """Log bounds of the free parameters."""
    v, step = max(data.variance, 1e-12), data.step_h
    relaxation = (np.log(step / 2), np.log(max(10 * period, 4 * step)))
    variance = (np.log(v * 1e-6), np.log(v * 10))
    level = (np.log(v * 1e-8 / step), np.log(v / step))
    noise = (np.log(v * 1e-4), np.log(v * 10))
    if oscillator:
        return [
            (np.log(period / 2), np.log(period * 100)),
            variance,
            relaxation,
            variance,
            level,
            noise,
        ]
    return [relaxation, variance, level, noise]


def start_for(data: Series, period: float, oscillator: bool) -> np.ndarray:
    """A start in the middle of what is plausible."""
    v, step = max(data.variance, 1e-12), data.step_h
    tau_r = min(4 * step, period / 4) if oscillator else 4 * step
    common = [
        np.log(max(tau_r, step)),
        np.log(0.3 * v),
        np.log(1e-3 * v),
        np.log(0.3 * v),
    ]
    if oscillator:
        return np.array([np.log(5 * period), np.log(0.05 * v), *common])
    return np.array(common)


def fit(
    data: Series, periods: np.ndarray, oscillator: bool, ctx: Context | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """Maximum likelihood at each fixed period, all fitted together.

    The problems are independent, so their sum is minimised at once; the
    gradient comes from one pass of the filter over every member and every
    member nudged along each parameter.
    """
    g = len(periods)
    d = 6 if oscillator else 4
    start = np.concatenate([start_for(data, p, oscillator) for p in periods])
    bounds = [b for p in periods for b in bounds_for(data, p, oscillator)]
    low = np.array([b[0] for b in bounds])
    high = np.array([b[1] for b in bounds])
    start = np.clip(start, low + 1e-6, high - 1e-6)
    batch_periods = np.tile(periods, d + 1)

    def value_and_gradient(flat: np.ndarray) -> tuple[float, np.ndarray]:
        if ctx is not None:
            ctx.check_cancelled()
        theta = flat.reshape(g, d)
        members = [theta]
        for k in range(d):
            nudged = theta.copy()
            nudged[:, k] += STEP
            members.append(nudged)
        nll = filtered(data, batch_periods, np.vstack(members), oscillator)["nll"]
        base = nll[:g]
        gradient = np.empty((g, d))
        for k in range(d):
            gradient[:, k] = (nll[(k + 1) * g : (k + 2) * g] - base) / STEP
        gradient[~np.isfinite(gradient)] = 0.0
        return float(base.sum()), gradient.ravel()

    result = optimize.minimize(
        value_and_gradient,
        start,
        jac=True,
        method="L-BFGS-B",
        bounds=bounds,
        options={"maxiter": 200, "ftol": 1e-10},
    )
    theta = result.x.reshape(g, d)
    nll = filtered(data, periods, theta, oscillator)["nll"]
    return theta, nll


def interval_of(periods: np.ndarray, loglik: np.ndarray) -> tuple[float, float, float]:
    """Best period (parabola through the best three) and its 95% interval.

    The ends are NaN when the profile does not fall by 1.92 before the range
    ends: the period is then not closed inside it.
    """
    b = int(np.argmax(loglik))
    best = float(periods[b])
    if 0 < b < len(periods) - 1:
        x, y = periods[b - 1 : b + 2], loglik[b - 1 : b + 2]
        a, bb, _ = np.polyfit(x, y, 2)
        if a < 0:
            best = float(np.clip(-bb / (2 * a), x[0], x[2]))
    floor = loglik[b] - INTERVAL

    def crossing(direction: int) -> float:
        i = b
        while 0 <= i + direction < len(periods):
            j = i + direction
            if loglik[j] < floor:
                share = (loglik[i] - floor) / (loglik[i] - loglik[j])
                return float(periods[i] + share * (periods[j] - periods[i]))
            i = j
        return np.nan

    return best, crossing(-1), crossing(1)


def whiteness(data: Series, innovations: np.ndarray, lags: int) -> np.ndarray:
    """Autocorrelation of the innovations at lags 1..lags, pairs in one segment."""
    e = innovations
    good = np.isfinite(e)
    mean = float(np.mean(e[good])) if good.any() else 0.0
    variance = float(np.var(e[good])) if good.any() else 0.0
    out = np.full(lags, np.nan)
    for k in range(1, lags + 1):
        both = good[:-k] & good[k:] & (data.segment[:-k] == data.segment[k:])
        if both.sum() >= 30 and variance > 0:
            out[k - 1] = float(
                np.mean((e[:-k][both] - mean) * (e[k:][both] - mean)) / variance
            )
    return out


def examine(
    series: Activity, params: dict[str, Any], ctx: Context | None = None
) -> tuple[dict[str, Any], pd.DataFrame, pd.DataFrame]:
    """Profile, comparison and innovations for one channel."""
    low_h, high_h = params["period_min_h"], params["period_max_h"]
    if high_h <= low_h:
        raise Problem(
            "The longest period is not longer than the shortest.",
            why="The model is fitted for periods between the two.",
            fix="Make Longest period larger than Shortest period.",
        )
    if series.step / 3600 > low_h / 4:
        raise Problem(
            f"{series.channel}: a step of {series.step / 3600:.3g} h is too "
            f"coarse for periods of {low_h:g} h.",
            why="A cycle needs at least four windows to be followed.",
            fix="Raise Shortest period, or make the activity with shorter windows.",
        )
    finest = max(int(low_h * 3600 / 24 // series.step), 1)
    fewest = int(np.ceil(len(series.values) / params["max_points"]))
    series = coarser(series, max(finest, fewest))
    data = Series(series)
    periods = np.linspace(low_h, high_h, params["profile_points"])
    theta, nll = fit(data, periods, True, ctx)
    loglik = -nll
    best, low, high = interval_of(periods, loglik)
    b = int(np.argmax(loglik))
    _, without_nll = fit(data, np.array([best]), False, ctx)
    gain = float(loglik.max() + without_nll[0])
    run = filtered(data, np.array([periods[b]]), theta[b][None, :], True, keep=True)
    lags = max(round(float(periods[b]) / data.step_h), 2)
    acf = whiteness(data, run["innovations"][0], lags)
    largest = float(np.nanmax(np.abs(acf))) if np.isfinite(acf).any() else np.nan
    named = {k: float(v[0]) for k, v in unpack(theta[b][None, :], True).items()}
    stationary = named["var_o"] * 2 + named["var_r"] + named["r"]
    identified = bool(np.isfinite(low) and np.isfinite(high))
    needed = gain > EXTRA
    clean = bool(np.isfinite(largest) and largest <= WHITE)
    cell = {
        "channel": series.channel,
        "period_h": best,
        "period_low_h": low,
        "period_high_h": high,
        "coherence_h": named["tau_o"],
        "coherence_cycles": named["tau_o"] / periods[b],
        "amplitude": float(np.sqrt(2 * named["var_o"])),
        "oscillator_share": 2 * named["var_o"] / stationary,
        "relaxation_h": named["tau_r"],
        "relaxation_share": named["var_r"] / stationary,
        "noise_share": named["r"] / stationary,
        "level_drift_per_day": float(np.sqrt(named["q_l"] * 24)),
        "log_likelihood": float(loglik.max()),
        "without_log_likelihood": float(-without_nll[0]),
        "gain": gain,
        "innovation_max_acf": largest,
        "identified": identified,
        "needed": bool(needed),
        "clean": clean,
        "latent_oscillator": bool(identified and needed and clean),
        "step_h": data.step_h,
        "windows": int(data.known.sum()),
    }
    profile = pd.DataFrame(
        {
            "channel": series.channel,
            "period_h": periods,
            "log_likelihood": loglik,
            "relative": loglik - loglik.max(),
        }
    )
    state = smoothed(data, float(periods[b]), theta[b])
    mean = float(np.nanmean(np.where(series.segment >= 0, series.values, np.nan)))
    components = pd.DataFrame(
        {
            "channel": series.channel,
            "t": data.t,
            "observed": data.y + mean,
            "fitted": state[:, 0] + state[:, 2] + state[:, 3] + mean,
            "oscillator": state[:, 0],
            "amplitude": np.hypot(state[:, 0], state[:, 1]),
            "relaxation": state[:, 2],
            "level": state[:, 3] + mean,
        }
    )
    return cell, profile, components


def reasons(cell: dict[str, Any]) -> list[str]:
    """Why a channel has no latent oscillator."""
    out = []
    if not cell["identified"]:
        out.append("the period is not identified")
    if not cell["needed"]:
        out.append("the oscillator does not improve the model beyond its cost")
    if not cell["clean"]:
        out.append("the innovations remain correlated")
    return out


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Fit the model to every channel and check it."""
    series = series_of(
        inputs.get("activity"), inputs.get("recordings"), inputs.get("recording")
    )
    cells, profiles, parts = [], [], []
    for k, one in enumerate(series):
        ctx.progress(k / len(series), one.channel)
        ctx.check_cancelled()
        cell, profile, components = examine(one, params, ctx)
        cells.append(cell)
        profiles.append(profile)
        parts.append(components)
    table = pd.DataFrame(cells)
    found = [c["channel"] for c in cells if c["latent_oscillator"]]
    if len(series) == 1:
        outcome = "a latent oscillator" if found else "no latent oscillator"
        words = say("a latent oscillator") if found else say("no latent oscillator")
    else:
        outcome = (
            f"a latent oscillator in {len(found)} of {len(series)} channels"
            if found
            else "no latent oscillator"
        )
        words = (
            say(
                "a latent oscillator in {k} of {n} channels",
                k=len(found),
                n=len(series),
            )
            if found
            else say("no latent oscillator")
        )
    caveats = tuple(
        f"{c['channel']}: {', '.join(reasons(c))}" for c in cells if reasons(c)
    )
    verdict = Verdict(
        test="state-space model (damped oscillator, relaxation, level): profile of the "
        "period, comparison without the oscillator, white innovations",
        outcome=outcome,
        statistic=float(table["gain"].max()),
        p=None,
        caveats=caveats,
        power_checked=True,
        correction="",
    )
    paragraphs = [
        say(
            "A hidden oscillator, a relaxation and a level fitted by a Kalman filter "
            "over all windows, the period profiled from {low:g} to {high:g} h: "
            "{outcome}.",
            low=params["period_min_h"],
            high=params["period_max_h"],
            outcome=words,
        )
    ]
    for cell in cells:
        paragraphs.append(
            say(
                "{channel}: period {period:.3g} h (95% from {lo:.3g} to {hi:.3g}), "
                "coherent for {cycles:.3g} cycles, {share:.0%} of the variance; "
                "relaxation {tau:.3g} h; the oscillator gains {gain:.1f} in "
                "log-likelihood (it must gain more than 3); innovations correlated "
                "up to {acf:.2f} (at most 0.1).",
                channel=cell["channel"],
                period=cell["period_h"],
                lo=cell["period_low_h"],
                hi=cell["period_high_h"],
                cycles=cell["coherence_cycles"],
                share=cell["oscillator_share"],
                tau=cell["relaxation_h"],
                gain=cell["gain"],
                acf=cell["innovation_max_acf"],
            )
        )
    label = series[0].channel if len(series) == 1 else f"{len(series)} channels"
    section = report_section(
        ctx,
        NODE,
        params,
        say("Latent oscillator: {label}", label=label),
        subject=label,
        paragraphs=paragraphs,
        numbers=[number(say("Latent oscillator"), words, key=True)],
        verdict=verdict,
        data={"parameters": table.replace({np.nan: None}).to_dict("records")},
    )
    ctx.log(outcome)
    ctx.headline(
        "A hidden oscillation of "
        + plain.periods(c["period_h"] for c in cells if c["latent_oscillator"])
        + f" in {plain.share(len(found), len(series), 'channel')}, beyond a plain "
        "return to the level"
        if found
        else "No hidden oscillation: a plain return to the level describes the "
        f"activity ({plain.counted(len(series), 'channel')})"
    )
    hours = {
        name: "h"
        for name in (
            "period_h",
            "period_low_h",
            "period_high_h",
            "coherence_h",
            "relaxation_h",
            "step_h",
        )
    }
    return {
        "parameters": Table.of(table, hours, label=label),
        "profile": Table.of(
            pd.concat(profiles, ignore_index=True), {"period_h": "h"}, label=label
        ),
        "components": Table.of(
            pd.concat(parts, ignore_index=True), {"t": "s"}, label=label
        ),
        "verdict": verdict,
        "section": section,
    }


def synthetic(
    amplitude: float, seed: int, days: int = 30, step: float = 3600.0
) -> Table:
    """Relaxation and noise, with a 24-hour oscillator of ``amplitude`` (or none).

    The oscillator is a damped rotation kicked by noise, coherent for ten
    days: its amplitude and phase wander; a gap of half a day on day 12.
    """
    rng = np.random.default_rng(seed)
    n = int(days * 86400 / step)
    t = 1_764_547_200.0 + step / 2 + step * np.arange(n)
    h = step / 3600
    decay = np.exp(-h / 240)
    angle = 2 * np.pi * h / 24
    rotation = decay * np.array(
        [[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]]
    )
    kick = amplitude / np.sqrt(2) * np.sqrt(1 - decay**2)
    phi = np.exp(-h / 4)
    z = rng.normal(0, amplitude / np.sqrt(2), 2)
    relax = 0.0
    values = np.empty(n)
    for i in range(n):
        z = rotation @ z + rng.normal(0, kick, 2)
        relax = phi * relax + rng.normal(0, np.sqrt(1 - phi**2))
        values[i] = z[0] + relax
    values = values + rng.normal(0, 0.7, n)
    hours = (t - t[0]) / 3600
    segment = np.zeros(n, dtype=np.int64)
    gap = (hours >= 12 * 24) & (hours < 12.5 * 24)
    values[gap] = np.nan
    segment[gap] = -1
    segment[hours >= 12.5 * 24] = 1
    frame = pd.DataFrame(
        {"t": t, "activity": values, "segment": segment, "channel": "c"}
    )
    return Table.of(frame, label="synthetic", step_s=step)


def power(ctx: Context) -> PowerResult:
    """A wandering daily oscillator is found; relaxation and noise alone are not."""
    params = {
        "period_min_h": 20.0,
        "period_max_h": 28.0,
        "profile_points": 9,
        "max_points": 3000,
    }
    found = 0
    for seed in range(2):
        for amplitude in (1.5, 0.0):
            series = series_of(synthetic(amplitude, seed))[0]
            cell, _, _ = examine(series, params)
            found += int(cell["latent_oscillator"] == bool(amplitude))
    return ctx.power_result(
        4, found, minimum=4, detail="oscillator found, relaxation alone not"
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """A month of a wandering daily oscillator under relaxation and noise."""
    return {"activity": synthetic(1.5, 1)}, {"profile_points": 9}
