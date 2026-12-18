# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Noise figure: everything known about the noise, in one figure.

Four panels, one idea each, as the October figure:

- **A**, the measurement: how the noise shrinks when averaging over wider
  and wider windows (the Allan-type curve), for the specimen and its
  controls. It is the panel that carries the result, so its note follows
  the slope: flat means averaging buys nothing, rising means it makes
  things worse. The two reference lines are anchored to the curve, not to
  fixed coordinates, so they stay meaningful at any level.
- **B**, the proof of the method: the same measurement on three noises of
  known nature (white, flicker, random walk), drawn now. A result obtained
  with a method not validated is not a result.
- **C**, amplitudes: where the noise floors sit against the events being
  looked for, all on one logarithmic axis. Every entry is the height of a
  single event (largest pulse of the instrument, detection threshold,
  median and largest pulse of the specimen) or a reference you give.
- **D**, the instrument: the lines you give (converter, gain, filter...)
  and the figures measured here. Without lines of yours, what the recording
  says of its instrument (a USNEA manifest's configuration, or what an input
  structure declares) is written instead.

Why an Allan diagram and not a histogram: the question is not "how large is
the noise" but "how does it change when averaging", a *slope*; on two
logarithmic axes a power law is a straight line, and the slope reads at a
glance against the reference lines.
"""

from typing import Any

import numpy as np

from mycelia_sdk import AllanCurve, Context, Events
from mycelia_sdk import wording as plain
from mycelia_sdk.methods import SCALES, loglog_slope, noise_curve

from ._style import (
    BLUE,
    GRID,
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
    log_limits,
    no_data,
    provenance,
    reference_line,
    save,
    title_and_note,
    window_axis,
)

NODE = {
    "id": "mycelia.figures.noise_figure",
    "name": "Noise figure",
    "category": "Figures",
    "summary": {
        "does": "Puts everything known about the noise in one figure.",
        "when": (
            "To show how far the specimen stands above the instrument and the contact."
        ),
        "gives": (
            "A figure of noise curves, with the pulses and reference amplitudes."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "specimen": {
            "type": "AllanCurve",
            "label": "Specimen",
            "description": "The Allan curve of the specimen, from Allan deviation.",
        },
        "instrument": {
            "type": "AllanCurve",
            "optional": True,
            "label": "Instrument (shorted input)",
            "description": (
                "The Allan curve of the shorted input, to show the "
                "instrument's own noise."
            ),
        },
        "substrate": {
            "type": "AllanCurve",
            "optional": True,
            "label": "Electrodes in an inert substrate",
            "description": (
                "The Allan curve of electrodes in an inert substrate, to "
                "show the contact's noise."
            ),
        },
        "specimen_pulses": {
            "type": "Events",
            "optional": True,
            "label": "Pulses of the specimen",
            "description": "The specimen's pulses, to show how often they come.",
        },
        "instrument_pulses": {
            "type": "Events",
            "optional": True,
            "label": "Pulses of the instrument",
            "description": "The instrument's pulses, to compare with the specimen's.",
        },
    },
    "outputs": {"figure": {"type": "Figure", "label": "Figure"}},
    "params": {
        "references": {
            "type": "str",
            "default": "Expected spike (Adamatzky) = 30",
            "label": "Reference amplitudes (label = µV; one per line)",
            "description": "Amplitudes to mark, one per line as label = µV.",
        },
        "band_of_interest_uv": {
            "type": "str",
            "default": "",
            "label": "Amplitude range of interest (µV, low, high)",
            "description": "An amplitude range to shade, in µV, as low, high.",
        },
        "instrument_lines": {
            "type": "str",
            "default": "",
            "label": "The instrument (label = value; one per line)",
            "description": (
                "Facts about the instrument to print on the figure, one "
                "per line as label = value."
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

SYNTHETICS = ("White noise", "Flicker (1/f) noise", "Random walk")
EXPECTED = {"White noise": -0.5, "Flicker (1/f) noise": 0.0, "Random walk": 0.5}


def pairs(text: str) -> list[tuple[str, str]]:
    """``label = value`` lines (or ``;``-separated), in order."""
    found = []
    for line in str(text or "").replace(";", "\n").splitlines():
        if "=" in line:
            label, value = line.split("=", 1)
            if label.strip():
                found.append((label.strip(), value.strip()))
    return found


INSTRUMENT_LINES = (
    ("name", "Instrument", "{}"),
    ("program", "Recorded with", "{}"),
    ("firmware", "Firmware", "{}"),
    ("gain", "Gain", "{:g}\u00d7"),
    ("rate_sps", "Rate", "{:g} sps"),
    ("filter", "Filter", "{}"),
    ("chopper", "Chopper", "{}"),
)
"""Keys of a recording's ``instrument`` meta written in panel D, in order."""


def instrument_pairs(instrument: dict[str, Any] | None) -> list[tuple[str, str]]:
    """Panel D's lines from what a recording says of its instrument."""
    found = []
    for key, label, form in INSTRUMENT_LINES:
        value = (instrument or {}).get(key)
        if value is None or value == "":
            continue
        if isinstance(value, bool):
            value = "on" if value else "off"
        try:
            found.append((label, form.format(value)))
        except (TypeError, ValueError):
            found.append((label, str(value)))
    changes = len((instrument or {}).get("configurations", [])) - 1
    if changes > 0:
        found.append(("Configuration changes", str(changes)))
    return found


def curve_of(value: AllanCurve | None) -> dict[float, float]:
    """An Allan curve as ``{window: deviation}``."""
    if value is None:
        return {}
    return dict(
        zip(
            (float(x) for x in value.column("tau_s")),
            (float(y) for y in value.column("adev")),
            strict=True,
        )
    )


def long_slope(curve: dict[float, float]) -> float:
    """The log-log slope from 30 s up (positive: rising)."""
    return loglog_slope({k: v for k, v in curve.items() if k >= 30})


def reading(slope: float) -> str:
    """What the slope says, in words that follow it.

    A fixed caption once said "averaging buys nothing" under a rising curve:
    a caption that does not follow the data is worse than none.
    """
    if slope < -0.30:
        return "averaging helps: this is electronics noise"
    if slope < -0.10:
        return "averaging helps only partly"
    if slope < 0.10:
        return "flat: averaging buys nothing"
    return "rising: averaging makes it worse"


def ar1(n: int, tau: float, rng: np.random.Generator) -> np.ndarray:
    """A first-order autoregressive noise of time constant ``tau`` samples."""
    from scipy.signal import lfilter

    a = np.exp(-1.0 / tau)
    y = np.asarray(lfilter([1.0], [1.0, -a], rng.normal(0, 1, n)))
    return y / np.std(y)


def synthetics(
    duration_s: float = 2.5 * 3600, fs: float = 5.0, seed: int = 3
) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Three noises of known nature, as October drew them."""
    rng = np.random.default_rng(seed)
    n = int(duration_s * fs)
    t = np.arange(n) / fs
    flicker = np.zeros(n)
    for tau in (2, 10, 50, 250, 1250, 6250):
        flicker += ar1(n, tau, rng)
    flicker /= np.std(flicker)
    cases = {
        "White noise": 0.4 * rng.normal(0, 1, n),
        "Flicker (1/f) noise": 0.4 * flicker,
        "Random walk": 0.4 * np.cumsum(rng.normal(0, 0.05, n)),
    }
    return {name: (t, 100.0 + s) for name, s in cases.items()}


def amplitudes(
    specimen: AllanCurve,
    instrument: AllanCurve | None,
    specimen_pulses: Events | None,
    instrument_pulses: Events | None,
    references: list[tuple[str, str]],
) -> list[tuple[str, float, int]]:
    """Panel C's entries: (label, µV, group), smallest first.

    Every entry is the height of a single event, never a deviation: an
    earlier version mixed peak-to-peak amplitudes, thresholds and event
    heights on one axis, three different quantities. Groups: 0 the limits
    of detection, 1 the specimen's pulses, 2 references.
    """
    rows: list[tuple[str, float, int]] = []
    if instrument_pulses is not None:
        size = np.abs(instrument_pulses.column("amplitude_uv").astype(float))
        if len(size):
            hours = instrument_pulses.meta.get("hours")
            name = instrument_pulses.label or (instrument.label if instrument else "")
            span = f" in {float(hours):.0f} h" if hours else ""
            rows.append(
                (f"{name or 'Instrument'}, largest pulse{span}", float(size.max()), 0)
            )
    if specimen_pulses is not None:
        name = specimen_pulses.label or specimen.label or "Specimen"
        if specimen_pulses.threshold_uv is not None:
            rows.append(
                (f"{name}, detection threshold", specimen_pulses.threshold_uv, 0)
            )
        size = np.abs(specimen_pulses.column("amplitude_uv").astype(float))
        if len(size):
            rows.append((f"{name}, median pulse", float(np.median(size)), 1))
            rows.append((f"{name}, largest pulse", float(size.max()), 1))
    for label, value in references:
        try:
            rows.append((label, float(value), 2))
        except ValueError:
            continue
    return sorted(rows, key=lambda r: r[1])


def panel_measurement(
    ax: Any, curves: list[tuple[str, dict[float, float], str]], family: str
) -> None:
    """Panel A."""
    for name, curve, colour in curves:
        x = np.array(sorted(curve))
        y = np.array([curve[k] for k in x])
        ax.plot(x, y, color=colour, lw=2.0, zorder=3, solid_capstyle="round")
        ax.plot(x, y, "o", color=colour, ms=7, mec=PAPER, mew=1.6, zorder=4)
        ax.annotate(
            name,
            xy=(x[0], y[0]),
            xytext=(0, 11),
            textcoords="offset points",
            ha="left",
            va="bottom",
            fontsize=8.5,
            color=INK_2,
            fontweight="medium",
        )
    name, curve, _ = curves[0]
    x = np.array(sorted(curve))
    y = np.array([curve[k] for k in x])
    reference_line(ax, x[0], y[0] * 0.70, 0.5, "white noise, $W^{-1/2}$", dx=6)
    flat = [v for k, v in curve.items() if k >= 30]
    if flat:
        reference_line(
            ax, 30.0, float(np.median(flat)) * 1.13, 0.0, "flicker, $W^{0}$", dx=20
        )
    ax.set_yscale("log")
    ax.set_xlabel("Averaging window  $W$  (s)")
    ax.set_ylabel("Standard deviation  (µV)")
    axes_style(ax)
    window_axis(ax, SCALES)
    log_limits(ax, [v for _, c, _ in curves for v in c.values()], top_margin=3.0)
    slope = long_slope(curve)
    note = f"{name}, slope from 30 s onwards: $W^{{{slope:+.2f}}}$ — {reading(slope)}"
    instrument = next((c for _, c, colour in curves[1:] if colour == ORANGE), None)
    if instrument:
        common = sorted(set(curve) & set(instrument))
        if common:
            longest = max(common)
            note += (
                f"\nAt {longest:.0f} s {name} sits "
                f"{curve[longest] / instrument[longest]:.0f}\u00d7 above the "
                "instrument."
            )
    title_and_note(ax, "A   Measured noise against averaging window", note, family)


def panel_proof(ax: Any, curves: dict[str, dict[float, float]], family: str) -> None:
    """Panel B: the method on noises of known nature."""
    slopes = {name: loglog_slope(c) for name, c in curves.items()}
    recovered = all(abs(slopes[n] - EXPECTED[n]) <= 0.15 for n in curves)
    title_and_note(
        ax,
        "B   The same measurement on three known noise types",
        "Expected $-0.50$ / $0.00$ / $+0.50$: "
        + ("all three recovered." if recovered else "NOT all recovered."),
        family,
    )
    colours = {"Flicker (1/f) noise": BLUE, "White noise": TEAL, "Random walk": ORANGE}
    for name, curve in curves.items():
        x = np.array(sorted(curve))
        y = np.array([curve[k] for k in x])
        colour = colours[name]
        ax.plot(x, y, color=colour, lw=2.0, zorder=3, solid_capstyle="round")
        ax.plot(x, y, "o", color=colour, ms=5.5, mec=PAPER, mew=1.4, zorder=4)
        ax.annotate(
            f"{name}   $W^{{{slopes[name]:+.2f}}}$",
            xy=(x[-1], y[-1]),
            xytext=(6, 0),
            textcoords="offset points",
            va="center",
            fontsize=8.5,
            color=INK_2,
            fontweight="medium",
        )
    ax.set_yscale("log")
    ax.set_xlabel("Averaging window  $W$  (s)")
    ax.set_ylabel("Standard deviation  (µV)")
    axes_style(ax)
    window_axis(ax, SCALES, right=5200)
    log_limits(ax, [v for c in curves.values() for v in c.values()])


def panel_amplitudes(
    ax: Any,
    rows: list[tuple[str, float, int]],
    interest: tuple[float, float] | None,
    family: str,
) -> None:
    """Panel C: floors against the events looked for, on one axis."""
    from matplotlib.lines import Line2D
    from matplotlib.ticker import FixedLocator, NullFormatter

    if not rows:
        no_data(
            ax,
            "C   Noise floors against the signal being looked for",
            "No pulses or references linked.",
            family,
        )
        return
    title_and_note(
        ax,
        "C   Noise floors against the signal being looked for",
        "Every entry is the height of a single event.",
        family,
    )
    colours = {0: BLUE, 1: TEAL, 2: ORANGE}
    positions = np.arange(len(rows))[::-1]
    if interest is not None:
        ax.axvspan(*interest, color=TEAL, alpha=0.08, zorder=0, lw=0)
        ax.annotate(
            "amplitude range of interest",
            xy=(np.sqrt(interest[0] * interest[1]), len(rows) - 0.45),
            ha="center",
            va="top",
            fontsize=8.5,
            color=INK_2,
            fontweight="medium",
        )
    # the gap between the instrument's largest pulse and the threshold is
    # the panel's result: drawn between the two rows, not over either
    for k in range(len(rows) - 1):
        lower, upper = rows[k], rows[k + 1]
        if (
            lower[2] == 0
            and upper[2] == 0
            and "largest" in lower[0]
            and "threshold" in upper[0]
        ):
            y = positions[k] - 0.5
            ax.annotate(
                "",
                xy=(upper[1], y),
                xytext=(lower[1], y),
                arrowprops={
                    "arrowstyle": "<->",
                    "color": INK_3,
                    "lw": 0.9,
                    "shrinkA": 2,
                    "shrinkB": 2,
                },
            )
            ax.annotate(
                "nothing in between",
                xy=(np.sqrt(lower[1] * upper[1]), y),
                xytext=(0, 5),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=8.5,
                color=INK_3,
            )
    for y, (_, value, group) in zip(positions, rows, strict=True):
        ax.plot(
            [value], [y], "o", color=colours[group], ms=9, mec=PAPER, mew=1.8, zorder=4
        )
        text = f"{value:,.0f} µV" if value >= 10 else f"{value:.2f} µV"
        ax.annotate(
            text,
            xy=(value, y),
            xytext=(13, 0),
            textcoords="offset points",
            ha="left",
            va="center",
            fontsize=9.5,
            color=INK,
            fontweight="semibold",
        )
    values = [v for _, v, _ in rows]
    low = 10 ** np.floor(np.log10(min(values) / 3))
    high = 10 ** np.ceil(np.log10(max(values) * 4))
    ax.set_xscale("log")
    ax.set_xlim(low, high)
    ax.set_ylim(-0.6, len(rows) - 0.25)
    ax.set_yticks(positions)
    ax.set_yticklabels([n for n, _, _ in rows], fontsize=9.3, color=INK_2)
    ax.set_xlabel("Amplitude  (µV, logarithmic)")
    axes_style(ax, y_axis=False)
    ax.spines["left"].set_visible(False)
    decades = [10.0**k for k in range(int(np.log10(low)), int(np.log10(high)) + 1)]
    ax.xaxis.set_major_locator(FixedLocator(decades))
    ax.set_xticklabels([f"{d:g}" for d in decades])
    ax.xaxis.set_minor_formatter(NullFormatter())
    ax.grid(False, axis="y")
    groups = sorted({g for _, _, g in rows})
    names = {0: "Limits of detection", 1: "Pulses of the specimen", 2: "References"}
    ax.legend(
        handles=[
            Line2D(
                [],
                [],
                marker="o",
                ls="",
                color=colours[g],
                ms=8,
                mec=PAPER,
                mew=1.4,
                label=names[g],
            )
            for g in groups
        ],
        loc="upper right",
        fontsize=9,
        handletextpad=0.4,
        labelcolor=INK_2,
        borderpad=0.8,
    )


def panel_instrument(ax: Any, lines: list[tuple[str, str]], family: str) -> None:
    """Panel D: what the instrument is, and what was measured on it."""
    from matplotlib.lines import Line2D

    ax.set_title(
        "D   The instrument",
        loc="left",
        fontsize=11.5,
        fontweight="semibold",
        fontfamily=family,
        color=INK,
        pad=14,
    )
    ax.axis("off")
    step = 0.058
    y = 0.96
    for label, value in lines:
        if not label:
            y -= step * 0.45
            continue
        ax.annotate(
            label,
            xy=(0.0, y),
            xycoords="axes fraction",
            fontsize=9.5,
            color=INK_2,
            va="center",
        )
        ax.annotate(
            value,
            xy=(1.0, y),
            xycoords="axes fraction",
            fontsize=9.5,
            color=INK,
            va="center",
            ha="right",
            fontweight="semibold",
        )
        ax.add_line(
            Line2D(
                [0.0, 1.0],
                [y - step / 2, y - step / 2],
                transform=ax.transAxes,
                color=GRID,
                lw=0.7,
                zorder=0,
            )
        )
        y -= step


def subtitle(
    name: str, curve: dict[float, float], instrument: dict[float, float]
) -> str:
    """The sentence under the title says what the data say."""
    own = long_slope(curve)
    if not instrument:
        return f"{name}: noise against averaging window, $W^{{{own:+.2f}}}$ from 30 s."
    other = long_slope(instrument)
    common = sorted(set(curve) & set(instrument))
    ratio = curve[max(common)] / instrument[max(common)] if common else float("nan")
    if other < -0.30 and own > -0.30:
        return (
            "With the input shorted the instrument is white-noise limited "
            f"($W^{{{other:+.2f}}}$). {name} is not ({own:+.2f}), and sits "
            f"{ratio:.0f}\u00d7 higher: the correlated part does not come from the "
            "electronics."
        )
    return (
        f"Shorted input $W^{{{other:+.2f}}}$, {name} $W^{{{own:+.2f}}}$, a factor "
        f"{ratio:.0f} apart at the longest window."
    )


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Draw the four panels."""
    specimen: AllanCurve = inputs["specimen"]
    instrument: AllanCurve | None = inputs.get("instrument")
    substrate: AllanCurve | None = inputs.get("substrate")
    name = specimen.label or "Specimen"
    shown = [(name, specimen, BLUE)]
    if instrument is not None:
        shown.append((instrument.label or "Shorted input", instrument, ORANGE))
    if substrate is not None:
        shown.append((substrate.label or "Electrodes", substrate, TEAL))
    curves = [(label, curve_of(value), colour) for label, value, colour in shown]
    own = curves[0][1]
    shorted = curves[1][1] if instrument is not None else {}

    ctx.progress(0.2, "the method on known noises")
    proof = {n: noise_curve(t, s) for n, (t, s) in synthetics().items()}
    rows = amplitudes(
        specimen,
        instrument,
        inputs.get("specimen_pulses"),
        inputs.get("instrument_pulses"),
        pairs(params["references"]),
    )
    bounds = str(params["band_of_interest_uv"]).replace(";", ",").split(",")
    interest = None
    if len(bounds) == 2 and all(b.strip() for b in bounds):
        interest = (float(bounds[0]), float(bounds[1]))

    measured: list[tuple[str, str]] = []
    for (label, value, _), (_, curve, _) in list(zip(shown, curves, strict=True))[:2]:
        if value.meta.get("hours"):
            measured.append(
                (f"{label} recording", f"{float(value.meta['hours']):.1f} h")
            )
        measured.append((f"Allan slope, {label}", f"$W^{{{long_slope(curve):+.2f}}}$"))
    common = sorted(set(own) & set(shorted))
    if common:
        longest = max(common)
        measured.append(
            (
                f"{name} over instrument, {longest:.0f} s",
                f"{own[longest] / shorted[longest]:.0f}\u00d7",
            )
        )
    lines = pairs(params["instrument_lines"]) or instrument_pairs(
        specimen.meta.get("instrument")
    )
    lines += ([("", "")] if lines and measured else []) + measured
    spans = [
        f"{label} over {float(value.meta['hours']):.1f} h"
        for label, value, _ in shown
        if value.meta.get("hours")
    ]
    note = ("Panel A: " + ", ".join(spans) + ".") if spans else ""

    ctx.progress(0.6, "drawing")
    with drawing(16.0, 10.4) as (figure, family):
        from matplotlib.gridspec import GridSpec

        grid = GridSpec(
            3,
            2,
            figure=figure,
            height_ratios=[0.13, 1.0, 1.0],
            hspace=0.42,
            wspace=0.26,
            left=0.055,
            right=0.965,
            top=0.95,
            bottom=0.115,
        )
        header(figure, "Noise characterisation", subtitle(name, own, shorted), family)
        panel_measurement(figure.add_subplot(grid[1, 0]), curves, family)
        panel_proof(figure.add_subplot(grid[1, 1]), proof, family)
        panel_amplitudes(figure.add_subplot(grid[2, 0]), rows, interest, family)
        panel_instrument(figure.add_subplot(grid[2, 1]), lines, family)
        footer(figure, note, provenance(*(value.meta for _, value, _ in shown)))
        result = save(
            figure, ctx, "noise_figure", "Noise characterisation", params["dpi"]
        )
    ctx.log(f"noise figure of {name} drawn")
    others = [label for label, _, _ in shown[1:]]
    ctx.headline(
        f"Figure of the noise of {name}"
        + (f", with {plain.listing(others)} for comparison" if others else "")
    )
    return {"figure": result}


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """A flicker-like specimen over a white instrument, with pulses."""
    specimen = AllanCurve.of(
        {
            "tau_s": list(SCALES),
            "adev": [0.62, 0.55, 0.52, 0.53, 0.56, 0.6, 0.63, 0.68],
        },
        label="specimen",
        hours=10.2,
    )
    instrument = AllanCurve.of(
        {"tau_s": list(SCALES), "adev": [0.012 * (s / 5) ** -0.5 for s in SCALES]},
        label="shorted input",
        hours=10.1,
    )
    rng = np.random.default_rng(1)
    pulses = Events.of(
        {
            "t_start": np.arange(18.0),
            "t_end": np.arange(18.0),
            "amplitude_uv": rng.uniform(5, 100, 18),
        },
        label="specimen",
        threshold_uv=4.75,
        hours=10.2,
    )
    small = Events.of(
        {
            "t_start": np.arange(40.0),
            "t_end": np.arange(40.0),
            "amplitude_uv": rng.uniform(0.2, 0.6, 40),
        },
        label="shorted input",
        threshold_uv=0.19,
        hours=10.1,
    )
    inputs = {
        "specimen": specimen,
        "instrument": instrument,
        "specimen_pulses": pulses,
        "instrument_pulses": small,
    }
    lines = "Converter = ADS1262; Gain = 16\u00d7"
    return inputs, {"dpi": 60, "instrument_lines": lines}
