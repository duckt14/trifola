# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Spectral density by Welch's method, with its slope.

The amplitude spectrum (µV/√Hz) of the recording, averaged over eleven
half-overlapping Hann segments, and its log-log slope between 1 mHz and
0.5 Hz. When the recording's Allan-type curve is linked too, the node says
which spectral slope that curve predicts (an Allan slope alpha implies a
spectrum falling as f^-(1+2 alpha)/2): the two measures must agree if the
signal is one stationary process.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import AllanCurve, Context, Recording, Spectrum, Table
from mycelia_sdk.methods import spectral_slope, welch_asd
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section
from mycelia_sdk.series import recording_from_arrays

NODE = {
    "id": "mycelia.noise.spectral_density",
    "name": "Spectral density (Welch)",
    "category": "Noise",
    "summary": {
        "does": (
            "Measures how much of the signal lies at each frequency (Welch's method)."
        ),
        "when": "To describe the noise, or to compare a specimen with a control.",
        "gives": (
            "The spectrum, its slope, and whether it agrees with the Allan curve."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "welch1967",
            "role": "method",
            "note": "the spectrum averaged over half-overlapping segments",
        },
        {
            "key": "harris1978",
            "role": "method",
            "note": "the Hann window of each segment",
        },
        {
            "key": "barnes1971",
            "role": "method",
            "note": "the spectral slope an Allan slope implies",
        },
    ],
    "inputs": {
        "recording": {"type": "Recording", "label": "Recording"},
        "curve": {
            "type": "AllanCurve",
            "label": "Allan deviation",
            "optional": True,
            "description": (
                "The Allan curve of the same recording, to check that "
                "both slopes agree."
            ),
        },
    },
    "outputs": {
        "spectrum": {
            "type": "Spectrum",
            "label": "Spectrum",
            "description": "The spectrum, for Spectra and stability.",
        },
        "summary": {
            "type": "Table",
            "label": "Slopes",
            "description": (
                "The slope of the spectrum, and its agreement with the Allan curve."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "segments": {
            "type": "int",
            "default": 11,
            "min": 2,
            "label": "Segments",
            "description": (
                "How many pieces the recording is cut into and averaged. "
                "More: smoother, less detail."
            ),
        },
        "slope_low_hz": {
            "type": "float",
            "default": 0.001,
            "min": 0.0,
            "unit": "Hz",
            "label": "Slope from",
            "description": "The slope is measured from this frequency.",
        },
        "slope_high_hz": {
            "type": "float",
            "default": 0.5,
            "min": 0.0,
            "unit": "Hz",
            "label": "Slope up to",
            "description": "The slope is measured up to this frequency.",
        },
    },
    "requires": ["scipy", "pandas"],
    "example": "example",
}


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """The spectrum, its slope, and the slope its Allan curve predicts."""
    recording: Recording = inputs["recording"]
    t, values = recording.arrays()
    time = t - t[0]
    f, asd = welch_asd(time, values, params["segments"])
    slope = spectral_slope(f, asd, params["slope_low_hz"], params["slope_high_hz"])
    row: dict[str, Any] = {"spectral_slope": slope}
    curve: AllanCurve | None = inputs.get("curve")
    if curve is not None:
        allan = float(curve.meta["slope"])
        expected = -(1.0 + 2.0 * allan) / 2
        row.update(
            {
                "allan_slope": allan,
                "expected_spectral_slope": expected,
                "difference": slope - expected,
            }
        )
    ctx.log(f"{recording.label}: spectral slope {slope:+.3f}")
    ctx.headline(
        (
            "A flat spectrum, as white noise has"
            if slope > -0.2
            else "A spectrum falling as flicker noise does"
            if slope > -0.7
            else "A spectrum falling steeply, as a drift does"
        )
        + f" (slope {slope:+.2f})"
        + (
            ""
            if curve is None
            else "; it agrees with the Allan slope"
            if abs(row["difference"]) <= 0.2
            else "; it does not agree with the Allan slope"
        )
    )
    spectrum = Spectrum.of(
        pd.DataFrame({"frequency_hz": f, "asd": asd}),
        label=recording.label,
        role=recording.role,
        organism=recording.meta.get("organism"),
        session=recording.meta.get("session"),
        unit="uV/sqrt(Hz)",
        method="Welch, Hann, half overlap",
        slope=slope,
        slope_band_hz=[params["slope_low_hz"], params["slope_high_hz"]],
    )
    if curve is not None:
        value = say(
            "f^{slope:+.2f} (expected from time: f^{expected:+.2f}; difference "
            "{difference:.2f})",
            slope=slope,
            expected=row["expected_spectral_slope"],
            difference=abs(row["difference"]),
        )
    else:
        value = say("f^{slope:+.2f}", slope=slope)
    section = report_section(
        ctx,
        NODE,
        params,
        say("Amplitude spectral density: {label}", label=recording.label),
        subject=recording.label,
        paragraphs=[
            say(
                "Welch's method, {segments} segments; slope fitted from "
                "{low:g} to {high:g} Hz.",
                segments=params["segments"],
                low=params["slope_low_hz"],
                high=params["slope_high_hz"],
            )
        ],
        numbers=[
            number(say("spectral slope of {label}", label=recording.label), value, True)
        ],
        data=row,
    )
    return {
        "spectrum": spectrum,
        "summary": Table.of(pd.DataFrame([row]), label=recording.label),
        "section": section,
    }


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """An hour of white noise: a flat spectrum, slope near zero."""
    rng = np.random.default_rng(2)
    t = np.arange(18000) * 0.2
    return {
        "recording": recording_from_arrays(t, rng.normal(0, 1, len(t)), label="white")
    }, {}
