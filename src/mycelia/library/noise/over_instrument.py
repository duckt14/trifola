# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""How far the specimen rises above the instrument, scale by scale.

Divides the specimen's deviation by the instrument's (a shorted input) at
every window length both curves have. The ratio at the shortest scale says
how much the specimen adds to the instrument's own noise; at the longest,
how much its slow wandering exceeds the instrument's.
"""

from typing import Any

import pandas as pd

from mycelia_sdk import AllanCurve, Context, Problem, Table
from mycelia_sdk import wording as plain
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

NODE = {
    "id": "mycelia.noise.over_instrument",
    "name": "Specimen over instrument",
    "category": "Noise",
    "summary": {
        "does": (
            "Compares the specimen's noise curve with the instrument's, scale by scale."
        ),
        "when": (
            "To know how far the specimen stands above what the "
            "instrument alone records."
        ),
        "gives": (
            "How many times larger the specimen's noise is, at each window length."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "allan1966",
            "role": "background",
            "note": "the Allan-type curves whose ratio is taken",
        },
    ],
    "inputs": {
        "specimen": {
            "type": "AllanCurve",
            "label": "Specimen",
            "description": "The specimen's Allan curve, from Allan deviation.",
        },
        "instrument": {
            "type": "AllanCurve",
            "label": "Instrument (shorted input)",
            "description": "The shorted input's Allan curve, from Allan deviation.",
        },
    },
    "outputs": {
        "ratios": {
            "type": "Table",
            "label": "Ratios by scale",
            "description": (
                "One row per window length: both noises and how many "
                "times larger the specimen's is."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {},
    "requires": ["pandas"],
    "guardrails": ["transient.same"],
    "example": "example",
}


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """One row per common scale."""
    specimen: AllanCurve = inputs["specimen"]
    instrument: AllanCurve = inputs["instrument"]
    a = dict(zip(specimen.column("tau_s"), specimen.column("adev"), strict=True))
    b = dict(zip(instrument.column("tau_s"), instrument.column("adev"), strict=True))
    common = sorted(set(a) & set(b))
    if not common:
        raise Problem(
            "The two curves share no window length.",
            why="The specimen is compared with the instrument at each common length.",
            fix="Measure both with the same window lengths.",
        )
    discarded = (
        specimen.meta.get("discarded_s", 0.0),
        instrument.meta.get("discarded_s", 0.0),
    )
    # a shorted input has no electrode to settle: discarding nothing from it
    # is right, so the rule applies between recordings that both have one
    if "shorted input" not in (specimen.meta.get("role"), instrument.meta.get("role")):
        ctx.guard(
            "transient.same",
            discarded[0] == discarded[1],
            f"{specimen.label} lost {discarded[0] / 3600:.2f} h, "
            f"{instrument.label} {discarded[1] / 3600:.2f} h",
        )
    frame = pd.DataFrame(
        {
            "tau_s": common,
            "specimen_uv": [a[k] for k in common],
            "instrument_uv": [b[k] for k in common],
            "ratio": [a[k] / b[k] for k in common],
        }
    )
    ctx.log(
        f"{specimen.label} over {instrument.label}: "
        f"{a[common[0]] / b[common[0]]:.1f}x at {common[0]:g} s, "
        f"{a[common[-1]] / b[common[-1]]:.1f}x at {common[-1]:g} s"
    )
    first, last = a[common[0]] / b[common[0]], a[common[-1]] / b[common[-1]]
    ctx.headline(
        f"{specimen.label} varies {first:.1f} times as much as {instrument.label} "
        f"over {plain.duration(common[0])}, {last:.1f} times over "
        f"{plain.duration(common[-1])}"
        + (": close to the instrument's own noise" if max(first, last) < 2 else "")
    )
    short, long = common[0], common[-1]
    numbers = []
    for curve in (instrument, specimen):
        slope = curve.meta.get("slope")
        if slope is None:
            continue
        value = (
            say("W^{slope:+.2f} (-0.50 = white noise)", slope=float(slope))
            if curve is instrument
            else say("W^{slope:+.2f}", slope=float(slope))
        )
        numbers.append(
            number(say("Allan slope, {label}", label=curve.label), value, key=True)
        )
    numbers.append(
        number(
            say("instrument noise at {scale:g} s", scale=short),
            say("{value:.0f} nV", value=b[short] * 1000),
            key=True,
        )
    )
    for scale in (short, long):
        numbers.append(
            number(
                say(
                    "{label} above the instrument at {scale:g} s",
                    label=specimen.label,
                    scale=scale,
                ),
                say("{ratio:.0f}\u00d7", ratio=a[scale] / b[scale]),
                key=True,
            )
        )
    section = report_section(
        ctx,
        NODE,
        params,
        say(
            "{label} over the instrument ({instrument})",
            label=specimen.label,
            instrument=instrument.label,
        ),
        subject=specimen.label,
        paragraphs=[
            say(
                "{label} sits {short:.0f} times above the instrument at {first:g} s "
                "and {long:.0f} times at {last:g} s: the longer the averaging, the "
                "less the instrument contributes.",
                label=specimen.label,
                short=a[short] / b[short],
                first=short,
                long=a[long] / b[long],
                last=long,
            )
        ],
        numbers=numbers,
    )
    return {
        "ratios": Table.of(
            frame,
            {"tau_s": "s", "specimen_uv": "uV", "instrument_uv": "uV"},
            label=specimen.label,
            instrument=instrument.label,
        ),
        "section": section,
    }


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """A specimen ten times the instrument."""
    one = AllanCurve.of({"tau_s": [5.0, 10.0], "adev": [1.0, 0.8]}, label="specimen")
    two = AllanCurve.of(
        {"tau_s": [5.0, 10.0], "adev": [0.1, 0.07]},
        label="shorted",
        role="shorted input",
    )
    return {"specimen": one, "instrument": two}, {}
