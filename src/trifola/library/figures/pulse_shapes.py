# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Pulse shapes: the pulses looked at, not only counted.

The difference that separates two populations of pulses, their direction,
is seen at a glance, while in a table it takes reading two percentages and
a p value.

- **A**, the specimen's pulses, aligned on their peak and overlaid, with
  their median shape;
- **B**, the control's, on the *same* vertical scale;
- **C**, the two median shapes, one over the other;
- **D**, the share of positive pulses of each recording, with its 95%
  interval.

Three rules keep the comparison honest:

1. the sign is not normalised: flipping the negative pulses "to overlay
   them better" would erase exactly the result;
2. only pulses of the *same amplitude* are compared (the common band, from
   the larger of the two minima to the smaller of the two 80th
   percentiles): a difference of shape could otherwise be an effect of
   size alone;
3. the same *number* of pulses is drawn on both sides, drawn at random from
   the larger group with a stated seed: a panel with 93 traces and one with
   14 would look different even if they held the same thing.

Panel D counts all the pulses; panels A to C only those in the common band.

Pulses found on several channels at once (they name their channel, as those
of *Band events* or *Event shapes* do) are narrowed to the channel of the
recording linked beside them: link *Select recordings* by name (for
example ``channel_0``) to *Specimen*, and the events of every channel to
*Its pulses*.

The pulses may have been found on another version of the same channel (the
signal resampled, without its baseline, filtered to a band): each peak is
matched to the nearest sample of the recording linked, within half a
sampling step, and a peak in a gap of it is left out (the log counts
them). Peaks outside the recording altogether mean another clock, and stop
the node.

The figure is made for short pulses, seconds long: it shows *Shown before
and after the peak* around each one, zeroed on the 8 to 2 seconds before.
For events of minutes or hours (*Band events*), the node warns, and
*Event figures* is the figure to use.
"""

from typing import Any

import numpy as np
import pyarrow as pa

from trifola_sdk import Context, Events, Problem, Recording
from trifola_sdk import wording as plain
from trifola_sdk.events import common_band
from trifola_sdk.series import recording_from_arrays

from ._style import (
    BLUE,
    INK,
    INK_2,
    INK_3,
    ORANGE,
    PAPER,
    TEAL,
    axes_style,
    drawing,
    footer,
    header,
    provenance,
    save,
)

NODE = {
    "id": "trifola.figures.pulse_shapes",
    "name": "Pulse shapes",
    "category": "Figures",
    "summary": {
        "does": "Draws the specimen's pulses beside a control's.",
        "when": "To see whether the specimen's pulses look like the control's.",
        "gives": "A figure of pulse shapes.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "specimen": {
            "type": "Recording",
            "label": "Specimen",
            "description": "The specimen's recording, to cut its pulses from.",
        },
        "specimen_pulses": {
            "type": "Events",
            "label": "Its pulses",
            "description": "The specimen's pulses, from Short pulses.",
        },
        "control": {
            "type": "Recording",
            "optional": True,
            "label": "Control",
            "description": (
                "A control's recording, to draw its pulses beside the specimen's."
            ),
        },
        "control_pulses": {
            "type": "Events",
            "optional": True,
            "label": "Pulses of the control",
            "description": "The control's pulses, from Short pulses.",
        },
        "instrument_pulses": {
            "type": "Events",
            "optional": True,
            "label": "Pulses of the instrument (panel D only)",
            "description": "The instrument's pulses, for the fourth panel.",
        },
    },
    "outputs": {"figure": {"type": "Figure", "label": "Figure"}},
    "params": {
        "window_s": {
            "type": "float",
            "default": 8.0,
            "min": 1.0,
            "unit": "s",
            "label": "Shown before and after the peak",
            "description": "How long is shown before and after each peak.",
        },
        "band_share": {
            "type": "float",
            "default": 0.8,
            "min": 0.1,
            "max": 1.0,
            "label": "Common band up to this quantile",
            "description": (
                "Compare only events in the range of sizes both sides "
                "share, up to this quantile, so that size does not decide"
                " the answer."
            ),
        },
        "seed": {
            "type": "int",
            "default": 20261012,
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
    "requires": ["matplotlib", "scipy"],
    "guardrails": [],
    "example": "example",
}

BASELINE_FROM_S = 8.0
BASELINE_TO_S = 2.0
"""The baseline is the median from 8 s to 2 s before the peak."""


def own_channel(pulses: Events, recording: Recording) -> Events:
    """The pulses of the recording's channel, when they name several channels.

    Events found on several channels at once (*Band events* on a set, *Event
    shapes*) say in the column ``channel`` where each was found; only those
    of the recording linked beside them belong to it.

    Raises:
        ValueError: If the pulses name channels but none is the recording's.
    """
    if "channel" not in pulses.data.column_names:
        return pulses
    names = [str(c) for c in pulses.column("channel")]
    if len(set(names)) <= 1 and (not names or names[0] == recording.label):
        return pulses
    keep = np.array([n == recording.label for n in names], dtype=bool)
    if not keep.any():
        raise Problem(
            f"The pulses of {pulses.label} belong to "
            f"{', '.join(sorted(set(names)))}, not to {recording.label}.",
            why="The shapes are cut from the channel the pulses were found on.",
            fix="Link the recording of one of those channels (Select "
            "recordings, by name).",
        )
    return type(pulses)(
        pulses.data.filter(pa.array(keep)),
        {**pulses.meta, "label": f"{pulses.label} · {recording.label}"},
    )


def peaks(recording: Recording, pulses: Events) -> np.ndarray:
    """The sample of the recording nearest each pulse's peak (-1: none near).

    The pulses may have been found on another version of the same channel
    (resampled, its baseline removed, filtered to a band): each peak takes
    the recording's sample nearest to it, if it lies within half a sampling
    step; a peak in a gap of the recording gets -1 and is left out. Peaks
    outside the recording altogether mean another clock, and stop the node.

    Raises:
        ValueError: If any peak lies outside the recording's time span.
    """
    t = recording.column("t").astype(float)
    column = "t_peak" if "t_peak" in pulses.data.column_names else "t_start"
    at = pulses.column(column).astype(float)
    if not len(at):
        return np.empty(0, dtype=np.int64)
    if len(t) < 2:
        raise Problem(
            f"{recording.label} has fewer than two samples.",
            why="There is no signal to cut the shapes from.",
            fix="Check the recording, or link another channel.",
        )
    step = float(np.median(np.diff(t)))
    outside = (at < t[0] - step / 2) | (at > t[-1] + step / 2)
    if outside.any():
        raise Problem(
            f"{int(outside.sum())} of the {len(at)} pulses of "
            f"{pulses.label} fall outside {recording.label}.",
            why=f"Its samples run from {t[0]:.0f} to {t[-1]:.0f} s, the pulses "
            f"from {np.nanmin(at):.0f} to {np.nanmax(at):.0f} s: they "
            "belong to another recording, or another clock.",
            fix="Link the recording they were found in, or one on the same clock.",
        )
    right = np.clip(np.searchsorted(t, at), 0, len(t) - 1)
    left = np.clip(right - 1, 0, len(t) - 1)
    nearer = np.where(np.abs(t[left] - at) <= np.abs(t[right] - at), left, right)
    near = np.abs(t[nearer] - at) <= step / 2 + 1e-9 * max(1.0, abs(step))
    return np.asarray(np.where(near, nearer, -1), dtype=np.int64)


def shapes(
    recording: Recording,
    pulses: Events,
    window_s: float,
    band: tuple[float, float] | None,
) -> tuple[np.ndarray, np.ndarray]:
    """Each pulse cut around its peak and brought to zero.

    The baseline is the median of the stretch *before* the pulse, not of the
    whole cut: including what follows would move zero towards the pulse
    itself and shorten its apparent amplitude.
    """
    t, values = recording.arrays()
    step = float(np.median(np.diff(t)))
    half = int(window_s / step)
    start = int(BASELINE_FROM_S / step)
    end = int(BASELINE_TO_S / step)
    offset = np.arange(-half, half + 1) * step
    amplitudes = pulses.column("amplitude_uv").astype(float)
    cut = []
    for i, a in zip(peaks(recording, pulses), amplitudes, strict=True):
        if i < 0:
            continue
        if band is not None and not (band[0] <= abs(a) <= band[1]):
            continue
        if i - half < 0 or i + half + 1 > len(values) or i - start < 0:
            continue
        piece = values[i - half : i + half + 1].astype(float)
        cut.append(piece - np.median(values[i - start : i - end]))
    return offset, (np.array(cut) if cut else np.empty((0, len(offset))))


def matched(a: np.ndarray, b: np.ndarray, seed: int) -> tuple[np.ndarray, np.ndarray]:
    """The same number of traces on both sides, the larger drawn at random."""
    n = min(len(a), len(b))
    rng = np.random.default_rng(seed)

    def pick(f: np.ndarray) -> np.ndarray:
        return f if len(f) <= n else f[rng.choice(len(f), n, replace=False)]

    return pick(a), pick(b)


def panel_shapes(
    ax: Any,
    offset: np.ndarray,
    traces: np.ndarray,
    colour: str,
    title: str,
    family: str,
    limits: tuple[float, float],
) -> None:
    """Panels A and B."""
    ax.set_title(
        title,
        loc="left",
        fontsize=11,
        fontweight="semibold",
        fontfamily=family,
        color=INK,
        pad=10,
    )
    if not len(traces):
        ax.annotate(
            "no pulse in the common band",
            xy=(0.5, 0.5),
            xycoords="axes fraction",
            ha="center",
            color=INK_3,
        )
        ax.axis("off")
        return
    for f in traces:
        ax.plot(offset, f, color=colour, lw=0.8, alpha=0.35, zorder=3)
    ax.plot(
        offset,
        np.median(traces, axis=0),
        color=colour,
        lw=2.6,
        zorder=5,
        solid_capstyle="round",
    )
    ax.axhline(0, color=INK_3, lw=0.8, ls=(0, (4, 3)), zorder=2)
    ax.set_xlabel("Time from peak  (s)")
    ax.set_ylabel("Potential  (µV)")
    axes_style(ax)
    ax.set_ylim(*limits)
    ax.set_xlim(offset[0], offset[-1])
    ax.annotate(
        f"{len(traces)} pulses",
        xy=(0.03, 0.94),
        xycoords="axes fraction",
        va="top",
        fontsize=9,
        color=INK_2,
        fontweight="medium",
    )


def panel_medians(
    ax: Any,
    offset: np.ndarray,
    medians: dict[str, tuple[np.ndarray, str]],
    family: str,
    limits: tuple[float, float],
) -> None:
    """Panel C."""
    ax.set_title(
        "C   The two median shapes, side by side",
        loc="left",
        fontsize=11,
        fontweight="semibold",
        fontfamily=family,
        color=INK,
        pad=10,
    )
    for name, (m, colour) in medians.items():
        ax.plot(offset, m, color=colour, lw=2.6, zorder=4, solid_capstyle="round")
        # the label goes on the extreme of its own curve: at the right both
        # medians return to zero and two labels there fell on each other
        k = int(np.argmax(np.abs(m)))
        up = 1 if m[k] >= 0 else -1
        ax.annotate(
            name,
            xy=(offset[k], m[k]),
            xytext=(10, 6 * up),
            textcoords="offset points",
            ha="left",
            va="bottom" if up > 0 else "top",
            fontsize=9.5,
            color=INK_2,
            fontweight="medium",
        )
    ax.axhline(0, color=INK_3, lw=0.8, ls=(0, (4, 3)), zorder=2)
    ax.set_xlabel("Time from peak  (s)")
    ax.set_ylabel("Potential  (µV)")
    axes_style(ax)
    ax.set_ylim(*limits)
    ax.set_xlim(offset[0], offset[-1])


def panel_polarity(
    ax: Any, shares: dict[str, tuple[int, int, str]], family: str
) -> None:
    """Panel D: share of positive pulses, with the 95% interval."""
    from scipy.stats import binomtest

    ax.set_title(
        "D   Share of positive pulses",
        loc="left",
        fontsize=11,
        fontweight="semibold",
        fontfamily=family,
        color=INK,
        pad=10,
    )
    names = list(shares)
    y = np.arange(len(names))[::-1]
    for yi, name in zip(y, names, strict=True):
        k, total, colour = shares[name]
        if total == 0:
            continue
        low, high = binomtest(k, total, 0.5).proportion_ci(0.95)
        ax.plot(
            [100 * low, 100 * high],
            [yi, yi],
            color=colour,
            lw=2.2,
            solid_capstyle="round",
            zorder=3,
        )
        ax.plot(
            [100 * k / total],
            [yi],
            "o",
            color=colour,
            ms=10,
            mec=PAPER,
            mew=1.8,
            zorder=4,
        )
        ax.annotate(
            f"{100 * k / total:.0f}%   ({k} of {total})",
            xy=(100 * high, yi),
            xytext=(10, 0),
            textcoords="offset points",
            va="center",
            fontsize=9.5,
            color=INK,
            fontweight="semibold",
        )
    ax.axvline(50, color=INK_3, lw=0.9, ls=(0, (4, 3)), zorder=2)
    ax.annotate(
        "symmetric",
        xy=(50, y[0] + 0.45),
        xytext=(0, 4),
        textcoords="offset points",
        ha="center",
        fontsize=8.5,
        color=INK_3,
    )
    ax.set_yticks(y)
    ax.set_yticklabels(names, fontsize=9.3, color=INK_2)
    ax.set_xlim(-4, 128)
    ax.set_ylim(-0.7, len(names) - 0.2)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xlabel("Positive pulses  (%, with 95% interval)")
    axes_style(ax, y_axis=False)
    ax.spines["left"].set_visible(False)
    ax.grid(False, axis="y")


def subtitle(a: np.ndarray, b: np.ndarray, name: str, control: str) -> str:
    """The sentence under the title: the directions, as the data give them."""
    if not len(a) or not len(b):
        return "Isolated pulses, aligned on their peak."
    ma = float(np.median([f[len(f) // 2] for f in a]))
    mb = float(np.median([f[len(f) // 2] for f in b]))

    def way(m: float) -> str:
        return "go up" if m > 0 else "go down"

    if np.sign(ma) != np.sign(mb):
        return (
            f"At matched amplitude the pulses of {name} {way(ma)} ({ma:+.1f} µV "
            f"median) and those of {control} {way(mb)} ({mb:+.1f} µV): they are not "
            "the same population."
        )
    return (
        f"At matched amplitude the pulses of {name} ({ma:+.1f} µV median) and of "
        f"{control} ({mb:+.1f} µV) both {way(ma)}."
    )


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Draw the four panels."""
    specimen: Recording = inputs["specimen"]
    pulses: Events = inputs["specimen_pulses"]
    control: Recording | None = inputs.get("control")
    control_pulses: Events | None = inputs.get("control_pulses")
    if (control is None) != (control_pulses is None):
        raise Problem(
            "Only one of the control recording and its pulses is linked.",
            why="The control's shapes are cut from its own recording, at its "
            "own pulses.",
            fix="Link both, or neither.",
        )
    pulses = own_channel(pulses, specimen)
    if control is not None and control_pulses is not None:
        control_pulses = own_channel(control_pulses, control)
    for recording, value in ((specimen, pulses), (control, control_pulses)):
        if recording is None or value is None:
            continue
        where = peaks(recording, value)
        if (where < 0).any():
            ctx.log(
                f"{int((where < 0).sum())} pulses of {value.label} fall in gaps of "
                f"{recording.label}: left out"
            )
        names = value.data.column_names
        if {"t_start", "t_end"} <= set(names) and value.data.num_rows:
            lasting = float(
                np.median(
                    value.column("t_end").astype(float)
                    - value.column("t_start").astype(float)
                )
            )
            if lasting > float(params["window_s"]):
                ctx.warn(
                    "figure.window_short",
                    f"the events of {value.label} last {lasting:.4g} s (median), the "
                    f"figure shows {float(params['window_s']):g} s each side of the "
                    "peak: for events this long, use Event figures",
                )
    name = specimen.label or "Specimen"
    control_name = (control.label if control is not None else "") or "Control"
    window = float(params["window_s"])
    band = None
    if control_pulses is not None:
        band = common_band(
            pulses.column("amplitude_uv").astype(float),
            control_pulses.column("amplitude_uv").astype(float),
            float(params["band_share"]),
        )
    offset, own = shapes(specimen, pulses, window, band)
    other = np.empty((0, len(offset)))
    if control is not None and control_pulses is not None:
        _, other = shapes(control, control_pulses, window, band)
    a, b = matched(own, other, int(params["seed"])) if len(other) else (own, other)
    every = [x for x in (*a, *b)]
    top = (
        max(float(np.percentile(np.abs(np.concatenate(every)), 99.5)), 1.0)
        if every
        else 1.0
    )
    limits = (-1.2 * top, 1.2 * top)
    shares = {}
    for value, colour, fallback in (
        (pulses, BLUE, name),
        (control_pulses, TEAL, control_name),
        (inputs.get("instrument_pulses"), ORANGE, "Shorted input"),
    ):
        if value is not None:
            amp = value.column("amplitude_uv").astype(float)
            amp = amp[np.isfinite(amp)]
            shares[value.label or fallback] = (int(np.sum(amp > 0)), len(amp), colour)
    lines = [
        f"Pulses aligned on their peak and brought to zero on the median of the "
        f"{BASELINE_FROM_S:.0f} to {BASELINE_TO_S:.0f} seconds before it.",
        "Panels A and B share a vertical scale and show the same number of traces, "
        "drawn from the larger group with a fixed seed.",
        "The sign is not normalised: it is the result.",
    ]
    if band:
        lines.insert(
            0,
            f"Panels A, B and C: only pulses between {band[0]:.1f} and {band[1]:.1f} "
            "µV, the band where both populations live. Panel D counts them all.",
        )
    with drawing(16.0, 10.0) as (figure, family):
        from matplotlib.gridspec import GridSpec

        grid = GridSpec(
            3,
            2,
            figure=figure,
            height_ratios=[0.13, 1.0, 1.0],
            hspace=0.46,
            wspace=0.24,
            left=0.055,
            right=0.965,
            top=0.95,
            bottom=0.135,
        )
        header(
            figure,
            "The shape of the pulses",
            subtitle(a, b, name, control_name),
            family,
        )
        panel_shapes(
            figure.add_subplot(grid[1, 0]),
            offset,
            a,
            BLUE,
            f"A   {name}",
            family,
            limits,
        )
        if control is not None:
            panel_shapes(
                figure.add_subplot(grid[1, 1]),
                offset,
                b,
                TEAL,
                f"B   {control_name}",
                family,
                limits,
            )
            if len(a) and len(b):
                panel_medians(
                    figure.add_subplot(grid[2, 0]),
                    offset,
                    {
                        name: (np.median(a, axis=0), BLUE),
                        control_name: (np.median(b, axis=0), TEAL),
                    },
                    family,
                    limits,
                )
        panel_polarity(figure.add_subplot(grid[2, 1]), shares, family)
        metas = [specimen.meta] + ([control.meta] if control is not None else [])
        footer(figure, "\n".join(lines), provenance(*metas), y=0.052)
        result = save(
            figure, ctx, "pulse_shapes", "The shape of the pulses", params["dpi"]
        )
    ctx.log(
        f"pulse shapes: {len(a)} traces of {name}"
        + (f", {len(b)} of {control_name}" if control is not None else "")
    )
    ctx.headline(
        f"Figure of the shapes of {plain.counted(len(a), 'pulse')} of {name}"
        + (f", against {len(b)} of {control_name}" if control is not None else "")
    )
    return {"figure": result}


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two hours each: upward pulses in the specimen, downward in the control."""
    fs = 5.0
    n = int(2 * 3600 * fs)
    rng = np.random.default_rng(4)
    time = np.arange(n) / fs

    def pair(sign: float, label: str, role: str) -> tuple[Recording, Events]:
        values = rng.normal(0, 0.3, n)
        where = np.sort(rng.choice(np.arange(200, n - 200), 20, replace=False))
        size = rng.uniform(5, 20, 20)
        for i, s in zip(where, size, strict=True):
            values[i - 1 : i + 2] += sign * s * np.array([0.5, 1.0, 0.5])
        recording = recording_from_arrays(time, values, label=label, role=role)
        events = Events.of(
            {
                "t_start": time[where],
                "t_end": time[where],
                "t_peak": time[where],
                "amplitude_uv": sign * size,
            },
            label=label,
            role=role,
        )
        return recording, events

    specimen, pulses = pair(1.0, "specimen", "living specimen")
    control, control_pulses = pair(-1.0, "electrodes", "inert substrate")
    return {
        "specimen": specimen,
        "specimen_pulses": pulses,
        "control": control,
        "control_pulses": control_pulses,
    }, {"dpi": 60}
