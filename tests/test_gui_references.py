# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""A node's page says what the node rests on."""

from __future__ import annotations

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pytestqt")

from pytestqt.qtbot import QtBot

from mycelia.cli.commands import LIBRARY
from mycelia.engine.registry import Registry
from mycelia.gui import pages
from mycelia.gui.app import create_application
from mycelia.gui.theme import LIGHT


def test_a_node_page_lists_its_references(qtbot: QtBot) -> None:
    create_application()
    registry = Registry([LIBRARY])
    resample = registry.resolve("mycelia.quality.resample", "1.0.0").declaration
    text = pages.node_page(LIGHT, resample).text()
    assert ">References<" in text
    assert "Butterworth, S. (1930). On the theory of filter amplifiers." in text
    assert "href='https://doi.org/10.1109/TASSP.1974.1162602'" in text
    assert "the low-pass filter before resampling" in text
    load = registry.resolve("mycelia.input.load_session", "1.0.0").declaration
    assert ">References<" not in pages.node_page(LIGHT, load).text()
