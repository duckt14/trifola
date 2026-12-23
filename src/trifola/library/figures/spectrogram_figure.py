# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Spectrogram figure: does the activity come in bouts?

- **A**, the specimen's spectrogram: time across, frequency up, and colour
  for how far each frequency is from *its own* usual level. Power falls by
  five orders of magnitude from low to high frequencies, so on a common
  scale only the bottom row would show: each row is divided by its median
  over time, on a diverging scale centred on one ("above or below the
  norm").
- **B**, the trace, aligned underneath, to read the two together.
- **C**, the amplitude in three bands (equal thirds of the logarithmic
  frequency range, so none is ever empty), through the recording.
- **D**, the control's spectrogram with the *same* colour scale. A colour
  map always shows something: on pure noise there are patches too, and the
  eye reads them as structure. Without the control beside it, drawn the
  same way, there is no telling whether the bouts are real: the control is
  this figure's power check. Link the strictest control there is
  (electrodes in an inert substrate exclude the cables too, a shorted input
  only the electronics).

The sentence under the title reads the row-by-row comparison of the two
maps: the whole spectrum moving together, one timescale, or nothing noise
does not explain.
"""

from typing import Any

import numpy as np

from trifola_sdk import Context, Recording, Table
from trifola_sdk.methods import (
    band_amplitudes,
    compare_rows,
    normalise_rows,
    read_comparison,
)
from trifola_sdk.series import recording_from_arrays

from ._style import (
    BLUE,
    INK,
    INK_2,
    INK_3,
    ORANGE,
    axes_style,
    centred,
    check_envelope,
    drawing,
    envelope,
    log_limits,
    provenance,
    save,
    title_and_note,
)

NODE = {
    "id": "trifola.figures.spectrogram_figure",
    "name": "Spectrogram figure",
    "category": "Figures",
    "summary": {
        "does": (
            "Draws a spectrogram under its signal, and against a control's if linked."
        ),
        "when": "To see whether the activity comes in bouts.",
        "gives": "A figure of the spectrogram.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "recording": {
            "type": "Recording",
            "label": "Specimen",
            "description": "The specimen's recording, drawn above its spectrogram.",
        },
        "map": {
            "type": "Table",
            "label": "Its spectrogram (Spectrogram)",
            "description": "Its spectrogram, from Spectrogram.",
        },
        "control_map": {
            "type": "Table",
            "optional": True,
            "label": "Spectrogram of the control",
            "description": "A control's spectrogram, to tell bouts from noise.",
        },
    },
    "outputs": {"figure": {"type": "Figure", "label": "Figure"}},
    "params": {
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

COLOURS = "RdBu_r"
EXTREME = 8.0
"""How many times above or below its median a cell saturates the colour."""


def matrix(table: Table) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Frequencies, times and the density (frequencies x times) of a map table."""
    t = table.data.column("t_s").to_numpy().astype(float)
    f = table.data.column("frequency_hz").to_numpy().astype(float)
    d = table.data.column("density").to_numpy().astype(float)
    freqs = np.unique(f)
    times = np.unique(t)
    density = np.full((len(freqs), len(times)), np.nan)
    density[np.searchsorted(freqs, f), np.searchsorted(times, t)] = d
    return freqs, times, density


def phrase(kind: str, comparison: dict[str, Any], name: str, control: str) -> str:
    """The comparison of the two maps, in words."""
    m, mx, fr = comparison["median"], comparison["maximum"], comparison["frequency"]
    if kind == "general":
        return (
            f"the whole spectrum rises and falls together (median {m:.2f}\u00d7): what "
            "changes through the recording is the overall level of activity, not "
            "one rhythm"
        )
    if kind == "scale":
        return (
            f"around {fr * 1000:.1f} mHz — about {1 / (fr * 60):.0f} minutes — "
            f"{name} swings {mx:.1f} times more than {control}: the bouts are "
            "real and they have a timescale"
        )
    return (
        f"at every frequency the map of {name} swings about as much as that of "
        f"{control} (at most {mx:.1f}\u00d7): on this evidence the patches are what "
        "noise looks like, not bouts of activity"
    )


def contrast(ratio: np.ndarray) -> float:
    """Median over rows of each row's 90th-percentile departure (log2)."""
    from trifola_sdk.methods import row_contrast

    v = row_contrast(ratio)
    v = v[np.isfinite(v)]
    return float(np.median(v)) if len(v) else float("nan")


def draw_map(
    ax: Any,
    f: np.ndarray,
    t: np.ndarray,
    ratio: np.ndarray,
    title: str,
    family: str,
    show_x: bool = True,
) -> Any:
    """A spectrogram, each row against its own median."""
    from matplotlib.colors import LogNorm

    ax.set_title(
        title,
        loc="left",
        fontsize=11,
        fontweight="semibold",
        fontfamily=family,
        color=INK,
        pad=10,
    )
    mesh = ax.pcolormesh(
        t / 3600.0,
        f,
        ratio,
        cmap=COLOURS,
        shading="auto",
        norm=LogNorm(vmin=1.0 / EXTREME, vmax=EXTREME),
    )
    ax.set_yscale("log")
    ax.set_ylabel("Frequency  (Hz)")
    if show_x:
        ax.set_xlabel("Time  (hours)")
    else:
        ax.set_xticklabels([])
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.tick_params(length=3, width=0.8)
    return mesh


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Draw the four panels."""
    from matplotlib.ticker import FixedLocator

    recording: Recording = inputs["recording"]
    name = recording.label or inputs["map"].label or "Specimen"
    f, t, density = matrix(inputs["map"])
    ratio = normalise_rows(density)
    bands = band_amplitudes(f, density)
    control: Table | None = inputs.get("control_map")
    control_name = (control.label if control is not None else "") or "the control"
    window = inputs["map"].meta.get("window_s")
    if control is not None:
        fc, tc, dc = matrix(control)
        ratio_c = normalise_rows(dc)
        comparison = compare_rows(f, ratio, fc, ratio_c)
        kind = read_comparison(comparison)
        sentence = (
            phrase(kind, comparison, name, control_name)
            if np.isfinite(comparison["maximum"])
            else f"{name}, with {control_name}"
        )
        subtitle = sentence[0].upper() + sentence[1:] + "."
        ctx.log(f"{name} against {control_name}: {kind}")
    else:
        subtitle = (
            f"{name}: nine tenths of the map sits within a factor "
            f"{2 ** contrast(ratio):.1f} of each frequency's usual level."
        )
    t_rec, v_rec = recording.arrays()
    with drawing(16.0, 11.2) as (figure, family):
        from matplotlib.gridspec import GridSpec

        grid = GridSpec(
            4,
            2,
            figure=figure,
            height_ratios=[0.12, 1.0, 0.62, 1.0],
            hspace=0.55,
            wspace=0.24,
            left=0.055,
            right=0.95,
            top=0.955,
            bottom=0.075,
        )
        figure.text(
            0.055,
            0.982,
            "Does the activity come in bouts?",
            fontsize=20,
            fontweight="semibold",
            fontfamily=family,
            color=INK,
            va="top",
        )
        figure.text(0.055, 0.945, subtitle, fontsize=12, color=INK_2, va="top")

        ax_a = figure.add_subplot(grid[1, :])
        mesh = draw_map(
            ax_a,
            f,
            t,
            ratio,
            f"A   {name}: each frequency against its own usual level",
            family,
            show_x=False,
        )
        bar = figure.colorbar(
            mesh,
            ax=ax_a,
            pad=0.012,
            aspect=18,
            ticks=FixedLocator([1 / 8, 1 / 4, 1 / 2, 1, 2, 4, 8]),
        )
        bar.ax.set_yticklabels(["1/8", "1/4", "1/2", "1", "2", "4", "8"])
        bar.set_label(
            "Power relative to that frequency's median", fontsize=9, color=INK_2
        )
        bar.outline.set_visible(False)
        bar.ax.minorticks_off()

        ax_b = figure.add_subplot(grid[2, :])
        title_and_note(
            ax_b, "B   The trace, on the same time axis", "", family, fontsize=11
        )
        s = centred(v_rec)
        tb, low, high = envelope((t_rec - t_rec[0]) / 3600.0, s)
        check_envelope(ctx, name, s, low, high)
        ax_b.fill_between(
            tb, low, high, color=BLUE, lw=1.2, edgecolor=BLUE, alpha=0.9, zorder=3
        )
        ax_b.set_xlabel("Time  (hours)")
        ax_b.set_ylabel("Potential  (µV)")
        axes_style(ax_b)
        ax_b.set_xlim(ax_a.get_xlim())

        ax_c = figure.add_subplot(grid[3, 0])
        title_and_note(
            ax_c,
            "C   Amplitude in three bands, through the recording",
            "",
            family,
            fontsize=11,
            space=17,
        )
        every: list[float] = []
        for (band, series), colour in zip(
            bands.items(), (BLUE, ORANGE, INK_3), strict=False
        ):
            ax_c.plot(t / 3600.0, series, color=colour, lw=1.6, zorder=3, label=band)
            every += list(series)
        ax_c.legend(
            loc="lower right",
            bbox_to_anchor=(1.0, 1.005),
            ncol=3,
            fontsize=8.5,
            labelcolor=INK_2,
            borderaxespad=0.0,
            handlelength=1.5,
            columnspacing=1.4,
        )
        ax_c.set_yscale("log")
        ax_c.set_xlabel("Time  (hours)")
        ax_c.set_ylabel("Amplitude in band  (µV)")
        axes_style(ax_c)
        log_limits(ax_c, every, margin=1.4)

        if control is not None:
            draw_map(
                figure.add_subplot(grid[3, 1]),
                fc,
                tc,
                ratio_c,
                f"D   {control_name}, same colour scale: what no structure looks like",
                family,
            )
        else:
            ax_d = figure.add_subplot(grid[3, 1])
            title_and_note(
                ax_d,
                "D   The control",
                "No control linked: the patches of panel A cannot be told from noise.",
                family,
                fontsize=11,
            )
            ax_d.axis("off")
        note = (
            (
                f"Spectrogram, {float(window):.0f} s windows. "
                if window
                else "Spectrogram. "
            )
            + "Each frequency row is divided by its own median over time, so colour "
            "shows departure from that frequency's usual level, not absolute power."
        )
        right = provenance(
            recording.meta, *([control.meta] if control is not None else [])
        )
        figure.text(0.055, 0.014, note, fontsize=8.5, color=INK_3)
        figure.text(0.95, 0.014, right, fontsize=8.5, color=INK_3, ha="right")
        result = save(
            figure,
            ctx,
            "spectrogram_figure",
            "Does the activity come in bouts?",
            params["dpi"],
        )
    ctx.log(f"spectrogram figure of {name} drawn")
    if control is None or not np.isfinite(comparison["maximum"]):
        reading = f"Spectrogram figure of {name}"
    elif kind == "general":
        reading = f"Figure: {name}'s whole spectrum rises and falls together"
    elif kind == "scale":
        minutes = 1 / (comparison["frequency"] * 60)
        reading = (
            f"Figure: {name} comes in bouts of about {minutes:.0f} min, "
            f"{comparison['maximum']:.1f} times more than {control_name}"
        )
    else:
        reading = f"Figure: {name}'s patches look like noise, as {control_name}'s do"
    ctx.headline(reading)
    return {"figure": result}


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Six hours with bursts every twenty minutes, and a quiet control."""
    import pandas as pd

    from trifola_sdk.methods import spectrogram

    fs = 5.0
    n = int(6 * 3600 * fs)
    rng = np.random.default_rng(11)
    time = np.arange(n) / fs
    values = rng.normal(0, 1.0, n) * (1 + 2.0 * (np.sin(2 * np.pi * time / 1200) > 0.8))
    quiet = rng.normal(0, 1.0, n)

    def table(v: np.ndarray, label: str) -> Table:
        f, times, d, counts = spectrogram(time, v)
        return Table.of(
            pd.DataFrame(
                {
                    "t_s": np.tile(times, len(f)),
                    "frequency_hz": np.repeat(f, len(times)),
                    "density": d.reshape(-1),
                    "rows_averaged": np.repeat(counts, len(times)),
                }
            ),
            label=label,
            window_s=600.0,
        )

    return {
        "recording": recording_from_arrays(time, values, label="specimen"),
        "map": table(values, "specimen"),
        "control_map": table(quiet, "shorted input"),
    }, {"dpi": 60}
