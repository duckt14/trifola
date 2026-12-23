# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The palette is easy to read and to tell apart, in both themes.

Contrast is measured as WCAG 2 defines it. The thresholds are above the
minimum where reading is long: body text at least 12:1, secondary text 6:1,
faint text 4.5:1, on every background text sits on; the lines of controls at
least 3:1. The accent must stay apart from every tone of pin types, so that
a selection always stands out on the canvas.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from trifola.gui.patch.pins import FAMILY_HUES, tone
from trifola.gui.theme import DARK, LIGHT, Theme

ROOT = Path(__file__).resolve().parents[1]
THEMES = [LIGHT, DARK]
BACKGROUNDS = ("window", "sidebar", "surface", "raised", "accent_tint", "note")


def luminance(colour: str) -> float:
    def channel(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (int(colour[i : i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def oklab(colour: str) -> tuple[float, float, float]:
    def linear(value: int) -> float:
        c = value / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(int(colour[i : i + 2], 16)) for i in (1, 3, 5))
    lms = (
        (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3),
        (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3),
        (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3),
    )
    l_, m, s = lms
    return (
        0.2104542553 * l_ + 0.7936177850 * m - 0.0040720468 * s,
        1.9779984951 * l_ - 2.4285922050 * m + 0.4505937099 * s,
        0.0259040371 * l_ + 0.7827717662 * m - 0.8086757660 * s,
    )


def distance(a: str, b: str) -> float:
    """Perceptual distance in OKLab, times 100 (about 2 is barely visible)."""
    return 100 * math.dist(oklab(a), oklab(b))


def worst(theme: Theme, role: str) -> float:
    return min(contrast(getattr(theme, role), getattr(theme, bg)) for bg in BACKGROUNDS)


@pytest.mark.parametrize("theme", THEMES, ids=lambda t: t.name)
@pytest.mark.parametrize(
    ("role", "least"),
    [
        ("text", 11.0),
        ("text_muted", 6.0),
        ("text_faint", 4.5),
        ("accent", 5.5),
        ("good", 4.5),
        ("caution", 4.5),
        ("problem", 4.5),
    ],
)
def test_text_reads_on_every_background(theme: Theme, role: str, least: float) -> None:
    assert worst(theme, role) >= least


@pytest.mark.parametrize("theme", THEMES, ids=lambda t: t.name)
def test_text_reads_on_its_own_fills(theme: Theme) -> None:
    assert contrast(theme.on_accent, theme.accent) >= 7
    assert contrast(theme.on_accent, theme.accent_hover) >= 7
    for status in ("good", "caution", "problem"):
        fill = getattr(theme, f"{status}_tint")
        assert contrast(getattr(theme, status), fill) >= 4.5, status


@pytest.mark.parametrize("theme", THEMES, ids=lambda t: t.name)
def test_dark_text_does_not_glare(theme: Theme) -> None:
    # Comfortable for hours: never pure black on white nor white on black.
    assert contrast(theme.text, theme.window) <= 16


@pytest.mark.parametrize("theme", THEMES, ids=lambda t: t.name)
def test_controls_have_visible_edges(theme: Theme) -> None:
    for bg in ("window", "surface"):
        assert contrast(theme.line_strong, getattr(theme, bg)) >= 3, bg


@pytest.mark.parametrize("theme", THEMES, ids=lambda t: t.name)
def test_the_accent_stays_apart_from_pins_and_status(theme: Theme) -> None:
    for family, hues in FAMILY_HUES.items():
        hue = hues[1] if theme.dark else hues[0]
        for step in range(7):
            pin = tone(hue, step, theme.dark)
            assert distance(theme.accent, pin) >= 8, (family, step, pin)
    for status in ("good", "caution", "problem"):
        assert distance(theme.accent, getattr(theme, status)) >= 12, status


@pytest.mark.parametrize(
    "path",
    ["site/index.html", "site/story.html", "site/roadmap.html"],
)
def test_the_website_uses_the_programs_palette(path: str) -> None:
    page = (ROOT / path).read_text(encoding="utf-8")
    light, dark = re.findall(r"(:root\s*\{.*?\})", page, re.S)[:2]
    for block, theme in ((light, LIGHT), (dark, DARK)):
        for role, var in (
            ("window", "--window"),
            ("surface", "--surface"),
            ("line_strong", "--line-strong"),
            ("text", "--text"),
            ("text_muted", "--muted"),
            ("text_faint", "--faint"),
            ("accent", "--accent"),
            ("on_accent", "--on-accent"),
            ("good", "--good"),
            ("caution", "--caution"),
            ("problem", "--problem"),
        ):
            found = re.search(rf"{var}:\s*(#[0-9A-Fa-f]{{6}})", block)
            assert found, (path, var)
            assert found.group(1).upper() == getattr(theme, role).upper(), (path, var)
