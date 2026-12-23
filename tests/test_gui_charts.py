# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

# Clicks change the view behind mypy's back.
# mypy: disable-error-code="unreachable"
"""Stage 5a on screen: the chart drawn live, and the Preview using it.

Headless, as a person would: the pointer passes over a panel, a name in the
legend is clicked, the view is zoomed and brought back, saved, and the image
looked at instead.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QPointF, Qt
from pytestqt.qtbot import QtBot

from support.charts import sample_chart
from trifola.gui.app import create_application
from trifola.gui.charts import ChartView, _log_ticks, number, tone
from trifola.gui.rich import RichView
from trifola.gui.theme import DARK, LIGHT, Mode, ThemeManager
from trifola_sdk import charts


@pytest.fixture
def view(qtbot: QtBot) -> Iterator[ChartView]:
    application = create_application()
    ThemeManager(application, Mode.LIGHT).apply()
    shown = ChartView(LIGHT)
    qtbot.addWidget(shown)
    shown.resize(1100, 800)
    shown.show()
    shown.show_chart(sample_chart(), RichView(LIGHT))
    qtbot.wait(30)
    yield shown


def test_the_chart_is_drawn_panel_by_panel(view: ChartView) -> None:
    assert len(view.panels) == 3
    assert view.title.text() == "A title" and view.subtitle.text() == "what it shows"
    assert view.footer.text() == "a note"
    first, logarithmic, mesh = view.panels
    assert [s.label for s, _item in first.curves] == ["sine", ""]
    assert logarithmic.plot.ctrl.logXCheck.isChecked()  # log axes, as in the figure
    # the panels sharing their time axis zoom together
    assert mesh.plot.vb.linkedView(0) is first.plot.vb
    # the figure's palette in the theme's tones
    assert tone(LIGHT, "series1") == LIGHT.series[1]
    assert (
        tone(DARK, "critical") == DARK.problem and tone(LIGHT, "#123456") == "#123456"
    )


def test_the_pointer_reads_the_values(view: ChartView) -> None:
    first = view.panels[0]
    text = view.readout_text(first, 1.57, 0.0)
    assert "time (s)" in text and "sine" in text and "1" in text
    centre = first.plot.vb.sceneBoundingRect().center()
    view._pointer(centre)
    assert first.cross is not None and first.cross.isVisible()
    assert first.readout is not None and first.readout.isVisible()
    view._pointer(QPointF(-10, -10))  # outside every panel
    assert not first.cross.isVisible()
    assert number(0.000123) == "0.000123" and number(1234.5678) == "1235"
    assert _log_ticks([0.0, np.log10(2), np.log10(3), -2.0], 1, 1) == [
        "1",
        "2",
        "",
        "0.01",
    ]


def test_a_click_on_a_name_in_the_legend_hides_its_curve(
    view: ChartView, qtbot: QtBot
) -> None:
    plot = view.panels[0].plot
    assert plot.legend is not None
    sample, words = plot.legend.items[0]
    curve = view.panels[0].curves[0][1]
    assert curve.isVisible()

    class Click:
        def button(self) -> Qt.MouseButton:
            return Qt.MouseButton.LeftButton

        def accept(self) -> None:
            pass

    words.mouseClickEvent(Click())  # the name, not only the little line
    assert not curve.isVisible()
    assert "sine" not in view.readout_text(view.panels[0], 1.57, 0.0)
    sample.mouseClickEvent(Click())
    assert curve.isVisible()


def test_zoom_and_back(view: ChartView) -> None:
    box = view.panels[0].plot.vb
    box.setRange(xRange=(2.0, 3.0), padding=0)
    assert box.viewRange()[0] == pytest.approx([2.0, 3.0])
    view.reset_view()
    assert box.viewRange()[0] == pytest.approx([0.0, 10.0])
    assert box.viewRange()[1] == pytest.approx([-1.5, 1.5])

    class Twice:
        def double(self) -> bool:
            return True

    box.setRange(xRange=(4.0, 5.0), padding=0)
    view._clicked(Twice())
    assert box.viewRange()[0] == pytest.approx([0.0, 10.0])


def test_the_view_in_sight_is_saved(view: ChartView, tmp_path: Path) -> None:
    png = view.save_view(tmp_path / "view.png")
    svg = view.save_view(tmp_path / "view.svg")
    assert png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert "<svg" in svg.read_text()


def test_the_image_is_one_click_away_and_themes_follow(view: ChartView) -> None:
    assert not view.image_button.isHidden()
    assert view.image_button.text() == "Image"
    view.image_button.click()
    assert view.stack.currentWidget() is view.image
    assert not view.save_button.isEnabled()
    assert view.image_button.text() == "Live chart"  # says the way back
    view.image_button.click()
    assert view.stack.currentWidget() is view.canvas
    assert view.image_button.text() == "Image"
    view.set_theme(DARK)
    assert len(view.panels) == 3 and view.theme is DARK
    view.clear()
    assert view.panels == [] and view.chart is None


def test_the_preview_opens_a_figure_live(qtbot: QtBot, tmp_path: Path) -> None:
    from trifola.gui.patch.preview import Preview
    from trifola.library.figures import spectra_figure
    from trifola_sdk import Context

    application = create_application()
    ThemeManager(application, Mode.LIGHT).apply()
    preview = Preview(LIGHT)
    qtbot.addWidget(preview)
    preview.show()
    ctx = Context(tmp_path, 0)
    inputs, params = spectra_figure.example(ctx)
    declared: dict[str, dict[str, object]] = spectra_figure.NODE["params"]  # type: ignore[assignment]
    defaults = {k: p.get("default") for k, p in declared.items()}
    figure = spectra_figure.run(inputs, {**defaults, **params}, ctx)["figure"]
    preview.show_value(figure)
    assert preview.pages.currentWidget() is preview.figure_chart
    assert len(preview.figure_chart.panels) == 4
    assert preview.figure_chart.title.text() == "Spectra and stability"
    # a figure without its chart shows its image, as before
    plain = type(figure)(figure.path, figure.title, alternates=())
    preview.show_value(plain)
    assert preview.pages.currentWidget() is preview.text
    assert charts.chart_of(plain.alternates) is None


def test_a_narrow_view_keeps_every_word_off_the_data(qtbot: QtBot) -> None:
    """In the Preview's size: legends above the data, titles wrapped, scales whole."""
    application = create_application()
    ThemeManager(application, Mode.LIGHT).apply()
    narrow = ChartView(LIGHT)
    qtbot.addWidget(narrow)
    narrow.resize(520, 520)
    narrow.show()
    chart = sample_chart()
    long_title = "a title long enough to need two lines in a narrow panel"
    first = replace(chart.panels[0], legend=True, title=long_title)
    narrow.show_chart(replace(chart, panels=(first, *chart.panels[1:])))
    qtbot.wait(50)
    plot = narrow.panels[0].plot
    assert plot.legend is not None
    assert (
        plot.legend.sceneBoundingRect().bottom()
        <= plot.vb.sceneBoundingRect().top() + 1
    )
    title = plot.titleLabel
    assert title.sceneBoundingRect().bottom() <= plot.vb.sceneBoundingRect().top() + 1
    assert title.item.document().lineCount() >= 2 or title.item.textWidth() > 0
    # nothing is pushed out of sight: the whole layout fits the view
    assert narrow.canvas.ci.sceneBoundingRect().width() <= narrow.canvas.width() + 1
