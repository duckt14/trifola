# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Judge a recording block by block: steps, noise, saturation.

A long recording is rarely good or bad as a whole: an hour of a broken
contact or of interference sits among clean hours. Judging whole days
throws the clean hours away with the bad (on the monitoring station, of 273
days 53 passed). This node judges fixed blocks of the wall clock (30
minutes by default) and says for each why it passes or not; *Good
stretches* then joins the good ones. It works on any recording, from any
instrument.

Three criteria, each local to its block:

* **steps** — jumps from one sample to the next larger than ``step_k``
  robust sigmas of the block's own differences: the signature of an
  intermittent electrical contact, rare and large against the noise around
  it. A block with more than ``max_steps_per_hour`` fails.
* **noise** — the block's robust spread compared with a reference spread:
  the median spread of the *good* blocks, found by iteration (classify with
  the median of all blocks, take the median of the accepted, again, until it
  settles). The reference is common to the whole recording on purpose: a day
  ruined throughout would look normal against its own median. Too spread
  out (over ``max_sigma_ratio``) fails, and so does suspiciously flat (under
  ``min_sigma_ratio``: a frozen signal, a detached sensor).
* **saturation** — samples beyond ``saturation_margin`` of the converter's
  full scale: ``full_scale_uv`` when set, otherwise what the instrument
  declares (an ADS1262, as in HAUSTORIUM32 and the station: 2.5 V over its
  gain). When the full scale is not known, saturation is not judged, and
  the node says so rather than guess. This needs the values as recorded:
  connect the node *before* *Remove baseline* (it says so when it is not).

The steps and the spread depend on the sampling: the default thresholds
were set on signals at about one sample a second, where fast noise has been
filtered out (*Resample* first). On much denser samples the differences
carry the fast noise and many more jumps pass for steps: above 1.5 samples
a second the node says so, and the thresholds should be revised.

Blocks with less than ``min_coverage`` of their samples are not judged
(they are listed, as *incomplete*). A failing block says whether it is only
noisy (the signal goes on, more spread: usable with less weight) or has an
artefact (steps or saturation: the signal jumps).

Review of the station's ``segment_harvest.py`` and ``continuity_audit.py``:

* differences are taken inside segments, never across a gap (the station
  took them on the gap-filled series, and every gap became a step);
* a step is measured against the noise of its own block: with the station's
  threshold, set on the whole day, a half hour that was only noisier counted
  thousands of steps and was taken for a broken contact;
* the continuity audit's drift criterion divided volts by a thousand as if
  they were microvolts and could never fire; it is not carried over: a drift
  is the baseline's business, not a reason to reject a block;
* the full scale is a parameter or the instrument's, never a constant.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Problem, Recording, Table
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section
from mycelia_sdk.series import recording_from_arrays

from ._differences import (
    blocks_of,
    expected_samples,
    robust_sigma,
    step_threshold,
    within_segments,
)

NODE = {
    "id": "mycelia.quality.block_quality",
    "name": "Block quality",
    "category": "Quality",
    "summary": {
        "does": (
            "Judges a recording block by block: steps, noise, saturation, completeness."
        ),
        "when": "Before analysis, to keep only the parts that can be trusted.",
        "gives": "A row per block, with its measures and whether it is good.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "hampel1974",
            "role": "method",
            "note": (
                "the median absolute deviation as a robust spread, for the steps and "
                "the noise"
            ),
        },
        {
            "key": "leys2013",
            "role": "background",
            "note": (
                "why a spread from the median resists the outliers a standard "
                "deviation follows"
            ),
        },
        {
            "key": "ti2021ads1262",
            "role": "background",
            "note": "the converter's full scale (2.5 V over the gain), for saturation",
        },
    ],
    "inputs": {"recording": {"type": "Recording", "label": "Recording"}},
    "outputs": {
        "blocks": {
            "type": "Table",
            "label": "Blocks",
            "description": (
                "One row per block: steps, noise, saturation, "
                "completeness, and whether it is good. For Good stretches"
                " and Continuity."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "block_min": {
            "type": "float",
            "default": 30.0,
            "min": 1.0,
            "unit": "min",
            "label": "Block length",
            "description": "How long each block is.",
        },
        "step_k": {
            "type": "float",
            "default": 8.0,
            "min": 1.0,
            "label": "Step: jump over this many robust sigmas",
            "description": (
                "A jump larger than this many robust standard deviations "
                "counts as a step."
            ),
        },
        "max_steps_per_hour": {
            "type": "float",
            "default": 20.0,
            "min": 0.0,
            "unit": "/h",
            "label": "Most steps an hour",
            "description": "A block with more steps an hour than this is bad.",
        },
        "max_sigma_ratio": {
            "type": "float",
            "default": 4.0,
            "min": 1.0,
            "label": "Most spread, against the reference",
            "description": (
                "A block noisier than this many times the reference is bad."
            ),
        },
        "min_sigma_ratio": {
            "type": "float",
            "default": 0.1,
            "min": 0.0,
            "max": 1.0,
            "label": "Least spread, against the reference",
            "description": (
                "A block quieter than this share of the reference is too flat."
            ),
        },
        "full_scale_uv": {
            "type": "float",
            "default": 0.0,
            "min": 0.0,
            "unit": "µV",
            "label": "Converter's full scale (0: from the instrument)",
            "description": (
                "The converter's full scale, in µV; 0: from the instrument."
            ),
        },
        "saturation_margin": {
            "type": "float",
            "default": 0.98,
            "min": 0.5,
            "max": 1.0,
            "label": "Saturated beyond this fraction of full scale",
            "description": (
                "Samples beyond this share of full scale count as saturated."
            ),
        },
        "max_saturated_fraction": {
            "type": "float",
            "default": 0.001,
            "min": 0.0,
            "max": 1.0,
            "label": "Largest share of saturated samples",
            "description": "A block with a larger share of saturated samples is bad.",
        },
        "min_coverage": {
            "type": "float",
            "default": 0.9,
            "min": 0.0,
            "max": 1.0,
            "label": "Least share of a block's samples present",
            "description": (
                "A block with a smaller share of its samples present is incomplete."
            ),
        },
        "iterations": {
            "type": "int",
            "default": 5,
            "min": 0,
            "label": "Rounds to settle the reference spread",
            "description": (
                "Rounds used to settle the reference noise without the bad blocks."
            ),
        },
    },
    "guardrails": ["segments.declared"],
    "example": "example",
}

TUNED_RATE_LIMIT = 1.5
"""Above this many samples a second the default thresholds no longer apply."""

REFERENCE_VOLTS = 2.5
"""An ADS1262's reference: its full scale is this over the gain."""


def full_scale_uv(recording: Recording, given: float = 0.0) -> float | None:
    """The converter's full scale in µV: given, declared, or ``None`` if unknown.

    An instrument may declare ``full_scale_uv``; an ADS1262 (HAUSTORIUM32's
    and the station's converter, which USNEA sessions describe by their
    configurations) has a 2.5 V reference divided by its gain.
    """
    if given > 0:
        return given
    instrument = recording.meta.get("instrument") or {}
    declared = instrument.get("full_scale_uv")
    if declared:
        return float(declared)
    ads1262 = instrument.get("converter") == "ADS1262" or bool(
        instrument.get("configurations")
    )
    if not ads1262:
        return None
    try:
        return REFERENCE_VOLTS / float(instrument.get("gain") or 1.0) * 1e6
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def measure(recording: Recording, params: dict[str, Any]) -> tuple[pd.DataFrame, float]:
    """Each block's measures, and the median of the blocks' step thresholds."""
    t, values = recording.arrays()
    differences, at = within_segments(recording)
    thresholds = []
    seconds = params["block_min"] * 60.0
    blocks = blocks_of(t, seconds)
    full = expected_samples(t, seconds)
    scale = full_scale_uv(recording, params["full_scale_uv"])
    limit = params["saturation_margin"] * scale if scale is not None else np.inf
    step_block = np.floor((at - blocks.starts[0]) / seconds).astype(np.int64)
    rows = []
    for number_, start in enumerate(blocks.starts):
        inside = blocks.which == number_
        count = int(inside.sum())
        if count == 0:
            continue
        chunk = values[inside]
        jumps = differences[step_block == number_]
        threshold = step_threshold(jumps, params["step_k"]) if len(jumps) else np.inf
        if np.isfinite(threshold):
            thresholds.append(threshold)
        steps = int(np.sum(np.abs(jumps) > threshold))
        rows.append(
            {
                "t_start": float(start),
                "t_end": float(start + seconds),
                "samples": count,
                "coverage": min(1.0, count / full) if full else 0.0,
                "steps": steps,
                "steps_per_hour": steps / (seconds / 3600.0),
                "sigma_uv": robust_sigma(chunk),
                "range_uv": float(np.percentile(chunk, 99) - np.percentile(chunk, 1)),
                "saturated_fraction": float(np.mean(np.abs(chunk) > limit)),
                "step_threshold_uv": float(threshold),
            }
        )
    typical = float(np.median(thresholds)) if thresholds else float("nan")
    return pd.DataFrame(rows), typical


def classify(
    frame: pd.DataFrame, reference: float, params: dict[str, Any]
) -> pd.DataFrame:
    """Each block judged against a reference spread."""
    out = frame.copy()
    out["complete"] = out["coverage"] >= params["min_coverage"]
    out["sigma_ratio"] = out["sigma_uv"] / reference
    out["ok_steps"] = out["steps_per_hour"] <= params["max_steps_per_hour"]
    out["ok_sigma"] = (out["sigma_ratio"] <= params["max_sigma_ratio"]) & (
        out["sigma_ratio"] >= params["min_sigma_ratio"]
    )
    out["ok_saturation"] = out["saturated_fraction"] <= params["max_saturated_fraction"]
    out["good"] = (
        out["complete"] & out["ok_steps"] & out["ok_sigma"] & out["ok_saturation"]
    )
    verdicts = []
    for _, row in out.iterrows():
        if not row["complete"]:
            verdicts.append("incomplete")
        elif row["good"]:
            verdicts.append("good")
        elif not row["ok_steps"] or not row["ok_saturation"]:
            verdicts.append("artefact")
        elif row["sigma_ratio"] < params["min_sigma_ratio"]:
            verdicts.append("flat")
        else:
            verdicts.append("only noisy")
    out["verdict"] = verdicts
    return out


def reference_spread(
    frame: pd.DataFrame, params: dict[str, Any]
) -> tuple[float, list[float]]:
    """The typical spread of the good blocks, settled by iteration."""
    complete = frame[frame["coverage"] >= params["min_coverage"]]
    if complete.empty:
        return float("nan"), []
    reference = float(np.median(complete["sigma_uv"]))
    history = [reference]
    for _ in range(params["iterations"]):
        judged = classify(complete, reference, params)
        accepted = judged.loc[judged["good"], "sigma_uv"]
        if len(accepted) < 3:
            break
        updated = float(np.median(accepted))
        if not np.isfinite(updated) or updated <= 0:
            break
        history.append(updated)
        settled = abs(updated - reference) / reference < 0.01
        reference = updated
        if settled:
            break
    return reference, history


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Measure and judge every block."""
    recording: Recording = inputs["recording"]
    if "baseline" in recording.meta:
        ctx.warn(
            "blocks.after-baseline",
            f"{recording.label} has had its baseline removed: saturation is judged "
            "on the converter's full scale and cannot be read there; connect this "
            "node before Remove baseline",
        )
    t = recording.column("t")
    steps = np.diff(t)
    steps = steps[steps > 0]
    rate = 1.0 / float(np.median(steps)) if len(steps) else 0.0
    if rate > TUNED_RATE_LIMIT:
        ctx.warn(
            "blocks.rate",
            f"{recording.label} has {rate:.3g} samples/s: the default thresholds "
            "suit about one sample a second; on denser samples fast noise passes "
            "for steps. Resample first, or revise the thresholds",
        )
    if full_scale_uv(recording, params["full_scale_uv"]) is None:
        ctx.log(
            f"{recording.label}: the converter's full scale is not known (set it on "
            "the node to judge saturation); saturation is not judged"
        )
    measured, threshold = measure(recording, params)
    if measured.empty:
        raise Problem(
            f"{recording.label}: no block holds a sample.",
            why="Quality is judged block by block.",
            fix="Check the recording (Signal strips), or use shorter blocks.",
        )
    reference, history = reference_spread(measured, params)
    if not np.isfinite(reference):
        raise Problem(
            f"{recording.label}: no block has {params['min_coverage']:.0%} "
            "of its samples.",
            why="A block with too few samples cannot be judged, and here none "
            "has enough.",
            fix="Lower Least share of a block's samples present, or use shorter "
            "blocks.",
        )
    if reference <= 0:
        raise Problem(
            f"{recording.label} does not vary at all.",
            why="A constant signal has no spread to judge: the electrode may "
            "be disconnected, or the channel unused.",
            fix="Check the recording (Signal strips) and the electrode.",
        )
    judged = classify(measured, reference, params)
    counts = judged["verdict"].value_counts().to_dict()
    good = int(counts.get("good", 0))
    judged_count = int(judged["complete"].sum())
    block_h = params["block_min"] / 60.0
    ctx.log(
        f"{recording.label}: {good} of {judged_count} complete blocks good; "
        f"reference spread {reference:.4g} µV after {len(history) - 1} round(s); "
        f"typical step threshold {threshold:.4g} µV"
    )
    flaws = {
        "artefact": "with artefacts",
        "only noisy": "too noisy",
        "flat": "too flat",
        "incomplete": "incomplete",
    }
    others = [f"{counts[k]} {words}" for k, words in flaws.items() if counts.get(k, 0)]
    ctx.headline(
        f"{good} of {judged_count} blocks of {params['block_min']:g} min are good"
        + (f"; {', '.join(others)}" if others else "")
    )
    table = Table.of(
        judged,
        {
            "t_start": "s",
            "t_end": "s",
            "steps_per_hour": "1/h",
            "sigma_uv": "µV",
            "range_uv": "µV",
        },
        label=recording.label,
        reference_sigma_uv=reference,
        reference_history_uv=history,
        step_threshold_uv=threshold,
        block_s=params["block_min"] * 60.0,
        clock=recording.meta.get("clock", "unix"),
        t0_unix=recording.meta.get("t0_unix"),
    )
    share = good / judged_count if judged_count else 0.0
    section = report_section(
        ctx,
        NODE,
        params,
        say("Quality by blocks: {label}", label=recording.label),
        subject=recording.label,
        paragraphs=[
            say(
                "{good} of {judged} blocks of {minutes:g} minutes are good "
                "({share:.0%}, {hours:.1f} h); {noisy} only noisy, {artefact} with "
                "an artefact, {flat} flat, {incomplete} incomplete.",
                good=good,
                judged=judged_count,
                minutes=params["block_min"],
                share=share,
                hours=good * block_h,
                noisy=int(counts.get("only noisy", 0)),
                artefact=int(counts.get("artefact", 0)),
                flat=int(counts.get("flat", 0)),
                incomplete=int(counts.get("incomplete", 0)),
            ),
            say(
                "Reference spread {reference:.4g} µV (the median of the good "
                "blocks); a step is a jump over {k:g} robust sigmas of its block's "
                "differences, {threshold:.4g} µV in a typical block.",
                k=params["step_k"],
                reference=reference,
                threshold=threshold,
            ),
        ],
        numbers=[
            number(
                say("{label}: good blocks", label=recording.label),
                say(
                    "{share:.0%} ({good} of {judged})",
                    share=share,
                    good=good,
                    judged=judged_count,
                ),
                key=True,
            )
        ],
        data={"counts": counts, "reference_sigma_uv": reference},
    )
    return {"blocks": table, "section": section}


def synthetic(hours: float = 6.0, seed: int = 0) -> Recording:
    """Hours at one sample a second: a noisy hour, an hour of steps, the rest clean."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(hours * 3600), dtype=np.float64)
    values = rng.normal(0, 20, len(t))
    noisy = (t >= 3600) & (t < 7200)
    values[noisy] *= 8
    stepped = np.flatnonzero((t >= 10800) & (t < 14400))[::30]
    jumps = np.zeros(len(t))
    jumps[stepped] = rng.choice([-2000.0, 2000.0], len(stepped))
    values += np.cumsum(jumps)
    return recording_from_arrays(t, values, label="synthetic")


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Six hours at one sample a second: one only noisy, one with steps."""
    return {"recording": synthetic()}, {}
