# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Remove pulses: a copy of the recording with its short pulses replaced.

Rare, large, brief pulses spoil every statistic computed on the rest (a
spectrum, a noise curve, a spectrogram): in October the shorted input looked
*more* structured than the specimen because of them. This node writes a
copy in which each pulse is replaced by the local baseline (an 11 s rolling
median), the value the signal would have had without it.

Samples are replaced, never deleted: deleting them would delete time too,
and every analysis that relies on a regular step would suffer. Only what is
needed is replaced: the samples beyond the threshold, widened by two on each
side for the pulse's flanks (widening by three seconds touched 0.47% of the
samples to replace some thirty truly anomalous).

The pulses are found with a global threshold (eight robust sigmas of the
whole recording, as October cleaned). Give an amplitude in microvolts to
remove the same amplitude from every recording instead: removing eight
sigmas of each removes different things from each.
"""

from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa

from mycelia_sdk import Context, Recording, Table
from mycelia_sdk import wording as plain
from mycelia_sdk.events import replace_pulses
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section
from mycelia_sdk.series import recording_from_arrays

NODE = {
    "id": "mycelia.quality.remove_pulses",
    "name": "Remove pulses",
    "category": "Quality",
    "summary": {
        "does": (
            "Makes a copy of the recording with its short pulses "
            "replaced by the baseline."
        ),
        "when": "When pulses would disturb a measure of the slower activity.",
        "gives": "The recording without pulses, and how much was replaced.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "pearson2016",
            "role": "adapted",
            "note": (
                "the Hampel filter: a sample far from the running median is replaced "
                "by it; here the threshold is the recording's, not the window's"
            ),
        },
        {
            "key": "hampel1974",
            "role": "method",
            "note": "the robust spread that sets the threshold",
        },
    ],
    "inputs": {"recording": {"type": "Recording", "label": "Recording"}},
    "outputs": {
        "recording": {
            "type": "Recording",
            "label": "Recording without pulses",
            "description": (
                "The recording with its short pulses replaced by the local baseline."
            ),
        },
        "summary": {
            "type": "Table",
            "label": "Summary",
            "description": "How many samples were replaced, and the limit used.",
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "sigmas": {
            "type": "float",
            "default": 8.0,
            "min": 1.0,
            "label": "Robust sigmas",
            "description": (
                "How many robust standard deviations above the noise a pulse must rise."
            ),
        },
        "threshold_uv": {
            "type": "float",
            "default": None,
            "min": 0.0,
            "unit": "uV",
            "label": "Same amplitude for all (empty: sigmas)",
            "description": (
                "The same amplitude limit for all, in µV; empty: from the sigmas."
            ),
        },
    },
    "requires": ["pandas"],
    "example": "example",
}


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """The cleaned copy and how much was replaced."""
    recording: Recording = inputs["recording"]
    t, values = recording.arrays()
    fixed = params.get("threshold_uv")
    cleaned, replaced, limit = replace_pulses(
        t - t[0], values, float(params["sigmas"]), float(fixed) if fixed else None
    )
    data = recording.data.set_column(
        1, "value_uv", pa.array(cleaned, type=pa.float64())
    )
    copy = Recording(
        data,
        {
            **recording.meta,
            "pulses_removed": {
                "samples": int(replaced.sum()),
                "limit_uv": None if not np.isfinite(limit) else limit,
            },
        },
    )
    summary: dict[str, Any] = {
        "replaced_samples": int(replaced.sum()),
        "replaced_share": float(replaced.mean()) if len(replaced) else 0.0,
        "limit_uv": limit if np.isfinite(limit) else None,
    }
    ctx.log(
        f"{recording.label}: {summary['replaced_samples']} samples replaced "
        f"({100 * summary['replaced_share']:.3f}%)"
        if summary["replaced_samples"]
        else f"{recording.label}: no pulse found, nothing replaced"
    )
    ctx.headline(
        f"{plain.counted(summary['replaced_samples'], 'sample')} inside pulses "
        f"({plain.percent(summary['replaced_share'])}) replaced by the local baseline"
        if summary["replaced_samples"]
        else "No pulse found: the recording passes unchanged"
    )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Pulses removed: {label}", label=recording.label),
        subject=recording.label,
        paragraphs=[
            say(
                "{samples} samples ({share:.3%}) replaced by the local baseline, "
                "beyond {limit:.2f} µV; none deleted.",
                samples=summary["replaced_samples"],
                share=summary["replaced_share"],
                limit=limit,
            )
            if summary["replaced_samples"]
            else say("No pulse found: nothing replaced.")
        ],
        numbers=[
            number(
                say("{label}: samples replaced", label=recording.label),
                say("{samples}", samples=summary["replaced_samples"]),
            )
        ],
    )
    return {
        "recording": copy,
        "summary": Table.of(
            pd.DataFrame([summary]), {"limit_uv": "uV"}, label=recording.label
        ),
        "section": section,
    }


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """An hour of noise with five pulses of 20 µV."""
    fs = 5.0
    n = int(3600 * fs)
    rng = np.random.default_rng(2)
    values = rng.normal(0, 0.05, n)
    values[np.linspace(1000, n - 1000, 5).astype(int)] += 20.0
    time = np.arange(n) / fs
    return {"recording": recording_from_arrays(time, values, label="synthetic")}, {}
