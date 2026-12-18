# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Does the specimen's map swing more than the control's? Row against row.

Each frequency row of each map is taken against its own usual level (nine
windows of smoothing, edges left out), and its contrast is the 90th
percentile of how far it strays, on a logarithmic scale. The two maps are
compared frequency by frequency: the median ratio says whether the whole
spectrum rises and falls together; the maximum, and where it falls, whether
one time scale has bouts of its own.

Readings, from synthetics of known nature: *general* (median above 1.3),
*one scale* (maximum above 1.5), otherwise *nothing that noise does not
explain*.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, PowerResult, Table, Verdict
from mycelia_sdk.methods import (
    compare_rows,
    normalise_rows,
    read_comparison,
    spectrogram,
)
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

from .spectrogram import matrix

NODE = {
    "id": "mycelia.noise.spectrogram_contrast",
    "name": "Row-by-row contrast",
    "category": "Time-frequency",
    "summary": {
        "does": (
            "Compares a specimen's spectrogram with a control's, "
            "frequency by frequency."
        ),
        "when": "To tell bouts of activity from what noise does.",
        "gives": (
            "How much more the specimen swings at each frequency, and what that means."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "specimen": {
            "type": "Table",
            "label": "Specimen map",
            "description": "The specimen's spectrogram, from Spectrogram.",
        },
        "control": {
            "type": "Table",
            "label": "Control map",
            "description": "A control's spectrogram, from Spectrogram.",
        },
    },
    "outputs": {
        "rows": {
            "type": "Table",
            "label": "Ratio by frequency",
            "description": (
                "One row per frequency: how much more the specimen swings"
                " than the control."
            ),
        },
        "reading": {
            "type": "Verdict",
            "label": "Reading",
            "description": (
                "What the contrast says: bouts at one time scale, the "
                "whole spectrum moving together, or nothing."
            ),
            "answers": {
                "bouts at one time scale": (
                    "The specimen comes in bouts at one"
                    " time scale, more than the "
                    "control."
                ),
                "general modulation of activity": (
                    "The specimen's whole spectrum rises and falls together."
                ),
                "nothing that noise does not explain": (
                    "The specimen swings no more than the control."
                ),
                "inconclusive": (
                    "Undecided: no effect was found, "
                    "but the test was not shown able to"
                    " find one of the size that "
                    "matters."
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
        "smoothing": {
            "type": "int",
            "default": 9,
            "min": 1,
            "label": "Windows of smoothing",
            "description": "How many windows are smoothed together before comparing.",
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
    "requires": ["scipy", "pandas"],
    "guardrails": ["power.checked"],
    "power_check": "power",
    "example": "example",
}

READINGS = {
    "general": "general modulation of activity",
    "scale": "bouts at one time scale",
    "nothing": "nothing that noise does not explain",
}


def compare(specimen: Table, control: Table, smoothing: int = 9) -> dict[str, Any]:
    """Median, maximum and where, for two map tables."""
    fa, _, sa = matrix(specimen)
    fb, _, sb = matrix(control)
    return compare_rows(
        fa, normalise_rows(sa, smoothing), fb, normalise_rows(sb, smoothing)
    )


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """The ratios by frequency and their reading."""
    found = compare(inputs["specimen"], inputs["control"], params["smoothing"])
    kind = read_comparison(found)
    powered = False
    outcome = READINGS[kind]
    if kind == "nothing" and params["check_power"]:
        result = power(ctx)
        powered = result.found >= result.minimum
    if kind == "nothing" and not ctx.guard(
        "power.checked",
        powered,
        "a contrast that finds nothing, without its power check",
    ):
        outcome = "inconclusive"
    ctx.log(
        f"median {found['median']:.2f}x, maximum {found['maximum']:.2f}x at "
        f"{found['frequency']:.5f} Hz: {outcome}"
    )
    name = inputs["specimen"].label or "The specimen"
    control = inputs["control"].label or "the control"
    if outcome == "inconclusive":
        reading = (
            f"{name} swings no more than {control}, but the test was not shown "
            "able to find bouts"
        )
    elif kind == "general":
        reading = f"{name}'s whole spectrum rises and falls together: its activity "
        reading += "changes as a whole"
    elif kind == "scale":
        reading = (
            f"{name} comes in bouts of about {1 / (found['frequency'] * 60):.0f} min, "
            f"swinging {found['maximum']:.1f} times more than {control}"
        )
    else:
        reading = f"{name} swings no more than {control}: no bouts beyond noise"
    ctx.headline(reading)
    rows = pd.DataFrame(
        {"frequency_hz": found["frequencies"], "ratio": found["ratios"]}
    )
    verdict = Verdict(
        "row-by-row spectrogram contrast",
        outcome,
        statistic=found["maximum"],
        caveats=(
            f"median {found['median']:.2f}",
            f"maximum at {found['frequency']:.5f} Hz",
        ),
        power_checked=powered or kind != "nothing",
    )
    specimen, control = inputs["specimen"].label, inputs["control"].label
    section = report_section(
        ctx,
        NODE,
        params,
        say(
            "Spectrogram of {label} against {control}, row by row",
            label=specimen or "the specimen",
            control=control or "the control",
        ),
        subject=specimen,
        paragraphs=[
            say(
                "Ratio of how much each frequency row swings, specimen over "
                "control: median {median:.2f}, maximum {maximum:.2f} at "
                "{frequency:.2f} mHz.",
                median=found["median"],
                maximum=found["maximum"],
                frequency=found["frequency"] * 1000,
            )
        ],
        numbers=[
            number(
                say("spectrogram against «{control}»", control=control or "control"),
                say(
                    "{reading} (median {median}\u00d7, maximum {maximum}\u00d7)",
                    reading=say(READINGS[kind]),
                    median=round(float(found["median"]), 2),
                    maximum=round(float(found["maximum"]), 2),
                ),
                key=True,
            )
        ],
        verdict=verdict,
    )
    return {
        "rows": Table.of(rows, {"frequency_hz": "Hz"}, label=specimen),
        "reading": verdict,
        "section": section,
    }


def power(ctx: Context) -> PowerResult:
    """Five-minute bursts in a noise must read as bouts at one scale."""
    rng = np.random.default_rng(8)
    fs = 5.0
    n = int(10 * 3600 * fs)
    t = np.arange(n) / fs
    control = rng.normal(0, 1, n)
    specimen = rng.normal(0, 1, n)
    for start in np.linspace(0.1, 0.9, 6) * t[-1]:
        inside = (t >= start) & (t < start + 1800)
        specimen[inside] += 3.0 * np.sin(2 * np.pi * t[inside] / 300.0)
    fa, _, sa, _ = spectrogram(t, specimen)
    fb, _, sb, _ = spectrogram(t, control)
    found = compare_rows(fa, normalise_rows(sa), fb, normalise_rows(sb))
    return ctx.power_result(
        1,
        1 if read_comparison(found) == "scale" else 0,
        detail="bursts of a five-minute rhythm",
    )


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two maps of three hours of noise each."""
    from .spectrogram import run as draw

    rng = np.random.default_rng(9)
    t = np.arange(3 * 3600 * 5) * 0.2
    from mycelia_sdk.series import recording_from_arrays

    maps = [
        draw(
            {"recording": recording_from_arrays(t, rng.normal(0, 1, len(t)))},
            {"window_s": 600.0, "step_s": 120.0, "per_decade": 12},
            ctx,
        )["map"]
        for _ in range(2)
    ]
    return {"specimen": maps[0], "control": maps[1]}, {"check_power": False}
