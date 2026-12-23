# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Small status icons, drawn in the colours of the current theme.

The colour of a status is never its only sign: each status has its own
shape (a tick, a triangle, a cross, a dash, a dot), readable in grey too.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from trifola.gui.theme import Theme

SHAPES = ("good", "caution", "problem", "none", "info", "dot")


def _pen(colour: str, width: float) -> QPen:
    pen = QPen(QColor(colour), width)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def pixmap(shape: str, theme: Theme, size: int = 16, ratio: float = 2.0) -> QPixmap:
    """A status shape as a pixmap, sharp on Retina and high-density screens."""
    colours = {
        "good": theme.good,
        "caution": theme.caution,
        "problem": theme.problem,
        "none": theme.text_faint,
        "info": theme.accent,
        "dot": theme.text_muted,
    }
    colour = colours.get(shape, theme.text_muted)
    image = QPixmap(int(size * ratio), int(size * ratio))
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = float(size)
    width = max(1.4, s / 9)
    if shape == "good":
        painter.setPen(_pen(colour, width))
        path = QPainterPath(QPointF(s * 0.2, s * 0.53))
        path.lineTo(s * 0.42, s * 0.74)
        path.lineTo(s * 0.8, s * 0.28)
        painter.drawPath(path)
    elif shape == "caution":
        painter.setPen(_pen(colour, width))
        path = QPainterPath(QPointF(s * 0.5, s * 0.14))
        path.lineTo(s * 0.88, s * 0.82)
        path.lineTo(s * 0.12, s * 0.82)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawLine(QPointF(s * 0.5, s * 0.42), QPointF(s * 0.5, s * 0.58))
        painter.drawPoint(QPointF(s * 0.5, s * 0.7))
    elif shape == "problem":
        painter.setPen(_pen(colour, width))
        painter.drawLine(QPointF(s * 0.26, s * 0.26), QPointF(s * 0.74, s * 0.74))
        painter.drawLine(QPointF(s * 0.74, s * 0.26), QPointF(s * 0.26, s * 0.74))
    elif shape == "none":
        painter.setPen(_pen(colour, width))
        painter.drawLine(QPointF(s * 0.28, s * 0.5), QPointF(s * 0.72, s * 0.5))
    elif shape == "info":
        painter.setPen(_pen(colour, width))
        painter.drawEllipse(QRectF(s * 0.14, s * 0.14, s * 0.72, s * 0.72))
        painter.drawLine(QPointF(s * 0.5, s * 0.46), QPointF(s * 0.5, s * 0.66))
        painter.drawPoint(QPointF(s * 0.5, s * 0.34))
    else:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colour))
        painter.drawEllipse(QRectF(s * 0.34, s * 0.34, s * 0.32, s * 0.32))
    painter.end()
    return image


def icon(shape: str, theme: Theme, size: int = 16) -> QIcon:
    """A status shape as an icon."""
    return QIcon(pixmap(shape, theme, size))


STATUS_SHAPE = {
    "passed": "good",
    "warning": "caution",
    "failed": "problem",
    "not applicable": "none",
    "info": "info",
    "error": "problem",
}
"""Check statuses and notice severities, by shape."""
