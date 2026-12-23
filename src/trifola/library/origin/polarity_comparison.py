# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Polarity comparison: do the specimen's pulses and the control's push alike?

The question is not whether each population has a direction, but whether
the two are the same thing. Fisher's exact test on the counts of positive
and negative pulses of the two.

**Size for size.** Polarity may depend on amplitude: if the control's
pulses are larger, a difference could be only that. So the test is made
twice: on all pulses, and only in the *common band*, the amplitudes where
both populations live (from the larger of the two minima to the smaller of
the two 80th percentiles). The verdict reads the common band when there is
one, all pulses otherwise. Fewer than five pulses on either side are too
few.

**What it can say.** A difference excludes that the specimen's pulses are
the same population as the control's, so they do not come from what the
control contains (the electronics for a shorted input; the cables and the
electrode interface too for electrodes in an inert substrate). It never says
that they are biological: "A differs from B, so A is the fungus" was once
written (the ``origin.exclusion`` guardrail). The reference must be a
control, or the node stops.
"""

from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, Events, PowerResult, Table, Verdict
from trifola_sdk.comparison import (
    amplitudes,
    control_reference,
    exclusion,
    powered_negative,
)
from trifola_sdk.events import common_band, compare_polarity
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section

from ._synthetic import cases, short_pulses

NODE = {
    "id": "trifola.origin.polarity_comparison",
    "name": "Polarity comparison",
    "category": "Origin",
    "summary": {
        "does": "Compares the directions of the specimen's pulses with a control's.",
        "when": "To see whether specimen and control push alike.",
        "gives": "The comparison, for all pulses and for pulses of the same size.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "fisher1922",
            "role": "method",
            "note": (
                "the exact test on the counts of positive and negative pulses of "
                "the two populations"
            ),
        },
    ],
    "inputs": {
        "specimen": {
            "type": "Events",
            "label": "Pulses of the specimen",
            "description": "The specimen's pulses, from Short pulses.",
        },
        "control": {
            "type": "Events",
            "label": "Pulses of the control",
            "description": "The control's pulses, from Short pulses.",
        },
    },
    "outputs": {
        "tests": {
            "type": "Table",
            "label": "All pulses and common band",
            "description": (
                "The comparison of directions: all pulses, and pulses of "
                "the same size only."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Same direction",
            "description": (
                "Whether the specimen's pulses go up and down in the same"
                " proportions as the control's."
            ),
            "answers": {
                "different": "The pulses lean differently: not the same population.",
                "not different": "The pulses go up and down in the same proportions.",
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
        "band_share": {
            "type": "float",
            "default": 0.8,
            "min": 0.1,
            "max": 1.0,
            "label": "Common band up to this quantile",
            "description": (
                "Compare only events in the range of sizes both sides "
                "share, up to this quantile, so that size does not decide"
                " the answer."
            ),
        },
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
    "guardrails": ["origin.exclusion", "power.checked"],
    "power_check": "power",
    "example": "example",
}

SIGNIFICANCE = 0.01


def both(
    a: np.ndarray, b: np.ndarray, share: float = 0.8
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, tuple[float, float] | None]:
    """The test on all pulses, in the common band, and the band."""
    band = common_band(a, b, share)
    return (
        compare_polarity(a, b),
        (compare_polarity(a, b, band) if band else None),
        band,
    )


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Both tests, and the verdict on the decisive one."""
    specimen: Events = inputs["specimen"]
    control: Events = inputs["control"]
    excludes = control_reference(ctx, specimen, control)
    every, banded, band = both(
        amplitudes(specimen), amplitudes(control), float(params["band_share"])
    )
    rows = []
    for name, test in (("all", every), ("common band", banded)):
        rows.append(
            {
                "pulses": name,
                "band_low_uv": band[0] if name != "all" and band else None,
                "band_high_uv": band[1] if name != "all" and band else None,
                **(
                    test
                    or {
                        "positive_a": None,
                        "n_a": None,
                        "positive_b": None,
                        "n_b": None,
                        "p": None,
                    }
                ),
            }
        )
    decisive, where = (banded, "common band") if banded else (every, "all pulses")
    if decisive is None:
        verdict = Verdict(
            "same direction as the control",
            "not applicable",
            caveats=("fewer than five pulses on one side",),
        )
    else:
        different = decisive["p"] < SIGNIFICANCE
        powered, stands = powered_negative(
            ctx, different, params["check_power"], power, "the polarity comparison"
        )
        verdict = Verdict(
            "same direction as the control",
            "different"
            if different
            else ("not different" if stands else "inconclusive"),
            p=decisive["p"],
            caveats=(
                f"{where}: {decisive['positive_a']}/{decisive['n_a']} positive against "
                f"{decisive['positive_b']}/{decisive['n_b']}",
                excludes,
            ),
            power_checked=powered,
        )
    ctx.log(f"{specimen.label} against {control.label}: {verdict.outcome}")
    ctx.headline(
        {
            "different": f"The pulses of {specimen.label} go up and down in "
            f"other proportions than those of {control.label}: not the same "
            "population",
            "not different": f"The pulses of {specimen.label} go up and down like "
            f"those of {control.label}",
            "inconclusive": f"Whether the pulses of {specimen.label} lean like those "
            f"of {control.label} is undecided: the test lacks power",
        }.get(verdict.outcome, "Not tested: too few pulses on one side")
    )
    units = {"band_low_uv": "uV", "band_high_uv": "uV"}
    numbers = []
    if every is not None:
        numbers.append(
            number(
                say("polarity, {a} against {b}", a=specimen.label, b=control.label),
                say("p = {p:.2e}", p=every["p"]),
                key=True,
            )
        )
    if banded is not None:
        numbers.append(
            number(
                say("the same, at matched amplitude"),
                say("p = {p:.2e}", p=banded["p"]),
                key=True,
            )
        )
    paragraphs = [
        say(
            "{name}: {positive_a}/{count_a} positive against {positive_b}/{count_b}, "
            "Fisher's exact test p = {p:.2e}.",
            name=say(name),
            positive_a=test["positive_a"],
            count_a=test["n_a"],
            positive_b=test["positive_b"],
            count_b=test["n_b"],
            p=test["p"],
        )
        for name, test in (("All pulses", every), ("In the common band", banded))
        if test is not None
    ]
    if band:
        paragraphs.append(
            say(
                "Common band: from {low:.2f} to {high:.2f} µV.",
                low=band[0],
                high=band[1],
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Polarity comparison: {a} against {b}", a=specimen.label, b=control.label),
        subject=specimen.label,
        paragraphs=paragraphs,
        numbers=numbers,
        verdict=verdict,
        caveats=[exclusion(specimen, control)],
    )
    return {
        "tests": Table.of(
            pd.DataFrame(rows), units, label=specimen.label, control=control.label
        ),
        "verdict": verdict,
        "section": section,
    }


def power(ctx: Context) -> PowerResult:
    """Opposite directions must be told apart, the same direction must not."""
    found = 0
    for name, should_differ in (("opposite", True), ("same", False)):
        first, second = cases()[name]
        a = np.array([p["amplitude"] for p in short_pulses(first)])
        b = np.array([p["amplitude"] for p in short_pulses(second)])
        _, banded, _ = both(a, b)
        if banded is not None and (banded["p"] < SIGNIFICANCE) == should_differ:
            found += 1
    return ctx.power_result(
        2, found, detail="opposite directions told apart, equal ones not"
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """The October counts: 13 of 18 positive against 23 of 182."""
    rng = np.random.default_rng(3)

    def table(positive: int, n: int, label: str, role: str) -> Events:
        signs = np.array([1.0] * positive + [-1.0] * (n - positive))
        return Events.of(
            {
                "t_start": np.arange(n) * 60.0,
                "t_end": np.arange(n) * 60.0,
                "amplitude_uv": signs * rng.uniform(5, 30, n),
            },
            label=label,
            role=role,
        )

    return {
        "specimen": table(13, 18, "specimen", "living specimen"),
        "control": table(23, 182, "electrodes", "inert substrate"),
    }, {"check_power": False}
