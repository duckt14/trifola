# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Signal strips: what the instrument records, looked at rather than measured.

- **A**, the whole recording, one strip per channel, each on its own scale.
  Shorted input, specimen and electrodes may sit three orders of magnitude
  apart (about 0.04, 2 and 490 µV of deviation in October): on one axis
  chosen not to clip the widest, the others become two flat lines on zero.
  So each strip has its own scale with the real figures on its axis, and
  the note says the ratios in words: read the figures, not the height.
- **B**, one hour on a single scale, set by the specimen alone. The hour is
  the one whose deviation is closest to the median of all hours, never the
  most active one: choosing the finest stretch is the mistake that makes a
  figure useless as evidence. A trace too wide for that scale is left out,
  and the panel says so, instead of a band filling it edge to edge.
- **C**, the change over 30 s, in units of its own robust sigma, against a
  Gaussian: not the differences between consecutive samples, which see only
  what changes in a fifth of a second. Tails above the Gaussian mean that
  something makes large changes more often than chance allows: discrete
  events.

Traces are drawn as min-max envelopes (the ``decimation.envelope``
guardrail): no extreme is lost.
"""

from typing import Any

import numpy as np

from trifola_sdk import Context, Recording
from trifola_sdk import wording as plain
from trifola_sdk.series import recording_from_arrays

from ._style import (
    BLUE,
    INK_2,
    INK_3,
    ORANGE,
    TEAL,
    axes_style,
    centred,
    drawing,
    footer,
    header,
    legend_above,
    provenance,
    round_figure,
    save,
    title_and_note,
    trace,
)

NODE = {
    "id": "trifola.figures.signal_strips",
    "name": "Signal strips",
    "category": "Figures",
    "summary": {
        "does": "Draws the raw signal: whole, enlarged, and as its changes.",
        "when": "To look at what the instrument recorded before measuring anything.",
        "gives": "A figure of strips of signal.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "specimen": {
            "type": "Recording",
            "label": "Specimen",
            "description": "The specimen's recording, drawn whole and enlarged.",
        },
        "instrument": {
            "type": "Recording",
            "optional": True,
            "label": "Instrument (shorted input)",
            "description": (
                "The shorted input's recording, drawn beside it at the same scale."
            ),
        },
        "substrate": {
            "type": "Recording",
            "optional": True,
            "label": "Electrodes in an inert substrate",
            "description": (
                "The recording of electrodes in an inert substrate, drawn beside it."
            ),
        },
    },
    "outputs": {"figure": {"type": "Figure", "label": "Figure"}},
    "params": {
        "zoom_hours": {
            "type": "float",
            "default": 1.0,
            "min": 0.05,
            "unit": "h",
            "label": "Length of panel B",
            "description": "How long the enlarged panel is.",
        },
        "change_s": {
            "type": "float",
            "default": 30.0,
            "min": 1.0,
            "unit": "s",
            "label": "Change measured over (panel C)",
            "description": (
                "Over how long the changes in the last panel are measured."
            ),
        },
        "dpi": {
            "type": "int",
            "default": 300,
            "min": 50,
            "max": 1200,
            "label": "dpi",
            "description": (
                "Dots per inch of the picture: 300 for print, 100 or 150 "
                "for the screen."
            ),
        },
    },
    "requires": ["matplotlib"],
    "guardrails": ["decimation.envelope"],
    "example": "example",
}

Trace = tuple[np.ndarray, np.ndarray, str]
"""Time from the first sample (s), values (µV), colour."""


def typical_start(time: np.ndarray, values: np.ndarray, duration_s: float) -> int:
    """Start of the stretch whose deviation is closest to the median.

    Not the busiest: choosing that would be choosing the result.
    """
    step = float(np.median(np.diff(time)))
    width = int(duration_s / step)
    if width < 10 or len(values) < 2 * width:
        return 0
    starts = np.arange(0, len(values) - width, width)
    spread = np.array([np.std(values[i : i + width]) for i in starts])
    if not len(spread):
        return 0
    return int(starts[int(np.argmin(np.abs(spread - np.median(spread))))])


def stretch_name(seconds: float) -> str:
    """The stretch's name: "One hour", "2 hours" or "30 minutes"."""
    if seconds == 3600:
        return "One hour"
    if seconds > 3600:
        return f"{seconds / 3600:g} hours"
    return f"{seconds / 60:g} minutes"


def peak(values: np.ndarray) -> float:
    """The 99.9th percentile of the centred trace: its height, outliers aside."""
    return float(np.percentile(np.abs(centred(values)), 99.9))


def scale_sentence(data: dict[str, Trace], name: str) -> str:
    """Panel A's note: the ratios in words, since the heights are not comparable."""
    base = float(np.std(centred(data[name][1])))
    if len(data) < 2 or base <= 0:
        return "Each strip has its own vertical scale."
    parts = []
    for other, (_, values, _) in data.items():
        if other == name:
            continue
        r = float(np.std(centred(values))) / base
        parts.append(
            f"{other} {r:.0f}\u00d7 wider"
            if r >= 1
            else f"{other} {1 / r:.0f}\u00d7 narrower"
        )
    return (
        f"Each strip has its own vertical scale: against {name}, "
        + " and ".join(parts)
        + ". Read the figures, not the height."
    )


def subtitle(data: dict[str, Trace], name: str, instrument: str | None) -> str:
    """The sentence under the title."""
    pc = float(np.std(centred(data[name][1])))
    if instrument is None:
        return f"{name}: the potential wanders over about {6 * pc:.1f} µV."
    ps = float(np.std(centred(data[instrument][1])))
    return (
        f"{name} wanders over roughly {6 * pc:.1f} µV; on that same scale the "
        f"shorted instrument is a flat line ({6 * ps * 1000:.0f} nV): the "
        "excursions are not the electronics'."
    )


def panel_strips(
    ctx: Context,
    figure: Any,
    place: Any,
    data: dict[str, Trace],
    note: str,
    family: str,
) -> None:
    """Panel A: one strip per recording, each on its own scale."""
    from matplotlib.gridspec import GridSpecFromSubplotSpec
    from matplotlib.ticker import FixedLocator

    names = list(data)
    rows = GridSpecFromSubplotSpec(len(names), 1, subplot_spec=place, hspace=0.22)
    axes: list[Any] = []
    for i, name in enumerate(names):
        time, values, colour = data[name]
        ax = figure.add_subplot(rows[i], sharex=axes[0] if axes else None)
        axes.append(ax)
        s = centred(values)
        trace(ctx, ax, time, s, colour, name, scale=1.0 / 3600.0)
        height = peak(values)
        ax.set_ylim(-1.35 * height, 1.35 * height)
        axes_style(ax)
        tick = round_figure(height)
        ax.yaxis.set_major_locator(FixedLocator([-tick, 0.0, tick]))
        ax.set_yticklabels([f"{-tick:g}", "0", f"{tick:g}"])
        ax.set_ylabel(f"{name}\n(µV)", fontsize=9, color=colour, linespacing=1.4)
        if i < len(names) - 1:
            ax.tick_params(labelbottom=False)
        else:
            ax.set_xlabel("Time (hours)")
    title_and_note(
        axes[0],
        "A   The whole recording, one strip per channel",
        note,
        family,
        fontsize=11,
    )


def panel_hour(
    ctx: Context,
    ax: Any,
    data: dict[str, Trace],
    name: str,
    zoom_s: float,
    family: str,
) -> None:
    """Panel B: one stretch, one scale, set by the specimen."""
    from matplotlib.patches import Patch

    time, values, _ = data[name]
    start = typical_start(time, values, zoom_s)
    limit = 1.15 * peak(values)
    shown, left_out = {}, []
    for other, item in data.items():
        if other == name or peak(item[1]) <= 3.0 * peak(values):
            shown[other] = item
        else:
            left_out.append(other)
    note = f"Vertical scale set by {name} alone, to show its detail."
    if left_out:
        note += (
            "\n"
            + " and ".join(left_out)
            + ": not shown here, too wide for this scale; see panel A."
        )
    title_and_note(
        ax, f"B   {stretch_name(zoom_s)}", note, family, fontsize=11, space=22
    )
    for other, (t, s, colour) in shown.items():
        # the same samples for every recording, as October: the stretch is
        # chosen on the specimen and shown as it is on the others
        step = float(np.median(np.diff(t)))
        i1 = min(len(s), start + int(zoom_s / step))
        if i1 - start < 10:
            continue
        trace(
            ctx,
            ax,
            t[start:i1] - t[start],
            centred(s[start:i1]),
            colour,
            other,
            scale=1 / 60,
        )
    ax.set_xlabel("Time (minutes)")
    ax.set_ylabel("Potential  (µV, centred)")
    axes_style(ax)
    ax.set_ylim(-limit, limit)
    legend_above(
        ax,
        [Patch(facecolor=c, label=n) for n, (_, _, c) in shown.items()],
        lines_of_note=note.count("\n") + 1,
        fontsize=9.5,
        handlelength=1.4,
        ncol=len(shown),
    )


def panel_changes(ax: Any, data: dict[str, Trace], lag_s: float, family: str) -> None:
    """Panel C: are there discrete events?"""
    title_and_note(
        ax,
        f"C   Change over {lag_s:.0f} s: are there discrete events?",
        "Tails above the dashed line mean events; sitting on it means noise only.",
        family,
        fontsize=11,
    )
    for name, (time, values, colour) in data.items():
        step = float(np.median(np.diff(time)))
        lag = max(1, int(lag_s / step))
        if len(values) <= lag + 10:
            continue
        d = values[lag:] - values[:-lag]
        d = d[np.isfinite(d)]
        if not len(d):
            continue
        sigma = 1.4826 * np.median(np.abs(d - np.median(d)))
        if sigma <= 0:
            continue
        z = (d - np.median(d)) / sigma
        edges = np.linspace(-8, 8, 161)
        counts, _ = np.histogram(z, bins=edges, density=True)
        centres = 0.5 * (edges[1:] + edges[:-1])
        unit = f"{sigma * 1000:.0f} nV" if sigma < 1 else f"{sigma:.2f} µV"
        ax.plot(
            centres,
            counts,
            color=colour,
            lw=1.8,
            zorder=3,
            label=f"{name}  ($\\sigma$ = {unit})",
        )
    x = np.linspace(-8, 8, 400)
    ax.plot(
        x,
        np.exp(-(x**2) / 2) / np.sqrt(2 * np.pi),
        color=INK_3,
        lw=1.0,
        ls=(0, (4, 3)),
        zorder=2,
        label="Gaussian",
    )
    ax.set_yscale("log")
    ax.set_ylim(1e-5, 1.0)
    ax.set_xlim(-8, 8)
    ax.set_xlabel("Change over the window  (in units of $\\sigma$)")
    ax.set_ylabel("Density")
    axes_style(ax)
    ax.legend(fontsize=8.5, labelcolor=INK_2, loc="upper left", borderpad=0.7)


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Draw the three panels."""
    specimen: Recording = inputs["specimen"]
    name = specimen.label or "Specimen"
    data: dict[str, Trace] = {}
    instrument_name = None
    shown = []
    for key, colour, fallback in (
        ("specimen", BLUE, "Specimen"),
        ("instrument", ORANGE, "Shorted input"),
        ("substrate", TEAL, "Electrodes"),
    ):
        value: Recording | None = inputs.get(key)
        if value is None:
            continue
        t, v = value.arrays()
        label = value.label or fallback
        data[label] = (t - t[0], v, colour)
        shown.append(value)
        if key == "instrument":
            instrument_name = label
    zoom_s = float(params["zoom_hours"]) * 3600
    note = (
        "Panel B: the stretch whose standard deviation is closest to the median "
        "of all stretches of that length, not the most active one.\n"
        "Panel A gives each recording its own strip and its own scale, so read the "
        "axis figures, not the apparent height; panel B puts them on one scale. "
        "Traces are drawn as min-max envelopes, so no extreme is lost to decimation."
    )
    with drawing(16.0, 11.4) as (figure, family):
        from matplotlib.gridspec import GridSpec

        grid = GridSpec(
            3,
            2,
            figure=figure,
            height_ratios=[0.13, 1.35, 1.0],
            hspace=0.52,
            wspace=0.24,
            left=0.055,
            right=0.965,
            top=0.95,
            bottom=0.095,
        )
        header(
            figure,
            "What the instrument records",
            subtitle(data, name, instrument_name),
            family,
        )
        panel_strips(ctx, figure, grid[1, :], data, scale_sentence(data, name), family)
        panel_hour(ctx, figure.add_subplot(grid[2, 0]), data, name, zoom_s, family)
        panel_changes(
            figure.add_subplot(grid[2, 1]), data, float(params["change_s"]), family
        )
        footer(figure, note, provenance(*(r.meta for r in shown)), y=0.042)
        result = save(
            figure, ctx, "signal_strips", "What the instrument records", params["dpi"]
        )
    ctx.log(f"signal strips of {', '.join(data)} drawn")
    ctx.headline(f"Figure of the signal of {plain.listing(data)}, whole and enlarged")
    return {"figure": result}


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Three hours of a wandering specimen and a quiet shorted input."""
    fs = 5.0
    n = int(3 * 3600 * fs)
    rng = np.random.default_rng(6)
    time = np.arange(n) / fs
    walk = np.cumsum(rng.normal(0, 0.02, n)) + rng.normal(0, 0.3, n)
    walk[np.arange(2000, n, 9000)] += 12.0
    specimen = recording_from_arrays(time, walk, label="specimen")
    shorted = recording_from_arrays(
        time, rng.normal(0, 0.01, n), label="shorted input", role="shorted input"
    )
    return {"specimen": specimen, "instrument": shorted}, {"dpi": 60}
