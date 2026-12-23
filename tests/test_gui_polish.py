# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

# Clicks change the project behind mypy's back.
# mypy: disable-error-code="unreachable"
"""Polish R1: pages in the program's style, and Results that know their runs.

Runs headless, in the real window, on reports made by real runs.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")
pytest.importorskip("markdown_it")

from PySide6.QtGui import QColor, QImage
from pytestqt.qtbot import QtBot

from trifola.cli.main import EXIT_OK, main
from trifola.engine import reports
from trifola.gui import pages, rich
from trifola.gui.app import create_application
from trifola.gui.theme import DARK, LIGHT, Mode, ThemeManager
from trifola.gui.window import MainWindow


@pytest.fixture
def window(qtbot: QtBot) -> Iterator[MainWindow]:
    application = create_application()
    themes = ThemeManager(application, Mode.LIGHT)
    themes.apply()
    main_window = MainWindow(themes)
    qtbot.addWidget(main_window)
    main_window.resize(1400, 900)
    main_window.show()
    yield main_window
    main_window.tasks.wait()


def picture(path: Path, width: int, height: int) -> Path:
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor("white"))
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(str(path))
    return path


# ------------------------------------------------------------- renderer --


def test_markdown_takes_the_programs_style(tmp_path: Path) -> None:
    picture(tmp_path / "figures" / "big.png", 3000, 1500)
    text = (
        "# Title\n\n| | |\n|---|---|\n| a | 1 |\n| b | 2 |\n| c | 3 |\n\n"
        "> **Note.** quoted\n\n<details><summary>Node and parameters</summary>\n\n"
        "- `x` = `1`\n\n</details>\n\n![Big](figures/big.png)\n\n![No](nothing.png)\n"
    )
    html = rich.markdown_html(text, LIGHT, tmp_path)
    assert "<thead>" not in html  # an empty header row is dropped
    assert html.count(f'bgcolor="{LIGHT.raised}"') >= 2  # alternate rows, details
    assert f'bgcolor="{LIGHT.accent_tint}"' in html  # the quote as a box
    assert "Node and parameters" in html and "<details>" not in html
    assert "{{W:1800:900}}" in html  # the screen copy, not the 3000 px original
    assert "[No]" in html
    copies = list(rich.image_cache().glob("*_1800x900.png"))
    assert len(copies) == 1
    assert rich.fitted(tmp_path / "figures" / "big.png")[0] == copies[0]


def test_a_view_fits_its_figures_to_its_width(qtbot: QtBot, tmp_path: Path) -> None:
    create_application()
    view = rich.RichView(DARK)
    qtbot.addWidget(view)
    view.resize(700, 500)
    view.show()
    page = rich.Html(DARK).heading("A figure", 2)
    page.figure(picture(tmp_path / "f.png", 2400, 1200), "caption")
    view.show_page(page)
    html = view.toHtml()
    width = view.available_width()
    assert width < 1800 and f'width="{width}"' in html.replace(" ", "")
    assert "caption" in view.toPlainText()
    view.resize(1300, 500)
    qtbot.waitUntil(lambda: view.rendered_width == view.available_width())


def test_pages_say_everything_a_node_declares(window: MainWindow) -> None:
    library = window.library
    library.refresh()
    assert library.select("trifola.reports.save_figure")
    text = library.page.toPlainText()
    for words in ("Save figure", "Inputs", "Figure", "Parameters", "dpi", "300"):
        assert words in text, words
    assert "Checks and needs" in text
    declaration = next(
        d
        for d in window.node_index.latest()
        if d.id == "trifola.origin.polarity_comparison"
    )
    page = pages.node_page(LIGHT, declaration).text()
    assert "Guardrails" in page and "block" in page


# -------------------------------------------------------------- results --


def report_patch(folder: Path) -> Path:
    patch = {
        "format": "trifola-patch",
        "revision": "1.0",
        "name": "summary",
        "nodes": [
            {
                "key": "report",
                "node": "trifola.reports.report",
                "version": "1.0.0",
                "params": {"title": "First look"},
            }
        ],
        "links": [],
    }
    path = folder / "summary.json"
    path.write_text(json.dumps(patch))
    return path


def test_results_tell_runs_apart_export_and_tidy(
    window: MainWindow, qtbot: QtBot, tmp_path: Path
) -> None:
    project, patch = tmp_path / "project", report_patch(tmp_path)
    for extra in ([], ["--set", "report.title=Second look"]):
        assert (
            main(["run", str(patch), "--project", str(project), "--quiet", *extra])
            == EXIT_OK
        )
    window.project.open_folder(project)
    window.show_section("results")
    results = window.results
    assert results.list.count() == 2
    page = results.left.toPlainText()
    assert "This run" in page and "What changed since the run of" in page
    assert "First look" in page and "Second look" in page
    newest = results.current_entry()
    assert newest is not None and newest.title == "Second look"
    assert "Title First look → Second look" in results.list.item(0).toolTip()
    # pages are kept: the second time costs nothing
    first_page = results.page_of(newest)
    assert results.page_of(newest) is first_page
    results.list.setCurrentRow(1)
    assert "First run of this patch" in results.left.toPlainText()
    results.list.setCurrentRow(0)
    # export
    written = results.export_to(tmp_path / "out" / "second")
    assert written == tmp_path / "out" / "second.md"
    assert "Second look" in written.read_text()
    assert "Written to" in results.banner.text.text()
    # no duplicates, then one fixed before records existed
    results.ask_tidy()
    assert "No duplicates" in results.banner.text.text()
    entry = reports.entries(project)[1]
    old = project / "results" / "summary_2026-11-20_101010" / "report"
    shutil.copytree(entry.folder, old)
    (old / reports.RECORD).unlink()
    results.refresh()
    assert results.list.count() == 3
    results.list.setCurrentRow(2)
    assert "Fixed before TRIFOLA recorded its runs" in results.left.toPlainText()
    results.ask_tidy()
    assert results.banner.action.text() == "Delete 1"
    results.banner.action.click()
    assert results.list.count() == 2 and not old.exists()
    # in the dark theme too
    window.themes.apply(Mode.DARK)
    assert results.left.theme.name == DARK.name
    grab = results.list.grab()
    assert not grab.isNull()
