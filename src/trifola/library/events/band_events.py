# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Events in a frequency band, judged against the band's own coloured noise.

Electrical activity of plants and fungi comes at characteristic time
scales: seconds, minutes, hours. This node looks for events at one scale,
given as a frequency band: the signal is filtered to the band, and an event
is an excursion whose prominence passes ``k_sigma`` robust sigmas of the
band signal and whose width (at half prominence) lies within the durations
that belong to the band. Both polarities are searched.

Choose the band from what is looked for: ``f_low_hz`` and ``f_high_hz``,
with the duration limits, the refractory time and the noise block derived
from it when left at 0. *Preset* fills these fields with bands documented
in the literature (their source is in the preset's name); they stay
editable.

**Is the count more than noise?** Coloured noise crosses any threshold by
itself, and how often depends on its spectrum, not only on its size. Each
channel is therefore compared with ``surrogates`` copies of itself with the
same power spectrum and random phases, which go through the whole
procedure, the estimate of sigma included. The p value is empirical
(``(#surrogates with as many events or more + 1) / (N + 1)``), never a
ratio against a mean that may be below one. With several channels the p
values are corrected together (Benjamini-Hochberg; guardrail
``fdr.default``).

**Is the band measurable here?** A band whose slowest period does not fit
``required_periods`` times in the longest continuous stretch cannot be
estimated: its low edge is raised, and a band left too narrow (less than an
octave) is marked underdetermined and set aside from the verdict
(guardrail ``band.underdetermined``).

**What the events look like** (descriptive, not decisive): the median
prominence over the threshold (events hugging the threshold are the tail of
the noise; a population well above it is something else), the balance of
polarities and the symmetry (noise crossings are balanced and symmetric).

The samples must be evenly spaced (*Resample* first), and every step is
taken inside segments, never across a gap. Besides the events, the node
hands on the band-filtered recordings, for *Event shapes* or plots.

Review of the station's ``spike_detection.py`` (v2) to ``v5``: the method is
v5's (empirical p, Benjamini-Hochberg over every channel, effective band,
amplitude and shape profiles), with v4's sigma measured on the band signal
in blocks; v3's quality gating and v4's removal of the common component are
separate nodes here (*Block quality*, *Remove common mode*). Changed: the
band is free, not three fixed families; filters and surrogates work
segment by segment (v5 filled gaps before filtering); the effective band is
set on the longest continuous stretch, not on the day.
"""

from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from trifola_sdk import (
    Context,
    Events,
    PowerResult,
    Recording,
    RecordingSet,
    Table,
    Verdict,
)
from trifola_sdk import wording as plain
from trifola_sdk.filters import bandpass, segments_of
from trifola_sdk.filters import even_rate as rate_of
from trifola_sdk.problems import Problem
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section
from trifola_sdk.series import recording_from_arrays

from ._bands import (
    Band,
    band_sigma,
    benjamini_hochberg,
    detect,
    effective_low,
    empirical_p,
    phase_randomised,
)

NODE = {
    "id": "trifola.events.band_events",
    "name": "Band events",
    "category": "Events",
    "summary": {
        "does": (
            "Finds events in one frequency band, judged against that band's own noise."
        ),
        "when": (
            "When the activity you look for lives at a known time "
            "scale (fast spikes, slow waves)."
        ),
        "gives": (
            "The events found, a row per channel, and whether there "
            "are more than noise gives."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "butterworth1930",
            "role": "method",
            "note": "the band filter",
        },
        {
            "key": "kormylo1974",
            "role": "method",
            "note": (
                "the band filter applied forwards and backwards, without shifting "
                "the phase"
            ),
        },
        {
            "key": "hampel1974",
            "role": "method",
            "note": "the robust sigma of the band signal that sets the threshold",
        },
        {
            "key": "theiler1992",
            "role": "method",
            "note": (
                "surrogates with each channel's spectrum and random phases, through"
                " the whole procedure"
            ),
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": "the empirical p value, counting the observed channel",
        },
        {
            "key": "benjamini1995",
            "role": "method",
            "note": "the correction across channels",
        },
        {
            "key": "zar1999",
            "role": "method",
            "note": "the balance of polarities, by the exact binomial test",
        },
        {
            "key": "adamatzky2023",
            "role": "background",
            "note": "the three bands of S. commune that the presets fill",
        },
    ],
    "inputs": {
        "recording": {
            "type": "Recording",
            "label": "Recording",
            "optional": True,
            "description": (
                "One channel to look for events in; link this or Channels."
            ),
        },
        "recordings": {
            "type": "RecordingSet",
            "label": "Channels",
            "optional": True,
            "description": (
                "Several channels to look for events in, each on its own;"
                " link this or Recording."
            ),
        },
    },
    "outputs": {
        "events": {
            "type": "Events",
            "label": "Events",
            "description": (
                "The events found in the band: when, how large, which "
                "way, how long, how clear."
            ),
        },
        "channels": {
            "type": "Table",
            "label": "Channel by channel",
            "description": (
                "One row per channel: how many events, how many noise "
                "alone gives, the threshold."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether there are more events than the band's own noise would give."
            ),
            "answers": {
                "beyond noise in k of n channels": (
                    "There are more events than the "
                    "band's own noise would give, in k "
                    "of the n channels (0 of n: in "
                    "none)."
                ),
                "not tested": (
                    "Not tested: there was too little "
                    "to test (too few events, cycles or"
                    " windows)."
                ),
            },
        },
        "filtered": {
            "type": "RecordingSet",
            "label": "Band-filtered",
            "description": (
                "The channels filtered to the band, as recordings, to "
                "look at or analyse further."
            ),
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
                "S. commune, fast (Adamatzky 2023)",
                "S. commune, slow (Adamatzky 2023)",
                "S. commune, very slow (Adamatzky 2023)",
            ],
            "fills": {
                "S. commune, fast (Adamatzky 2023)": {
                    "f_low_hz": 0.0033333333333333335,
                    "f_high_hz": 0.1,
                    "min_duration_s": 10.0,
                    "max_duration_s": 150.0,
                    "refractory_s": 5.0,
                    "sigma_block_s": 600.0,
                },
                "S. commune, slow (Adamatzky 2023)": {
                    "f_low_hz": 0.0001388888888888889,
                    "f_high_hz": 0.008333333333333333,
                    "min_duration_s": 120.0,
                    "max_duration_s": 3600.0,
                    "refractory_s": 300.0,
                    "sigma_block_s": 3600.0,
                },
                "S. commune, very slow (Adamatzky 2023)": {
                    "f_low_hz": 1.1574074074074073e-05,
                    "f_high_hz": 0.0005555555555555556,
                    "min_duration_s": 1800.0,
                    "max_duration_s": 14400.0,
                    "refractory_s": 3600.0,
                    "sigma_block_s": 21600.0,
                },
            },
            "label": "Band preset",
            "description": (
                "Bands known for an organism; choosing one fills in the "
                "band. Custom: set it yourself."
            ),
        },
        "f_low_hz": {
            "type": "float",
            "default": 0.0001388888888888889,
            "min": 0.0,
            "unit": "Hz",
            "label": "Band: lowest frequency",
            "description": (
                "The slowest frequency of the band, in hertz (one cycle "
                "every 1/f seconds)."
            ),
        },
        "f_high_hz": {
            "type": "float",
            "default": 0.008333333333333333,
            "min": 0.0,
            "unit": "Hz",
            "label": "Band: highest frequency",
            "description": "The fastest frequency of the band, in hertz.",
        },
        "min_duration_s": {
            "type": "float",
            "default": 0.0,
            "min": 0.0,
            "unit": "s",
            "label": "Shortest event (0: from the band)",
            "description": "The shortest event kept; 0: from the band.",
        },
        "max_duration_s": {
            "type": "float",
            "default": 0.0,
            "min": 0.0,
            "unit": "s",
            "label": "Longest event (0: from the band)",
            "description": "The longest event kept; 0: from the band.",
        },
        "refractory_s": {
            "type": "float",
            "default": 0.0,
            "min": 0.0,
            "unit": "s",
            "label": "Least time between events (0: from the band)",
            "description": (
                "Two events closer than this count as one; 0: from the band."
            ),
        },
        "sigma_block_s": {
            "type": "float",
            "default": 0.0,
            "min": 0.0,
            "unit": "s",
            "label": "Noise measured in blocks of (0: from the band)",
            "description": (
                "The noise is measured in blocks of this length; 0: from the band."
            ),
        },
        "k_sigma": {
            "type": "float",
            "default": 4.0,
            "min": 1.0,
            "label": "Threshold, in robust sigmas of the band",
            "description": (
                "How far above the band's noise an event must rise, in "
                "robust standard deviations."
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
            "label": "Correct for several channels (Benjamini-Hochberg)",
            "description": (
                "With several tests at once, keep the share of false "
                "findings under the significance (Benjamini-Hochberg). "
                "Leave it on."
            ),
        },
        "required_periods": {
            "type": "float",
            "default": 3.0,
            "min": 1.0,
            "label": "Slowest periods that must fit in a stretch",
            "description": (
                "A stretch must hold at least this many cycles of the "
                "slowest frequency to be searched."
            ),
        },
    },
    "guardrails": ["band.underdetermined", "fdr.default", "segments.declared"],
    "power_check": "power",
    "example": "example",
}

HUGGING = 1.15
"""Median prominence under this many thresholds: the tail of the noise."""
DISTINCT = 1.5
"""Median prominence over this many thresholds: a population of its own."""


def analyse(
    recording: Recording,
    params: dict[str, Any],
    rng: np.random.Generator,
    surrogates: int,
) -> tuple[dict[str, Any], list[dict[str, Any]], np.ndarray]:
    """One channel: its events, its cell of the verdict, its band signal."""
    t, values = recording.arrays()
    rate = rate_of(t)
    pieces = segments_of(recording)
    longest = max(((t[p[-1]] - t[p[0]]) for p in pieces if len(p)), default=0.0)
    band = Band.from_params(params)
    low, underdetermined = effective_low(band, longest, params["required_periods"])
    used = Band(
        low,
        band.f_high,
        band.min_duration_s,
        band.max_duration_s,
        band.refractory_s,
        band.sigma_block_s,
    )
    filtered = bandpass(values, rate, low, band.f_high, pieces)
    sigma = band_sigma(filtered, rate, used.sigma_block_s)
    found = detect(filtered, rate, sigma, used, params["k_sigma"], pieces)
    null = np.empty(surrogates, dtype=int)
    for i in range(surrogates):
        shuffled = phase_randomised(values, pieces, rng)
        band_s = bandpass(shuffled, rate, low, band.f_high, pieces)
        sigma_s = band_sigma(band_s, rate, used.sigma_block_s)
        null[i] = len(detect(band_s, rate, sigma_s, used, params["k_sigma"], pieces))
    threshold = params["k_sigma"] * sigma
    prominences = np.array([e["prominence"] for e in found])
    polarities = np.array([e["polarity"] for e in found])
    ratio = (
        float(np.median(prominences / threshold))
        if len(found) and threshold > 0
        else np.nan
    )
    positive = int(np.sum(polarities > 0))
    cell = {
        "channel": recording.label,
        "events": len(found),
        "hours": float(sum(t[p[-1]] - t[p[0]] for p in pieces if len(p))) / 3600,
        "null_mean": float(null.mean()) if surrogates else np.nan,
        "enrichment": float(len(found) / null.mean())
        if surrogates and null.mean() > 0
        else np.nan,
        "p": empirical_p(len(found), null) if surrogates else np.nan,
        "sigma_uv": sigma,
        "threshold_uv": threshold,
        "f_low_used_hz": low,
        "raised": bool(low > band.f_low),
        "underdetermined": bool(underdetermined),
        "prominence_over_threshold": ratio,
        "amplitudes": "hugging the threshold"
        if ratio < HUGGING
        else "a population above it"
        if ratio > DISTINCT
        else "ambiguous"
        if np.isfinite(ratio)
        else "",
        "positive_share": positive / len(found) if len(found) else np.nan,
        "polarity_p": float(stats.binomtest(positive, len(found), 0.5).pvalue)
        if len(found)
        else np.nan,
        "median_symmetry": float(np.median([e["symmetry"] for e in found]))
        if found
        else np.nan,
    }
    rows = [
        {
            "t_start": float(t[e["start"]]),
            "t_end": float(t[e["stop"]]),
            "t_peak": float(t[e["peak"]]),
            "amplitude_uv": e["prominence"] * e["polarity"],
            "prominence_uv": e["prominence"],
            "polarity": int(e["polarity"]),
            "duration_s": e["duration_s"],
            "symmetry": e["symmetry"],
            "snr": e["snr"],
            "channel": recording.label,
        }
        for e in found
    ]
    return cell, rows, filtered


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Find the events of every channel and judge them against their nulls."""
    channels: list[Recording] = []
    if inputs.get("recordings") is not None:
        channels.extend(inputs["recordings"].recordings)
    if inputs.get("recording") is not None:
        channels.append(inputs["recording"])
    if not channels:
        raise Problem(
            "Nothing to analyse: no signal is linked.",
            why="This node works on the samples of a signal.",
            fix="Link a signal (from Load session or Select recordings) to "
            "Signal, or several to Signals.",
        )
    ctx.guard(
        "fdr.default",
        params["fdr"] or len(channels) == 1,
        f"{len(channels)} channels tested without correcting for their number",
    )
    rng = np.random.default_rng(ctx.seed)
    cells, rows, filtered = [], [], []
    for number_, recording in enumerate(channels):
        ctx.progress(number_ / len(channels), recording.label)
        cell, found, band_signal = analyse(recording, params, rng, params["surrogates"])
        cells.append(cell)
        rows.extend(found)
        t = recording.column("t")
        keep = np.isfinite(band_signal)
        if keep.any():
            index = recording.column("segment")
            kept = recording.subset(keep, "band")
            filtered.append(
                recording_from_arrays(
                    kept.column("t"),
                    band_signal[keep],
                    list(kept.segments),
                    kept.column("quality"),
                    **{
                        **{k: v for k, v in recording.meta.items() if k != "segments"},
                        "band": [cell["f_low_used_hz"], params["f_high_hz"]],
                    },
                )
            )
            del index, t
    table = pd.DataFrame(cells)
    tested = ~table["underdetermined"] & table["p"].notna()
    table["q"] = np.nan
    if tested.any():
        p = table.loc[tested, "p"].to_numpy()
        table.loc[tested, "q"] = benjamini_hochberg(p) if params["fdr"] else p
    table["beyond_noise"] = tested & (table["q"] < params["alpha"])
    for _, row in table[table["underdetermined"]].iterrows():
        ctx.guard(
            "band.underdetermined",
            False,
            f"{row['channel']}: the band's slowest periods do not fit "
            f"{params['required_periods']:g} times in its longest stretch; set aside",
        )
    beyond = int(table["beyond_noise"].sum())
    judged = int(tested.sum())
    outcome = (
        "not tested"
        if judged == 0 or params["surrogates"] == 0
        else f"beyond noise in {beyond} of {judged} channel(s)"
    )
    in_words = (
        say("not tested")
        if outcome == "not tested"
        else say(
            "beyond noise in {beyond} of {judged} channel(s)",
            beyond=beyond,
            judged=judged,
        )
    )
    amplitude_words = {
        "hugging the threshold": say("hugging the threshold"),
        "a population above it": say("a population above it"),
        "ambiguous": say("ambiguous"),
    }
    verdict = Verdict(
        test="events against phase-randomised surrogates, empirical p",
        outcome=outcome,
        statistic=float(table.loc[tested, "enrichment"].median()) if judged else None,
        p=float(table.loc[tested, "q"].min()) if judged else None,
        caveats=tuple(
            f"{c} underdetermined"
            for c in table.loc[table["underdetermined"], "channel"]
        ),
        power_checked=True,
        correction="Benjamini-Hochberg" if params["fdr"] else "",
    )
    events_frame = pd.DataFrame(
        rows,
        columns=[
            "t_start",
            "t_end",
            "t_peak",
            "amplitude_uv",
            "prominence_uv",
            "polarity",
            "duration_s",
            "symmetry",
            "snr",
            "channel",
        ],
    )
    hours = float(table["hours"].max()) if len(table) else 0.0
    events = Events.of(
        events_frame,
        label=channels[0].label if len(channels) == 1 else f"{len(channels)} channels",
        method="band events",
        band=[params["f_low_hz"], params["f_high_hz"]],
        threshold_uv=float(table["threshold_uv"].iloc[0])
        if len(channels) == 1
        else None,
        thresholds_uv=dict(zip(table["channel"], table["threshold_uv"], strict=True)),
        k_sigma=params["k_sigma"],
        hours=hours,
    )
    ctx.log(f"{len(events_frame)} events; {outcome}")
    band = (
        f"{plain.duration(1 / params['f_high_hz'])} to "
        f"{plain.duration(1 / params['f_low_hz'])}"
    )
    where = plain.share(beyond, judged, "channel")
    ctx.headline(
        f"{plain.counted(len(events_frame), 'event')} at periods of {band}"
        + (
            ""
            if outcome == "not tested"
            else f"; more than noise alone gives in {where}"
            if beyond
            else "; no more than noise alone gives"
        )
    )
    paragraphs = [
        say(
            "Events between {low:.3g} and {high:.3g} Hz beyond {k:g} robust sigmas of "
            "the band, compared with {n} surrogates of each channel (same spectrum, "
            "random phases): {outcome}.",
            low=params["f_low_hz"],
            high=params["f_high_hz"],
            k=params["k_sigma"],
            n=params["surrogates"],
            outcome=in_words,
        )
    ]
    for _, row in table.iterrows():
        paragraphs.append(
            say(
                "{channel}: {events} events against {null:.1f} expected from the noise "
                "(q = {q:.3g}); prominences {amplitudes}; {positive:.0%} positive.",
                channel=row["channel"],
                events=int(row["events"]),
                null=row["null_mean"],
                q=row["q"],
                amplitudes=amplitude_words.get(row["amplitudes"], "-"),
                positive=row["positive_share"] if row["events"] else 0.0,
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say(
            "Events in the band {low:.3g}-{high:.3g} Hz",
            low=params["f_low_hz"],
            high=params["f_high_hz"],
        ),
        subject=events.label,
        paragraphs=paragraphs,
        numbers=[
            number(
                say("Band events: channels beyond noise"),
                say("{beyond} of {judged}", beyond=beyond, judged=judged),
                key=True,
            )
        ],
        verdict=verdict,
        data={"channels": table.replace({np.nan: None}).to_dict("records")},
    )
    return {
        "events": events,
        "channels": Table.of(
            table, {"sigma_uv": "µV", "threshold_uv": "µV"}, label=events.label
        ),
        "verdict": verdict,
        "filtered": RecordingSet(tuple(filtered)),
        "section": section,
    }


def synthetic(events: int, seed: int, hours: float = 24.0) -> Recording:
    """One sample a second of red noise, with ``events`` bumps of five minutes."""
    rng = np.random.default_rng(seed)
    n = int(hours * 3600)
    t = np.arange(n, dtype=np.float64)
    noise = np.convolve(rng.normal(0, 1, n), np.ones(30) / 30, mode="same") * 10
    bumps = np.zeros(n)
    for centre in rng.uniform(1800, n - 1800, events):
        bumps += 18 * np.exp(-0.5 * ((t - centre) / 150) ** 2) * rng.choice([1, -1])
    return recording_from_arrays(t, noise + bumps, label=f"synthetic {events}")


def power(ctx: Context) -> PowerResult:
    """Forty five-minute events stand out of the noise; the noise alone does not."""
    params = {
        "f_low_hz": 1 / 7200.0,
        "f_high_hz": 1 / 120.0,
        "min_duration_s": 0.0,
        "max_duration_s": 0.0,
        "refractory_s": 0.0,
        "sigma_block_s": 0.0,
        "k_sigma": 4.0,
        "required_periods": 3.0,
    }
    found = 0
    for seed in range(3):
        rng = np.random.default_rng(seed)
        with_events, _, _ = analyse(synthetic(40, seed), params, rng, 60)
        found += int(with_events["p"] < 0.05)
        alone, _, _ = analyse(synthetic(0, 100 + seed), params, rng, 60)
        found += int(alone["p"] >= 0.05)
    return ctx.power_result(6, found, minimum=5, detail="events found, noise not")


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """A day at one sample a second with forty five-minute events in red noise."""
    return {"recording": synthetic(40, 1)}, {"surrogates": 40}
