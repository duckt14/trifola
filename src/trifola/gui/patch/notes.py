# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Words on the canvas: free notes, and the short comment above a node.

A *note* is a sheet of paper on the canvas, a shade warmer than the nodes,
written in light Markdown (bold, italic, lists, links) and drawn in the
theme's colours. A double-click writes in it, in place; the raw text shows
while writing, the drawn text again once done. A note moves and resizes
like a comment frame and grows to fit what is written.

A node's *comment* is one short line in italics just above it. A
double-click on it, ``Ctrl+Shift+M`` with the node selected, or the
Inspector's *Comment* field writes it.

Writing never changes the patch until it is done (focus leaves, ``Ctrl+Return``
in a note, ``Return`` in a comment); ``Esc`` gives up. Each finished change
is one step of undo. None of this changes what the patch computes.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QCoreApplication, QEvent, QPointF, QRectF, Qt, QTimer, QUrl
from PySide6.QtGui import (
    QAbstractTextDocumentLayout,
    QColor,
    QDesktopServices,
    QFocusEvent,
    QFont,
    QFontMetricsF,
    QKeyEvent,
    QPainter,
    QPalette,
    QPen,
    QTextCursor,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsObject,
    QGraphicsSceneMouseEvent,
    QGraphicsTextItem,
    QStyleOptionGraphicsItem,
    QWidget,
)

from trifola.engine.editing import Note

if TYPE_CHECKING:
    from trifola.gui.patch.scene import NodeItem, PatchScene

NOTE_PADDING = 12.0
NOTE_MIN = (140.0, 56.0)
NOTE_SIZE = (240.0, 120.0)  # a new note
LIST_INDENT = 16.0  # how far a list in a note steps in
COMMENT_HEIGHT = 20.0
COMMENT_GAP = 4.0  # between the comment and the node
COMMENT_EXTRA = 64.0  # how far beyond the node's width a comment may run


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("PatchNotes", text)


# ------------------------------------------------------------------ editor --


class InlineEditor(QGraphicsTextItem):
    """Text typed in place on the canvas.

    ``done`` is called once, after the event that ends the writing, with
    whether to keep the text and the text itself.
    """

    def __init__(
        self,
        text: str,
        width: float,
        font: QFont,
        colour: str,
        single_line: bool,
        done: Callable[[bool, str], None],
        parent: QGraphicsItem | None = None,
    ) -> None:
        super().__init__(parent)
        self.single_line = single_line
        self.done = done
        self.finished = False
        self.setFont(font)
        self.setDefaultTextColor(QColor(colour))
        self.setPlainText(text)
        self.setTextWidth(width)
        self.document().setDocumentMargin(0)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextEditorInteraction)
        self.setZValue(10)

    def begin(self) -> None:
        """Take the keyboard, the cursor at the end of the text."""
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.setTextCursor(cursor)

    def sceneEvent(self, event: QEvent) -> bool:  # noqa: N802 - Qt's name
        """Claim Return, Ctrl+Return and Esc before the window's shortcuts."""
        if (
            event.type() == QEvent.Type.ShortcutOverride
            and isinstance(event, QKeyEvent)
            and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape)
        ):
            event.accept()
            return True
        return super().sceneEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt's name
        """Esc gives up; Return (Ctrl+Return in a note) keeps."""
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.finish(False)
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (
            self.single_line or event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self.finish(True)
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event: QFocusEvent) -> None:  # noqa: N802 - Qt's name
        """Leaving the text keeps it."""
        super().focusOutEvent(event)
        if event.reason() is not Qt.FocusReason.PopupFocusReason:
            self.finish(True)

    def finish(self, keep: bool) -> None:
        """End the writing; the patch changes after this event is over."""
        if self.finished:
            return
        self.finished = True
        text = self.toPlainText()
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        QTimer.singleShot(0, lambda: self.done(keep, text))


# ------------------------------------------------------------------- notes --


def note_font(family: str) -> QFont:
    """The type of a note's text."""
    font = QFont(family)
    font.setPixelSize(13)
    return font


class NoteItem(QGraphicsObject):
    """A free note on the canvas."""

    HANDLE = 12.0

    def __init__(self, scene: PatchScene, note: Note) -> None:
        super().__init__()
        self._scene = scene
        self.note = note
        self.size = (note.rect[2], note.rect[3])
        self.setPos(note.rect[0], note.rect[1])
        self.setZValue(-5)
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
            | QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges
        )
        self.resizing = False
        self.pressed_at: QPointF | None = None
        self.editor: InlineEditor | None = None
        self.text_document = QTextDocument()
        self.text_document.setDocumentMargin(0)
        self._lay_out()
        self.setToolTip(tr("Note: double-click to write (light Markdown)"))

    # ---------------------------------------------------------- drawing --

    def _lay_out(self) -> None:
        document = self.text_document
        document.setDefaultFont(note_font(self._scene.font_family))
        document.setIndentWidth(LIST_INDENT)
        document.setMarkdown(self.note.text)
        document.setTextWidth(max(10.0, self.size[0] - 2 * NOTE_PADDING))

    def height_for(self, text: str, width: float) -> float:
        """How tall a note of this width must be to show ``text`` whole."""
        probe = QTextDocument()
        probe.setDocumentMargin(0)
        probe.setDefaultFont(note_font(self._scene.font_family))
        probe.setIndentWidth(LIST_INDENT)
        probe.setMarkdown(text)
        probe.setTextWidth(max(10.0, width - 2 * NOTE_PADDING))
        return float(probe.size().height()) + 2 * NOTE_PADDING

    def refresh(self) -> None:
        """Draw again (another theme, another size)."""
        self._lay_out()
        self.update()

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt's name
        """The sheet, and a little room for its shadow line."""
        return QRectF(-1, -1, self.size[0] + 3, self.size[1] + 3)

    def rect(self) -> tuple[float, float, float, float]:
        """Where the note is, in scene units."""
        return (self.pos().x(), self.pos().y(), self.size[0], self.size[1])

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        """The sheet, a folded corner, and the text drawn from its Markdown."""
        t = self._scene.theme
        w, h = self.size
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fold = 12.0
        sheet = QRectF(0, 0, w, h)
        painter.setPen(Qt.PenStyle.NoPen)
        shade = QColor(t.note_line)
        shade.setAlpha(90)
        painter.setBrush(shade)
        painter.drawRoundedRect(sheet.translated(1.5, 1.5), 6, 6)
        painter.setBrush(QColor(t.note))
        painter.setPen(
            QPen(QColor(t.accent if self.isSelected() else t.note_line), 1.2)
        )
        painter.drawRoundedRect(sheet, 6, 6)
        painter.setPen(QPen(QColor(t.note_line), 1.0))
        painter.drawLine(QPointF(w - fold, 1), QPointF(w - 1, fold))
        painter.setPen(QPen(QColor(t.text_faint), 1.2))
        for k in (4.0, 8.0):
            painter.drawLine(QPointF(w - k, h - 2), QPointF(w - 2, h - k))
        if self.editor is not None:
            return
        painter.save()
        painter.setClipRect(sheet.adjusted(1, 1, -1, -1))
        painter.translate(NOTE_PADDING, NOTE_PADDING)
        if self.note.text.strip():
            context = QAbstractTextDocumentLayout.PaintContext()
            palette = QPalette()
            palette.setColor(QPalette.ColorRole.Text, QColor(t.text))
            palette.setColor(QPalette.ColorRole.Link, QColor(t.accent))
            context.palette = palette
            self.text_document.documentLayout().draw(painter, context)
        else:
            font = note_font(self._scene.font_family)
            font.setItalic(True)
            painter.setFont(font)
            painter.setPen(QColor(t.text_faint))
            painter.drawText(
                QRectF(0, 0, w - 2 * NOTE_PADDING, h - 2 * NOTE_PADDING),
                Qt.TextFlag.TextWordWrap,
                tr("Double-click to write a note"),
            )
        painter.restore()

    # ---------------------------------------------------------- gestures --

    def anchor_at(self, point: QPointF) -> str:
        """The link under a point of the note, if any."""
        inside = point - QPointF(NOTE_PADDING, NOTE_PADDING)
        return str(self.text_document.documentLayout().anchorAt(inside))

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        """Press on the corner to resize, anywhere else to move."""
        w, h = self.size
        self.resizing = QRectF(
            w - self.HANDLE, h - self.HANDLE, self.HANDLE, self.HANDLE
        ).contains(event.pos())
        self.pressed_at = self.pos()
        self._scene.hand_moving = True
        if self.resizing:
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        """Resize from the corner, or move."""
        if self.resizing:
            self.prepareGeometryChange()
            corner = self._scene.placed(event.pos())
            self.size = (max(NOTE_MIN[0], corner.x()), max(NOTE_MIN[1], corner.y()))
            self._lay_out()
            self.update()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        """Save a move or a new size; a click on a link opens it."""
        self._scene.hand_moving = False
        if self.resizing:
            self.resizing = False
            self._scene.note_moved(self)
            return
        super().mouseReleaseEvent(event)
        if self.pressed_at is not None and self.pos() != self.pressed_at:
            self._scene.note_moved(self)
        elif event.button() is Qt.MouseButton.LeftButton and self.editor is None:
            link = self.anchor_at(event.pos())
            if link:
                QDesktopServices.openUrl(QUrl(link))
        self.pressed_at = None

    def itemChange(self, change: QGraphicsItem.GraphicsItemChange, value: Any) -> Any:  # noqa: N802
        """Snap by the grid while dragged by hand; redraw the selection."""
        if (
            change is QGraphicsItem.GraphicsItemChange.ItemPositionChange
            and self._scene.hand_moving
        ):
            value = self._scene.placed(value)
        if change is QGraphicsItem.GraphicsItemChange.ItemSelectedHasChanged:
            self.update()
        return super().itemChange(change, value)

    def mouseDoubleClickEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        """Write in the note."""
        self.start_editing()
        event.accept()

    def start_editing(self) -> InlineEditor:
        """Show the raw text, ready for typing."""
        if self.editor is not None:
            return self.editor
        t = self._scene.theme
        editor = InlineEditor(
            self.note.text,
            self.size[0] - 2 * NOTE_PADDING,
            note_font(self._scene.font_family),
            t.text,
            single_line=False,
            done=self._done,
            parent=self,
        )
        editor.setPos(NOTE_PADDING, NOTE_PADDING)
        self.editor = editor
        self.update()
        editor.begin()
        return editor

    def _done(self, keep: bool, text: str) -> None:
        editor, self.editor = self.editor, None
        if editor is not None and editor.scene() is not None:
            editor.scene().removeItem(editor)
        self.update()
        if keep and text != self.note.text:
            self._scene.note_written(self, text)


# ----------------------------------------------------------------- comment --


def comment_font(family: str) -> QFont:
    """The type of a node's comment."""
    font = QFont(family)
    font.setPixelSize(12)
    font.setItalic(True)
    return font


class CommentItem(QGraphicsItem):
    """The short line in italics above a node."""

    def __init__(self, node: NodeItem) -> None:
        super().__init__(node)
        self.node = node
        self.text = ""
        self.editor: InlineEditor | None = None
        self.setPos(0, -COMMENT_HEIGHT - COMMENT_GAP)
        self.setAcceptHoverEvents(True)
        self.setVisible(False)

    @property
    def width(self) -> float:
        """How far the line may run."""
        from trifola.gui.patch.scene import NODE_WIDTH

        return NODE_WIDTH + COMMENT_EXTRA

    def set_text(self, text: str) -> None:
        """Show another comment (none hides the line)."""
        self.prepareGeometryChange()
        self.text = text
        self.setToolTip(text if text else "")
        self.setVisible(bool(text) or self.editor is not None)
        self.update()

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt's name
        """One line, a little wider than the node."""
        return QRectF(0, 0, self.width, COMMENT_HEIGHT)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionGraphicsItem,
        widget: QWidget | None = None,
    ) -> None:
        """The comment, cut with an ellipsis if it does not fit."""
        if self.editor is not None or not self.text:
            return
        scene = self.node.scene_object()
        font = comment_font(scene.font_family)
        painter.setFont(font)
        painter.setPen(QColor(scene.theme.text_muted))
        metrics = QFontMetricsF(font)
        shown = metrics.elidedText(
            self.text, Qt.TextElideMode.ElideRight, self.width - 4
        )
        painter.drawText(QPointF(2, COMMENT_HEIGHT - 6), shown)

    def mouseDoubleClickEvent(self, event: QGraphicsSceneMouseEvent) -> None:  # noqa: N802
        """Write the comment."""
        self.start_editing()
        event.accept()

    def start_editing(self) -> InlineEditor:
        """Show the comment ready for typing, in place."""
        if self.editor is not None:
            return self.editor
        scene = self.node.scene_object()
        editor = InlineEditor(
            self.text,
            self.width,
            comment_font(scene.font_family),
            scene.theme.text,
            single_line=True,
            done=self._done,
            parent=self,
        )
        editor.setPos(0, 1)
        self.editor = editor
        self.setVisible(True)
        self.update()
        editor.begin()
        return editor

    def _done(self, keep: bool, text: str) -> None:
        editor, self.editor = self.editor, None
        if editor is not None and editor.scene() is not None:
            editor.scene().removeItem(editor)
        self.setVisible(bool(self.text))
        self.update()
        if keep and " ".join(text.split()) != self.text:
            self.node.scene_object().comment_written(self.node.key, text)


__all__ = [
    "COMMENT_GAP",
    "COMMENT_HEIGHT",
    "NOTE_SIZE",
    "CommentItem",
    "InlineEditor",
    "NoteItem",
]
