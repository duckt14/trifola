# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The rhythm's amplitude and phase, moment by moment, with a Kalman filter.

Windows give the amplitude and phase of a rhythm once every few cycles;
this node follows them continuously. The period is not estimated here
(take it from *Rhythm fit* or *Phase over time*): fixing it leaves the
filter the task it does well, following a state that changes slowly under
strong noise.

**The model.** The activity is a level plus an oscillation of the period,
whose two coefficients (cosine and sine, that is amplitude and phase) may
wander slowly: how slowly is *Changes over* (cycles), the time over which
amplitude and phase can change appreciably; the level may wander faster
(*Level changes over*). The observation noise is measured from the
residual of a fit over the whole recording. The filter runs forward, and a
smoother runs back, so that each moment uses the observations after it
too (impossible in real time, right in analysis). Gaps are crossed by
prediction alone, and the uncertainty grows across them.

The output is the track: amplitude with its band (± 1.96 standard errors),
the time of the maximum within the cycle, and the level, at every window
of the activity (thinned for long recordings).

**The control that is needed.** A phase extractor always extracts
something, even from pure noise: following is its nature. The same filter
is run on *Surrogates* series of the continuum alone (same spectrum, no
rhythm): the track is believed where its amplitude rises above what the
surrogates give (``above_chance_share``, the share of time beyond their
95th percentile), and the median amplitude is compared with theirs for a
p value. The steady drift of the tracked phase is reported too: it should
agree with the drift measured by *Phase over time*; if it does not, the
filter is following noise.

Review of the station's ``phase_extractor.py``: the same state (the
rhythm's phasor at a fixed period, with a free level), the smoother, the
surrogate control and the consistency check with the drift. Changed:
gaps are crossed by prediction with growing uncertainty (rather than
filled), the observation noise is measured rather than set, and the control
gives a share of time and a p value rather than a plot to read.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, PowerResult, Table, Verdict
from mycelia_sdk import wording as plain
from mycelia_sdk.activity import Activity, series_of
from mycelia_sdk.nulls import empirical_p
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

from ._phase import best_drift, slopes_for
from ._spectra import continuum_surrogate, utc_offset_s, zone_of
from ._words import BACKGROUND

NODE = {
    "id": "mycelia.rhythms.phase_tracker",
    "name": "Phase tracker",
    "category": "Rhythms",
    "summary": {
        "does": "Follows the rhythm's size and phase moment by moment.",
        "when": "When the rhythm may strengthen, fade or shift over time.",
        "gives": "The track over time, and whether the rhythm stands above chance.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "kalman1960",
            "role": "method",
            "note": "the filter that follows amplitude and phase under noise",
        },
        {
            "key": "rauch1965",
            "role": "method",
            "note": (
                "the smoother that runs back, so that each moment uses the "
                "observations after it"
            ),
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": "the p value against the same filter on surrogate series",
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
        "track": {
            "type": "Table",
            "label": "Track",
            "description": (
                "The rhythm's size and phase moment by moment, with their uncertainty."
            ),
        },
        "channels": {
            "type": "Table",
            "label": "Channel by channel",
            "description": (
                "One row per channel: the typical size, against chance, and the drift."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether the rhythm can be followed through time above chance."
            ),
            "answers": {
                "a rhythm tracked above chance in k of n channels": (
                    "The rhythm can be followed above chance in k of the n channels."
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
        "change_cycles": {
            "type": "float",
            "default": 3.0,
            "min": 0.1,
            "label": "Changes over (cycles)",
            "description": "Over how many cycles the size and phase may change.",
        },
        "level_cycles": {
            "type": "float",
            "default": 0.5,
            "min": 0.01,
            "label": "Level changes over (cycles)",
            "description": "Over how many cycles the level may change.",
        },
        "surrogates": {
            "type": "int",
            "default": 39,
            "min": 0,
            "label": "Surrogates for the control",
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
            "label": "Significance",
            "description": (
                "How small the chance must be to call a result real: 0.05"
                " means less than one time in twenty by chance."
            ),
        },
        "zone": {
            "type": "str",
            "default": "",
            "label": "Time zone of the cycles' start (empty: the computer's)",
            "description": (
                "The time zone in which days and hours are counted; "
                "empty: the computer's own."
            ),
        },
    },
    "guardrails": ["rhythm.cycles", "segments.declared"],
    "power_check": "power",
    "example": "example",
}

TRACK_POINTS = 5000
"""Points of the track handed on per channel at most."""


def noise_of(t: np.ndarray, y: np.ndarray, period_s: float) -> tuple[float, float]:
    """Observation variance (residual of a whole fit) and the fitted amplitude."""
    omega = 2 * np.pi / period_s
    design = np.column_stack([np.ones(len(t)), np.cos(omega * t), np.sin(omega * t)])
    coefficients, *_ = np.linalg.lstsq(design, y, rcond=None)
    residual = y - design @ coefficients
    return float(np.var(residual)), float(np.hypot(coefficients[1], coefficients[2]))


def track(
    series: Activity,
    period_s: float,
    params: dict[str, Any],
    values: np.ndarray | None = None,
) -> dict[str, np.ndarray]:
    """Forward filter and backward smoother; amplitude, phase, level and errors."""
    y_all = series.values if values is None else values
    known = np.isfinite(y_all)
    t = series.t
    n = len(t)
    omega = 2 * np.pi / period_s
    r, amplitude0 = noise_of(t[known] - t[0], y_all[known], period_s)
    r = max(r, 1e-12)
    scale = max(amplitude0, np.sqrt(r) * 0.1)
    q_ab = scale**2 * series.step / (params["change_cycles"] * period_s)
    q_level = (
        max(float(np.nanvar(y_all)), r)
        * series.step
        / (params["level_cycles"] * period_s)
    )
    q = np.array([q_level, q_ab, q_ab])
    x = np.array([float(np.nanmean(y_all)), 0.0, 0.0])
    p = np.diag([float(np.nanvar(y_all)) + r, scale**2 * 4, scale**2 * 4])
    filtered = np.empty((n, 3))
    covariance = np.empty((n, 3, 3))
    predicted_cov = np.empty((n, 3, 3))
    phase_t = omega * (t - t[0])
    cos_t, sin_t = np.cos(phase_t), np.sin(phase_t)
    for i in range(n):
        p = p + np.diag(q)
        predicted_cov[i] = p
        if known[i]:
            h = np.array([1.0, cos_t[i], sin_t[i]])
            ph = p @ h
            s = float(h @ ph) + r
            gain = ph / s
            x = x + gain * (y_all[i] - float(h @ x))
            p = p - np.outer(gain, ph)
        filtered[i] = x
        covariance[i] = p
    smoothed = filtered.copy()
    smoothed_cov = covariance.copy()
    inverse = np.linalg.inv(predicted_cov)
    for i in range(n - 2, -1, -1):
        c = covariance[i] @ inverse[i + 1]
        smoothed[i] = filtered[i] + c @ (smoothed[i + 1] - filtered[i])
        smoothed_cov[i] = (
            covariance[i] + c @ (smoothed_cov[i + 1] - predicted_cov[i + 1]) @ c.T
        )
    a, b = smoothed[:, 1], smoothed[:, 2]
    amplitude = np.hypot(a, b)
    with np.errstate(invalid="ignore", divide="ignore"):
        variance = (
            a**2 * smoothed_cov[:, 1, 1]
            + b**2 * smoothed_cov[:, 2, 2]
            + 2 * a * b * smoothed_cov[:, 1, 2]
        ) / amplitude**2
    # a·cos(ω(t - t0)) + b·sin(ω(t - t0)) peaks at ω(t - t0) = atan2(b, a)
    peak_t = t[0] + np.mod(np.arctan2(b, a), 2 * np.pi) / omega
    return {
        "amplitude": amplitude,
        "error": np.sqrt(np.clip(variance, 0, None)),
        "peak_t": peak_t,
        "level": smoothed[:, 0],
    }


def follow(
    series: Activity, params: dict[str, Any], offset_s: float, rng: np.random.Generator
) -> tuple[dict[str, Any], pd.DataFrame]:
    """One channel: the track, its control on surrogates, its drift."""
    period_s = params["period_h"] * 3600
    result = track(series, period_s, params)
    known = np.isfinite(series.values)
    amplitude = result["amplitude"]
    median = float(np.median(amplitude[known]))
    null_medians, null_values = [], []
    for _ in range(params["surrogates"]):
        copy = continuum_surrogate(series, rng)
        other = track(series, period_s, params, copy)["amplitude"]
        null_medians.append(float(np.median(other[known])))
        null_values.append(other[known][:: max(1, known.sum() // 2000)])
    ceiling = (
        float(np.percentile(np.concatenate(null_values), 95)) if null_values else np.nan
    )
    # the phase as the time of the maximum within each cycle (local midnight
    # starts the cycle at 24 hours)
    origin = -offset_s
    within = np.mod(result["peak_t"] - origin, period_s)
    angle = 2 * np.pi * within / period_s
    cycles = np.floor((series.t - origin) / period_s)
    picks = [np.flatnonzero((cycles == c) & known) for c in np.unique(cycles[known])]
    picks = [p[len(p) // 2] for p in picks if len(p)]
    drift = np.nan
    if len(picks) >= 6:
        times = series.t[picks]
        found = best_drift(
            times - times[0],
            angle[picks],
            amplitude[picks],
            slopes_for(period_s, 0.1 * period_s, float(times[-1] - times[0])),
            period_s,
        )
        drift = found.slope / (2 * np.pi) * period_s / 3600 * 86400
    cell = {
        "channel": series.channel,
        "median_amplitude": median,
        "null_median_p95": float(np.percentile(null_medians, 95))
        if null_medians
        else np.nan,
        "p": empirical_p(median, np.asarray(null_medians)) if null_medians else np.nan,
        "above_chance_share": float(np.mean(amplitude[known] > ceiling))
        if np.isfinite(ceiling)
        else np.nan,
        "drift_h_per_day": float(drift),
        "tracked": False,
    }
    p_value = float(cell["p"])  # type: ignore[arg-type]
    cell["tracked"] = bool(np.isfinite(p_value) and p_value < params["alpha"])
    keep = np.arange(len(series.t))
    if len(keep) > TRACK_POINTS:
        keep = keep[:: int(np.ceil(len(keep) / TRACK_POINTS))]
    frame = pd.DataFrame(
        {
            "channel": series.channel,
            "t": series.t[keep],
            "amplitude": amplitude[keep],
            "amplitude_low": np.clip(
                amplitude[keep] - 1.96 * result["error"][keep], 0, None
            ),
            "amplitude_high": amplitude[keep] + 1.96 * result["error"][keep],
            "chance_p95": ceiling,
            "peak_h": within[keep] / 3600,
            "level": result["level"][keep],
            "observed": known[keep],
        }
    )
    return cell, frame


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Track the rhythm of every channel."""
    series = series_of(
        inputs.get("activity"), inputs.get("recordings"), inputs.get("recording")
    )
    period_s = params["period_h"] * 3600
    zone = zone_of(params["zone"])
    rng = np.random.default_rng(ctx.seed)
    cells, frames = [], []
    for k, one in enumerate(series):
        ctx.progress(k / len(series), one.channel)
        ctx.check_cancelled()
        spanned = one.span_s / period_s
        ctx.guard(
            "rhythm.cycles",
            spanned >= 3 * params["change_cycles"],
            f"{one.channel} spans {spanned:.1f} cycles: little room for the amplitude "
            f"and phase to change over {params['change_cycles']:g} cycles",
        )
        offset = utc_offset_s(zone, float(np.nanmedian(one.t)))
        cell, frame = follow(one, params, offset, rng)
        cells.append(cell)
        frames.append(frame)
    table = pd.DataFrame(cells)
    tested = table["p"].notna()
    found, judged = int(table["tracked"].sum()), int(tested.sum())
    outcome = (
        "not tested"
        if judged == 0
        else f"a rhythm tracked above chance in {found} of {judged} channel(s)"
    )
    verdict = Verdict(
        test="Kalman-tracked amplitude against the same filter on continuum surrogates",
        outcome=outcome,
        statistic=float(table.loc[tested, "median_amplitude"].max())
        if judged
        else None,
        p=float(table.loc[tested, "p"].min()) if judged else None,
        caveats=("the tracked phase's drift should agree with Phase over time",),
        power_checked=True,
        correction="",
    )
    unit = series[0].unit
    paragraphs = [
        say(
            "Amplitude and phase at {period:g} h followed moment by moment (changes "
            "over {cycles:g} cycles), against the same filter on {n} series of the "
            "continuum alone: {outcome}.",
            period=params["period_h"],
            cycles=params["change_cycles"],
            n=params["surrogates"],
            outcome=say("not tested")
            if judged == 0
            else say(
                "a rhythm tracked above chance in {found} of {judged} channel(s)",
                found=found,
                judged=judged,
            ),
        )
    ]
    for _, row in table[tested].iterrows():
        paragraphs.append(
            say(
                "{channel}: median amplitude {amplitude:.4g} {unit} (chance up to "
                "{chance:.4g}, p = {p:.3g}), above chance {share:.0%} of the time; the "
                "tracked phase drifts {drift:+.3g} h a day.",
                channel=row["channel"],
                amplitude=row["median_amplitude"],
                unit=unit,
                chance=row["null_median_p95"],
                p=row["p"],
                share=row["above_chance_share"]
                if np.isfinite(row["above_chance_share"])
                else 0.0,
                drift=row["drift_h_per_day"],
            )
        )
    label = series[0].channel if len(series) == 1 else f"{len(series)} channels"
    section = report_section(
        ctx,
        NODE,
        params,
        say("Phase tracker: {label}", label=label),
        subject=", ".join(s.channel for s in series),
        paragraphs=paragraphs,
        numbers=[
            number(
                say("Channels whose rhythm is tracked"),
                say("{found} of {judged}", found=found, judged=judged),
                key=True,
            )
        ],
        verdict=verdict,
        data={"channels": table.replace({np.nan: None}).to_dict("records")},
    )
    ctx.log(outcome)
    rhythm = f"the {plain.duration(params['period_h'] * 3600)} rhythm"
    ctx.headline(
        "Not tested: no channel spans enough cycles"
        if judged == 0
        else f"{rhythm.capitalize()} followed through time in "
        f"{plain.share(found, judged, 'channel')}, {BACKGROUND}"
        if found
        else f"{rhythm.capitalize()} cannot be told from the background in "
        f"{plain.share(judged, judged, 'channel')}"
    )
    return {
        "track": Table.of(
            pd.concat(frames, ignore_index=True),
            {
                "t": "s",
                "amplitude": unit,
                "amplitude_low": unit,
                "amplitude_high": unit,
                "chance_p95": unit,
                "peak_h": "h",
                "level": unit,
            },
            label=label,
        ),
        "channels": Table.of(
            table, {"median_amplitude": unit, "drift_h_per_day": "h/day"}, label=label
        ),
        "verdict": verdict,
        "section": section,
    }


def synthetic(amplitude: float, seed: int, days: int = 40) -> Table:
    """Activity every 10 minutes: a 24-hour rhythm that fades in and out, red noise."""
    rng = np.random.default_rng(seed)
    step = 600.0
    n = int(days * 86400 / step)
    t = 1_764_547_200.0 + step / 2 + step * np.arange(n)
    hours = (t - t[0]) / 3600
    envelope = amplitude * (0.6 + 0.4 * np.sin(2 * np.pi * hours / (24 * 20)))
    noise = np.zeros(n)
    shocks = rng.normal(0, 1, n)
    for i in range(1, n):
        noise[i] = 0.8 * noise[i - 1] + shocks[i]
    values = noise + envelope * np.cos(2 * np.pi * (hours - 15) / 24)
    values[int(n * 0.6) : int(n * 0.63)] = np.nan
    segment = np.where(np.isfinite(values), (np.arange(n) > n * 0.63).astype(int), -1)
    frame = pd.DataFrame(
        {"t": t, "activity": values, "segment": segment, "channel": "channel"}
    )
    return Table.of(frame, {"activity": "µV"}, label="synthetic", step_s=step)


def power(ctx: Context) -> PowerResult:
    """A fading rhythm is tracked with its time of maximum; red noise is not."""
    params = {
        "period_h": 24.0,
        "change_cycles": 3.0,
        "level_cycles": 0.5,
        "surrogates": 19,
        "alpha": 0.1,
    }
    found = 0
    for seed in range(3):
        rng = np.random.default_rng(seed)
        for amplitude in (2.0, 0.0):
            series = series_of(synthetic(amplitude, seed))[0]
            cell, frame = follow(series, params, 0.0, rng)
            if amplitude:
                peak = frame.loc[frame["observed"], "peak_h"]
                near = np.mean(
                    np.abs(np.angle(np.exp(1j * 2 * np.pi * (peak - 15) / 24))) < 0.5
                )
                found += int(cell["tracked"] and near > 0.8)
            else:
                found += int(not cell["tracked"])
    return ctx.power_result(6, found, minimum=5, detail="rhythm tracked, noise not")


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Forty days of a 24-hour rhythm whose strength comes and goes, under red noise."""
    return {"activity": synthetic(2.0, 1)}, {
        "surrogates": 19,
        "alpha": 0.1,
        "zone": "UTC",
    }
