# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Rate comparison: does A have more events per hour than B?

An exact test for two Poisson counts with different exposures: if the rate
is the same, the number falling in A, given the total, follows a binomial
with probability A's share of the time. One-sided (does A have more?). The
excess is the ratio of the two rates, not of observed over expected, which
is always pulled towards one because the expected holds half the observed
(on a synthetic with three times the pulses it gave 1.52 instead of 3).

**Only at the same threshold.** Counts found at different thresholds are
not comparable: in October, 4.75 µV against 0.19 µV reversed a conclusion.
The node stops unless both tables were found at the same amplitude (the
``threshold.common`` guardrail): search both with a *fixed* threshold, or
use *Counts at a common amplitude*, which compares size for size.
"""

import math
from typing import Any

import pandas as pd

from trifola_sdk import Context, Events, PowerResult, Table, Verdict
from trifola_sdk.comparison import (
    amplitudes,
    excess_message,
    hours,
    powered_negative,
    same_transient,
)
from trifola_sdk.events import compare_rates
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section

from .common_amplitude import counts

NODE = {
    "id": "trifola.statistics.rate_comparison",
    "name": "Rate comparison",
    "category": "Statistics",
    "summary": {
        "does": "Compares how many events per hour two sets have.",
        "when": "To compare a specimen with a control.",
        "gives": "Counts, hours and rates of both, and the answer.",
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
            "label": "Events of A",
            "description": "Events of the specimen, the side expected to have more.",
        },
        "b": {
            "type": "Events",
            "label": "Events of B",
            "description": "Events of the control, to compare with.",
        },
    },
    "outputs": {
        "test": {
            "type": "Table",
            "label": "Counts and rates",
            "description": "Counts, hours and rates of both, and the test.",
        },
        "verdict": {
            "type": "Verdict",
            "label": "Excess in A",
            "description": "Whether A has more events per hour than B.",
            "answers": {
                "excess": "A has more events per hour than B, beyond chance.",
                "no excess": "A has no more events per hour than B.",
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
    "guardrails": ["threshold.common", "transient.same", "power.checked"],
    "power_check": "power",
    "example": "example",
}

SIGNIFICANCE = 0.01


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """The test, after checking the thresholds are the same."""
    a: Events = inputs["a"]
    b: Events = inputs["b"]
    first, second = a.threshold_uv, b.threshold_uv
    ctx.guard(
        "threshold.common",
        first is not None
        and second is not None
        and math.isclose(first, second, rel_tol=1e-9, abs_tol=0.0),
        f"{a.label} was searched at "
        + ("an unknown threshold" if first is None else f"{first:.3f} uV")
        + f", {b.label} at "
        + ("an unknown threshold" if second is None else f"{second:.3f} uV"),
    )
    same_transient(ctx, a, b)
    na, nb = len(amplitudes(a)), len(amplitudes(b))
    test = compare_rates(na, hours(a), nb, hours(b))
    row: dict[str, Any] = {
        "count_a": na,
        "count_b": nb,
        "hours_a": hours(a),
        "hours_b": hours(b),
    }
    if test is None:
        verdict = Verdict(
            "rate excess", "not applicable", caveats=("no event on either side",)
        )
    else:
        row.update(test)
        positive = test["p"] < SIGNIFICANCE
        powered, stands = powered_negative(
            ctx, positive, params["check_power"], power, "the rate test"
        )
        verdict = Verdict(
            "rate excess",
            "excess" if positive else ("no excess" if stands else "inconclusive"),
            statistic=test["excess"],
            p=test["p"],
            caveats=(f"{test['rate_a']:.2f} against {test['rate_b']:.2f} per hour",),
            power_checked=powered,
        )
    ctx.log(f"{a.label} against {b.label}: {na} and {nb} events, {verdict.outcome}")
    rates = (
        f" ({test['rate_a']:.2f} against {test['rate_b']:.2f} an hour)"
        if test is not None
        else ""
    )
    ctx.headline(
        {
            "excess": f"{a.label} has more events than {b.label}, beyond chance"
            + rates,
            "no excess": f"{a.label} has no more events than {b.label}" + rates,
            "inconclusive": f"Whether {a.label} has more events than {b.label} is "
            "undecided: the test was not shown able to find it" + rates,
        }.get(verdict.outcome, "Not tested: no event on either side")
    )
    units = {"hours_a": "h", "hours_b": "h", "rate_a": "1/h", "rate_b": "1/h"}
    section = report_section(
        ctx,
        NODE,
        params,
        say("Rate comparison: {a} against {b}", a=a.label, b=b.label),
        subject=a.label,
        paragraphs=[
            say(
                "{count_a} events in {hours_a:.2f} h against {count_b} in "
                "{hours_b:.2f} h, both at {threshold:.2f} µV.",
                count_a=na,
                hours_a=hours(a),
                count_b=nb,
                hours_b=hours(b),
                threshold=first if first is not None else float("nan"),
            )
        ],
        numbers=[]
        if test is None
        else [
            number(
                say("{a} against {b}, rate", a=a.label, b=b.label),
                excess_message(test["excess"], test["p"]),
            )
        ],
        verdict=verdict,
    )
    return {
        "test": Table.of(pd.DataFrame([row]), units, label=a.label, control=b.label),
        "verdict": verdict,
        "section": section,
    }


def power(ctx: Context) -> PowerResult:
    """Three times the pulses must be an excess; the same number must not."""
    _, triple = counts(120, 40)
    _, same = counts(40, 40)
    found = int(triple is not None and triple["p"] < SIGNIFICANCE)
    found += int(same is not None and same["p"] >= SIGNIFICANCE)
    return ctx.power_result(2, found, detail="an excess found, an equal rate not")


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Thirty events against ten, both searched at 5 µV over ten hours."""

    def table(n: int, label: str) -> Events:
        return Events.of(
            {
                "t_start": [60.0 * k for k in range(n)],
                "t_end": [60.0 * k for k in range(n)],
                "amplitude_uv": [6.0] * n,
            },
            label=label,
            role="living specimen",
            threshold_uv=5.0,
            hours=10.0,
        )

    return {"a": table(30, "A"), "b": table(10, "B")}, {"check_power": False}
