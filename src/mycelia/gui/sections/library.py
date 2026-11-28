"""Library: every node, its documentation, the project's own nodes.

A second tab lists the input structures (:mod:`mycelia.gui.structures_page`).

Nodes are listed by category; the page of each is generated from its
declaration and docstring. *New node…* writes a working node into the
project's ``nodes/`` folder, ready to be changed; *Check node* runs the same
checks as ``mycelia node check``. Files that look like nodes but cannot be
read are listed with the reason, so nothing disappears in silence.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QCoreApplication, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QSplitter,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mycelia.engine.reference import module_name, new_node_source
from mycelia.gui import icons, pages
from mycelia.gui.catalogue import NodeCatalogue
from mycelia.gui.panels import Panel, PanelGroup
from mycelia.gui.rich import Html, RichView
from mycelia.gui.state import AppState
from mycelia.gui.structures_page import StructuresPage
from mycelia.gui.tasks import Tasks
from mycelia.gui.theme import Theme, ThemeManager
from mycelia.gui.widgets import Banner, button, label
from mycelia_sdk.declaration import Declaration

ROLE = Qt.ItemDataRole.UserRole


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("LibrarySection", text)


class NewNodeDialog(QDialog):
    """Name and category of a new node."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("New node"))
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit()
        self.name.setPlaceholderText(tr("for example: Pulse rate"))
        self.category = QLineEdit(tr("My nodes"))
        form.addRow(tr("Name"), self.name)
        form.addRow(tr("Category"), self.category)
        layout.addLayout(form)
        layout.addWidget(
            label(
                tr(
                    "A working example is written to the project's nodes folder: "
                    "open it, "
                    "change it, then Reload."
                ),
                "caption",
                wrap=True,
            )
        )
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class LibrarySection(QWidget):
    """The catalogue of nodes."""

    add_requested = Signal(object)  # a Declaration to put in the patch

    def __init__(
        self,
        state: AppState,
        catalogue: NodeCatalogue,
        tasks: Tasks,
        themes: ThemeManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.state = state
        self.catalogue = catalogue
        self.tasks = tasks
        self.themes = themes
        self.current: Declaration | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        layout.addWidget(self.tabs)
        split = QSplitter(Qt.Orientation.Horizontal)
        self.tabs.addTab(split, tr("Nodes"))
        self.panels = PanelGroup("library", self, themes.theme)
        self.structures = StructuresPage(state, tasks, themes)
        self.tabs.addTab(self.structures, tr("Input structures"))

        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(12, 12, 6, 12)
        head = QHBoxLayout()
        head.addWidget(label(tr("Library"), "title"))
        head.addStretch(1)
        head.addWidget(button(tr("Reload"), clicked=catalogue.reload))
        side_layout.addLayout(head)
        self.side_head = head
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(tr("Filter nodes"))
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._filter)
        side_layout.addWidget(self.filter)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setAccessibleName(tr("Nodes by category"))
        self.tree.currentItemChanged.connect(self._selected)
        self.tree.itemActivated.connect(lambda item, _c: self._add_item(item))
        side_layout.addWidget(self.tree, 1)
        row = QHBoxLayout()
        self.new_button = button(tr("New node…"), clicked=self.choose_new)
        self.new_button.setToolTip(
            tr("Write a new node into the project's nodes folder")
        )
        row.addWidget(self.new_button)
        self.folder_button = button(tr("Open nodes folder"), clicked=self._open_folder)
        row.addWidget(self.folder_button)
        row.addStretch(1)
        side_layout.addLayout(row)
        nodes = Panel(self.panels, "nodes", tr("Nodes"), side, header=False)
        self.side_head.addWidget(nodes.controls)
        split.addWidget(nodes)

        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(16, 12, 16, 12)
        actions = QHBoxLayout()
        self.add_button = button(
            tr("Add to patch"), primary=True, clicked=self._add_current
        )
        self.open_button = button(tr("Open file"), clicked=self._open_file)
        self.check_button = button(tr("Check node"), clicked=self._check_current)
        self.check_button.setToolTip(
            tr(
                "Declaration, documentation, example and power check, "
                "as mycelia node check"
            )
        )
        for widget in (self.add_button, self.open_button, self.check_button):
            actions.addWidget(widget)
        actions.addStretch(1)
        page_layout.addLayout(actions)
        self.banner = Banner()
        page_layout.addWidget(self.banner)
        self.themes = themes
        self.page = RichView(themes.theme)
        page_layout.addWidget(self.page, 1)
        split.addWidget(page)
        split.setStretchFactor(1, 1)
        split.setSizes([320, 880])
        self.panels.splitter("main", split)
        self.panels.ready()

        catalogue.changed.connect(self.refresh)
        state.project_changed.connect(self._project_changed)
        themes.changed.connect(self._theme_changed)
        self.refresh()

    # ------------------------------------------------------------ list --

    def _project_changed(self) -> None:
        has_project = self.state.project is not None
        self.new_button.setEnabled(has_project)
        self.folder_button.setEnabled(has_project)

    def refresh(self) -> None:
        """List every node again, keeping the selection."""
        keep = self.current.id if self.current else None
        self.tree.blockSignals(True)
        self.tree.clear()
        theme = self.themes.theme
        own_root: QTreeWidgetItem | None = None
        categories: dict[str, QTreeWidgetItem] = {}
        chosen: QTreeWidgetItem | None = None
        for declaration in self.catalogue.latest():
            parent: QTreeWidgetItem
            if self.catalogue.is_own(declaration):
                if own_root is None:
                    own_root = QTreeWidgetItem([tr("This project")])
                    own_root.setFlags(Qt.ItemFlag.ItemIsEnabled)
                parent = own_root
            elif declaration.category in categories:
                parent = categories[declaration.category]
            else:
                parent = QTreeWidgetItem([declaration.category])
                parent.setFlags(Qt.ItemFlag.ItemIsEnabled)
                categories[declaration.category] = parent
            item = QTreeWidgetItem([declaration.name])
            item.setData(0, ROLE, declaration)
            item.setToolTip(0, f"{declaration.id} {declaration.version}")
            parent.addChild(item)
            if declaration.id == keep:
                chosen = item
        for name in sorted(categories, key=str.lower):
            self.tree.addTopLevelItem(categories[name])
        if own_root is not None:
            self.tree.insertTopLevelItem(0, own_root)
        problems = self.catalogue.problems
        if problems:
            root = QTreeWidgetItem([tr("Cannot be read ({n})").format(n=len(problems))])
            root.setIcon(0, icons.icon("problem", theme))
            root.setFlags(Qt.ItemFlag.ItemIsEnabled)
            for problem in problems:
                name = problem.path.name if problem.path else "?"
                item = QTreeWidgetItem([name])
                item.setData(0, ROLE, problem)
                item.setIcon(0, icons.icon("problem", theme))
                item.setToolTip(0, str(problem))
                root.addChild(item)
            self.tree.addTopLevelItem(root)
        self.tree.expandAll()
        self.tree.blockSignals(False)
        if chosen is not None:
            self.tree.setCurrentItem(chosen)
        else:
            self._show(None)
        self._filter(self.filter.text())

    def _filter(self, text: str) -> None:
        words = text.lower().split()
        for i in range(self.tree.topLevelItemCount()):
            root = self.tree.topLevelItem(i)
            if root is None:
                continue
            visible = 0
            for j in range(root.childCount()):
                child = root.child(j)
                if child is None:
                    continue
                value = child.data(0, ROLE)
                haystack = f"{child.text(0)} {root.text(0)}"
                if isinstance(value, Declaration):
                    haystack += f" {value.id}"
                show = all(w in haystack.lower() for w in words)
                child.setHidden(not show)
                visible += show
            root.setHidden(visible == 0)

    def _selected(self, item: QTreeWidgetItem | None, *_: object) -> None:
        value = item.data(0, ROLE) if item is not None else None
        if isinstance(value, Declaration):
            self._show(value)
        elif value is not None:
            self.current = None
            page = Html(self.themes.theme)
            page.heading(tr("This file cannot be read"), 1)
            for problem in value.problems:
                page.callout("problem", problem)
            if value.path:
                page.para(str(value.path), "mono faint")
            self.page.show_page(page)
            self._enable(False, path=value.path is not None)

    def _show(self, declaration: Declaration | None) -> None:
        self.current = declaration
        self.banner.hide()
        if declaration is None:
            page = Html(self.themes.theme)
            page.heading(tr("Nodes"), 1)
            page.para(
                tr(
                    "Choose a node on the left to read its page. "
                    "Double-click a node, or press Add to patch, "
                    "to put it in the patch."
                ),
                "muted",
            )
            self.page.show_page(page)
            self._enable(False)
            return
        self.page.show_page(pages.node_page(self.themes.theme, declaration))
        self._enable(True, path=declaration.path is not None)

    def _theme_changed(self, theme: Theme) -> None:
        self.panels.set_theme(theme)
        self.page.set_theme(theme)
        self.refresh()

    def _enable(self, node: bool, path: bool = False) -> None:
        self.add_button.setEnabled(node and self.state.project is not None)
        self.check_button.setEnabled(node and path)
        self.open_button.setEnabled(path)

    def select(self, node_id: str) -> bool:
        """Select a node by identifier."""
        for i in range(self.tree.topLevelItemCount()):
            root = self.tree.topLevelItem(i)
            for j in range(root.childCount() if root else 0):
                child = root.child(j) if root else None
                value = child.data(0, ROLE) if child else None
                if (
                    child is not None
                    and isinstance(value, Declaration)
                    and value.id == node_id
                ):
                    self.tree.setCurrentItem(child)
                    return True
        return False

    # --------------------------------------------------------- actions --

    def _add_item(self, item: QTreeWidgetItem) -> None:
        value = item.data(0, ROLE)
        if isinstance(value, Declaration) and self.state.project is not None:
            self.add_requested.emit(value)

    def _add_current(self) -> None:
        if self.current is not None:
            self.add_requested.emit(self.current)

    def _open_file(self) -> None:
        item = self.tree.currentItem()
        value = item.data(0, ROLE) if item else None
        path = getattr(value, "path", None)
        if path is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _open_folder(self) -> None:
        folder = self.catalogue.own_folder
        if folder is not None:
            folder.mkdir(parents=True, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def choose_new(self) -> None:
        """Ask a name and category, then write the new node."""
        dialog = NewNodeDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.name.text().strip():
            self.create_node(dialog.name.text().strip(), dialog.category.text().strip())

    def create_node(self, name: str, category: str) -> Path | None:
        """Write a new node into the project's ``nodes/`` and select it."""
        folder = self.catalogue.own_folder
        project = self.state.project
        if folder is None or project is None:
            return None
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{module_name(name)}.py"
        if target.exists():
            self.banner.show_message(
                tr("A node file called {file} already exists.").format(
                    file=target.name
                ),
                "caution",
            )
            return None
        target.write_text(
            new_node_source(name, category or tr("My nodes"), project.name),
            encoding="utf-8",
        )
        self.catalogue.reload()
        found = next(
            (
                d
                for d in self.catalogue.latest()
                if d.path and d.path.resolve() == target.resolve()
            ),
            None,
        )
        if found is not None:
            self.select(found.id)
        self.banner.show_message(
            tr(
                "{file} written in the project's nodes folder. "
                "Open it to change it, then "
                "Reload."
            ).format(file=target.name),
            "good",
        )
        return target

    def _check_current(self) -> None:
        declaration = self.current
        if declaration is None or declaration.path is None:
            return
        path = declaration.path
        self.check_button.setEnabled(False)
        self.banner.show_message(
            tr("Checking {name}…").format(name=declaration.name), "info"
        )

        def work() -> dict[str, object]:
            from mycelia_sdk.check import check_node

            return check_node(path).to_json()

        self.tasks.run(tr("Checking a node"), work, self._checked, self._check_failed)

    def _checked(self, report: dict[str, object]) -> None:
        self.check_button.setEnabled(True)
        errors = list(report.get("errors", []) or [])  # type: ignore[call-overload]
        warnings = list(report.get("warnings", []) or [])  # type: ignore[call-overload]
        words = tr("Example: {e}. Power check: {p}.").format(
            e=report.get("example"), p=report.get("power")
        )
        if errors:
            self.banner.show_message(
                tr("The node does not pass: ")
                + "; ".join(map(str, errors))
                + " "
                + words,
                "problem",
            )
        elif warnings:
            self.banner.show_message(
                tr("The node passes, with warnings: ")
                + "; ".join(map(str, warnings))
                + " "
                + words,
                "caution",
            )
        else:
            self.banner.show_message(tr("The node passes. ") + words, "good")

    def _check_failed(self, message: str, _trace: str) -> None:
        self.check_button.setEnabled(True)
        self.banner.show_message(
            tr("The check could not run: {why}").format(why=message), "problem"
        )
