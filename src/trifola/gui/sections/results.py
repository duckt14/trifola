# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Results: the reports runs have fixed in ``results/``, read, compared, exported.

Each report is shown in the program's style (:mod:`trifola.gui.rich`), its
figures drawn live where they have a chart beside them (Stage 5b, see
:mod:`trifola.gui.report_view`) and as pictures otherwise, with a card on
top saying which run made it: the patch, when, the sessions, what changed
since the previous run of the same patch, and every setting not at its
default. The list says the same in a line under each report, so two runs
of one patch are told apart at a glance.

Pages already shown are kept, so going back and forth between reports is
immediate; the figures' screen copies are prepared in the background.

A run identical to an earlier one replaces its result (see
:mod:`trifola.engine.reports`); *Remove duplicates* tidies those fixed
before that rule existed.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QCoreApplication,
    QModelIndex,
    QPersistentModelIndex,
    QRect,
    QSize,
    Qt,
    QUrl,
)
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QSplitter,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from trifola.engine import reports
from trifola.engine.discovery import DiscoveryError
from trifola.engine.reports import Entry
from trifola.engine.runner import RunResult
from trifola.engine.sessions import session_content
from trifola.gui import rich
from trifola.gui.discovery import DiscoveryWindow, OpenDiscoveryWindow
from trifola.gui.panels import Panel, PanelGroup
from trifola.gui.report_view import ReportView
from trifola.gui.state import AppState
from trifola.gui.tasks import Tasks
from trifola.gui.theme import LIGHT, Theme, ThemeManager
from trifola.gui.widgets import Banner, EmptyState, button, button_grid, label

ROLE = Qt.ItemDataRole.UserRole


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("ResultsSection", text)


def when(moment: datetime | None) -> str:
    """A moment for people, in local time: '27 Nov 2026, 11:31'."""
    if moment is None:
        return tr("unknown time")
    return moment.astimezone().strftime("%d %b %Y, %H:%M")


def shown_value(value: Any) -> str:
    """A parameter's value, short."""
    return reports.shown(value)


def _not_default(record: dict[str, Any]) -> list[list[str]]:
    rows = []
    names = reports.node_names(record)
    for key, node in record.get("nodes", {}).items():
        defaults = node.get("defaults", {})
        labels = node.get("labels", {})
        for name, value in node.get("params", {}).items():
            if name in defaults and value != defaults[name]:
                rows.append([names[key], labels.get(name, name), shown_value(value)])
    return rows


def run_card(
    theme: Theme,
    entry: Entry,
    previous: Entry | None,
    outdated: tuple[str, ...] = (),
) -> str:
    """The card on top of a report: which run made it, and how it differs.

    ``outdated``: the sessions it read that have been read differently since
    (imported again, with a corrected structure for example).
    """
    page = rich.Html(theme)
    page.para(tr("This run"), "label small")
    record = entry.record
    if record is None:
        page.para(
            tr(
                "Fixed before TRIFOLA recorded its runs: the settings it was made "
                "with are not known."
            ),
            "muted",
        )
        page.facts(
            [
                (tr("Run on"), when(entry.run_time)),
                (tr("Folder"), entry.folder.parent.name),
            ]
        )
        return rich.card(theme, page.text())
    nodes = record.get("nodes", {})
    sessions = sorted(
        {s for node in nodes.values() for s in node.get("sessions", {}).values() if s}
    )
    page.facts(
        [
            (tr("Patch"), str(record.get("patch", ""))),
            (tr("Run on"), when(entry.run_time)),
            (tr("Report written by"), f"{record.get('node_name', '')} ({entry.node})"),
            (tr("Sessions"), ", ".join(sessions) or tr("none")),
        ]
    )
    if outdated:
        page.callout(
            "caution",
            tr("Computed on an earlier version of {names}").format(
                names=", ".join(outdated)
            ),
            tr(
                "The session has been read again since this run, with a "
                "corrected structure for example: this result shows it as it "
                "was. Run the patch again to see it as it is now."
            ),
        )
    date = when(previous.run_time) if previous else "?"
    if entry.first:
        page.callout("info", tr("First run of this patch in Results"))
    elif entry.changes:
        page.callout(
            "caution", tr("What changed since the run of {date}").format(date=date)
        )
        page.table(
            [tr("Node"), tr("Setting"), tr("Before"), tr("Now")],
            [
                [c.node_name, c.what, shown_value(c.before), shown_value(c.after)]
                for c in entry.changes
            ],
        )
    else:
        page.callout(
            "info",
            tr("Same settings as the run of {date}").format(date=date),
            tr(
                "The result differs because what it read changed: the code of a "
                "node, for example."
            ),
        )
    changed = _not_default(record)
    if changed:
        page.para(tr("Settings not at their defaults"), "label small")
        page.table([tr("Node"), tr("Setting"), tr("Value")], changed)
    return rich.card(theme, page.text())


class EntryDelegate(QStyledItemDelegate):
    """Three lines per report: title and time; patch and node; what changed."""

    def __init__(self, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.theme = theme
        self.outdated: dict[str, tuple[str, ...]] = {}
        """For each report's path, the sessions read differently since."""

    def sizeHint(  # noqa: N802 - Qt's name
        self, option: QStyleOptionViewItem, index: QModelIndex | QPersistentModelIndex
    ) -> QSize:
        """Room for three lines."""
        metrics = QFontMetrics(option.font)
        return QSize(200, metrics.height() * 3 + 16)

    def paint(
        self,
        painter: QPainter,
        option: QStyleOptionViewItem,
        index: QModelIndex | QPersistentModelIndex,
    ) -> None:
        """Draw the report's lines in the theme's colours."""
        entry = index.data(ROLE)
        if not isinstance(entry, Entry):
            super().paint(painter, option, index)
            return
        t = self.theme
        rect: QRect = option.rect
        state = option.state
        selected = bool(state & QStyle.StateFlag.State_Selected)
        painter.save()
        painter.fillRect(rect, QColor(t.accent_tint if selected else t.surface))
        if selected:
            painter.fillRect(
                QRect(rect.left(), rect.top(), 3, rect.height()), QColor(t.accent)
            )
        font = QFont(option.font)
        metrics = QFontMetrics(font)
        line = metrics.height()
        inner = rect.adjusted(12, 7, -10, -7)
        bold = QFont(font)
        bold.setWeight(QFont.Weight.DemiBold)
        stamp = when(entry.run_time)
        stamp_width = metrics.horizontalAdvance(stamp)
        painter.setFont(font)
        painter.setPen(QColor(t.text_muted))
        painter.drawText(
            QRect(inner.right() - stamp_width, inner.top(), stamp_width, line),
            Qt.AlignmentFlag.AlignRight,
            stamp,
        )
        title_box = QRect(
            inner.left(), inner.top(), inner.width() - stamp_width - 10, line
        )
        painter.setFont(bold)
        painter.setPen(QColor(t.text))
        painter.drawText(
            title_box,
            Qt.AlignmentFlag.AlignLeft,
            QFontMetrics(bold).elidedText(
                entry.title, Qt.TextElideMode.ElideRight, title_box.width()
            ),
        )
        painter.setFont(font)
        painter.setPen(QColor(t.text_muted))
        painter.drawText(
            QRect(inner.left(), inner.top() + line, inner.width(), line),
            Qt.AlignmentFlag.AlignLeft,
            metrics.elidedText(
                f"{entry.patch} · {entry.node}",
                Qt.TextElideMode.ElideRight,
                inner.width(),
            ),
        )
        earlier = self.outdated.get(str(entry.path), ())
        summary = (
            tr("on an earlier version of {names}").format(names=", ".join(earlier))
            if earlier
            else entry.summary() or tr("settings not recorded")
        )
        colour = (
            t.text_faint
            if entry.record is None
            else (t.caution if entry.changes or earlier else t.text_muted)
        )
        painter.setPen(QColor(colour))
        painter.drawText(
            QRect(inner.left(), inner.top() + 2 * line, inner.width(), line),
            Qt.AlignmentFlag.AlignLeft,
            metrics.elidedText(summary, Qt.TextElideMode.ElideRight, inner.width()),
        )
        painter.setPen(QColor(t.line))
        painter.drawLine(
            rect.left() + 8, rect.bottom(), rect.right() - 8, rect.bottom()
        )
        painter.restore()


class ResultsSection(QWidget):
    """The list of reports and the report on screen."""

    def __init__(
        self,
        state: AppState,
        themes: ThemeManager | None = None,
        tasks: Tasks | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.state = state
        self.tasks = tasks
        self.theme = themes.theme if themes is not None else LIGHT
        self.root: Path | None = None
        self.entries: list[Entry] = []
        self.pages_cache: dict[
            tuple[str, int, str, tuple[str, ...]], list[str | Path]
        ] = {}
        self.outdated: dict[str, tuple[str, ...]] = {}
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(split)

        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(12, 12, 6, 12)
        head = QHBoxLayout()
        head.addWidget(label(tr("Results"), "title"))
        head.addStretch(1)
        side_layout.addLayout(head)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(tr("Filter reports"))
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self._filter)
        side_layout.addWidget(self.filter)
        self.list = QListWidget()
        self.list.setAccessibleName(tr("Reports"))
        self.delegate = EntryDelegate(self.theme, self.list)
        self.list.setItemDelegate(self.delegate)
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
        self.other_delegate = EntryDelegate(self.theme, self.other)
        self.other.setItemDelegate(self.other_delegate)
        self.other.currentItemChanged.connect(self._other_selected)
        self.other.hide()
        side_layout.addWidget(self.other, 1)
        self.export_button = button(
            tr("Export .md…"), primary=True, clicked=self.choose_export
        )
        self.export_button.setToolTip(
            tr("Save this report as a Markdown file, its figures in a folder beside it")
        )
        self.open_folder = button(tr("Open folder"), clicked=self._open_folder)
        self.open_folder.setToolTip(tr("Show the report's folder in the file manager"))
        self.tidy_button = button(tr("Remove duplicates…"), clicked=self.ask_tidy)
        self.tidy_button.setToolTip(
            tr("Delete results identical to a newer one (the newest is kept)")
        )
        self.discovery_button = button(
            tr("Make a discovery package…"), clicked=self.make_discovery
        )
        self.discovery_button.setToolTip(
            tr(
                "The claims of this report's run, with everything needed to "
                "check them: data, patch, nodes' code, environment, results"
            )
        )
        self.open_discovery_button = button(
            tr("Open a discovery package…"), clicked=self.choose_discovery
        )
        self.open_discovery_button.setToolTip(
            tr("Read a discovery someone shared, check it, and do it again")
        )
        # two equal columns: the report, its tidying, then discoveries
        side_layout.addLayout(
            button_grid(
                [
                    [self.export_button, self.open_folder],
                    [self.tidy_button],
                    [self.discovery_button, self.open_discovery_button],
                ]
            )
        )
        self.panels = PanelGroup("results", self, self.theme)
        reports_panel = Panel(
            self.panels, "reports", tr("Reports"), side, header=False, expandable=False
        )
        head.addWidget(reports_panel.controls)
        split.addWidget(reports_panel)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        self.banner = Banner()
        right_layout.addWidget(self.banner)
        self.pages = QStackedWidget()
        self.empty = EmptyState(
            tr("No results yet"),
            tr(
                "Reports appear here once a patch with a Report node has run in the "
                "Patch section (or from the terminal: trifola run <patch> --project "
                "<project folder>)."
            ),
        )
        self.no_project = EmptyState(
            tr("No project open"), tr("Open a project to read its results.")
        )
        views = QSplitter(Qt.Orientation.Horizontal)
        self.left = ReportView(self.theme)
        self.right = ReportView(self.theme)
        self.right.hide()
        views.addWidget(self.left)
        views.addWidget(self.right)
        self.left.verticalScrollBar().valueChanged.connect(self._follow)
        self.views = views
        for page in (self.no_project, self.empty, views):
            self.pages.addWidget(page)
        right_layout.addWidget(self.pages, 1)
        split.addWidget(right)
        split.setStretchFactor(1, 1)
        split.setSizes([320, 900])
        self.panels.splitter("main", split)
        self.panels.ready()
        state.project_changed.connect(self.refresh)
        state.sessions_changed.connect(self.sessions_changed)
        if themes is not None:
            themes.changed.connect(self.set_theme)
        self.refresh()

    # ------------------------------------------------------------ list --

    def refresh(self) -> None:
        """List the project's reports, newest run first."""
        project = self.state.project
        for target in (self.list, self.other):
            target.blockSignals(True)
            target.clear()
            target.blockSignals(False)
        self.banner.hide()
        for widget in (self.open_folder, self.export_button):
            widget.setEnabled(False)
        if project is None:
            self.root = None
            self.entries = []
            self.tidy_button.setEnabled(False)
            self.pages.setCurrentWidget(self.no_project)
            return
        self.root = project.folder / "results"
        self.entries = reports.entries(project.folder)
        self._find_outdated()
        self.tidy_button.setEnabled(len(self.entries) > 1)
        for entry in self.entries:
            tip = "\n".join(
                part
                for part in (
                    entry.title,
                    when(entry.run_time),
                    str(entry.path.relative_to(project.folder)),
                    entry.summary(limit=8),
                )
                if part
            )
            for target in (self.list, self.other):
                item = QListWidgetItem(entry.title)
                item.setData(ROLE, entry)
                item.setToolTip(tip)
                target.addItem(item)
        if not self.entries:
            self.pages.setCurrentWidget(self.empty)
            return
        self.pages.setCurrentWidget(self.views)
        self._prepare_figures()
        self.list.setCurrentRow(0)
        self._filter(self.filter.text())

    def _find_outdated(self) -> None:
        """Which reports read sessions that have been read differently since."""
        project = self.state.project
        contents: dict[str, str | None] = {}

        def now(name: str) -> str | None:
            if project is None:
                return None
            if name not in contents:
                contents[name] = session_content(project, name)
            return contents[name]

        self.outdated = {
            str(e.path): found
            for e in self.entries
            if (found := reports.outdated(e.record, now))
        }
        self.delegate.outdated = self.outdated
        self.other_delegate.outdated = self.outdated

    def sessions_changed(self) -> None:
        """A session was imported again: say which reports it leaves behind."""
        if self.state.project is None or not self.entries:
            return
        self._find_outdated()
        for target, view in ((self.list, self.left), (self.other, self.right)):
            target.viewport().update()
            item = target.currentItem()
            if item is not None:
                self._show(view, item.data(ROLE))

    def _prepare_figures(self) -> None:
        """Make the figures' screen copies in the background, once."""
        if self.tasks is None:
            return
        figures = [
            p for e in self.entries for p in e.folder.rglob("*.png") if p.is_file()
        ]

        def work() -> int:
            for path in figures:
                rich.fitted(path)
            return len(figures)

        self.tasks.run(tr("Preparing figures"), work, lambda _n: None, lambda *_: None)

    def _filter(self, text: str) -> None:
        words = text.lower().split()
        for target in (self.list, self.other):
            for i in range(target.count()):
                item = target.item(i)
                entry: Entry = item.data(ROLE)
                haystack = " ".join(
                    (
                        entry.title,
                        entry.patch,
                        entry.node,
                        when(entry.run_time),
                        entry.summary(limit=20),
                        item.toolTip(),
                    )
                ).lower()
                item.setHidden(not all(w in haystack for w in words))

    def current_entry(self) -> Entry | None:
        """The report on the left, if any."""
        item = self.list.currentItem()
        value = item.data(ROLE) if item is not None else None
        return value if isinstance(value, Entry) else None

    def current_path(self) -> Path | None:
        """The main file of the report on the left, if any."""
        entry = self.current_entry()
        return entry.path if entry is not None else None

    # ------------------------------------------------------------ show --

    def previous(self, entry: Entry) -> Entry | None:
        """The run of the same patch and node just before this one."""
        if entry.record is None:
            return None
        found = False
        for other in self.entries:
            if other is entry:
                found = True
            elif (
                found
                and other.record is not None
                and (other.patch, other.node) == (entry.patch, entry.node)
            ):
                return other
        return None

    def page_of(self, entry: Entry) -> list[str | Path]:
        """The page of a report: the run's card and the report (kept once made).

        HTML, cut where a figure is drawn live (see :func:`rich.markdown_parts`).
        """
        try:
            stamp = entry.path.stat().st_mtime_ns
        except OSError:
            stamp = 0
        earlier = self.outdated.get(str(entry.path), ())
        key = (str(entry.path), stamp, self.theme.name, earlier)
        if key not in self.pages_cache:
            try:
                text = entry.path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                # replaced by an identical run since the list was made
                return [
                    rich.callout(
                        self.theme,
                        "info",
                        tr("This result is no longer here"),
                        tr("A newer identical run has taken its place."),
                    )
                ]
            card = run_card(self.theme, entry, self.previous(entry), earlier)
            parts = rich.markdown_parts(text, self.theme, entry.folder)
            if parts and isinstance(parts[0], str):
                parts[0] = card + parts[0]
            else:
                parts.insert(0, card)
            self.pages_cache[key] = parts
        return self.pages_cache[key]

    def _show(self, view: ReportView, entry: Entry) -> None:
        view.show_parts(self.page_of(entry), entry.folder)

    def _selected(self, item: QListWidgetItem | None, *_: object) -> None:
        for widget in (self.open_folder, self.export_button):
            widget.setEnabled(item is not None)
        entry = item.data(ROLE) if item is not None else None
        self.discovery_button.setEnabled(
            isinstance(entry, Entry) and entry.record is not None
        )
        if item is not None:
            self._show(self.left, item.data(ROLE))

    def _other_selected(self, item: QListWidgetItem | None, *_: object) -> None:
        if item is not None:
            self._show(self.right, item.data(ROLE))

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

    def set_theme(self, theme: Theme) -> None:
        """Redraw in another theme."""
        self.theme = theme
        self.panels.set_theme(theme)
        self.delegate.theme = theme
        self.other_delegate.theme = theme
        for view in (self.left, self.right):
            view.set_theme(theme)
        self.list.viewport().update()
        self.other.viewport().update()
        current = self.list.currentItem()
        if current is not None:
            self._selected(current)
        other = self.other.currentItem()
        if other is not None and self.right.isVisible():
            self._other_selected(other)

    # --------------------------------------------------------- actions --

    def _open_folder(self) -> None:
        path = self.current_path()
        if path is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    # -------------------------------------------------------- discoveries --

    def run_of(self, entry: Entry) -> RunResult:
        """Run again, from the cache, the run a report was made by.

        Raises:
            DiscoveryError: If it is not the same run any more (the patch,
                its nodes or its data changed since).
        """
        from trifola.cli.commands import find_patch, registry_for
        from trifola.engine import environments
        from trifola.engine.discovery import check_record, patch_of_record
        from trifola.engine.runner import Engine

        project = self.state.project
        if project is None or entry.record is None:
            raise DiscoveryError(tr("This report has no record of its run."))
        patch = patch_of_record(project.folder, entry.record, find_patch)
        engine = Engine(
            project.folder,
            registry_for(project.folder),
            None,
            project.manifest.get("environment"),
            environments.default_environment(),
        )
        plan = engine.plan(patch)
        check_record(plan, entry.record)
        return engine.run(plan)

    def make_discovery(self) -> None:
        """Run again from the cache, then open the window that makes a discovery."""
        entry = self.current_entry()
        project = self.state.project
        if entry is None or project is None or self.tasks is None:
            return
        self.banner.show_message(tr("Gathering the run of this report…"), "info")

        def opened(result: RunResult) -> None:
            self.banner.hide()
            self.discovery_window(result).exec()

        def failed(message: str, _trace: str) -> None:
            self.banner.show_message(message, "caution")

        self.tasks.run(
            tr("Gathering a run"), lambda: self.run_of(entry), opened, failed
        )

    def discovery_window(self, result: RunResult) -> DiscoveryWindow:
        """The window that makes a discovery from a run (not yet shown)."""
        assert self.state.project is not None and self.tasks is not None
        return DiscoveryWindow(self.state.project, result, self.tasks, self)

    def choose_discovery(self) -> None:
        """Ask for a discovery package, then show it."""
        chosen, _kind = QFileDialog.getOpenFileName(
            self,
            tr("Choose a discovery: discovery.json, in its folder"),
            "",
            tr("Discovery packages (discovery.json)"),
        )
        if chosen:
            window = self.open_discovery(Path(chosen).parent)
            if window is not None:
                window.exec()

    def open_discovery(self, folder: Path) -> OpenDiscoveryWindow | None:
        """The window of a discovery package (not yet shown)."""
        from trifola.cli.commands import registry_for

        if self.tasks is None:
            return None
        try:
            return OpenDiscoveryWindow(
                folder,
                self.tasks,
                self.theme,
                self._open_project,
                registry_for,
                self,
            )
        except DiscoveryError as problem:
            self.banner.show_message(str(problem), "problem")
            return None

    def _open_project(self, folder: Path) -> None:
        self.state.open_project(folder)
        self.state.navigate.emit("project")

    def choose_export(self) -> None:
        """Ask where to save the report on screen as Markdown."""
        entry = self.current_entry()
        if entry is None:
            return
        moment = entry.run_time.astimezone() if entry.run_time else None
        suggested = (
            f"{entry.patch}_{moment:%Y-%m-%d_%H%M}.md" if moment else "report.md"
        )
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Export the report as Markdown"), suggested, tr("Markdown (*.md)")
        )
        if path:
            self.export_to(Path(path))

    def export_to(self, target: Path) -> Path | None:
        """Save the report on screen as ``target``, its figures beside it."""
        entry = self.current_entry()
        if entry is None:
            return None
        try:
            written = reports.export_markdown(entry.path, target)
        except OSError as problem:
            self.banner.show_message(
                tr("The report could not be written: {why}").format(why=problem),
                "problem",
            )
            return None
        self.banner.show_message(
            tr("Written to {path}, its figures in {folder}.").format(
                path=written, folder=f"{written.stem}_figures"
            ),
            "good",
            tr("Show"),
            lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(written.parent))),
        )
        return written

    def ask_tidy(self) -> None:
        """Say how many duplicates there are, and offer to delete them."""
        count = sum(len(g) - 1 for g in reports.duplicates(self.entries))
        if not count:
            self.banner.show_message(
                tr("No duplicates: every result differs from the others."), "good"
            )
            return
        self.banner.show_message(
            tr(
                "{n} result(s) are identical to a newer one of the same patch. Delete "
                "them? The newest of each is kept."
            ).format(n=count),
            "caution",
            tr("Delete {n}").format(n=count),
            self.tidy,
        )

    def tidy(self) -> list[Path]:
        """Delete the results identical to a newer one."""
        project = self.state.project
        if project is None:
            return []
        removed = reports.remove_duplicates(project.folder)
        self.pages_cache.clear()
        self.refresh()
        self.banner.show_message(
            tr("{n} duplicate(s) deleted.").format(n=len(removed)), "good"
        )
        return removed
