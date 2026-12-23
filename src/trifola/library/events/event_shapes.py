# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The shape of every event: amplitude, area, energy, rise, decay, width.

For each event of an *Events* table (from *Band events*, *Short pulses*,
*Slow events* or any other), the node takes the stretch of the signal from
the event's start to its end and measures it against the straight line
joining its two ends, so that the shape does not depend on the level the
signal happened to be at:

* ``peak_uv`` (signed) and its time from the start (``rise_s``) and to the
  end (``decay_s``), with the slopes of the rise and of the decay;
* ``area_abs_uv_s`` and ``area_net_uv_s`` (integrals over time, µV·s),
  ``energy_uv2_s`` (integral of the square, µV²·s);
* ``symmetry`` (where the peak falls, 0 at the start, 1 at the end),
  ``half_width_s`` (time spent beyond half the peak) and the shift of the
  level from start to end (``baseline_shift_uv``);
* ``isi_prev_s`` and ``isi_next_s``, the intervals to the neighbouring
  events of the same channel, with ``isi_crosses_gap`` when a gap lies
  between them and ``isi_crosses_unmeasured`` when an event in between
  could not be measured: such intervals are not intervals of the activity.

Link the signal the events were found in, on one of the two inputs: the
band-filtered recordings of *Band events* (output *Band-filtered*, on
*Signals*) to measure the shape in the band, or the signal before the band
filter (on *Signal* for one channel, *Signals* for several) to measure it
broadband. Channels are matched to the events by name (column
``channel``); a channel linked on both inputs is refused, since the node
could not know which to measure. A measure the events already carry (the
symmetry given by *Band events*) is measured again on the signal linked,
and replaced.

Review of the station's ``extract_spike_features.py``: the shape is measured
on the very signal and the very time axis the events were found on
(the old extractor applied indices from a resampled grid to the raw rows,
and the shapes at the end of a file belonged to other spikes); every file
of a day is read (the old one read only the first); the energy is an
integral over time, comparable between events of different lengths; the
decay time has no off-by-one; the first interval of a channel is missing,
not -1; intervals across gaps and across unmeasured events are flagged; and
here the shape is taken against the line between the event's ends, not
against zero, so any signal can be measured, not only one whose baseline
was removed.
"""

from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, Events, Problem, Recording, Table
from trifola_sdk import wording as plain
from trifola_sdk.report import number, say
from trifola_sdk.report import section as report_section
from trifola_sdk.series import recording_from_arrays

NODE = {
    "id": "trifola.events.event_shapes",
    "name": "Event shapes",
    "category": "Events",
    "summary": {
        "does": "Measures the shape of every event: peak, rise, decay, area, width.",
        "when": "After finding events, to describe them or tell kinds apart.",
        "gives": "The events with their measures, and the typical shape per channel.",
    },
    "version": "1.0.1",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "events": {
            "type": "Events",
            "label": "Events",
            "description": "The events to measure, from any node that finds events.",
        },
        "recording": {
            "type": "Recording",
            "label": "Signal",
            "optional": True,
            "description": (
                "The channel the events come from, to measure them on; "
                "link this or Signals."
            ),
        },
        "recordings": {
            "type": "RecordingSet",
            "label": "Signals",
            "optional": True,
            "description": "The channels the events come from; link this or Signal.",
        },
    },
    "outputs": {
        "events": {
            "type": "Events",
            "label": "Events with their shapes",
            "description": (
                "The same events with their shapes: peak, rise and decay,"
                " area, energy, symmetry, width."
            ),
        },
        "summary": {
            "type": "Table",
            "label": "Channel by channel",
            "description": (
                "One row per channel: the typical peak, width, symmetry and energy."
            ),
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {
        "min_samples": {
            "type": "int",
            "default": 3,
            "min": 2,
            "label": "Fewest samples to measure an event",
            "description": "An event with fewer samples than this is not measured.",
        },
    },
    "guardrails": ["segments.declared"],
    "example": "example",
}

SHAPE_COLUMNS = (
    "peak_uv",
    "rise_s",
    "decay_s",
    "rise_slope_uv_s",
    "decay_slope_uv_s",
    "area_abs_uv_s",
    "area_net_uv_s",
    "energy_uv2_s",
    "symmetry",
    "half_width_s",
    "baseline_shift_uv",
)


def shape(t: np.ndarray, w: np.ndarray) -> dict[str, float]:
    """The shape of one stretch, against the line joining its ends."""
    line = w[0] + (w[-1] - w[0]) * (t - t[0]) / (t[-1] - t[0])
    rel = w - line
    peak = int(np.argmax(np.abs(rel)))
    rise, decay = float(t[peak] - t[0]), float(t[-1] - t[peak])
    step = float(np.median(np.diff(t)))
    half = np.abs(rel) >= abs(rel[peak]) / 2
    return {
        "peak_uv": float(rel[peak]),
        "rise_s": rise,
        "decay_s": decay,
        "rise_slope_uv_s": float(rel[peak] / (rise if rise > 0 else step)),
        "decay_slope_uv_s": float(-rel[peak] / (decay if decay > 0 else step)),
        "area_abs_uv_s": float(np.trapezoid(np.abs(rel), t)),
        "area_net_uv_s": float(np.trapezoid(rel, t)),
        "energy_uv2_s": float(np.trapezoid(rel**2, t)),
        "symmetry": rise / (rise + decay) if rise + decay > 0 else np.nan,
        "half_width_s": float(half.sum() * step),
        "baseline_shift_uv": float(w[-1] - w[0]),
    }


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Measure every event on the signal of its channel."""
    events: Events = inputs["events"]
    signals: dict[str, Recording] = {}
    if inputs.get("recordings") is not None:
        signals.update({r.label: r for r in inputs["recordings"].recordings})
    single = inputs.get("recording")
    if single is not None:
        if single.label in signals:
            raise Problem(
                f"{single.label} is linked twice, to Signal and to Signals.",
                why="The node would not know on which of the two to measure the "
                "shapes.",
                fix="Link it once: the band-filtered channels to Signals, or the "
                "signal before the filter to Signal.",
            )
        signals[single.label] = single
    if not signals:
        raise Problem(
            "The events are linked, but not the signal they were found in.",
            why="The shapes are measured on the signal, around each event.",
            fix="Link that signal too.",
        )
    frame = events.data.to_pandas()
    # a measure the events already carry (Band events' symmetry) is measured
    # again here, on the signal linked: the new value takes its place
    replaced = [c for c in SHAPE_COLUMNS if c in frame]
    if replaced:
        frame = frame.drop(columns=replaced)
        ctx.log(f"measured again on the signal linked: {', '.join(replaced)}")
    if "channel" not in frame:
        if len(signals) != 1:
            raise Problem(
                "The events do not say which channel they belong to.",
                why="With several signals the node must tell whose events are whose.",
                fix="Link a single signal together with its events.",
            )
        frame["channel"] = next(iter(signals))
    missing = sorted(set(frame["channel"]) - set(signals))
    if missing:
        raise Problem(
            f"No signal is linked for {', '.join(missing)}.",
            why="Each channel's events are measured on that channel's signal.",
            fix="Link the signals of those channels too (or their set, to Signals).",
        )
    rows = []
    for _, event in frame.iterrows():
        recording = signals[event["channel"]]
        t, values = recording.arrays()
        a = int(np.searchsorted(t, event["t_start"], side="left"))
        b = int(np.searchsorted(t, event["t_end"], side="right"))
        index = recording.column("segment")
        record: dict[str, Any] = {c: np.nan for c in SHAPE_COLUMNS}
        status = "ok"
        if b - a < params["min_samples"]:
            status = "too few samples"
        elif index[a] != index[b - 1]:
            status = "crosses a gap"
        elif not np.all(np.isfinite(values[a:b])):
            status = "missing values"
        else:
            record.update(shape(t[a:b], values[a:b]))
        record["shape_status"] = status
        record["segment"] = int(index[min(a, len(index) - 1)])
        rows.append(record)
    measures = pd.DataFrame(rows, columns=[*SHAPE_COLUMNS, "shape_status", "segment"])
    shapes = pd.concat([frame.reset_index(drop=True), measures], axis=1)
    shapes = shapes.sort_values(["channel", "t_start"], kind="stable")
    group = shapes.groupby("channel", sort=False)
    shapes["isi_prev_s"] = shapes["t_start"] - group["t_start"].shift(1)
    shapes["isi_next_s"] = group["t_start"].shift(-1) - shapes["t_start"]
    shapes["isi_crosses_gap"] = group["segment"].shift(1).notna() & (
        group["segment"].shift(1) != shapes["segment"]
    )
    previous_ok = group["shape_status"].shift(1)
    shapes["isi_crosses_unmeasured"] = previous_ok.notna() & (previous_ok != "ok")
    shapes = shapes.sort_values("t_start", kind="stable").reset_index(drop=True)
    measured = shapes[shapes["shape_status"] == "ok"]
    summary = (
        measured.groupby("channel")
        .agg(
            events=("peak_uv", "size"),
            median_peak_uv=("peak_uv", lambda v: float(np.median(np.abs(v)))),
            median_half_width_s=("half_width_s", "median"),
            median_symmetry=("symmetry", "median"),
            median_energy_uv2_s=("energy_uv2_s", "median"),
        )
        .reset_index()
        if len(measured)
        else pd.DataFrame(columns=["channel", "events"])
    )
    clean = (
        shapes["isi_prev_s"].notna()
        & ~shapes["isi_crosses_gap"]
        & ~shapes["isi_crosses_unmeasured"]
    )
    median_isi = (
        float(shapes.loc[clean, "isi_prev_s"].median()) if clean.any() else np.nan
    )
    unmeasured = int((shapes["shape_status"] != "ok").sum())
    ctx.log(
        f"{len(measured)} of {len(shapes)} events measured; median interval "
        f"{median_isi:.4g} s on intervals that cross no gap"
    )
    ctx.headline(
        f"Shape measured for {len(measured)} of {plain.counted(len(shapes), 'event')}"
        + (
            f"; one every {plain.duration(median_isi)} (median)"
            if np.isfinite(median_isi)
            else ""
        )
    )
    out_events = Events.of(
        shapes.drop(columns=["segment"]),
        **{**events.meta, "shapes": True},
    )
    section = report_section(
        ctx,
        NODE,
        params,
        say("Shapes of the events: {label}", label=events.label),
        subject=events.label,
        paragraphs=[
            say(
                "{measured} of {total} events measured against the line joining "
                "their ends; median peak {peak:.4g} µV, median width at half peak "
                "{width:.4g} s, median symmetry {symmetry:.2f}. The median interval "
                "between events is {isi:.4g} s, on intervals that cross no gap.",
                measured=len(measured),
                total=len(shapes),
                peak=float(np.median(np.abs(measured["peak_uv"])))
                if len(measured)
                else np.nan,
                width=float(measured["half_width_s"].median())
                if len(measured)
                else np.nan,
                symmetry=float(measured["symmetry"].median())
                if len(measured)
                else np.nan,
                isi=median_isi,
            )
        ],
        numbers=[
            number(
                say("{label}: events measured", label=events.label),
                say("{measured} of {total}", measured=len(measured), total=len(shapes)),
            )
        ],
        data={"unmeasured": unmeasured, "median_isi_s": median_isi},
    )
    return {
        "events": out_events,
        "summary": Table.of(summary, {"median_peak_uv": "µV"}, label=events.label),
        "section": section,
    }


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Ten triangular events of 30 µV, quick rise and slow decay, on a sloping level."""
    t = np.arange(36000.0)
    values = 0.001 * t
    starts = np.arange(1000, 35000, 3400.0)
    for start in starts:
        rise = (t >= start) & (t < start + 20)
        decay = (t >= start + 20) & (t < start + 100)
        values[rise] += 30 * (t[rise] - start) / 20
        values[decay] += 30 * (1 - (t[decay] - start - 20) / 80)
    recording = recording_from_arrays(t, values, label="example")
    events = Events.of(
        {
            "t_start": starts,
            "t_end": starts + 100,
            "amplitude_uv": np.full(len(starts), 30.0),
        },
        label="example events",
    )
    return {"events": events, "recording": recording}, {}
