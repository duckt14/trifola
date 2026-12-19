# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Shapes that recur in a series: motifs, found by the matrix profile.

A *motif* is a stretch of a series whose form returns elsewhere: a rise and
a fall of hours, a plateau with a notch. The node looks for them in each
channel of an activity (the *State index*, an *Activity index*) or of a
signal, at lengths from *Shortest* to *Longest* (*Lengths* of them, evenly
spaced on a logarithmic scale), without fixing in advance how long a motif
must be.

**How.** For every stretch, the distance to its nearest neighbours
elsewhere is computed (the *matrix profile*); a stretch scores by the
distance to its k-th neighbour, so that only a form that returns at least
*Fewest occurrences* times can score well (a single close pair is common in
any smooth series); the best scores, taken in turn, are the candidates
(*Motifs per length*). *Compare* says what counts as alike:
the *shape* only (each stretch on its own mean and spread: a large and a
small wave of the same form match), or the shape and its size (*centred*), or
the values as they are (*raw*). A stretch never holds a hole nor crosses
from one segment to the next.

**The test.** The closest pair of any series is close: finding one proves
nothing. The same search runs on *Surrogates* copies of the series with its
spectrum and its distribution of values, phases drawn once across the gaps;
the best candidate of the series is compared with the best of each copy,
the second with the second (p: how often a copy came as close), and all
the p values are corrected together (Benjamini-Hochberg); with many lengths
and ranks, many copies are needed for a p small enough to survive the
correction (199 allow p down to 0.005). A motif is a form
that returns more closely than the series' correlation alone would make
it return. A motif that is mostly one wave (a narrow band of the
spectrum) is not found: the copies keep the spectrum and make such waves
too. It is a rhythm, and *Rhythm search* is the node for it.

**What comes out.** For each motif (with its template as compared, its
radius and, in shape mode, the floor of spread: what *Motif detector export*
needs): its *occurrences* (every stretch within
*Radius* times its score, closest first, none overlapping), as a
table of events that *Event figures* draws aligned; its signature on 32
points (for *Motif families*); its length and how often it returns. A
motif found again at another length, on the same stretches, is kept once.

Long series are averaged into blocks of whole windows until at most *Most
points* remain (the profile compares every stretch with every other).

Review of the station's ``miner_macro_motifs.py`` (v11): the same search
over a range of lengths (Pan-Matrix-Profile), the same exclusion zones, the
same resampled and standardised signatures, the same phase-randomised null
with Benjamini-Hochberg. Changed: a motif must return several times, not
once (the station's closest pairs are found in any smooth noise); the null
searches the copies as the data were searched, rank for rank (the station
counted, in the copies, the matches of a template chosen as the best of the
data, which flatters it, and tested only the top twenty); the threshold for
candidates is no longer the 5th percentile or the mean minus 1.5 spreads of
the profile (which always lets some through), the copies decide; no score of
weighted ranks; the search does not need the states of an HMM, and runs over
the whole recording, piece by piece.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Events, PowerResult, Problem, Table, Verdict
from mycelia_sdk.activity import Activity, coarser, series_of
from mycelia_sdk.nulls import ranked_surrogate
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

from ._profile import SIGNATURE
from ._search import motifs_found, search

NODE = {
    "id": "mycelia.motifs.motif_search",
    "name": "Motif search",
    "category": "Motifs",
    "summary": {
        "does": "Looks for shapes that recur in a signal or in its activity.",
        "when": "When you suspect the organism repeats the same pattern.",
        "gives": (
            "The motifs found, where each returns, and whether that beats chance."
        ),
    },
    "version": "1.1.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "yeh2016",
            "role": "method",
            "note": (
                "the matrix profile: each stretch's distance to its nearest "
                "neighbours elsewhere"
            ),
        },
        {
            "key": "madrid2019",
            "role": "adapted",
            "note": (
                "motifs over a range of lengths; here lengths evenly spaced on a "
                "logarithmic scale"
            ),
        },
        {
            "key": "schreiber1996",
            "role": "method",
            "note": (
                "surrogates with the series' spectrum and its distribution of values"
            ),
        },
        {
            "key": "benjamini1995",
            "role": "method",
            "note": "the correction across lengths and ranks",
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
            "label": "Activity (or index)",
            "optional": True,
            "description": "Activity to search, from Activity index or State index.",
        },
        "recordings": {
            "type": "RecordingSet",
            "label": "Signals",
            "optional": True,
            "description": "Several channels to search, each on its own.",
        },
        "recording": {
            "type": "Recording",
            "label": "Signal",
            "optional": True,
            "description": "One channel to search.",
        },
    },
    "outputs": {
        "motifs": {
            "type": "Table",
            "label": "Motifs",
            "description": (
                "One row per motif: its length, how often it returns, and"
                " whether that beats chance."
            ),
        },
        "occurrences": {
            "type": "Events",
            "label": "Occurrences",
            "description": (
                "Every place where a motif was found, as an event with "
                "its time and channel."
            ),
        },
        "shapes": {
            "type": "Table",
            "label": "Shapes",
            "description": (
                "The shape of each motif, point by point, for drawing it "
                "or comparing it."
            ),
        },
        "candidates": {
            "type": "Table",
            "label": "Candidates",
            "description": "Every shape considered, kept or not, with its test.",
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether some shape recurs more often than chance would give."
            ),
            "answers": {
                "k recurring motifs": (
                    "k shapes recur more often than chance would give."
                ),
                "no motif beyond chance": (
                    "No shape recurs more often than chance would give."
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
        "shortest_h": {
            "type": "float",
            "default": 1.0,
            "min": 0.0001,
            "unit": "h",
            "label": "Shortest",
            "description": "The shortest motif looked for.",
        },
        "longest_h": {
            "type": "float",
            "default": 12.0,
            "min": 0.0001,
            "unit": "h",
            "label": "Longest",
            "description": "The longest motif looked for.",
        },
        "lengths": {
            "type": "int",
            "default": 5,
            "min": 1,
            "max": 20,
            "label": "Lengths",
            "description": (
                "How many lengths between the shortest and the longest are tried."
            ),
        },
        "compare": {
            "type": "choice",
            "default": "shape",
            "choices": ["shape", "centred", "raw"],
            "label": "Compare",
            "description": (
                "What makes two pieces alike: the shape alone, the shape "
                "around its mean, or the values as recorded."
            ),
        },
        "fewest": {
            "type": "int",
            "default": 4,
            "min": 2,
            "max": 50,
            "label": "Fewest occurrences",
            "description": (
                "A shape must return at least this many times to be a motif."
            ),
        },
        "motifs_per_length": {
            "type": "int",
            "default": 3,
            "min": 1,
            "max": 10,
            "label": "Motifs per length",
            "description": "The most motifs kept for each length.",
        },
        "radius": {
            "type": "float",
            "default": 2.0,
            "min": 1.0,
            "max": 10.0,
            "label": "Radius (times the motif's score)",
            "description": (
                "How close another occurrence must be, in multiples of "
                "the motif's own distance."
            ),
        },
        "max_points": {
            "type": "int",
            "default": 3000,
            "min": 200,
            "max": 20000,
            "label": "Most points",
            "description": (
                "Longer series are thinned to this many points first, so "
                "the search stays quick."
            ),
        },
        "surrogates": {
            "type": "int",
            "default": 199,
            "min": 19,
            "label": "Surrogates",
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
    },
    "guardrails": ["segments.declared"],
    "power_check": "power",
    "example": "example",
}

MOTIF_COLUMNS = [
    "channel",
    "motif",
    "length",
    "duration_s",
    "occurrences",
    "distance_per_point",
    "null_per_point",
    "p",
    "q",
    "t_first",
    "step_s",
    "template",
    "radius",
    "floor",
]


def lengths_of(series: Activity, params: dict[str, Any]) -> list[int]:
    """Lengths in windows, log-spaced, at least four windows, distinct."""
    low = params["shortest_h"] * 3600 / series.step
    high = params["longest_h"] * 3600 / series.step
    if high < low:
        raise Problem(
            "The longest motif is shorter than the shortest.",
            why="The search runs over lengths from the shortest to the longest.",
            fix="Make Longest at least as large as Shortest.",
        )
    if high < 4:
        raise Problem(
            f"{series.channel}: the longest motif ({params['longest_h']:g} "
            f"h) holds fewer than four windows of {series.step / 3600:.3g} "
            "h.",
            why="A form needs at least four points to be a form.",
            fix="Lengthen Longest, or make the activity with shorter windows.",
        )
    count = params["lengths"]
    values = np.geomspace(max(low, 4), max(high, 4), count) if count > 1 else [high]
    return sorted({max(round(v), 4) for v in values})


def search_series(
    series: Activity,
    params: dict[str, Any],
    rng: np.random.Generator,
    ctx: Context | None = None,
) -> tuple[Activity, list[dict[str, Any]]]:
    """Motifs of one channel, on a grid of at most ``max_points`` windows."""
    factor = int(np.ceil(len(series.values) / params["max_points"]))
    series = coarser(series, factor)
    values = np.where(series.segment >= 0, series.values, np.nan)
    piece = np.full(len(values), -1, dtype=np.int64)
    for k, p in enumerate(series.pieces()):
        piece[p] = k
    lengths = lengths_of(series, params)

    def copy(generator: np.random.Generator, _: int) -> np.ndarray:
        return ranked_surrogate(values, generator)

    found = search(
        values,
        piece,
        lengths,
        params["compare"],
        params,
        copy,
        rng,
        ctx,
        series.channel,
    )
    return series, found


def tables(
    series: Activity, found: list[dict[str, Any]]
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Motifs, occurrences, shapes and candidates of one channel."""
    step = series.step
    t = series.t
    motifs, spots, shapes, candidates = [], [], [], []
    for f in found:
        candidates.append(
            {
                "channel": series.channel,
                "length": f["length"],
                "duration_s": f["length"] * step,
                "rank": f["rank"],
                "distance_per_point": f["distance_per_point"],
                "null_per_point": f["null_median"] / np.sqrt(f["length"]),
                "p": f["p"],
                "q": f["q"],
                "significant": f["significant"],
                "motif": f"{series.channel}:{f['motif']}" if "motif" in f else "",
                "duplicate_of": f"{series.channel}:{f['duplicate_of']}"
                if "duplicate_of" in f
                else "",
            }
        )
        if "motif" not in f:
            continue
        name = f"{series.channel}:{f['motif']}"
        m = f["length"]
        motifs.append(
            {
                "channel": series.channel,
                "motif": name,
                "length": m,
                "duration_s": m * step,
                "occurrences": len(f["occurrences"]),
                "distance_per_point": f["distance_per_point"],
                "null_per_point": f["null_median"] / np.sqrt(m),
                "p": f["p"],
                "q": f["q"],
                "t_first": float(t[f["first"]] - step / 2),
                "step_s": step,
                "template": ", ".join(f"{v:.6g}" for v in f["normalised"]),
                "radius": f["radius"],
                "floor": f["floor"],
            }
        )
        for k, d in f["occurrences"]:
            start = float(t[k] - step / 2)
            end = float(t[k + m - 1] + step / 2)
            spots.append(
                {
                    "channel": series.channel,
                    "motif": name,
                    "t_start": start,
                    "t_end": end,
                    "t_peak": (start + end) / 2,
                    "duration_s": end - start,
                    "polarity": 1,
                    "distance_per_point": d / np.sqrt(m),
                }
            )
        for position, value in enumerate(f["signature"]):
            shapes.append(
                {
                    "channel": series.channel,
                    "motif": name,
                    "duration_s": m * step,
                    "position": position,
                    "value": value,
                }
            )
    return (
        pd.DataFrame(motifs, columns=MOTIF_COLUMNS),
        pd.DataFrame(
            spots,
            columns=[
                "channel",
                "motif",
                "t_start",
                "t_end",
                "t_peak",
                "duration_s",
                "polarity",
                "distance_per_point",
            ],
        ),
        pd.DataFrame(
            shapes, columns=["channel", "motif", "duration_s", "position", "value"]
        ),
        pd.DataFrame(candidates),
    )


def series_words(activity: Table | None) -> str:
    """What the motifs were found in, as a catalogue's method records it.

    An activity is named by its measure and window (``dispersion (MAD),
    windows of 600 s``); a signal linked directly is the signal in
    microvolts.
    """
    if activity is None:
        return "signal in microvolts"
    measure = str(activity.meta.get("measure") or activity.meta.get("kind") or "")
    window = activity.meta.get("window_s")
    words = measure or "series"
    return f"{words}, windows of {float(window):g} s" if window else words


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Search every channel, test, and gather the motifs."""
    series = series_of(
        inputs.get("activity"), inputs.get("recordings"), inputs.get("recording")
    )
    rng = np.random.default_rng(ctx.seed)
    parts: list[tuple[pd.DataFrame, ...]] = []
    steps = []
    for one in series:
        ctx.check_cancelled()
        used, found = search_series(one, params, rng, ctx)
        steps.append(used.step)
        parts.append(tables(used, found))
    motifs = pd.concat([p[0] for p in parts], ignore_index=True)
    spots = pd.concat([p[1] for p in parts], ignore_index=True)
    shapes = pd.concat([p[2] for p in parts], ignore_index=True)
    candidates = pd.concat([p[3] for p in parts], ignore_index=True)
    n = len(motifs)
    outcome = (
        "1 recurring motif"
        if n == 1
        else f"{n} recurring motifs"
        if n
        else "no motif beyond chance"
    )
    words = (
        say("1 recurring motif")
        if n == 1
        else say("{n} recurring motifs", n=n)
        if n
        else say("no motif beyond chance")
    )
    verdict = Verdict(
        test="matrix profile at the k-th neighbour; each candidate against the "
        "candidates of the same rank in copies with the same spectrum and values",
        outcome=outcome,
        statistic=float(motifs["occurrences"].max()) if n else None,
        p=float(candidates["q"].min()) if len(candidates) else None,
        caveats=(),
        power_checked=True,
        correction="Benjamini-Hochberg across lengths and ranks",
    )
    paragraphs = [
        say(
            "Motifs sought from {low:g} to {high:g} h ({count} lengths, {per} per "
            "length, compared by {compare}), each against {n} copies with the same "
            "spectrum and values, searched alike: {outcome}.",
            low=params["shortest_h"],
            high=params["longest_h"],
            count=params["lengths"],
            per=params["motifs_per_length"],
            compare=compare_words(params["compare"]),
            n=params["surrogates"],
            outcome=words,
        )
    ]
    for _, row in motifs.iterrows():
        paragraphs.append(
            say(
                "{motif}: {hours:.3g} h, {count} occurrences; distance {d:.3g} per "
                "point against {null:.3g} in the copies, q = {q:.3g}.",
                motif=row["motif"],
                hours=row["duration_s"] / 3600,
                count=int(row["occurrences"]),
                d=row["distance_per_point"],
                null=row["null_per_point"],
                q=row["q"],
            )
        )
    label = series[0].channel if len(series) == 1 else f"{len(series)} channels"
    section = report_section(
        ctx,
        NODE,
        params,
        say("Motif search: {label}", label=label),
        subject=label,
        paragraphs=paragraphs,
        numbers=[number(say("Motifs"), words, key=True)],
        verdict=verdict,
        data={"motifs": motifs.replace({np.nan: None}).to_dict("records")},
    )
    ctx.log(outcome)
    ctx.headline(motifs_found(motifs, len(series)))
    meta = {
        "kind": "series",
        "compare": params["compare"],
        "method": {
            "node": NODE["id"],
            "version": str(NODE["version"]).split(".", 1)[0],
            "compare": params["compare"],
            "series": series_words(inputs.get("activity")),
            "points": SIGNATURE,
        },
    }
    return {
        "motifs": Table.of(
            motifs,
            {"duration_s": "s", "t_first": "s"},
            label=label,
            **meta,
        ),
        "occurrences": Events.of(spots, label=label, method="motif search"),
        "shapes": Table.of(shapes, {"duration_s": "s"}, label=label, **meta),
        "candidates": Table.of(candidates, {"duration_s": "s"}, label=label),
        "verdict": verdict,
        "section": section,
    }


def compare_words(mode: str) -> Any:
    """The way of comparing as words the report can translate."""
    words = {
        "shape": say("shape only"),
        "centred": say("shape and size"),
        "raw": say("values as they are"),
    }
    return words.get(mode, mode)


def synthetic(
    with_motif: bool, seed: int, days: int = 30, step: float = 1800.0
) -> Table:
    """Red and white noise and, if asked, one form of six hours returning 14 times."""
    rng = np.random.default_rng(seed)
    n = int(days * 86400 / step)
    t = 1_764_547_200.0 + step / 2 + step * np.arange(n)
    phi = np.exp(-step / 3600)
    red = np.zeros(n)
    shocks = rng.normal(0, np.sqrt(1 - phi**2), n)
    for i in range(1, n):
        red[i] = phi * red[i - 1] + shocks[i]
    x = 0.25 * red + rng.normal(0, 0.12, n)
    if with_motif:
        length = int(6 * 3600 / step)
        u = np.linspace(0, 1, length)
        # a sudden rise, a slow fall and a sharp notch: a form, not a wave
        shape = 2.5 * (
            np.minimum(u / 0.15, 1) * np.exp(-3 * np.maximum(u - 0.15, 0))
            - 1.2 * (np.abs(u - 0.75) < 0.07)
        )
        slots = np.arange(0, n - length, 2 * length)
        for s in np.sort(rng.choice(slots, 14, replace=False)):
            x[s : s + length] += shape * rng.uniform(0.8, 1.2)
    segment = np.zeros(n, dtype=np.int64)
    hours = (t - t[0]) / 3600
    gap = (hours >= 10 * 24) & (hours < 10.5 * 24)
    x[gap] = np.nan
    segment[gap] = -1
    segment[hours >= 10.5 * 24] = 1
    frame = pd.DataFrame({"t": t, "activity": x, "segment": segment, "channel": "c"})
    return Table.of(frame, label="synthetic", step_s=step)


def power(ctx: Context) -> PowerResult:
    """A returning shape is found where it is; red noise gives no motif."""
    params = {
        "shortest_h": 6.0,
        "longest_h": 6.0,
        "lengths": 1,
        "compare": "shape",
        "fewest": 4,
        "motifs_per_length": 1,
        "radius": 2.0,
        "max_points": 3000,
        "surrogates": 39,
        "alpha": 0.05,
    }
    found = 0
    for seed in (1, 2):
        rng = np.random.default_rng(seed)
        for with_motif in (True, False):
            series = series_of(synthetic(with_motif, seed))[0]
            _, result = search_series(series, params, rng)
            motifs = [f for f in result if "motif" in f]
            if with_motif:
                found += int(any(len(f["occurrences"]) >= 6 for f in motifs))
            else:
                found += int(not motifs)
    return ctx.power_result(4, found, minimum=4, detail="shape found, red noise not")


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """A month of red noise with a shape of six hours returning fourteen times."""
    return {"activity": synthetic(True, 1)}, {
        "shortest_h": 4.0,
        "longest_h": 8.0,
        "lengths": 3,
        "motifs_per_length": 1,
        "surrogates": 79,
    }
