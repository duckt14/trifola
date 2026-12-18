# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The window onto the canvas: zoom, pan, grid, minimap, and the Tab search.

- Ctrl (⌘ on a Mac) with the wheel, or a pinch on a trackpad, zooms around
  the pointer; the wheel alone or two fingers scroll; the middle button, or
  the space bar held down, drags the canvas.
- *Tab* opens a search of every node by name, category or identifier; the
  node lands where the pointer is.
- The minimap in the corner shows the whole patch and where the view is; a
  click on it moves the view there.
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QEvent, QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QKeyEvent,
    QMouseEvent,
    QNativeGestureEvent,
    QPainter,
    QPen,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsView,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mycelia.engine import passive
from mycelia.gui.node_index import NodeIndex
from mycelia.gui.patch.prefs import GRID, EditorPrefs
from mycelia.gui.patch.scene import PatchScene, summary_tip
from mycelia.gui.theme import Theme
from mycelia_sdk.declaration import Declaration

ZOOM_MIN = 0.2
ZOOM_MAX = 3.0


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("PatchView", text)


class NodeSearch(QFrame):
    """A small search box over the canvas: type, then Enter."""

    chosen = Signal(object)  # the Declaration

    def __init__(self, node_index: NodeIndex, parent: QWidget) -> None:
        super().__init__(parent)
        self.node_index = node_index
        self.setObjectName("card")
        self.setWindowFlags(Qt.WindowType.Popup)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        self.field = QLineEdit()
        self.field.setPlaceholderText(
            tr("Search nodes by name, category or what they do")
        )
        self.field.setAccessibleName(tr("Search nodes"))
        self.list = QListWidget()
        self.list.setMinimumHeight(300)
        self.list.setWordWrap(True)  # each node says what it does, on two lines
        self.list.setSpacing(2)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        layout.addWidget(self.field)
        layout.addWidget(self.list)
        self.resize(460, 380)
        self.field.textChanged.connect(self.filter)
        self.field.returnPressed.connect(self._choose_current)
        self.list.itemActivated.connect(self._choose)
        self.wanted: tuple[str, bool] | None = None  # a type, and whether as input

    def open_at(self, where: QPointF, wanted: tuple[str, bool] | None = None) -> None:
        """Show the search at a screen point, optionally for one pin type."""
        self.wanted = wanted
        self.field.clear()
        self.filter("")
        self.move(int(where.x()), int(where.y()))
        self.show()
        self.field.setFocus()

    def _fits(self, declaration: Declaration) -> bool:
        if self.wanted is None:
            return True
        type_name, as_input = self.wanted
        pins = declaration.inputs if as_input else declaration.outputs
        return any(
            passive.accepts(type_name, p.type)
            if as_input
            else passive.accepts(p.type, type_name)
            for p in pins.values()
        )

    def filter(self, text: str) -> None:
        """Show the nodes that hold every word typed, with what each does.

        A node is found by its name, category, identifier or three plain
        lines; under its name the list says what it does.
        """
        words = text.lower().split()
        self.list.clear()
        for declaration in self.node_index.latest():
            said = declaration.summary
            haystack = " ".join(
                [declaration.name, declaration.category, declaration.id, *said.values()]
            ).lower()
            if all(w in haystack for w in words) and self._fits(declaration):
                does = said.get("does", "")
                item = QListWidgetItem(
                    f"{declaration.name}  ·  {declaration.category}"
                    + (f"\n{does}" if does else "")
                )
                item.setData(Qt.ItemDataRole.UserRole, declaration)
                item.setToolTip(summary_tip(declaration))
                self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt's name
        """Arrows move in the list while typing."""
        if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up):
            step = 1 if event.key() == Qt.Key.Key_Down else -1
            row = max(0, min(self.list.count() - 1, self.list.currentRow() + step))
            self.list.setCurrentRow(row)
            return
        super().keyPressEvent(event)

    def _choose_current(self) -> None:
        item = self.list.currentItem()
        if item is not None:
            self._choose(item)

    def _choose(self, item: QListWidgetItem) -> None:
        self.hide()
        self.chosen.emit(item.data(Qt.ItemDataRole.UserRole))


class Minimap(QGraphicsView):
    """The whole patch in small, with the view's rectangle."""

    def __init__(self, main: PatchView) -> None:
        super().__init__(main.scene(), main)
        self.main = main
        self.setFixedSize(188, 124)
        self.setInteractive(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setToolTip(tr("Minimap: click to move the view"))
        self.setFrameShape(QFrame.Shape.StyledPanel)

    def refresh(self) -> None:
        """Fit the whole patch."""
        bounds = self.scene().itemsBoundingRect()
        if bounds.isEmpty():
            bounds = QRectF(-200, -150, 400, 300)
        self.fitInView(
            bounds.adjusted(-80, -80, 80, 80), Qt.AspectRatioMode.KeepAspectRatio
        )
        self.viewport().update()

    def drawBackground(self, painter: QPainter, rect: QRectF | QRect) -> None:  # noqa: N802
        painter.fillRect(rect, QColor(self.main.theme.raised))

    def drawForeground(self, painter: QPainter, rect: QRectF | QRect) -> None:  # noqa: N802
        seen = self.main.mapToScene(self.main.viewport().rect()).boundingRect()
        painter.setPen(QPen(QColor(self.main.theme.accent), 0))
        fill = QColor(self.main.theme.accent)
        fill.setAlpha(36)
        painter.setBrush(fill)
        painter.drawRect(seen)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self.main.centerOn(self.mapToScene(event.position().toPoint()))

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.main.centerOn(self.mapToScene(event.position().toPoint()))


class PatchView(QGraphicsView):
    """The canvas on screen."""

    zoom_changed = Signal(float)
    search_wanted = Signal(QPointF)  # scene point where a new node should go
    note_wanted = Signal(QPointF)  # scene point where a new note should go
    delete_wanted = Signal()

    def __init__(
        self, scene: PatchScene, theme: Theme, parent: QWidget | None = None
    ) -> None:
        super().__init__(scene, parent)
        self.theme = theme
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
        )
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setViewportUpdateMode(
            QGraphicsView.ViewportUpdateMode.BoundingRectViewportUpdate
        )
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(tr("Patch canvas"))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.panning: QPointF | None = None
        self.space = False
        self.minimap = Minimap(self)
        scene.changed.connect(lambda _rects: self.minimap.refresh())
        self.horizontalScrollBar().valueChanged.connect(
            lambda _v: self.minimap.viewport().update()
        )
        self.verticalScrollBar().valueChanged.connect(
            lambda _v: self.minimap.viewport().update()
        )

    @property
    def zoom(self) -> float:
        """The current zoom factor (1 = 100 %)."""
        return self.transform().m11()

    def set_theme(self, theme: Theme) -> None:
        """Redraw in another theme."""
        self.theme = theme
        self.resetCachedContent()
        self.viewport().update()
        self.minimap.viewport().update()

    def set_prefs(self, prefs: EditorPrefs) -> None:
        """Show or hide the grid."""
        del prefs  # the scene holds them; the background reads them there
        self.resetCachedContent()
        self.viewport().update()

    def resizeEvent(self, event: object) -> None:  # noqa: N802 - Qt's name
        """Keep the minimap in the bottom-right corner."""
        super().resizeEvent(event)  # type: ignore[arg-type]
        self.minimap.move(
            self.viewport().width() - self.minimap.width() - 12,
            self.viewport().height() - self.minimap.height() - 12,
        )
        self.minimap.refresh()

    # --------------------------------------------------------------- zoom --

    def zoom_by(self, factor: float, anchor: QPointF | None = None) -> None:
        """Zoom by a factor, within the limits, around a view point."""
        target = max(ZOOM_MIN, min(ZOOM_MAX, self.zoom * factor))
        factor = target / self.zoom
        if abs(factor - 1.0) < 1e-6:
            return
        if anchor is not None:
            before = self.mapToScene(anchor.toPoint())
            self.scale(factor, factor)
            after = self.mapToScene(anchor.toPoint())
            delta = after - before
            self.translate(delta.x(), delta.y())
        else:
            self.scale(factor, factor)
        self.zoom_changed.emit(self.zoom)
        self.minimap.viewport().update()

    def reset_zoom(self) -> None:
        """Back to 100 %."""
        self.zoom_by(1.0 / self.zoom)

    def fit(self) -> None:
        """Show the whole patch."""
        bounds = self.scene().itemsBoundingRect()
        if bounds.isEmpty():
            self.resetTransform()
            self.centerOn(0, 0)
        else:
            self.fitInView(
                bounds.adjusted(-60, -60, 60, 60), Qt.AspectRatioMode.KeepAspectRatio
            )
            if self.zoom > 1.0:
                self.reset_zoom()
                self.centerOn(bounds.center())
        self.zoom_changed.emit(self.zoom)

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt's name
        if event.modifiers() & (
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier
        ):
            steps = event.angleDelta().y() / 120.0
            self.zoom_by(1.15**steps, event.position())
            event.accept()
            return
        super().wheelEvent(event)

    def viewportEvent(self, event: QEvent) -> bool:  # noqa: N802 - Qt's name
        if isinstance(event, QNativeGestureEvent) and (
            event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture
        ):
            self.zoom_by(1.0 + event.value(), event.position())
            return True
        return super().viewportEvent(event)

    # ---------------------------------------------------------------- pan --

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.MiddleButton or (
            self.space and event.button() == Qt.MouseButton.LeftButton
        ):
            self.panning = event.position()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self.panning is not None:
            delta = event.position() - self.panning
            self.panning = event.position()
            self.horizontalScrollBar().setValue(
                int(self.horizontalScrollBar().value() - delta.x())
            )
            self.verticalScrollBar().setValue(
                int(self.verticalScrollBar().value() - delta.y())
            )
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self.panning is not None:
            self.panning = None
            self.viewport().setCursor(
                Qt.CursorShape.OpenHandCursor
                if self.space
                else Qt.CursorShape.ArrowCursor
            )
            event.accept()
            return
        super().mouseReleaseEvent(event)

    # --------------------------------------------------------------- keys --

    def event(self, event: QEvent) -> bool:
        """Tab opens the search instead of moving the focus."""
        if (
            not self._writing()
            and event.type() == QEvent.Type.KeyPress
            and isinstance(event, QKeyEvent)
            and event.key() == Qt.Key.Key_Tab
            and not event.modifiers()
        ):
            self.search_wanted.emit(self.pointer_scene_position())
            return True
        return super().event(event)

    def pointer_scene_position(self) -> QPointF:
        """Where the pointer is on the canvas, or the view's centre if outside."""
        from PySide6.QtGui import QCursor

        local = self.viewport().mapFromGlobal(QCursor.pos())
        if not self.viewport().rect().contains(local):
            local = self.viewport().rect().center()
        return self.mapToScene(local)

    def _writing(self) -> bool:
        scene = self.scene()
        return isinstance(scene, PatchScene) and scene.writing()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt's name
        if self._writing():  # every key belongs to the text being typed
            super().keyPressEvent(event)
            return
        key = event.key()
        if key == Qt.Key.Key_N and not event.modifiers():
            self.note_wanted.emit(self.pointer_scene_position())
            return
        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_wanted.emit()
            return
        if key == Qt.Key.Key_F and not event.modifiers():
            self.fit()
            return
        if key == Qt.Key.Key_Space and not event.isAutoRepeat():
            self.space = True
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            return
        if key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom_by(1.2)
            return
        if key == Qt.Key.Key_Minus:
            self.zoom_by(1 / 1.2)
            return
        if (
            key == Qt.Key.Key_0
            and event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self.reset_zoom()
            return
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt's name
        if self._writing():
            super().keyReleaseEvent(event)
            return
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self.space = False
            self.viewport().setCursor(Qt.CursorShape.ArrowCursor)
            return
        super().keyReleaseEvent(event)

    # --------------------------------------------------------------- grid --

    def drawBackground(self, painter: QPainter, rect: QRectF | QRect) -> None:  # noqa: N802
        rect = QRectF(rect)
        t = self.theme
        painter.fillRect(rect, QColor(t.window))
        scene = self.scene()
        if isinstance(scene, PatchScene) and not scene.prefs.grid_visible:
            return
        minor = QColor(t.grid)
        minor.setAlpha(150 if t.dark else 255)
        major = QColor(t.line)
        major.setAlpha(150 if t.dark else 200)
        step = GRID if self.zoom >= 0.75 else GRID * 4
        left = int(rect.left() // step) * step
        top = int(rect.top() // step) * step
        lines_minor: list[tuple[tuple[float, float], tuple[float, float]]] = []
        lines_major: list[tuple[tuple[float, float], tuple[float, float]]] = []
        x = left
        while x < rect.right():
            target = lines_major if abs(x % (GRID * 8)) < 1e-6 else lines_minor
            target.append(((x, rect.top()), (x, rect.bottom())))
            x += step
        y = top
        while y < rect.bottom():
            target = lines_major if abs(y % (GRID * 8)) < 1e-6 else lines_minor
            target.append(((rect.left(), y), (rect.right(), y)))
            y += step
        for colour, lines in ((minor, lines_minor), (major, lines_major)):
            pen = QPen(colour, 0)
            painter.setPen(pen)
            for (x1, y1), (x2, y2) in lines:
                painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))
