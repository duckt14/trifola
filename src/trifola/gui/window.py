# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The main window: a sidebar with the seven sections, and the section on screen.

Every action has a keyboard shortcut, listed in the panel opened with Ctrl+/;
F1 opens the manual, which TRIFOLA carries for reading offline.
Background work shows in the status bar; nothing ever freezes the window.
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, Qt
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

from trifola import __version__
from trifola.gui import pages
from trifola.gui.manual_window import Manual
from trifola.gui.node_index import NodeIndex
from trifola.gui.panels import PanelGroup
from trifola.gui.patch.prefs import EditorSettings
from trifola.gui.rich import Html, RichView
from trifola.gui.sections.data import DataSection, table
from trifola.gui.sections.library import LibrarySection
from trifola.gui.sections.motif_catalogue import MotifCatalogueSection
from trifola.gui.sections.patch import PatchSection
from trifola.gui.sections.project import ProjectSection
from trifola.gui.sections.results import ResultsSection
from trifola.gui.sections.settings import SettingsSection
from trifola.gui.state import AppState
from trifola.gui.tasks import Tasks
from trifola.gui.theme import LOGO, Theme, ThemeManager, logo
from trifola.gui.widgets import label

SECTIONS = (
    "project",
    "data",
    "patch",
    "library",
    "results",
    "catalogue",
    "settings",
)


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
        "catalogue": tr("Motif catalogue"),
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


class PageDialog(QDialog):
    """A page of the program's own help, in a window of its own."""

    def __init__(
        self, title: str, page: Html, theme: Theme, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        layout = QVBoxLayout(self)
        self.view = RichView(theme)
        self.view.show_page(page)
        layout.addWidget(self.view)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self.resize(640, 720)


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
        self.setWindowTitle("TRIFOLA")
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
        self.logo = QLabel()
        self.logo.setObjectName("logo")
        side.addWidget(self.logo)
        wordmark = label("TRIFOLA", "wordmark")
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
        self.node_index = NodeIndex(self)
        self.data = DataSection(self.state, self.tasks, themes)
        self.project = ProjectSection(self.state, self.tasks, themes, self.data)
        self.results = ResultsSection(self.state, themes, self.tasks)
        self.motif_catalogue = MotifCatalogueSection(self.state, themes)
        self.editor = EditorSettings(self)
        self.settings = SettingsSection(
            self.state, self.tasks, themes, editor=self.editor
        )
        self.patch = PatchSection(
            self.state, self.node_index, themes, editor=self.editor
        )
        self.library = LibrarySection(self.state, self.node_index, self.tasks, themes)
        self.library.add_requested.connect(self._add_from_library)
        self.patch.status_message.connect(
            lambda text: self.statusBar().showMessage(text, 5000)
        )
        self.state.results_changed.connect(self.results.refresh)
        self.manual = Manual(themes.mode.value, self)
        self.patch.inspector.help_requested.connect(self.manual.show_node)
        themes.changed.connect(
            lambda _theme: self.manual.set_mode(self.themes.mode.value)
        )
        self._draw_logo(themes.theme)
        themes.changed.connect(self._draw_logo)
        self.pages = {
            "project": self.project,
            "data": self.data,
            "patch": self.patch,
            "library": self.library,
            "results": self.results,
            "catalogue": self.motif_catalogue,
            "settings": self.settings,
        }
        for key in SECTIONS:
            self.stack.addWidget(self.pages[key])
        self.navigation.currentRowChanged.connect(self._section_changed)
        self.state.navigate.connect(self.show_section)
        self.state.project_changed.connect(self._project_changed)
        self.tasks.started.connect(self._task_changed)
        self.tasks.finished.connect(self._task_changed)

        self.shortcuts: list[tuple[str, str]] = []
        self._menus()
        self.statusBar().showMessage(tr("Ready"))
        self.navigation.setCurrentRow(0)
        self._section_changed(0)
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
        self._action(file, tr("Import CSV files…"), "Ctrl+Shift+I", self._import_csv)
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
        view.addSeparator()
        self._action(view, tr("Show all panels"), "Ctrl+Shift+A", self.show_all_panels)
        self.shortcuts.append(
            (tr("Esc (a panel expanded)"), tr("Bring the other areas back"))
        )
        edit = bar.addMenu(tr("&Edit"))
        p = self.patch
        self.patch_actions = [
            self._action(edit, tr("Undo"), QKeySequence.StandardKey.Undo, p.undo),
            self._action(edit, tr("Redo"), QKeySequence.StandardKey.Redo, p.redo),
        ]
        edit.addSeparator()
        self.patch_actions += [
            self._action(edit, tr("Cut"), QKeySequence.StandardKey.Cut, p.cut),
            self._action(edit, tr("Copy"), QKeySequence.StandardKey.Copy, p.copy),
            self._action(edit, tr("Paste"), QKeySequence.StandardKey.Paste, p.paste),
            self._action(edit, tr("Duplicate"), "Ctrl+D", p.duplicate),
            self._action(
                edit, tr("Select all"), QKeySequence.StandardKey.SelectAll, p.select_all
            ),
        ]
        patch_menu = bar.addMenu(tr("&Patch"))
        self.patch_actions += [
            self._action(
                patch_menu, tr("Add node…"), "Ctrl+K", lambda: p.open_search(None)
            ),
            self._action(patch_menu, tr("Add comment frame"), "Ctrl+G", p.add_frame),
            self._action(patch_menu, tr("Add note"), "Ctrl+Shift+N", p.add_note),
            self._action(
                patch_menu, tr("Comment the node"), "Ctrl+Shift+M", p.comment_selected
            ),
            self._action(patch_menu, tr("Arrange nodes"), "Ctrl+L", p.arrange),
            self._action(
                patch_menu, tr("Save patch"), QKeySequence.StandardKey.Save, p.save
            ),
            self._action(patch_menu, tr("Save patch as…"), "Ctrl+Shift+S", p.save_as),
        ]
        patch_menu.addSeparator()
        self.patch_actions += [
            self._action(patch_menu, tr("Run"), "Ctrl+R", p.run),
            self._action(patch_menu, tr("Run to here"), "Ctrl+Shift+R", p.run_to_here),
            self._action(patch_menu, tr("Stop"), "Ctrl+.", p.stop),
        ]
        self.shortcuts += [
            (tr("Tab (on the canvas)"), tr("Search and add a node")),
            (tr("N (on the canvas)"), tr("Add a note where the pointer is")),
            (tr("Double-click a note or a comment"), tr("Write in it")),
            (tr("Delete (on the canvas)"), tr("Delete the selection")),
            (tr("F (on the canvas)"), tr("Fit the whole patch")),
            (tr("Ctrl+wheel, pinch"), tr("Zoom")),
            (tr("Space+drag, middle button"), tr("Move the canvas")),
        ]
        review = bar.addMenu(tr("&Review"))
        self._action(review, tr("Confirm sheet"), "Ctrl+Return", self._confirm_sheet)
        self._action(
            review,
            tr("Add excluded window"),
            "Ctrl+E",
            self.data.review.add_window_requested.emit,
        )
        help_menu = bar.addMenu(tr("&Help"))
        self._action(help_menu, tr("Manual"), "F1", self.show_manual)
        self._action(help_menu, tr("Keyboard shortcuts"), "Ctrl+/", self.show_shortcuts)
        types = QAction(tr("Pin types"), self)
        types.triggered.connect(lambda _checked=False: self.show_types())
        help_menu.addAction(types)
        help_menu.addSeparator()
        about = QAction(tr("About TRIFOLA"), self)
        about.setMenuRole(QAction.MenuRole.AboutRole)
        about.triggered.connect(lambda _checked=False: self.show_about())
        help_menu.addAction(about)

    def _section_changed(self, row: int) -> None:
        self.stack.setCurrentIndex(row)
        on_patch = 0 <= row < len(SECTIONS) and SECTIONS[row] == "patch"
        for action in getattr(self, "patch_actions", []):
            action.setEnabled(on_patch)

    def _add_from_library(self, declaration: object) -> None:
        self.show_section("patch")
        self.patch.add_node(declaration)  # type: ignore[arg-type]

    def _import(self) -> None:
        self.data.choose_import(lambda: self.show_section("data"))

    def _import_csv(self) -> None:
        self.data.choose_csv_import(lambda: self.show_section("data"))

    def _confirm_sheet(self) -> None:
        if self.stack.currentWidget() is self.data and self.data.review.active():
            self.data.review.confirm.click()

    def panel_groups(self) -> list[PanelGroup]:
        """The panel groups of the section on screen."""
        section = self.stack.currentWidget()
        found = section.findChildren(PanelGroup) if section is not None else []
        return [g for g in found if isinstance(g, PanelGroup)]

    def show_all_panels(self) -> None:
        """Reopen every closed panel of the section on screen."""
        for group in self.panel_groups():
            group.open_all()

    def show_manual(self) -> None:
        """Open the manual, offline when TRIFOLA carries it."""
        self.manual.show()

    def show_shortcuts(self) -> None:
        """Open the panel of keyboard shortcuts."""
        ShortcutsDialog(self.shortcuts, self).exec()

    def show_types(self) -> None:
        """Open the page of pin types: what each holds, who gives and takes it."""
        self.types_dialog = PageDialog(
            tr("Pin types"),
            pages.types_page(self.themes.theme, self.node_index.latest()),
            self.themes.theme,
            self,
        )
        self.types_dialog.show()

    def show_about(self) -> None:
        """Open the page about TRIFOLA: its licence and what it is built on."""
        self.about_dialog = PageDialog(
            tr("About TRIFOLA"),
            pages.about_page(self.themes.theme),
            self.themes.theme,
            self,
        )
        self.about_dialog.show()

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
        self.setWindowTitle(f"{project.name} — TRIFOLA" if project else "TRIFOLA")

    def _task_changed(self, _label: str) -> None:
        busy = self.tasks.busy
        if busy:
            self.statusBar().showMessage(
                tr("Working: {n} task(s) in the background…").format(n=busy)
            )
        else:
            self.statusBar().showMessage(tr("Ready"), 4000)

    def _draw_logo(self, theme: Theme) -> None:
        """The logo of the sidebar, in the accent of the theme."""
        self.logo.setPixmap(logo(theme, 40, self.devicePixelRatioF()))

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt's name
        """Save the patch aside, stop a run, let background work finish."""
        self.patch.shutdown()
        self.manual.close()
        self.tasks.wait(10000)
        super().closeEvent(event)
