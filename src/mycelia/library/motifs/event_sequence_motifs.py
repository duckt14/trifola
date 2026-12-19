# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Rhythms that return in a train of events: motifs of intervals.

A train of pulses (from *Short pulses*, *Band events*, any event node) has a
rhythm: the intervals between one event and the next. This node looks for
sequences of intervals that return, "melodies" of a few events: three short
and one long, again and again. Each channel's intervals are compared in
logarithm, so that what counts is their proportions; *Compare* says how:

* **rhythm at any tempo**: each sequence on its own mean (in logarithm), so
  the same rhythm played faster or slower matches;
* **exact intervals**: the intervals as they are;
* **shape only**: each sequence on its own mean and spread.

Lengths go from *Shortest* to *Longest* intervals (*Lengths* of them).

**Gaps are not intervals.** An interval longer than *Longest interval*
(by default ten times the channel's median), or between events of two
segments of a linked signal, ends a sequence: it is a pause or a gap of the
recording, and a melody does not run across it. (The station filled such
intervals by interpolation, inventing intervals that never occurred.)

**The test.** The same search runs on copies in which the intervals are
shuffled within blocks of four motif lengths: the copies keep the
intervals and their slow changes (a faster hour, a quieter night) and lose
only their order. A motif is an order of intervals that returns more
closely than the same intervals in random order would; every candidate is
compared with the candidates of the same rank in the copies (p: how often a
copy came as close), and the p values are corrected together
(Benjamini-Hochberg).

**What comes out.** As for *Motif search*: the motifs, with their intervals
in seconds; their occurrences as events (from the first event of the
sequence to the last), which *Event figures* can draw on the signal; their
signatures for *Motif families*.

Review of the station's ``miner_micro_motifs.py`` (v12): the same search
over a range of lengths, the same idea of shapes comparable across
channels, the same null by shuffling the intervals and Benjamini-Hochberg.
Changed: intervals beyond the longest end a sequence instead of being
interpolated; intervals compared in logarithm, with a choice of what
counts; shuffling within blocks keeps the slow changes of rate; the copies
are searched as the data were (the station counted matches of the data's
best template in the copies, and tested only the top forty); a motif must
return at least *Fewest occurrences* times; no score of weighted ranks; no
states of an HMM needed.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Events, PowerResult, Problem, Recording, Table, Verdict
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

from ._search import motifs_found, search

NODE = {
    "id": "mycelia.motifs.event_sequence_motifs",
    "name": "Event sequence motifs",
    "category": "Motifs",
    "summary": {
        "does": "Looks for patterns of intervals that return in a train of events.",
        "when": "When pulses or steps seem to come in recurring rhythms.",
        "gives": (
            "The patterns found, where each returns, and whether that beats chance."
        ),
    },
    "version": "1.1.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "yeh2016",
            "role": "method",
            "note": (
                "the distance of each sequence of intervals to its nearest "
                "neighbours elsewhere"
            ),
        },
        {
            "key": "madrid2019",
            "role": "method",
            "note": "motifs over a range of lengths",
        },
        {
            "key": "benjamini1995",
            "role": "method",
            "note": "the correction across lengths and ranks",
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": "p values from the shuffled copies, counting the observed train",
        },
    ],
    "inputs": {
        "events": {
            "type": "Events",
            "label": "Events",
            "multiple": True,
            "description": (
                "Trains of events (pulses, steps…), one link or more, "
                "whose intervals to search."
            ),
        },
        "signals": {
            "type": "Recording",
            "label": "Signals (for their segments)",
            "multiple": True,
            "optional": True,
            "description": (
                "The recordings the events come from, so intervals across"
                " gaps are left out."
            ),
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
            "description": "Every pattern considered, kept or not, with its test.",
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether some pattern of intervals recurs more often than"
                " chance would give."
            ),
            "answers": {
                "k recurring motifs": (
                    "k patterns of intervals recur more often than chance would give."
                ),
                "no motif beyond chance": (
                    "No pattern of intervals recurs more often than chance would give."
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
        "shortest": {
            "type": "int",
            "default": 3,
            "min": 2,
            "max": 200,
            "label": "Shortest (intervals)",
            "description": "The shortest pattern looked for, in intervals.",
        },
        "longest": {
            "type": "int",
            "default": 12,
            "min": 2,
            "max": 500,
            "label": "Longest (intervals)",
            "description": "The longest pattern looked for, in intervals.",
        },
        "lengths": {
            "type": "int",
            "default": 4,
            "min": 1,
            "max": 20,
            "label": "Lengths",
            "description": (
                "How many lengths between the shortest and the longest are tried."
            ),
        },
        "compare": {
            "type": "choice",
            "default": "rhythm at any tempo",
            "choices": ["rhythm at any tempo", "exact intervals", "shape only"],
            "label": "Compare",
            "description": (
                "What makes two patterns alike: the same rhythm at any "
                "tempo, the same intervals exactly, or only the shape."
            ),
        },
        "longest_interval_s": {
            "type": "float",
            "default": 0.0,
            "min": 0.0,
            "unit": "s",
            "label": "Longest interval (0: ten times the median)",
            "description": (
                "Intervals longer than this break a train; 0: ten times the median."
            ),
        },
        "fewest": {
            "type": "int",
            "default": 4,
            "min": 2,
            "max": 50,
            "label": "Fewest occurrences",
            "description": (
                "A pattern must return at least this many times to be a motif."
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
    "power_check": "power",
    "example": "example",
}

MODE = {
    "rhythm at any tempo": "centred",
    "exact intervals": "raw",
    "shape only": "shape",
}
LEAST_EVENTS = 30


def trains_of(events: list[Events]) -> dict[str, np.ndarray]:
    """Event times of each channel, sorted (the peak if known, else the start)."""
    out: dict[str, list[np.ndarray]] = {}
    for table in events:
        frame = table.data.to_pandas()
        column = "t_peak" if "t_peak" in frame else "t_start"
        if column not in frame:
            raise Problem(
                f"The events of {table.label} have no time.",
                why="Intervals are measured between the times of consecutive events.",
                fix="Link events made by an event node of MYCELIA.",
            )
        if "channel" in frame:
            for name, part in frame.groupby("channel"):
                out.setdefault(str(name), []).append(part[column].to_numpy(float))
        else:
            out.setdefault(table.label or "events", []).append(
                frame[column].to_numpy(float)
            )
    return {name: np.sort(np.concatenate(parts)) for name, parts in out.items()}


def segment_at(recording: Recording | None, times: np.ndarray) -> np.ndarray:
    """The segment each time falls in (all 0 without a signal)."""
    if recording is None:
        return np.zeros(len(times), dtype=np.int64)
    t = recording.column("t")
    segment = recording.column("segment")
    where = np.clip(np.searchsorted(t, times), 0, len(t) - 1)
    return np.asarray(segment[where], dtype=np.int64)


def intervals_of(
    times: np.ndarray, segment: np.ndarray, longest: float
) -> tuple[np.ndarray, np.ndarray, float]:
    """Log intervals and their pieces; a break (too long, new segment) is a hole."""
    gaps = np.diff(times)
    median = float(np.median(gaps[gaps > 0])) if (gaps > 0).any() else 0.0
    limit = longest if longest > 0 else 10 * median
    usable = (gaps > 0) & (gaps <= limit) & (segment[1:] == segment[:-1])
    values = np.where(usable, np.log10(np.where(gaps > 0, gaps, 1.0)), np.nan)
    piece = np.full(len(values), -1, dtype=np.int64)
    k = -1
    previous = False
    for i, ok in enumerate(usable):
        if ok and not previous:
            k += 1
        if ok:
            piece[i] = k
        previous = bool(ok)
    return values, piece, limit


def local_shuffle(
    values: np.ndarray, piece: np.ndarray, block: int, rng: np.random.Generator
) -> np.ndarray:
    """The values shuffled within consecutive blocks of each piece."""
    out = np.array(values, dtype=float)
    for k in np.unique(piece[piece >= 0]):
        where = np.flatnonzero(piece == k)
        for start in range(0, len(where), block):
            chunk = where[start : start + block]
            out[chunk] = values[rng.permutation(chunk)]
    return out


def lengths_of(params: dict[str, Any]) -> list[int]:
    """Lengths in intervals, log-spaced, distinct."""
    low, high = params["shortest"], params["longest"]
    if high < low:
        raise Problem(
            "The longest motif is shorter than the shortest.",
            why="The search runs over lengths from the shortest to the longest.",
            fix="Make Longest at least as large as Shortest.",
        )
    count = params["lengths"]
    values = np.geomspace(low, high, count) if count > 1 else [high]
    return sorted({max(round(v), 2) for v in values})


def search_train(
    name: str,
    times: np.ndarray,
    segment: np.ndarray,
    params: dict[str, Any],
    rng: np.random.Generator,
    ctx: Context | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, float]:
    """Motifs of one channel's train: motifs, occurrences, shapes, candidates."""
    values, piece, limit = intervals_of(times, segment, params["longest_interval_s"])
    mode = MODE[params["compare"]]

    def copy(generator: np.random.Generator, m: int) -> np.ndarray:
        return local_shuffle(values, piece, 4 * m, generator)

    found = search(
        values, piece, lengths_of(params), mode, params, copy, rng, ctx, name
    )
    motifs, spots, shapes, candidates = [], [], [], []
    for f in found:
        candidates.append(
            {
                "channel": name,
                "length": f["length"],
                "rank": f["rank"],
                "distance_per_point": f["distance_per_point"],
                "null_per_point": f["null_median"] / np.sqrt(f["length"]),
                "p": f["p"],
                "q": f["q"],
                "significant": f["significant"],
                "motif": f"{name}:{f['motif']}" if "motif" in f else "",
            }
        )
        if "motif" not in f:
            continue
        label = f"{name}:{f['motif']}"
        m = f["length"]
        spans = [(times[k], times[k + m]) for k, _ in f["occurrences"]]
        lasting = [b - a for a, b in spans]
        motifs.append(
            {
                "channel": name,
                "motif": label,
                "length": m,
                "duration_s": float(np.median(lasting)),
                "occurrences": len(spans),
                "intervals_s": ", ".join(f"{10**v:.4g}" for v in f["template"]),
                "distance_per_point": f["distance_per_point"],
                "null_per_point": f["null_median"] / np.sqrt(m),
                "p": f["p"],
                "q": f["q"],
                "t_first": float(times[f["first"]]),
                "template": ", ".join(f"{v:.6g}" for v in f["normalised"]),
                "radius": f["radius"],
                "floor": f["floor"],
            }
        )
        for (_, d), (a, b) in zip(f["occurrences"], spans, strict=True):
            spots.append(
                {
                    "channel": name,
                    "motif": label,
                    "t_start": float(a),
                    "t_end": float(b),
                    "t_peak": float((a + b) / 2),
                    "duration_s": float(b - a),
                    "polarity": 1,
                    "events": m + 1,
                    "distance_per_point": d / np.sqrt(m),
                }
            )
        for position, value in enumerate(f["signature"]):
            shapes.append(
                {
                    "channel": name,
                    "motif": label,
                    "duration_s": float(np.median(lasting)),
                    "position": position,
                    "value": value,
                }
            )
    return (
        pd.DataFrame(motifs),
        pd.DataFrame(spots),
        pd.DataFrame(shapes),
        pd.DataFrame(candidates),
        limit,
    )


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Search the intervals of every channel."""
    events = inputs["events"]
    events = events if isinstance(events, list) else [events]
    trains = trains_of(events)
    signals = {r.label: r for r in (inputs.get("signals") or [])}
    rng = np.random.default_rng(ctx.seed)
    parts = []
    limits = {}
    for k, (name, times) in enumerate(trains.items()):
        ctx.progress(k / len(trains), name)
        ctx.check_cancelled()
        if len(times) < LEAST_EVENTS:
            ctx.log(f"{name}: {len(times)} events, too few for rhythms: left out")
            continue
        segment = segment_at(signals.get(name), times)
        *tables, limit = search_train(name, times, segment, params, rng, ctx)
        limits[name] = limit
        parts.append(tables)
    if not parts:
        raise Problem(
            f"No channel has the {LEAST_EVENTS} events a search of rhythms needs.",
            why="A rhythm that returns must have room to return: a few dozen "
            "events at least.",
            fix="Lower the threshold of the node that found the events, or use "
            "a longer recording.",
        )
    motifs, spots, shapes, candidates = (
        pd.concat([p[i] for p in parts], ignore_index=True) for i in range(4)
    )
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
        test="matrix profile of the log intervals at the k-th neighbour; each "
        "candidate against the same intervals shuffled within blocks",
        outcome=outcome,
        statistic=float(motifs["occurrences"].max()) if n else None,
        p=float(candidates["q"].min()) if len(candidates) else None,
        caveats=(),
        power_checked=True,
        correction="Benjamini-Hochberg across lengths and ranks",
    )
    paragraphs = [
        say(
            "Sequences of {low} to {high} intervals compared as {compare}, each "
            "against {n} copies with the intervals shuffled within blocks; "
            "intervals longer than the longest end a sequence: {outcome}.",
            low=params["shortest"],
            high=params["longest"],
            compare={
                "rhythm at any tempo": say("rhythm at any tempo"),
                "exact intervals": say("exact intervals"),
                "shape only": say("shape only"),
            }.get(params["compare"], params["compare"]),
            n=params["surrogates"],
            outcome=words,
        )
    ]
    for _, row in motifs.iterrows():
        paragraphs.append(
            say(
                "{motif}: {count} occurrences of {length} intervals ({intervals} s), "
                "q = {q:.3g}.",
                motif=row["motif"],
                count=int(row["occurrences"]),
                length=int(row["length"]),
                intervals=row["intervals_s"],
                q=row["q"],
            )
        )
    label = next(iter(trains)) if len(trains) == 1 else f"{len(trains)} channels"
    section = report_section(
        ctx,
        NODE,
        params,
        say("Event sequence motifs: {label}", label=label),
        subject=label,
        paragraphs=paragraphs,
        numbers=[number(say("Motifs"), words, key=True)],
        verdict=verdict,
        data={
            "motifs": motifs.replace({np.nan: None}).to_dict("records"),
            "longest_interval_s": limits,
        },
    )
    ctx.log(outcome)
    ctx.headline(
        motifs_found(
            motifs, len(trains), "pattern of intervals", "patterns of intervals"
        )
    )
    methods = sorted({str(e.meta.get("method") or "") for e in events} - {""})
    meta = {
        "kind": "intervals",
        "compare": MODE[params["compare"]],
        "method": {
            "node": NODE["id"],
            "version": str(NODE["version"]).split(".", 1)[0],
            "compare": MODE[params["compare"]],
            "series": "intervals between events"
            + (f" ({'; '.join(methods)})" if methods else ""),
            "points": int(shapes.groupby("motif").size().max()) if len(shapes) else 0,
        },
    }
    return {
        "motifs": Table.of(
            motifs, {"duration_s": "s", "t_first": "s"}, label=label, **meta
        ),
        "occurrences": Events.of(spots, label=label, method="event sequence motifs"),
        "shapes": Table.of(shapes, {"duration_s": "s"}, label=label, **meta),
        "candidates": Table.of(candidates, label=label),
        "verdict": verdict,
        "section": section,
    }


RHYTHM = np.array([1.0, 0.25, 0.25, 2.0, 0.25, 0.25])
"""A rhythm of six intervals: long, two short, longer, two short."""


def synthetic(with_rhythm: bool, seed: int, count: int = 1500) -> Events:
    """Pulses at irregular intervals and, if asked, a rhythm returning 15 times.

    The rhythm comes at a different tempo each time (0.7 to 1.4 times a
    minute): only its proportions are fixed. Every three hundred pulses
    the rate changes, as it does from day to night.
    """
    rng = np.random.default_rng(seed)
    rate = np.repeat(rng.uniform(0.6, 1.6, count // 300 + 1), 300)[:count]
    gaps = rng.gamma(2.0, 30.0, count) * rate
    if with_rhythm:
        slots = np.arange(10, count - 10, 2 * len(RHYTHM) + 4)
        for s in np.sort(rng.choice(slots, 15, replace=False)):
            gaps[s : s + len(RHYTHM)] = RHYTHM * 60 * rng.uniform(0.7, 1.4)
    times = 1_764_547_200.0 + np.cumsum(gaps)
    frame = pd.DataFrame(
        {
            "t_start": times - 0.5,
            "t_end": times + 0.5,
            "t_peak": times,
            "amplitude_uv": 100.0,
            "polarity": 1,
        }
    )
    return Events.of(frame, label="c")


def power(ctx: Context) -> PowerResult:
    """A rhythm at changing tempi is found; irregular pulses give none."""
    params = {
        "shortest": 6,
        "longest": 6,
        "lengths": 1,
        "compare": "rhythm at any tempo",
        "longest_interval_s": 0.0,
        "fewest": 4,
        "motifs_per_length": 1,
        "radius": 2.0,
        "surrogates": 39,
        "alpha": 0.05,
    }
    found = 0
    for seed in (1, 2):
        rng = np.random.default_rng(seed)
        for with_rhythm in (True, False):
            times = trains_of([synthetic(with_rhythm, seed)])["c"]
            motifs, *_ = search_train(
                "c", times, np.zeros(len(times), dtype=np.int64), params, rng
            )
            if with_rhythm:
                found += int(len(motifs) > 0 and motifs["occurrences"].max() >= 8)
            else:
                found += int(len(motifs) == 0)
    return ctx.power_result(4, found, minimum=4, detail="rhythm found, irregular not")


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Irregular pulses with a rhythm of six intervals returning fifteen times."""
    return {"events": [synthetic(True, 1)]}, {
        "shortest": 4,
        "longest": 6,
        "lengths": 2,
        "motifs_per_length": 1,
        "surrogates": 79,
    }
