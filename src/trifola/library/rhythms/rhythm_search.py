# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Is there a rhythm, and at what period? A search over a whole range of periods.

Looking for a rhythm at one period only (24 hours, say) and finding none
says nothing about the others: organisms have rhythms faster than a day
(ultradian), slower (infradian), and electrical oscillations of minutes
and seconds. This node searches every period from *Shortest period* to
*Longest period* and reports the peaks that stand out of the spectrum's
continuum, with their significance, for each channel of an activity (from
*Activity index*, or *Remove environment*) or of evenly sampled
recordings.

**How a peak is judged.** The spectrum is computed on the series as it is,
holes included (left empty, never filled). A slow series has a red
continuum: more power at long periods, rising smoothly. A rhythm is a
*line* above it. Each frequency's power is divided by the continuum there
(its running median over 0.8 octave), and the largest of these ratios is
compared with the largest ratio in *Surrogates* series made of the
continuum alone (same spectral shape, random phases, no line). So the
p value is paid for the search over all the periods at once, and does not
depend on the continuum being of one kind or another.

Phase-randomised surrogates are *not* the null here: they keep the
spectrum with its lines, so a rhythm present in the data is present in
every surrogate, and can never be found.

**What else is said for each peak:**

* ``resolution_h``, how precisely the period is known: about P²/T for a
  recording of length T (ten days cannot tell 24 h from 24.5 h);
* ``window``, the height of the spectral window there: the spectrum of
  the gaps alone. Recordings interrupted at regular times have peaks of
  their own at those periods; a peak where the window reaches 0.25 is
  flagged as possibly the gaps' (``alias``; guardrail ``rhythm.window``);
* ``near``, when the peak falls within its resolution of 12 h, 24 h or a
  week.

A period longer than a third of the recording is not sought (guardrail
``rhythm.cycles``): fewer than three cycles cannot be told from drift. A
period shorter than two windows of the activity cannot be seen at all. Each
peak's p value already pays for the search over all the periods; with
several channels they are corrected across channels (Benjamini-Hochberg),
rank by rank. The spectrum itself is handed on, ready to plot.

*Preset* fills the range for common questions: circadian (20 to 28 h),
ultradian (1 to 20 h), infradian (28 h to 10 days), and the three families
of oscillation of *S. commune* (Adamatzky 2023), which need an activity
fine enough to show them.

Review of the station's ``rhythm_search.py``: the same statistic (power
over the continuum, maximum over the periods) and the same lesson about
phase-randomised surrogates. Changed: the null draws the continuum's own
shape instead of fitting an AR(1) (a 1/f continuum would make AR(1) too
lenient at long periods); the spectral window flags peaks instead of
comparing powers on different scales; the longest period follows the
recording's length.
"""

from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, PowerResult, Problem, Table, Verdict
from trifola_sdk import wording as plain
from trifola_sdk.activity import Activity, series_of
from trifola_sdk.nulls import benjamini_hochberg, empirical_p
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section

from ._spectra import (
    WINDOW_ALIAS,
    background,
    continuum_surrogate,
    in_range,
    near_reference,
    peaks_of,
    periodogram,
)
from ._words import BACKGROUND

NODE = {
    "id": "trifola.rhythms.rhythm_search",
    "name": "Rhythm search",
    "category": "Rhythms",
    "summary": {
        "does": "Searches a whole range of periods for a rhythm.",
        "when": "When you do not know whether there is a rhythm, or at what period.",
        "gives": "The peaks of the spectrum, and whether any beats chance.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "vaughan2005",
            "role": "adapted",
            "note": (
                "a peak's power over the continuum, maximum over all periods; here "
                "the continuum is a running median and its surrogates"
            ),
        },
        {
            "key": "deeming1975",
            "role": "method",
            "note": (
                "the spectral window: the spectrum of the gaps alone, where the "
                "sampling pattern makes peaks"
            ),
        },
        {
            "key": "theiler1992",
            "role": "background",
            "note": (
                "phase-randomised surrogates keep the lines, so a rhythm could "
                "never be found against them"
            ),
        },
        {
            "key": "benjamini1995",
            "role": "method",
            "note": "the correction across channels",
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": "the p value from surrogate series, counting the observed one",
        },
        {
            "key": "adamatzky2023",
            "role": "background",
            "note": (
                "the three families of oscillation of S. commune that one preset "
                "searches"
            ),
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
        "peaks": {
            "type": "Table",
            "label": "Peaks",
            "description": (
                "One row per peak of the spectrum: its period, its "
                "height, and whether it beats chance."
            ),
        },
        "spectrum": {
            "type": "Table",
            "label": "Spectrum",
            "description": (
                "The power at every period, with the background it is compared with."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether there is a rhythm, at any period searched, beyond chance."
            ),
            "answers": {
                "a rhythm beyond the continuum in k of n channels": (
                    "A rhythm stronger than the "
                    "background of slow fluctuations "
                    "would give, in k of the n "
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
        "preset": {
            "type": "choice",
            "default": "custom",
            "choices": [
                "custom",
                "circadian",
                "ultradian",
                "infradian",
                "S. commune, fast (Adamatzky 2023)",
                "S. commune, slow (Adamatzky 2023)",
                "S. commune, very slow (Adamatzky 2023)",
            ],
            "fills": {
                "circadian": {"min_period_h": 20.0, "max_period_h": 28.0},
                "ultradian": {"min_period_h": 1.0, "max_period_h": 20.0},
                "infradian": {"min_period_h": 28.0, "max_period_h": 240.0},
                "S. commune, fast (Adamatzky 2023)": {
                    "min_period_h": 0.002777777777777778,
                    "max_period_h": 0.08333333333333333,
                },
                "S. commune, slow (Adamatzky 2023)": {
                    "min_period_h": 0.03333333333333333,
                    "max_period_h": 2.0,
                },
                "S. commune, very slow (Adamatzky 2023)": {
                    "min_period_h": 0.5,
                    "max_period_h": 24.0,
                },
            },
            "label": "Preset",
            "description": (
                "Ranges of periods known in biology; choosing one fills in the range."
            ),
        },
        "min_period_h": {
            "type": "float",
            "default": 1.0,
            "min": 0.0001,
            "unit": "h",
            "label": "Shortest period",
            "description": "The shortest period searched.",
        },
        "max_period_h": {
            "type": "float",
            "default": 72.0,
            "min": 0.0002,
            "unit": "h",
            "label": "Longest period",
            "description": "The longest period searched.",
        },
        "peaks": {
            "type": "int",
            "default": 5,
            "min": 1,
            "label": "Peaks reported",
            "description": "How many peaks are reported per channel.",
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
    },
    "guardrails": [
        "rhythm.cycles",
        "rhythm.window",
        "fdr.default",
        "segments.declared",
    ],
    "power_check": "power",
    "example": "example",
}

SPECTRUM_POINTS = 3000
"""Points of the spectrum handed on per channel at most (log-spaced)."""


def search(
    series: Activity,
    low_h: float,
    high_h: float,
    most: int,
    surrogates: int,
    rng: np.random.Generator,
) -> tuple[list[dict[str, Any]], pd.DataFrame, dict[str, float]]:
    """One series: its peaks, its spectrum, and the null of the largest ratio."""
    spectrum = periodogram(series)
    mask = in_range(spectrum, low_h, high_h)
    if not mask.any():
        raise Problem(
            f"No frequency of {series.channel} lies in the range searched.",
            why="The range is set by Shortest and Longest period.",
            fix="Widen the range, or use a longer recording.",
        )
    continuum = background(spectrum.frequency, spectrum.power)
    ratio = spectrum.power / continuum
    null = np.empty(surrogates)
    for k in range(surrogates):
        copy = Activity(
            series.channel,
            series.t,
            continuum_surrogate(series, rng),
            series.segment,
            series.step,
        )
        other = periodogram(copy)
        null[k] = float(
            np.max((other.power / background(other.frequency, other.power))[mask])
        )
    rows = []
    for rank, i in enumerate(peaks_of(spectrum, ratio, mask, most), start=1):
        period_h = 1 / spectrum.frequency[i] / 3600
        resolution_h = (
            period_h**2 / (spectrum.span_s / 3600) if spectrum.span_s else np.nan
        )
        rows.append(
            {
                "channel": series.channel,
                "rank": rank,
                "period_h": float(period_h),
                "ratio": float(ratio[i]),
                "amplitude": float(np.sqrt(spectrum.power[i])),
                "resolution_h": float(resolution_h),
                "window": float(spectrum.window[i]),
                "alias": bool(spectrum.window[i] >= WINDOW_ALIAS),
                "near": near_reference(period_h, resolution_h),
                "p": empirical_p(float(ratio[i]), null) if surrogates else np.nan,
            }
        )
    keep = np.flatnonzero(mask)
    if len(keep) > SPECTRUM_POINTS:
        spots = np.unique(
            np.searchsorted(
                spectrum.frequency[keep],
                np.geomspace(
                    spectrum.frequency[keep][0],
                    spectrum.frequency[keep][-1],
                    SPECTRUM_POINTS,
                ),
            ).clip(0, len(keep) - 1)
        )
        keep = keep[spots]
    table = pd.DataFrame(
        {
            "channel": series.channel,
            "period_h": 1 / spectrum.frequency[keep] / 3600,
            "power": spectrum.power[keep],
            "continuum": continuum[keep],
            "ratio": ratio[keep],
            "window": spectrum.window[keep],
        }
    )
    summary = {
        "null_p95": float(np.percentile(null, 95)) if surrogates else np.nan,
        "span_h": spectrum.span_s / 3600,
    }
    return rows, table, summary


def range_for(
    series: list[Activity], low_h: float, high_h: float, ctx: Context
) -> tuple[float, float]:
    """The range searched: three cycles at most, two windows at least."""
    if low_h >= high_h:
        raise Problem(
            "The shortest period is not shorter than the longest.",
            why="The search runs over periods between the two.",
            fix="Make Shortest period smaller than Longest period.",
        )
    span_h = min(s.span_s for s in series) / 3600
    finest_h = max(s.step for s in series) * 2 / 3600
    if high_h <= finest_h:
        raise Problem(
            f"The series are sampled every {finest_h * 1800:g} s: no period "
            f"under {finest_h:.4g} h can be seen.",
            why="A rhythm needs at least two samples per cycle.",
            fix="Raise Shortest period, or make the activity with shorter windows.",
        )
    if low_h < finest_h:
        ctx.log(
            f"periods under {finest_h:.4g} h cannot be seen: the search starts there"
        )
        low_h = finest_h
    longest = span_h / 3
    ctx.guard(
        "rhythm.cycles",
        high_h <= longest,
        f"the recording spans {span_h:.4g} h: periods are sought up to {longest:.4g} h "
        f"(three cycles), not {high_h:.4g} h",
    )
    high_h = min(high_h, longest)
    if high_h <= low_h:
        raise Problem(
            f"The recording ({span_h:.4g} h) is too short for periods of "
            f"{low_h:.4g} h or more.",
            why="A rhythm is believed only over three cycles at least.",
            fix="Lower Longest period, or use a longer recording.",
        )
    return low_h, high_h


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Search every channel for lines above its continuum."""
    series = series_of(
        inputs.get("activity"), inputs.get("recordings"), inputs.get("recording")
    )
    low_h, high_h = range_for(
        series, params["min_period_h"], params["max_period_h"], ctx
    )
    ctx.guard(
        "fdr.default",
        params["fdr"] or len(series) == 1,
        f"{len(series)} channels tested without correcting for their number",
    )
    rng = np.random.default_rng(ctx.seed)
    rows, spectra, summaries = [], [], {}
    for k, one in enumerate(series):
        ctx.progress(k / len(series), one.channel)
        ctx.check_cancelled()
        found, table, summary = search(
            one, low_h, high_h, params["peaks"], params["surrogates"], rng
        )
        rows.extend(found)
        spectra.append(table)
        summaries[one.channel] = summary
    peaks = pd.DataFrame(
        rows,
        columns=[
            "channel",
            "rank",
            "period_h",
            "ratio",
            "amplitude",
            "resolution_h",
            "window",
            "alias",
            "near",
            "p",
        ],
    )
    # each peak's p already pays for the search over all the periods; the
    # correction is across channels, rank by rank
    peaks["q"] = np.nan
    tested = peaks["p"].notna()
    for _, same in peaks[tested].groupby("rank"):
        p = same["p"].to_numpy()
        peaks.loc[same.index, "q"] = benjamini_hochberg(p) if params["fdr"] else p
    peaks["rhythm"] = tested & (peaks["q"] < params["alpha"])
    for _, row in peaks[peaks["rhythm"] & peaks["alias"]].iterrows():
        ctx.guard(
            "rhythm.window",
            False,
            f"{row['channel']}: the peak at {row['period_h']:.4g} h falls where the "
            f"gaps alone have power ({row['window']:.2f}): it may be theirs",
        )
    with_rhythm = sorted({str(c) for c in peaks.loc[peaks["rhythm"], "channel"]})
    judged = len(series) if params["surrogates"] else 0
    outcome = (
        "not tested"
        if judged == 0
        else f"a rhythm beyond the continuum in {len(with_rhythm)} of {judged} "
        "channel(s)"
    )
    best = peaks[peaks["rhythm"]].sort_values("q").head(1)
    verdict = Verdict(
        test="spectral lines over the continuum, against continuum surrogates",
        outcome=outcome,
        statistic=float(best["ratio"].iloc[0]) if len(best) else None,
        p=float(best["q"].iloc[0]) if len(best) else None,
        caveats=tuple(
            f"{r['channel']}: {r['period_h']:.4g} h may come from the gaps"
            for _, r in peaks[peaks["rhythm"] & peaks["alias"]].iterrows()
        ),
        power_checked=True,
        correction="Benjamini-Hochberg" if params["fdr"] and len(series) > 1 else "",
    )
    paragraphs = [
        say(
            "Periods from {low:.4g} to {high:.4g} h searched; each peak's height over "
            "the continuum compared with {n} series of the continuum alone: {outcome}.",
            low=low_h,
            high=high_h,
            n=params["surrogates"],
            outcome=say("not tested")
            if judged == 0
            else say(
                "a rhythm beyond the continuum in {found} of {judged} channel(s)",
                found=len(with_rhythm),
                judged=judged,
            ),
        )
    ]
    for _, row in peaks[peaks["rhythm"]].iterrows():
        paragraphs.append(
            say(
                "{channel}: a rhythm at {period:.4g} ± {resolution:.2g} h, {ratio:.1f} "
                "times the continuum (q = {q:.3g}).",
                channel=row["channel"],
                period=row["period_h"],
                resolution=row["resolution_h"],
                ratio=row["ratio"],
                q=row["q"],
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say(
            "Rhythm search: {label}",
            label=series[0].channel if len(series) == 1 else f"{len(series)} channels",
        ),
        subject=", ".join(s.channel for s in series),
        paragraphs=paragraphs,
        numbers=[
            number(
                say("Channels with a rhythm"),
                say("{found} of {judged}", found=len(with_rhythm), judged=judged),
                key=True,
            )
        ],
        verdict=verdict,
        data={"peaks": peaks.replace({np.nan: None}).to_dict("records")},
    )
    ctx.log(outcome)
    ctx.headline(
        "Not tested: no channel long enough to search"
        if judged == 0
        else f"A rhythm of {plain.periods(peaks.loc[peaks['rhythm'], 'period_h'])} in "
        f"{plain.share(len(with_rhythm), judged, 'channel')}, {BACKGROUND}"
        if with_rhythm
        else f"No rhythm {BACKGROUND} ({plain.counted(judged, 'channel')} searched)"
    )
    label = series[0].channel if len(series) == 1 else f"{len(series)} channels"
    return {
        "peaks": Table.of(peaks, {"period_h": "h", "resolution_h": "h"}, label=label),
        "spectrum": Table.of(
            pd.concat(spectra, ignore_index=True), {"period_h": "h"}, label=label
        ),
        "verdict": verdict,
        "section": section,
    }


def synthetic(amplitude: float, seed: int, days: int = 14, gaps: bool = True) -> Table:
    """Activity every 10 minutes: red noise, a 24-hour sawtooth of ``amplitude``."""
    rng = np.random.default_rng(seed)
    step = 600.0
    n = int(days * 86400 / step)
    t = 1_764_547_200.0 + step / 2 + step * np.arange(n)
    noise = np.zeros(n)
    shocks = rng.normal(0, 1, n)
    for i in range(1, n):
        noise[i] = 0.95 * noise[i - 1] + shocks[i]
    phase = np.mod((t - t[0]) / 86400, 1.0)
    saw = np.where(phase < 0.25, phase / 0.25, 1 - (phase - 0.25) / 0.75) - 0.5
    values = noise + amplitude * 2 * saw
    segment = np.zeros(n, dtype=np.int64)
    if gaps:
        cut = rng.choice(n - 200, 6, replace=False)
        for k, c in enumerate(sorted(cut)):
            values[c : c + int(rng.integers(6, 60))] = np.nan
            segment[c:] = k + 1
    segment[~np.isfinite(values)] = -1
    frame = pd.DataFrame(
        {"t": t, "activity": values, "segment": segment, "channel": "channel"}
    )
    return Table.of(frame, {"activity": "µV"}, label="synthetic", step_s=step)


def power(ctx: Context) -> PowerResult:
    """A daily sawtooth under red noise is found; red noise alone gives nothing."""
    found = 0
    for seed in range(3):
        for amplitude in (6.0, 0.0):
            series = series_of(synthetic(amplitude, seed))
            rows, _, _ = search(
                series[0], 1.0, 72.0, 3, 60, np.random.default_rng(seed)
            )
            hit = any(
                r["p"] < 0.05 and abs(r["period_h"] - 24) <= r["resolution_h"]
                for r in rows
            )
            anything = any(r["p"] < 0.05 for r in rows)
            found += int(hit) if amplitude else int(not anything)
    return ctx.power_result(6, found, minimum=5, detail="rhythm found, noise not")


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two weeks of activity with a daily sawtooth under red noise, and gaps."""
    return {"activity": synthetic(6.0, 1)}, {"surrogates": 60}
