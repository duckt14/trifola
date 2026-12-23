# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Counts at a common amplitude: does A have more events than B, size for size?

Each recording is usually searched at a threshold set by its own noise, and
two such thresholds are two sieves with different meshes. In October the
specimen was searched at 4.75 µV and the shorted input at 0.19 µV: 20 pulses
against 219, and the conclusion "no excess, they are artefacts". But the
219 were all between 0.2 and 0.6 µV and the 20 between 5 and 100: above a
common 5 µV the specimen had twenty and the instrument none. That mistake
is why this node exists (the ``threshold.common`` guardrail).

The events of both sides are counted above the same amplitudes: from the
lowest both searches could see (the larger of the two thresholds) to the
largest observed, in five logarithmic steps rounded to 0.01 µV. At each, an
exact test for two Poisson counts with different exposures (binomial,
one-sided: does A have more?) and the excess, the ratio of the two rates.

The verdict reads the lowest common amplitude: *excess* if p < 0.01.
"""

from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, Events, PowerResult, Problem, Table, Verdict
from trifola_sdk.comparison import (
    amplitudes,
    excess_message,
    hours,
    powered_negative,
    same_transient,
)
from trifola_sdk.events import PULSE_MAX_S, common_amplitude_rows, find_pulses
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section

NODE = {
    "id": "trifola.statistics.common_amplitude",
    "name": "Counts at a common amplitude",
    "category": "Statistics",
    "summary": {
        "does": "Compares two sets of events size for size: does A have more than B?",
        "when": (
            "When specimen and control differ in noise, so plain counts would mislead."
        ),
        "gives": "Counts at each amplitude, and the answer at the deciding one.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "przyborowski1940",
            "role": "method",
            "note": (
                "two Poisson counts with different exposures compared, given their "
                "total, by the binomial"
            ),
        },
    ],
    "inputs": {
        "a": {
            "type": "Events",
            "label": "Events of A (the specimen)",
            "description": "Events of the specimen, the side expected to have more.",
        },
        "b": {
            "type": "Events",
            "label": "Events of B (the control)",
            "description": "Events of the control, to compare with.",
        },
    },
    "outputs": {
        "counts": {
            "type": "Table",
            "label": "Counts by amplitude",
            "description": (
                "One row per amplitude: the counts and rates of both, and the test."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Excess in A",
            "description": "Whether A has more events than B, size for size.",
            "answers": {
                "excess": "A has more events than B, size for size, beyond chance.",
                "no excess": "A has no more events than B, size for size.",
                "inconclusive": (
                    "Undecided: no effect was found, "
                    "but the test was not shown able to"
                    " find one of the size that "
                    "matters."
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
        "check_power": {
            "type": "bool",
            "default": True,
            "label": "Run the power check with the test",
            "description": (
                "Also check that the test could have found an effect, so "
                "that a 'no' is a real no and not a test too weak to see."
            ),
        },
    },
    "requires": ["pandas", "scipy"],
    "guardrails": ["transient.same", "power.checked"],
    "power_check": "power",
    "example": "example",
}

SIGNIFICANCE = 0.01


def rows_of(
    a: Events, b: Events
) -> list[tuple[float, int, int, dict[str, Any] | None]]:
    """The rows of :func:`~trifola_sdk.events.common_amplitude_rows` for two tables."""
    first, second = a.threshold_uv, b.threshold_uv
    if first is None or second is None:
        raise Problem(
            "The event tables do not say the threshold they were found at.",
            why="Counts are compared at an amplitude both thresholds reach.",
            fix="Link events made by an event node of TRIFOLA (Short pulses "
            "records its threshold).",
        )
    return common_amplitude_rows(
        amplitudes(a), first, hours(a), amplitudes(b), second, hours(b)
    )


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """The counts and the verdict on the lowest common amplitude."""
    a: Events = inputs["a"]
    b: Events = inputs["b"]
    same_transient(ctx, a, b)
    rows = rows_of(a, b)
    frame = pd.DataFrame(
        [
            {
                "amplitude_uv": level,
                "count_a": na,
                "count_b": nb,
                "rate_a": None if test is None else test["rate_a"],
                "rate_b": None if test is None else test["rate_b"],
                "excess": None if test is None else test["excess"],
                "p": None if test is None else test["p"],
            }
            for level, na, nb, test in rows
        ],
        columns=[
            "amplitude_uv",
            "count_a",
            "count_b",
            "rate_a",
            "rate_b",
            "excess",
            "p",
        ],
    )
    caveats = []
    amp_a, amp_b = np.abs(amplitudes(a)), np.abs(amplitudes(b))
    if len(amp_a) and len(amp_b) and amp_a.min() > amp_b.max():
        caveats.append(
            f"the populations do not overlap: the smallest of {a.label} "
            f"({amp_a.min():.2f} uV) is {amp_a.min() / amp_b.max():.0f} times the "
            f"largest of {b.label} ({amp_b.max():.2f} uV)"
        )
    decisive = rows[0][3] if rows else None
    if decisive is None:
        verdict = Verdict(
            "excess at a common amplitude",
            "not applicable",
            caveats=("no event above a common amplitude",),
        )
    else:
        positive = decisive["p"] < SIGNIFICANCE
        powered, stands = powered_negative(
            ctx, positive, params["check_power"], power, "the rate test"
        )
        outcome = "excess" if positive else ("no excess" if stands else "inconclusive")
        caveats.insert(
            0,
            f"at {rows[0][0]:.2f} uV and above: {decisive['rate_a']:.2f} against "
            f"{decisive['rate_b']:.2f} per hour",
        )
        verdict = Verdict(
            "excess at a common amplitude",
            outcome,
            statistic=decisive["excess"],
            p=decisive["p"],
            caveats=tuple(caveats),
            power_checked=powered,
        )
    ctx.log(f"{a.label} against {b.label}: {verdict.outcome}")
    level = f" at {rows[0][0]:.2f} µV and above" if decisive is not None else ""
    ctx.headline(
        {
            "excess": f"{a.label} has more events than {b.label}{level}, beyond chance",
            "no excess": f"{a.label} has no more events than {b.label}{level}",
            "inconclusive": f"Whether {a.label} has more events than {b.label}{level} "
            "is undecided: the test was not shown able to find it",
        }.get(verdict.outcome, "Not tested: no event above a common amplitude")
    )
    messages = []
    if decisive is not None:
        messages.append(
            say(
                "at {level:.2f} µV and above: {rate_a:.2f} against {rate_b:.2f} "
                "per hour",
                level=rows[0][0],
                rate_a=decisive["rate_a"],
                rate_b=decisive["rate_b"],
            )
        )
    else:
        messages.append(say("no event above a common amplitude"))
    if len(amp_a) and len(amp_b) and amp_a.min() > amp_b.max():
        messages.append(
            say(
                "the populations do not overlap: the smallest of {a} ({low:.2f} µV) "
                "is {times:.0f} times the largest of {b} ({high:.2f} µV)",
                a=a.label,
                low=amp_a.min(),
                times=amp_a.min() / amp_b.max(),
                b=b.label,
                high=amp_b.max(),
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Counts at a common amplitude: {a} against {b}", a=a.label, b=b.label),
        subject=a.label,
        paragraphs=[
            say(
                "Above {level:.2f} µV: {count_a} in {a}, {count_b} in {b}.",
                level=level,
                count_a=na,
                a=a.label,
                count_b=nb,
                b=b.label,
            )
            for level, na, nb, _ in rows
        ],
        numbers=[
            number(
                say("{a} against {b}, at a common amplitude", a=a.label, b=b.label),
                excess_message(decisive["excess"], decisive["p"]),
            )
        ]
        if decisive is not None
        else [],
        verdict=verdict,
        caveats=messages,
    )
    return {
        "counts": Table.of(
            frame,
            {"amplitude_uv": "uV", "rate_a": "1/h", "rate_b": "1/h"},
            label=a.label,
            control=b.label,
        ),
        "verdict": verdict,
        "section": section,
    }


def synthetic(count: int, seed_rng: np.random.Generator) -> np.ndarray:
    """Ten hours of 30 nV noise at 4.99 Hz with ``count`` pulses of 20 µV."""
    fs = 4.99
    n = int(10 * 3600 * fs)
    values: np.ndarray = 100.0 + seed_rng.normal(0, 0.03, n)
    for i in seed_rng.choice(np.arange(50, n - 50), count, replace=False):
        values[i] += 20.0 * seed_rng.choice([-1, 1])
    return values


def counts(na: int, nb: int) -> tuple[float, dict[str, Any] | None]:
    """The lowest common amplitude and its test, for a synthetic pair."""
    fs = 4.99
    rng = np.random.default_rng(13)
    first, second = synthetic(na, rng), synthetic(nb, rng)
    time = np.arange(len(first)) / fs
    found = []
    for values in (first, second):
        pulses, scale, step = find_pulses(time, values)
        short = [p["amplitude"] for p in pulses if p["duration_s"] <= PULSE_MAX_S]
        found.append((np.array(short), 8.0 * scale, len(values) * step / 3600))
    rows = common_amplitude_rows(*found[0], *found[1])
    return (rows[0][0], rows[0][3]) if rows else (float("nan"), None)


def power(ctx: Context) -> PowerResult:
    """Three times the pulses must be an excess; the same number must not."""
    _, triple = counts(120, 40)
    _, same = counts(40, 40)
    found = int(triple is not None and triple["p"] < SIGNIFICANCE)
    found += int(same is not None and same["p"] >= SIGNIFICANCE)
    return ctx.power_result(2, found, detail="an excess found, an equal rate not")


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Twenty large events against forty small ones, as October."""
    rng = np.random.default_rng(1)
    big = rng.uniform(5, 100, 20) * rng.choice([-1, 1], 20)
    small = rng.uniform(0.2, 0.6, 40) * rng.choice([-1, 1], 40)

    def table(values: np.ndarray, threshold: float, label: str, role: str) -> Events:
        n = len(values)
        return Events.of(
            {
                "t_start": np.arange(n) * 60.0,
                "t_end": np.arange(n) * 60.0,
                "amplitude_uv": values,
            },
            label=label,
            role=role,
            threshold_uv=threshold,
            hours=10.0,
        )

    return {
        "a": table(big, 4.75, "specimen", "living specimen"),
        "b": table(small, 0.19, "shorted", "shorted input"),
    }, {"check_power": False}
