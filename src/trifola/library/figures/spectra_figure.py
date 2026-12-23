# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Spectra and stability: the same measurement seen in frequency, and in time.

- **A**, amplitude spectral density of the recordings. It is the same
  information as the Allan curve seen from the other side, which is why
  the comparison is worth making: if the slope read in frequency and the
  one read in time disagree, one of the two measurements is wrong. The
  spectrum also shows where the specimen rises above the instrument; that
  crossing is sought only below 40% of the Nyquist frequency, because near
  it the anti-aliasing filter brings every curve down and they always
  meet there (an earlier version announced a crossing at exactly Nyquist).
  Density of *amplitude* (µV/√Hz), the unit in which manufacturers state
  noise, so the figure can be checked against a datasheet.
- **B**, the Allan slope hour by hour, with a band twice the scatter the
  estimate shows by itself on a stationary synthetic of the same length:
  hours inside the band show no change of state, hours outside do (with a
  band of one scatter a third of the points fall out by chance alone).
- **C**, the level hour by hour: does the preparation hold steady?
- **D**, how far the specimen sits above the instrument, scale by scale.

Link the *Hourly stationarity* table for B and C, and the two Allan curves
for D; a panel without its data says so.
"""

from typing import Any

import numpy as np

from trifola_sdk import AllanCurve, Context, Spectrum, Table
from trifola_sdk import wording as plain
from trifola_sdk.methods import SCALES, spectral_slope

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
    log_limits,
    no_data,
    provenance,
    reference_line,
    save,
    title_and_note,
    window_axis,
)

NODE = {
    "id": "trifola.figures.spectra_figure",
    "name": "Spectra and stability",
    "category": "Figures",
    "summary": {
        "does": "Draws the spectra and their stability hour by hour.",
        "when": "To show the same measurement in frequency and in time.",
        "gives": "A figure of spectra.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "specimen": {
            "type": "Spectrum",
            "label": "Spectrum of the specimen",
            "description": "The specimen's spectrum, from Spectral density.",
        },
        "instrument": {
            "type": "Spectrum",
            "optional": True,
            "label": "Spectrum of the instrument (shorted input)",
            "description": "The shorted input's spectrum, for comparison.",
        },
        "substrate": {
            "type": "Spectrum",
            "optional": True,
            "label": "Spectrum of electrodes in an inert substrate",
            "description": "The inert substrate's spectrum, for comparison.",
        },
        "hours": {
            "type": "Table",
            "optional": True,
            "label": "Hour by hour (Hourly stationarity)",
            "description": (
                "Hour by hour, from Hourly stationarity, to show the stability in time."
            ),
        },
        "specimen_curve": {
            "type": "AllanCurve",
            "optional": True,
            "label": "Allan curve of the specimen",
            "description": "The specimen's Allan curve, drawn beside the spectra.",
        },
        "instrument_curve": {
            "type": "AllanCurve",
            "optional": True,
            "label": "Allan curve of the instrument",
            "description": "The instrument's Allan curve, drawn beside the spectra.",
        },
    },
    "outputs": {"figure": {"type": "Figure", "label": "Figure"}},
    "params": {
        "reference_slope": {
            "type": "float",
            "default": None,
            "label": "A slope to compare with (panel B)",
            "description": "A slope to draw for comparison; empty: none.",
        },
        "reference_label": {
            "type": "str",
            "default": "an earlier recording",
            "label": "What that slope is",
            "description": "What that slope is, as the legend says it.",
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


def spectrum_of(value: Spectrum) -> tuple[np.ndarray, np.ndarray]:
    """Frequencies and amplitude densities."""
    f = value.column("frequency_hz").astype(float)
    if "asd" in value.data.column_names:
        return f, value.column("asd").astype(float)
    return f, np.sqrt(value.column("psd").astype(float))


def slope_of(value: Spectrum) -> float:
    """The spectral slope its node measured, or measured here the same way."""
    if value.meta.get("slope") is not None:
        return float(value.meta["slope"])
    return spectral_slope(*spectrum_of(value))


def panel_spectra(
    ax: Any,
    spectra: list[tuple[str, np.ndarray, np.ndarray, str]],
    family: str,
) -> None:
    """Panel A."""
    every: list[float] = []
    for name, f, asd, colour in spectra:
        ax.plot(f, asd, color=colour, lw=1.4, zorder=3, label=name)
        every += list(asd)
    height_pt = ax.get_position().height * ax.figure.get_figheight() * 72.0
    line = 13.0 / max(height_pt, 1.0)
    ax.legend(
        loc="lower left",
        bbox_to_anchor=(0.0, 1.012 + line),
        ncol=len(spectra),
        fontsize=8.5,
        labelcolor=INK_2,
        frameon=False,
        borderaxespad=0.0,
        handlelength=1.5,
        columnspacing=1.6,
    )
    # reference lines in the band that is really empty: above the highest
    # of all curves over the stretch chosen, so they move with the data
    usable = [f for _, f, _, _ in spectra if len(f) > 2]
    if usable:
        f_min = max(float(f[1]) for f in usable)
        f_max = min(float(f[-1]) for f in usable)
        step = 4.0
        l_min, l_max = np.log10(f_min), np.log10(f_max)
        x_end = 10.0 ** (l_min + 0.72 * (l_max - l_min))
        x_start = x_end / step
        top = 0.0
        for _, f, asd, _ in spectra:
            inside = (f >= x_start) & (f <= x_end)
            if inside.any():
                top = max(top, float(np.max(asd[inside])))
        if top > 0:
            base = top * 1.9
            reference_line(
                ax, x_start, base * step**0.5, 0.5, "$1/f$  (flicker)", dx=step
            )
            reference_line(ax, x_start, base * 2.8 * step, 1.0, "$1/f^{2}$", dx=step)
            every.append(base * 2.8 * step)
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("Frequency  (Hz)")
    ax.set_ylabel("Amplitude spectral density  (µV/$\\sqrt{\\mathrm{Hz}}$)")
    axes_style(ax)
    log_limits(ax, every, margin=2.0, top_margin=2.2)
    note = ""
    instrument = next((s for s in spectra[1:] if s[3] == ORANGE), None)
    if instrument is not None:
        name, f1, a1, _ = spectra[0]
        _, f2, a2, _ = instrument
        n = min(len(f1), len(f2))
        useful = f1[:n] < 0.4 * f1[n - 1]
        if useful.sum() > 10:
            ratio = (a1[:n] / a2[:n])[useful]
            fu = f1[:n][useful]
            below = np.flatnonzero(ratio <= 1)
            if len(below):
                ax.axvline(fu[below[0]], color=INK_3, lw=0.9, ls=(0, (2, 3)), zorder=2)
                note = f"The two meet at {fu[below[0]]:.2f} Hz."
            else:
                note = (
                    f"{name} stays above the instrument across the whole "
                    f"measured band ({ratio.min():.0f}\u00d7 at the closest point)."
                )
    title_and_note(ax, "A   Amplitude spectral density", note, family, space=16)


def panel_stability(
    ax: Any,
    hours: Table | None,
    reference: tuple[float, str] | None,
    family: str,
) -> None:
    """Panel B."""
    title = "B   Allan slope, hour by hour"
    if hours is None or hours.data.num_rows == 0:
        no_data(ax, title, "No hour-by-hour table linked.", family)
        return
    x = hours.data.column("hour").to_numpy().astype(float)
    y = hours.data.column("slope").to_numpy().astype(float)
    mean = float(np.mean(y))
    scatter = hours.meta.get("expected_scatter")
    width = (
        2.0 * float(scatter) if scatter is not None and np.isfinite(scatter) else None
    )
    if width:
        ax.axhspan(mean - width, mean + width, color=BLUE, alpha=0.10, lw=0, zorder=1)
    ax.axhline(mean, color=BLUE, lw=1.2, zorder=2)
    ax.plot(x, y, "o", color=BLUE, ms=8, mec=PAPER, mew=1.6, zorder=4)
    if reference is not None:
        value, label = reference
        ax.axhline(value, color=ORANGE, lw=1.2, ls=(0, (4, 3)), zorder=2)
        ax.annotate(
            f"{label}: {value:+.2f}",
            xy=(x[-1], value),
            xytext=(0, -14),
            textcoords="offset points",
            ha="right",
            fontsize=8.5,
            color=ORANGE,
            fontweight="medium",
        )
    outside = int(np.sum(np.abs(y - mean) > (width or np.inf)))
    ax.set_xlabel("Hour of the recording")
    ax.set_ylabel("Allan slope  (exponent)")
    axes_style(ax)
    note = (
        f"Mean {mean:+.2f}, spread {np.std(y):.2f} over {len(y)} hours; "
        f"{outside} of {len(y)} outside the band."
    )
    if width:
        note += (
            f"\nShaded: ±{width:.2f}, twice the scatter a stationary process "
            "shows on its own."
        )
    title_and_note(ax, title, note, family)


def panel_level(ax: Any, hours: Table | None, family: str) -> None:
    """Panel C."""
    title = "C   Level, hour by hour"
    if hours is None or hours.data.num_rows == 0:
        no_data(ax, title, "No hour-by-hour table linked.", family)
        return
    x = hours.data.column("hour").to_numpy().astype(float)
    for key, colour, name in (
        ("level_60", BLUE, "60 s window"),
        ("level_300", ORANGE, "300 s window"),
    ):
        y = hours.data.column(key).to_numpy().astype(float)
        if not np.all(np.isfinite(y)):
            continue
        ax.plot(x, y, color=colour, lw=1.8, zorder=3)
        ax.plot(x, y, "o", color=colour, ms=6, mec=PAPER, mew=1.4, zorder=4)
        ax.annotate(
            name,
            xy=(x[-1], y[-1]),
            xytext=(8, 0),
            textcoords="offset points",
            va="center",
            fontsize=8.5,
            color=INK_2,
            fontweight="medium",
        )
    ax.set_xlabel("Hour of the recording")
    ax.set_ylabel("Standard deviation  (µV)")
    axes_style(ax)
    note = ""
    y60 = hours.data.column("level_60").to_numpy().astype(float)
    if np.all(np.isfinite(y60)) and y60.min() > 0:
        note = (
            "60 s window, busiest hour / quietest hour: "
            f"{y60.max() / y60.min():.1f}\u00d7."
        )
    title_and_note(ax, title, note, family)
    ax.set_xlim(right=x[-1] + 0.18 * (x[-1] - x[0] + 1))


def panel_ratio(
    ax: Any,
    name: str,
    curve: dict[float, float],
    other: dict[float, float],
    family: str,
) -> None:
    """Panel D."""
    title = "D   How far the specimen sits above the instrument"
    common = sorted(set(curve) & set(other))
    if not common:
        no_data(ax, title, "No pair of Allan curves linked.", family)
        return
    title_and_note(
        ax,
        title,
        "The instrument contributes less and less the longer the averaging.",
        family,
    )
    x = np.array(common)
    y = np.array([curve[k] / other[k] for k in common])
    ax.plot(x, y, color=BLUE, lw=2.0, zorder=3, solid_capstyle="round")
    ax.plot(x, y, "o", color=BLUE, ms=7, mec=PAPER, mew=1.6, zorder=4)
    for xi, yi in ((x[0], y[0]), (x[-1], y[-1])):
        ax.annotate(
            f"{yi:.0f}\u00d7",
            xy=(xi, yi),
            xytext=(0, 13),
            textcoords="offset points",
            ha="center",
            fontsize=9.5,
            color=INK,
            fontweight="semibold",
        )
    ax.axhline(1.0, color=INK_3, lw=0.9, ls=(0, (4, 3)), zorder=2)
    ax.annotate(
        "equal",
        xy=(x[0], 1.0),
        xytext=(0, 6),
        textcoords="offset points",
        fontsize=8.5,
        color=INK_3,
    )
    ax.set_yscale("log")
    ax.set_xlabel("Averaging window  $W$  (s)")
    ax.set_ylabel(f"{name} / instrument")
    axes_style(ax)
    window_axis(ax, SCALES)
    log_limits(ax, [*list(y), 1.0], margin=2.0)


def subtitle(name: str, slope: float, hours: Table | None) -> str:
    """What the figure shows, in one sentence that follows the data."""
    sentence = f"The spectrum of {name} falls as $f^{{{slope:+.2f}}}$"
    if hours is not None and hours.data.num_rows:
        y = hours.data.column("slope").to_numpy().astype(float)
        scatter = hours.meta.get("expected_scatter")
        if scatter is not None and np.isfinite(scatter):
            steady = np.std(y) <= 1.5 * float(scatter)
            sentence += (
                ", and the hour-by-hour slope "
                f"({np.mean(y):+.2f} ± {np.std(y):.2f}) is "
                + (
                    "no more scattered than the estimate itself: it holds steady "
                    "through the recording"
                    if steady
                    else "more scattered than the estimate alone explains: it "
                    "changes through the recording"
                )
            )
    return sentence + "."


def curve_of(value: AllanCurve | None) -> dict[float, float]:
    """An Allan curve as ``{window: deviation}``."""
    if value is None:
        return {}
    return dict(
        zip(
            value.column("tau_s").astype(float),
            value.column("adev").astype(float),
            strict=True,
        )
    )


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Draw the four panels."""
    specimen: Spectrum = inputs["specimen"]
    name = specimen.label or "Specimen"
    spectra = [(name, *spectrum_of(specimen), BLUE)]
    for key, colour, fallback in (
        ("instrument", ORANGE, "Shorted input"),
        ("substrate", TEAL, "Electrodes"),
    ):
        value: Spectrum | None = inputs.get(key)
        if value is not None:
            spectra.append((value.label or fallback, *spectrum_of(value), colour))
    hours: Table | None = inputs.get("hours")
    reference = None
    if params.get("reference_slope") is not None:
        reference = (float(params["reference_slope"]), str(params["reference_label"]))
    with drawing(16.0, 10.4) as (figure, family):
        from matplotlib.gridspec import GridSpec

        grid = GridSpec(
            3,
            2,
            figure=figure,
            height_ratios=[0.13, 1.0, 1.0],
            hspace=0.46,
            wspace=0.26,
            left=0.055,
            right=0.965,
            top=0.95,
            bottom=0.095,
        )
        header(
            figure,
            "Spectra and stability",
            subtitle(name, slope_of(specimen), hours),
            family,
        )
        panel_spectra(figure.add_subplot(grid[1, 0]), spectra, family)
        panel_stability(figure.add_subplot(grid[1, 1]), hours, reference, family)
        panel_level(figure.add_subplot(grid[2, 0]), hours, family)
        panel_ratio(
            figure.add_subplot(grid[2, 1]),
            name,
            curve_of(inputs.get("specimen_curve")),
            curve_of(inputs.get("instrument_curve")),
            family,
        )
        footer(
            figure,
            "Spectra by Welch's method. Panel B: the band is the scatter the slope "
            "estimate shows on a stationary synthetic of the same length.",
            provenance(
                specimen.meta,
                *(
                    inputs[k].meta
                    for k in ("instrument", "substrate")
                    if inputs.get(k) is not None
                ),
            ),
            y=0.032,
        )
        result = save(
            figure, ctx, "spectra_figure", "Spectra and stability", params["dpi"]
        )
    ctx.log(f"spectra figure of {name} drawn")
    ctx.headline(
        f"Figure of the spectra of {plain.listing(s[0] for s in spectra)}"
        + (", with their hour-by-hour stability" if hours is not None else "")
    )
    return {"figure": result}


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """A flicker spectrum over a white one, ten hours of hourly slopes."""
    import pandas as pd

    f = np.linspace(0.005, 2.5, 400)
    specimen = Spectrum.of({"frequency_hz": f, "asd": 0.5 * f**-0.5}, label="specimen")
    instrument = Spectrum.of(
        {"frequency_hz": f, "asd": np.full(len(f), 0.02)}, label="shorted input"
    )
    rng = np.random.default_rng(2)
    hours = Table.of(
        pd.DataFrame(
            {
                "hour": np.arange(10) + 0.5,
                "slope": 0.2 + rng.normal(0, 0.1, 10),
                "level_60": 0.5 + rng.normal(0, 0.05, 10),
                "level_300": 0.6 + rng.normal(0, 0.05, 10),
            }
        ),
        label="specimen",
        expected_scatter=0.12,
    )
    return {"specimen": specimen, "instrument": instrument, "hours": hours}, {"dpi": 60}
