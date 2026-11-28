"""Panels that can be closed, reopened and expanded, in every section.

A *panel* is one of the areas beside a section's main content: the Preview
and the Inspector beside the canvas, the list of sessions, the review sheet,
the list of reports. Each has two small buttons, at the top right:

* **expand**: the panel takes the whole section (the other areas step
  aside); the same button, Esc or a double-click on its header brings them
  back;
* **close**: the panel folds into a thin *rail* at its edge, with its name;
  a click on the rail opens it again, at the size it had.

Where a panel already has a row with its title (the Preview, the review
sheet, the side lists), the buttons sit at the end of that row; otherwise
the panel gets a slim header of its own. A splitter never loses its last
open panel. What is closed and how wide each area is are remembered, per
section, in the general settings (``panels`` in settings.json).
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import (
    QCoreApplication,
    QObject,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QEnterEvent,
    QIcon,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QSizePolicy,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mycelia.core import settings
from mycelia.gui.theme import LIGHT, Theme
from mycelia.gui.widgets import label

KEY = "panels"
RAIL = 26  # the width (or height) of a closed panel's rail
SAVE_DELAY_MS = 400


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("Panels", text)


# ------------------------------------------------------------------ icons --


def glyph(shape: str, colour: str, size: int = 14, ratio: float = 2.0) -> QIcon:
    """The small line drawings of the panel buttons."""
    image = QPixmap(int(size * ratio), int(size * ratio))
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(colour), 1.4)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    s = float(size)

    def line(x1: float, y1: float, x2: float, y2: float) -> None:
        painter.drawLine(QPointF(s * x1, s * y1), QPointF(s * x2, s * y2))

    if shape == "close":
        line(0.28, 0.28, 0.72, 0.72)
        line(0.72, 0.28, 0.28, 0.72)
    elif shape == "expand":  # two corners pulled outwards
        line(0.2, 0.42, 0.2, 0.2)
        line(0.2, 0.2, 0.42, 0.2)
        line(0.58, 0.8, 0.8, 0.8)
        line(0.8, 0.8, 0.8, 0.58)
        line(0.2, 0.2, 0.44, 0.44)
        line(0.8, 0.8, 0.56, 0.56)
    else:  # "restore": two corners pushed inwards
        line(0.44, 0.22, 0.44, 0.44)
        line(0.44, 0.44, 0.22, 0.44)
        line(0.56, 0.78, 0.56, 0.56)
        line(0.56, 0.56, 0.78, 0.56)
        line(0.2, 0.2, 0.44, 0.44)
        line(0.8, 0.8, 0.56, 0.56)
    painter.end()
    return QIcon(image)


# ----------------------------------------------------------------- pieces --


class PanelControls(QWidget):
    """The expand and close buttons of a panel."""

    def __init__(self, panel: Panel) -> None:
        super().__init__()
        self.panel = panel
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self.expand_button = self._button(panel.toggle_expanded)
        self.close_button = self._button(panel.close_panel)
        layout.addWidget(self.expand_button)
        layout.addWidget(self.close_button)
        self.close_button.setVisible(panel.closable)
        self.refresh()

    def _button(self, slot: Any) -> QToolButton:
        b = QToolButton()
        b.setObjectName("panelButton")
        b.setAutoRaise(True)
        b.setIconSize(QSize(14, 14))
        b.setFixedSize(QSize(22, 22))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(lambda _c=False: slot())
        return b

    def refresh(self) -> None:
        """Icons, tips and availability for the panel's current state."""
        t = self.panel.theme
        expanded = self.panel.expanded
        self.expand_button.setIcon(
            glyph("restore" if expanded else "expand", t.text_muted)
        )
        name = self.panel.title
        self.expand_button.setToolTip(
            tr("Bring the other areas back (Esc)")
            if expanded
            else tr("Expand {name} to the whole section").format(name=name)
        )
        self.expand_button.setAccessibleName(
            tr("Restore {name}").format(name=name)
            if expanded
            else tr("Expand {name}").format(name=name)
        )
        self.close_button.setIcon(glyph("close", t.text_muted))
        can = self.panel.can_close()
        self.close_button.setEnabled(can)
        self.close_button.setToolTip(
            tr("Close {name}: a click on its rail opens it again").format(name=name)
            if can
            else tr("The last open panel of this area stays open")
        )
        self.close_button.setAccessibleName(tr("Close {name}").format(name=name))


class PanelHeader(QFrame):
    """A slim header for a panel that has no title row of its own."""

    def __init__(self, panel: Panel) -> None:
        super().__init__()
        self.panel = panel
        self.setObjectName("panelHeader")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 3, 6, 3)
        layout.setSpacing(6)
        self.title = label(panel.title, "panelTitle")
        layout.addWidget(self.title)
        layout.addStretch(1)
        layout.addWidget(panel.controls)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        self.panel.toggle_expanded()
        event.accept()


class Rail(QWidget):
    """What is left of a closed panel: a thin strip with its name."""

    def __init__(self, panel: Panel) -> None:
        super().__init__()
        self.panel = panel
        self.hovered = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(tr("Open {name}").format(name=panel.title))
        self.setToolTip(tr("Open {name}").format(name=panel.title))
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    @property
    def vertical(self) -> bool:
        """Whether the rail stands upright (its panel sits beside the others)."""
        splitter = self.panel.splitter()
        return splitter is None or splitter.orientation() is Qt.Orientation.Horizontal

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        """A thin strip along the panel's edge."""
        return QSize(RAIL, 120) if self.vertical else QSize(120, RAIL)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt's name
        """Never thinner than the rail."""
        return QSize(RAIL, RAIL)

    def enterEvent(self, event: QEnterEvent) -> None:  # noqa: N802 - Qt's name
        """Light up under the pointer."""
        self.hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt's name
        """Go quiet again."""
        self.hovered = False
        self.update()
        super().leaveEvent(event)  # type: ignore[arg-type]

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        """A click opens the panel."""
        if event.button() is Qt.MouseButton.LeftButton:
            self.panel.open_panel()
        event.accept()

    def keyPressEvent(self, event: Any) -> None:  # noqa: N802 - Qt's name
        """Return or Space opens the panel, for the keyboard."""
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.panel.open_panel()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt's name
        """The strip, and the panel's name along it."""
        t = self.panel.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = t.accent_tint if self.hovered else t.raised
        painter.fillRect(self.rect(), QColor(fill))
        painter.setPen(QPen(QColor(t.line), 1))
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.drawRect(r)
        font = painter.font()
        font.setPixelSize(12)
        font.setWeight(font.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(t.accent if self.hovered else t.text_muted))
        text = self.panel.title
        if self.vertical:
            painter.translate(self.width() / 2 - 4, 14)
            painter.rotate(90)
            painter.drawText(QPointF(0, 0), text)
        else:
            painter.drawText(QPointF(12, self.height() / 2 + 4), text)
        painter.end()


class Panel(QWidget):
    """One closable, expandable area of a section."""

    def __init__(
        self,
        group: PanelGroup,
        key: str,
        title: str,
        content: QWidget,
        header: bool = True,
        closable: bool = True,
    ) -> None:
        super().__init__()
        self.group = group
        self.key = key
        self.title = title
        self.content = content
        self.closable = closable
        self.closed = False
        self.remembered: list[int] | None = None
        self.setObjectName(f"panel_{key}")
        self.controls = PanelControls(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.body = QWidget()
        body = QVBoxLayout(self.body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self.header = PanelHeader(self) if header else None
        if self.header is not None:
            body.addWidget(self.header)
        body.addWidget(content, 1)
        self.rail = Rail(self)
        self.rail.hide()
        layout.addWidget(self.body, 1)
        layout.addWidget(self.rail, 1)
        group.add(self)

    # ---------------------------------------------------------- queries --

    @property
    def theme(self) -> Theme:
        """The theme the group draws in."""
        return self.group.theme

    @property
    def expanded(self) -> bool:
        """Whether this panel has the whole section."""
        return self.group.expanded is self

    def splitter(self) -> QSplitter | None:
        """The splitter the panel sits in, if any."""
        parent = self.parentWidget()
        return parent if isinstance(parent, QSplitter) else None

    def siblings(self) -> list[QWidget]:
        """The other areas of the panel's splitter."""
        splitter = self.splitter()
        if splitter is None:
            return []
        areas = [splitter.widget(i) for i in range(splitter.count())]
        return [w for w in areas if w is not None and w is not self]

    def can_close(self) -> bool:
        """Whether closing would leave the splitter something open."""
        if not self.closable:
            return False
        return any(not (isinstance(w, Panel) and w.closed) for w in self.siblings())

    # ----------------------------------------------------------- gestures --

    def toggle_expanded(self) -> None:
        """Expand, or bring the others back."""
        if self.expanded:
            self.group.restore()
        else:
            self.group.expand(self)

    def close_panel(self) -> None:
        """Fold into the rail."""
        self.group.close(self)

    def open_panel(self) -> None:
        """Unfold from the rail."""
        self.group.open(self)

    def show_closed(self, closed: bool) -> None:
        """Show the body or the rail, and let the splitter shrink the slot."""
        self.closed = closed
        self.body.setVisible(not closed)
        self.rail.setVisible(closed)
        big = 16_777_215
        if closed:
            if self.rail.vertical:
                self.setMaximumWidth(RAIL)
                self.setMaximumHeight(big)
            else:
                self.setMaximumHeight(RAIL)
                self.setMaximumWidth(big)
            self.setSizePolicy(
                QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred
            )
        else:
            self.setMaximumWidth(big)
            self.setMaximumHeight(big)


# ------------------------------------------------------------------ group --


class PanelGroup(QObject):
    """The panels of one section: who is closed, who is expanded, sizes."""

    changed = Signal()

    def __init__(self, name: str, root: QWidget, theme: Theme | None = None) -> None:
        super().__init__(root)
        self.name = name
        self.root = root
        self.theme = theme or LIGHT
        self.panels: dict[str, Panel] = {}
        self.splitters: dict[str, QSplitter] = {}
        self.expanded: Panel | None = None
        self.stepped_aside: list[QWidget] = []
        self.saved = self._load()
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(SAVE_DELAY_MS)
        self.save_timer.timeout.connect(self.save)
        self.escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), root)
        self.escape.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.escape.setEnabled(False)
        self.escape.activated.connect(self.restore)

    # ------------------------------------------------------------ set-up --

    def add(self, panel: Panel) -> None:
        """Called by each panel as it is made."""
        self.panels[panel.key] = panel

    def splitter(self, name: str, splitter: QSplitter) -> QSplitter:
        """Remember a splitter's sizes under ``name``; restore them now."""
        self.splitters[name] = splitter
        sizes = self.saved.get("sizes", {}).get(name)
        if (
            isinstance(sizes, list)
            and len(sizes) == splitter.count()
            and all(isinstance(v, int) and v >= 0 for v in sizes)
            and sum(sizes) > 0
        ):
            splitter.setSizes(sizes)
        splitter.splitterMoved.connect(lambda *_: self.save_timer.start())
        return splitter

    def ready(self) -> None:
        """After every panel and splitter is in place: close what was closed."""
        for key in self.saved.get("closed", []):
            panel = self.panels.get(key)
            if panel is not None and panel.can_close():
                self.close(panel, save=False)
        self._refresh()

    def _load(self) -> dict[str, Any]:
        everything = settings.get(KEY, {})
        mine = everything.get(self.name) if isinstance(everything, dict) else None
        return mine if isinstance(mine, dict) else {}

    # ----------------------------------------------------------- closing --

    def close(self, panel: Panel, save: bool = True) -> None:
        """Fold a panel into its rail; the space goes to its neighbours."""
        if panel.closed or not panel.can_close():
            return
        if self.expanded is not None:
            self.restore()
        splitter = panel.splitter()
        if splitter is not None:
            sizes = splitter.sizes()
            panel.remembered = list(sizes)
            index = splitter.indexOf(panel)
            panel.show_closed(True)
            freed = max(0, sizes[index] - RAIL)
            sizes[index] = RAIL
            receiver = self._receiver(splitter, index, sizes)
            if receiver is not None:
                sizes[receiver] += freed
            splitter.setSizes(sizes)
        else:
            panel.show_closed(True)
        self._refresh()
        if save:
            self.save()

    def open(self, panel: Panel, save: bool = True) -> None:
        """Unfold a panel, at the size it had."""
        if not panel.closed:
            return
        panel.show_closed(False)
        splitter = panel.splitter()
        if splitter is not None:
            layout = panel.layout()
            if layout is not None:
                layout.activate()  # the body's sizes count again before resizing
            remembered = panel.remembered
            if remembered is not None and len(remembered) == splitter.count():
                splitter.setSizes(remembered)
            else:
                count = splitter.count()
                total = sum(splitter.sizes())
                splitter.setSizes([total // count] * count)
        panel.remembered = None
        self._refresh()
        if save:
            self.save()

    def open_all(self) -> None:
        """Bring back every panel of the section (and leave any expansion)."""
        if self.expanded is not None:
            self.restore()
        for panel in self.panels.values():
            if panel.closed:
                self.open(panel, save=False)
        self.save()

    @staticmethod
    def _receiver(splitter: QSplitter, index: int, sizes: list[int]) -> int | None:
        """The open neighbour that takes a closed panel's space: the largest."""
        best: int | None = None
        for i in range(splitter.count()):
            widget = splitter.widget(i)
            if i == index or (isinstance(widget, Panel) and widget.closed):
                continue
            if best is None or sizes[i] > sizes[best]:
                best = i
        return best

    # --------------------------------------------------------- expanding --

    def expand(self, panel: Panel) -> None:
        """Give a panel the whole section: everything around it steps aside."""
        if self.expanded is not None:
            self.restore()
        if panel.closed:
            self.open(panel)
        aside: list[QWidget] = []
        child: QWidget = panel
        parent = child.parentWidget()
        while parent is not None and child is not self.root:
            if isinstance(parent, QSplitter):
                for i in range(parent.count()):
                    other = parent.widget(i)
                    if (
                        other is not None
                        and other is not child
                        and not other.isHidden()
                    ):
                        other.hide()
                        aside.append(other)
            child, parent = parent, parent.parentWidget()
        self.stepped_aside = aside
        self.expanded = panel
        self.escape.setEnabled(True)
        self._refresh()

    def restore(self) -> None:
        """Bring back what stepped aside for an expanded panel."""
        for widget in self.stepped_aside:
            widget.show()
        self.stepped_aside = []
        self.expanded = None
        self.escape.setEnabled(False)
        self._refresh()

    # ------------------------------------------------------------ saving --

    def state(self) -> dict[str, Any]:
        """What is remembered: the closed panels and each splitter's sizes.

        A splitter with a closed panel, or one whose areas stepped aside,
        keeps the sizes saved before, so reopening finds a sensible width.
        """
        sizes: dict[str, list[int]] = dict(self.saved.get("sizes", {}))
        for name, splitter in self.splitters.items():
            found = [splitter.widget(i) for i in range(splitter.count())]
            areas = [w for w in found if w is not None]
            folded = any(isinstance(w, Panel) and w.closed for w in areas)
            hidden = any(not w.isVisibleTo(splitter) for w in areas)
            if not folded and not hidden and sum(splitter.sizes()) > 0:
                sizes[name] = splitter.sizes()
        return {
            "closed": sorted(k for k, p in self.panels.items() if p.closed),
            "sizes": sizes,
        }

    def save(self) -> None:
        """Write the layout to the general settings."""
        if self.expanded is not None:
            return
        self.saved = self.state()
        everything = settings.get(KEY, {})
        everything = dict(everything) if isinstance(everything, dict) else {}
        everything[self.name] = self.saved
        settings.put(KEY, everything)

    # ------------------------------------------------------------- theme --

    def set_theme(self, theme: Theme) -> None:
        """Redraw buttons and rails in another theme."""
        self.theme = theme
        self._refresh()

    def _refresh(self) -> None:
        for panel in self.panels.values():
            panel.controls.refresh()
            panel.rail.update()
        self.changed.emit()


__all__ = ["RAIL", "Panel", "PanelControls", "PanelGroup", "Rail", "glyph"]
