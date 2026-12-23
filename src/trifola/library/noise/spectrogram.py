# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Spectrogram in logarithmic bands, smoothed in time.

Power density in sliding windows (600 s, every 120 s by default), with the
frequency rows averaged in twelve logarithmic bands per decade. A
one-window spectrogram cell is an estimate with two degrees of freedom: its
scatter equals its value, and maps of signal and control once looked alike
for that reason alone. The band amplitudes (slow, middle, fast thirds of the
available range) are given window by window.

The map is a long table (time, frequency, density): the Results section
draws it; a figure node turns it into an image file.
"""

from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, Recording, Table
from trifola_sdk import wording as plain
from trifola_sdk.methods import band_amplitudes, spectrogram
from trifola_sdk.report import say
from trifola_sdk.report import section as report_section
from trifola_sdk.series import recording_from_arrays

NODE = {
    "id": "trifola.noise.spectrogram",
    "name": "Spectrogram",
    "category": "Time-frequency",
    "summary": {
        "does": "Shows how the spectrum changes over time, in bands.",
        "when": "To see whether activity comes in bouts at some time scale.",
        "gives": (
            "A map of time and frequency, the bands over time, and "
            "how much each swings."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "harris1978",
            "role": "method",
            "note": "the Hann window of each time window",
        },
        {
            "key": "welch1967",
            "role": "background",
            "note": (
                "a single periodogram scatters as much as its value; averaging is "
                "what makes it an estimate"
            ),
        },
    ],
    "inputs": {"recording": {"type": "Recording", "label": "Recording"}},
    "outputs": {
        "map": {
            "type": "Table",
            "label": "Map",
            "description": (
                "The spectrogram: the density at every time and "
                "frequency, for drawing or contrast."
            ),
        },
        "bands": {
            "type": "Table",
            "label": "Band amplitudes",
            "description": "The amplitude of each band over time.",
        },
        "summary": {
            "type": "Table",
            "label": "Bands at a glance",
            "description": (
                "One row per band: its smallest and largest amplitude, and their ratio."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "window_s": {
            "type": "float",
            "default": 600.0,
            "min": 10.0,
            "unit": "s",
            "label": "Window",
            "description": (
                "How long each window is. Longer: finer in frequency, coarser in time."
            ),
        },
        "step_s": {
            "type": "float",
            "default": 120.0,
            "min": 1.0,
            "unit": "s",
            "label": "Step",
            "description": "How far one window starts after the previous.",
        },
        "per_decade": {
            "type": "int",
            "default": 12,
            "min": 0,
            "label": "Bands per decade (0: none)",
            "description": (
                "How many bands per tenfold of frequency; 0: no bands, every frequency."
            ),
        },
    },
    "requires": ["scipy", "pandas"],
    "guardrails": ["spectrogram.log_bands"],
    "example": "example",
}


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """The map, the band amplitudes and their range."""
    recording: Recording = inputs["recording"]
    ctx.guard(
        "spectrogram.log_bands",
        params["per_decade"] > 0,
        "the rows are not grouped: single cells scatter as much as their value",
    )
    t, values = recording.arrays()
    f, times, density, counts = spectrogram(
        t - t[0], values, params["window_s"], params["step_s"], params["per_decade"]
    )
    rows = len(f)
    cells = pd.DataFrame(
        {
            "t_s": np.tile(times, rows),
            "frequency_hz": np.repeat(f, len(times)),
            "density": density.reshape(-1),
            "rows_averaged": np.repeat(counts, len(times)),
        }
    )
    bands = band_amplitudes(f, density)
    band_rows = [
        {"band": name, "t_s": float(ti), "amplitude_uv": float(v)}
        for name, series in bands.items()
        for ti, v in zip(times, series, strict=True)
    ]
    summary = [
        {
            "band": name,
            "minimum_uv": float(s.min()),
            "maximum_uv": float(s.max()),
            "ratio": float(s.max() / s.min()),
        }
        for name, s in bands.items()
    ]
    ctx.log(f"{recording.label}: {rows} bands x {len(times)} windows")
    widest = max(summary, key=lambda s: float(str(s["ratio"]))) if summary else None
    ctx.headline(
        f"Spectrogram of {plain.counted(len(times), 'window')} in "
        f"{plain.counted(rows, 'band')}"
        + (
            f"; the {widest['band']} band swings {widest['ratio']:.0f} times over"
            if widest is not None
            else ""
        )
    )
    meta_units = {"t_s": "s", "frequency_hz": "Hz", "density": "uV^2/Hz"}
    about = {
        "label": recording.label,
        "role": recording.role,
        "organism": recording.meta.get("organism"),
        "session": recording.meta.get("session"),
        "window_s": params["window_s"],
    }
    map_table = Table.of(cells, meta_units, **about)
    section = report_section(
        ctx,
        NODE,
        params,
        say("Spectrogram: {label}", label=recording.label),
        subject=recording.label,
        paragraphs=[
            say(
                "{windows} windows of {window:g} s every {step:g} s, {rows} "
                "logarithmic bands from {low:.2g} to {high:.2g} Hz.",
                windows=len(times),
                window=params["window_s"],
                step=params["step_s"],
                rows=rows,
                low=float(f[0]),
                high=float(f[-1]),
            ),
            *[
                say(
                    "Band {band}: from {low:.3g} to {high:.3g} µV, a factor "
                    "{ratio:.1f}.",
                    band=row["band"],
                    low=row["minimum_uv"],
                    high=row["maximum_uv"],
                    ratio=row["ratio"],
                )
                for row in summary
            ],
        ],
    )
    return {
        "section": section,
        "map": map_table,
        "bands": Table.of(
            pd.DataFrame(band_rows), {"t_s": "s", "amplitude_uv": "uV"}, **about
        ),
        "summary": Table.of(
            pd.DataFrame(summary), {"minimum_uv": "uV", "maximum_uv": "uV"}, **about
        ),
    }


def matrix(table: Table) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Back from the long table: frequencies, times, density (bands x times)."""
    frame = table.data.to_pandas()
    f, f_index = np.unique(frame["frequency_hz"].to_numpy(), return_inverse=True)
    times, t_index = np.unique(frame["t_s"].to_numpy(), return_inverse=True)
    density = np.full((len(f), len(times)), np.nan)
    density[f_index, t_index] = frame["density"].to_numpy()
    return f, times, density


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two hours of white noise."""
    rng = np.random.default_rng(4)
    t = np.arange(36000) * 0.2
    return {
        "recording": recording_from_arrays(t, rng.normal(0, 1, len(t)), label="white")
    }, {}
