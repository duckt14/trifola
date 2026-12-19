# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Allan-type deviation: the noise of a recording at each time scale.

For each window length, the level of every window is compared with the
next one (medians of adjacent windows), the slow drift is removed, and the
dispersion is measured on the quietest quarter of the changes. Plotted
against the window length on log-log axes, the curve's slope names the
noise: -0.5 is white noise (averaging longer helps), 0 is flicker (it does
not), positive values mean the level wanders more the longer one waits.

This is the measure of the October noise figure: a robust variant of the
Allan deviation, insensitive to isolated events and to drift.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import AllanCurve, Context, Problem, Recording
from mycelia_sdk import wording as plain
from mycelia_sdk.methods import SCALES, curve_slope, median_step, noise_curve
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section
from mycelia_sdk.series import recording_from_arrays

NODE = {
    "id": "mycelia.noise.allan_deviation",
    "name": "Allan deviation",
    "category": "Noise",
    "summary": {
        "does": (
            "Measures how large the noise is at each time scale (Allan deviation)."
        ),
        "when": "To know the noise of the instrument and the specimen, and its kind.",
        "gives": "A noise curve, with its slope: white noise, flicker or drift.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "allan1966",
            "role": "adapted",
            "note": (
                "the Allan deviation; here robust: medians of adjacent windows, the"
                " quietest quarter of the changes"
            ),
        },
        {
            "key": "barnes1971",
            "role": "background",
            "note": "the slope names the noise: -0.5 white, 0 flicker",
        },
    ],
    "inputs": {"recording": {"type": "Recording", "label": "Recording"}},
    "outputs": {
        "curve": {
            "type": "AllanCurve",
            "label": "Deviation by scale",
            "description": (
                "The noise at each window length, for Specimen over "
                "instrument or Noise figure."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "scales": {
            "type": "str",
            "default": "5, 10, 20, 30, 60, 120, 300, 600",
            "label": "Window lengths (s)",
            "description": (
                "The window lengths to measure, in seconds, separated by commas."
            ),
        },
        "slope_from_s": {
            "type": "float",
            "default": 30.0,
            "min": 0.0,
            "unit": "s",
            "label": "Slope from this scale up",
            "description": "The slope is measured from this window length up.",
        },
        "minimum_samples": {
            "type": "int",
            "default": 3000,
            "min": 10,
            "label": "Fewest samples to measure",
            "description": (
                "A recording with fewer samples than this is not measured."
            ),
        },
    },
    "requires": ["pandas"],
    "example": "example",
}


def scales_of(text: str) -> tuple[float, ...]:
    """The window lengths written as ``5, 10, 20``."""
    values = tuple(float(x) for x in text.replace(";", ",").split(",") if x.strip())
    if not values:
        raise Problem(
            "No window length is given.",
            why="The curve is measured at each window length written.",
            fix="Write some lengths in seconds, separated by commas, or leave "
            "the field empty for the usual ones.",
        )
    return values


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """The curve, its slope and the hours it was measured on."""
    recording: Recording = inputs["recording"]
    t, values = recording.arrays()
    time = t - t[0]
    if len(values) < params["minimum_samples"]:
        raise Problem(
            f"{recording.label} has {len(values)} samples; a curve needs "
            f"{params['minimum_samples']}.",
            why="Noise is measured over windows of many lengths, each repeated "
            "many times.",
            fix="Use a longer recording, or lower Fewest samples to measure.",
        )
    scales = scales_of(params["scales"]) if params["scales"] else SCALES
    curve = noise_curve(time, values, scales)
    if len(curve) < 3:
        raise Problem(
            f"{recording.label}: only {len(curve)} window length(s) can be measured.",
            why="A curve needs at least three.",
            fix="Use a longer recording, or shorter windows.",
        )
    hours = len(values) * median_step(time) / 3600
    slope = curve_slope(curve, params["slope_from_s"])
    ctx.log(
        f"{recording.label}: {hours:.2f} h, "
        f"slope {slope:+.3f} from {params['slope_from_s']:g} s"
    )
    ctx.headline(
        (
            "White-like noise: longer averages keep lowering it"
            if slope < -0.35
            else "Noise between white and flicker: longer averages lower it slowly"
            if slope < -0.15
            else "Flicker-like noise: longer averages no longer lower it"
            if slope < 0.15
            else "A drift: longer averages make the noise larger"
        )
        + f" (Allan slope {slope:+.2f} from {plain.duration(params['slope_from_s'])})"
    )
    frame = pd.DataFrame(
        {"tau_s": sorted(curve), "adev": [curve[k] for k in sorted(curve)]}
    )
    first, last = min(curve), max(curve)
    section = report_section(
        ctx,
        NODE,
        params,
        say("Noise against averaging window: {label}", label=recording.label),
        subject=recording.label,
        paragraphs=[
            say(
                "Measured over {hours:.2f} h: {low:.3g} µV at {first:g} s, "
                "{high:.3g} µV at {last:g} s; slope from {start:g} s "
                "W^{slope:+.2f}.",
                hours=hours,
                low=curve[first],
                first=first,
                high=curve[last],
                last=last,
                start=params["slope_from_s"],
                slope=slope,
            )
        ],
        numbers=[
            number(
                say("{label}: Allan slope", label=recording.label),
                say("W^{slope:+.2f}", slope=slope),
            ),
            number(
                say(
                    "{label}: noise at {scale:g} s", label=recording.label, scale=first
                ),
                say("{value:.3g} µV", value=curve[first]),
            ),
        ],
        data={"slope": slope, "hours": hours},
    )
    return {
        "section": section,
        "curve": AllanCurve.of(
            frame,
            label=recording.label,
            role=recording.role,
            organism=recording.meta.get("organism"),
            session=recording.meta.get("session"),
            unit="uV",
            slope=slope,
            slope_from_s=params["slope_from_s"],
            hours=hours,
            discarded_s=recording.meta.get("discarded_s", 0.0),
            method="robust adjacent-window medians, drift removed",
            **(
                {"instrument": recording.meta["instrument"]}
                if recording.meta.get("instrument")
                else {}
            ),
        ),
    }


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """An hour of white noise: the slope comes out near -0.5."""
    rng = np.random.default_rng(1)
    t = np.arange(18000) * 0.2
    return {
        "recording": recording_from_arrays(t, rng.normal(0, 1, len(t)), label="white")
    }, {}
