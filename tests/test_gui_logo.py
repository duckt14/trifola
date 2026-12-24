# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The logo is drawn in each theme's accent, with its nostrils open.

The program, the manual and the website all take it from one file,
``trifola-logo.svg``, filled with the light accent; the dark one replaces it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from pytestqt.qtbot import QtBot

from trifola.gui.theme import DARK, LIGHT, LOGO, LOGO_FILL, LOGO_LINE, Theme, logo
from trifola.manual.generate import LOGO_FILL as MANUAL_FILL
from trifola.manual.generate import LOGO_FILL_DARK, dark_logo

ROOT = Path(__file__).resolve().parents[1]


def test_the_logo_file_is_filled_with_the_light_accent() -> None:
    assert LIGHT.accent == LOGO_FILL == MANUAL_FILL
    assert DARK.accent == LOGO_FILL_DARK
    drawing = LOGO.read_text(encoding="utf-8")
    assert f'fill="{LOGO_FILL}"' in drawing and 'fill-rule="evenodd"' in drawing
    assert DARK.accent in drawing  # a browser's dark preference
    dark = dark_logo(drawing)
    assert LOGO_FILL not in dark and f'fill="{DARK.accent}"' in dark
    assert LOGO_LINE.is_file()


@pytest.mark.parametrize("theme", [LIGHT, DARK], ids=["light", "dark"])
def test_the_logo_takes_the_accent_of_the_theme(qtbot: QtBot, theme: Theme) -> None:
    image = logo(theme, 64, 2.0).toImage()
    assert image.width() == image.height() == 128
    assert image.pixelColor(64, 40).name() == theme.accent.lower()  # the nose
    assert image.pixelColor(47, 58).alpha() == 0  # a nostril: open
    assert image.pixelColor(4, 4).alpha() == 0  # around it: nothing


def test_the_website_draws_the_same_logo() -> None:
    drawing = LOGO.read_text(encoding="utf-8")
    nose = re.search(r'class="nose"[^>]* d="([^"]+)"', drawing)
    assert nose is not None
    for page in sorted((ROOT / "site").glob("*.html")):
        text = page.read_text(encoding="utf-8")
        assert (
            text.count(f'fill="var(--accent)" fill-rule="evenodd" d="{nose[1]}"') == 2
        )
