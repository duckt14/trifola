# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The canvas: nodes, pins, links and comment frames, drawn from the patch.

The scene never changes the patch by itself. Every gesture (a move, a link
drawn, a node dropped on a link) becomes an *edit request* turned into a new
patch by :mod:`mycelia.engine.editing` and pushed on the document's history;
the scene then redraws from the patch. What is on the screen is therefore
always what will be saved and run.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import (
    QCoreApplication,
    QLineF,
    QObject,
    QPointF,
    QRectF,
    Qt,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPen,
)
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsObject,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsSceneHoverEvent,
    QGraphicsSceneMouseEvent,
    QStyleOptionGraphicsItem,
    QToolTip,
    QWidget,
)

from mycelia.engine import editing, passive
from mycelia.engine.editing import EditError, Frame
from mycelia.engine.patch import Link, Patch, PatchNode
from mycelia.engine.runner import State
from mycelia.gui.node_index import NodeIndex
from mycelia.gui.patch.document import PatchDocument
from mycelia.gui.patch.notes import (
    COMMENT_GAP,
    COMMENT_HEIGHT,
    CommentItem,
    InlineEditor,
    NoteItem,
)
from mycelia.gui.patch.pins import shape_path, style
from mycelia.gui.patch.prefs import GRID, EditorPrefs, link_path, snap
from mycelia.gui.rich import esc
from mycelia.gui.theme import Theme
from mycelia_sdk.declaration import Declaration, Pin, pin_description
from mycelia_sdk.types import type_description, type_title

NODE_WIDTH = 216.0
HEADER = 40.0
ROW = 22.0
FOOTER = 24.0
RESULT_LINE = 15.0
RESULT_LINES = 3
"""Lines of the result a node shows under its state; the rest in its tooltip."""
PIN_RADIUS = 5.5


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("PatchScene", text)


def free_gesture() -> bool:
    """Whether Shift is held: a drag then does the opposite of the grid setting.

    Shift rather than Alt, because on Linux many desktops keep Alt-drag for
    moving windows.
    """
    modifiers = QGuiApplication.queryKeyboardModifiers()
    return bool(modifiers & Qt.KeyboardModifier.ShiftModifier)


@dataclass
class NodeStatus:
    """What a node shows in its footer."""

    state: State = State.IDLE
    fraction: float | None = None
    phase: str = ""
    warnings: int = 0
    message: str = ""
    """The result in a sentence once done; what went wrong if it failed."""


SHOWS_MESSAGE = frozenset(
    {State.DONE, State.CACHED, State.WARNING, State.FAILED, State.BLOCKED}
)
"""The states whose message (result or problem) the node shows under them."""

FOOTER_WORDS = {State.STALE: "Needs running", State.IDLE: "Not run yet"}
"""Words the footer says instead of the state's name, where it is jargon."""


def wrapped(text: str, metrics: QFontMetricsF, width: float, most: int) -> list[str]:
    """``text`` in lines that fit ``width``; at most ``most``, the last elided."""
    lines: list[str] = []
    words = text.split()
    while words and len(lines) < most:
        line = words.pop(0)
        while words and metrics.horizontalAdvance(f"{line} {words[0]}") <= width:
            line += " " + words.pop(0)
        lines.append(line)
    if words:
        rest = " ".join([lines.pop(), *words])
        lines.append(metrics.elidedText(rest, Qt.TextElideMode.ElideRight, width))
    return [metrics.elidedText(n, Qt.TextElideMode.ElideRight, width) for n in lines]


STATE_SHAPES = {
    State.DONE: "good",
    State.CACHED: "good",
    State.WARNING: "caution",
    State.CANCELLED: "caution",
    State.FAILED: "problem",
    State.BLOCKED: "problem",
    State.RUNNING: "info",
}


def state_colour(state: State, theme: Theme) -> str:
    """The colour that goes with a state's word and shape."""
    shape = STATE_SHAPES.get(state)
    return {
        "good": theme.good,
        "caution": theme.caution,
        "problem": theme.problem,
        "info": theme.accent,
    }.get(shape or "", theme.text_faint)


# ------------------------------------------------------------------- pins --


def summary_tip(declaration: Declaration) -> str:
    """A node's three plain lines, for a tooltip; its identifier below."""
    said = declaration.summary
    lines = [f"<b>{esc(declaration.name)}</b>"]
    for key, words in (
        ("does", tr("What it does")),
        ("when", tr("When to use it")),
        ("gives", tr("What you get")),
    ):
        if said.get(key):
            lines.append(f"<i>{esc(words)}:</i> {esc(said[key])}")
    lines.append(f"<span style='color:gray;'>{esc(declaration.id)}</span>")
    return "<p>" + "<br>".join(lines) + "</p>"


def pin_tooltip(pin: Pin, output: bool, theme: Theme) -> str:
    """What a pin carries, for a person: its name, its type, what it holds.

    The type is named as people read it ("Recording set"), in the colour and
    with the shape its pins have, then said in words; the node's own text
    for the pin, if any, comes first.
    """
    look = style(pin.type, theme)
    direction = tr("Output") if output else tr("Input")
    notes = []
    if pin.optional:
        notes.append(tr("optional"))
    if pin.multiple:
        notes.append(tr("takes several links"))
    if pin.roles:
        notes.append(tr("for: ") + ", ".join(pin.roles))
    title = esc(type_title(pin.type))
    kind = f"<span style='color:{look.colour};'><b>{title}</b></span>"
    parts = [
        f"<b>{esc(pin.label or pin.name)}</b> · {direction} · {kind}"
        + (f" · {esc(', '.join(notes))}" if notes else ""),
    ]
    said = pin_description(pin, output)
    if said:
        parts.append(esc(said))
    about = type_description(pin.type)
    if about:
        parts.append(f"<i>{title}: {esc(about[0].lower() + about[1:])}</i>")
    return "<p>" + "<br>".join(parts) + "</p>"


class PinItem(QGraphicsItem):
    """An input or output of a node: a shape, a colour, a name."""

    def __init__(
        self, node: NodeItem, name: str, pin: Pin, output: bool, row: int
    ) -> None:
        super().__init__(node)
        self.node = node
        self.name = name
        self.pin = pin
        self.output = output
        self.halo = False
        self.hollow_when_free = False  # a router's free output
        x = NODE_WIDTH if output else 0.0
        self.setPos(x, HEADER + ROW * row + ROW / 2)
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setToolTip(pin_tooltip(pin, output, node.scene_theme()))

    @property
    def key(self) -> str:
        """The key of the node the pin belongs to."""
        return self.node.key

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt's name
        r = PIN_RADIUS + 5
        return QRectF(-r, -r, 2 * r, 2 * r)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addEllipse(self.boundingRect())
        return path

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        theme = self.node.scene_theme()
        look = style(self.pin.type, theme)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.halo:
            painter.setPen(Qt.PenStyle.NoPen)
            halo = QColor(theme.accent)
            halo.setAlpha(70)
            painter.setBrush(halo)
            painter.drawEllipse(QPointF(0, 0), PIN_RADIUS + 4.5, PIN_RADIUS + 4.5)
        path = shape_path(look.shape, QPointF(0, 0), PIN_RADIUS)
        linked = self.node.scene_links_at(self)
        painter.setPen(QPen(QColor(look.colour), 1.6))
        filled = linked or (look.shape != "ring" and not self.hollow_when_free)
        painter.setBrush(QColor(look.colour) if filled else QColor(theme.surface))
        if look.shape == "ring" and linked:
            painter.setBrush(QColor(theme.surface))
        painter.drawPath(path)
        if look.shape == "ring" and linked:
            painter.setBrush(QColor(look.colour))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(0, 0), PIN_RADIUS * 0.45, PIN_RADIUS * 0.45)

    def hoverEnterEvent(self, event: QGraphicsSceneHoverEvent) -> None:  # noqa: N802
        self.halo = True
        self.update()

    def hoverLeaveEvent(self, event: QGraphicsSceneHoverEvent) -> None:  # noqa: N802
        scene = self.scene()
        self.halo = isinstance(scene, PatchScene) and scene.is_candidate(self)
        self.update()

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        scene = self.scene()
        if event.button() == Qt.MouseButton.LeftButton and isinstance(
            scene, PatchScene
        ):
            scene.start_link(self, event.scenePos())
            event.accept()
            return
        super().mousePressEvent(event)


# ------------------------------------------------------------------ nodes --


class NodeItem(QGraphicsObject):
    """A node: its name and key, its pins, its state."""

    def __init__(
        self, scene: PatchScene, entry: PatchNode, declaration: Declaration | None
    ) -> None:
        super().__init__()
        self._scene = scene
        self.key = entry.key
        self.entry = entry
        self.declaration = declaration
        self.status = NodeStatus()
        self.result_lines: list[str] = []
        self.pins: dict[tuple[str, bool], PinItem] = {}
        self.pressed_at: QPointF | None = None
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.setAcceptHoverEvents(True)
        self.setZValue(1)
        self.comment = CommentItem(self)
        self.rebuild(entry, declaration)

    def scene_object(self) -> PatchScene:
        """The canvas the node is on."""
        return self._scene

    def scene_theme(self) -> Theme:
        """The theme of the canvas."""
        return self._scene.theme

    def scene_links_at(self, pin: PinItem) -> bool:
        """Whether a pin has a link."""
        return self._scene.pin_linked(self.key, pin.name, pin.output)

    def _pins(self) -> tuple[dict[str, Pin], dict[str, Pin]]:
        if self.declaration is not None:
            return self.declaration.inputs, self.declaration.outputs
        # not installed: show the pins its links use, so nothing is lost
        patch = self._scene.document.patch
        ins = {
            k.target_pin: Pin(k.target_pin, "?")
            for k in patch.links
            if k.target == self.key
        }
        outs = {
            k.source_pin: Pin(k.source_pin, "?")
            for k in patch.links
            if k.source == self.key
        }
        return ins, outs

    def rebuild(self, entry: PatchNode, declaration: Declaration | None) -> None:
        """Take a changed entry (or declaration) and redraw."""
        self.prepareGeometryChange()
        self.entry = entry
        self.key = entry.key
        self.declaration = declaration
        for old in self.pins.values():
            old.setParentItem(None)  # type: ignore[arg-type]
            if old.scene() is not None:
                old.scene().removeItem(old)
        self.pins.clear()
        inputs, outputs = self._pins()
        for row, (name, spec) in enumerate(inputs.items()):
            self.pins[(name, False)] = PinItem(self, name, spec, False, row)
        for row, (name, spec) in enumerate(outputs.items()):
            self.pins[(name, True)] = PinItem(self, name, spec, True, row)
        self.rows = max(len(inputs), len(outputs), 1)
        self.setPos(QPointF(*entry.position))
        self.base_tip = (
            summary_tip(declaration)
            if declaration is not None
            else f"<p><b>{esc(entry.node)}</b> {esc(entry.version)}</p>"
        )
        self._tip()
        self.comment.set_text(entry.comment)
        self.update()

    def body_rect(self) -> QRectF:
        """The body with room for its outline, in the node's own units."""
        return QRectF(-2, -2, NODE_WIDTH + 4, self.height + 4)

    def body(self) -> QRectF:
        """The node's body in scene units, without the reach of its pins."""
        return self.mapRectToScene(self.body_rect())

    def outline(self) -> QRectF:
        """The node and its comment, in scene units (for frames around it)."""
        rect = self.body()
        if self.entry.comment:
            rect.setTop(rect.top() - COMMENT_HEIGHT - COMMENT_GAP)
        return rect

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt's name
        # the pins stand half outside the body: when the node moves, the view
        # repaints the node's rectangle, and a pin left outside it would leave
        # a trail of itself behind
        reach = PIN_RADIUS + 4
        return self.body_rect().adjusted(-reach, 0, reach, 0)

    def shape(self) -> QPainterPath:
        """Clicks and selections catch the body only, not the pins' margin."""
        path = QPainterPath()
        path.addRect(self.body_rect())
        return path

    @property
    def width(self) -> float:
        """The node's width on the canvas."""
        return NODE_WIDTH

    @property
    def height(self) -> float:
        """The node's height on the canvas: taller while it shows a result."""
        return HEADER + ROW * self.rows + self.footer_height

    @property
    def growth(self) -> float:
        """How much taller the node is than without a result under its state."""
        return self.footer_height - FOOTER

    @property
    def footer_height(self) -> float:
        """The state's line, and the lines of the result under it."""
        lines = len(getattr(self, "result_lines", []))
        return FOOTER + (RESULT_LINE * lines + 6 if lines else 0.0)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        t = self.scene_theme()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        body = QRectF(0, 0, NODE_WIDTH, self.height)
        missing = self.declaration is None
        outline = QColor(t.accent if self.isSelected() else t.line_strong)
        if missing:
            outline = QColor(t.problem)
        painter.setPen(QPen(outline, 2.0 if self.isSelected() or missing else 1.0))
        painter.setBrush(QColor(t.surface))
        painter.drawRoundedRect(body, 8, 8)
        painter.setPen(QPen(QColor(t.line), 1.0))
        painter.drawLine(QLineF(1, HEADER, NODE_WIDTH - 1, HEADER))
        top = self.height - self.footer_height
        painter.drawLine(QLineF(1, top, NODE_WIDTH - 1, top))
        family = self._scene.font_family
        title = QFont(family)
        title.setPixelSize(13)
        title.setWeight(QFont.Weight.DemiBold)
        small = QFont(family)
        small.setPixelSize(11)
        name = (
            self.declaration.name
            if self.declaration
            else tr("Not installed: {id}").format(id=self.entry.node)
        )
        painter.setFont(title)
        painter.setPen(QColor(t.problem if missing else t.text))
        metrics = QFontMetricsF(title)
        room = NODE_WIDTH - 24 - (16 if self.status.warnings else 0)
        painter.drawText(
            QPointF(12, 18), metrics.elidedText(name, Qt.TextElideMode.ElideRight, room)
        )
        painter.setFont(small)
        painter.setPen(QColor(t.text_faint))
        painter.drawText(QPointF(12, 33), self.key)
        if self.status.warnings:
            self._warning_mark(painter, QPointF(NODE_WIDTH - 18, 14), t)
        inputs, outputs = self._pins()
        painter.setPen(QColor(t.text_muted))
        small_metrics = QFontMetricsF(small)
        for row, (pin_name, pin) in enumerate(inputs.items()):
            y = HEADER + ROW * row + ROW / 2 + 4
            text = pin.label or pin_name
            painter.drawText(
                QPointF(12, y),
                small_metrics.elidedText(
                    text, Qt.TextElideMode.ElideRight, NODE_WIDTH / 2 - 16
                ),
            )
        for row, (pin_name, pin) in enumerate(outputs.items()):
            y = HEADER + ROW * row + ROW / 2 + 4
            text = pin.label or pin_name
            text = small_metrics.elidedText(
                text, Qt.TextElideMode.ElideLeft, NODE_WIDTH / 2 - 16
            )
            width = small_metrics.horizontalAdvance(text)
            painter.drawText(QPointF(NODE_WIDTH - 12 - width, y), text)
        self._footer(painter, t, small)

    def _warning_mark(self, painter: QPainter, centre: QPointF, t: Theme) -> None:
        pen = QPen(QColor(t.caution), 1.5)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(QColor(t.caution_tint))
        path = QPainterPath(QPointF(centre.x(), centre.y() - 6))
        path.lineTo(centre.x() + 6.5, centre.y() + 5)
        path.lineTo(centre.x() - 6.5, centre.y() + 5)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawLine(
            QPointF(centre.x(), centre.y() - 2), QPointF(centre.x(), centre.y() + 1)
        )

    def _footer(self, painter: QPainter, t: Theme, font: QFont) -> None:
        status = self.status
        colour = QColor(state_colour(status.state, t))
        y = self.height - self.footer_height + FOOTER / 2
        centre = QPointF(18, y)
        painter.setPen(QPen(QColor(t.line), 2.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(centre, 6, 6)
        fraction = status.fraction
        if status.state in (State.DONE, State.CACHED, State.WARNING):
            fraction = 1.0
        if fraction is None and status.state is State.RUNNING:
            fraction = 0.08
        if fraction:
            painter.setPen(QPen(colour, 2.2))
            painter.drawArc(
                QRectF(centre.x() - 6, centre.y() - 6, 12, 12),
                90 * 16,
                -int(360 * 16 * max(0.0, min(1.0, fraction))),
            )
        painter.setFont(font)
        painter.setPen(colour if status.state in STATE_SHAPES else QColor(t.text_faint))
        metrics = QFontMetricsF(font)
        painter.drawText(
            QPointF(32, y + 4),
            metrics.elidedText(
                self.state_words(), Qt.TextElideMode.ElideRight, NODE_WIDTH - 44
            ),
        )
        stopped = status.state in (State.FAILED, State.BLOCKED)
        painter.setPen(QColor(t.problem if stopped else t.text))
        for k, line in enumerate(self.result_lines):
            painter.drawText(QPointF(12, y + FOOTER / 2 + 11 + k * RESULT_LINE), line)

    def state_words(self) -> str:
        """The footer's first line: the state, its progress, its warnings."""
        status = self.status
        words = tr(FOOTER_WORDS.get(status.state, status.state.value))
        if status.state is State.RUNNING and status.fraction is not None:
            words += f" {status.fraction * 100:.0f}%"
        if status.phase and status.state is State.RUNNING:
            words += f" · {status.phase}"
        if status.warnings == 1:
            words += " · " + tr("1 warning")
        elif status.warnings:
            words += " · " + tr("{n} warnings").format(n=status.warnings)
        return words

    def set_status(self, status: NodeStatus) -> None:
        """Show another state, and the result or problem that goes with it."""
        lines = []
        if status.message and status.state in SHOWS_MESSAGE:
            small = QFont(self._scene.font_family)
            small.setPixelSize(11)
            lines = wrapped(
                status.message, QFontMetricsF(small), NODE_WIDTH - 24, RESULT_LINES
            )
        grows = len(lines) != len(self.result_lines)
        if grows:
            self.prepareGeometryChange()
        self.status = status
        self.result_lines = lines
        self._tip()
        self.update()
        if grows:
            self._scene.make_room()  # the nodes below keep their distance

    def _tip(self) -> None:
        """The node's name, and its result or its problem in full."""
        if not hasattr(self, "base_tip"):
            return  # routers and viewers keep their own tip
        tip = self.base_tip
        message = getattr(getattr(self, "status", None), "message", "")
        if message:
            tip += f"<p>{esc(message)}</p>"
        self.setToolTip(tip)

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value: Any) -> Any:  # noqa: N802
        if (
            change is QGraphicsItem.GraphicsItemChange.ItemPositionChange
            and self._scene.hand_moving
        ):
            value = self._scene.placed(value)
        if change is QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            self._scene.node_moving(self)
        if change is QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self.update()
        return super().itemChange(change, value)

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        self.pressed_at = self.pos()
        self._scene.hand_moving = True
        if self.status.warnings and QRectF(NODE_WIDTH - 28, 4, 24, 22).contains(
            event.pos()
        ):
            self._scene.warnings_requested.emit(self.key)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        super().mouseReleaseEvent(event)
        self._scene.hand_moving = False
        if self.pressed_at is not None and self.pos() != self.pressed_at:
            self._scene.nodes_dropped(self)
        else:
            self._scene.make_room()  # a result may have come while it was held
        self.pressed_at = None

    def mouseDoubleClickEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        self._scene.node_opened.emit(self.key)
        super().mouseDoubleClickEvent(event)


# ------------------------------------------------------------------ links --


class LinkItem(QGraphicsPathItem):
    """A link between two pins."""

    def __init__(self, scene: PatchScene, link: Link, type_name: str) -> None:
        super().__init__()
        self._scene = scene
        self.link = link
        self.type_name = type_name
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setZValue(0)
        self.setToolTip(
            f"{link.source}.{link.source_pin} → {link.target}.{link.target_pin} "
            f"({type_name})"
        )
        self.refresh()

    def refresh(self) -> None:
        """Follow the two pins."""
        start = self._scene.pin_position(self.link.source, self.link.source_pin, True)
        end = self._scene.pin_position(self.link.target, self.link.target_pin, False)
        if start is None or end is None:
            return
        self.setPath(link_path(start, end, self._scene.prefs.link_shape))
        self.restyle()

    def restyle(self) -> None:
        """Colour of the type; the accent and a thicker line when selected."""
        theme = self._scene.theme
        colour = (
            style(self.type_name, theme).colour
            if self.type_name != "?"
            else theme.problem
        )
        if self.isSelected():
            pen = QPen(QColor(theme.accent), 3.0)
        else:
            pen = QPen(QColor(colour), 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        self.setPen(pen)

    def shape(self) -> QPainterPath:
        stroker = QPainterPathStroker()
        stroker.setWidth(12)
        return stroker.createStroke(self.path())

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value: Any) -> Any:  # noqa: N802
        if change is QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self.restyle()
        return super().itemChange(change, value)

    def mouseDoubleClickEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        """A double-click cuts the link with a router, there."""
        self._scene.router_on_link(self.link, event.scenePos())
        event.accept()


def make_node_item(
    scene: PatchScene, entry: PatchNode, declaration: Declaration | None
) -> NodeItem:
    """The item that draws a node: a node, a router or a viewer."""
    if passive.is_router(entry):
        from mycelia.gui.patch.passive_items import RouterItem

        return RouterItem(scene, entry, declaration)
    if passive.is_viewer(entry):
        from mycelia.gui.patch.passive_items import ViewerItem

        return ViewerItem(scene, entry, declaration)
    return NodeItem(scene, entry, declaration)


# ----------------------------------------------------------------- frames --


class FrameItem(QGraphicsObject):
    """A comment frame: a titled area that groups nodes visually."""

    HANDLE = 12.0

    def __init__(self, scene: PatchScene, frame: Frame) -> None:
        super().__init__()
        self._scene = scene
        self.frame = frame
        self.size = (frame.rect[2], frame.rect[3])
        self.setPos(frame.rect[0], frame.rect[1])
        self.setZValue(-10)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.carried: list[NodeItem] = []
        self.last = self.pos()
        self.resizing = False
        self.pressed_at: QPointF | None = None
        self.setToolTip(tr("Comment frame: double-click to change its title and text"))

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt's name
        return QRectF(-1, -1, self.size[0] + 2, self.size[1] + 2)

    def rect(self) -> tuple[float, float, float, float]:
        """Where the frame is, in scene units."""
        return (self.pos().x(), self.pos().y(), self.size[0], self.size[1])

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        t = self._scene.theme
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(t.accent_tint)
        fill.setAlpha(110 if not t.dark else 140)
        painter.setBrush(fill)
        painter.setPen(
            QPen(
                QColor(t.accent if self.isSelected() else t.line_strong),
                1.2,
                Qt.PenStyle.DashLine,
            )
        )
        painter.drawRoundedRect(QRectF(0, 0, *self.size), 10, 10)
        font = QFont(self._scene.font_family)
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(t.text_muted))
        painter.drawText(QPointF(12, 20), self.frame.title or tr("Untitled frame"))
        if self.frame.text:
            body = QFont(self._scene.font_family)
            body.setPixelSize(12)
            painter.setFont(body)
            painter.setPen(QColor(t.text_muted))
            painter.drawText(
                self.text_rect(),
                int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignLeft),
                self.frame.text,
            )
        painter.setPen(QPen(QColor(t.text_faint), 1.2))
        w, h = self.size
        for k in (4.0, 8.0):
            painter.drawLine(QPointF(w - k, h - 2), QPointF(w - 2, h - k))

    def text_rect(self) -> QRectF:
        """Where the frame's text goes: under the title, across the frame."""
        return QRectF(12, 28, max(40.0, self.size[0] - 24), max(0.0, self.size[1] - 36))

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        w, h = self.size
        self.resizing = QRectF(
            w - self.HANDLE, h - self.HANDLE, self.HANDLE, self.HANDLE
        ).contains(event.pos())
        self.pressed_at = self.pos()
        self.last = self.pos()
        self._scene.hand_moving = True
        bounds = QRectF(self.pos(), QPointF(self.pos().x() + w, self.pos().y() + h))
        self.carried = [
            n for n in self._scene.node_items.values() if bounds.contains(n.body())
        ]
        if self.resizing:
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        if self.resizing:
            self.prepareGeometryChange()
            corner = self._scene.placed(event.pos())
            self.size = (max(120.0, corner.x()), max(60.0, corner.y()))
            self.update()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        self._scene.hand_moving = False
        if self.resizing:
            self.resizing = False
            self._scene.frame_changed(self, [])
            return
        super().mouseReleaseEvent(event)
        if self.pressed_at is not None and self.pos() != self.pressed_at:
            self._scene.frame_changed(self, self.carried)
        self.pressed_at = None

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value: Any) -> Any:  # noqa: N802
        if (
            change is QGraphicsItem.GraphicsItemChange.ItemPositionChange
            and self._scene.hand_moving
        ):
            value = self._scene.placed(value)
        if change is QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            delta = self.pos() - self.last
            self.last = self.pos()
            for node in self.carried:
                if not node.isSelected():
                    node.moveBy(delta.x(), delta.y())
        if change is QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self.update()
        return super().itemChange(change, value)

    def mouseDoubleClickEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        self._scene.frame_rename_requested.emit(self.frame.id)


# ------------------------------------------------------------------ scene --


class PatchScene(QGraphicsScene):
    """The canvas of one patch document."""

    refused = Signal(str)  # why an edit could not be made
    node_opened = Signal(str)
    warnings_requested = Signal(str)
    frame_rename_requested = Signal(str)
    search_requested = Signal(QPointF, object)  # where, and the pin a link started from

    def __init__(
        self,
        document: PatchDocument,
        node_index: NodeIndex,
        theme: Theme,
        font_family: str = "Inter",
        parent: QObject | None = None,
        prefs: EditorPrefs | None = None,
    ) -> None:
        super().__init__(parent)
        self.prefs = prefs or EditorPrefs()
        self.hand_moving = False  # a node or frame is being dragged by hand
        self.lift: dict[str, float] = {}  # how far each node is lowered (make_room)
        self.document = document
        self.node_index = node_index
        self.theme = theme
        self.font_family = font_family
        self.node_items: dict[str, NodeItem] = {}
        self.link_items: list[LinkItem] = []
        self.frame_items: dict[str, FrameItem] = {}
        self.note_items: dict[str, NoteItem] = {}
        self.statuses: dict[str, NodeStatus] = {}
        self.dragging: QGraphicsPathItem | None = None
        self.drag_from: PinItem | None = None
        self.candidates: set[PinItem] = set()
        self.said_why = ""  # what the tool tip says while a link is dragged
        self.setSceneRect(-4000, -3000, 8000, 6000)
        document.changed.connect(self.sync)
        self.sync(document.patch)

    # --------------------------------------------------------- drawing --

    def set_theme(self, theme: Theme) -> None:
        """Redraw everything in another theme."""
        self.theme = theme
        for link in self.link_items:
            link.restyle()
        for note in self.note_items.values():
            note.refresh()
        for viewer in self.viewers():
            viewer.refresh_theme()  # type: ignore[attr-defined]
        self.update()

    def set_prefs(self, prefs: EditorPrefs) -> None:
        """Draw the links in another shape; place what moves next by the grid."""
        self.prefs = prefs
        for link in self.link_items:
            link.refresh()
        self.update()

    def place(self, value: float) -> float:
        """Where a coordinate let go by hand lands (Shift inverts the grid)."""
        return self.prefs.place(value, free_gesture())

    def placed(self, point: QPointF) -> QPointF:
        """A point let go by hand, placed by :meth:`place`."""
        return QPointF(self.place(point.x()), self.place(point.y()))

    def sync(self, patch: Patch) -> None:
        """Make the canvas show ``patch``."""
        selected = {item.key for item in self.node_items.values() if item.isSelected()}
        selected_frames = {
            fid for fid, item in self.frame_items.items() if item.isSelected()
        }
        for key in list(self.node_items):
            if patch.node(key) is None:
                self.removeItem(self.node_items.pop(key))
        lookup = passive.lookup_in(patch, self.node_index.lookup)
        for entry in patch.nodes:
            declaration = lookup(entry)
            item = self.node_items.get(entry.key)
            if item is None:
                item = make_node_item(self, entry, declaration)
                self.addItem(item)
                self.node_items[entry.key] = item
            elif item.entry != entry or (
                item.declaration is not declaration
                and not (passive.is_passive(entry) and item.declaration == declaration)
            ):
                item.rebuild(entry, declaration)
            item.set_status(self.statuses.get(entry.key, NodeStatus()))
            item.setSelected(entry.key in selected)
        for link_item in self.link_items:
            self.removeItem(link_item)
        self.link_items = []
        for link in patch.links:
            source = patch.node(link.source)
            declaration = lookup(source) if source else None
            out = declaration.outputs.get(link.source_pin) if declaration else None
            link_item = LinkItem(self, link, out.type if out else "?")
            self.addItem(link_item)
            self.link_items.append(link_item)
        wanted = {f.id: f for f in editing.frames(patch)}
        for fid in list(self.frame_items):
            if fid not in wanted:
                self.removeItem(self.frame_items.pop(fid))
        for fid, frame in wanted.items():
            existing = self.frame_items.get(fid)
            if existing is not None:
                self.removeItem(existing)
            frame_item = FrameItem(self, frame)
            self.addItem(frame_item)
            frame_item.setSelected(fid in selected_frames)
            self.frame_items[fid] = frame_item
        selected_notes = set(self.selected_notes())
        wanted_notes = {n.id: n for n in editing.notes(patch)}
        for nid in list(self.note_items):
            existing_note = self.note_items.pop(nid)
            self.removeItem(existing_note)
        for nid, note in wanted_notes.items():
            note_item = NoteItem(self, note)
            self.addItem(note_item)
            note_item.setSelected(nid in selected_notes)
            self.note_items[nid] = note_item
        for node_item in self.node_items.values():
            for pin in node_item.pins.values():
                pin.update()
        self.make_room()

    def pin_item(self, key: str, pin: str, output: bool) -> PinItem | None:
        """The item of a pin, if drawn."""
        node = self.node_items.get(key)
        return node.pins.get((pin, output)) if node else None

    def pin_position(self, key: str, pin: str, output: bool) -> QPointF | None:
        """Where a pin is on the canvas."""
        item = self.pin_item(key, pin, output)
        return item.scenePos() if item else None

    def pin_linked(self, key: str, pin: str, output: bool) -> bool:
        """Whether a pin has at least one link."""
        for link in self.document.patch.links:
            if output and (link.source, link.source_pin) == (key, pin):
                return True
            if not output and (link.target, link.target_pin) == (key, pin):
                return True
        return False

    def set_statuses(self, statuses: dict[str, NodeStatus]) -> None:
        """Show the state of each node."""
        self.statuses = dict(statuses)
        for key, item in self.node_items.items():
            item.set_status(self.statuses.get(key, NodeStatus()))

    def set_status(self, key: str, status: NodeStatus) -> None:
        """Show the state of one node."""
        self.statuses[key] = status
        item = self.node_items.get(key)
        if item is not None:
            item.set_status(status)

    # --------------------------------------------------------- queries --

    def selected_keys(self) -> list[str]:
        """The keys of the selected nodes, in patch order."""
        chosen = {i.key for i in self.node_items.values() if i.isSelected()}
        return [n.key for n in self.document.patch.nodes if n.key in chosen]

    def selected_links(self) -> list[Link]:
        """The selected links."""
        return [i.link for i in self.link_items if i.isSelected()]

    def selected_frames(self) -> list[str]:
        """The ids of the selected frames."""
        return [fid for fid, i in self.frame_items.items() if i.isSelected()]

    def selected_notes(self) -> list[str]:
        """The ids of the selected notes."""
        return [nid for nid, i in self.note_items.items() if i.isSelected()]

    def writing(self) -> bool:
        """Whether text is being typed on the canvas (keys belong to it)."""
        return isinstance(self.focusItem(), InlineEditor)

    def select_keys(self, keys: list[str]) -> None:
        """Select exactly these nodes."""
        self.clearSelection()
        for key in keys:
            item = self.node_items.get(key)
            if item is not None:
                item.setSelected(True)

    # ----------------------------------------------------------- edits --

    def edit(self, change: Any, text: str, merge: str = "") -> bool:
        """Apply an edit to the document, or say why it cannot be made."""
        try:
            patch = change(self.document.patch)
        except EditError as problem:
            self.refused.emit(str(problem).capitalize() + ".")
            return False
        self.document.apply(patch, text, merge)
        return True

    def make_room(self) -> None:
        """Keep every node clear of the results shown by the nodes above it.

        A node shows its result under its state and grows taller; the nodes
        below it (those whose width overlaps it) come down by as much, so
        that the distance between them stays what it was. This is a matter
        of drawing only: the patch keeps the places the person gave, and
        when the result goes (a setting changed) the nodes go back up. A
        node's place on the canvas is its place in the patch plus its lift.
        """
        if self.hand_moving:
            return  # never under the hand; the drop asks again
        items = sorted(
            self.node_items.values(),
            key=lambda i: (i.entry.position[1], i.entry.position[0]),
        )
        lift: dict[str, float] = {}
        for k, item in enumerate(items):
            x, y = item.entry.position
            lowest = 0.0
            for above in items[:k]:
                ax, ay = above.entry.position
                beside = ax < x + item.width and ax + above.width > x
                if beside and ay + above.height - above.growth <= y + 0.5:
                    lowest = max(lowest, lift[above.key] + above.growth)
            lift[item.key] = lowest
            target = QPointF(x, y + lowest)
            if item.pos() != target:
                item.setPos(target)
                self.node_moving(item)
        self.lift = lift

    def place_in_patch(self, item: NodeItem) -> tuple[float, float]:
        """Where a node shown where it is now goes in the patch: its lift off.

        The lift is worked out from the nodes that stay, as it will be once
        the node is put down (see :meth:`make_room`).
        """
        x, y = item.pos().x(), item.pos().y()
        lowest = 0.0
        for other in self.node_items.values():
            if other is item or other.isSelected():
                continue
            beside = other.x() < x + item.width and other.x() + other.width > x
            if beside and other.y() + other.height <= y + 0.5:
                lowest = max(lowest, self.lift.get(other.key, 0.0) + other.growth)
        return self.place(x), self.place(y - lowest)  # on the grid, if it snaps

    def node_moving(self, item: NodeItem) -> None:
        """Keep the links of a moving node attached."""
        for link in self.link_items:
            if item.key in (link.link.source, link.link.target):
                link.refresh()

    def nodes_dropped(self, item: NodeItem) -> None:
        """A drag ended: snap, save the new places, maybe insert on a link."""
        moved = {
            i.key: self.place_in_patch(i)
            for i in self.node_items.values()
            if i.isSelected() or i is item
        }
        target = self._link_under(item) if len(moved) == 1 else None
        lookup = self.node_index.lookup

        def change(patch: Patch) -> Patch:
            changed = editing.move_nodes(patch, moved)
            if target is not None:
                changed = editing.insert_on_link(changed, target, item.key, lookup)
            return changed

        if target is not None and self.edit(
            change, tr("Insert {key} on a link").format(key=item.key)
        ):
            return
        self.edit(lambda p: editing.move_nodes(p, moved), tr("Move nodes"))

    def _link_under(self, item: NodeItem) -> Link | None:
        if editing.links_of(self.document.patch, item.key):
            return None
        if passive.is_viewer(item.entry):
            return None  # a viewer has no output: it cannot sit on a link
        centre = item.sceneBoundingRect().center()
        for link in self.link_items:
            if link.shape().contains(centre):
                return link.link
        return None

    def frame_changed(self, frame: FrameItem, carried: list[NodeItem]) -> None:
        """A frame moved or was resized: save it, and the nodes it carried."""
        rect = frame.rect()
        moved = {n.key: self.place_in_patch(n) for n in carried}

        def change(patch: Patch) -> Patch:
            return editing.move_nodes(
                editing.change_frame(patch, frame.frame.id, rect=rect), moved
            )

        self.edit(change, tr("Move frame"))

    def delete_selection(self) -> None:
        """Remove the selected nodes, links, frames and notes, as one step."""
        keys = self.selected_keys()
        links = self.selected_links()
        frames = self.selected_frames()
        notes = self.selected_notes()
        if not (keys or links or frames or notes):
            return

        def change(patch: Patch) -> Patch:
            changed = editing.remove_links(patch, links)
            changed = editing.remove_nodes(changed, keys)
            changed = editing.remove_notes(changed, notes)
            return editing.remove_frames(changed, frames)

        self.edit(change, tr("Delete"))

    # ------------------------------------------------- notes, comments --

    # --------------------------------------------------- routers, viewers --

    def router_on_link(self, link: Link, at: QPointF) -> str | None:
        """Cut a link with a router where it was double-clicked."""
        lookup = self.node_index.lookup
        position = (self.prefs.place(at.x() - 15), self.prefs.place(at.y() - 15))
        made: list[str] = []

        def change(patch: Patch) -> Patch:
            changed, key = editing.insert_router(patch, link, position, lookup)
            made.append(key)
            return changed

        if self.edit(change, tr("Put a router on a link")):
            self.clearSelection()
            self.select_keys(made)
            return made[0]
        return None

    def viewer_resized(self, item: NodeItem) -> None:
        """Save the size a viewer was given."""
        width, height = (float(v) for v in getattr(item, "size", (300.0, 220.0)))
        key = item.key

        def change(patch: Patch) -> Patch:
            changed = editing.set_param(patch, key, "width", width)
            return editing.set_param(changed, key, "height", height)

        self.edit(change, tr("Resize viewer"))

    def viewers(self) -> list[NodeItem]:
        """The viewers on the canvas."""
        return [i for i in self.node_items.values() if passive.is_viewer(i.entry)]

    def refresh_viewers(self, resolve: Any) -> None:
        """Show in each viewer the latest result of what reaches it.

        ``resolve(key)`` gives a node's result folder and whether it is the
        result of the patch as it is now.
        """
        patch = self.document.patch
        for item in self.viewers():
            link = passive.feeding(patch, item.key)
            start = (
                passive.origin(patch, link.source, link.source_pin) if link else None
            )
            if start is None:
                item.forget()  # type: ignore[attr-defined]
                continue
            folder, fresh = resolve(start[0])
            item.show_result(folder, start[1], fresh)  # type: ignore[attr-defined]

    def note_moved(self, item: NoteItem) -> None:
        """A note moved or was resized: save its place."""
        rect = item.rect()
        self.edit(
            lambda p: editing.change_note(p, item.note.id, rect=rect), tr("Move note")
        )

    def note_written(self, item: NoteItem, text: str) -> None:
        """Save what was written in a note; the note grows to show it whole."""
        x, y, w, h = item.rect()
        needed = item.height_for(text, w)
        if needed > h:
            h = self.prefs.place(needed + 4)
            h = max(h, needed)
        self.edit(
            lambda p: editing.change_note(
                p, item.note.id, text=text, rect=(x, y, w, h)
            ),
            tr("Write in a note"),
        )

    def comment_written(self, key: str, text: str) -> None:
        """Save a node's comment."""
        self.edit(lambda p: editing.set_comment(p, key, text), tr("Comment a node"))

    def start_comment(self, key: str) -> InlineEditor | None:
        """Write the comment of a node, in place."""
        item = self.node_items.get(key)
        return item.comment.start_editing() if item is not None else None

    def start_note(self, note_id: str) -> InlineEditor | None:
        """Write in a note, in place."""
        item = self.note_items.get(note_id)
        return item.start_editing() if item is not None else None

    # ----------------------------------------------------- link drawing --

    def is_candidate(self, pin: PinItem) -> bool:
        """Whether a pin would accept the link being drawn."""
        return pin in self.candidates

    def start_link(self, pin: PinItem, at: QPointF) -> None:
        """Begin drawing a link from a pin."""
        origin = pin
        if not pin.output and not pin.pin.multiple:
            # picking up an input's link moves it, as in every node editor
            existing = next(
                (
                    k
                    for k in self.document.patch.links
                    if (k.target, k.target_pin) == (pin.key, pin.name)
                ),
                None,
            )
            if existing is not None:
                source = self.pin_item(existing.source, existing.source_pin, True)
                if source is not None:
                    self.edit(
                        lambda p: editing.remove_links(p, [existing]), tr("Detach link")
                    )
                    origin = source
        self.drag_from = origin
        self.dragging = QGraphicsPathItem()
        pen = QPen(QColor(self.theme.accent), 2.0, Qt.PenStyle.DashLine)
        self.dragging.setPen(pen)
        self.dragging.setZValue(5)
        self.addItem(self.dragging)
        self.candidates = {p for p in self._all_pins() if self._try(origin, p) is None}
        for p in self.candidates:
            p.halo = True
            p.update()
        self._draw_drag(at)

    def _all_pins(self) -> list[PinItem]:
        return [p for n in self.node_items.values() for p in n.pins.values()]

    def _link_between(self, a: PinItem, b: PinItem) -> Link | None:
        if a.output == b.output:
            return None
        out, into = (a, b) if a.output else (b, a)
        return Link(out.key, out.name, into.key, into.name)

    def _try(self, a: PinItem, b: PinItem) -> str | None:
        link = self._link_between(a, b)
        if link is None:
            return tr(
                "a link goes from an output, on the right of a node, to an input, "
                "on the left of another"
            )
        return editing.link_problem(self.document.patch, link, self.node_index.lookup)

    def _draw_drag(self, at: QPointF) -> None:
        if self.dragging is None or self.drag_from is None:
            return
        start = self.drag_from.scenePos()
        shape = self.prefs.link_shape
        if self.drag_from.output:
            self.dragging.setPath(link_path(start, at, shape))
        else:
            self.dragging.setPath(link_path(at, start, shape))

    def mouseMoveEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        if self.dragging is not None:
            self._draw_drag(event.scenePos())
            self._say_why_not(event)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def refusal_at(self, at: QPointF) -> str:
        """While a link is dragged: why the pin under ``at`` would refuse it.

        Empty over a pin that would take the link, or away from any pin.
        """
        origin = self.drag_from
        pin = next(
            (i for i in self.items(at) if isinstance(i, PinItem) and i is not origin),
            None,
        )
        if origin is None or pin is None or pin in self.candidates:
            return ""
        problem = self._try(origin, pin) or ""
        return tr("Not linked: {why}.").format(why=problem) if problem else ""

    def _say_why_not(self, event: QGraphicsSceneMouseEvent) -> None:
        why = self.refusal_at(event.scenePos())
        if why == self.said_why:
            return
        self.said_why = why
        if why:
            QToolTip.showText(event.screenPos(), f"<p>{esc(why)}</p>", event.widget())
        else:
            QToolTip.hideText()

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        if self.dragging is None or self.drag_from is None:
            super().mouseReleaseEvent(event)
            return
        origin = self.drag_from
        self.said_why = ""
        QToolTip.hideText()
        self.removeItem(self.dragging)
        self.dragging = None
        self.drag_from = None
        for p in self.candidates:
            p.halo = False
            p.update()
        self.candidates = set()
        target = next(
            (
                i
                for i in self.items(event.scenePos())
                if isinstance(i, PinItem) and i is not origin
            ),
            None,
        )
        if target is None:
            under = self.items(event.scenePos())
            if not any(isinstance(i, NodeItem) for i in under):
                self.search_requested.emit(event.scenePos(), origin)
            event.accept()
            return
        self.connect_pins(origin, target)
        event.accept()

    def connect_pins(self, a: PinItem, b: PinItem) -> bool:
        """Link two pins, or say why not."""
        problem = self._try(a, b)
        link = self._link_between(a, b)
        if problem or link is None:
            self.refused.emit(tr("Not linked: {why}.").format(why=problem))
            return False
        return self.edit(
            lambda p: editing.add_link(p, link, self.node_index.lookup),
            tr("Link {a} to {b}").format(a=link.source, b=link.target),
        )


def first_compatible(
    declaration: Declaration, type_name: str, want_input: bool
) -> str | None:
    """The first pin of a node that a link of ``type_name`` could use."""
    pins = declaration.inputs if want_input else declaration.outputs
    for name, pin in pins.items():
        ok = (
            passive.accepts(type_name, pin.type)
            if want_input
            else passive.accepts(pin.type, type_name)
        )
        if ok:
            return name
    return None


__all__ = [
    "GRID",
    "FrameItem",
    "LinkItem",
    "NodeItem",
    "NodeStatus",
    "NoteItem",
    "PatchScene",
    "PinItem",
    "first_compatible",
    "snap",
    "state_colour",
]
