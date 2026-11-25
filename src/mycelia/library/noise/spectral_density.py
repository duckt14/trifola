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
from mycelia_sdk.series import recording_from_arrays

NODE = {
    "id": "mycelia.noise.spectral_density",
    "name": "Spectral density (Welch)",
    "category": "Noise",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "recording": {"type": "Recording", "label": "Recording"},
        "curve": {"type": "AllanCurve", "label": "Allan deviation", "optional": True},
    },
    "outputs": {
        "spectrum": {"type": "Spectrum", "label": "Spectrum"},
        "summary": {"type": "Table", "label": "Slopes"},
    },
    "params": {
        "segments": {"type": "int", "default": 11, "min": 2, "label": "Segments"},
        "slope_low_hz": {
            "type": "float",
            "default": 0.001,
            "min": 0.0,
            "unit": "Hz",
            "label": "Slope from",
        },
        "slope_high_hz": {
            "type": "float",
            "default": 0.5,
            "min": 0.0,
            "unit": "Hz",
            "label": "Slope up to",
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
    return {"spectrum": spectrum, "summary": Table.of(pd.DataFrame([row]))}


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """An hour of white noise: a flat spectrum, slope near zero."""
    rng = np.random.default_rng(2)
    t = np.arange(18000) * 0.2
    return {
        "recording": recording_from_arrays(t, rng.normal(0, 1, len(t)), label="white")
    }, {}
