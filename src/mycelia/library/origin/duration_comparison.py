# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Duration comparison: do the specimen's pulses last like the control's?

A pulse of one sample and one of a second can have different origins even
at the same amplitude: duration is a trait of the mechanism that a count
does not see. The durations of the two populations (time above half the
peak) are compared with a two-sided Mann-Whitney test, on all pulses and
in the common amplitude band, because duration may depend on amplitude;
the verdict reads the common band when there is one. Fewer than eight
pulses on either side are too few.

Durations are multiples of the sampling step, so they have many ties: the
test's p accounts for them, but with few distinct values it loses power,
and its power check is made on durations of that kind.

Like every origin node, it can only exclude: a difference says the two
populations are not the same, never which mechanism makes the specimen's
(the ``origin.exclusion`` guardrail; the reference must be a control).
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Events, PowerResult, Table, Verdict
from mycelia_sdk.comparison import control_reference, exclusion, powered_negative
from mycelia_sdk.events import common_band, compare_durations, in_band
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

NODE = {
    "id": "mycelia.origin.duration_comparison",
    "name": "Duration comparison",
    "category": "Origin",
    "summary": {
        "does": "Compares how long the specimen's pulses last with a control's.",
        "when": "To tell living activity from artefacts that look alike.",
        "gives": "The comparison, for all pulses and for pulses of the same size.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "mann1947",
            "role": "method",
            "note": (
                "the durations of the two populations compared, without assuming "
                "their distribution"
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
                "The comparison of durations: all pulses, and pulses of "
                "the same size only."
            ),
        },
        "verdict": {
            "type": "Verdict",
            "label": "Same duration",
            "description": "Whether the specimen's pulses last like the control's.",
            "answers": {
                "different": (
                    "The pulses last differently: they are not the same population."
                ),
                "not different": "The pulses last alike.",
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


def durations(events: Events) -> tuple[np.ndarray, np.ndarray]:
    """Amplitudes and durations of the events that have both."""
    amplitude = events.column("amplitude_uv").astype(float)
    duration = events.column("duration_s").astype(float)
    keep = np.isfinite(amplitude) & np.isfinite(duration)
    return amplitude[keep], duration[keep]


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Both tests, and the verdict on the decisive one."""
    specimen: Events = inputs["specimen"]
    control: Events = inputs["control"]
    excludes = control_reference(ctx, specimen, control)
    amp_a, dur_a = durations(specimen)
    amp_b, dur_b = durations(control)
    band = common_band(amp_a, amp_b, float(params["band_share"]))
    every = compare_durations(dur_a, dur_b)
    banded = (
        compare_durations(dur_a[in_band(amp_a, band)], dur_b[in_band(amp_b, band)])
        if band
        else None
    )
    empty = {"median_a": None, "median_b": None, "n_a": None, "n_b": None, "p": None}
    rows = [
        {
            "pulses": "all",
            "band_low_uv": None,
            "band_high_uv": None,
            **(every or empty),
        },
        {
            "pulses": "common band",
            "band_low_uv": band[0] if band else None,
            "band_high_uv": band[1] if band else None,
            **(banded or empty),
        },
    ]
    decisive, where = (banded, "common band") if banded else (every, "all pulses")
    if decisive is None:
        verdict = Verdict(
            "same duration as the control",
            "not applicable",
            caveats=("fewer than eight pulses on one side",),
        )
    else:
        different = decisive["p"] < SIGNIFICANCE
        powered, stands = powered_negative(
            ctx, different, params["check_power"], power, "the duration comparison"
        )
        verdict = Verdict(
            "same duration as the control",
            "different"
            if different
            else ("not different" if stands else "inconclusive"),
            p=decisive["p"],
            caveats=(
                f"{where}: median {decisive['median_a']:.2f} s against "
                f"{decisive['median_b']:.2f} s",
                excludes,
            ),
            power_checked=powered,
        )
    ctx.log(f"{specimen.label} against {control.label}: {verdict.outcome}")
    ctx.headline(
        {
            "different": f"The pulses of {specimen.label} last differently from "
            f"those of {control.label}: they are not the same population",
            "not different": f"The pulses of {specimen.label} last like those of "
            f"{control.label}",
            "inconclusive": f"Whether the pulses of {specimen.label} last like those "
            f"of {control.label} is undecided: the test lacks power",
        }.get(verdict.outcome, "Not tested: too few pulses on one side")
    )
    units = {
        "band_low_uv": "uV",
        "band_high_uv": "uV",
        "median_a": "s",
        "median_b": "s",
    }
    section = report_section(
        ctx,
        NODE,
        params,
        say("Duration comparison: {a} against {b}", a=specimen.label, b=control.label),
        subject=specimen.label,
        paragraphs=[
            say(
                "{name}: median {median_a:.2f} s against {median_b:.2f} s, "
                "Mann-Whitney p = {p:.2e}.",
                name=say(name),
                median_a=test["median_a"],
                median_b=test["median_b"],
                p=test["p"],
            )
            for name, test in (("All pulses", every), ("In the common band", banded))
            if test is not None
        ],
        numbers=[]
        if decisive is None
        else [
            number(
                say("durations, {a} against {b}", a=specimen.label, b=control.label),
                say("p = {p:.2e}", p=decisive["p"]),
            )
        ],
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


def steps(rng: np.random.Generator, mean_samples: float, n: int) -> np.ndarray:
    """Durations of ``n`` pulses in whole steps of 0.2 s (at least one)."""
    return 0.2 * (1 + rng.poisson(mean_samples - 1, n))


def power(ctx: Context) -> PowerResult:
    """Pulses of two samples against four must differ; two against two must not."""
    rng = np.random.default_rng(7)
    longer = compare_durations(steps(rng, 2, 40), steps(rng, 4, 40))
    alike = compare_durations(steps(rng, 2, 40), steps(rng, 2, 40))
    found = int(longer is not None and longer["p"] < SIGNIFICANCE)
    found += int(alike is not None and alike["p"] >= SIGNIFICANCE)
    return ctx.power_result(
        2, found, detail="different durations told apart, equal ones not"
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Twenty pulses of about four samples against forty of about two."""
    rng = np.random.default_rng(5)

    def table(n: int, mean: float, label: str, role: str) -> Events:
        return Events.of(
            {
                "t_start": np.arange(n) * 60.0,
                "t_end": np.arange(n) * 60.0,
                "amplitude_uv": rng.uniform(5, 30, n),
                "duration_s": steps(rng, mean, n),
            },
            label=label,
            role=role,
        )

    return {
        "specimen": table(20, 4, "specimen", "living specimen"),
        "control": table(40, 2, "electrodes", "inert substrate"),
    }, {"check_power": False}
