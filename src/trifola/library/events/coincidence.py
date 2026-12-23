# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Do events come together on several channels more often than by chance?

With several electrodes on one organism the same question comes back: are
the events of each channel its own, or do they appear on many channels at
once? This node counts, for every pair of channels, the events of one that
have an event of the other within ``tolerance_s``, and compares the count
with what chance gives: the events of the second channel are shifted
circularly by a random amount, which keeps how many there are and how they
are spaced, and destroys only their alignment with the first. The p value
is empirical, corrected over the pairs (Benjamini-Hochberg; guardrail
``fdr.default``).

What coincidence means is not decided here. Events that coincide far more
than chance have a shared cause: something electrical reaching every lead
(interference, a moving reference, crosstalk), or an event of the whole
organism. Their *delays* tell the two apart: ``median_delay_s`` gives, for
each pair, the median time from an event of the first channel to its
partner on the second. A delay of zero is electrical; a delay of minutes,
always in the same direction, is something travelling (*Propagation*
measures it on the signals themselves). Set ``tolerance_s`` wide enough to
hold the delays expected: events that follow each other by more than it
are not counted as together.

Review of the station's ``spike_detection_v5.py``: the test is v5's
(circular shift, empirical p), pair by pair instead of pooled, corrected
over the pairs, with the delays reported; v5's reading ("simultaneous,
therefore an artefact") was too narrow, as its own successor
(``propagation_analysis.py``) showed, and is not repeated.
"""

from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, Events, PowerResult, Problem, Table, Verdict
from trifola_sdk import wording as plain
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section

NODE = {
    "id": "trifola.events.coincidence",
    "name": "Coincidence",
    "category": "Events",
    "summary": {
        "does": (
            "Checks whether events on different channels happen "
            "together more often than by chance."
        ),
        "when": "When you want to know whether channels react as one.",
        "gives": (
            "A row per pair of channels, and whether they coincide beyond chance."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "phipson2010",
            "role": "method",
            "note": (
                "the p value against circular shifts, counting the observed alignment"
            ),
        },
        {
            "key": "benjamini1995",
            "role": "method",
            "note": "the correction across pairs of channels",
        },
    ],
    "inputs": {
        "events": {
            "type": "Events",
            "label": "Events of several channels",
            "description": (
                "Events of two or more channels together, for instance "
                "from Short pulses on a set."
            ),
        }
    },
    "outputs": {
        "pairs": {
            "type": "Table",
            "label": "Pair by pair",
            "description": (
                "One row per pair of channels: how often their events "
                "coincide, against chance."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Verdict",
            "description": (
                "Whether events come together on several channels more "
                "often than chance."
            ),
            "answers": {
                "together in k of n pairs": (
                    "Events of k pairs of channels come"
                    " together more often than chance."
                ),
                "more often than chance, but weakly": (
                    "Some pairs come together slightly more often, too little to count."
                ),
                "no pair together more than chance": (
                    "Events do not come together more often than chance."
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
        "tolerance_s": {
            "type": "float",
            "default": 60.0,
            "min": 0.0,
            "unit": "s",
            "label": "Together: within",
            "description": "Two events this close in time count as together.",
        },
        "permutations": {
            "type": "int",
            "default": 500,
            "min": 10,
            "label": "Shifts for the null",
            "description": (
                "How many shuffled versions of the data make the chance "
                "to beat. More: a finer p value, a longer run."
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
            "label": "Correct for several pairs (Benjamini-Hochberg)",
            "description": (
                "With several tests at once, keep the share of false "
                "findings under the significance (Benjamini-Hochberg). "
                "Leave it on."
            ),
        },
    },
    "guardrails": ["fdr.default"],
    "power_check": "power",
    "example": "example",
}

ALERT_RATIO = 2.0
"""Coincidences at least this many times the chance level count as many."""


def matched(a: np.ndarray, b: np.ndarray, tolerance: float) -> tuple[int, np.ndarray]:
    """Events of ``a`` with one of ``b`` within ``tolerance``: count and delays."""
    if not len(a) or not len(b):
        return 0, np.array([])
    position = np.searchsorted(b, a)
    left = b[np.clip(position - 1, 0, len(b) - 1)]
    right = b[np.clip(position, 0, len(b) - 1)]
    nearest = np.where(np.abs(left - a) <= np.abs(right - a), left, right)
    delay = nearest - a
    close = np.abs(delay) <= tolerance
    return int(close.sum()), delay[close]


def test_pair(
    a: np.ndarray,
    b: np.ndarray,
    span: tuple[float, float],
    tolerance: float,
    permutations: int,
    rng: np.random.Generator,
) -> dict[str, float]:
    """One pair: observed coincidences against circular shifts of ``b``."""
    observed, delays = matched(a, b, tolerance)
    start, end = span
    length = end - start
    null = np.empty(permutations)
    for i in range(permutations):
        shifted = np.sort((b - start + rng.uniform(0, length)) % length + start)
        null[i] = matched(a, shifted, tolerance)[0]
    mean = float(null.mean())
    return {
        "events_a": len(a),
        "events_b": len(b),
        "coincidences": observed,
        "null_mean": mean,
        "ratio": observed / mean if mean > 0 else (np.inf if observed else np.nan),
        "p": float((np.sum(null >= observed) + 1) / (permutations + 1)),
        "median_delay_s": float(np.median(delays)) if len(delays) else np.nan,
    }


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Test every pair of channels."""
    events: Events = inputs["events"]
    frame = events.data.to_pandas()
    if "channel" not in frame or frame["channel"].nunique() < 2:
        raise Problem(
            "The events come from fewer than two channels.",
            why="Coincidence compares the events of one channel with those of others.",
            fix="Link the events of at least two channels (Gather recordings, "
            "then an event node).",
        )
    time = "t_peak" if "t_peak" in frame else "t_start"
    names = sorted(frame["channel"].unique())
    pairs_count = len(names) * (len(names) - 1) // 2
    ctx.guard(
        "fdr.default",
        params["fdr"] or pairs_count == 1,
        f"{pairs_count} pairs tested without correcting for their number",
    )
    span = (float(frame["t_start"].min()), float(frame["t_end"].max()))
    hours = events.meta.get("hours")
    rng = np.random.default_rng(ctx.seed)
    times = {
        n: np.sort(frame.loc[frame["channel"] == n, time].to_numpy(float))
        for n in names
    }
    rows = []
    for i, first in enumerate(names):
        for second in names[i + 1 :]:
            result = test_pair(
                times[first],
                times[second],
                span,
                params["tolerance_s"],
                params["permutations"],
                rng,
            )
            rows.append({"first": first, "second": second, **result})
    table = pd.DataFrame(rows)
    p = table["p"].to_numpy()
    table["q"] = benjamini_hochberg(p) if params["fdr"] else p
    table["together"] = (table["q"] < params["alpha"]) & (table["ratio"] >= ALERT_RATIO)
    together = int(table["together"].sum())
    weak = int(((table["q"] < params["alpha"]) & ~table["together"]).sum())
    outcome = (
        f"together in {together} of {len(table)} pair(s)"
        if together
        else f"more often than chance, but weakly, in {weak} pair(s)"
        if weak
        else "no pair together more than chance"
    )
    in_words = (
        say("together in {count} of {pairs} pair(s)", count=together, pairs=len(table))
        if together
        else say("more often than chance, but weakly, in {count} pair(s)", count=weak)
        if weak
        else say("no pair together more than chance")
    )
    verdict = Verdict(
        test="coincidences against circular shifts, empirical p",
        outcome=outcome,
        statistic=float(table["ratio"].replace(np.inf, np.nan).max()),
        p=float(table["q"].min()),
        caveats=(),
        power_checked=True,
        correction="Benjamini-Hochberg" if params["fdr"] else "",
    )
    ctx.log(f"{len(names)} channels, {len(table)} pairs: {outcome}")
    ctx.headline(
        f"Events coincide more often than chance in {together} of "
        f"{plain.counted(len(table), 'pair')} of channels"
        if together
        else f"Events coincide slightly more than chance in {weak} of "
        f"{plain.counted(len(table), 'pair')}, too little to count"
        if weak
        else "Events do not coincide more than chance "
        f"({plain.counted(len(table), 'pair')} of channels)"
    )
    paragraphs = [
        say(
            "Events within {tolerance:g} s of each other, pair by pair, against "
            "{n} circular shifts: {outcome}.",
            tolerance=params["tolerance_s"],
            n=params["permutations"],
            outcome=in_words,
        )
    ]
    for _, row in table.iterrows():
        paragraphs.append(
            say(
                "{first} and {second}: {count} coincidences against {null:.1f} by "
                "chance ({ratio:.2f} times, q = {q:.3g}); median delay {delay:.4g} s.",
                first=row["first"],
                second=row["second"],
                count=int(row["coincidences"]),
                null=row["null_mean"],
                ratio=row["ratio"],
                q=row["q"],
                delay=row["median_delay_s"],
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Coincidence between channels"),
        subject=events.label,
        paragraphs=paragraphs,
        numbers=[
            number(
                say("Coincidence: pairs together"),
                say("{together} of {pairs}", together=together, pairs=len(table)),
            )
        ],
        verdict=verdict,
        data={
            "pairs": table.replace({np.inf: None, np.nan: None}).to_dict("records"),
            "hours": hours,
        },
    )
    return {
        "pairs": Table.of(table, {"median_delay_s": "s"}, label=events.label),
        "verdict": verdict,
        "section": section,
    }


def benjamini_hochberg(p: np.ndarray) -> np.ndarray:
    """Benjamini-Hochberg adjusted p values, in the order given."""
    n = len(p)
    order = np.argsort(p)
    ranked = p[order] * n / (np.arange(n) + 1)
    adjusted = np.minimum.accumulate(ranked[::-1])[::-1]
    out = np.empty(n)
    out[order] = np.clip(adjusted, 0, 1)
    return out


def events_of(seed: int, shared: bool, n: int = 60, span: float = 86400.0) -> Events:
    """Three channels: either sharing their events (two minutes apart) or not."""
    rng = np.random.default_rng(seed)
    base = np.sort(rng.uniform(0, span, n))
    rows = []
    for k in range(3):
        times = base + 120 * k if shared else np.sort(rng.uniform(0, span, n))
        rows += [
            {"t_start": t, "t_end": t + 60, "amplitude_uv": 20.0, "channel": f"ch{k}"}
            for t in times
        ]
    return Events.of(pd.DataFrame(rows), label="synthetic", hours=span / 3600)


def power(ctx: Context) -> PowerResult:
    """Shared events must be found together; independent ones must not."""
    found = 0
    rng = np.random.default_rng(0)
    for seed in range(3):
        for shared in (True, False):
            frame = events_of(seed, shared).data.to_pandas()
            a = np.sort(frame.loc[frame["channel"] == "ch0", "t_start"].to_numpy())
            b = np.sort(frame.loc[frame["channel"] == "ch1", "t_start"].to_numpy())
            result = test_pair(a, b, (0.0, 86400.0), 180.0, 200, rng)
            significant = result["p"] < 0.05 and result["ratio"] >= ALERT_RATIO
            found += int(significant == shared)
    return ctx.power_result(6, found, detail="shared events together, independent not")


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Three channels whose events follow one another two minutes apart."""
    return {"events": events_of(1, True)}, {"tolerance_s": 180.0, "permutations": 200}
