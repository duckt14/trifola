"""How each pin type looks: a shape and a colour, never a colour alone.

The shape says the family of the type: signals and what holds them are
circles, things computed from them diamonds, tables squares, numbers and
verdicts triangles, figures and reports hexagons, types a node declares for
itself rings. Within a family the colour tells types apart, and the type's
name is always one hover away.
"""

from __future__ import annotations

import math
import zlib
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QPainterPath, QPolygonF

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

LIGHT_HUES = (
    "#2A78D6",
    "#D9632E",
    "#1C9C6E",
    "#8A63D2",
    "#C2417A",
    "#A07E14",
    "#2F8A9A",
    "#6F6A60",
)
DARK_HUES = (
    "#6AA4EC",
    "#F08A5D",
    "#4CCB98",
    "#B29AF0",
    "#E77AA6",
    "#D8B44E",
    "#63BDCC",
    "#ABA597",
)


@dataclass(frozen=True)
class PinStyle:
    """The look of one pin type."""

    shape: str
    colour: str
    family: str


def style(type_name: str, theme: Theme) -> PinStyle:
    """The shape and colour of a pin type in a theme."""
    hues = DARK_HUES if theme.dark else LIGHT_HUES
    for shape, names in FAMILIES.items():
        if type_name in names:
            return PinStyle(shape, hues[names.index(type_name) % len(hues)], shape)
    index = zlib.crc32(type_name.encode("utf-8")) % len(hues)
    return PinStyle("ring", hues[index], "custom")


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
