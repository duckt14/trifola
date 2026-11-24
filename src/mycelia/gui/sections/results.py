"""Results: the reports runs have fixed in ``results/``, read and compared.

A report is Markdown with its figures beside it; it is shown as written, with
the figures in place. *Compare* puts two reports side by side, scrolling
together, to see what changed between two runs.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QCoreApplication, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QSplitter,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from mycelia.gui.sections.data import ROLE
from mycelia.gui.state import AppState
from mycelia.gui.widgets import EmptyState, button, label


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("ResultsSection", text)


def reader() -> QTextBrowser:
    """A read-only Markdown view that opens outside links in the browser."""
    view = QTextBrowser()
    view.setOpenExternalLinks(True)
    view.setOpenLinks(True)
    view.document().setDocumentMargin(18)
    return view


def show_markdown(view: QTextBrowser, path: Path) -> None:
    """Show a Markdown file with its relative images resolved."""
    view.setSearchPaths([str(path.parent)])
    view.document().setBaseUrl(QUrl.fromLocalFile(str(path.parent) + "/"))
    view.setMarkdown(path.read_text(encoding="utf-8", errors="replace"))


class ResultsSection(QWidget):
    """The list of reports and the report on screen."""

    def __init__(self, state: AppState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = state
        self.root: Path | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(split)

        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(12, 12, 6, 12)
        side_layout.addWidget(label(tr("Results"), "title"))
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(tr("Filter reports"))
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._filter)
        side_layout.addWidget(self.filter)
        self.list = QListWidget()
        self.list.setAccessibleName(tr("Reports"))
        self.list.currentItemChanged.connect(self._selected)
        side_layout.addWidget(self.list, 1)
        self.compare = QCheckBox(tr("Compare with…"))
        self.compare.setToolTip(
            tr("Choose a second report: the two are shown side by side")
        )
        self.compare.toggled.connect(self._compare_toggled)
        side_layout.addWidget(self.compare)
        self.other = QListWidget()
        self.other.setAccessibleName(tr("Report to compare with"))
        self.other.currentItemChanged.connect(self._other_selected)
        self.other.hide()
        side_layout.addWidget(self.other, 1)
        row = QHBoxLayout()
        self.open_folder = button(tr("Open folder"), clicked=self._open_folder)
        self.open_folder.setToolTip(tr("Show the report's folder in the file manager"))
        row.addWidget(self.open_folder)
        row.addStretch(1)
        side_layout.addLayout(row)
        split.addWidget(side)

        self.pages = QStackedWidget()
        self.empty = EmptyState(
            tr("No results yet"),
            tr(
                "Reports appear here once a patch has run. Until the Patch section "
                "arrives, run one from the terminal, for example:\n"
                "mycelia run analisi_completa.json --project <project folder>"
            ),
        )
        self.no_project = EmptyState(
            tr("No project open"), tr("Open a project to read its results.")
        )
        views = QSplitter(Qt.Orientation.Horizontal)
        self.left = reader()
        self.right = reader()
        self.right.hide()
        views.addWidget(self.left)
        views.addWidget(self.right)
        self.left.verticalScrollBar().valueChanged.connect(self._follow)
        self.views = views
        for page in (self.no_project, self.empty, views):
            self.pages.addWidget(page)
        split.addWidget(self.pages)
        split.setStretchFactor(1, 1)
        split.setSizes([300, 900])
        state.project_changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        """List the project's reports."""
        project = self.state.project
        self.list.clear()
        self.other.clear()
        self.open_folder.setEnabled(False)
        if project is None:
            self.root = None
            self.pages.setCurrentWidget(self.no_project)
            return
        self.root = project.folder / "results"
        reports = project.results()
        for path in reports:
            for target in (self.list, self.other):
                item = QListWidgetItem(self._name(path))
                item.setData(ROLE, str(path))
                item.setToolTip(str(path.relative_to(project.folder)))
                target.addItem(item)
        if not reports:
            self.pages.setCurrentWidget(self.empty)
            return
        self.pages.setCurrentWidget(self.views)
        self.list.setCurrentRow(0)
        self._filter(self.filter.text())

    def _name(self, path: Path) -> str:
        assert self.root is not None
        try:
            parts = path.relative_to(self.root).parts
        except ValueError:
            return path.name
        return " / ".join(parts[:-1]) + ("\n" if len(parts) > 1 else "") + path.stem

    def _filter(self, text: str) -> None:
        words = text.lower().split()
        for target in (self.list, self.other):
            for i in range(target.count()):
                item = target.item(i)
                haystack = (item.text() + " " + item.toolTip()).lower()
                item.setHidden(not all(w in haystack for w in words))

    def current_path(self) -> Path | None:
        """The report on the left, if any."""
        item = self.list.currentItem()
        return Path(item.data(ROLE)) if item is not None else None

    def _selected(self, item: QListWidgetItem | None, *_: object) -> None:
        self.open_folder.setEnabled(item is not None)
        if item is not None:
            show_markdown(self.left, Path(item.data(ROLE)))

    def _other_selected(self, item: QListWidgetItem | None, *_: object) -> None:
        if item is not None:
            show_markdown(self.right, Path(item.data(ROLE)))

    def _compare_toggled(self, on: bool) -> None:
        self.other.setVisible(on)
        self.right.setVisible(on)
        if on and self.other.currentItem() is None and self.other.count() > 1:
            self.other.setCurrentRow(1)

    def _follow(self, value: int) -> None:
        if not self.right.isVisible():
            return
        source = self.left.verticalScrollBar()
        target = self.right.verticalScrollBar()
        if source.maximum() > 0:
            target.setValue(round(value / source.maximum() * target.maximum()))

    def _open_folder(self) -> None:
        path = self.current_path()
        if path is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))
