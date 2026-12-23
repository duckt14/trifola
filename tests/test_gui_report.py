# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

# Clicks change the view behind mypy's back.
# mypy: disable-error-code="unreachable"
"""Stage 5b: the reports in Results, their figures live.

A report is read as a person reads it: the page scrolls with the wheel even
over a chart, Ctrl and the wheel zoom the chart, the image is one click
away and the button then says the way back. A figure without a chart stays
a picture, and Results shows its reports this way.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from support.charts import sample_chart
from trifola.gui import rich
from trifola.gui.app import create_application
from trifola.gui.report_view import FigureBlock, PageText, ReportView
from trifola.gui.theme import DARK, LIGHT, Mode, ThemeManager
from trifola_sdk import charts


def report(folder: Path, live: bool = True) -> Path:
    """A report folder as the Report node writes it: Markdown and figures."""
    from matplotlib.figure import Figure

    images = folder / "figures"
    images.mkdir(parents=True)
    for stem in ("01_first", "02_second"):
        figure = Figure(figsize=(6, 4))
        figure.add_subplot().plot(np.arange(10.0))
        figure.savefig(images / f"{stem}.png", dpi=60)
    if live:
        charts.write(sample_chart(), images / "01_first.npz")
    text = "\n".join(
        [
            "# A report",
            "",
            "Words before the figures.",
            "",
            "### First",
            "",
            "![First](figures/01_first.png)",
            "",
            "Words between them.",
            "",
            "### Second",
            "",
            "![Second](figures/02_second.png)",
            "",
            "Words at the end.",
        ]
    )
    path = folder / "report.md"
    path.write_text(text)
    return path


def wheel(target: object, ctrl: bool = False) -> None:
    widget = target.viewport()  # type: ignore[attr-defined]
    centre = QPointF(widget.rect().center())
    event = QWheelEvent(
        centre,
        QPointF(widget.mapToGlobal(centre.toPoint())),
        QPoint(0, 0),
        QPoint(0, -240),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.ControlModifier if ctrl else Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    QApplication.sendEvent(widget, event)


def test_a_report_is_cut_where_a_figure_can_be_live(tmp_path: Path) -> None:
    path = report(tmp_path)
    parts = rich.markdown_parts(path.read_text(), LIGHT, tmp_path)
    # words, the live figure, words with the plain figure among them
    assert [isinstance(p, Path) for p in parts] == [False, True, False]
    assert parts[1] == tmp_path / "figures" / "01_first.png"
    assert "Words between them" in str(parts[2]) and "<img" in str(parts[2])
    assert rich.chart_beside(tmp_path / "figures" / "02_second.png") is None
    # the single page of before is unchanged
    assert "<!--LIVE" not in rich.markdown_html(path.read_text(), LIGHT, tmp_path)


@pytest.fixture
def page(qtbot: QtBot, tmp_path: Path) -> ReportView:
    application = create_application()
    ThemeManager(application, Mode.LIGHT).apply()
    view = ReportView(LIGHT)
    qtbot.addWidget(view)
    view.resize(900, 600)
    view.show()
    path = report(tmp_path)
    view.show_parts(rich.markdown_parts(path.read_text(), LIGHT, tmp_path), tmp_path)
    qtbot.wait(60)
    return view


def test_the_page_holds_words_and_a_live_figure(page: ReportView) -> None:
    assert len(page.figures) == 1 and len(page.texts) == 2
    block = page.figures[0]
    assert len(block.view.panels) == 3 and block.view.hint.isVisible()
    words = page.toPlainText()
    assert (
        "Words before" in words and "A title" in words and "Words at the end" in words
    )
    # the figure keeps its shape at the width of the page, and fits in it
    assert block.width() <= page.viewport().width()
    canvas = block.view.canvas
    assert canvas.ci.sceneBoundingRect().width() <= canvas.width() + 1
    # the text grows to its words instead of scrolling inside the page
    assert all(isinstance(t, PageText) and t.height() > 20 for t in page.texts)
    assert page.verticalScrollBar().maximum() > 0


def test_the_wheel_scrolls_the_page_and_ctrl_zooms(page: ReportView) -> None:
    block: FigureBlock = page.figures[0]
    box = block.view.panels[0].plot.vb
    before = box.viewRange()[0]
    page.verticalScrollBar().setValue(0)
    wheel(block.view.canvas)
    assert page.verticalScrollBar().value() > 0  # the page moved
    assert box.viewRange()[0] == pytest.approx(before)  # the chart did not
    wheel(page.texts[0])
    assert page.verticalScrollBar().value() > 0
    block.view.wheel_zooms = True  # as in the Preview: the wheel zooms
    wheel(block.view.canvas, ctrl=False)
    assert box.viewRange()[0] != pytest.approx(before)


def test_the_image_is_one_click_away_in_a_report(page: ReportView) -> None:
    view = page.figures[0].view
    view.image_button.click()
    assert view.stack.currentWidget() is view.image
    assert view.image_button.text() == "Live chart" and not view.hint.isVisible()
    view.image_button.click()
    assert view.image_button.text() == "Image" and view.hint.isVisible()
    page.set_theme(DARK)
    assert view.theme is DARK and page.texts[0].theme is DARK


def test_a_chart_that_cannot_be_read_leaves_the_picture(
    qtbot: QtBot, tmp_path: Path
) -> None:
    path = report(tmp_path)
    (tmp_path / "figures" / "01_first.npz").write_bytes(b"not a chart")
    view = ReportView(LIGHT)
    qtbot.addWidget(view)
    view.show_parts(rich.markdown_parts(path.read_text(), LIGHT, tmp_path), tmp_path)
    assert view.figures == [] and len(view.texts) == 3
    assert "Words between" in view.toPlainText()


def test_results_draw_a_report_live(qtbot: QtBot, tmp_path: Path) -> None:
    from trifola.gui.sections.results import ResultsSection
    from trifola.gui.state import AppState

    application = create_application()
    themes = ThemeManager(application, Mode.LIGHT)
    themes.apply()
    project = tmp_path / "project"
    state = AppState()
    state.create_project(project, "demo")
    folder = project / "results" / "demo_2026-11-30_120000" / "report"
    report(folder)
    shutil.copytree(folder, folder.parent.parent / "plain_2026-11-29_120000" / "report")
    (
        folder.parent.parent
        / "plain_2026-11-29_120000"
        / "report"
        / "figures"
        / "01_first.npz"
    ).unlink()
    section = ResultsSection(state, themes)
    qtbot.addWidget(section)
    section.resize(1200, 700)
    section.show()
    assert section.list.count() == 2
    section.list.setCurrentRow(0)
    left = section.left
    assert isinstance(left, ReportView) and len(left.figures) == 1
    assert "Fixed before TRIFOLA recorded its runs" in left.toPlainText()
    section.list.setCurrentRow(1)  # the older one, fixed without a chart
    assert left.figures == []
    # a page read before is put back as it was, not built again
    section.list.setCurrentRow(0)
    first = left.widget()
    section.list.setCurrentRow(1)
    section.list.setCurrentRow(0)
    assert left.widget() is first and len(left.figures) == 1
    # side by side, both pages live
    section.compare.setChecked(True)
    section.other.setCurrentRow(0)
    assert len(section.right.figures) == 1
