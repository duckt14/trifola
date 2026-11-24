"""Settings: the theme and the default Python environment. Nothing else.

The environment list is built in the background: probing every interpreter
takes a few seconds. MYCELIA never installs anything by itself; for an
environment without the kit it shows the command that installs it.
"""

from __future__ import annotations

import shlex

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import (
    QButtonGroup,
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
from mycelia.gui.sections.data import ROLE, table
from mycelia.gui.state import AppState
from mycelia.gui.tasks import Tasks
from mycelia.gui.theme import Mode, ThemeManager
from mycelia.gui.widgets import Banner, Card, button, label


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("SettingsSection", text)


class SettingsSection(QWidget):
    """Theme and default environment."""

    def __init__(
        self,
        state: AppState,
        tasks: Tasks,
        themes: ThemeManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.state = state
        self.tasks = tasks
        self.themes = themes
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
