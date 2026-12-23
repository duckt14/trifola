# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""How the rhythm's phase moves: steady, drifting, or jumping.

A rhythm found over a whole recording may hold its phase, drift slowly
(its own period differs a little from the reference), or stay put for
weeks and then jump. A single test over the whole recording cannot tell
these apart; this node follows the phase cycle by cycle.

**Cycle by cycle.** For each cycle of *Period* (each day, for 24 hours,
starting at midnight of *Time zone*), the amplitude and phase of the
oscillation in it, and the time of its maximum; a cycle less than *Least
share observed* present, or with samples in fewer than three of its four
quarters, gives none. These cycles come out as a table that *Phase anchors*
and *Period by condition* read.

**Window by window.** Every *Step* cycles, a window of *Window* cycles:
its amplitude and phase (one fit over the whole window, far steadier than
a single cycle), and the coherence R of the cycle phases inside it with
Rayleigh's p: is the phase steady locally?

**Three questions, for each channel:**

1. *Is the phase coherent at all?* The phases, weighted by their
   amplitudes, are aligned allowing a steady drift (the slope that makes
   them most coherent, sought on a grid); the coherence reached is
   compared with that of phases drawn at random on the circle, aligned the
   same way (*Permutations* draws).
2. *Does it drift?* The best slope gives the rhythm's **own period**
   (a phase that falls behind by ten minutes a day, at 24 hours, means
   24.17 hours); its interval comes from resampling the cycles. It drifts
   when the coherence gained by the drift beats that gained in the same
   phases in random order (which keeps their spread and destroys when they
   come), and the interval leaves out the reference period.
3. *Does it jump?* The instant where splitting the phases in two makes
   the halves most coherent within themselves (circular change point), the
   gain compared with the phases in random order.

A drift and a jump both move the phase, and each looks a little like the
other (a drift splits well anywhere, a jump halfway is half a drift). When
both pass, the one that leaves the phases more coherent describes the
movement: ``movement`` is *steady*, *drift* or *jump* (empty when the
phase is not coherent).

Review of the station's ``phase_drift_analysis.py`` and
``phase_changepoint_analysis.py``: the drift is sought on a grid that
maximises the coherence (the first script unwrapped the phases, which
with missing days drew an arbitrary line: a drift of +15.7 h a day and an
"upper limit" below the values it limited); the change point is the
station's, with the permutation null. Added: the own period with its
interval, and phases weighted by their amplitudes, so that cycles where
the rhythm barely shows count less.
"""

from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, PowerResult, Table, Verdict
from trifola_sdk import wording as plain
from trifola_sdk.activity import Activity, series_of
from trifola_sdk.nulls import empirical_p
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section

from ._phase import (
    best_drift,
    change_point,
    cycle_phases,
    hours_on_circle,
    mean_direction,
    rayleigh_p,
    resultant,
    slopes_for,
    weights_of,
)
from ._spectra import component, utc_offset_s, zone_of

NODE = {
    "id": "trifola.rhythms.phase_over_time",
    "name": "Phase over time",
    "category": "Rhythms",
    "summary": {
        "does": "Follows the rhythm's phase: steady, drifting or jumping.",
        "when": "After finding a rhythm, to see whether it keeps time.",
        "gives": (
            "The rhythm cycle by cycle and window by window, and how its phase moves."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "zar1999",
            "role": "method",
            "note": (
                "Rayleigh's test of the coherence of the cycle phases in each window"
            ),
        },
        {
            "key": "efron1979",
            "role": "method",
            "note": "the interval of the rhythm's own period, by resampling the cycles",
        },
        {
            "key": "antoch2001",
            "role": "adapted",
            "note": (
                "a change point tested by permutation; here on the circle, as a "
                "gain in coherence"
            ),
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": "p values by permutation, counting the observed order",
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
        "cycles": {
            "type": "Table",
            "label": "Cycle by cycle",
            "description": (
                "One row per cycle: when its peak came, its phase and "
                "size. For Period by condition and Phase anchors."
            ),
        },
        "windows": {
            "type": "Table",
            "label": "Window by window",
            "description": "The phase window by window, and how steady it is.",
        },
        "channels": {
            "type": "Table",
            "label": "Channel by channel",
            "description": (
                "One row per channel: whether the phase is steady, drifts or jumps."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether the rhythm keeps its phase, and whether it drifts or jumps."
            ),
            "answers": {
                "phase coherent in k of n channels: drifting in …, jumping in …": (
                    "The rhythm keeps its phase in k of"
                    " the n channels, and how many of "
                    "them drift steadily or jump."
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
            "label": "Own periods sought (± around the period)",
            "description": (
                "How far around the period the rhythm's own period is sought."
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
        "min_coverage": {
            "type": "float",
            "default": 0.5,
            "min": 0.1,
            "max": 1.0,
            "label": "Least share observed",
            "description": (
                "The least share of a window that must have samples; "
                "emptier windows are left out."
            ),
        },
        "weighted": {
            "type": "bool",
            "default": True,
            "label": "Weigh the phases by their amplitudes",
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

LEAST_SIDE = 3
"""Cycles needed on each side of a change point."""


def windows_of(
    series: Activity, cycles: pd.DataFrame, period_s: float, params: dict[str, Any]
) -> pd.DataFrame:
    """Amplitude, phase and local coherence, window by window."""
    known = np.isfinite(series.values)
    t, y = series.t[known], series.values[known]
    if cycles.empty:
        return pd.DataFrame()
    length = params["window_cycles"] * period_s
    step = params["step_cycles"] * period_s
    first = float(cycles["t_start"].min())
    rows = []
    start = first
    while start + length <= float(cycles["t_end"].max()) + 1e-6:
        inside = (t >= start) & (t < start + length)
        mine = cycles[
            (cycles["t_start"] >= start) & (cycles["t_end"] <= start + length)
        ]
        if inside.sum() >= 0.5 * length / series.step and len(mine) >= 2:
            amplitude, phase = component(t[inside] - start, y[inside], period_s)
            r = resultant(mine["phase"].to_numpy())
            rows.append(
                {
                    "channel": series.channel,
                    "t_start": start,
                    "t_end": start + length,
                    "amplitude": amplitude,
                    "phase_h": hours_on_circle(phase, period_s),
                    "cycles": len(mine),
                    "r": r,
                    "rayleigh_p": rayleigh_p(r, len(mine)),
                }
            )
        start += step
    return pd.DataFrame(rows)


def follow(
    series: Activity, params: dict[str, Any], offset_s: float, rng: np.random.Generator
) -> tuple[dict[str, Any], pd.DataFrame, pd.DataFrame]:
    """One channel: its cycles, windows, drift, change point and their nulls."""
    period_s = params["period_h"] * 3600
    cycles = cycle_phases(series, period_s, offset_s, params["min_coverage"])
    windows = windows_of(series, cycles, period_s, params)
    cell: dict[str, Any] = {
        "channel": series.channel,
        "cycles": len(cycles),
        "r_still": np.nan,
        "r_aligned": np.nan,
        "coherence_p": np.nan,
        "coherent": False,
        "drift_p": np.nan,
        "drift_h_per_day": np.nan,
        "own_period_h": np.nan,
        "own_period_low_h": np.nan,
        "own_period_high_h": np.nan,
        "drifts": False,
        "jump_at": np.nan,
        "jump_h": np.nan,
        "jump_gain": np.nan,
        "jump_p": np.nan,
        "jumps": False,
        "movement": "",
        "mean_phase_h": np.nan,
    }
    if len(cycles) < 2 * LEAST_SIDE:
        return cell, cycles, windows
    t = cycles["t_max"].to_numpy(dtype=float)
    angles = cycles["phase"].to_numpy(dtype=float)
    weights = weights_of(cycles["amplitude"].to_numpy(), params["weighted"])
    slopes = slopes_for(period_s, params["search_h"] * 3600, float(t[-1] - t[0]))
    drift = best_drift(t - t[0], angles, weights, slopes, period_s)
    cell.update(
        {
            "r_still": drift.still,
            "r_aligned": drift.coherence,
            "drift_h_per_day": float(
                drift.slope / (2 * np.pi) * period_s / 3600 * 86400
            ),
            "own_period_h": drift.own_period_s / 3600,
            "mean_phase_h": hours_on_circle(mean_direction(angles, weights), period_s),
        }
    )
    split, gain = change_point(angles, weights, LEAST_SIDE)
    if split > 0:
        before = mean_direction(angles[:split], weights[:split])
        after = mean_direction(angles[split:], weights[split:])
        shift = float(np.angle(np.exp(1j * (after - before))))
        cell.update(
            {
                "jump_at": float((t[split - 1] + t[split]) / 2),
                "jump_h": shift / (2 * np.pi) * period_s / 3600,
                "jump_gain": gain,
            }
        )
    if params["permutations"]:
        uniform, gained, jumped = [], [], []
        for _ in range(params["permutations"]):
            # coherence: against phases drawn at random on the circle, aligned
            # the same way (the best drift is sought in them too)
            scattered = rng.uniform(0, 2 * np.pi, len(angles))
            uniform.append(
                best_drift(t - t[0], scattered, weights, slopes, period_s).coherence
            )
            # drift and jump: against the same phases in random order, which
            # keeps how they spread and destroys when they come
            order = rng.permutation(len(angles))
            shuffled, w = angles[order], weights[order]
            other = best_drift(t - t[0], shuffled, w, slopes, period_s)
            gained.append(other.coherence - other.still)
            jumped.append(change_point(shuffled, w, LEAST_SIDE)[1])
        cell["coherence_p"] = empirical_p(drift.coherence, np.asarray(uniform))
        cell["coherent"] = bool(cell["coherence_p"] < params["alpha"])
        cell["drift_p"] = empirical_p(drift.coherence - drift.still, np.asarray(gained))
        if split > 0:
            cell["jump_p"] = empirical_p(gain, np.asarray(jumped))
    if params["bootstrap"] and params["search_h"] > 0:
        found = []
        for _ in range(params["bootstrap"]):
            pick = np.sort(rng.integers(0, len(angles), len(angles)))
            found.append(
                best_drift(
                    t[pick] - t[0], angles[pick], weights[pick], slopes, period_s
                ).own_period_s
            )
        low, high = np.percentile(found, [5, 95]) / 3600
        cell.update({"own_period_low_h": float(low), "own_period_high_h": float(high)})
    # a drift and a jump both move the phase, and each looks a little like
    # the other: the one that leaves the phases more coherent describes it
    drifting = bool(
        cell["coherent"]
        and cell["drift_p"] < params["alpha"]
        and not (
            cell["own_period_low_h"] <= params["period_h"] <= cell["own_period_high_h"]
        )
    )
    jumping = bool(cell["coherent"] and cell["jump_p"] < params["alpha"])
    cell["movement"] = "" if not cell["coherent"] else "steady"
    if drifting and jumping:
        jump_r = drift.still + gain
        cell["movement"] = "jump" if jump_r > drift.coherence else "drift"
    elif drifting:
        cell["movement"] = "drift"
    elif jumping:
        cell["movement"] = "jump"
    cell["drifts"] = cell["movement"] == "drift"
    cell["jumps"] = cell["movement"] == "jump"
    return cell, cycles, windows


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Follow the phase of every channel."""
    series = series_of(
        inputs.get("activity"), inputs.get("recordings"), inputs.get("recording")
    )
    period_s = params["period_h"] * 3600
    zone = zone_of(params["zone"])
    rng = np.random.default_rng(ctx.seed)
    cells, all_cycles, all_windows = [], [], []
    for k, one in enumerate(series):
        ctx.progress(k / len(series), one.channel)
        ctx.check_cancelled()
        cycles_spanned = one.span_s / period_s
        ctx.guard(
            "rhythm.cycles",
            cycles_spanned >= 2 * params["window_cycles"],
            f"{one.channel} spans {cycles_spanned:.1f} cycles: fewer than two windows "
            f"of {params['window_cycles']} to follow the phase across",
        )
        offset = utc_offset_s(zone, float(np.nanmedian(one.t)))
        cell, cycles, windows = follow(one, params, offset, rng)
        cells.append(cell)
        all_cycles.append(cycles)
        all_windows.append(windows)
        if cell["cycles"] < 2 * LEAST_SIDE:
            ctx.log(f"{one.channel}: only {cell['cycles']} cycles with a phase")
    table = pd.DataFrame(cells)
    coherent = int(table["coherent"].sum())
    drifting = int(table["drifts"].sum())
    jumping = int((table["jumps"] & table["coherent"]).sum())
    judged = int(table["coherence_p"].notna().sum())
    outcome = (
        "not tested"
        if judged == 0
        else f"phase coherent in {coherent} of {judged} channel(s): drifting in "
        f"{drifting}, jumping in {jumping}"
    )
    verdict = Verdict(
        test="phase coherence with a steady drift, and a circular change point, "
        "against the phases in random order",
        outcome=outcome,
        statistic=float(table["r_aligned"].max()) if judged else None,
        p=float(table["coherence_p"].min()) if judged else None,
        caveats=(),
        power_checked=True,
        correction="",
    )
    paragraphs = [
        say(
            "Phase followed cycle by cycle at {period:g} h, own periods sought within "
            "± {search:g} h: {outcome}.",
            period=params["period_h"],
            search=params["search_h"],
            outcome=say("not tested")
            if judged == 0
            else say(
                "phase coherent in {coherent} of {judged} channel(s): drifting in "
                "{drifting}, jumping in {jumping}",
                coherent=coherent,
                judged=judged,
                drifting=drifting,
                jumping=jumping,
            ),
        )
    ]
    for _, row in table[table["coherent"]].iterrows():
        paragraphs.append(
            say(
                "{channel}: R {still:.2f} with the phase held still, {aligned:.2f} "
                "allowing a drift of {drift:+.3g} h a day, an own period of "
                "{own:.4g} h (90% from {low:.4g} to {high:.4g} h).",
                channel=row["channel"],
                still=row["r_still"],
                aligned=row["r_aligned"],
                drift=row["drift_h_per_day"],
                own=row["own_period_h"],
                low=row["own_period_low_h"],
                high=row["own_period_high_h"],
            )
        )
        if row["jumps"]:
            paragraphs.append(
                say(
                    "{channel}: the phase jumps by {jump:+.3g} h around {when} (p = "
                    "{p:.3g}).",
                    channel=row["channel"],
                    jump=row["jump_h"],
                    when=pd.Timestamp(row["jump_at"], unit="s", tz="UTC")
                    .tz_convert(zone)
                    .strftime("%Y-%m-%d"),
                    p=row["jump_p"],
                )
            )
    label = series[0].channel if len(series) == 1 else f"{len(series)} channels"
    section = report_section(
        ctx,
        NODE,
        params,
        say("Phase over time: {label}", label=label),
        subject=", ".join(s.channel for s in series),
        paragraphs=paragraphs,
        numbers=[
            number(
                say("Channels whose phase holds"),
                say("{found} of {judged}", found=coherent, judged=judged),
                key=True,
            )
        ],
        verdict=verdict,
        data={"channels": table.replace({np.nan: None}).to_dict("records")},
    )
    ctx.log(outcome)
    moves = [
        f"drifting steadily in {drifting}" if drifting else "",
        f"jumping in {jumping}" if jumping else "",
    ]
    ctx.headline(
        "Not tested: too few cycles with a phase"
        if judged == 0
        else f"The rhythm keeps its phase in {plain.share(coherent, judged, 'channel')}"
        + (f": {', '.join(m for m in moves if m)}" if any(moves) else "")
        if coherent
        else "The rhythm's phase wanders at random "
        f"({plain.counted(judged, 'channel')})"
    )
    unit = series[0].unit
    cycles_frame = pd.concat(all_cycles, ignore_index=True)
    windows_frame = (
        pd.concat([w for w in all_windows if len(w)], ignore_index=True)
        if any(len(w) for w in all_windows)
        else pd.DataFrame(
            columns=["channel", "t_start", "t_end", "amplitude", "phase_h"]
        )
    )
    return {
        "cycles": Table.of(
            cycles_frame,
            {
                "t_start": "s",
                "t_end": "s",
                "t_max": "s",
                "phase": "rad",
                "phase_h": "h",
                "amplitude": unit,
                "period_h": "h",
            },
            label=label,
            period_s=period_s,
        ),
        "windows": Table.of(
            windows_frame,
            {"t_start": "s", "t_end": "s", "phase_h": "h", "amplitude": unit},
            label=label,
        ),
        "channels": Table.of(
            table,
            {
                "drift_h_per_day": "h/day",
                "own_period_h": "h",
                "own_period_low_h": "h",
                "own_period_high_h": "h",
                "jump_at": "s",
                "jump_h": "h",
                "mean_phase_h": "h",
            },
            label=label,
        ),
        "verdict": verdict,
        "section": section,
    }


def synthetic(
    own_period_h: float,
    amplitude: float,
    seed: int,
    days: int = 60,
    jump_h: float = 0.0,
) -> Table:
    """Activity every 10 minutes: a rhythm of its own period under red noise.

    With ``jump_h`` the phase jumps by that much halfway through.
    """
    rng = np.random.default_rng(seed)
    step = 600.0
    n = int(days * 86400 / step)
    t = 1_764_547_200.0 + step / 2 + step * np.arange(n)
    noise = np.zeros(n)
    shocks = rng.normal(0, 1, n)
    for i in range(1, n):
        noise[i] = 0.8 * noise[i - 1] + shocks[i]
    shift = np.where(t > t[n // 2], jump_h * 3600, 0.0)
    values = noise + amplitude * np.cos(
        2 * np.pi * (t - t[0] - 14 * 3600 - shift) / (own_period_h * 3600)
    )
    lost = rng.random(days) < 0.15  # a day in seven missing
    day = ((t - t[0]) // 86400).astype(int)
    values[lost[day]] = np.nan
    segment = np.where(
        np.isfinite(values), np.cumsum(np.r_[0, np.diff(lost[day]).astype(int)]), -1
    )
    frame = pd.DataFrame(
        {"t": t, "activity": values, "segment": segment, "channel": "channel"}
    )
    return Table.of(frame, {"activity": "µV"}, label="synthetic", step_s=step)


def power(ctx: Context) -> PowerResult:
    """A drift is found with its own period, a jump as a jump; steadiness kept."""
    params = {
        "period_h": 24.0,
        "search_h": 1.0,
        "window_cycles": 10,
        "step_cycles": 5,
        "min_coverage": 0.5,
        "weighted": True,
        "permutations": 100,
        "bootstrap": 100,
        "alpha": 0.05,
    }
    found = 0
    for seed in range(3):
        rng = np.random.default_rng(seed)
        moving, _, _ = follow(
            series_of(synthetic(24.15, 2.0, seed))[0], params, 0.0, rng
        )
        found += int(moving["drifts"] and abs(moving["own_period_h"] - 24.15) < 0.05)
        still, _, _ = follow(series_of(synthetic(24.0, 2.0, seed))[0], params, 0.0, rng)
        found += int(still["movement"] == "steady")
        jump, _, _ = follow(
            series_of(synthetic(24.0, 2.0, seed, jump_h=5.0))[0], params, 0.0, rng
        )
        found += int(jump["movement"] == "jump" and abs(jump["jump_h"] - 5) < 1.5)
    return ctx.power_result(
        9, found, minimum=7, detail="drift, jump and steadiness told apart"
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Sixty days of a rhythm of 24.15 hours, a day in seven missing."""
    return {"activity": synthetic(24.15, 2.0, 1)}, {
        "permutations": 200,
        "bootstrap": 100,
        "zone": "UTC",
    }
