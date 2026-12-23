# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Is there an order? The syntax of motifs, or of states, in time.

Turned into symbols, a recording becomes a sequence: the families of its
motifs one after the other (from *Motif families*, or the motifs
themselves), or the classes of *State classes* run by run. This node asks
whether that sequence follows rules beyond the frequencies of its symbols:

* **which follows which**: for every pair of symbols, how often the second
  comes right after the first, against the same symbols in random order:
  *preferred* transitions come more often than chance, *avoided* ones less;
* **order as a whole**: the information the previous symbol gives about the
  next (mutual information), against the same random orders;
* **memory beyond one step**: whether the symbol two steps back adds
  information beyond the previous one, against sequences drawn from the
  observed transitions alone (a Markov chain of the first order): a syntax
  with longer phrases, not only pairs.

**What counts as a sequence.** Symbols of one channel, in order of time; a
pause longer than *Longest pause* (by default five times the median pause)
starts a new sequence: what comes after a night of silence does not follow
what came before. Classes are taken run by run (a long stay in one state is
one symbol), so only changes of state are counted, never a state followed
by itself.

**The random orders.** Shuffled within each *Shuffle within* (each day by
default): symbols that are frequent in one week and rare in another would
otherwise make every symbol seem to follow itself. All the transition tests
are corrected together (Benjamini-Hochberg).

Review of the station's ``translator_continuous_tokenization.py`` and
``visualize_syntax.py`` (known by their names and their place in the
pipeline: the scripts were not at hand). Written from the method: symbols
from tested families or classes rather than from thresholds on raw values,
transitions and memory tested against shuffled and Markov sequences.
"""

from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, Events, PowerResult, Problem, Table, Verdict
from trifola_sdk import wording as plain
from trifola_sdk.nulls import benjamini_hochberg
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section

NODE = {
    "id": "trifola.motifs.motif_syntax",
    "name": "Motif syntax",
    "category": "Motifs",
    "summary": {
        "does": "Checks whether motifs, or states, follow one another in an order.",
        "when": "After finding motifs or classes, to look for a grammar.",
        "gives": (
            "How often each succession happens against chance, and "
            "whether there is an order."
        ),
    },
    "version": "1.1.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "shannon1948",
            "role": "method",
            "note": "the mutual information between a symbol and the next",
        },
        {
            "key": "benjamini1995",
            "role": "method",
            "note": "the correction across transitions",
        },
        {
            "key": "phipson2010",
            "role": "method",
            "note": (
                "p values from the shuffled and Markov sequences, counting the "
                "observed one"
            ),
        },
    ],
    "inputs": {
        "occurrences": {
            "type": "Events",
            "label": "Occurrences",
            "multiple": True,
            "optional": True,
            "description": "Occurrences of motifs, whose order in time to study.",
        },
        "classes": {
            "type": "Table",
            "label": "State classes",
            "optional": True,
            "description": (
                "State classes window by window, whose order in time to study."
            ),
        },
    },
    "outputs": {
        "transitions": {
            "type": "Table",
            "label": "Transitions",
            "description": (
                "One row per succession: how often it happens, against "
                "chance, preferred or avoided."
            ),
        },
        "summary": {
            "type": "Table",
            "label": "Summary",
            "description": (
                "The sequence in one row: how much order it holds, and "
                "how far back it remembers."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether the motifs or states follow one another in an "
                "order beyond chance."
            ),
            "answers": {
                "an order: k preferred and m avoided transitions": (
                    "Some successions are preferred and some avoided, beyond chance."
                ),
                "no order beyond chance": (
                    "Motifs follow one another in no order beyond chance."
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
        "longest_pause_h": {
            "type": "float",
            "default": 0.0,
            "min": 0.0,
            "unit": "h",
            "label": "Longest pause (0: five times the median)",
            "description": (
                "A pause longer than this breaks a sequence; 0: five times the median."
            ),
        },
        "shuffle_within": {
            "type": "choice",
            "default": "each day",
            "choices": ["each day", "the whole recording"],
            "label": "Shuffle within",
            "description": (
                "Shuffle the order within each day, or over the whole recording."
            ),
        },
        "shuffles": {
            "type": "int",
            "default": 999,
            "min": 99,
            "label": "Shuffles",
            "description": "How many shuffled orders make the chance to beat.",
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

LEAST_TRANSITIONS = 20


class Sequence:
    """Symbols as integers, their pieces and their days."""

    def __init__(
        self, symbols: list[str], piece: np.ndarray, day: np.ndarray, runs: bool
    ):
        self.names = sorted(set(symbols))
        lookup = {s: i for i, s in enumerate(self.names)}
        self.codes = np.array([lookup[s] for s in symbols], dtype=np.int64)
        self.piece = piece
        self.day = day
        self.runs = runs
        self.k = len(self.names)
        follow = np.zeros(len(self.codes), dtype=bool)
        follow[1:] = piece[1:] == piece[:-1]
        self.follow = follow


def from_occurrences(frame: pd.DataFrame, pause_h: float) -> tuple[Sequence, float]:
    """Families (or motifs) by channel and time; long pauses cut the sequence."""
    if "family" in frame and frame["family"].notna().any():
        frame = frame[frame["family"].notna()]
        symbol = frame["family"].map(lambda f: f"family {int(f)}")
    elif "motif" in frame:
        symbol = frame["motif"].astype(str)
    else:
        raise Problem(
            "These events name no motif nor family.",
            why="The sequence is made of the families (or motifs) of the occurrences.",
            fix="Link the occurrences of Motif search, Event sequence motifs "
            "or Motif families.",
        )
    frame = frame.assign(symbol=symbol)
    time = "t_start" if "t_start" in frame else "t_peak"
    channel = (
        frame["channel"] if "channel" in frame else pd.Series("", index=frame.index)
    )
    frame = frame.assign(channel=channel.astype(str)).sort_values(["channel", time])
    t = frame[time].to_numpy(float)
    same = np.r_[
        False, frame["channel"].to_numpy()[1:] == frame["channel"].to_numpy()[:-1]
    ]
    pauses = np.diff(t)[same[1:]]
    median = float(np.median(pauses)) if len(pauses) else 0.0
    limit = pause_h * 3600 if pause_h > 0 else 5 * median
    starts = ~same | np.r_[True, np.diff(t) > limit]
    piece = np.cumsum(starts) - 1
    day = np.floor(t / 86400).astype(np.int64)
    return Sequence(list(frame["symbol"]), piece, day, runs=False), limit / 3600


def from_classes(table: Table) -> Sequence:
    """Classes run by run; a missing window cuts the sequence."""
    frame = table.data.to_pandas()
    if "class" not in frame or "t" not in frame:
        raise Problem(
            "This table holds no classes.",
            why="The syntax of states is read from the class of each window.",
            fix="Link the Classes output of State classes.",
        )
    channel = (
        frame["channel"] if "channel" in frame else pd.Series("", index=frame.index)
    )
    frame = frame.assign(channel=channel.astype(str)).sort_values(["channel", "t"])
    t = frame["t"].to_numpy(float)
    gaps = np.diff(t)
    step = float(np.median(gaps[gaps > 0])) if (gaps > 0).any() else 1.0
    labels = frame["class"].to_numpy()
    channels = frame["channel"].to_numpy()
    symbols, pieces, days = [], [], []
    piece = -1
    for i in range(len(frame)):
        new_piece = (
            i == 0 or channels[i] != channels[i - 1] or t[i] - t[i - 1] > 1.5 * step
        )
        if new_piece:
            piece += 1
        if new_piece or labels[i] != labels[i - 1]:
            symbols.append(f"class {labels[i]}")
            pieces.append(piece)
            days.append(int(np.floor(t[i] / 86400)))
    return Sequence(
        symbols, np.array(pieces), np.array(days, dtype=np.int64), runs=True
    )


def counts_of(codes: np.ndarray, follow: np.ndarray, k: int) -> np.ndarray:
    """Transition counts: rows the symbol before, columns the one after."""
    table = np.zeros((k, k))
    np.add.at(table, (codes[:-1][follow[1:]], codes[1:][follow[1:]]), 1)
    return table


def information(table: np.ndarray, runs: bool) -> float:
    """Mutual information of consecutive symbols (bits); runs leave out self pairs."""
    t = table.copy()
    if runs:
        np.fill_diagonal(t, 0)
    total = t.sum()
    if total == 0:
        return 0.0
    p = t / total
    rows, cols = p.sum(axis=1, keepdims=True), p.sum(axis=0, keepdims=True)
    with np.errstate(divide="ignore", invalid="ignore"):
        terms = np.where(p > 0, p * np.log2(p / (rows * cols)), 0.0)
    return float(terms.sum())


def shuffled(seq: Sequence, by_day: bool, rng: np.random.Generator) -> np.ndarray:
    """The symbols in random order within each day (or the whole recording)."""
    out = seq.codes.copy()
    groups = seq.day if by_day else np.zeros(len(out), dtype=np.int64)
    for g in np.unique(groups):
        where = np.flatnonzero(groups == g)
        out[where] = seq.codes[rng.permutation(where)]
    return out


def conditional_entropy(
    codes: np.ndarray, follow: np.ndarray, k: int, order: int
) -> float:
    """H(X_t | the previous ``order`` symbols), in bits, within pieces."""
    # every step back must stay in the piece
    valid = np.ones(len(codes), dtype=bool)
    valid[:order] = False
    for lag in range(order):
        valid[order:] &= follow[order - lag : len(codes) - lag]
    index = np.flatnonzero(valid)
    if not len(index):
        return float("nan")
    context = np.zeros(len(index), dtype=np.int64)
    for lag in range(1, order + 1):
        context = context * k + codes[index - lag]
    joint = context * k + codes[index]
    _, joint_counts = np.unique(joint, return_counts=True)
    _, context_counts = np.unique(context, return_counts=True)

    def entropy(counts: np.ndarray) -> float:
        p = counts / counts.sum()
        return float(-(p * np.log2(p)).sum())

    return entropy(joint_counts) - entropy(context_counts)


def markov(seq: Sequence, rng: np.random.Generator) -> np.ndarray:
    """A sequence drawn from the observed first-order transitions, piece by piece."""
    table = counts_of(seq.codes, seq.follow, seq.k) + 1e-9
    if seq.runs:
        np.fill_diagonal(table, 0)
    rows = table / table.sum(axis=1, keepdims=True)
    out = seq.codes.copy()
    for i in range(1, len(out)):
        if seq.follow[i]:
            out[i] = rng.choice(seq.k, p=rows[out[i - 1]])
    return out


def examine(
    seq: Sequence, params: dict[str, Any], rng: np.random.Generator
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Transitions against shuffles; information and memory against their nulls."""
    by_day = params["shuffle_within"] == "each day"
    observed = counts_of(seq.codes, seq.follow, seq.k)
    nulls = np.empty((params["shuffles"], seq.k, seq.k))
    infos = np.empty(params["shuffles"])
    for s in range(params["shuffles"]):
        codes = shuffled(seq, by_day, rng)
        nulls[s] = counts_of(codes, seq.follow, seq.k)
        infos[s] = information(nulls[s], seq.runs)
    rows = []
    for a in range(seq.k):
        for b in range(seq.k):
            if seq.runs and a == b:
                continue
            drawn = nulls[:, a, b]
            more = float((np.sum(drawn >= observed[a, b]) + 1) / (len(drawn) + 1))
            less = float((np.sum(drawn <= observed[a, b]) + 1) / (len(drawn) + 1))
            rows.append(
                {
                    "before": seq.names[a],
                    "after": seq.names[b],
                    "count": int(observed[a, b]),
                    "expected": float(drawn.mean()),
                    "ratio": float(observed[a, b] / drawn.mean())
                    if drawn.mean() > 0
                    else np.nan,
                    "p_more": more,
                    "p_less": less,
                }
            )
    table = pd.DataFrame(rows)
    p = np.r_[table["p_more"].to_numpy(), table["p_less"].to_numpy()]
    q = benjamini_hochberg(p)
    half = len(table)
    table["q_more"], table["q_less"] = q[:half], q[half:]
    table["kind"] = np.where(
        table["q_more"] <= params["alpha"],
        "preferred",
        np.where(table["q_less"] <= params["alpha"], "avoided", ""),
    )
    mi = information(observed, seq.runs)
    gain = conditional_entropy(seq.codes, seq.follow, seq.k, 1) - conditional_entropy(
        seq.codes, seq.follow, seq.k, 2
    )
    gains = []
    for _ in range(min(params["shuffles"], 199)):
        codes = markov(seq, rng)
        gains.append(
            conditional_entropy(codes, seq.follow, seq.k, 1)
            - conditional_entropy(codes, seq.follow, seq.k, 2)
        )
    gains_arr = np.asarray(gains)
    summary = {
        "symbols": seq.k,
        "sequence_length": len(seq.codes),
        "transitions": int(observed.sum() - (np.trace(observed) if seq.runs else 0)),
        "information_bits": mi,
        "information_null_bits": float(np.median(infos)),
        "information_p": float((np.sum(infos >= mi) + 1) / (len(infos) + 1)),
        "memory_gain_bits": float(gain),
        "memory_null_bits": float(np.nanmedian(gains_arr)),
        "memory_p": float((np.sum(gains_arr >= gain) + 1) / (len(gains_arr) + 1))
        if np.isfinite(gain)
        else np.nan,
    }
    return table, summary


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Build the sequence of symbols and test its order."""
    occurrences = inputs.get("occurrences") or []
    occurrences = occurrences if isinstance(occurrences, list) else [occurrences]
    classes = inputs.get("classes")
    if bool(occurrences) == (classes is not None):
        raise Problem(
            "Link either the occurrences of motifs or the classes of states.",
            why="The node reads one sequence of symbols: from both it would "
            "not know which, from neither it has none.",
            fix="Keep one of the two inputs linked.",
        )
    pause_h = np.nan
    if occurrences:
        frame = pd.concat([e.data.to_pandas() for e in occurrences], ignore_index=True)
        seq, pause_h = from_occurrences(frame, params["longest_pause_h"])
        label = occurrences[0].label if len(occurrences) == 1 else "motifs"
    else:
        assert classes is not None
        seq = from_classes(classes)
        label = classes.label
    transitions = int(seq.follow.sum())
    things = "states" if classes is not None else "motifs"
    if seq.k < 2 or transitions < LEAST_TRANSITIONS:
        return too_short(seq.k, transitions, label, things, params, ctx)
    rng = np.random.default_rng(ctx.seed)
    table, summary = examine(seq, params, rng)
    summary["longest_pause_h"] = pause_h
    preferred = table[table["kind"] == "preferred"]
    avoided = table[table["kind"] == "avoided"]
    ordered = (
        summary["information_p"] <= params["alpha"] or len(preferred) or len(avoided)
    )
    if ordered:
        outcome = (
            f"an order: {len(preferred)} preferred and {len(avoided)} avoided "
            "transitions"
        )
        words = say(
            "an order: {more} preferred and {less} avoided transitions",
            more=len(preferred),
            less=len(avoided),
        )
    else:
        outcome = "no order beyond chance"
        words = say("no order beyond chance")
    caveats = []
    if summary["memory_p"] <= params["alpha"]:
        caveats.append(
            "the symbol two steps back adds information: phrases longer than pairs"
        )
    verdict = Verdict(
        test="transitions against the symbols shuffled within days; memory against "
        "first-order Markov sequences",
        outcome=outcome,
        statistic=summary["information_bits"],
        p=summary["information_p"],
        caveats=tuple(caveats),
        power_checked=True,
        correction="Benjamini-Hochberg across the transitions",
    )
    paragraphs = [
        say(
            "{n} symbols in a sequence of {length} ({transitions} transitions), "
            "against {shuffles} orders shuffled within {within}: {outcome}. The "
            "previous symbol tells {mi:.3f} bits about the next (in random order "
            "{null:.3f}, p = {p:.3g}); the one before it adds {gain:.3f} bits (from "
            "the transitions alone {gnull:.3f}, p = {gp:.3g}).",
            n=summary["symbols"],
            length=summary["sequence_length"],
            transitions=summary["transitions"],
            shuffles=params["shuffles"],
            within=say("each day")
            if params["shuffle_within"] == "each day"
            else say("the whole recording"),
            outcome=words,
            mi=summary["information_bits"],
            null=summary["information_null_bits"],
            p=summary["information_p"],
            gain=summary["memory_gain_bits"],
            gnull=summary["memory_null_bits"],
            gp=summary["memory_p"],
        )
    ]
    for _, row in pd.concat([preferred, avoided]).iterrows():
        paragraphs.append(
            say(
                "{before} followed by {after}: {count} times, {expected:.1f} by chance "
                "({kind}).",
                before=row["before"],
                after=row["after"],
                count=int(row["count"]),
                expected=row["expected"],
                kind=say("preferred") if row["kind"] == "preferred" else say("avoided"),
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Motif syntax: {label}", label=label),
        subject=label,
        paragraphs=paragraphs,
        numbers=[number(say("Order"), words, key=True)],
        verdict=verdict,
        data={"summary": summary},
    )
    ctx.log(outcome)
    ctx.headline(
        f"The {things} follow an order: {plain.counted(len(preferred), 'succession')} "
        f"preferred and {len(avoided)} avoided, beyond chance"
        + (
            "; the order reaches back more than one step"
            if summary["memory_p"] <= params["alpha"]
            else ""
        )
        if ordered
        else f"The {things} follow one another in no order beyond chance"
    )
    return {
        "transitions": Table.of(table, label=label),
        "summary": Table.of(
            pd.DataFrame([summary]), {"longest_pause_h": "h"}, label=label
        ),
        "verdict": verdict,
        "section": section,
    }


TRANSITION_COLUMNS = (
    "before",
    "after",
    "count",
    "expected",
    "ratio",
    "p_more",
    "p_less",
    "q_more",
    "q_less",
    "kind",
)


def too_short(
    symbols: int,
    transitions: int,
    label: str,
    things: str,
    params: dict[str, Any],
    ctx: Context,
) -> dict[str, Any]:
    """Too few kinds or too few transitions: no order to test, and it says so.

    One kind of motif, or a short sequence, is an answer, not a fault: the
    node hands on empty tables and a verdict that says why nothing was tested.
    """
    why = (
        f"only {symbols} kind of {things[:-1]}"
        if symbols < 2
        else f"{transitions} transitions, at least {LEAST_TRANSITIONS} needed"
    )
    outcome = "not tested: too few symbols or transitions"
    verdict = Verdict(
        test="transitions against the symbols shuffled within days; not run",
        outcome=outcome,
        caveats=(f"{symbols} symbols and {transitions} transitions",),
    )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Motif syntax: {label}", label=label),
        subject=label,
        paragraphs=[
            say(
                "{n} symbols and {transitions} transitions: an order needs at "
                "least two symbols and {least} transitions, so none was tested.",
                n=symbols,
                transitions=transitions,
                least=LEAST_TRANSITIONS,
            )
        ],
        numbers=[number(say("Order"), say("not tested"), key=True)],
        verdict=verdict,
    )
    ctx.log(outcome)
    ctx.headline(f"No order to look for: {why}")
    return {
        "transitions": Table.of(
            pd.DataFrame(columns=list(TRANSITION_COLUMNS)), label=label
        ),
        "summary": Table.of(
            pd.DataFrame([{"symbols": symbols, "transitions": transitions}]),
            label=label,
        ),
        "verdict": verdict,
        "section": section,
    }


GRAMMAR = {0: [1], 1: [2], 2: [0, 3], 3: [0]}
"""A small grammar: A then B, B then C, C then A or D, D then A."""


def synthetic(ordered: bool, seed: int, count: int = 300) -> Events:
    """Occurrences of four families, following the grammar or in random order."""
    rng = np.random.default_rng(seed)
    symbols = [int(rng.integers(4))]
    for _ in range(count - 1):
        if ordered:
            symbols.append(int(rng.choice(GRAMMAR[symbols[-1]])))
        else:
            symbols.append(int(rng.integers(4)))
    t = 1_764_547_200.0 + np.cumsum(rng.gamma(3.0, 1200.0, count))
    frame = pd.DataFrame(
        {
            "channel": "c",
            "family": np.array(symbols) + 1,
            "t_start": t,
            "t_end": t + 600,
            "t_peak": t + 300,
        }
    )
    return Events.of(frame, label="synthetic")


def power(ctx: Context) -> PowerResult:
    """A grammar is found with its transitions; a random order is not."""
    params = {
        "longest_pause_h": 0.0,
        "shuffle_within": "each day",
        "shuffles": 199,
        "alpha": 0.05,
    }
    found = 0
    for seed in range(2):
        rng = np.random.default_rng(seed)
        for ordered in (True, False):
            seq, _ = from_occurrences(synthetic(ordered, seed).data.to_pandas(), 0.0)
            table, summary = examine(seq, params, rng)
            preferred = set(
                zip(
                    table.loc[table["kind"] == "preferred", "before"],
                    table.loc[table["kind"] == "preferred", "after"],
                    strict=True,
                )
            )
            if ordered:
                found += int(
                    ("family 1", "family 2") in preferred
                    and summary["information_p"] <= 0.05
                )
            else:
                found += int(not preferred and summary["information_p"] > 0.05)
    return ctx.power_result(
        4, found, minimum=4, detail="grammar found, random order not"
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Four families following a small grammar."""
    return {"occurrences": [synthetic(True, 1)]}, {"shuffles": 199}
