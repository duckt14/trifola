# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Settings: the theme, the patch editor and the default Python environment.

The environment list is built in the background: probing every interpreter
takes a few seconds. MYCELIA never installs anything by itself; for an
environment without the kit it shows the command that installs it.
"""

from __future__ import annotations

import shlex

from PySide6.QtCore import QCoreApplication, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QHBoxLayout,
    QLineEdit,
    QRadioButton,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mycelia.core import settings
from mycelia.engine import environments
from mycelia.engine.environments import Environment
from mycelia.gui import icons
from mycelia.gui.patch.prefs import EditorPrefs, EditorSettings, LinkShape, link_path
from mycelia.gui.sections.data import ROLE, table
from mycelia.gui.state import AppState
from mycelia.gui.tasks import Tasks
from mycelia.gui.theme import Mode, Theme, ThemeManager
from mycelia.gui.widgets import Banner, Card, button, label


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("SettingsSection", text)


class LinkSample(QWidget):
    """Two small nodes and a link between them, in the chosen shape."""

    def __init__(self, theme: Theme, prefs: EditorPrefs) -> None:
        super().__init__()
        self.theme = theme
        self.prefs = prefs
        self.setFixedSize(QSize(232, 76))
        self.setAccessibleName(tr("Link shape sample"))

    def show_prefs(self, prefs: EditorPrefs, theme: Theme | None = None) -> None:
        """Draw again with other preferences or another theme."""
        self.prefs = prefs
        if theme is not None:
            self.theme = theme
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt's name
        """The grid, two nodes and the link."""
        t = self.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(t.window))
        if self.prefs.grid_visible:
            painter.setPen(QPen(QColor(t.grid), 0))
            for x in range(0, self.width(), 8):
                painter.drawLine(QPointF(x, 0), QPointF(x, self.height()))
            for y in range(0, self.height(), 8):
                painter.drawLine(QPointF(0, y), QPointF(self.width(), y))
        boxes = (QRectF(10, 8, 64, 34), QRectF(158, 34, 64, 34))
        painter.setPen(QPen(QColor(t.line_strong), 1))
        painter.setBrush(QColor(t.surface))
        for box in boxes:
            painter.drawRoundedRect(box, 6, 6)
        start = QPointF(boxes[0].right(), boxes[0].center().y())
        end = QPointF(boxes[1].left(), boxes[1].center().y())
        pen = QPen(QColor(t.accent), 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(link_path(start, end, self.prefs.link_shape))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.accent))
        for pin in (start, end):
            painter.drawEllipse(pin, 4.0, 4.0)
        painter.end()


class SettingsSection(QWidget):
    """Theme and default environment."""

    def __init__(
        self,
        state: AppState,
        tasks: Tasks,
        themes: ThemeManager,
        parent: QWidget | None = None,
        editor: EditorSettings | None = None,
    ) -> None:
        super().__init__(parent)
        self.state = state
        self.tasks = tasks
        self.themes = themes
        self.editor = editor if editor is not None else EditorSettings(self)
        self.found: list[Environment] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(12)
        layout.addWidget(label(tr("Settings"), "title"))

        appearance = Card()
        appearance.body.addWidget(label(tr("Appearance"), "subheading"))
        row = QHBoxLayout()
        self.modes = QButtonGroup(self)
        for mode, text in (
            (Mode.SYSTEM, tr("Follow the system")),
            (Mode.LIGHT, tr("Light")),
            (Mode.DARK, tr("Dark")),
        ):
            choice = QRadioButton(text)
            choice.setProperty("mode", mode.value)
            choice.setChecked(themes.mode is mode)
            self.modes.addButton(choice)
            row.addWidget(choice)
        row.addStretch(1)
        self.modes.buttonToggled.connect(self._mode_chosen)
        appearance.body.addLayout(row)
        layout.addWidget(appearance)
        layout.addWidget(self._editor_card())

        python = Card()
        python.body.addWidget(label(tr("Default Python environment"), "subheading"))
        python.body.addWidget(
            label(
                tr(
                    "Nodes run in this interpreter unless the node or the project "
                    "chooses "
                    "another. It needs the MYCELIA kit (mycelia-sdk)."
                ),
                "caption",
                wrap=True,
            )
        )
        self.environments = table(
            [tr("Environment"), tr("Kind"), tr("Python"), tr("Kit"), tr("Interpreter")]
        )
        self.environments.setMinimumHeight(180)
        self.environments.currentItemChanged.connect(self._env_selected)
        python.body.addWidget(self.environments)
        self.install = QLineEdit()
        self.install.setReadOnly(True)
        self.install.setPlaceholderText(
            tr(
                "Select an environment without the kit to see "
                "the command that installs it."
            )
        )
        python.body.addWidget(self.install)
        actions = QHBoxLayout()
        self.search = button(tr("Search again"), clicked=self.discover)
        actions.addWidget(self.search)
        actions.addStretch(1)
        self.clear = button(
            tr("Use MYCELIA's own"), clicked=lambda: self._set_default(None)
        )
        actions.addWidget(self.clear)
        self.use = button(
            tr("Use as default"), primary=True, clicked=self._use_selected
        )
        actions.addWidget(self.use)
        python.body.addLayout(actions)
        self.banner = Banner()
        python.body.addWidget(self.banner)
        layout.addWidget(python, 1)
        self._searched = False

    def _editor_card(self) -> Card:
        """How links are drawn and how nodes find their place."""
        prefs = self.editor.prefs
        card = Card()
        card.body.addWidget(label(tr("Patch editor"), "subheading"))
        row = QHBoxLayout()
        choices = QVBoxLayout()
        choices.setSpacing(6)
        choices.addWidget(label(tr("Links"), "caption"))
        shapes = QHBoxLayout()
        self.shapes = QButtonGroup(self)
        for shape, text, tip in (
            (LinkShape.CURVED, tr("Curved"), tr("Smooth curves")),
            (LinkShape.STRAIGHT, tr("Straight"), tr("A straight line, pin to pin")),
            (
                LinkShape.ANGLED,
                tr("Angled"),
                tr("Right angles, as in a circuit diagram"),
            ),
        ):
            choice = QRadioButton(text)
            choice.setToolTip(tip)
            choice.setProperty("shape", shape.value)
            choice.setChecked(prefs.link_shape is shape)
            self.shapes.addButton(choice)
            shapes.addWidget(choice)
        shapes.addStretch(1)
        self.shapes.buttonToggled.connect(self._shape_chosen)
        choices.addLayout(shapes)
        choices.addSpacing(4)
        choices.addWidget(label(tr("Grid"), "caption"))
        self.magnetic = QCheckBox(tr("Magnetic: nodes and frames snap to the grid"))
        self.magnetic.setToolTip(tr("Off, they stay exactly where they are let go."))
        self.magnetic.setChecked(prefs.magnetic)
        self.magnetic.toggled.connect(lambda on: self.editor.update(magnetic=on))
        choices.addWidget(self.magnetic)
        self.grid_visible = QCheckBox(tr("Show the grid"))
        self.grid_visible.setChecked(prefs.grid_visible)
        self.grid_visible.toggled.connect(
            lambda on: self.editor.update(grid_visible=on)
        )
        choices.addWidget(self.grid_visible)
        choices.addWidget(
            label(
                tr("Hold Shift while dragging to do the opposite of the grid setting."),
                "caption",
                wrap=True,
            )
        )
        row.addLayout(choices, 1)
        self.sample = LinkSample(self.themes.theme, prefs)
        row.addWidget(self.sample, 0, Qt.AlignmentFlag.AlignTop)
        card.body.addLayout(row)
        self.editor.changed.connect(self._prefs_changed)
        self.themes.changed.connect(
            lambda theme: self.sample.show_prefs(self.editor.prefs, theme)
        )
        return card

    def _shape_chosen(self, choice: QRadioButton, checked: bool) -> None:
        if checked:
            self.editor.update(link_shape=LinkShape(choice.property("shape")))

    def _prefs_changed(self, prefs: EditorPrefs) -> None:
        """Show preferences changed elsewhere (or here) on the controls."""
        for choice in self.shapes.buttons():
            if choice.property("shape") == prefs.link_shape.value:
                choice.blockSignals(True)
                choice.setChecked(True)
                choice.blockSignals(False)
        for box, on in (
            (self.magnetic, prefs.magnetic),
            (self.grid_visible, prefs.grid_visible),
        ):
            box.blockSignals(True)
            box.setChecked(on)
            box.blockSignals(False)
        self.sample.show_prefs(prefs)

    def showEvent(self, event: object) -> None:  # noqa: N802 - Qt's name
        """Search the environments the first time the section is shown."""
        if not self._searched:
            self._searched = True
            self.discover()
        super().showEvent(event)  # type: ignore[arg-type]

    def _mode_chosen(self, choice: QRadioButton, checked: bool) -> None:
        if checked:
            mode = Mode(choice.property("mode"))
            settings.put("theme", mode.value)
            self.themes.apply(mode)

    def discover(self) -> None:
        """Probe every environment in the background."""
        self.search.setEnabled(False)
        self.environments.clear()
        self.environments.addTopLevelItem(QTreeWidgetItem([tr("Searching…")]))
        folder = self.state.project.folder if self.state.project else None
        self.tasks.run(
            tr("Searching Python environments"),
            lambda: environments.discover(folder),
            self._found,
            lambda message, _t: self._failed(message),
        )

    def _failed(self, message: str) -> None:
        self.search.setEnabled(True)
        self.banner.show_message(message, "problem")

    def _found(self, found: list[Environment]) -> None:
        self.search.setEnabled(True)
        self.found = found
        self._show()

    def _show(self) -> None:
        default = environments.default_environment()
        theme = self.themes.theme
        self.environments.clear()
        for env in self.found:
            name = env.name + (
                tr("  (default)")
                if (env.python == default or (default is None and env.kind == "own"))
                else ""
            )
            if env.usable:
                kit, shape = env.sdk or "", "good"
            elif env.problem:
                kit, shape = tr("cannot run: {why}").format(why=env.problem), "problem"
            elif env.sdk:
                kit, shape = tr("{v}, incompatible").format(v=env.sdk), "caution"
            else:
                kit, shape = tr("missing"), "caution"
            item = QTreeWidgetItem(
                [name, env.kind, env.version or "—", kit, env.python]
            )
            item.setIcon(3, icons.icon(shape, theme))
            item.setData(0, ROLE, env.python)
            self.environments.addTopLevelItem(item)

    def _selected_env(self) -> Environment | None:
        item = self.environments.currentItem()
        python = item.data(0, ROLE) if item is not None else None
        return next((e for e in self.found if e.python == python), None)

    def _env_selected(self, *_: object) -> None:
        env = self._selected_env()
        if env is None or env.usable or env.problem:
            self.install.clear()
            return
        self.install.setText(shlex.join(environments.sdk_install_command(env.python)))

    def _use_selected(self) -> None:
        env = self._selected_env()
        if env is None:
            self.banner.show_message(tr("Select an environment first."), "info")
            return
        if not env.usable:
            self.banner.show_message(
                tr(
                    "This environment cannot run nodes yet: install "
                    "the kit with the command shown above."
                ),
                "caution",
            )
            return
        self._set_default(None if env.kind == "own" else env.python)

    def _set_default(self, python: str | None) -> None:
        environments.set_default_environment(python)
        self.banner.show_message(tr("Default environment saved."), "good")
        self._show()
