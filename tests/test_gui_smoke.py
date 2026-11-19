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

from mycelia.gui.app import APPLICATION_NAME, create_application, create_main_window


def test_main_window_opens(qtbot: QtBot) -> None:
    window = create_main_window()
    qtbot.addWidget(window)
    window.show()
    qtbot.waitExposed(window)
    assert window.windowTitle() == APPLICATION_NAME


def test_application_is_created_once(qtbot: QtBot) -> None:
    assert create_application() is create_application()
