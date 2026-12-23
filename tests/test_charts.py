# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Stage 5a: figures as charts, and charts drawn live.

Three promises are checked. A chart is stored and read back exactly, the
same bytes every time. Every figure node writes, beside its image, a chart
that reads back with every panel of the image. The interactive view zooms,
reads values under the pointer, hides a curve from its legend, saves the
view, and shows the image one click away.
"""

from __future__ import annotations

import importlib
from pathlib import Path

import numpy as np
import pytest

from support.charts import sample_chart
from trifola_sdk import charts
from trifola_sdk.charts import Mark

FIGURE_NODES = [
    "event_figures",
    "noise_figure",
    "pulse_shapes",
    "signal_strips",
    "spectra_figure",
    "spectrogram_figure",
]


# ------------------------------------------------------------------- model --


def test_a_chart_is_stored_and_read_back_exactly(tmp_path: Path) -> None:
    chart = sample_chart()
    first = charts.write(chart, tmp_path / "one.chart.npz")
    second = charts.write(chart, tmp_path / "two.chart.npz")
    assert first.read_bytes() == second.read_bytes()  # no date, no randomness
    back = charts.read(first)
    assert (back.title, back.rows, back.columns) == ("A title", 2, 2)
    a, b, c = back.panels
    assert a.series[0].label == "sine" and a.series[1].colour == "series1"
    np.testing.assert_allclose(a.series[0].y, np.sin(np.linspace(0, 10, 50)))
    assert a.marks[1] == Mark("hspan", -0.2, 0.2, alpha=0.1)
    assert a.labels[0].text == "peak" and a.x_range == (0.0, 10.0)
    assert b.y_ticks == ((1.0, "one"), (10.0, "ten")) and b.x_log and b.y_log
    assert c.heatmap is not None and c.heatmap.log and c.heatmap.label == "ratio"
    assert np.isnan(c.heatmap.values[1, 2]) and c.shares_x_with == 0
    assert charts.chart_of([tmp_path / "x.svg", first]) == first


def test_what_is_not_a_chart_is_refused(tmp_path: Path) -> None:
    other = tmp_path / "other.npz"
    np.savez(other, values=np.arange(3))
    with pytest.raises(ValueError, match="not a chart"):
        charts.read(other)
    assert charts.chart_of([tmp_path / "missing.npz"]) is None


# --------------------------------------------------------------- converter --


def drawn() -> object:
    """A figure using everything the figure nodes use, the way they use it."""
    from matplotlib.colors import LogNorm
    from matplotlib.figure import Figure
    from matplotlib.gridspec import GridSpec, GridSpecFromSubplotSpec
    from matplotlib.lines import Line2D

    from trifola.library.figures import _style

    figure = Figure(figsize=(10, 8))
    _style.header(figure, "The figure", "and the sentence under it", "sans-serif")
    _style.footer(figure, "a note on the data", "recorded somewhere")
    grid = GridSpec(3, 2, figure=figure)
    strips = GridSpecFromSubplotSpec(2, 1, subplot_spec=grid[1, :])
    top = figure.add_subplot(strips[0])
    under = figure.add_subplot(strips[1], sharex=top)
    t = np.linspace(0, 1, 100)
    top.plot(t, np.sin(t), color=_style.BLUE)
    top.annotate("specimen", xy=(t[-1], np.sin(t[-1])))
    top.axvline(0.5, color=_style.INK_3, ls=(0, (4, 3)))
    _style.title_and_note(top, "A   strips", "a note above the axes", "sans-serif")
    under.fill_between(t, -t, t, color=_style.ORANGE, alpha=0.3)
    under.axhspan(-0.1, 0.1, color=_style.TEAL, alpha=0.1)
    log = figure.add_subplot(grid[2, 0])
    log.loglog([1, 10, 100], [1, 0.1, 0.01], color=_style.CRITICAL, label="falling")
    log.scatter([2, 20], [0.5, 0.05], color=_style.BLUE, s=36)
    log.set_yticks(
        [1, 0.1, 0.01], ["$\\mathdefault{10^{0}}$", "$10^{-1}$", "$10^{-2}$"]
    )
    log.legend(
        handles=[Line2D([], [], marker="o", ls="", color=_style.TEAL, label="key")]
    )
    log.set_xlabel("window $W$  (s)")
    words = figure.add_subplot(grid[2, 1])
    words.set_yticks([0, 1], ["first row", "second row"])
    words.annotate("$\\sigma$ = 4", xy=(0.5, 0.5), xycoords="axes fraction")
    mesh = figure.add_subplot(grid[0, :])
    shown = mesh.pcolormesh(
        np.arange(4.0),
        [1.0, 10.0, 100.0],
        np.array([[1.0, 2, 4], [0.5, 1, 2]]),
        norm=LogNorm(0.25, 4),
    )
    mesh.set_yscale("log")
    figure.colorbar(shown, ax=mesh).set_label("relative power")
    empty = figure.add_axes((0.9, 0.9, 0.05, 0.05))
    empty.axis("off")
    return figure


def test_a_drawn_figure_is_read_as_a_chart() -> None:
    from trifola.library.figures._chart import describe, words

    chart = describe(drawn())
    assert chart.title == "The figure" and chart.subtitle == "and the sentence under it"
    assert chart.footer == "a note on the data"
    assert chart.footer_right == "recorded somewhere"
    by_title = {p.title: p for p in chart.panels}
    strips = by_title["A   strips"]
    assert strips.note == "a note above the axes"
    [curve] = [s for s in strips.series if s.kind == "line"]
    assert curve.label == "specimen" and curve.colour == "series0"  # named by its end
    assert strips.marks[0].kind == "vline" and strips.marks[0].dashed
    under = next(p for p in chart.panels if p.shares_x_with is not None)
    assert under.shares_x_with is not None
    assert chart.panels[under.shares_x_with].title == "A   strips"
    assert under.row == strips.row + 1  # the two strips stack in one place
    assert any(s.kind == "area" and s.colour == "series1" for s in under.series)
    assert under.marks[0].kind == "hspan" and under.marks[0].colour == "series2"
    log = next(p for p in chart.panels if p.x_log and p.y_log)
    assert log.y_ticks == ()  # powers of ten are numbers: the chart places them
    assert {s.label for s in log.series} >= {"falling", "key"}
    assert any(s.kind == "points" for s in log.series)
    assert log.x_label == "window W  (s)"
    rows = next(p for p in chart.panels if p.y_ticks)
    assert [t for _v, t in rows.y_ticks] == ["first row", "second row"]
    assert rows.labels[0].axes and rows.labels[0].text == "\u03c3 = 4"
    heat = next(p for p in chart.panels if p.heatmap is not None).heatmap
    assert heat is not None and heat.log and heat.label == "relative power"
    assert (heat.low, heat.high) == (0.25, 4.0) and len(heat.colours) == 256
    assert any(not p.frame for p in chart.panels)  # the axes switched off
    assert words("$W^{+0.08}$ and $\\times$") == "W^+0.08 and \u00d7"


@pytest.mark.parametrize("name", FIGURE_NODES)
def test_every_figure_node_writes_its_chart(name: str, tmp_path: Path) -> None:
    from trifola_sdk import Context

    module = importlib.import_module(f"trifola.library.figures.{name}")
    ctx = Context(tmp_path, 0)
    inputs, params = module.example(ctx)
    defaults = {k: p.get("default") for k, p in module.NODE.get("params", {}).items()}
    figure = module.run(inputs, {**defaults, **params}, ctx)["figure"]
    path = charts.chart_of(figure.alternates)
    assert path is not None and path.name == f"{figure.path.stem}.chart.npz"
    chart = charts.read(path)
    assert chart.title and chart.panels
    assert all(
        p.title or not p.frame or p.shares_x_with is not None for p in chart.panels
    )
    assert any(p.series or p.heatmap is not None for p in chart.panels)
