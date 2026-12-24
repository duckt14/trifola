# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Data: import a session, look at every recording, review its sheet.

Three ways in: a USNEA session, which describes itself; a week (or a day)
of the monitoring station that came before USNEA, recognised by its day
folders (:mod:`trifola.core.station`); and a folder of CSV files, read with
an input structure in the guided import (one window, with a preview of what
the import would give).

On the left, the project's sessions with their recordings, and the
campaigns. In the middle, the whole recording on one time axis, with what
the checks found under it. On the right, the review sheet. Reading and
importing run in the background; the window never waits on them.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QMessageBox,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QTreeWidgetItemIterator,
    QVBoxLayout,
    QWidget,
)

from trifola.core import package
from trifola.core.campaign import Campaign, CampaignError
from trifola.core.model import Session
from trifola.core.organisms import MISSING_WORDS, Organism, OrganismError, Organisms
from trifola.core.project import (
    ImportReport,
    ProjectError,
    SessionCheck,
    SessionStatus,
)
from trifola.core.review import ReviewSheet
from trifola.core.structure import Found, Place
from trifola.gui import icons, pages
from trifola.gui.organism import OrganismDialog
from trifola.gui.panels import Panel, PanelGroup
from trifola.gui.plots import RecordingPlots
from trifola.gui.review_panel import ReviewPanel
from trifola.gui.rich import Html, RichView
from trifola.gui.share import ShareWindow
from trifola.gui.state import AppState
from trifola.gui.structure_dialog import StructureDialog
from trifola.gui.tasks import Tasks
from trifola.gui.theme import Theme, ThemeManager
from trifola.gui.widgets import (
    Banner,
    EmptyState,
    button,
    button_grid,
    duration,
    label,
)

SESSION, RECORDING, CAMPAIGN = "session", "recording", "campaign"
ROLE = Qt.ItemDataRole.UserRole
SETTLE_MS = 40
"""How long a recording's page waits, hidden, for its layout to settle."""


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("DataSection", text)


def moment(t_unix: float | None) -> str:
    """A date and time for tables."""
    if t_unix is None:
        return "—"
    return datetime.fromtimestamp(float(t_unix)).strftime("%d %b %Y %H:%M:%S")


def sheet_words(sheet: ReviewSheet | None) -> tuple[str, str]:
    """A sheet's state in words, with the shape that goes with it."""
    if sheet is None:
        return tr("No sheet"), "none"
    if sheet.reviewed:
        return tr("Reviewed"), "good"
    if sheet.pending:
        return tr("To look at"), "caution"
    return tr("Unreviewed"), "dot"


def table(headers: list[str], sortable: bool = False) -> QTreeWidget:
    """A flat, read-only table, in the order rows are added unless sortable."""
    widget = QTreeWidget()
    widget.setHeaderLabels(headers)
    widget.setRootIsDecorated(False)
    widget.setUniformRowHeights(True)
    widget.setAlternatingRowColors(False)
    widget.setSortingEnabled(sortable)
    widget.header().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
    widget.header().setStretchLastSection(True)
    return widget


class RecordingView(QWidget):
    """One recording: its picture, its checks, notices, diary and segments."""

    correct_requested = Signal()
    """A check or a notice was double-clicked, for a session that can be read again."""

    def __init__(
        self,
        theme: Theme,
        parent: QWidget | None = None,
        panels: PanelGroup | None = None,
    ) -> None:
        super().__init__(parent)
        self.theme = theme
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 8, 8)
        layout.setSpacing(6)
        self.title = label("", "title")
        self.subtitle = label("", "muted", wrap=True)
        layout.addWidget(self.title)
        layout.addWidget(self.subtitle)
        split = QSplitter(Qt.Orientation.Vertical)
        self.split = split
        self.plots = RecordingPlots(theme)
        self.tabs = QTabWidget()
        self.checks = table([tr("Check"), tr("Status"), tr("Summary")])
        self.evidence = RichView(theme)
        self.evidence.setMinimumHeight(80)
        self.evidence.show_page(
            Html(theme).para(tr("Select a check to see its evidence."), "muted")
        )
        checks_page = QWidget()
        checks_layout = QVBoxLayout(checks_page)
        checks_layout.setContentsMargins(0, 6, 0, 0)
        checks_split = QSplitter(Qt.Orientation.Vertical)
        checks_split.addWidget(self.checks)
        checks_split.addWidget(self.evidence)
        checks_split.setStretchFactor(0, 3)
        checks_split.setStretchFactor(1, 2)
        checks_layout.addWidget(checks_split, 1)
        self.checks.currentItemChanged.connect(self._show_evidence)
        self.correctable = False
        """Whether the session was read with an input structure, to correct."""
        self.notices = table(
            [tr("Severity"), tr("Code"), tr("File"), tr("Message")], sortable=True
        )
        self.diary = table(
            [tr("Time"), tr("Category"), tr("Level"), tr("Node"), tr("Text")]
        )
        self.segments = table(
            [
                tr("Boot"),
                tr("Begins after"),
                tr("Start"),
                tr("End"),
                tr("Duration"),
                tr("Samples"),
                tr("Measured rate"),
            ]
        )
        for view in (self.checks, self.notices):
            view.itemDoubleClicked.connect(self._double_clicked)
        self.tabs.addTab(checks_page, tr("Checks"))
        self.tabs.addTab(self.notices, tr("Notices"))
        self.tabs.addTab(self.diary, tr("Diary"))
        self.tabs.addTab(self.segments, tr("Segments"))
        if panels is not None:
            signals = Panel(panels, "signals", tr("Signals"), self.plots)
            details = Panel(panels, "details", tr("Details"), self.tabs, header=False)
            self.tabs.setCornerWidget(details.controls, Qt.Corner.TopRightCorner)
            split.addWidget(signals)
            split.addWidget(details)
        else:
            split.addWidget(self.plots)
            split.addWidget(self.tabs)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        layout.addWidget(split, 1)

    def set_theme(self, theme: Theme) -> None:
        """Redraw in another theme."""
        self.theme = theme
        self.plots.set_theme(theme)
        self.evidence.set_theme(theme)
        self._show_evidence(self.checks.currentItem())

    def show_recording(
        self,
        session: Session,
        node: int,
        record: dict[str, Any] | None,
        correctable: bool = False,
    ) -> None:
        """Show a recording and what its import found.

        ``correctable``: the session was read with an input structure, so a
        double click on a check or a notice opens it to be corrected.
        """
        self.correctable = correctable
        recording = session.recordings[node]
        self.title.setText(tr("Node {n}").format(n=node))
        parts = [p for p in (recording.organism, recording.point) if p]
        start = recording.segments[0].start_t if recording.segments else None
        end = recording.segments[-1].end_t if recording.segments else None
        span = (end - start) if start is not None and end is not None else None
        parts.append(
            tr("{session}, {start}, {span}").format(
                session=session.name, start=moment(start), span=duration(span)
            )
        )
        self.subtitle.setText(" · ".join(parts))
        self.plots.show_recording(session, node)
        self._fill_checks(record, node)
        self._fill_notices(session, record, node)
        self._fill_diary(session, node)
        self._fill_segments(session, node)
        self._hint_correction()

    def _hint_correction(self) -> None:
        """Say, on every check and notice, that a double click corrects the import."""
        hint = (
            tr(
                "Double-click to open how this session was read, correct it and "
                "import it again"
            )
            if self.correctable
            else ""
        )
        for view in (self.checks, self.notices):
            for index in range(view.topLevelItemCount()):
                item = view.topLevelItem(index)
                if item is None:
                    continue
                for column in range(view.columnCount()):
                    shown = item.toolTip(column) or item.text(column)
                    if hint:
                        item.setToolTip(column, f"{shown}\n\n{hint}" if shown else hint)

    def _double_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        if self.correctable and item is not None:
            self.correct_requested.emit()

    def _status_item(self, item: QTreeWidgetItem, column: int, status: str) -> None:
        item.setText(column, tr(status))
        item.setIcon(
            column, icons.icon(icons.STATUS_SHAPE.get(status, "dot"), self.theme)
        )

    def _fill_checks(self, record: dict[str, Any] | None, node: int) -> None:
        self.checks.clear()
        self._show_evidence(None)
        results = (record or {}).get("recordings", {}).get(str(node))
        if not results:
            item = QTreeWidgetItem(
                [
                    tr(
                        "No check results recorded: import the session "
                        "again to see them."
                    ),
                    "",
                    "",
                ]
            )
            self.checks.addTopLevelItem(item)
            return
        for result in results:
            item = QTreeWidgetItem(
                [result.get("title") or result["check"], "", result.get("summary", "")]
            )
            self._status_item(item, 1, str(result.get("status", "")))
            item.setData(0, ROLE, result)
            item.setToolTip(2, result.get("summary", ""))
            self.checks.addTopLevelItem(item)

    def _show_evidence(self, item: QTreeWidgetItem | None, *_: object) -> None:
        result = item.data(0, ROLE) if item is not None else None
        page = Html(self.theme)
        if not isinstance(result, dict):
            page.para(tr("Select a check to see its evidence."), "muted")
            self.evidence.show_page(page)
            return
        status = str(result.get("status", ""))
        kind = {
            "passed": "good",
            "warning": "caution",
            "failed": "problem",
        }.get(status, "info")
        page.callout(
            kind,
            result.get("title") or result.get("check", ""),
            result.get("summary", ""),
        )
        evidence = result.get("evidence") or {}
        page.facts(
            [
                (str(k).replace("_", " ").capitalize(), pages.meta_value(str(k), v))
                for k, v in evidence.items()
            ]
        )
        if result.get("notices"):
            page.para(
                tr("Notices: {codes}").format(codes=", ".join(result["notices"])),
                "muted small",
            )
        self.evidence.show_page(page)

    def _fill_notices(
        self, session: Session, record: dict[str, Any] | None, node: int
    ) -> None:
        self.notices.clear()
        found = (record or {}).get("notices")
        if found is None:
            found = [
                {
                    "code": n.code,
                    "severity": n.severity.value,
                    "message": n.message,
                    "node": n.node,
                    "file": n.file,
                }
                for n in session.notices
            ]
        for notice in found:
            if notice.get("node") not in (None, node):
                continue
            item = QTreeWidgetItem(
                ["", notice["code"], notice.get("file") or "", notice["message"]]
            )
            self._status_item(item, 0, str(notice["severity"]))
            item.setToolTip(3, notice["message"])
            self.notices.addTopLevelItem(item)

    def _fill_diary(self, session: Session, node: int) -> None:
        self.diary.clear()
        for entry in session.diary:
            if entry.node not in (None, node):
                continue
            item = QTreeWidgetItem(
                [
                    moment(entry.t_unix),
                    entry.category,
                    str(entry.level),
                    "" if entry.node is None else str(entry.node),
                    entry.text,
                ]
            )
            item.setToolTip(4, entry.text)
            self.diary.addTopLevelItem(item)

    def _fill_segments(self, session: Session, node: int) -> None:
        self.segments.clear()
        for segment in session.recordings[node].segments:
            rate = segment.measured_rate_sps
            self.segments.addTopLevelItem(
                QTreeWidgetItem(
                    [
                        str(segment.boot),
                        tr(segment.after.value),
                        moment(segment.start_t),
                        moment(segment.end_t),
                        duration(segment.end_t - segment.start_t),
                        str(segment.rows),
                        "—" if rate is None else f"{rate:.3f} sps",
                    ]
                )
            )


class CampaignView(QWidget):
    """One campaign: its organism, members, gaps, their confirmation."""

    confirm_requested = Signal(str, int)
    describe_requested = Signal(str)

    def __init__(self, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.theme = theme
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        self.title = label("", "title")
        self.subtitle = label("", "muted", wrap=True)
        layout.addWidget(self.title)
        layout.addWidget(self.subtitle)
        layout.addWidget(label(tr("Organism"), "heading"))
        organism = QHBoxLayout()
        column = QVBoxLayout()
        self.organism_title = label("", "subheading", wrap=True)
        self.organism_state = label("", "caption", wrap=True)
        column.addWidget(self.organism_title)
        column.addWidget(self.organism_state)
        organism.addLayout(column, 1)
        self.describe = button(
            tr("Describe the organism…"),
            clicked=lambda: self.describe_requested.emit(self.title.text()),
        )
        self.describe.setToolTip(
            tr(
                "What it is and how the electrodes touch it: needed to share the "
                "recordings of this campaign"
            )
        )
        organism.addWidget(self.describe, 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(organism)
        layout.addWidget(label(tr("Members"), "heading"))
        self.members = table(
            [
                tr("Session"),
                tr("Node"),
                tr("Address"),
                tr("Start"),
                tr("End"),
                tr("Link"),
            ]
        )
        layout.addWidget(self.members, 2)
        row = QHBoxLayout()
        row.addWidget(
            label(
                tr(
                    "A proposed link joins a recording to the campaign only "
                    "once you confirm it."
                ),
                "caption",
                wrap=True,
            ),
            1,
        )
        self.confirm = button(tr("Confirm link"), primary=True, clicked=self._confirm)
        row.addWidget(self.confirm)
        layout.addLayout(row)
        layout.addWidget(label(tr("Gaps between members"), "heading"))
        self.gaps = table([tr("From"), tr("To"), tr("Gap")])
        layout.addWidget(self.gaps, 1)
        self.members.currentItemChanged.connect(self._selected)

    def show_campaign(
        self, campaign: Campaign, organism: Organism | None = None
    ) -> None:
        """Show a campaign, with the description of what it records."""
        self.title.setText(campaign.name)
        organism = organism or Organism(campaign.name)
        missing = organism.missing()
        if organism.kind or organism.scientific_name:
            self.organism_title.setText(organism.title())
        else:
            self.organism_title.setText(tr("Not described yet"))
        self.organism_state.setText(
            tr("Ready to share.")
            if not missing
            else tr("Needed to share: {what}.").format(
                what="; ".join(tr(MISSING_WORDS[m]) for m in missing)
            )
        )
        state = (
            tr("all links confirmed")
            if campaign.confirmed
            else tr("some links still proposed")
        )
        self.subtitle.setText(
            tr("Organism {organism} · {n} recording(s) · {state}").format(
                organism=campaign.organism, n=len(campaign.members), state=state
            )
        )
        self.members.clear()
        for member in sorted(campaign.members, key=lambda m: m.start_t):
            words, shape = (
                (tr("confirmed"), "good")
                if member.confirmed
                else (tr("proposed"), "caution")
            )
            item = QTreeWidgetItem(
                [
                    member.session,
                    str(member.node),
                    member.mac or "—",
                    moment(member.start_t),
                    moment(member.end_t),
                    words,
                ]
            )
            item.setIcon(5, icons.icon(shape, self.theme))
            item.setData(0, ROLE, (member.session, member.node, member.confirmed))
            self.members.addTopLevelItem(item)
        self.gaps.clear()
        for before, after, gap in campaign.gaps():
            words = (
                duration(gap)
                if gap >= 0
                else tr("overlap of {d}").format(d=duration(-gap))
            )
            self.gaps.addTopLevelItem(
                QTreeWidgetItem(
                    [
                        f"{before.session} · {before.node}",
                        f"{after.session} · {after.node}",
                        words,
                    ]
                )
            )
        self._selected(self.members.currentItem())

    def _selected(self, item: QTreeWidgetItem | None, *_: object) -> None:
        data = item.data(0, ROLE) if item is not None else None
        self.confirm.setEnabled(data is not None and not data[2])

    def _confirm(self) -> None:
        item = self.members.currentItem()
        if item is not None:
            session, node, _confirmed = item.data(0, ROLE)
            self.confirm_requested.emit(session, node)


class DataSection(QWidget):
    """Sessions, recordings, campaigns; the picture and the review sheet."""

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
        self.current: tuple[str, int] | None = None
        self.importing = False
        self.csv_dialog: StructureDialog | None = None

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(split)
        self.panels = PanelGroup("data", self, themes.theme)

        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(12, 12, 6, 12)
        head = QHBoxLayout()
        head.addWidget(label(tr("Data"), "title"))
        head.addStretch(1)
        self.import_button = button(
            tr("Import session…"), primary=True, clicked=self.choose_import
        )
        self.import_button.setToolTip(
            tr(
                "A USNEA session, a week of the monitoring station, or the folder "
                "of an open package someone shared (Ctrl+I)"
            )
        )
        self.package_button = button(
            tr("Import a package…"), clicked=self.choose_package
        )
        self.package_button.setToolTip(
            tr(
                "An open package someone shared, as its .zip or its folder: every "
                "file is checked before anything is imported"
            )
        )
        self.csv_button = button(
            tr("Import CSV files…"), clicked=self.choose_csv_import
        )
        self.csv_button.setToolTip(
            tr(
                "Read a folder of CSV files from another instrument, with an input "
                "structure (Ctrl+Shift+I)"
            )
        )
        self.share_button = button(tr("Share…"), clicked=self.choose_share)
        self.share_button.setToolTip(
            tr(
                "Write recordings as an open package anyone can read, without "
                "TRIFOLA: you choose the licence, the place's detail, and every "
                "name and note that leaves"
            )
        )
        side_layout.addLayout(head)
        # two equal columns: what comes in above, what else below
        buttons = button_grid(
            [
                [self.import_button, self.csv_button],
                [self.package_button, self.share_button],
            ]
        )
        side_layout.addLayout(buttons)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Recording"), tr("Sheet")])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents
        )
        self.tree.setAccessibleName(tr("Sessions and campaigns"))
        self.tree.setIndentation(14)
        self.tree.currentItemChanged.connect(self._selected)
        side_layout.addWidget(self.tree, 1)
        sessions = Panel(
            self.panels,
            "sessions",
            tr("Sessions"),
            side,
            header=False,
            expandable=False,
        )
        head.addWidget(sessions.controls)
        split.addWidget(sessions)

        middle = QWidget()
        middle_layout = QVBoxLayout(middle)
        middle_layout.setContentsMargins(0, 0, 0, 0)
        self.banner = Banner()
        banner_box = QVBoxLayout()
        banner_box.setContentsMargins(16, 10, 8, 0)
        banner_box.addWidget(self.banner)
        middle_layout.addLayout(banner_box)
        self.pages = QStackedWidget()
        self.empty = EmptyState(
            tr("Nothing selected"),
            tr(
                "Import a session (USNEA, or a week of the monitoring station) or "
                "a folder of CSV files, then choose one of its recordings on the "
                "left."
            ),
        )
        self.no_project = EmptyState(
            tr("No project open"),
            tr("Open or create a project in the Project section first."),
        )
        self.loading = EmptyState(
            tr("Reading…"), tr("The recording is being read in the background.")
        )
        self.recording = RecordingView(themes.theme, panels=self.panels)
        self.recording.correct_requested.connect(self.correct_current)
        self.campaign = CampaignView(themes.theme)
        for page in (
            self.no_project,
            self.empty,
            self.loading,
            self.recording,
            self.campaign,
        ):
            self.pages.addWidget(page)
        middle_layout.addWidget(self.pages, 1)
        split.addWidget(middle)

        self.review = ReviewPanel()
        self.review.setMinimumWidth(300)
        review = Panel(self.panels, "review", tr("Review sheet"), self.review, False)
        self.review.head.addWidget(review.controls)
        split.addWidget(review)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 0)
        split.setSizes([330, 720, 350])
        self.panels.splitter("main", split)
        self.panels.splitter("recording", self.recording.split)
        self.panels.ready()

        self.review.sheet_edited.connect(self._sheet_edited)
        self.review.add_window_requested.connect(
            lambda: self.recording.plots.add_window_in_view(tr("excluded by hand"))
        )
        self.recording.plots.transient_edited.connect(
            lambda seconds: self.review.correct("transient_s", seconds)
        )
        self.recording.plots.excluded_edited.connect(
            lambda windows: self.review.correct("excluded", windows)
        )
        self.campaign.confirm_requested.connect(self._confirm_link)
        self.campaign.describe_requested.connect(self._describe)
        state.project_changed.connect(self.refresh)
        state.sessions_changed.connect(self.refresh)
        state.campaigns_changed.connect(self.refresh)
        state.sheet_changed.connect(self._sheet_changed)
        themes.changed.connect(self._theme_changed)
        self.refresh()

    # -------------------------------------------------------------- tree --

    def refresh(self) -> None:
        """Rebuild the list of sessions and campaigns, keeping the selection."""
        project = self.state.project
        keep = self.current
        self.tree.blockSignals(True)
        self.tree.clear()
        self.import_button.setEnabled(project is not None and not self.importing)
        self.csv_button.setEnabled(project is not None and not self.importing)
        self.package_button.setEnabled(project is not None and not self.importing)
        self.share_button.setEnabled(project is not None and bool(project.sessions()))
        if project is None:
            self.tree.blockSignals(False)
            self.current = None
            self.banner.hide()
            self.review.show_sheet(None)
            self.pages.setCurrentWidget(self.no_project)
            return
        theme = self.themes.theme
        sessions_root = QTreeWidgetItem([tr("Sessions"), ""])
        sessions_root.setFlags(Qt.ItemFlag.ItemIsEnabled)
        self.tree.addTopLevelItem(sessions_root)
        chosen: QTreeWidgetItem | None = None
        for entry in project.sessions():
            name = str(entry["name"])
            record = project.import_record(name) or {}
            labels = record.get("labels", {})
            session_item = QTreeWidgetItem([name, ""])
            session_item.setData(0, ROLE, (SESSION, name))
            session_item.setToolTip(0, str(project.session_path(entry)))
            sessions_root.addChild(session_item)
            for node in sorted(int(n) for n in entry.get("recordings", {})):
                about = labels.get(str(node), {})
                text = " · ".join(
                    str(p)
                    for p in (
                        tr("Node {n}").format(n=node),
                        about.get("organism"),
                        about.get("point"),
                    )
                    if p
                )
                words, shape = sheet_words(project.sheet(name, node))
                item = QTreeWidgetItem([text, words])
                item.setIcon(1, icons.icon(shape, theme))
                item.setData(0, ROLE, (RECORDING, name, node))
                item.setToolTip(0, text)
                session_item.addChild(item)
                if keep == (name, node):
                    chosen = item
        campaigns_root = QTreeWidgetItem([tr("Campaigns"), ""])
        campaigns_root.setFlags(Qt.ItemFlag.ItemIsEnabled)
        self.tree.addTopLevelItem(campaigns_root)
        try:
            organisms = project.organisms()
        except OrganismError as problem:
            self.banner.show_message(str(problem), "problem")
            organisms = Organisms()
        for campaign in project.campaigns().campaigns:
            words, shape = (
                (tr("Confirmed"), "good")
                if campaign.confirmed
                else (tr("Proposed"), "caution")
            )
            if not organisms.get(campaign.name).complete:
                words += " · " + tr("to describe")
                shape = "caution"
            item = QTreeWidgetItem([campaign.name, words])
            item.setToolTip(
                1,
                tr("Links: {links}. Organism: {organism}.").format(
                    links=tr("all confirmed") if campaign.confirmed else tr("proposed"),
                    organism=tr("described")
                    if organisms.get(campaign.name).complete
                    else tr("still to describe before sharing"),
                ),
            )
            item.setIcon(1, icons.icon(shape, theme))
            item.setData(0, ROLE, (CAMPAIGN, campaign.name))
            campaigns_root.addChild(item)
        self.tree.expandAll()
        self.tree.blockSignals(False)
        if chosen is not None:
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(chosen)
            self.tree.blockSignals(False)
        elif self.pages.currentWidget() in (self.no_project, self.recording):
            self.current = None
            self.review.show_sheet(None)
            self.pages.setCurrentWidget(self.empty)

    def _selected(self, item: QTreeWidgetItem | None, *_: object) -> None:
        data = item.data(0, ROLE) if item is not None else None
        if not data:
            return
        if data[0] == RECORDING:
            self.open_recording(data[1], data[2])
        elif data[0] == CAMPAIGN:
            self._show_campaign(data[1])

    def select(self, session: str, node: int) -> None:
        """Select a recording in the list (and so open it)."""
        item = self.item_of(session, node)
        if item is not None:
            self.tree.setCurrentItem(item)

    def item_of(self, session: str, node: int) -> QTreeWidgetItem | None:
        """The list's row of a recording, if listed."""
        found = QTreeWidgetItemIterator(self.tree)
        while found.value() is not None:
            item = found.value()
            if item.data(0, ROLE) == (RECORDING, session, node):
                return item
            found += 1
        return None

    # ------------------------------------------------------------ import --

    def choose_import(self, then: Callable[[], None] | None = None) -> None:
        """Ask for a session folder and import it.

        ``then`` runs only once a folder is chosen (another section brings
        Data forward with it); cancelling leaves everything where it was.
        """
        if self.state.project is None or self.importing:
            return
        folder = QFileDialog.getExistingDirectory(
            self,
            tr("Choose a USNEA session, a week of the station, or an open package"),
        )
        if folder:
            if then is not None:
                then()
            self.import_folder(Path(folder))

    def choose_package(self) -> None:
        """Ask for an open package (its .zip, or the marker in its folder)."""
        if self.state.project is None or self.importing:
            return
        chosen, _kind = QFileDialog.getOpenFileName(
            self,
            tr(
                "Choose an open package: its .zip, or trifola-package.json in "
                "its folder"
            ),
            "",
            tr("Open packages (*.zip trifola-package.json)"),
        )
        if chosen:
            path = Path(chosen)
            self.import_folder(path.parent if path.name == package.MARKER else path)

    def choose_csv_import(self, then: Callable[[], None] | None = None) -> None:
        """Ask for a folder of CSV files and open the guided import on it.

        ``then`` runs only when the guided import is accepted, as for
        :meth:`choose_import`.
        """
        if self.state.project is None or self.importing:
            return
        folder = QFileDialog.getExistingDirectory(
            self, tr("Choose a folder of CSV files")
        )
        if folder:
            self.start_csv_import(Path(folder), then)

    def start_csv_import(
        self, folder: Path, then: Callable[[], None] | None = None
    ) -> StructureDialog | None:
        """Open the guided import on a folder; it imports when accepted."""
        project = self.state.project
        if project is None:
            return None
        dialog = StructureDialog(
            self.tasks, self.themes.theme, project.folder, folder, parent=self
        )
        self.csv_dialog = dialog

        def accepted() -> None:
            outcome = dialog.outcome
            if outcome is None:
                return
            if then is not None:
                then()
            self._import(
                outcome.session_name,
                lambda: project.import_session(
                    folder, structure=outcome.found, name=outcome.session_name
                ),
            )

        dialog.accepted.connect(accepted)
        dialog.open()
        return dialog

    def correct_current(self) -> None:
        """Open how the shown session was read, to correct it and import it again."""
        if self.current is not None:
            self.correct_import(self.current[0])

    def correct_import(self, name: str) -> StructureDialog | None:
        """Open the guided import on a session as it was read, to correct it.

        The folder and the structure come back as they were, and the name
        stays the session's: accepted, and confirmed, the session is
        imported again in its place. Results made on it stay in Results,
        marked as computed on an earlier version.
        """
        project = self.state.project
        if project is None or self.importing:
            return None
        try:
            settings = project.import_settings(name)
        except ProjectError as problem:
            self.banner.show_message(str(problem), "problem")
            return None
        if settings is None:
            self.banner.show_message(
                tr(
                    "{name} describes itself: there is no structure to correct "
                    "in how it was read."
                ).format(name=name),
                "info",
            )
            return None
        folder, used = settings
        dialog = StructureDialog(
            self.tasks,
            self.themes.theme,
            project.folder,
            folder,
            start=Found(used, Place.FILE, None),
            fixed_name=name,
            parent=self,
        )
        self.csv_dialog = dialog

        def accepted() -> None:
            outcome = dialog.outcome
            if outcome is None or not self.confirm_reimport(name):
                return
            self._import(
                name,
                lambda: project.import_session(
                    folder, structure=outcome.found, name=name
                ),
            )

        dialog.accepted.connect(accepted)
        dialog.open()
        return dialog

    def confirm_reimport(self, name: str) -> bool:
        """Whether to import a session again in its place (asks)."""
        answer = QMessageBox.question(
            self,
            tr("Import {name} again?").format(name=name),
            tr(
                "{name} will be read again with the corrected structure and take "
                "the place of the session as it is now. Review sheets of "
                "recordings that read differently will be proposed again. "
                "Results already made on it stay in Results, marked as computed "
                "on an earlier version."
            ).format(name=name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Yes,
        )
        return answer == QMessageBox.StandardButton.Yes

    def share_window(self) -> ShareWindow | None:
        """The guided window that shares recordings (not yet shown)."""
        project = self.state.project
        if project is None:
            return None
        return ShareWindow(
            project, self.tasks, self, described=self.state.campaigns_changed.emit
        )

    def choose_share(self) -> None:
        """Share recordings as an open package, step by step."""
        window = self.share_window()
        if window is not None:
            window.exec()

    def import_folder(self, folder: Path) -> None:
        """Import a session folder in the background."""
        project = self.state.project
        if project is None:
            return
        if package.looks_like(folder) or package.is_archive(folder):
            self.importing = True
            self.import_button.setEnabled(False)
            self.csv_button.setEnabled(False)
            self.package_button.setEnabled(False)
            self.banner.show_message(
                tr("Checking and importing the package {name}…").format(
                    name=folder.name
                ),
                "info",
            )
            self.tasks.run(
                tr("Importing {name}").format(name=folder.name),
                lambda: project.import_package(folder),
                self._imported_package,
                self._import_failed,
            )
            return
        self._import(folder.name, lambda: project.import_session(folder))

    def _imported_package(self, reports: list[ImportReport]) -> None:
        for report in reports:
            self._imported(report)
        self.banner.show_message(
            tr(
                "Imported {n} session(s) from an open package: every file checked "
                "against its fingerprint. What the package says of each recording "
                "is proposed in its review sheet, for you to confirm or change."
            ).format(n=len(reports)),
            "good",
        )

    def import_again(self, name: str) -> None:
        """Import a linked session again, the way it was first imported."""
        project = self.state.project
        if project is None:
            return
        self._import(name, lambda: project.import_again(name))

    def _import(self, name: str, work: Callable[[], ImportReport]) -> None:
        self.importing = True
        self.import_button.setEnabled(False)
        self.csv_button.setEnabled(False)
        self.package_button.setEnabled(False)
        self.banner.show_message(tr("Importing {name}…").format(name=name), "info")
        self.tasks.run(
            tr("Importing {name}").format(name=name),
            work,
            self._imported,
            self._import_failed,
        )

    def _imported(self, report: ImportReport) -> None:
        self.importing = False
        session = report.session
        self.state.sessions[session.name] = session
        warnings = sum(1 for n in session.notices if n.severity.value != "info")
        pending = sum(len(r.sheet.pending) for r in report.recordings)
        words = tr("Imported {name}: {n} recording(s).").format(
            name=session.name, n=len(report.recordings)
        )
        if report.changed_files:
            words += " " + tr(
                "Files changed since the last import: {files}; the sheets "
                "of changed recordings were proposed again."
            ).format(files=", ".join(report.changed_files))
        if warnings:
            words += " " + tr("{n} notice(s) worth reading.").format(n=warnings)
        if pending:
            words += " " + tr("{n} field(s) to look at in the sheets.").format(
                n=pending
            )
        self.state.sessions_changed.emit()
        self.state.campaigns_changed.emit()
        self.banner.show_message(words, "caution" if warnings or pending else "good")
        if report.recordings:
            self.select(session.name, report.recordings[0].node)

    def _import_failed(self, message: str, _trace: str) -> None:
        self.importing = False
        self.import_button.setEnabled(self.state.project is not None)
        self.csv_button.setEnabled(self.state.project is not None)
        self.package_button.setEnabled(self.state.project is not None)
        self.banner.show_message(
            tr("The session could not be imported: {why}").format(why=message),
            "problem",
        )

    # --------------------------------------------------------- recording --

    def open_recording(self, name: str, node: int) -> None:
        """Show a recording, reading its session in the background if needed."""
        project = self.state.project
        if project is None:
            return
        self.current = (name, node)
        self.banner.hide()
        cached = self.state.sessions.get(name)
        if cached is not None:
            self._show(name, node, cached)
            return
        self.pages.setCurrentWidget(self.loading)
        self.review.show_sheet(None)

        def work() -> tuple[SessionCheck, Session | None]:
            check = project.verify_session(name)
            if check.status is not SessionStatus.FOUND:
                return check, None
            return check, project.open_session(name)

        self.tasks.run(
            tr("Reading {name}").format(name=name),
            work,
            lambda found: self._opened(name, node, *found),
            self._open_failed,
        )

    def _opened(
        self, name: str, node: int, check: SessionCheck, session: Session | None
    ) -> None:
        if self.current != (name, node):
            if session is not None:
                self.state.sessions[name] = session
            return
        if check.status is SessionStatus.MISSING:
            self.pages.setCurrentWidget(self.empty)
            self.banner.show_message(
                tr(
                    "The session {name} is not where the project expects it "
                    "({folder}). "
                    "If you moved it, show TRIFOLA where it is now."
                ).format(name=name, folder=check.folder),
                "problem",
                tr("Locate…"),
                lambda: self.locate(name),
            )
            return
        if check.status is SessionStatus.CHANGED:
            self.pages.setCurrentWidget(self.empty)
            self.banner.show_message(
                tr(
                    "Files of {name} changed since it was imported: {files}. Import it "
                    "again to check them and propose new sheets where needed."
                ).format(name=name, files=", ".join(check.changed)),
                "caution",
                tr("Import again"),
                lambda: self.import_again(name),
            )
            return
        assert session is not None
        self.state.sessions[name] = session
        self._show(name, node, session)

    def _open_failed(self, message: str, _trace: str) -> None:
        self.pages.setCurrentWidget(self.empty)
        self.banner.show_message(
            tr("The recording could not be read: {why}").format(why=message), "problem"
        )

    def _show(self, name: str, node: int, session: Session) -> None:
        project = self.state.project
        if project is None or node not in session.recordings:
            return
        # Drawn behind a still picture: the plots, the review sheet and the
        # overlays change the layout one after the other, and every step
        # painted would show as a jolt. The page is shown again once the
        # layout has settled.
        page = self.recording
        page.setUpdatesEnabled(False)
        QTimer.singleShot(SETTLE_MS, lambda: page.setUpdatesEnabled(True))
        try:
            correctable = project.import_settings(name) is not None
        except ProjectError:
            correctable = False
        self.recording.show_recording(
            session, node, project.import_record(name), correctable
        )
        self.pages.setCurrentWidget(self.recording)
        sheet = project.sheet(name, node)
        self.review.show_sheet(sheet)
        if sheet is not None:
            self._overlays(sheet)
        else:
            self.banner.show_message(
                tr(
                    "This recording has no review sheet: import its "
                    "session again to propose one."
                ),
                "caution",
            )

    def _overlays(self, sheet: ReviewSheet) -> None:
        fields = sheet.current.fields
        self.recording.plots.set_overlays(
            float(fields["transient_s"].value), list(fields["excluded"].value)
        )

    def locate(self, name: str) -> None:
        """Ask where a moved session is, and relink it if its files match."""
        project = self.state.project
        if project is None:
            return
        folder = QFileDialog.getExistingDirectory(
            self, tr("Where is {name} now?").format(name=name)
        )
        if not folder:
            return

        def done(_result: object) -> None:
            self.banner.show_message(
                tr("{name} relinked: its files are the same.").format(name=name), "good"
            )
            self.state.sessions_changed.emit()
            if self.current and self.current[0] == name:
                self.open_recording(*self.current)

        self.tasks.run(
            tr("Checking {name}").format(name=name),
            lambda: project.relink_session(name, Path(folder)),
            done,
            lambda message, _t: self.banner.show_message(message, "problem"),
        )

    # ------------------------------------------------------------- sheet --

    def _sheet_edited(self, sheet: ReviewSheet) -> None:
        self.state.save_sheet(sheet)
        self._overlays(sheet)

    def _sheet_changed(self, session: str, node: int) -> None:
        project = self.state.project
        item = self.item_of(session, node)
        if project is None or item is None:
            return
        words, shape = sheet_words(project.sheet(session, node))
        item.setText(1, words)
        item.setIcon(1, icons.icon(shape, self.themes.theme))

    # ---------------------------------------------------------- campaign --

    def _show_campaign(self, name: str) -> None:
        project = self.state.project
        if project is None:
            return
        campaign = project.campaigns().get(name)
        if campaign is None:
            return
        self.current = None
        self.banner.hide()
        self.review.show_sheet(None)
        self.campaign.show_campaign(campaign, self._organism(name))
        self.pages.setCurrentWidget(self.campaign)

    def _organism(self, name: str) -> Organism:
        project = self.state.project
        if project is None:
            return Organism(name)
        try:
            return project.organisms().get(name)
        except OrganismError as problem:
            self.banner.show_message(str(problem), "problem")
            return Organism(name)

    def describe_organism(self, name: str) -> OrganismDialog | None:
        """The window that describes a campaign's organism (not yet shown)."""
        if self.state.project is None:
            return None
        return OrganismDialog(self._organism(name), self)

    def _describe(self, name: str) -> None:
        project = self.state.project
        dialog = self.describe_organism(name)
        if project is None or dialog is None:
            return
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.save_organism(dialog.result_organism())

    def save_organism(self, organism: Organism) -> None:
        """Write a campaign's description and show it."""
        project = self.state.project
        if project is None:
            return
        try:
            project.save_organisms(project.organisms().put(organism))
        except (OrganismError, OSError) as problem:
            self.banner.show_message(str(problem), "problem")
            return
        campaign = project.campaigns().get(organism.campaign)
        if campaign is not None:
            self.campaign.show_campaign(campaign, organism)
        self.state.campaigns_changed.emit()

    def _confirm_link(self, session: str, node: int) -> None:
        project = self.state.project
        if project is None:
            return
        try:
            campaigns = project.campaigns().confirm(session, node)
        except CampaignError as problem:
            self.banner.show_message(str(problem), "problem")
            return
        project.save_campaigns(campaigns)
        target = campaigns.containing(session, node)
        if target is not None:
            self.campaign.show_campaign(target, self._organism(target.name))
        self.state.campaigns_changed.emit()

    # ------------------------------------------------------------- theme --

    def _theme_changed(self, theme: Theme) -> None:
        self.panels.set_theme(theme)
        self.recording.set_theme(theme)
        self.campaign.theme = theme
        self.refresh()
