# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""How the patch editor looks and behaves: a person's choice, not the patch's.

The shape of the links and the grid belong to whoever is drawing, like the
theme: they are kept in the general settings (``editor`` in settings.json),
the same for every patch and every project, and change on the canvas at once.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
from itertools import pairwise
from typing import Any

from PySide6.QtCore import QObject, QPointF, Signal
from PySide6.QtGui import QPainterPath

from trifola.core import settings

GRID = 8.0
KEY = "editor"


class LinkShape(StrEnum):
    """How a link is drawn between two pins."""

    CURVED = "curved"
    STRAIGHT = "straight"
    ANGLED = "angled"


def snap(value: float) -> float:
    """The nearest grid line."""
    return round(value / GRID) * GRID


@dataclass(frozen=True)
class EditorPrefs:
    """The editor's preferences."""

    link_shape: LinkShape = LinkShape.CURVED
    magnetic: bool = True
    grid_visible: bool = True

    def place(self, value: float, invert: bool = False) -> float:
        """Where a coordinate lands: on the grid if magnetic, else on a pixel.

        ``invert`` is the modifier held during a drag, which does the
        opposite of the setting for that one gesture.
        """
        return snap(value) if self.magnetic != invert else float(round(value))

    def to_json(self) -> dict[str, Any]:
        """The form kept in the settings file."""
        return {
            "link_shape": self.link_shape.value,
            "magnetic": self.magnetic,
            "grid_visible": self.grid_visible,
        }

    @classmethod
    def from_json(cls, data: object) -> EditorPrefs:
        """Read the settings; anything missing or unknown keeps its default."""
        if not isinstance(data, dict):
            return cls()
        try:
            shape = LinkShape(data.get("link_shape", LinkShape.CURVED.value))
        except ValueError:
            shape = LinkShape.CURVED
        magnetic = data.get("magnetic", True)
        visible = data.get("grid_visible", True)
        return cls(
            link_shape=shape,
            magnetic=magnetic if isinstance(magnetic, bool) else True,
            grid_visible=visible if isinstance(visible, bool) else True,
        )


class EditorSettings(QObject):
    """The current editor preferences, shared by the Settings and the canvas."""

    changed = Signal(object)  # the new EditorPrefs

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.prefs = EditorPrefs.from_json(settings.get(KEY))

    def update(self, **changes: Any) -> EditorPrefs:
        """Change some preferences, save them and tell the canvas."""
        prefs = replace(self.prefs, **changes)
        if prefs == self.prefs:
            return prefs
        self.prefs = prefs
        settings.put(KEY, prefs.to_json())
        self.changed.emit(prefs)
        return prefs


# ------------------------------------------------------------------ links --

REACH = 24.0  # how far an angled link leaves a pin before it turns
CORNER = 6.0  # the radius of an angled link's corners


def link_path(
    start: QPointF, end: QPointF, shape: LinkShape = LinkShape.CURVED
) -> QPainterPath:
    """The line from an output (``start``) to an input (``end``)."""
    if shape is LinkShape.STRAIGHT:
        path = QPainterPath(start)
        path.lineTo(end)
        return path
    if shape is LinkShape.ANGLED:
        return rounded(angled_points(start, end))
    path = QPainterPath(start)
    reach = max(40.0, abs(end.x() - start.x()) * 0.5)
    path.cubicTo(
        QPointF(start.x() + reach, start.y()), QPointF(end.x() - reach, end.y()), end
    )
    return path


def angled_points(start: QPointF, end: QPointF) -> list[QPointF]:
    """The corners of a link drawn with right angles, as in a circuit diagram.

    Forwards, it turns once halfway; backwards (an input to the left of its
    output) it leaves the output, runs back between the two nodes and enters
    the input from the left, so it never crosses a pin from behind.
    """
    sx, sy, ex, ey = start.x(), start.y(), end.x(), end.y()
    if ex - sx >= 2 * REACH:
        middle = (sx + ex) / 2
        points = [start, QPointF(middle, sy), QPointF(middle, ey), end]
    else:
        across = (sy + ey) / 2 if abs(ey - sy) >= 4 * REACH else max(sy, ey) + 80.0
        points = [
            start,
            QPointF(sx + REACH, sy),
            QPointF(sx + REACH, across),
            QPointF(ex - REACH, across),
            QPointF(ex - REACH, ey),
            end,
        ]
    # a turn where nothing turns (two corners on one line) is dropped
    kept = [points[0]]
    for here, after in pairwise(points[1:]):
        before = kept[-1]
        straight = (before.x() == here.x() == after.x()) or (
            before.y() == here.y() == after.y()
        )
        if not straight:
            kept.append(here)
    kept.append(points[-1])
    return kept


def rounded(points: list[QPointF], radius: float = CORNER) -> QPainterPath:
    """A polyline with softly rounded corners."""
    path = QPainterPath(points[0])
    for i in range(1, len(points) - 1):
        before, here, after = points[i - 1], points[i], points[i + 1]
        into = _length(before, here)
        out = _length(here, after)
        r = min(radius, into / 2, out / 2)
        if r <= 0.0:
            path.lineTo(here)
            continue
        path.lineTo(_towards(here, before, r))
        path.quadTo(here, _towards(here, after, r))
    path.lineTo(points[-1])
    return path


def _length(a: QPointF, b: QPointF) -> float:
    return float(((b.x() - a.x()) ** 2 + (b.y() - a.y()) ** 2) ** 0.5)


def _towards(origin: QPointF, target: QPointF, distance: float) -> QPointF:
    length = _length(origin, target)
    if length == 0.0:
        return QPointF(origin)
    k = distance / length
    return QPointF(
        origin.x() + (target.x() - origin.x()) * k,
        origin.y() + (target.y() - origin.y()) * k,
    )


__all__ = [
    "GRID",
    "EditorPrefs",
    "EditorSettings",
    "LinkShape",
    "angled_points",
    "link_path",
    "rounded",
    "snap",
]
