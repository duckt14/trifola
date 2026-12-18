# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The look of every MYCELIA figure, as it matured in the October figures.

One module for all figure nodes (design, section 11): a palette checked for
colour blindness, Inter as the typeface (the one bundled with the program),
British English text, a note *above* each panel and never in one of its
corners, a legend for every chart with more than one series, no double
axes. Long traces are reduced only by their envelope.

Figures are drawn with matplotlib's object interface (no ``pyplot``, no
global state between figures) and saved as PNG and SVG with every source of
variation removed (software version, date, random identifiers), so the same
data drawn twice in the same environment give the same bytes.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np

from mycelia_sdk import Context, Figure

# ------------------------------------------------------------- palette --
# The first three slots are the only ones that pass the colour-blindness
# check on every pair: never more than three series in a panel.
BLUE = "#2a78d6"
ORANGE = "#eb6834"
TEAL = "#1baf7a"
CRITICAL = "#d03b3b"

PAPER = "#fcfcfb"
INK = "#0b0b0b"
INK_2 = "#52514e"
INK_3 = "#8a8983"
GRID = "#e6e5e1"

SERIES = (BLUE, ORANGE, TEAL)
"""Colours by position: the case, then the controls."""

FONTS = Path(__file__).resolve().parents[2] / "gui" / "resources" / "fonts"
"""Inter, as bundled with the program; any good sans-serif if missing."""

RC: dict[str, Any] = {
    "font.size": 9.5,
    "text.color": INK,
    "axes.edgecolor": INK_3,
    "axes.labelcolor": INK_2,
    "axes.linewidth": 0.8,
    "xtick.color": INK_2,
    "ytick.color": INK_2,
    "xtick.labelsize": 9,
    "ytick.labelsize": 9,
    "figure.facecolor": PAPER,
    "axes.facecolor": PAPER,
    "savefig.facecolor": PAPER,
    "legend.frameon": False,
    "axes.unicode_minus": True,
    "svg.hashsalt": "mycelia",
    "svg.fonttype": "path",
}


def typeface() -> str:
    """Register the bundled Inter and return the family to use."""
    from matplotlib import font_manager

    if FONTS.is_dir():
        for path in sorted(FONTS.glob("Inter-*.ttf")):
            font_manager.fontManager.addfont(str(path))
    present = {f.name for f in font_manager.fontManager.ttflist}
    for family in ("Inter", "Carlito", "Liberation Sans", "DejaVu Sans"):
        if family in present:
            return family
    return "sans-serif"


@contextmanager
def drawing(width_in: float, height_in: float) -> Iterator[tuple[Any, str]]:
    """A new figure in MYCELIA's style, and the family for titles."""
    import matplotlib
    from matplotlib.figure import Figure as MplFigure

    family = typeface()
    settings: Any = {**RC, "font.family": family}
    with matplotlib.rc_context(settings):
        figure = MplFigure(figsize=(width_in, height_in))
        yield figure, family


def save(figure: Any, ctx: Context, stem: str, title: str, dpi: int) -> Figure:
    """Write the figure as PNG and SVG in the node's work folder, and as a chart.

    Nothing that changes from run to run is written: no software version,
    no date, identifiers from a fixed salt. The chart (Stage 5) is the same
    figure as data, for the program to draw it again, live; if it cannot be
    made, the figure is still saved, as before.
    """
    png = ctx.workdir / f"{stem}.png"
    svg = ctx.workdir / f"{stem}.svg"
    options = {"bbox_inches": "tight", "pad_inches": 0.35}
    figure.savefig(png, dpi=dpi, metadata={"Software": None}, **options)
    figure.savefig(svg, metadata={"Date": None, "Creator": None}, **options)
    width, height = figure.get_size_inches()
    alternates: tuple[Path, ...] = (svg,)
    try:
        from mycelia.library.figures._chart import describe
        from mycelia_sdk import charts

        alternates += (
            charts.write(describe(figure), ctx.workdir / f"{stem}.chart.npz"),
        )
    except Exception as problem:
        ctx.log(f"no interactive chart for {stem}: {problem}", "warning")
    return Figure(png, title, float(width), float(height), dpi, alternates)


# -------------------------------------------------------------- frames --


def header(figure: Any, title: str, subtitle: str, family: str) -> None:
    """The figure's title and the sentence under it, which follows the data."""
    figure.text(
        0.055,
        0.975,
        title,
        fontsize=20,
        fontweight="semibold",
        fontfamily=family,
        color=INK,
        va="top",
    )
    figure.text(0.055, 0.933, subtitle, fontsize=12, color=INK_2, va="top")


def footer(figure: Any, note: str, right: str, y: float = 0.035) -> None:
    """The note on the data at the left, what was recorded at the right."""
    figure.text(0.055, y, note, fontsize=8.5, color=INK_3, va="top", linespacing=1.5)
    figure.text(0.965, y, right, fontsize=8.5, color=INK_3, ha="right", va="top")


def provenance(*metas: dict[str, Any]) -> str:
    """Organism and session of the recordings shown, each said once."""
    parts: list[str] = []
    for meta in metas:
        for key in ("organism", "session"):
            value = str(meta.get(key) or "").strip()
            if value and value not in parts:
                parts.append(value)
    return " · ".join(parts)


def title_and_note(
    ax: Any,
    title: str,
    note: str,
    family: str,
    fontsize: float = 11.5,
    space: float = 0,
) -> None:
    """The panel's title, and under it a line of explanation *outside* the axes.

    Notes used to sit inside the plot, anchored to a corner. A corner empty
    today is full tomorrow: add a third curve, or let the data change scale,
    and the text lands on a line. Above the axes there is nothing to cover,
    ever; the title moves up to make room for the note.
    """
    lines = note.count("\n") + 1 if note else 0
    ax.set_title(
        title,
        loc="left",
        fontsize=fontsize,
        fontweight="semibold",
        fontfamily=family,
        color=INK,
        pad=14 + 13 * lines + space,
    )
    if note:
        ax.annotate(
            note,
            xy=(0.0, 1.012),
            xycoords="axes fraction",
            va="bottom",
            ha="left",
            fontsize=9,
            color=INK_2,
            linespacing=1.45,
        )


def axes_style(ax: Any, y_axis: bool = True) -> None:
    """No top and right frame, a light major grid under the data."""
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.grid(True, which="major", color=GRID, lw=0.7, zorder=0)
    ax.grid(False, which="minor")
    ax.set_axisbelow(True)
    ax.tick_params(length=3, width=0.8)
    if not y_axis:
        ax.tick_params(axis="y", length=0)


def plain(value: float) -> str:
    """A tick label in plain digits, as many as its order of magnitude needs."""
    if value >= 1:
        return f"{value:g}"
    return f"{value:.{int(-np.floor(np.log10(value)))}f}"


def log_limits(
    ax: Any,
    values: Sequence[float],
    margin: float = 1.3,
    top_margin: float | None = None,
) -> None:
    """Vertical limits and ticks fitted to the data, on a logarithmic axis.

    ``top_margin`` leaves more air above the highest curve, for the labels
    that sit on it. Ticks are chosen among 1, 2, 3, 5 per decade, thinned
    until nine at most remain, and written in plain digits.
    """
    from matplotlib.ticker import FixedLocator, NullFormatter

    finite = [v for v in values if np.isfinite(v) and v > 0]
    if not finite:
        return
    low = min(finite) / margin
    high = max(finite) * (top_margin or margin)
    ticks: list[float] = []
    for steps in ((1, 2, 3, 5), (1, 3), (1,)):
        ticks = []
        decade = 10.0 ** np.floor(np.log10(low))
        while decade <= high:
            ticks += [m * decade for m in steps if low <= m * decade <= high]
            decade *= 10
        if len(ticks) <= 9:
            break
    ax.set_ylim(low, high)
    if len(ticks) >= 3:
        ax.yaxis.set_major_locator(FixedLocator(ticks))
        ax.set_yticklabels([plain(v) for v in ticks])
    ax.yaxis.set_minor_formatter(NullFormatter())


def window_axis(ax: Any, scales: Sequence[float], right: float = 900.0) -> None:
    """The averaging-window axis: logarithmic, ticks at the scales measured."""
    from matplotlib.ticker import FixedLocator, NullFormatter

    ax.set_xscale("log")
    ax.xaxis.set_major_locator(FixedLocator(list(scales)))
    ax.set_xticklabels([f"{s:g}" for s in scales])
    ax.xaxis.set_minor_formatter(NullFormatter())
    ax.set_xlim(4.0, right)


def reference_line(
    ax: Any, x0: float, y0: float, exponent: float, label: str, dx: float = 4.0
) -> None:
    """A line of known slope, to read the measured curve against.

    The label goes past the end of the segment, not over it: aligned on the
    end point it stretched back along its own dashed line.
    """
    x = np.array([x0, x0 * dx])
    y = y0 * (x / x0) ** (-exponent)
    ax.plot(x, y, color=INK_3, lw=0.9, ls=(0, (4, 3)), zorder=1)
    if exponent > 0.05:
        ax.annotate(
            label,
            xy=(x[1], y[1]),
            xytext=(5, -3),
            textcoords="offset points",
            va="top",
            ha="left",
            fontsize=8,
            color=INK_3,
        )
    else:
        ax.annotate(
            label,
            xy=(x[1], y[1]),
            xytext=(0, 7),
            textcoords="offset points",
            va="bottom",
            ha="right",
            fontsize=8,
            color=INK_3,
        )


def legend_above(
    ax: Any, handles: Any = None, lines_of_note: int = 0, **kw: Any
) -> None:
    """A legend on a line of its own above the axes, over the panel's note.

    Inside, it landed on the traces, which fill the whole panel; the height
    of a line is taken from the panel's real height, so the spacing holds
    when the figure changes size.
    """
    height_pt = ax.get_position().height * ax.figure.get_figheight() * 72.0
    y = 1.012 + (13.0 * max(lines_of_note, 0) + 5.0) / max(height_pt, 1.0)
    options = {
        "loc": "lower left",
        "bbox_to_anchor": (0.0, y),
        "fontsize": 9,
        "labelcolor": INK_2,
        "frameon": False,
        "borderaxespad": 0.0,
        "handlelength": 1.5,
        "columnspacing": 1.6,
    }
    options.update(kw)
    if handles is None:
        ax.legend(**options)
    else:
        ax.legend(handles=handles, **options)


# ------------------------------------------------------------ envelope --

COLUMNS = 1600
"""Bins of an envelope: about one per pixel column of a printed panel."""


def envelope(
    time: np.ndarray, values: np.ndarray, columns: int = COLUMNS
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Minimum and maximum per bin: no extreme lost.

    183,000 points do not fit in 1,500 pixels, and taking one point in 120
    would erase exactly the short events being looked for. Each bin keeps
    its minimum and its maximum instead: the shape is that of the full plot
    and no extreme is lost. Short traces are returned whole (low and high
    are then the same array).
    """
    n = len(values)
    if n <= columns * 2:
        return time, values, values
    edges = np.linspace(0, n, columns + 1).astype(int)
    t, low, high = [], [], []
    for i in range(columns):
        a, b = edges[i], edges[i + 1]
        if b <= a:
            continue
        piece = values[a:b]
        t.append(time[a])
        low.append(piece.min())
        high.append(piece.max())
    return np.array(t), np.array(low), np.array(high)


def check_envelope(
    ctx: Context, label: str, values: np.ndarray, low: np.ndarray, high: np.ndarray
) -> None:
    """Apply ``decimation.envelope``: the drawn trace keeps both extremes."""
    finite = values[np.isfinite(values)]
    if not len(finite):
        return
    ctx.guard(
        "decimation.envelope",
        bool(np.nanmin(low) == finite.min() and np.nanmax(high) == finite.max()),
        f"{label}: the drawn trace lost an extreme of the data",
    )


def centred(values: np.ndarray) -> np.ndarray:
    """The values without their median level: here the variation matters."""
    return np.asarray(values - np.median(values))


def trace(
    ctx: Context,
    ax: Any,
    time: np.ndarray,
    values: np.ndarray,
    colour: str,
    label: str,
    scale: float = 1.0,
) -> None:
    """A trace: a min-max band if it is long, a line if it is short.

    The band's edge has a width on purpose: a min-max band has zero height
    where the signal is quiet, and with no edge nothing at all was drawn
    there, so the trace vanished exactly in the quiet stretches.
    """
    t, low, high = envelope(time * scale, values)
    check_envelope(ctx, label, values, low, high)
    if low is high:
        ax.plot(t, low, color=colour, lw=1.4, zorder=3)
    else:
        ax.fill_between(
            t, low, high, color=colour, lw=1.2, edgecolor=colour, alpha=0.9, zorder=3
        )


def round_figure(value: float) -> float:
    """The largest round number not above ``value``: 1, 2, 5, 10, 20..."""
    if not np.isfinite(value) or value <= 0:
        return 1.0
    power = 10.0 ** np.floor(np.log10(value))
    for step in (5.0, 2.0, 1.0):
        if step * power <= value:
            return float(step * power)
    return float(power)


def no_data(ax: Any, title: str, why: str, family: str) -> None:
    """A panel with nothing to draw says so, instead of vanishing."""
    title_and_note(ax, title, why, family)
    ax.axis("off")
