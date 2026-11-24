"""The main window: a sidebar with the six sections, and the section on screen.

Every action has a keyboard shortcut, listed in the panel opened with F1.
Background work shows in the status bar; nothing ever freezes the window.
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, QSize, Qt
from PySide6.QtGui import QAction, QCloseEvent, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QStackedWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mycelia import __version__
from mycelia.gui.sections.data import DataSection, table
from mycelia.gui.sections.project import ProjectSection
from mycelia.gui.sections.results import ResultsSection
from mycelia.gui.sections.settings import SettingsSection
from mycelia.gui.state import AppState
from mycelia.gui.tasks import Tasks
from mycelia.gui.theme import LOGO, ThemeManager
from mycelia.gui.widgets import EmptyState, label

SECTIONS = ("project", "data", "patch", "library", "results", "settings")


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("MainWindow", text)


def section_titles() -> dict[str, str]:
    """The sections' names, translated."""
    return {
        "project": tr("Project"),
        "data": tr("Data"),
        "patch": tr("Patch"),
        "library": tr("Library"),
        "results": tr("Results"),
        "settings": tr("Settings"),
    }


class ShortcutsDialog(QDialog):
    """Every keyboard shortcut, in one place."""

    def __init__(
        self, shortcuts: list[tuple[str, str]], parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Keyboard shortcuts"))
        layout = QVBoxLayout(self)
        view = table([tr("Keys"), tr("Action")])
        for keys, action in shortcuts:
            view.addTopLevelItem(QTreeWidgetItem([keys, action]))
        layout.addWidget(view)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self.resize(460, 420)


class MainWindow(QMainWindow):
    """Sidebar, sections, menus and status bar."""

    def __init__(
        self,
        themes: ThemeManager,
        state: AppState | None = None,
        tasks: Tasks | None = None,
    ) -> None:
        super().__init__()
        self.themes = themes
        self.state = state or AppState(self)
        self.tasks = tasks or Tasks(self)
        self.setWindowTitle("MYCELIA")
        self.setWindowIcon(QIcon(str(LOGO)))
        self.resize(1360, 860)
        self.setMinimumSize(960, 600)

        central = QWidget()
        central.setObjectName("content")
        self.setCentralWidget(central)
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(196)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(14, 18, 14, 14)
        side.setSpacing(4)
        logo = QLabel()
        logo.setPixmap(QIcon(str(LOGO)).pixmap(QSize(40, 40)))
        side.addWidget(logo)
        wordmark = label("MYCELIA", "wordmark")
        side.addWidget(wordmark)
        self.project_name = label(tr("No project"), "project_name", wrap=True)
        side.addWidget(self.project_name)
        side.addSpacing(14)
        self.navigation = QListWidget()
        self.navigation.setObjectName("navigation")
        self.navigation.setAccessibleName(tr("Sections"))
        titles = section_titles()
        for number, key in enumerate(SECTIONS, start=1):
            item = QListWidgetItem(titles[key])
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setToolTip(tr("{name} (Ctrl+{n})").format(name=titles[key], n=number))
            self.navigation.addItem(item)
        side.addWidget(self.navigation, 1)
        version = label(tr("version {v}").format(v=__version__), "faint")
        side.addWidget(version)
        layout.addWidget(sidebar)

        self.stack = QStackedWidget()
        self.stack.setObjectName("sections")
        layout.addWidget(self.stack, 1)
        self.data = DataSection(self.state, self.tasks, themes)
        self.project = ProjectSection(self.state, self.tasks, themes, self.data)
        self.results = ResultsSection(self.state)
        self.settings = SettingsSection(self.state, self.tasks, themes)
        patch = EmptyState(
            tr("Patch"),
            tr(
                "Building analyses from nodes arrives in "
                "stage 4. Until then, run a patch from the "
                "terminal with “mycelia run”."
            ),
        )
        library = EmptyState(
            tr("Library"), tr("The catalogue of nodes arrives in stage 4.")
        )
        self.pages = {
            "project": self.project,
            "data": self.data,
            "patch": patch,
            "library": library,
            "results": self.results,
            "settings": self.settings,
        }
        for key in SECTIONS:
            self.stack.addWidget(self.pages[key])
        self.navigation.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.state.navigate.connect(self.show_section)
        self.state.project_changed.connect(self._project_changed)
        self.tasks.started.connect(self._task_changed)
        self.tasks.finished.connect(self._task_changed)

        self.shortcuts: list[tuple[str, str]] = []
        self._menus()
        self.statusBar().showMessage(tr("Ready"))
        self.navigation.setCurrentRow(0)
        self._project_changed()

    # -------------------------------------------------------------- menus --

    def _action(
        self,
        menu: object,
        text: str,
        keys: str | QKeySequence.StandardKey,
        slot: object,
    ) -> QAction:
        action = QAction(text, self)
        sequence = QKeySequence(keys)
        action.setShortcut(sequence)
        action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        action.triggered.connect(lambda _checked=False: slot())  # type: ignore[operator]
        menu.addAction(action)  # type: ignore[attr-defined]
        self.shortcuts.append(
            (
                sequence.toString(QKeySequence.SequenceFormat.NativeText),
                text.replace("…", ""),
            )
        )
        return action

    def _menus(self) -> None:
        bar = self.menuBar()
        file = bar.addMenu(tr("&File"))
        self._action(file, tr("New project…"), "Ctrl+N", self.project.choose_create)
        self._action(file, tr("Open project…"), "Ctrl+O", self.project.choose_open)
        self._action(file, tr("Import session…"), "Ctrl+I", self._import)
        file.addSeparator()
        self._action(
            file, tr("Close project"), "Ctrl+Shift+W", self.state.close_project
        )
        self._action(file, tr("Quit"), QKeySequence.StandardKey.Quit, self.close)
        view = bar.addMenu(tr("&View"))
        titles = section_titles()
        for number, key in enumerate(SECTIONS, start=1):
            self._action(
                view, titles[key], f"Ctrl+{number}", lambda k=key: self.show_section(k)
            )
        review = bar.addMenu(tr("&Review"))
        self._action(review, tr("Confirm sheet"), "Ctrl+Return", self._confirm_sheet)
        self._action(
            review,
            tr("Add excluded window"),
            "Ctrl+E",
            self.data.review.add_window_requested.emit,
        )
        help_menu = bar.addMenu(tr("&Help"))
        self._action(help_menu, tr("Keyboard shortcuts"), "F1", self.show_shortcuts)

    def _import(self) -> None:
        self.show_section("data")
        self.data.choose_import()

    def _confirm_sheet(self) -> None:
        if self.stack.currentWidget() is self.data and self.data.review.isEnabled():
            self.data.review.confirm.click()

    def show_shortcuts(self) -> None:
        """Open the panel of keyboard shortcuts."""
        ShortcutsDialog(self.shortcuts, self).exec()

    # -------------------------------------------------------------- state --

    def show_section(self, key: str) -> None:
        """Show a section by its key."""
        if key in SECTIONS:
            self.navigation.setCurrentRow(SECTIONS.index(key))

    def current_section(self) -> str:
        """The key of the section on screen."""
        return SECTIONS[self.navigation.currentRow()]

    def _project_changed(self) -> None:
        project = self.state.project
        self.project_name.setText(project.name if project else tr("No project"))
        self.setWindowTitle(f"{project.name} — MYCELIA" if project else "MYCELIA")

    def _task_changed(self, _label: str) -> None:
        busy = self.tasks.busy
        if busy:
            self.statusBar().showMessage(
                tr("Working: {n} task(s) in the background…").format(n=busy)
            )
        else:
            self.statusBar().showMessage(tr("Ready"), 4000)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt's name
        """Let background work finish before closing."""
        self.tasks.wait(10000)
        super().closeEvent(event)
