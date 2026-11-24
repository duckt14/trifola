"""Small building blocks shared by the sections."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


def restyle(widget: QWidget, **properties: object) -> None:
    """Set dynamic properties and let the stylesheet see them."""
    for name, value in properties.items():
        widget.setProperty(name, value)
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)


def label(
    text: str = "",
    role: str | None = None,
    wrap: bool = False,
    selectable: bool = False,
) -> QLabel:
    """A label with a typographic role: title, heading, subheading, muted."""
    widget = QLabel(text)
    if role:
        widget.setObjectName(role)
    widget.setWordWrap(wrap)
    if selectable:
        widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return widget


def badge(text: str, kind: str = "auto") -> QLabel:
    """A small tag: who decided a field, a status in words."""
    widget = QLabel(text)
    widget.setObjectName("badge")
    widget.setProperty("kind", kind)
    widget.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    return widget


def rule() -> QFrame:
    """A hairline between two groups."""
    line = QFrame()
    line.setObjectName("rule")
    return line


def button(
    text: str,
    primary: bool = False,
    link: bool = False,
    clicked: Callable[[], object] | None = None,
) -> QPushButton:
    """A button; at most one primary per view."""
    widget = QPushButton(text)
    if primary:
        widget.setObjectName("primary")
    elif link:
        widget.setObjectName("link")
        widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if clicked is not None:
        widget.clicked.connect(lambda _checked=False: clicked())
    return widget


class Card(QFrame):
    """A bordered group with a vertical layout."""

    def __init__(self, parent: QWidget | None = None, spacing: int = 6) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(12, 10, 12, 10)
        self.body.setSpacing(spacing)


class Banner(QFrame):
    """A line of information with an optional action, never a modal box."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("banner")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        self.text = label(wrap=True)
        self.action = QPushButton()
        self.action.hide()
        layout.addWidget(self.text, 1)
        layout.addWidget(self.action)
        self._callback: Callable[[], object] | None = None
        self.action.clicked.connect(self._act)
        self.hide()

    def show_message(
        self,
        text: str,
        kind: str = "caution",
        action: str = "",
        callback: Callable[[], object] | None = None,
    ) -> None:
        """Show a message; ``kind`` is caution, problem, good or info."""
        restyle(self, kind=kind)
        self.text.setText(text)
        self._callback = callback
        self.action.setText(action)
        self.action.setVisible(bool(action and callback))
        self.show()

    def _act(self) -> None:
        if self._callback is not None:
            self._callback()


class Paragraph(QLabel):
    """Wrapped text that always gets the height it needs.

    A wrapped label placed in a layout with an alignment gets the height of
    one line, and its text is cut above and below; this one asks for the
    height its width needs whenever the width, the font or the style change.
    """

    def __init__(self, text: str = "", role: str | None = None, width: int = 0) -> None:
        super().__init__(text)
        if role:
            self.setObjectName(role)
        self.setWordWrap(True)
        if width:
            self.setFixedWidth(width)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)

    def fit(self) -> None:
        """Ask for the height the text needs at the current width."""
        width = self.width() if self.width() > 0 else self.sizeHint().width()
        self.setMinimumHeight(self.heightForWidth(width))

    def setText(self, text: str) -> None:  # noqa: N802 - Qt's name
        """Change the text and fit it."""
        super().setText(text)
        self.fit()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt's name
        """Fit after a change of width."""
        super().resizeEvent(event)
        self.fit()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt's name
        """Fit after a change of font or style (a theme switch)."""
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self.fit()


def centred(widget: QWidget) -> QHBoxLayout:
    """A row that centres a widget without giving it an alignment."""
    row = QHBoxLayout()
    row.addStretch(1)
    row.addWidget(widget)
    row.addStretch(1)
    return row


class EmptyState(QWidget):
    """What a view shows when it has nothing yet: an invitation, not an apology."""

    def __init__(self, title: str, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.addStretch(1)
        self.title = label(title, "heading")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.text = Paragraph(text, "muted", width=460)
        self.text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.title, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addLayout(centred(self.text))
        self.buttons = QHBoxLayout()
        self.buttons.addStretch(1)
        layout.addSpacing(8)
        layout.addLayout(self.buttons)
        layout.addStretch(2)

    def add_button(self, widget: QPushButton) -> None:
        """Add an action under the text."""
        self.buttons.insertWidget(self.buttons.count(), widget)
        self.buttons.addStretch(1)


THIN_SPACE = "\u2009"


def duration(seconds: float | None) -> str:
    """A duration for people: 45 s, 12 min 03 s, 3 h 20 min, 2 d 4 h."""
    if seconds is None or seconds != seconds or seconds < 0:
        return "—"
    s = round(seconds)
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min {s % 60:02d} s"
    if s < 86400:
        return f"{s // 3600} h {(s % 3600) // 60:02d} min"
    return f"{s // 86400} d {(s % 86400) // 3600} h"


def number(value: float | None, digits: int = 3) -> str:
    """A number for people, with a thin grouping for large values."""
    if value is None or value != value:
        return "—"
    size = abs(value)
    if size == 0:
        return "0"
    if size >= 10000:
        return f"{value:,.0f}".replace(",", THIN_SPACE)
    if size >= 100:
        return f"{value:.1f}"
    return f"{value:.{digits}g}"
