# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""One number for the state: its position along the main direction of the features.

When the windows' feature vectors do not fall into separate groups but
spread along a continuum (*State classes* says which), the honest
description is a position along it: a single number, continuous, with no
threshold, which a light or a sound can follow directly.

**The index.** Each feature in *Features* (by default the spectral shape:
shares of the bands, their ratios, the spectral slope, all without units)
is turned into its rank from 0 to 1, so that every feature counts alike
and none dominates by its units or tails. The index is the first principal
component of the ranks, scaled to run from 0 to 1 over the data, its sign
chosen so that it grows with the first feature named (or the one with the
largest weight). ``explained`` says how much of the features' variation
that one direction holds; it is compared with the same features shuffled
independently of one another, where no shared direction exists.

**The validation that matters: the same weights in every period.** An
index computed on different periods may measure different things under
one name. The weights are computed again in each of *Periods* stretches of
the recording, in order of time, and compared with the whole's (cosine
similarity). Only if they agree (all above *Least agreement*) is the index
one quantity through time; otherwise the node warns (guardrail
``state.weights_unstable``) and the index should not be read as an
evolution.

**Out.** The index, window by window, as an activity table, so that every
rhythm and environment node reads it as it reads any activity, with
*Smoothing* (windows, exponential) if asked; the weights, period by
period; and the **table for a device**: for each feature its *Quantiles*
thresholds (a device turns a value into its rank by a binary search among
them), its weight, the index's minimum and maximum and the smoothing,
with the bands of the features. With *Export folder* set, the same is
written as a JSON file there, ready for a firmware.

Review of the station's ``state_index.py``: the same index (first
component of the ranks of four spectral features), the same validation of
the weights across periods and the same export by quantile tables. Changed:
any features may be chosen; the explained share is compared with a null;
the sign is fixed by a rule, not left to the decomposition.
"""

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Problem, Table
from mycelia_sdk import wording as plain
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section

from ._features import feature_columns, features_of, ranks

NODE = {
    "id": "mycelia.states.state_index",
    "name": "State index",
    "category": "States",
    "summary": {
        "does": "Sums up the state in one number per window.",
        "when": (
            "When you want one simple measure of state, for analysis or a device."
        ),
        "gives": (
            "The index over time, the weight of each feature, and "
            "thresholds for a device."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "jolliffe2016",
            "role": "method",
            "note": "the first principal component of the features' ranks",
        },
    ],
    "inputs": {
        "features": {
            "type": "Table",
            "label": "State features",
            "description": "State features window by window, from State features.",
        }
    },
    "outputs": {
        "index": {
            "type": "Table",
            "label": "Index (as activity)",
            "description": (
                "One number per window, in the form of activity, for any "
                "node that takes activity."
            ),
        },
        "weights": {
            "type": "Table",
            "label": "Weights, period by period",
            "description": "How much each feature counts, period by period.",
        },
        "device": {
            "type": "Table",
            "label": "Table for a device",
            "description": "Thresholds and weights to compute the index on a device.",
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "features": {
            "type": "str",
            "default": "",
            "label": "Features, separated by commas (empty: the spectral shape)",
            "description": (
                "Which features to use, separated by commas; empty: the "
                "shape of the spectrum."
            ),
        },
        "periods": {
            "type": "int",
            "default": 3,
            "min": 1,
            "max": 20,
            "label": "Periods",
            "description": (
                "Into how many periods the recording is cut to check the "
                "index stays the same."
            ),
        },
        "min_agreement": {
            "type": "float",
            "default": 0.9,
            "min": 0.0,
            "max": 1.0,
            "label": "Least agreement",
            "description": "The index must agree at least this well between periods.",
        },
        "smoothing": {
            "type": "float",
            "default": 0.0,
            "min": 0.0,
            "label": "Smoothing (windows; 0: none)",
            "description": "How many windows are smoothed together; 0: none.",
        },
        "quantiles": {
            "type": "int",
            "default": 32,
            "min": 4,
            "max": 1024,
            "label": "Quantiles for a device",
            "description": "How many levels the index takes on a device.",
        },
        "shuffles": {
            "type": "int",
            "default": 200,
            "min": 0,
            "label": "Shuffles for the null",
            "description": "How many shuffled orders make the chance to beat.",
        },
        "export_folder": {
            "type": "path",
            "default": "",
            "label": "Export folder (empty: do not write the JSON)",
            "description": (
                "Where to write the file for a device; empty: do not write it."
            ),
        },
        "export_name": {
            "type": "str",
            "default": "state_index",
            "label": "Export name",
            "description": "The name of the file written, without extension.",
        },
    },
    "guardrails": ["state.weights_unstable"],
    "example": "example",
}


def first_component(x: np.ndarray) -> tuple[np.ndarray, float]:
    """The first principal direction of centred columns, and its share."""
    centred = x - x.mean(axis=0)
    _, singular, vt = np.linalg.svd(centred, full_matrices=False)
    total = float(np.sum(singular**2))
    return vt[0], float(singular[0] ** 2 / total) if total > 0 else 0.0


def oriented(weights: np.ndarray, anchor: int | None) -> np.ndarray:
    """Weights signed so the anchor feature (or the largest) has a positive weight."""
    k = int(np.argmax(np.abs(weights))) if anchor is None else anchor
    return weights if weights[k] >= 0 else -weights


def smooth(values: np.ndarray, windows: float) -> np.ndarray:
    """Exponential smoothing with a time constant of ``windows`` steps."""
    if windows <= 0 or not len(values):
        return values
    alpha = 1 - np.exp(-1 / windows)
    out = np.empty_like(values)
    level = values[0]
    for i, v in enumerate(values):
        level = level + alpha * (v - level)
        out[i] = level
    return out


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Build the index, validate its weights, and prepare it for a device."""
    table: Table = inputs["features"]
    frame = features_of(table)
    names = feature_columns(frame, params["features"], table.meta)
    named = bool(params["features"].strip())
    complete = (
        frame.dropna(subset=names)
        .sort_values("t", kind="stable")
        .reset_index(drop=True)
    )
    if len(complete) < 10 * len(names):
        raise Problem(
            f"{len(complete)} complete windows for {len(names)} features are too few.",
            why="A principal direction needs about ten windows per feature.",
            fix="Use fewer features, a longer recording, or shorter windows.",
        )
    x = complete[names].to_numpy(float)
    r = ranks(x)
    weights, explained = first_component(r)
    weights = oriented(weights, 0 if named else None)
    rng = np.random.default_rng(ctx.seed)
    null = [
        first_component(np.column_stack([rng.permutation(c) for c in r.T]))[1]
        for _ in range(params["shuffles"])
    ]
    null_p95 = float(np.percentile(null, 95)) if null else np.nan
    # the same weights in every period?
    rows = [
        {
            "period": "all",
            "start": float(complete["t"].min()),
            "explained": explained,
            "agreement": 1.0,
            **dict(zip(names, weights, strict=True)),
        }
    ]
    order = np.argsort(complete["t"].to_numpy())
    agreements = []
    for k, part in enumerate(np.array_split(order, params["periods"])):
        if params["periods"] == 1 or len(part) < 5 * len(names):
            continue
        w, share = first_component(r[part])
        w = w if float(w @ weights) >= 0 else -w
        agreement = float(w @ weights)
        agreements.append(agreement)
        rows.append(
            {
                "period": str(k + 1),
                "start": float(complete["t"].iloc[part].min()),
                "explained": share,
                "agreement": agreement,
                **dict(zip(names, w, strict=True)),
            }
        )
    least = min(agreements) if agreements else 1.0
    ctx.guard(
        "state.weights_unstable",
        least >= params["min_agreement"],
        f"the weights of the index agree only to {least:.2f} between periods: the "
        "index does not measure one quantity through time",
    )
    raw = r @ weights
    low, high = float(raw.min()), float(raw.max())
    scaled = (raw - low) / (high - low) if high > low else np.zeros(len(raw))
    out = complete[["channel", "t", "t_start", "t_end", "segment"]].copy()
    out["activity"] = np.nan
    for _, rows_of in out.groupby("channel", sort=False):
        out.loc[rows_of.index, "activity"] = smooth(
            scaled[rows_of.index.to_numpy()], params["smoothing"]
        )
    # the table for a device: thresholds of each feature's quantiles
    levels = np.linspace(0, 1, params["quantiles"] + 1)[1:-1]
    device_rows = []
    for j, name in enumerate(names):
        for q, value in zip(levels, np.quantile(x[:, j], levels), strict=True):
            device_rows.append(
                {
                    "feature": name,
                    "quantile": float(q),
                    "threshold": float(value),
                    "weight": float(weights[j]),
                }
            )
    device = pd.DataFrame(device_rows)
    export = {
        "format": "mycelia-state-index",
        "version": 1,
        "features": [
            {
                "name": n,
                "weight": float(weights[j]),
                "thresholds": [float(v) for v in np.quantile(x[:, j], levels)],
            }
            for j, n in enumerate(names)
        ],
        "rank": "(number of thresholds below the value + 0.5) / (thresholds + 1)",
        "index_min": low,
        "index_max": high,
        "smoothing_windows": params["smoothing"],
        "window_s": table.meta.get("window_s"),
        "step_s": table.meta.get("step_s"),
        "bands": table.meta.get("bands", []),
    }
    if str(params["export_folder"]).strip():
        folder = Path(str(params["export_folder"]))
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{params['export_name'] or 'state_index'}.json"
        target.write_text(json.dumps(export, indent=2), encoding="utf-8")
        ctx.log(f"written {target}")
    (ctx.workdir / "state_index.json").write_text(
        json.dumps(export, indent=2), encoding="utf-8"
    )
    label = table.label
    paragraphs = [
        say(
            "The index is the first principal component of the ranks of {features}; it "
            "holds {explained:.0%} of their variation (features shuffled apart: "
            "{null:.0%}). Its weights agree to {agreement:.2f} or better between "
            "{periods} periods of the recording.",
            features=", ".join(names),
            explained=explained,
            null=null_p95 if np.isfinite(null_p95) else 0.0,
            agreement=least,
            periods=params["periods"],
        )
    ]
    section = report_section(
        ctx,
        NODE,
        params,
        say("State index: {label}", label=label),
        subject=label,
        paragraphs=paragraphs,
        numbers=[
            number(
                say("State index: share of the features' variation"),
                say("{share:.0%}", share=explained),
                key=True,
            )
        ],
        data={
            "weights": dict(zip(names, map(float, weights), strict=True)),
            "agreement": least,
            "explained": explained,
            "null_p95": null_p95,
        },
    )
    ctx.log(
        f"explained {explained:.1%} (null {null_p95:.1%}); least agreement {least:.2f}"
    )
    ctx.headline(
        f"One index holds {plain.percent(explained)} of what the features say "
        f"(chance alone: up to {plain.percent(null_p95)})"
    )
    return {
        "index": Table.of(
            out,
            {"t": "s", "t_start": "s", "t_end": "s"},
            label=label,
            kind="activity",
            measure="state index",
            step_s=table.meta.get("step_s"),
            unit="",
        ),
        "weights": Table.of(pd.DataFrame(rows), {"start": "s"}, label=label),
        "device": Table.of(device, label=label, export=export),
        "section": section,
    }


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Features of four days whose state moves between minutes and hours."""
    from .state_features import describe, synthetic

    recording = synthetic(0)
    params = {
        "bands": "hours: 1800-14400; minutes: 30-600",
        "window_s": 3600.0,
        "step_s": 1800.0,
        "min_coverage": 0.9,
        "subwindows": 6,
    }
    frame = describe(recording, params, ctx, float(recording.arrays()[0][0]))
    features = Table.of(frame, label="example", window_s=3600.0, step_s=1800.0)
    return {"features": features}, {"shuffles": 50}
