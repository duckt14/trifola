# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""A second peak in the spectrum: a harmonic of the first, or a rhythm of its own?

A rhythm that is not a sinusoid (a quick rise and a slow fall, a plateau)
shows in the spectrum as its fundamental *and* peaks at a half, a third, a
quarter of its period: its harmonics. They are not further rhythms, only
the way a spectrum describes a shape; reporting one as a second rhythm is a
mistake. But an independent oscillator could also fall near such a period.
Given the *Fundamental* (24 h, say) and the *Candidate* (8 h), the node puts
four questions to each channel:

1. **exact ratio**: a harmonic lies at exactly fundamental / n. The two
   peaks are located precisely, and the candidate's distance from the
   nearest fundamental / n is compared with its resolution (P²/T);
2. **locked phase**: a harmonic's phase moves with the fundamental's,
   so that phase(harmonic) - n·phase(fundamental) stays constant from one
   window of *Window* cycles to the next. Its concentration (R) is compared
   with that of as many random angles;
3. **amplitudes together**: a harmonic grows and fades with its fundamental
   (Spearman correlation of the two amplitudes, window by window);
4. **survival**: with the fundamental and its harmonics up to *Harmonics
   removed* taken away (the whole periodic shape, not one sinusoid), does a
   line remain at the candidate? A harmonic vanishes by construction; an
   independent rhythm, not at an exact multiple, remains. Its height over
   the continuum is compared with series of the continuum alone.

**The verdict, and when there is none.** *Harmonic* when the ratio is
exact, the phase locked and nothing survives; *independent* when a line
survives at a ratio that is not exact; otherwise *undetermined*, with the
reason. Before trusting a missing lock, the node checks that it could have
seen one: it makes a sawtooth at the fundamental, of the amplitude found,
with the noise found, at the same instants and with the same gaps, and
asks whether the phase lock shows (*Power realisations*). If it shows in
fewer than 60% of them, a missing lock means nothing, and the verdict
says *undetermined*.

Review of the station's ``ultradian_rhythm.py``: the four tests and the
power check are the station's. Changed: the windows do not overlap, so
amplitudes and phases are independent window to window; the phase-lock
null is uniform angles (permuting the angles leaves R unchanged, a mistake
the station had found and left in place); survival is measured over the
continuum, not against phase-randomised surrogates, which keep the line.
"""

from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from trifola_sdk import Context, PowerResult, Problem, Table, Verdict
from trifola_sdk import wording as plain
from trifola_sdk.activity import Activity, series_of
from trifola_sdk.nulls import empirical_p
from trifola_sdk.report import say
from trifola_sdk.report import section as report_section

from ._spectra import background, component, continuum_surrogate, periodogram

NODE = {
    "id": "trifola.rhythms.harmonic_test",
    "name": "Harmonic or independent",
    "category": "Rhythms",
    "summary": {
        "does": (
            "Tells whether a second peak of the spectrum is a "
            "harmonic of the first or a rhythm of its own."
        ),
        "when": "When the spectrum shows two peaks, such as 24 h and 8 h.",
        "gives": "Four tests per channel, and the answer.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "vaughan2005",
            "role": "adapted",
            "note": (
                "a line judged against the continuum around it; here the continuum "
                "is measured, not assumed a power law"
            ),
        },
        {
            "key": "spearman1904",
            "role": "method",
            "note": "whether the two amplitudes grow and fade together",
        },
        {
            "key": "theiler1992",
            "role": "background",
            "note": (
                "phase-randomised surrogates keep the line, so survival is judged "
                "over the continuum"
            ),
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": "p values from simulated series, counting the observed one",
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
        "channels": {
            "type": "Table",
            "label": "Channel by channel",
            "description": (
                "One row per channel: the four tests that tell a harmonic"
                " from a rhythm of its own."
            ),
        },
        "windows": {
            "type": "Table",
            "label": "Window by window",
            "description": (
                "The two rhythms window by window: their sizes and the "
                "difference of their phases."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether the second rhythm is a harmonic of the first or "
                "a rhythm of its own."
            ),
            "answers": {
                "harmonic in k of n channels": (
                    "The second rhythm is a harmonic of the main one: part of "
                    "its shape, not a rhythm of its own."
                ),
                "independent in k of n channels": (
                    "The second rhythm is a rhythm of its own."
                ),
                "undetermined in k of n channels": (
                    "The tests disagree: neither clearly a harmonic nor clearly "
                    "a rhythm of its own."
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
        "fundamental_h": {
            "type": "float",
            "default": 24.0,
            "min": 0.0001,
            "unit": "h",
            "label": "Fundamental",
            "description": "The period of the main rhythm.",
        },
        "candidate_h": {
            "type": "float",
            "default": 8.0,
            "min": 0.0001,
            "unit": "h",
            "label": "Candidate",
            "description": "The period of the second peak.",
        },
        "window_cycles": {
            "type": "float",
            "default": 5.0,
            "min": 1.0,
            "label": "Window (cycles of the fundamental)",
            "description": "How many cycles of the main rhythm each window holds.",
        },
        "harmonics": {
            "type": "int",
            "default": 6,
            "min": 1,
            "max": 20,
            "label": "Harmonics removed",
            "description": (
                "How many harmonics of the main rhythm are removed before testing."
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
        "power_realisations": {
            "type": "int",
            "default": 12,
            "min": 0,
            "label": "Power realisations",
            "description": "How many simulated rhythms check the test's power.",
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

SEARCH = 0.12
"""Each peak is located within 12% of the period given."""

ENOUGH_POWER = 0.6
"""The phase lock must show in this share of the power realisations."""

ANGLES = 2000
"""Random angle sets for the phase-lock null."""


def locate(series: Activity, period_s: float) -> float:
    """The period of the highest peak within 12% of the one given."""
    spectrum = periodogram(series, pad=8)
    period = 1 / spectrum.frequency
    near = (period >= period_s * (1 - SEARCH)) & (period <= period_s * (1 + SEARCH))
    if not near.any():
        return float("nan")
    inside = np.flatnonzero(near)
    return float(period[inside[np.argmax(spectrum.power[inside])]])


def windows_of(
    series: Activity, fundamental_s: float, order: int, cycles: float
) -> pd.DataFrame:
    """Amplitude and phase of the fundamental and its harmonic, window by window."""
    length = cycles * fundamental_s
    known = np.isfinite(series.values)
    t, y = series.t[known], series.values[known]
    rows = []
    start = float(t[0])
    while start + length <= t[-1] + series.step:
        inside = (t >= start) & (t < start + length)
        if inside.sum() >= 0.5 * length / series.step:
            a1, p1 = component(t[inside], y[inside], fundamental_s)
            an, pn = component(t[inside], y[inside], fundamental_s / order)
            rows.append(
                {
                    "start": start,
                    "amplitude_fundamental": a1,
                    "amplitude_harmonic": an,
                    "phase_difference": float(np.angle(np.exp(1j * (pn - order * p1)))),
                }
            )
        start += length
    return pd.DataFrame(
        rows,
        columns=[
            "start",
            "amplitude_fundamental",
            "amplitude_harmonic",
            "phase_difference",
        ],
    )


def resultant(angles: np.ndarray) -> float:
    """The length of the mean direction (0: scattered, 1: all alike)."""
    return (
        float(np.abs(np.mean(np.exp(1j * np.asarray(angles))))) if len(angles) else 0.0
    )


def lock_of(angles: np.ndarray, rng: np.random.Generator) -> tuple[float, float]:
    """R and its p against as many uniform random angles."""
    observed = resultant(angles)
    null = np.array(
        [resultant(rng.uniform(-np.pi, np.pi, len(angles))) for _ in range(ANGLES)]
    )
    return observed, empirical_p(observed, null)


def without_shape(series: Activity, fundamental_s: float, orders: int) -> np.ndarray:
    """The series less its periodic shape at the fundamental (all harmonics)."""
    known = np.isfinite(series.values)
    t = series.t[known]
    columns = [np.ones(len(t))]
    for order in range(1, orders + 1):
        omega = 2 * np.pi * order / fundamental_s
        columns.extend([np.cos(omega * t), np.sin(omega * t)])
    design = np.column_stack(columns)
    coefficients, *_ = np.linalg.lstsq(design, series.values[known], rcond=None)
    out = np.full(len(series.values), np.nan)
    out[known] = series.values[known] - design @ coefficients
    return out


def line_ratio(series: Activity, period_s: float) -> float:
    """The power over the continuum at the frequency nearest a period."""
    spectrum = periodogram(series, pad=8)
    ratio = spectrum.power / background(spectrum.frequency, spectrum.power)
    near = np.abs(1 / spectrum.frequency - period_s) <= period_s * 0.01
    if not near.any():
        near = np.zeros(len(ratio), dtype=bool)
        near[int(np.argmin(np.abs(1 / spectrum.frequency - period_s)))] = True
    return float(np.max(ratio[near]))


def examine(
    series: Activity, params: dict[str, Any], rng: np.random.Generator
) -> tuple[dict[str, Any], pd.DataFrame]:
    """The four tests, the power check, and the verdict, for one channel."""
    fundamental = locate(series, params["fundamental_h"] * 3600)
    candidate = locate(series, params["candidate_h"] * 3600)
    span = series.span_s
    order = max(round(fundamental / candidate), 1) if np.isfinite(candidate) else 0
    resolution = candidate**2 / span if span else np.inf
    distance = abs(candidate - fundamental / order) if order else np.inf
    exact = bool(order >= 2 and distance <= resolution)
    windows = windows_of(series, fundamental, max(order, 1), params["window_cycles"])
    cell: dict[str, Any] = {
        "channel": series.channel,
        "fundamental_h": fundamental / 3600,
        "candidate_h": candidate / 3600,
        "order": order,
        "distance_h": distance / 3600,
        "resolution_h": resolution / 3600,
        "exact": exact,
        "windows": len(windows),
        "lock_r": np.nan,
        "lock_p": np.nan,
        "locked": False,
        "amplitude_rho": np.nan,
        "amplitude_p": np.nan,
        "survival_ratio": np.nan,
        "survival_p": np.nan,
        "survives": False,
        "lock_power": np.nan,
        "verdict": "undetermined",
        "reason": "",
    }
    if order < 2:
        cell["reason"] = "the candidate is not shorter than the fundamental"
        return cell, windows
    if len(windows) >= 3:
        r, p = lock_of(windows["phase_difference"].to_numpy(), rng)
        cell.update({"lock_r": r, "lock_p": p, "locked": bool(p < params["alpha"])})
        rho, p_rho = stats.spearmanr(
            windows["amplitude_fundamental"], windows["amplitude_harmonic"]
        )
        cell.update({"amplitude_rho": float(rho), "amplitude_p": float(p_rho)})
    rest = Activity(
        series.channel,
        series.t,
        without_shape(series, fundamental, params["harmonics"]),
        series.segment,
        series.step,
    )
    observed = line_ratio(rest, candidate)
    null = [
        line_ratio(
            Activity(
                series.channel,
                series.t,
                continuum_surrogate(rest, rng),
                series.segment,
                series.step,
            ),
            candidate,
        )
        for _ in range(params["surrogates"])
    ]
    if null:
        p = empirical_p(observed, np.asarray(null))
        cell.update(
            {
                "survival_ratio": observed,
                "survival_p": p,
                "survives": bool(p < params["alpha"]),
            }
        )
    cell["lock_power"] = lock_power(series, fundamental, order, params, rng)
    powerful = np.isfinite(cell["lock_power"]) and cell["lock_power"] >= ENOUGH_POWER
    if cell["survives"] and not exact:
        cell["verdict"], cell["reason"] = (
            "independent",
            "a line remains, not at an exact multiple",
        )
    elif exact and cell["locked"] and not cell["survives"]:
        cell["verdict"], cell["reason"] = (
            "harmonic",
            "exact ratio, locked phase, nothing remains",
        )
    elif not powerful and not cell["locked"]:
        cell["reason"] = (
            "a true harmonic of this size would not show its lock here either"
            if np.isfinite(cell["lock_power"])
            else "too few windows to test the lock"
        )
    else:
        cell["reason"] = "the tests disagree"
    return cell, windows.assign(channel=series.channel)


def lock_power(
    series: Activity,
    fundamental_s: float,
    order: int,
    params: dict[str, Any],
    rng: np.random.Generator,
) -> float:
    """The share of sawtooths, as large and as noisy as the data, whose lock shows."""
    if params["power_realisations"] == 0:
        return float("nan")
    known = np.isfinite(series.values)
    t = series.t[known]
    amplitude, _ = component(t, series.values[known], fundamental_s)
    noise = float(np.nanstd(without_shape(series, fundamental_s, params["harmonics"])))
    shown = 0
    tried = 0
    for _ in range(params["power_realisations"]):
        phase = np.mod(series.t / fundamental_s, 1.0)
        wave = (
            amplitude
            * 2
            * (np.where(phase < 0.2, phase / 0.2, 1 - (phase - 0.2) / 0.8) - 0.5)
        )
        values = np.where(known, wave + rng.normal(0, noise, len(wave)), np.nan)
        fake = Activity(series.channel, series.t, values, series.segment, series.step)
        windows = windows_of(fake, fundamental_s, order, params["window_cycles"])
        if len(windows) < 3:
            continue
        tried += 1
        shown += int(
            lock_of(windows["phase_difference"].to_numpy(), rng)[1] < params["alpha"]
        )
    return shown / tried if tried else float("nan")


def in_words(text: str) -> Any:
    """A verdict or a reason, as a sentence the report can translate."""
    words = {
        "harmonic": say("Harmonic"),
        "independent": say("Independent"),
        "undetermined": say("Undetermined"),
        "a line remains, not at an exact multiple": say(
            "a line remains, not at an exact multiple"
        ),
        "exact ratio, locked phase, nothing remains": say(
            "exact ratio, locked phase, nothing remains"
        ),
        "a true harmonic of this size would not show its lock here either": say(
            "a true harmonic of this size would not show its lock here either"
        ),
        "too few windows to test the lock": say("too few windows to test the lock"),
        "the tests disagree": say("the tests disagree"),
        "the candidate is not shorter than the fundamental": say(
            "the candidate is not shorter than the fundamental"
        ),
    }
    return words.get(text, text)


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Examine every channel."""
    series = series_of(
        inputs.get("activity"), inputs.get("recordings"), inputs.get("recording")
    )
    if params["candidate_h"] >= params["fundamental_h"]:
        raise Problem(
            "The candidate is not shorter than the fundamental.",
            why="A harmonic is a faster rhythm: its period is a fraction of "
            "the fundamental's.",
            fix="Give the shorter period as Candidate.",
        )
    rng = np.random.default_rng(ctx.seed)
    cells, frames = [], []
    for k, one in enumerate(series):
        ctx.progress(k / len(series), one.channel)
        ctx.check_cancelled()
        cycles = one.span_s / (params["fundamental_h"] * 3600)
        ctx.guard(
            "rhythm.cycles",
            cycles >= 3 * params["window_cycles"],
            f"{one.channel} spans {cycles:.1f} cycles: fewer than three windows of "
            f"{params['window_cycles']:g} cycles to compare phases in",
        )
        cell, windows = examine(one, params, rng)
        cells.append(cell)
        frames.append(windows)
    table = pd.DataFrame(cells)
    counts = {
        v: int((table["verdict"] == v).sum())
        for v in ("harmonic", "independent", "undetermined")
    }
    outcome = (
        f"harmonic in {counts['harmonic']}, independent in {counts['independent']}, "
        f"undetermined in {counts['undetermined']} of {len(table)} channel(s)"
    )
    verdict = Verdict(
        test="exact ratio, phase lock, amplitude correlation, survival after the shape",
        outcome=outcome,
        statistic=float(table["lock_r"].max())
        if table["lock_r"].notna().any()
        else None,
        p=None,
        caveats=tuple(
            f"{r['channel']}: {r['reason']}"
            for _, r in table.iterrows()
            if r["verdict"] == "undetermined"
        ),
        power_checked=True,
        correction="",
    )
    paragraphs = [
        say(
            "Is the peak near {candidate:g} h a harmonic of {fundamental:g} h, or a "
            "rhythm of its own? {outcome}.",
            candidate=params["candidate_h"],
            fundamental=params["fundamental_h"],
            outcome=say(
                "Harmonic in {h}, independent in {i}, undetermined in {u} of {n} "
                "channel(s)",
                h=counts["harmonic"],
                i=counts["independent"],
                u=counts["undetermined"],
                n=len(table),
            ),
        )
    ]
    for _, row in table.iterrows():
        paragraphs.append(
            say(
                "{channel}: candidate at {candidate:.4g} h, {distance:.3g} h from the "
                "fundamental / {order} (resolution {resolution:.3g} h); phase lock R = "
                "{r:.2f} (p = {p:.3g}); a line {remains} after the shape is removed. "
                "{verdict}: {reason}.",
                channel=row["channel"],
                candidate=row["candidate_h"],
                distance=row["distance_h"],
                order=int(row["order"]),
                resolution=row["resolution_h"],
                r=row["lock_r"] if np.isfinite(row["lock_r"]) else 0.0,
                p=row["lock_p"] if np.isfinite(row["lock_p"]) else 1.0,
                remains=say("remains") if row["survives"] else say("does not remain"),
                verdict=in_words(row["verdict"]),
                reason=in_words(row["reason"]),
            )
        )
    label = series[0].channel if len(series) == 1 else f"{len(series)} channels"
    section = report_section(
        ctx,
        NODE,
        params,
        say("Harmonic or independent: {label}", label=label),
        subject=", ".join(s.channel for s in series),
        paragraphs=paragraphs,
        verdict=verdict,
        data={"channels": table.replace({np.nan: None}).to_dict("records")},
    )
    ctx.log(outcome)
    candidate = plain.duration(params["candidate_h"] * 3600)
    fundamental = plain.duration(params["fundamental_h"] * 3600)
    words = {
        "harmonic": f"a harmonic of the {fundamental} one, part of its shape",
        "independent": "a rhythm of its own",
        "undetermined": "neither clearly a harmonic nor clearly its own",
    }
    first = str(table["verdict"].iloc[0]) if len(table) else ""
    ctx.headline(
        f"The {candidate} rhythm is {words.get(first, 'not judged')}"
        if len(table) == 1
        else f"The {candidate} rhythm against the {fundamental} one: "
        + ", ".join(
            f"{kind} in {plain.share(counts[kind], len(table), 'channel')}"
            for kind in words
            if counts[kind]
        )
    )
    return {
        "channels": Table.of(
            table, {"fundamental_h": "h", "candidate_h": "h"}, label=label
        ),
        "windows": Table.of(
            pd.concat(frames, ignore_index=True), {"start": "s"}, label=label
        ),
        "verdict": verdict,
        "section": section,
    }


def synthetic(kind: str, seed: int, days: int = 40) -> Table:
    """Activity every 10 minutes: a daily sawtooth, or a sinusoid and 8.4 h."""
    rng = np.random.default_rng(seed)
    step = 600.0
    n = int(days * 86400 / step)
    t = 1_764_547_200.0 + step / 2 + step * np.arange(n)
    phase = np.mod((t - 1_764_547_200.0) / 86400, 1.0)
    if kind == "harmonic":
        values = 3 * (np.where(phase < 0.2, phase / 0.2, 1 - (phase - 0.2) / 0.8) - 0.5)
    else:
        values = 1.5 * np.cos(2 * np.pi * phase) + 0.6 * np.cos(
            2 * np.pi * (t - t[0]) / (8.4 * 3600) + rng.uniform(0, 6.28)
        )
    noise = np.zeros(n)
    shocks = rng.normal(0, 0.5, n)
    for i in range(1, n):
        noise[i] = 0.7 * noise[i - 1] + shocks[i]
    values = values + noise
    values[int(n * 0.5) : int(n * 0.52)] = np.nan
    segment = np.where(np.isfinite(values), (np.arange(n) > n * 0.52).astype(int), -1)
    frame = pd.DataFrame(
        {"t": t, "activity": values, "segment": segment, "channel": "channel"}
    )
    return Table.of(frame, {"activity": "µV"}, label=f"synthetic {kind}", step_s=step)


def power(ctx: Context) -> PowerResult:
    """A sawtooth's third harmonic is called a harmonic; an 8.4 h rhythm independent."""
    params = {
        "fundamental_h": 24.0,
        "candidate_h": 8.0,
        "window_cycles": 5.0,
        "harmonics": 6,
        "surrogates": 40,
        "power_realisations": 6,
        "alpha": 0.05,
    }
    found = 0
    for seed in range(2):
        rng = np.random.default_rng(seed)
        for kind in ("harmonic", "independent"):
            cell, _ = examine(series_of(synthetic(kind, seed))[0], params, rng)
            found += int(cell["verdict"] == kind)
    return ctx.power_result(
        4, found, minimum=3, detail="harmonic and independent told apart"
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Forty days of a daily sawtooth: its peak at 8 h is its third harmonic."""
    return {"activity": synthetic("harmonic", 1)}, {
        "surrogates": 40,
        "power_realisations": 6,
    }
