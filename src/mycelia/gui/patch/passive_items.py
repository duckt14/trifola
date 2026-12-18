# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""How routers and viewers look on the canvas (R3.2).

* A **router** is a small pill in the colour of the type it carries (grey
  until something reaches it): its input on the left, its outputs stacked on
  the right, one for each link leaving it and one free, drawn hollow.
* A **viewer** is a sheet with a header and a picture of the result that
  reaches it: a figure as an image; a recording, a spectrum, events or an
  Allan curve as a small plot; a number, a verdict, a table or a section of
  the report as the same page the Preview shows, in the program's style.
  When the patch has changed since that result was made, the picture stays,
  faded, under *out of date · run to refresh*. A viewer resizes from its
  corner; a double-click opens the full Preview.

Neither computes anything (see :mod:`mycelia.engine.passive`).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtCore import QCoreApplication, QPointF, QRectF, Qt, QUrl
from PySide6.QtGui import (
    QAbstractTextDocumentLayout,
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QPolygonF,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QGraphicsSceneMouseEvent,
    QGraphicsSceneWheelEvent,
    QStyleOptionGraphicsItem,
    QWidget,
)

from mycelia.engine import passive
from mycelia.engine.patch import PatchNode
from mycelia.gui import pages, rich
from mycelia.gui.patch.pins import style
from mycelia.gui.patch.scene import NodeItem
from mycelia_sdk.declaration import Declaration
from mycelia_sdk.series import AllanCurve, Events, Recording, RecordingSet, Spectrum
from mycelia_sdk.types import type_phrase
from mycelia_sdk.values import (
    Figure,
    Report,
    ReportSection,
    Scalar,
    Table,
    Verdict,
    decode,
)

ROUTER_WIDTH = 30.0
ROUTER_ROW = 18.0
ROUTER_PAD = 6.0

VIEWER_SIZE = (300.0, 220.0)
VIEWER_MIN = (180.0, 120.0)
VIEWER_HEADER = 30.0
VIEWER_PAD = 10.0
HANDLE = 12.0
SCROLL_BAR = 6.0
"""Width of the scroll bar of a viewer whose page does not fit."""
PLOT_POINTS = 600  # a plot on the canvas keeps the shape, not every sample
_TOKEN = re.compile(r'width="\{\{W:(\d+):(\d+)\}\}"')


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("PatchPassive", text)


# ------------------------------------------------------------------ router --


class RouterItem(NodeItem):
    """A router: a pill, its input on the left, its outputs on the right."""

    def rebuild(self, entry: PatchNode, declaration: Declaration | None) -> None:
        """Take the pins the router has now, and stack them."""
        super().rebuild(entry, declaration)
        outputs = [p for (name, out), p in self.pins.items() if out]
        self.rows = max(1, len(outputs))
        for (_name, out), pin in self.pins.items():
            if not out:
                pin.setPos(0.0, self.height / 2)
        for row, pin in enumerate(outputs):
            pin.setPos(ROUTER_WIDTH, ROUTER_PAD + ROUTER_ROW * row + ROUTER_ROW / 2)
            pin.hollow_when_free = True
        carried = (
            next(iter(declaration.inputs.values())).type
            if declaration is not None and declaration.inputs
            else passive.ANY
        )
        self.carried = carried
        self.setToolTip(
            tr("Router: carries {kind}").format(kind=type_phrase(carried))
            if carried != passive.ANY
            else tr("Router: link something to its input")
        )

    @property
    def width(self) -> float:
        """How wide the pill is."""
        return ROUTER_WIDTH

    @property
    def growth(self) -> float:
        """It shows no result under a state: it never grows."""
        return 0.0

    @property
    def height(self) -> float:
        """How tall the pill is: one row per output."""
        return ROUTER_PAD * 2 + ROUTER_ROW * getattr(self, "rows", 1)

    def body_rect(self) -> QRectF:
        """The pill, with room for its outline."""
        return QRectF(-2, -2, ROUTER_WIDTH + 4, self.height + 4)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        """The pill and the fan of lines from the input to each output."""
        t = self.scene_theme()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        known = getattr(self, "carried", passive.ANY) != passive.ANY
        colour = QColor(style(self.carried, t).colour if known else t.line_strong)
        outline = QColor(t.accent) if self.isSelected() else colour
        painter.setPen(QPen(outline, 2.0 if self.isSelected() else 1.4))
        painter.setBrush(QColor(t.surface))
        painter.drawRoundedRect(
            QRectF(0, 0, ROUTER_WIDTH, self.height), ROUTER_WIDTH / 2, ROUTER_WIDTH / 2
        )
        start = QPointF(0, self.height / 2)
        fan = QPen(colour, 1.2)
        fan.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(fan)
        for (_name, out), pin in self.pins.items():
            if not out:
                continue
            end = pin.pos()
            if not self._scene.pin_linked(self.key, pin.name, True):
                painter.setPen(QPen(QColor(t.text_faint), 1.0, Qt.PenStyle.DotLine))
            else:
                painter.setPen(fan)
            path = QPainterPath(start)
            path.cubicTo(
                QPointF(ROUTER_WIDTH * 0.55, start.y()),
                QPointF(ROUTER_WIDTH * 0.45, end.y()),
                end,
            )
            painter.drawPath(path)


# ------------------------------------------------------------------ viewer --


@dataclass
class Shown:
    """What a viewer shows: a picture of one result."""

    kind: str = ""  # "figure", "plot", "page", "empty", "problem"
    title: str = ""
    pixmap: QPixmap | None = None
    xs: np.ndarray | None = None
    ys: np.ndarray | None = None
    logarithmic: bool = False
    points: bool = False
    html: str = ""
    caption: str = ""


def _decimated(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The lowest and highest sample of each slice: the shape survives."""
    if len(y) <= PLOT_POINTS:
        return x, y
    edges = np.linspace(0, len(y), PLOT_POINTS // 2 + 1).astype(int)
    xs: list[float] = []
    ys: list[float] = []
    for a, b in pairwise(edges):
        if b <= a:
            continue
        part = y[a:b]
        low, high = int(np.nanargmin(part)), int(np.nanargmax(part))
        for i in sorted((low, high)):
            xs.append(float(x[a + i]))
            ys.append(float(part[i]))
    return np.asarray(xs), np.asarray(ys)


PLOTTED: dict[type, tuple[str, str, bool, bool]] = {
    Recording: ("t", "value_uv", False, False),
    Events: ("t_start", "amplitude_uv", False, True),
    AllanCurve: ("tau_s", "adev", True, False),
}


def picture(value: Any, theme: Any, folder: Path, kind: str) -> Shown:
    """How a viewer draws a value."""
    if isinstance(value, RecordingSet):
        if not value.recordings:
            return Shown(
                "page", kind, html=pages.recording_set_page(theme, value).text()
            )
        shown = picture(value.recordings[0], theme, folder, kind)
        count = len(value.recordings)
        shown.caption = tr("{first} · first of {n} recordings").format(
            first=value.recordings[0].label or "#1", n=count
        )
        return shown
    plan = next((p for t, p in PLOTTED.items() if isinstance(value, t)), None)
    if isinstance(value, Spectrum):
        column = "asd" if "asd" in value.data.column_names else "psd"
        plan = ("frequency_hz", column, True, False)
    if plan is not None:
        names = value.data.column_names
        if plan[0] in names and plan[1] in names and value.data.num_rows:
            x = np.asarray(
                value.data.column(plan[0]).to_numpy(zero_copy_only=False), dtype=float
            )
            y = np.asarray(
                value.data.column(plan[1]).to_numpy(zero_copy_only=False), dtype=float
            )
            if plan[0] in ("t", "t_start"):
                x = (x - x[0]) / 3600.0
            if plan[2]:
                keep = (x > 0) & (y > 0)
                x, y = np.log10(x[keep]), np.log10(y[keep])
            keep = np.isfinite(x) & np.isfinite(y)
            x, y = _decimated(x[keep], y[keep])
            label = str(getattr(value, "meta", {}).get("label") or "")
            caption = f"{plan[1]}" + (f" · {label}" if label else "")
            if plan[0] in ("t", "t_start"):
                caption += " · " + tr("hours")
            return Shown(
                "plot",
                kind,
                xs=x,
                ys=y,
                logarithmic=plan[2],
                points=plan[3],
                caption=caption,
            )
    if isinstance(value, Figure):
        path, _w, _h = rich.fitted(value.path)
        pixmap = QPixmap(str(path))
        return Shown("figure", kind, pixmap=pixmap, caption=value.title)
    if isinstance(value, Scalar):
        return Shown("page", kind, html=pages.scalar_page(theme, value).text())
    if isinstance(value, Verdict):
        return Shown("page", kind, html=pages.verdict_page(theme, value).text())
    if isinstance(value, ReportSection):
        return Shown("page", kind, html=pages.section_page(theme, value, folder).text())
    if isinstance(value, Report):
        text, base = pages.report_page(theme, value)
        return Shown("page", kind, html=rich.markdown_html(text, theme, base))
    if isinstance(value, Table) or hasattr(value, "data"):
        try:
            return Shown("page", kind, html=pages.tabular_page(theme, value).text())
        except Exception:
            pass
    return Shown("page", kind, html=f"<p>{rich.esc(str(value)[:600])}</p>")


def _sized(match: re.Match[str], width: float) -> str:
    """A figure's size in a page, fitted to the viewer's width."""
    natural, tall = int(match.group(1)), int(match.group(2))
    shown = min(int(width), natural)
    return f'width="{shown}" height="{round(tall * shown / max(natural, 1))}"'


class ViewerItem(NodeItem):
    """A viewer: a header, a picture of the result reaching it."""

    def rebuild(self, entry: PatchNode, declaration: Declaration | None) -> None:
        """Take a changed entry: its size, its input pin at the header."""
        params = entry.params
        self.size = (
            max(VIEWER_MIN[0], float(params.get("width", VIEWER_SIZE[0]))),
            max(VIEWER_MIN[1], float(params.get("height", VIEWER_SIZE[1]))),
        )
        if not hasattr(self, "shown"):
            self.shown = Shown("empty")
            self.source: tuple[Path, str] | None = None
            self.faded = False
            self.resizing = False
            self.text_document = QTextDocument()
            self.scroll_y = 0.0
            self.scrolling: float | None = None  # where a drag of the bar began
        super().rebuild(entry, declaration)
        for (_name, out), pin in self.pins.items():
            if not out:
                pin.setPos(0.0, VIEWER_HEADER / 2)
        kind = (
            next(iter(declaration.inputs.values())).type
            if declaration is not None and declaration.inputs
            else passive.ANY
        )
        self.kind = kind
        self.setToolTip(tr("Viewer: double-click to open the full Preview"))
        self._lay_out()

    @property
    def width(self) -> float:
        """How wide the sheet is."""
        return getattr(self, "size", VIEWER_SIZE)[0]

    @property
    def growth(self) -> float:
        """It shows no result under a state: it never grows."""
        return 0.0

    @property
    def height(self) -> float:
        """How tall the sheet is."""
        return getattr(self, "size", VIEWER_SIZE)[1]

    def body_rect(self) -> QRectF:
        """The sheet, with room for its outline."""
        return QRectF(-2, -2, self.width + 4, self.height + 4)

    # ----------------------------------------------------------- content --

    def show_result(self, folder: Path | None, pin: str, fresh: bool) -> None:
        """Show the output ``pin`` stored in ``folder``.

        Without a folder, what was shown stays, faded; with one that is not
        the result of the patch as it is now, it is shown faded.
        """
        if folder is None:
            if self.shown.kind in ("empty", "problem") or self.source is None:
                self.shown = Shown("empty")
                self.faded = False
            else:
                self.faded = True
            self.update()
            return
        self.faded = not fresh
        if self.source == (folder, pin) and self.shown.kind != "empty":
            self.update()
            return
        self.source = (folder, pin)
        self.scroll_y = 0.0
        try:
            descriptors = json.loads((folder / "outputs.json").read_text("utf-8"))
            descriptor = descriptors[pin]
            value = decode(descriptor, folder)
            self.shown = picture(
                value, self.scene_theme(), folder, str(descriptor.get("type", ""))
            )
        except Exception as problem:
            self.shown = Shown(
                "problem",
                html=f"<p>{rich.esc(tr('This output cannot be read'))}: "
                f"{rich.esc(str(problem)[:300])}</p>",
            )
        self._lay_out()
        self.update()

    # --------------------------------------------------------- scrolling --

    def content_area(self) -> QRectF:
        """Where the result is drawn, under the header."""
        w, h = self.size
        return QRectF(
            VIEWER_PAD,
            VIEWER_HEADER + 6,
            w - 2 * VIEWER_PAD,
            h - VIEWER_HEADER - 6 - VIEWER_PAD,
        )

    def overflow(self) -> float:
        """How much of a page does not fit: what the scroll bar runs over."""
        if self.shown.kind not in ("page", "problem"):
            return 0.0
        tall = self.text_document.size().height()
        return max(0.0, tall - self.content_area().height())

    def scroll_track(self) -> QRectF:
        """The scroll bar's track, along the right edge of the content."""
        area = self.content_area()
        return QRectF(
            self.size[0] - SCROLL_BAR - 3, area.top(), SCROLL_BAR, area.height()
        )

    def scroll_handle(self) -> QRectF:
        """The part of the track that stands for what is in view."""
        track, extra = self.scroll_track(), self.overflow()
        if extra <= 0:
            return QRectF()
        seen = track.height() / (track.height() + extra)
        tall = max(24.0, track.height() * seen)
        top = track.top() + (track.height() - tall) * (self.scroll_y / extra)
        return QRectF(track.left(), top, track.width(), tall)

    def scroll_to(self, y: float) -> None:
        """Show the page from ``y`` down, within what there is."""
        y = min(max(0.0, y), self.overflow())
        if y != self.scroll_y:
            self.scroll_y = y
            self.update()

    def wheelEvent(self, event: QGraphicsSceneWheelEvent) -> None:  # noqa: N802
        """The wheel scrolls a page that does not fit; otherwise it pans."""
        if self.overflow() <= 0 or not self.content_area().contains(event.pos()):
            event.ignore()
            return
        before = self.scroll_y
        self.scroll_to(self.scroll_y - event.delta() / 120.0 * 40.0)
        if self.scroll_y == before:
            event.ignore()  # at an end: let the canvas move instead
            return
        event.accept()

    def forget(self) -> None:
        """Show nothing (nothing reaches the viewer)."""
        self.shown = Shown("empty")
        self.source = None
        self.faded = False
        self._lay_out()
        self.update()

    def refresh_theme(self) -> None:
        """Draw again in another theme (pages are made again)."""
        source, self.source = self.source, None
        if source is not None:
            self.show_result(source[0], source[1], not self.faded)
        else:
            self._lay_out()

    def _lay_out(self) -> None:
        document = self.text_document
        document.setDocumentMargin(0)
        theme = self.scene_theme()
        document.setDefaultStyleSheet(rich.stylesheet(theme))
        font = QFont(self._scene.font_family)
        font.setPixelSize(12)
        document.setDefaultFont(font)
        width = max(40.0, self.width - 2 * VIEWER_PAD - SCROLL_BAR - 4)
        if self.shown.kind in ("page", "problem"):
            body = _TOKEN.sub(lambda m: _sized(m, width), self.shown.html)
            if self.source is not None:
                document.setBaseUrl(QUrl.fromLocalFile(str(self.source[0]) + "/"))
            document.setHtml(f"<html><body>{body}</body></html>")
        else:
            document.setHtml("")
        document.setTextWidth(width)
        self.scroll_y = min(getattr(self, "scroll_y", 0.0), self.overflow())

    # ----------------------------------------------------------- drawing --

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        """The sheet, its header, and the picture of the result."""
        t = self.scene_theme()
        w, h = self.size
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(
            QPen(
                QColor(t.accent if self.isSelected() else t.line_strong),
                2.0 if self.isSelected() else 1.0,
            )
        )
        painter.setBrush(QColor(t.surface))
        painter.drawRoundedRect(QRectF(0, 0, w, h), 8, 8)
        painter.setPen(QPen(QColor(t.line), 1.0))
        painter.drawLine(QPointF(1, VIEWER_HEADER), QPointF(w - 1, VIEWER_HEADER))
        family = self._scene.font_family
        title = QFont(family)
        title.setPixelSize(12)
        title.setWeight(QFont.Weight.DemiBold)
        painter.setFont(title)
        painter.setPen(QColor(t.text))
        kind = self.shown.title or (self.kind if self.kind != passive.ANY else "")
        heading = tr("Viewer") + (f" · {kind}" if kind else "")
        metrics = QFontMetricsF(title)
        painter.drawText(
            QPointF(14, 19),
            metrics.elidedText(heading, Qt.TextElideMode.ElideRight, w - 90),
        )
        small = QFont(family)
        small.setPixelSize(11)
        painter.setFont(small)
        painter.setPen(QColor(t.text_faint))
        key_width = QFontMetricsF(small).horizontalAdvance(self.key)
        painter.drawText(QPointF(w - 12 - key_width, 19), self.key)
        area = self.content_area()
        painter.save()
        painter.setClipRect(area.adjusted(-2, -2, 2, 2))
        if self.faded:
            painter.setOpacity(0.38)
        self._draw_content(painter, area, t, small)
        painter.restore()
        if self.faded:
            self._out_of_date(painter, area, t, small)
        if self.overflow() > 0:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.raised))
            painter.drawRoundedRect(self.scroll_track(), 3, 3)
            painter.setBrush(
                QColor(t.accent if self.scrolling is not None else t.line_strong)
            )
            painter.drawRoundedRect(self.scroll_handle(), 3, 3)
        painter.setPen(QPen(QColor(t.text_faint), 1.2))
        for k in (4.0, 8.0):
            painter.drawLine(QPointF(w - k, h - 2), QPointF(w - 2, h - k))

    def _draw_content(
        self, painter: QPainter, area: QRectF, t: Any, small: QFont
    ) -> None:
        shown = self.shown
        if shown.kind == "empty":
            painter.setPen(QColor(t.text_faint))
            italic = QFont(small)
            italic.setItalic(True)
            italic.setPixelSize(12)
            painter.setFont(italic)
            text = (
                tr("Link a result to the viewer's input.")
                if not self._scene.pin_linked(self.key, passive.INPUT, False)
                else tr("Run the patch to see the result here.")
            )
            painter.drawText(
                area, Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignCenter, text
            )
            return
        if (
            shown.kind == "figure"
            and shown.pixmap is not None
            and not shown.pixmap.isNull()
        ):
            room = area.adjusted(0, 0, 0, -16 if shown.caption else 0)
            scaled = shown.pixmap.size().scaled(
                int(room.width()),
                int(room.height()),
                Qt.AspectRatioMode.KeepAspectRatio,
            )
            target = QRectF(
                room.left() + (room.width() - scaled.width()) / 2,
                room.top() + (room.height() - scaled.height()) / 2,
                scaled.width(),
                scaled.height(),
            )
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawPixmap(target, shown.pixmap, QRectF(shown.pixmap.rect()))
            self._caption(painter, area, t, small)
            return
        if shown.kind == "plot" and shown.xs is not None and shown.ys is not None:
            self._plot(painter, area.adjusted(0, 0, 0, -16), t)
            self._caption(painter, area, t, small)
            return
        painter.translate(area.topLeft() - QPointF(0, self.scroll_y))
        context = QAbstractTextDocumentLayout.PaintContext()
        palette = QPalette()
        palette.setColor(QPalette.ColorRole.Text, QColor(t.text))
        palette.setColor(QPalette.ColorRole.Link, QColor(t.accent))
        context.palette = palette
        self.text_document.documentLayout().draw(painter, context)

    def _caption(self, painter: QPainter, area: QRectF, t: Any, small: QFont) -> None:
        if not self.shown.caption:
            return
        painter.setFont(small)
        painter.setPen(QColor(t.text_muted))
        metrics = QFontMetricsF(small)
        painter.drawText(
            QPointF(area.left(), area.bottom() - 2),
            metrics.elidedText(
                self.shown.caption, Qt.TextElideMode.ElideRight, area.width()
            ),
        )

    def _plot(self, painter: QPainter, area: QRectF, t: Any) -> None:
        xs, ys = self.shown.xs, self.shown.ys
        assert xs is not None and ys is not None
        painter.setPen(QPen(QColor(t.line), 1.0))
        painter.drawLine(area.bottomLeft(), area.bottomRight())
        painter.drawLine(area.bottomLeft(), area.topLeft())
        if len(xs) < 2:
            return
        x0, x1 = float(np.min(xs)), float(np.max(xs))
        y0, y1 = float(np.min(ys)), float(np.max(ys))
        span_x = (x1 - x0) or 1.0
        span_y = (y1 - y0) or 1.0
        inner = area.adjusted(4, 4, -4, -4)

        def point(x: float, y: float) -> QPointF:
            return QPointF(
                inner.left() + (x - x0) / span_x * inner.width(),
                inner.bottom() - (y - y0) / span_y * inner.height(),
            )

        colour = QColor(t.series[0])
        if self.shown.points:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(colour)
            for x, y in zip(xs, ys, strict=True):
                painter.drawEllipse(point(float(x), float(y)), 1.8, 1.8)
            return
        line = QPen(colour, 1.2)
        line.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(line)
        painter.drawPolyline(
            QPolygonF([point(float(x), float(y)) for x, y in zip(xs, ys, strict=True)])
        )

    def _out_of_date(
        self, painter: QPainter, area: QRectF, t: Any, small: QFont
    ) -> None:
        text = tr("out of date · run to refresh")
        font = QFont(small)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        metrics = QFontMetricsF(font)
        width = metrics.horizontalAdvance(text) + 16
        band = QRectF(area.left(), area.top(), min(width, area.width()), 20)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.caution_tint))
        painter.drawRoundedRect(band, 4, 4)
        painter.setPen(QColor(t.caution))
        painter.drawText(band, Qt.AlignmentFlag.AlignCenter, text)

    # ---------------------------------------------------------- gestures --

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        """Resize from the corner, scroll from the bar, else as on any node."""
        if self.overflow() > 0 and self.scroll_track().adjusted(-3, 0, 3, 0).contains(
            event.pos()
        ):
            handle = self.scroll_handle()
            if not handle.contains(event.pos()):  # a click on the track: a page
                page = self.content_area().height() * 0.9
                below = event.pos().y() > handle.center().y()
                self.scroll_to(self.scroll_y + (page if below else -page))
            self.scrolling = event.pos().y() - self.scroll_handle().top()
            self.update()
            event.accept()
            return
        w, h = self.size
        self.resizing = QRectF(w - HANDLE, h - HANDLE, HANDLE, HANDLE).contains(
            event.pos()
        )
        if self.resizing:
            self._scene.hand_moving = True
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        """Resize from the corner, drag the scroll bar, or move."""
        if self.scrolling is not None:
            track, handle = self.scroll_track(), self.scroll_handle()
            room = track.height() - handle.height()
            top = event.pos().y() - self.scrolling - track.top()
            self.scroll_to(self.overflow() * top / room if room > 0 else 0.0)
            event.accept()
            return
        if self.resizing:
            self.prepareGeometryChange()
            corner = self._scene.placed(event.pos())
            self.size = (max(VIEWER_MIN[0], corner.x()), max(VIEWER_MIN[1], corner.y()))
            self._lay_out()
            self.update()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        """Save a new size; otherwise as on any node."""
        if self.scrolling is not None:
            self.scrolling = None
            self.update()
            event.accept()
            return
        if self.resizing:
            self.resizing = False
            self._scene.hand_moving = False
            self._scene.viewer_resized(self)
            return
        super().mouseReleaseEvent(event)


__all__ = ["RouterItem", "ViewerItem", "picture"]
