# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""How each pin type looks: a shape and a colour, never a colour alone.

The shape and the hue say the family of the type: signals and what holds them
are slate circles, things computed from them rust diamonds, tables ochre
squares, numbers and verdicts moss triangles, figures and reports plum
hexagons, types a node declares for itself grey rings. Within a family a
lighter or darker tone tells types apart, and the type's name is always one
hover away.
"""

from __future__ import annotations

import math
import zlib
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QPainterPath, QPolygonF

from mycelia.gui.theme import Theme

FAMILIES: dict[str, tuple[str, ...]] = {
    "circle": (
        "Recording",
        "RecordingSet",
        "TimeSeries",
        "Segments",
        "EnvironmentSeries",
        "Session",
        "Campaign",
    ),
    "diamond": ("Events", "Spectrum", "AllanCurve", "Motifs", "Model"),
    "square": ("Table",),
    "triangle": ("Scalar", "Verdict"),
    "hexagon": ("ReportSection", "Report", "Figure"),
}

# One earthy hue per family, at the same quiet strength, beside the
# program's warm paper and humus; violet stays for the accent and the
# selection. (light theme, dark theme)
FAMILY_HUES: dict[str, tuple[str, str]] = {
    "circle": ("#3E6FA3", "#7FA6D6"),  # slate: signals and what holds them
    "diamond": ("#B0582F", "#E08A5E"),  # rust: results computed from signals
    "square": ("#9C7414", "#D6B054"),  # ochre: tables
    "triangle": ("#4C8547", "#8CC184"),  # moss: numbers and verdicts
    "hexagon": ("#A04D72", "#DB8DB0"),  # plum: figures and reports
    "ring": ("#77705F", "#ADA697"),  # warm grey: a node's own types
}

# Within a family, each type takes a step lighter or darker than the hue,
# alternately and a little further each time; the steps share out the room
# between the hue and the edges of a band that keeps every tone readable on
# the theme's surface, so seven siblings still look apart.
TONE_STEPS = (0.0, -1 / 3, 1 / 3, -2 / 3, 2 / 3, -1.0, 1.0)
LIGHT_BAND = (0.27, 0.66)
DARK_BAND = (0.45, 0.82)


@dataclass(frozen=True)
class PinStyle:
    """The look of one pin type."""

    shape: str
    colour: str
    family: str


def tone(hue: str, step: int, dark: bool) -> str:
    """The ``step``-th tone of a family's hue."""
    colour = QColor(hue)
    h, s, lightness = (
        colour.hslHueF(),
        colour.hslSaturationF(),
        colour.lightnessF(),
    )
    low, high = DARK_BAND if dark else LIGHT_BAND
    lightness = max(low, min(high, lightness))
    share = TONE_STEPS[step % len(TONE_STEPS)]
    room = (lightness - low) if share < 0 else (high - lightness)
    return QColor.fromHslF(h, s, lightness + share * room).name()


def style(type_name: str, theme: Theme) -> PinStyle:
    """The shape and colour of a pin type in a theme.

    The family gives both the shape and the hue; the type's place in its
    family gives the tone. A type a node declares for itself is a ring in
    the warm grey, its tone chosen from its name.
    """
    which = 1 if theme.dark else 0
    for shape, names in FAMILIES.items():
        if type_name in names:
            hue = FAMILY_HUES[shape][which]
            return PinStyle(shape, tone(hue, names.index(type_name), theme.dark), shape)
    step = zlib.crc32(type_name.encode("utf-8")) % len(TONE_STEPS)
    return PinStyle(
        "ring", tone(FAMILY_HUES["ring"][which], step, theme.dark), "custom"
    )


def shape_path(shape: str, centre: QPointF, radius: float) -> QPainterPath:
    """The outline of a pin shape around a point."""
    x, y, r = centre.x(), centre.y(), radius
    path = QPainterPath()
    if shape in ("circle", "ring"):
        path.addEllipse(QRectF(x - r, y - r, 2 * r, 2 * r))
    elif shape == "square":
        side = r * 0.9
        path.addRect(QRectF(x - side, y - side, 2 * side, 2 * side))
    elif shape == "diamond":
        path.addPolygon(
            QPolygonF(
                [
                    QPointF(x, y - r * 1.15),
                    QPointF(x + r * 1.15, y),
                    QPointF(x, y + r * 1.15),
                    QPointF(x - r * 1.15, y),
                ]
            )
        )
        path.closeSubpath()
    elif shape == "triangle":
        path.addPolygon(
            QPolygonF(
                [
                    QPointF(x - r, y - r * 1.05),
                    QPointF(x + r * 1.1, y),
                    QPointF(x - r, y + r * 1.05),
                ]
            )
        )
        path.closeSubpath()
    else:  # hexagon
        points = []
        for k in range(6):
            angle = math.pi / 3 * k
            points.append(
                QPointF(x + r * 1.05 * math.cos(angle), y + r * 1.05 * math.sin(angle))
            )
        path.addPolygon(QPolygonF(points))
        path.closeSubpath()
    return path


SHAPE_WORDS = {
    "circle": "signal",
    "diamond": "derived result",
    "square": "table",
    "triangle": "number or verdict",
    "hexagon": "figure or report",
    "ring": "a node's own type",
}
"""What each shape means, for the legend and the tool tips."""
