# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""A report on screen, its figures live (Stage 5b).

A report is Markdown with figures. :class:`ReportView` shows it as one page
that scrolls: the text in the program's style (:mod:`mycelia.gui.rich`), and
every figure that has its chart beside it drawn live by a
:class:`~mycelia.gui.charts.ChartView`, with the image one click away.
Figures without a chart (fixed before Stage 5, or by a node that writes
none) stay pictures, as before.

On the page the wheel scrolls the page; over a chart, Ctrl (⌘ on the Mac)
and the wheel zoom it. Every other gesture of the chart works as in the
Preview.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QMouseEvent, QPixmap, QResizeEvent
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from mycelia.gui import rich
from mycelia.gui.charts import ChartView
from mycelia.gui.theme import Theme
from mycelia_sdk import charts

CHART_ROOM = 64
"""Height a live chart needs beyond its figure's: the buttons and the words."""


class PageText(rich.RichView):
    """A piece of the page's text: as tall as its words, never scrolling itself.

    The page scrolls, so the wheel goes on to it.
    """

    def __init__(self, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(theme, parent)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        # a piece of the page, not a box of its own
        self.setStyleSheet("QTextBrowser { border: none; background: transparent; }")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.document().documentLayout().documentSizeChanged.connect(self._fit)

    def _fit(self, *_: object) -> None:
        self.document().setTextWidth(self.viewport().width())
        height = round(self.document().size().height()) + 2
        if height != self.height():
            self.setFixedHeight(height)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt's name
        """Lay the words out again for the new width."""
        super().resizeEvent(event)
        self._fit()

    def wheelEvent(self, event: object) -> None:  # noqa: N802 - Qt's name
        """The page scrolls, not this piece of it."""
        event.ignore()  # type: ignore[attr-defined]


class FittedImage(QLabel):
    """A figure's picture at the width it is given; a click opens the original."""

    def __init__(self, path: Path, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.path = path
        shown, _w, _h = rich.fitted(path)
        self.original = QPixmap(str(shown))
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(path.name)
        self.setMinimumSize(1, 1)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt's name
        """Scale the picture to the room it has, keeping its shape."""
        super().resizeEvent(event)
        if not self.original.isNull():
            self.setPixmap(
                self.original.scaled(
                    self.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        """Open the original in the system's viewer."""
        if event.button() == Qt.MouseButton.LeftButton:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.path.resolve())))


class FigureBlock(QWidget):
    """A figure of the report, live, as tall as its shape asks for its width."""

    def __init__(
        self,
        theme: Theme,
        image: Path,
        chart: charts.Chart,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.image_path = image
        _shown, width, height = rich.fitted(image)
        self.shape = height / max(width, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 6, 18, 10)  # the text's own margin
        self.view = ChartView(theme, wheel_zooms=False)
        self.view.show_chart(chart, FittedImage(image))
        layout.addWidget(self.view)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._fit(rich.READING_WIDTH)

    def _fit(self, width: int) -> None:
        drawn = min(rich.READING_WIDTH, max(240, width - 36))
        height = round(drawn * self.shape) + CHART_ROOM + 16
        if height != self.height():
            self.setFixedHeight(height)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt's name
        """Keep the figure's shape at the new width."""
        super().resizeEvent(event)
        self._fit(event.size().width())

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        """As wide as there is room, as tall as the shape asks."""
        return QSize(rich.READING_WIDTH, self.height())


KEPT = 6
"""Pages kept built, so going back to a report just read costs nothing."""


@dataclass(frozen=True)
class _Stored:
    stamp: int
    chart: charts.Chart


@dataclass
class _Page:
    """A built page: its widget, and its pieces in order."""

    parts: list[str | Path]
    widget: QWidget
    pieces: list[PageText | FigureBlock]

    @property
    def texts(self) -> list[PageText]:
        return [p for p in self.pieces if isinstance(p, PageText)]

    @property
    def figures(self) -> list[FigureBlock]:
        return [p for p in self.pieces if isinstance(p, FigureBlock)]


class ReportView(QScrollArea):
    """A report as one page: words, and its figures drawn live.

    The last :data:`KEPT` pages shown stay built: a page is known by the list
    of parts it was made from (the owner keeps those once made), so showing
    the same list again only puts its page back.
    """

    def __init__(self, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.read: dict[Path, _Stored] = {}
        self.kept: OrderedDict[int, _Page] = OrderedDict()
        self.page = _Page([], QWidget(), [])
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._put(self._build([], None))

    @property
    def parts(self) -> list[str | Path]:
        """What the page on show was made from."""
        return self.page.parts

    @property
    def texts(self) -> list[PageText]:
        """The pieces of text of the page on show."""
        return self.page.texts

    @property
    def figures(self) -> list[FigureBlock]:
        """The live figures of the page on show."""
        return self.page.figures

    # ------------------------------------------------------------- showing --

    def show_parts(self, parts: list[str | Path], base: Path | None = None) -> None:
        """Show a report cut by :func:`rich.markdown_parts` (and a card on top)."""
        page = self.kept.get(id(parts))
        if page is None or page.parts is not parts:
            page = self._build(parts, base)
            self.kept[id(parts)] = page
            while len(self.kept) > KEPT:
                _key, old = self.kept.popitem(last=False)
                if old is not self.page:
                    old.widget.deleteLater()
        self.kept.move_to_end(id(parts))
        self._put(page)
        self.verticalScrollBar().setValue(0)

    def show_html(self, body: str, base: Path | None = None) -> None:
        """Show one piece of HTML, with no live figure (a message)."""
        self.show_parts([body], base)

    def clear(self) -> None:
        """Show nothing."""
        self.show_parts([])

    def set_theme(self, theme: Theme) -> None:
        """Use another theme; the pages kept were drawn in the old one and go."""
        self.theme = theme
        for page in self.kept.values():
            if page is not self.page:
                page.widget.deleteLater()
        self.kept.clear()
        self._paint(self.page.widget)
        for piece in self.page.pieces:
            if isinstance(piece, PageText):
                piece.set_theme(theme)
            else:
                piece.view.set_theme(theme)

    def _put(self, page: _Page) -> None:
        """Make ``page`` the one in view, keeping the one it replaces."""
        if self.widget() is page.widget:
            return
        previous = self.takeWidget()  # taken, not deleted: it may be kept
        if previous is not None and not any(
            k.widget is previous for k in self.kept.values()
        ):
            previous.deleteLater()
        self.page = page
        self.setWidget(page.widget)

    def _paint(self, widget: QWidget) -> None:
        widget.setStyleSheet(
            f"QWidget#reportPage {{ background: {self.theme.surface}; }}"
        )

    def _chart(self, image: Path) -> charts.Chart | None:
        """The chart beside a figure, read once while the file stays the same."""
        path = rich.chart_beside(image)
        if path is None:
            return None
        try:
            stamp = path.stat().st_mtime_ns
            stored = self.read.get(path)
            if stored is None or stored.stamp != stamp:
                stored = _Stored(stamp, charts.read(path))
                self.read[path] = stored
        except (OSError, ValueError):
            return None  # unreadable: the picture, as before
        return stored.chart

    def _build(self, parts: list[str | Path], base: Path | None) -> _Page:
        widget = QWidget()
        widget.setObjectName("reportPage")
        self._paint(widget)
        column = QVBoxLayout(widget)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        pieces: list[PageText | FigureBlock] = []
        for part in parts:
            if isinstance(part, Path):
                chart = self._chart(part)
                if chart is not None:
                    block = FigureBlock(self.theme, part, chart)
                    pieces.append(block)
                    column.addWidget(block)
                    continue
                part = rich.figure_html(part)
            text = PageText(self.theme)
            text.show_html(part, base)
            pieces.append(text)
            column.addWidget(text)
        column.addStretch(1)
        return _Page(parts, widget, pieces)

    # ------------------------------------------------------------- reading --

    def toPlainText(self) -> str:  # noqa: N802 - the name RichView has
        """The page's words, the charts' titles among them."""
        return "\n".join(
            p.toPlainText() if isinstance(p, PageText) else p.view.title.text()
            for p in self.page.pieces
        )
