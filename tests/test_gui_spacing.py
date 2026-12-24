# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Every element has its room: fields, rows of buttons, legends, messages."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from trifola.gui.structure_dialog import grouped_notices
from trifola.gui.theme import LIGHT, stylesheet
from trifola.gui.widgets import FlowLayout, button_grid


@pytest.fixture
def app() -> QApplication:
    existing = QApplication.instance()
    return existing if isinstance(existing, QApplication) else QApplication([])


def test_a_message_said_for_every_recording_is_shown_once() -> None:
    said = "The structure gives no wall clock."
    notices = [("1", "time.no-wall-clock", said), ("2", "time.no-wall-clock", said)]
    notices.append(("2", "values.empty", "A file holds no values."))
    assert grouped_notices(notices) == [
        ("time", "time.no-wall-clock", said, 2),
        ("values", "values.empty", "A file holds no values.", 1),
    ]


def test_the_arrows_of_fields_sit_inside_their_border() -> None:
    sheet = stylesheet(LIGHT, "Inter")
    assert "QComboBox::drop-down" in sheet
    assert "subcontrol-origin: padding" in sheet  # within the rounded border
    assert "QComboBox::down-arrow" in sheet


def test_a_grid_of_buttons_has_equal_columns(app: QApplication) -> None:
    holder = QWidget()
    a, b = QPushButton("Import session…"), QPushButton("CSV")
    c, d = QPushButton("A package…"), QPushButton("Share…")
    holder.setLayout(button_grid([[a, b], [c, d]]))
    holder.resize(420, 80)
    holder.show()
    app.processEvents()
    assert a.width() == b.width() == c.width() == d.width()
    assert a.x() == c.x() and b.x() == d.x()
    assert b.x() >= a.x() + a.width() + 8  # room between the columns
    holder.close()


def test_a_single_button_in_a_grid_spans_every_column(app: QApplication) -> None:
    holder = QWidget()
    a, b, wide = QPushButton("One"), QPushButton("Two"), QPushButton("Tidy…")
    holder.setLayout(button_grid([[a, b], [wide]]))
    holder.resize(360, 80)
    holder.show()
    app.processEvents()
    assert wide.x() == a.x() and wide.x() + wide.width() == b.x() + b.width()
    holder.close()


def test_a_legend_goes_on_a_new_line_instead_of_being_cut(app: QApplication) -> None:
    holder = QWidget()
    outer = QVBoxLayout(holder)
    inner = QWidget()
    flow = FlowLayout(inner, spacing=16)
    words = [
        QLabel(text) for text in ("Initial hours to discard", "Excluded window", "Gap")
    ]
    for w in words:
        flow.addWidget(w)
    outer.addWidget(inner)
    holder.resize(260, 120)
    holder.show()
    app.processEvents()
    for w in words:
        assert w.width() >= w.sizeHint().width()  # never cut
        assert w.x() + w.width() <= inner.width()
    rows = {w.y() for w in words}
    assert len(rows) > 1  # wrapped
    holder.close()


def test_the_text_of_number_fields_lines_up_with_other_fields(
    app: QApplication,
) -> None:
    from trifola.gui.theme import Mode, ThemeManager

    themes = ThemeManager(app, Mode.LIGHT)
    themes.apply()
    holder = QWidget()
    column = QVBoxLayout(holder)
    spin, line, combo = QDoubleSpinBox(), QLineEdit("1.0"), QComboBox()
    for w in (spin, line, combo):
        column.addWidget(w)
    holder.show()
    app.processEvents()
    inner = spin.findChild(QLineEdit)
    assert inner is not None and inner.textMargins().left() > 0
    holder.close()
