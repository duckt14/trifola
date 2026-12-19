# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Polarity: do the pulses push in a preferred direction?

A contact that degrades pushes nearly always the same way; a symmetric
process does not. The share of positive pulses is tested against one half
(two-sided exact binomial); fewer than eight pulses are too few.

A preferred direction is a trait of a mechanism, not a proof of one: it
excludes a symmetric process, nothing more. And the test against one half
answers a question about one population: whether two populations are the
same thing is *Polarity comparison*'s question (in October the specimen's
72% with p = 0.10 against the control's 13% read as "only one has a
direction", while the direct comparison gave p = 1.2e-07).
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Events, PowerResult, Table, Verdict
from mycelia_sdk.comparison import amplitudes, powered_negative
from mycelia_sdk.events import polarity_test
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

from ._synthetic import cases, short_pulses

NODE = {
    "id": "mycelia.origin.polarity",
    "name": "Polarity",
    "category": "Origin",
    "summary": {
        "does": "Checks whether pulses prefer one direction, up or down.",
        "when": "Artefacts often go both ways alike; living activity may not.",
        "gives": "How many go up, and whether the share departs from half.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "zar1999",
            "role": "method",
            "note": (
                "the share of positive pulses against one half, by the exact "
                "binomial test"
            ),
        },
    ],
    "inputs": {
        "events": {
            "type": "Events",
            "label": "Pulses",
            "description": "The pulses to look at, from Short pulses.",
        }
    },
    "outputs": {
        "test": {
            "type": "Table",
            "label": "Positive share",
            "description": (
                "How many go up, how many in all, and the test of their share."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Preferred direction",
            "description": "Whether the pulses prefer one direction.",
            "answers": {
                "preferred direction": "The pulses prefer one direction.",
                "no preferred direction": "The pulses go up and down alike.",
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
    "guardrails": ["power.checked"],
    "power_check": "power",
    "example": "example",
}

SIGNIFICANCE = 0.01


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """The share of positive pulses and its test."""
    events: Events = inputs["events"]
    test = polarity_test(amplitudes(events))
    if test is None:
        verdict = Verdict(
            "preferred direction",
            "not applicable",
            caveats=(f"{len(amplitudes(events))} pulses: too few",),
        )
        row: dict[str, Any] = {
            "positive": None,
            "n": len(amplitudes(events)),
            "share": None,
            "p": None,
        }
    else:
        row = dict(test)
        positive = test["p"] < SIGNIFICANCE
        powered, stands = powered_negative(
            ctx, positive, params["check_power"], power, "the polarity test"
        )
        verdict = Verdict(
            "preferred direction",
            "preferred direction"
            if positive
            else ("no preferred direction" if stands else "inconclusive"),
            statistic=test["share"],
            p=test["p"],
            caveats=(
                f"{test['positive']} positive of {test['n']}",
                "a direction excludes a symmetric process; it names no mechanism",
            ),
            power_checked=powered,
        )
    ctx.log(f"{events.label}: {verdict.outcome}")
    ctx.headline(
        {
            "preferred direction": f"The events of {events.label} prefer one "
            f"direction: {max(test['positive'], test['n'] - test['positive'])} of "
            f"{test['n']} go " + ("up" if 2 * test["positive"] > test["n"] else "down")
            if test is not None
            else "",
            "no preferred direction": f"The events of {events.label} go up and down "
            "alike",
            "inconclusive": f"Whether the events of {events.label} prefer a direction "
            "is undecided: the test was not shown able to find it",
        }.get(verdict.outcome, "Not tested: too few events")
    )
    numbers = []
    paragraphs = []
    if test is not None:
        numbers.append(
            number(
                say("{label}: positive pulses", label=events.label),
                say("{share:.0f}%", share=100 * test["share"]),
                key=True,
            )
        )
        paragraphs.append(
            say(
                "{positive} positive of {count}; two-sided binomial against one "
                "half, p = {p:.3g}.",
                positive=test["positive"],
                count=test["n"],
                p=test["p"],
            )
        )
    else:
        paragraphs.append(
            say(
                "{count} pulses: too few for a polarity test.",
                count=len(amplitudes(events)),
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Polarity: {label}", label=events.label),
        subject=events.label,
        paragraphs=paragraphs,
        numbers=numbers,
        verdict=verdict,
        caveats=[
            say("a direction excludes a symmetric process; it names no mechanism")
        ],
    )
    return {
        "test": Table.of(pd.DataFrame([row]), label=events.label),
        "verdict": verdict,
        "section": section,
    }


def power(ctx: Context) -> PowerResult:
    """The unstable contact's direction must be found; the independent pulses' not."""
    found = 0
    unstable = polarity_test(
        np.array([p["amplitude"] for p in short_pulses(cases()["unstable"][0])])
    )
    independent = polarity_test(
        np.array([p["amplitude"] for p in short_pulses(cases()["independent"][0])])
    )
    found += int(unstable is not None and unstable["p"] < SIGNIFICANCE)
    found += int(independent is not None and independent["p"] >= SIGNIFICANCE)
    return ctx.power_result(
        2, found, detail="a direction found, a symmetric process not"
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Eighteen pulses, thirteen positive (the October specimen's share)."""
    signs = np.array([1.0] * 13 + [-1.0] * 5)
    events = Events.of(
        {
            "t_start": np.arange(18) * 600.0,
            "t_end": np.arange(18) * 600.0,
            "amplitude_uv": signs * 10.0,
        },
        label="specimen",
        role="living specimen",
    )
    return {"events": events}, {"check_power": False}
