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
from mycelia_sdk.events import replace_pulses
from mycelia_sdk.series import recording_from_arrays

NODE = {
    "id": "mycelia.quality.remove_pulses",
    "name": "Remove pulses",
    "category": "Quality",
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {"recording": {"type": "Recording", "label": "Recording"}},
    "outputs": {
        "recording": {"type": "Recording", "label": "Recording without pulses"},
        "summary": {"type": "Table", "label": "Summary"},
    },
    "params": {
        "sigmas": {
            "type": "float",
            "default": 8.0,
            "min": 1.0,
            "label": "Robust sigmas",
        },
        "threshold_uv": {
            "type": "float",
            "default": None,
            "min": 0.0,
            "unit": "uV",
            "label": "Same amplitude for all (empty: sigmas)",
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
    return {
        "recording": copy,
        "summary": Table.of(pd.DataFrame([summary]), {"limit_uv": "uV"}),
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
