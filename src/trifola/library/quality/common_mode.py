# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Remove what several channels have in common at the same instant.

Electrodes on one organism, recorded together, share part of what they
show: interference picked up by all the leads, the reference electrode's
own drift, crosstalk inside a multiplexed converter. That shared part
moves all channels at once, and it can hide (or imitate) what is local to
each electrode. This node removes the first principal component of the
channels, the direction along which they move together most, and hands on
what remains of each.

It also says what the component was, from the signs of its loadings:

* **concordant** — all channels move the same way: a common mode
  (interference, reference drift);
* **alternating** — neighbouring channels move in opposite ways: crosstalk
  of a multiplexer, which charges one channel at another's expense.

and how much of each channel's variance it took. With few channels a
local event weighs on the component too, by about one channel's share
(with four channels, about a quarter of it goes with the common part):
the more channels, the cleaner the separation. What *propagates* across
the organism with a delay is not removed: the component is instantaneous,
and a signal arriving minutes later at another electrode is not in it
(*Propagation* measures that).

Optionally the channels are first filtered to a band (``f_low_hz``,
``f_high_hz``, both 0 for the signal as given): the common part differs
from band to band, and removing it in the band to be analysed is more
precise. The channels must share their sample times exactly. Removing the
slow drift first (*Remove baseline*) keeps it from dominating the
component.

Review of the station's ``spike_detection_v4.py``: there the component was
removed band by band inside the detector; here it is a step of its own,
usable before any analysis, and its loadings and the variance it removed
are reported, not only applied.
"""

from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, Problem, Recording, RecordingSet, Table
from trifola_sdk import wording as plain
from trifola_sdk.filters import bandpass, even_rate, segments_of
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section
from trifola_sdk.series import recording_from_arrays

NODE = {
    "id": "trifola.quality.common_mode",
    "name": "Remove common mode",
    "category": "Quality",
    "summary": {
        "does": "Removes what several channels have in common at the same instant.",
        "when": "When interference or crosstalk reaches every electrode at once.",
        "gives": "The channels without it, and how much each carried.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "references": [
        {
            "key": "jolliffe2016",
            "role": "method",
            "note": (
                "the first principal component as the direction the channels share most"
            ),
        },
        {
            "key": "ludwig2009",
            "role": "background",
            "note": (
                "removing what every channel of an array has in common to recover "
                "what is local"
            ),
        },
        {
            "key": "butterworth1930",
            "role": "method",
            "note": "the optional band filter",
        },
        {
            "key": "kormylo1974",
            "role": "method",
            "note": (
                "the band filter applied forwards and backwards, without shifting the"
                " phase"
            ),
        },
    ],
    "inputs": {"recordings": {"type": "RecordingSet", "label": "Channels"}},
    "outputs": {
        "recordings": {
            "type": "RecordingSet",
            "label": "Without the common part",
            "description": "The channels with their common part taken away.",
        },
        "component": {
            "type": "Table",
            "label": "The component",
            "description": (
                "One row per channel: how much of the common part it "
                "carried, how much was removed."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "f_low_hz": {
            "type": "float",
            "default": 0.0,
            "min": 0.0,
            "unit": "Hz",
            "label": "Filter first: lowest frequency (0: none)",
            "description": (
                "Filter the channels first from this frequency; 0: no filter."
            ),
        },
        "f_high_hz": {
            "type": "float",
            "default": 0.0,
            "min": 0.0,
            "unit": "Hz",
            "label": "Filter first: highest frequency (0: none)",
            "description": (
                "Filter the channels first up to this frequency; 0: no filter."
            ),
        },
    },
    "guardrails": ["segments.declared"],
    "example": "example",
}


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Remove the first principal component of the channels."""
    channels: list[Recording] = list(inputs["recordings"].recordings)
    if len(channels) < 2:
        raise Problem(
            "Fewer than two channels are linked.",
            why="What channels share can only be found among two or more.",
            fix="Link a set of channels (Gather recordings, Select recordings).",
        )
    first = channels[0]
    t = first.column("t")
    for other in channels[1:]:
        if not np.array_equal(other.column("t"), t):
            raise Problem(
                f"{other.label} and {first.label} do not share their sample times.",
                why="Only channels recorded together have a common mode.",
                fix="Link channels of one session, sampled together.",
            )
    matrix = np.vstack([c.column("value_uv") for c in channels]).T
    band = None
    if params["f_low_hz"] > 0 and params["f_high_hz"] > params["f_low_hz"]:
        rate = even_rate(t)
        pieces = segments_of(first)
        matrix = np.column_stack(
            [
                bandpass(
                    matrix[:, k], rate, params["f_low_hz"], params["f_high_hz"], pieces
                )
                for k in range(matrix.shape[1])
            ]
        )
        band = [params["f_low_hz"], params["f_high_hz"]]
    usable = np.all(np.isfinite(matrix), axis=1)
    if usable.sum() < 10:
        raise Problem(
            "Too few samples are common to every channel.",
            why="What they share is measured on the times all of them have.",
            fix="Link channels recorded together, over a longer stretch.",
        )
    centred = matrix - matrix[usable].mean(axis=0)
    _, singular, vectors = np.linalg.svd(centred[usable], full_matrices=False)
    loadings = vectors[0]
    if loadings.sum() < 0:
        loadings = -loadings  # a sign people can read: mostly positive
    residual = centred - np.outer(centred @ loadings, loadings)
    explained = float(singular[0] ** 2 / np.sum(singular**2))
    before = np.var(centred[usable], axis=0)
    after = np.var(residual[usable], axis=0)
    removed = 1 - np.divide(after, before, out=np.ones_like(after), where=before > 0)
    signs = np.sign(loadings)
    alternating = bool(len(signs) > 1 and np.all(signs[:-1] * signs[1:] < 0))
    concordant = bool(np.all(signs == signs[0]))
    kind = (
        "alternating: crosstalk"
        if alternating
        else "concordant: a common mode"
        if concordant
        else "mixed"
    )
    out = []
    for k, channel in enumerate(channels):
        keep = usable
        if not keep.all():
            kept = channel.subset(keep, "band")
            segments, quality = list(kept.segments), kept.column("quality")
        else:
            segments, quality = list(channel.segments), channel.column("quality")
        out.append(
            recording_from_arrays(
                t[keep],
                residual[keep, k],
                segments,
                quality,
                **{
                    **{m: v for m, v in channel.meta.items() if m != "segments"},
                    "common_mode_removed": {
                        "explained": explained,
                        "loading": float(loadings[k]),
                        "band": band,
                    },
                    **({"band": band} if band else {}),
                },
            )
        )
    table = pd.DataFrame(
        {
            "channel": [c.label for c in channels],
            "loading": loadings,
            "variance_removed": removed,
        }
    )
    ctx.log(
        f"common component: {explained:.1%} of the variance, {kind}; it took "
        f"{removed.min():.0%} to {removed.max():.0%} of each channel's variance"
    )
    sense = (
        "crosstalk, opposite on neighbouring channels"
        if alternating
        else "a common mode, alike on every channel"
        if concordant
        else "mixed in sign"
    )
    ctx.headline(
        f"Removed what all {len(channels)} channels share ({sense}): "
        f"{plain.percent(explained)} of their variation"
    )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Common mode removed from {count} channels", count=len(channels)),
        paragraphs=[
            say(
                "The component the channels share explains {explained:.1%} of their "
                "variance; its loadings are {kind}. Removing it took from {low:.0%} to "
                "{high:.0%} of each channel's variance.",
                explained=explained,
                kind=say("alternating (crosstalk)")
                if alternating
                else say("concordant (a common mode)")
                if concordant
                else say("mixed"),
                low=float(removed.min()),
                high=float(removed.max()),
            )
        ],
        numbers=[
            number(
                say("Common component: share of the variance"),
                say("{explained:.1%}", explained=explained),
            )
        ],
        data={"explained": explained, "kind": kind, "loadings": loadings.tolist()},
    )
    return {
        "recordings": RecordingSet(tuple(out)),
        "component": Table.of(
            table, label="common component", explained=explained, kind=kind
        ),
        "section": section,
    }


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Four channels: a shared interference, and a local event on one of them."""
    rng = np.random.default_rng(2)
    t = np.arange(7200.0)
    shared = 40 * np.sin(2 * np.pi * t / 300)
    channels = []
    for k in range(4):
        local = 25 * np.exp(-0.5 * ((t - 3600) / 60) ** 2) if k == 2 else 0
        channels.append(
            recording_from_arrays(
                t, shared + local + rng.normal(0, 3, len(t)), label=f"channel_{k}"
            )
        )
    return {"recordings": RecordingSet(tuple(channels))}, {}
