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

from mycelia_sdk import Context, Events, PowerResult, Table, Verdict
from mycelia_sdk.comparison import amplitudes, hours, powered_negative, same_transient
from mycelia_sdk.events import PULSE_MAX_S, common_amplitude_rows, find_pulses

NODE = {
    "id": "mycelia.statistics.common_amplitude",
    "name": "Counts at a common amplitude",
    "category": "Statistics",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "a": {"type": "Events", "label": "Events of A (the specimen)"},
        "b": {"type": "Events", "label": "Events of B (the control)"},
    },
    "outputs": {
        "counts": {"type": "Table", "label": "Counts by amplitude"},
        "verdict": {"type": "Verdict", "label": "Excess in A"},
    },
    "params": {
        "check_power": {
            "type": "bool",
            "default": True,
            "label": "Run the power check with the test",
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
    """The rows of :func:`~mycelia_sdk.events.common_amplitude_rows` for two tables."""
    first, second = a.threshold_uv, b.threshold_uv
    if first is None or second is None:
        raise ValueError("both event tables must say the threshold they were found at")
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
    return {
        "counts": Table.of(
            frame, {"amplitude_uv": "uV", "rate_a": "1/h", "rate_b": "1/h"}
        ),
        "verdict": verdict,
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
