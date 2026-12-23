# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The Qt stack starts, opens the main window and closes, on every platform.

Skipped where the interface is not installed (extras "gui" and "gui-test").
In continuous integration it runs with Qt's offscreen platform, so no display
is needed.
"""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from pytestqt.qtbot import QtBot

from trifola.gui.app import APPLICATION_NAME, create_application, create_main_window


def test_main_window_opens(qtbot: QtBot) -> None:
    window = create_main_window()
    qtbot.addWidget(window)
    window.show()
    qtbot.waitExposed(window)
    assert window.windowTitle() == APPLICATION_NAME


def test_application_is_created_once(qtbot: QtBot) -> None:
    assert create_application() is create_application()


def test_about_shows_the_licence_and_what_it_is_built_on(qtbot: QtBot) -> None:
    from PySide6.QtGui import QAction

    from trifola import __version__
    from trifola.gui.window import MainWindow

    window = create_main_window()
    assert isinstance(window, MainWindow)
    qtbot.addWidget(window)
    about = [
        a
        for a in window.findChildren(QAction)
        if a.menuRole() == QAction.MenuRole.AboutRole
    ]
    assert len(about) == 1
    about[0].trigger()
    text = window.about_dialog.view.toPlainText()
    assert __version__ in text
    assert "GNU General Public License" in text
    assert "WITHOUT ANY WARRANTY" in text
    assert "github.com/duckt14/trifola" in text
    for work in ("PySide6", "NumPy", "Inter typeface", "OFL-1.1"):
        assert work in text
    window.about_dialog.close()
