# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Event figures: the shape of every event, channel by channel, at its own scale.

A table of events says how many there were and how large; it does not show
what they look like. This figure cuts the signal around each event, aligns
the cuts on the event's peak, and lays them one over the other with their
median shape: one row per channel, upward events on the left, downward on
the right.

It works for events of any length and from any node (*Band events*,
*Short pulses*, *Slow events*, *Event shapes*, *Environmental
transitions*): the window shown is *Durations shown each side* times the
events' median duration (or *Window each side*, when given), so pulses of
a second and waves of hours are each seen whole.

Link the signal on *Signal* (one channel) or *Signals* (several); events
that name their channel (column ``channel``) are matched to the signal
with that name. Link the signal the events were found in, or another
version of it on the same clock: the band-filtered channels of *Band
events* show the shape in the band, the signal before the filter shows it
broadband. Each peak takes the nearest sample within half a sampling step;
a peak outside the signal means another clock, and stops the node.

Rules that keep the picture honest:

1. **the sign is not normalised**: upward and downward events are drawn
   apart, never flipped onto each other (the direction may be the result);
   an event's direction is its ``polarity``, else the sign of its
   ``amplitude_uv``, else the sign of the cut at its peak;
2. **one vertical scale** for every panel, so that sizes compare at a
   glance;
3. **at most *Traces per panel*** traces in each panel, drawn at random
   with a stated seed when there are more (the median uses them all):
   a panel with 300 lines and one with 12 would look different even if
   they held the same thing;
4. each cut is brought to zero on the median of the signal **before the
   event starts** (*Zero*), so a drifting level does not move the shapes;
   choose "none" for a signal already centred, such as a band-filtered one.

A cut that runs off the signal, or across a gap between segments, is left
out and counted in the log. Besides the figure, a table of the median
shapes with their quartiles, panel by panel, ready for other plots.
"""

from typing import Any

import numpy as np
import pandas as pd

from trifola_sdk import Context, Events, Problem, Recording, RecordingSet, Table
from trifola_sdk import wording as plain
from trifola_sdk.series import recording_from_arrays

from ._style import (
    BLUE,
    INK,
    INK_2,
    INK_3,
    ORANGE,
    axes_style,
    drawing,
    footer,
    no_data,
    provenance,
    save,
)

NODE = {
    "id": "trifola.figures.event_figures",
    "name": "Event figures",
    "category": "Figures",
    "summary": {
        "does": "Draws the shape of every event, channel by channel.",
        "when": "To look at what was detected, not only count it.",
        "gives": "A figure, and the median shapes it shows.",
    },
    "version": "1.0.1",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "events": {
            "type": "Events",
            "label": "Events",
            "description": "The events to draw, from any node that finds events.",
        },
        "recording": {
            "type": "Recording",
            "label": "Signal",
            "optional": True,
            "description": "The channel the events come from; link this or Signals.",
        },
        "recordings": {
            "type": "RecordingSet",
            "label": "Signals",
            "optional": True,
            "description": "The channels the events come from; link this or Signal.",
        },
    },
    "outputs": {
        "figure": {"type": "Figure", "label": "Figure"},
        "shapes": {
            "type": "Table",
            "label": "Median shapes",
            "description": (
                "The median shape of the events, up and down apart, with "
                "its spread, per channel."
            ),
        },
    },
    "params": {
        "durations": {
            "type": "float",
            "default": 1.5,
            "min": 0.1,
            "label": "Durations shown each side",
            "description": (
                "How much is shown each side of an event, in multiples of"
                " its own duration."
            ),
        },
        "window_s": {
            "type": "float",
            "default": 0.0,
            "min": 0.0,
            "unit": "s",
            "label": "Window each side (0: from the durations)",
            "description": "A fixed time shown each side; 0: from the durations.",
        },
        "zero": {
            "type": "choice",
            "default": "before the event",
            "choices": ["before the event", "none"],
            "label": "Zero",
            "description": (
                "Draw each trace from the level just before the event, or as recorded."
            ),
        },
        "traces": {
            "type": "int",
            "default": 40,
            "min": 1,
            "label": "Traces per panel",
            "description": (
                "How many single events are drawn per panel, behind the median."
            ),
        },
        "seed": {
            "type": "int",
            "default": 20261201,
            "label": "Seed of the draw",
            "description": (
                "Fixes the random draw, so the same run gives the same picture."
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
    "guardrails": [],
    "example": "example",
}

MAX_CHANNELS = 8
"""More channels than this would make panels too small to read."""

POINTS = 1500
"""Points drawn per trace at most: longer cuts are averaged in blocks."""


def signals_of(inputs: dict[str, Any]) -> dict[str, Recording]:
    """The signals linked, by name.

    Raises:
        ValueError: If none is linked, or one name comes twice.
    """
    signals: dict[str, Recording] = {}
    linked: list[Recording] = []
    if inputs.get("recordings") is not None:
        linked.extend(inputs["recordings"].recordings)
    if inputs.get("recording") is not None:
        linked.append(inputs["recording"])
    for recording in linked:
        if recording.label in signals:
            raise Problem(
                f"{recording.label} is linked twice.",
                why="Each signal is drawn once.",
                fix="Link each signal once.",
            )
        signals[recording.label] = recording
    if not signals:
        raise Problem(
            "The events are linked, but not the signal they were found in.",
            why="The figure draws the signal around each event.",
            fix="Link that signal too.",
        )
    return signals


def peak_times(frame: pd.DataFrame) -> np.ndarray:
    """Each event's peak, else the middle of its span."""
    if "t_peak" in frame:
        return np.asarray(frame["t_peak"].to_numpy(dtype=float))
    if "t_end" in frame:
        return np.asarray(
            (frame["t_start"].to_numpy(float) + frame["t_end"].to_numpy(float)) / 2
        )
    return np.asarray(frame["t_start"].to_numpy(dtype=float))


def nearest(t: np.ndarray, at: np.ndarray, label: str, signal: str) -> np.ndarray:
    """The nearest sample to each time within half a step (-1: in a gap).

    Raises:
        ValueError: If a time lies outside the signal: another clock.
    """
    step = float(np.median(np.diff(t)))
    outside = (at < t[0] - step / 2) | (at > t[-1] + step / 2)
    if outside.any():
        raise Problem(
            f"{int(outside.sum())} events of {label} fall outside {signal}.",
            why=f"The signal's samples run from {t[0]:.0f} to {t[-1]:.0f} s, "
            f"the events from {np.min(at):.0f} to {np.max(at):.0f} s: they "
            "belong to another recording, or another clock.",
            fix="Link the signal the events were found in, or one on the same clock.",
        )
    right = np.clip(np.searchsorted(t, at), 0, len(t) - 1)
    left = np.clip(right - 1, 0, len(t) - 1)
    best = np.where(np.abs(t[left] - at) <= np.abs(t[right] - at), left, right)
    return np.asarray(
        np.where(np.abs(t[best] - at) <= step / 2 + 1e-9, best, -1), dtype=np.int64
    )


def cuts(
    recording: Recording,
    frame: pd.DataFrame,
    half_s: float,
    zero: bool,
    label: str,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict[str, int]]:
    """Offsets (s), a cut per usable event, their directions, what was left out."""
    t, values = recording.arrays()
    segment = recording.column("segment")
    step = float(np.median(np.diff(t)))
    half = max(round(half_s / step), 1)
    offsets = np.arange(-half, half + 1) * step
    at = nearest(t, peak_times(frame), label, recording.label)
    starts = frame["t_start"].to_numpy(dtype=float)
    if "polarity" in frame:
        given = np.sign(frame["polarity"].to_numpy(dtype=float))
    elif "amplitude_uv" in frame:
        given = np.sign(frame["amplitude_uv"].to_numpy(dtype=float))
    else:
        given = np.zeros(len(frame))
    rows, kinds = [], []
    left_out = {"in a gap": 0, "off the signal": 0, "across a gap": 0}
    for i, start, sign in zip(at, starts, given, strict=True):
        if i < 0:
            left_out["in a gap"] += 1
            continue
        if i - half < 0 or i + half + 1 > len(values):
            left_out["off the signal"] += 1
            continue
        if segment[i - half] != segment[i + half]:
            left_out["across a gap"] += 1
            continue
        piece = values[i - half : i + half + 1].astype(float)
        if zero:
            first = int(np.searchsorted(t, start - max(t[i] - start, step), "left"))
            last = int(np.searchsorted(t, start, "left"))
            first = max(first, i - half)
            last = max(min(last, i), first + 1)
            before = values[first:last]
            before = before[np.isfinite(before)]
            piece = piece - (float(np.median(before)) if len(before) else piece[0])
        if not sign:
            sign = np.sign(piece[half]) or 1.0
        rows.append(piece)
        kinds.append(sign)
    traces = np.array(rows) if rows else np.empty((0, len(offsets)))
    return offsets, traces, np.asarray(kinds, dtype=float), left_out


def thinned(offsets: np.ndarray, traces: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Long cuts averaged in blocks, for drawing only."""
    block = int(np.ceil(len(offsets) / POINTS))
    if block <= 1:
        return offsets, traces
    n = len(offsets) // block * block
    x = offsets[:n].reshape(-1, block).mean(axis=1)
    if not len(traces):
        return x, traces[:, : len(x)]
    y = np.nanmean(traces[:, :n].reshape(len(traces), -1, block), axis=2)
    return x, y


def unit_of(half_s: float) -> tuple[str, float]:
    """The time unit of the axis: seconds, minutes or hours."""
    if half_s >= 2 * 3600:
        return "h", 3600.0
    if half_s >= 120:
        return "min", 60.0
    return "s", 1.0


def panel(
    ax: Any,
    offsets: np.ndarray,
    traces: np.ndarray,
    not_cut: int,
    colour: str,
    title: str,
    family: str,
    limits: tuple[float, float],
    unit: tuple[str, float],
    rng: np.random.Generator,
    most: int,
) -> np.ndarray | None:
    """One panel: drawn traces, the median of all; returns the median."""
    if not len(traces):
        no_data(ax, title, "no event of this direction", family)
        return None
    ax.set_title(
        title,
        loc="left",
        fontsize=11,
        fontweight="semibold",
        fontfamily=family,
        color=INK,
        pad=10,
    )
    median = np.nanmedian(traces, axis=0)
    shown = (
        traces if len(traces) <= most else traces[rng.choice(len(traces), most, False)]
    )
    x, drawn = thinned(offsets, shown)
    _, middle = thinned(offsets, median[None, :])
    for row in drawn:
        ax.plot(x / unit[1], row, color=colour, lw=0.7, alpha=0.3, zorder=3)
    ax.plot(
        x / unit[1], middle[0], color=colour, lw=2.6, zorder=5, solid_capstyle="round"
    )
    ax.axhline(0, color=INK_3, lw=0.8, ls=(0, (4, 3)), zorder=2)
    ax.axvline(0, color=INK_3, lw=0.8, ls=(0, (1, 3)), zorder=2)
    ax.set_xlabel(f"Time from peak  ({unit[0]})")
    ax.set_ylabel("Potential  (µV)")
    axes_style(ax)
    ax.set_ylim(*limits)
    ax.set_xlim(x[0] / unit[1], x[-1] / unit[1])
    note = f"{len(traces)} events" + (
        f", {len(shown)} drawn" if len(shown) < len(traces) else ""
    )
    if not_cut:
        note += f"  ({not_cut} of the channel not cut)"
    ax.annotate(
        note,
        xy=(0.03, 0.94),
        xycoords="axes fraction",
        va="top",
        fontsize=9,
        color=INK_2,
        fontweight="medium",
    )
    return np.asarray(median)


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Cut, align and draw the events of every channel."""
    events: Events = inputs["events"]
    signals = signals_of(inputs)
    frame = events.data.to_pandas()
    if "t_start" not in frame:
        raise Problem(
            "These events have no time.",
            why="The figure draws each event around its time (column 't_start').",
            fix="Link events made by an event node of TRIFOLA.",
        )
    if "channel" in frame:
        frame["channel"] = frame["channel"].astype(str)
        unknown = sorted(set(frame["channel"]) - set(signals))
        if unknown and not set(frame["channel"]) & set(signals):
            raise Problem(
                f"The events belong to {', '.join(unknown)}.",
                why=f"The signals linked are {', '.join(signals)}: the events of a "
                "channel are drawn on that channel's signal.",
                fix="Link the signals of those channels.",
            )
        if unknown:
            ctx.log(
                f"no signal linked for {', '.join(unknown)}: their events are left out"
            )
        frame = frame[frame["channel"].isin(signals)]
    elif len(signals) == 1:
        frame["channel"] = next(iter(signals))
    else:
        raise Problem(
            "The events do not say which channel they belong to.",
            why="With several signals the figure must tell whose events are whose.",
            fix="Link a single signal together with its events.",
        )
    names = [n for n in signals if (frame["channel"] == n).any()]
    if not names:
        return nothing_to_draw(events, ctx, int(params["dpi"]))
    if len(names) > MAX_CHANNELS:
        raise Problem(
            f"{len(names)} channels are too many for one figure.",
            why=f"Each channel has its own panel; more than {MAX_CHANNELS} "
            "would be too small to read.",
            fix=f"Choose up to {MAX_CHANNELS} channels (Select recordings, by name).",
        )
    lasting = (
        frame["t_end"].to_numpy(float) - frame["t_start"].to_numpy(float)
        if "t_end" in frame
        else np.zeros(len(frame))
    )
    median_s = float(np.median(lasting)) if len(lasting) else 0.0
    half_s = float(params["window_s"]) or params["durations"] * median_s
    if half_s <= 0:
        raise Problem(
            "These events have no duration: they are instants.",
            why="The window drawn around each event is a multiple of its duration.",
            fix="Give a fixed window in Window each side.",
        )
    unit = unit_of(half_s)
    zero = params["zero"] == "before the event"
    panels: list[tuple[str, np.ndarray, np.ndarray, np.ndarray, int]] = []
    for name in names:
        mine = frame[frame["channel"] == name].reset_index(drop=True)
        offsets, traces, kinds, left_out = cuts(
            signals[name], mine, half_s, zero, events.label
        )
        if sum(left_out.values()):
            ctx.log(
                f"{name}: "
                + ", ".join(f"{n} {why}" for why, n in left_out.items() if n)
                + " left out"
            )
        panels.append((name, offsets, traces, kinds, len(mine)))
    every = [p[2] for p in panels if len(p[2])]
    top = (
        max(
            float(
                np.nanpercentile(
                    np.abs(np.concatenate([np.ravel(e) for e in every])), 99.5
                )
            ),
            1e-9,
        )
        if every
        else 1.0
    )
    limits = (-1.15 * top, 1.15 * top)
    rng = np.random.default_rng(int(params["seed"]))
    rows: list[pd.DataFrame] = []
    counts = []
    ups = downs = 0
    height = 2.6 + 3.3 * len(panels)
    with drawing(16.0, height) as (figure, family):
        from matplotlib.gridspec import GridSpec

        # margins in inches, so that any number of rows keeps them
        grid = GridSpec(
            len(panels),
            2,
            figure=figure,
            hspace=0.55,
            wspace=0.2,
            left=0.06,
            right=0.97,
            top=1 - 1.55 / height,
            bottom=1.45 / height,
        )
        for k, (name, offsets, traces, kinds, total) in enumerate(panels):
            up, down = traces[kinds > 0], traces[kinds < 0]
            counts.append(f"{name}: {len(up)} up, {len(down)} down")
            ups, downs = ups + len(up), downs + len(down)
            for column, part, colour, word in (
                (0, up, BLUE, "upward"),
                (1, down, ORANGE, "downward"),
            ):
                median = panel(
                    figure.add_subplot(grid[k, column]),
                    offsets,
                    part,
                    total - len(traces) if column == 0 else 0,
                    colour,
                    f"{name}   {word}",
                    family,
                    limits,
                    unit,
                    rng,
                    int(params["traces"]),
                )
                if median is not None:
                    rows.append(
                        pd.DataFrame(
                            {
                                "channel": name,
                                "direction": 1 if column == 0 else -1,
                                "offset_s": offsets,
                                "median_uv": median,
                                "q25_uv": np.nanpercentile(part, 25, axis=0),
                                "q75_uv": np.nanpercentile(part, 75, axis=0),
                                "events": len(part),
                            }
                        )
                    )
        figure.text(
            0.055,
            1 - 0.3 / height,
            "The shape of the events",
            fontsize=20,
            fontweight="semibold",
            fontfamily=family,
            color=INK,
            va="top",
        )
        figure.text(
            0.055,
            1 - 0.72 / height,
            "; ".join(counts)
            + f". Median duration {median_s / unit[1]:.3g} {unit[0]}.",
            fontsize=12,
            color=INK_2,
            va="top",
        )
        note = [
            f"Events aligned on their peak; {half_s / unit[1]:.3g} {unit[0]} shown "
            "each side, on one vertical scale for every panel.",
            "Each cut brought to zero on the median of the signal before the event "
            "starts."
            if zero
            else "Cuts drawn as the signal gives them, not zeroed.",
            f"At most {int(params['traces'])} traces drawn per panel (seed "
            f"{int(params['seed'])}); the bold line is the median of all. The sign is "
            "not normalised.",
        ]
        footer(
            figure,
            "\n".join(note),
            provenance(*[signals[n].meta for n in names]),
            y=0.8 / height,
        )
        result = save(
            figure, ctx, "event_figures", "The shape of the events", params["dpi"]
        )
    shapes = (
        pd.concat(rows, ignore_index=True)
        if rows
        else pd.DataFrame(
            columns=[
                "channel",
                "direction",
                "offset_s",
                "median_uv",
                "q25_uv",
                "q75_uv",
            ]
        )
    )
    ctx.log("; ".join(counts))
    ctx.headline(
        f"Figure of the event shapes on {plain.counted(len(panels), 'channel')}: "
        f"{ups} upward and {downs} downward"
    )
    return {
        "figure": result,
        "shapes": Table.of(
            shapes,
            {"offset_s": "s", "median_uv": "µV", "q25_uv": "µV", "q75_uv": "µV"},
            label=events.label,
        ),
    }


SHAPE_TABLE = ("channel", "direction", "offset_s", "median_uv", "q25_uv", "q75_uv")
SHAPE_UNITS = {"offset_s": "s", "median_uv": "µV", "q25_uv": "µV", "q75_uv": "µV"}


def nothing_to_draw(events: Events, ctx: Context, dpi: int) -> dict[str, Any]:
    """A figure that says no event was found: none is an answer too."""
    with drawing(16.0, 2.4) as (figure, family):
        figure.text(
            0.5,
            0.6,
            f"{events.label}: no event to draw",
            ha="center",
            va="center",
            fontsize=15,
            family=family,
        )
        figure.text(
            0.5,
            0.35,
            "The node that searched found none. To look for smaller ones, lower "
            "its threshold.",
            ha="center",
            va="center",
            fontsize=11,
            color="0.4",
        )
        result = save(figure, ctx, "event_figures", "The shape of the events", dpi)
    ctx.headline(f"No event to draw: {events.label} holds none")
    return {
        "figure": result,
        "shapes": Table.of(
            pd.DataFrame(columns=list(SHAPE_TABLE)), SHAPE_UNITS, label=events.label
        ),
    }


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two channels, a day at a sample a second: slow waves, mostly up on one."""
    rng = np.random.default_rng(7)
    t = np.arange(86400.0)
    recordings, rows = [], []
    for k, mostly in enumerate((1.0, -1.0)):
        values = rng.normal(0, 2, len(t)) + 0.0002 * t
        starts = np.arange(3000.0, 82000.0, 5600.0) + 700 * k
        for n, start in enumerate(starts):
            sign = -mostly if n % 3 == 2 else mostly
            size = 30.0 if sign == mostly else 15.0
            rise = (t >= start) & (t < start + 600)
            fall = (t >= start + 600) & (t < start + 2400)
            values[rise] += sign * size * (t[rise] - start) / 600
            values[fall] += sign * size * (1 - (t[fall] - start - 600) / 1800)
            rows.append(
                {
                    "t_start": start,
                    "t_end": start + 2400,
                    "t_peak": start + 600,
                    "amplitude_uv": sign * size,
                    "channel": f"channel_{k}",
                }
            )
        recordings.append(recording_from_arrays(t, values, label=f"channel_{k}"))
    events = Events.of(pd.DataFrame(rows), label="example events")
    return {"events": events, "recordings": RecordingSet(tuple(recordings))}, {
        "dpi": 72
    }
