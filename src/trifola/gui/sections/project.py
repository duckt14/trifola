# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Project: create or open one; its sessions, runs and campaigns at a glance.

Without a project open, the section is a welcome page with the recent
projects. With one open, it shows the linked sessions with the state of their
sheets and of their files (checked in the background: a session moved
elsewhere can be located again, a session whose files changed can be
imported again), the latest runs from ``logs/`` and the campaigns.
"""

from __future__ import annotations

import contextlib
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QScrollArea,
    QStackedWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from trifola.core import settings
from trifola.core.project import ProjectError, SessionCheck, SessionStatus
from trifola.gui import icons
from trifola.gui.sections.data import ROLE, sheet_words, table
from trifola.gui.state import AppState
from trifola.gui.tasks import Tasks
from trifola.gui.theme import Theme, ThemeManager, logo
from trifola.gui.widgets import (
    Banner,
    Card,
    Paragraph,
    button,
    centred,
    duration,
    label,
)


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("ProjectSection", text)


def iso_moment(text: str | None) -> str:
    """An ISO time as a local date and time for tables."""
    if not text:
        return "—"
    try:
        return datetime.fromisoformat(text).astimezone().strftime("%d %b %Y %H:%M")
    except ValueError:
        return text


class Welcome(QWidget):
    """Create, open, or reopen a recent project."""

    def __init__(self, section: ProjectSection) -> None:
        super().__init__()
        self.section = section
        layout = QVBoxLayout(self)
        layout.addStretch(1)
        self.logo = QLabel()
        self.logo.setObjectName("logo")
        self.logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.logo)
        self._draw_logo(section.themes.theme)
        section.themes.changed.connect(self._draw_logo)
        title = label("TRIFOLA", "title")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        words = Paragraph(
            tr(
                "Analysis of plant and fungal electrophysiology. A project "
                "keeps the sessions you link, their review sheets, and every "
                "result."
            ),
            "muted",
            width=520,
        )
        words.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.words = words
        layout.addLayout(centred(words))
        layout.addSpacing(14)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(
            button(tr("New project…"), primary=True, clicked=section.choose_create)
        )
        row.addWidget(button(tr("Open project…"), clicked=section.choose_open))
        row.addStretch(1)
        layout.addLayout(row)
        layout.addSpacing(18)
        self.recent_title = label(tr("Recent projects"), "subheading")
        self.recent_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.recent_title)
        self.recent = QListWidget()
        self.recent.setFixedWidth(520)
        self.recent.setMaximumHeight(220)
        self.recent.itemActivated.connect(
            lambda item: section.open_folder(Path(item.data(ROLE)))
        )
        layout.addLayout(centred(self.recent))
        layout.addStretch(2)

    def _draw_logo(self, theme: Theme) -> None:
        """The logo, in the accent of the theme."""
        self.logo.setPixmap(logo(theme, 96, self.devicePixelRatioF()))

    def refresh(self) -> None:
        """List the recent projects that still exist."""
        self.recent.clear()
        for folder in settings.recent_projects():
            if not (folder / "project.json").is_file():
                continue
            item = QListWidgetItem(f"{folder.name}\n{folder.parent}")
            item.setData(ROLE, str(folder))
            item.setToolTip(str(folder))
            self.recent.addItem(item)
        self.recent_title.setVisible(self.recent.count() > 0)
        self.recent.setVisible(self.recent.count() > 0)


class Overview(QWidget):
    """The open project."""

    def __init__(self, section: ProjectSection) -> None:
        super().__init__()
        self.section = section
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        inner = QWidget()
        scroll.setWidget(inner)
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(10)

        head = QHBoxLayout()
        self.title = label("", "title")
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(button(tr("Close project"), clicked=section.state.close_project))
        layout.addLayout(head)
        self.folder = label("", "caption", selectable=True)
        layout.addWidget(self.folder)
        self.banner = Banner()
        layout.addWidget(self.banner)

        card = Card()
        card.body.addWidget(label(tr("Description"), "subheading"))
        self.description = QPlainTextEdit()
        self.description.setPlaceholderText(
            tr("What this project is about, in a few lines.")
        )
        self.description.setMaximumHeight(80)
        card.body.addWidget(self.description)
        save_row = QHBoxLayout()
        save_row.addStretch(1)
        save_row.addWidget(
            button(tr("Save description"), clicked=self._save_description)
        )
        card.body.addLayout(save_row)
        layout.addWidget(card)

        sessions_head = QHBoxLayout()
        sessions_head.addWidget(label(tr("Sessions"), "heading"))
        sessions_head.addStretch(1)
        sessions_head.addWidget(
            button(tr("Import session…"), clicked=section.import_requested)
        )
        sessions_head.addWidget(
            button(tr("Import CSV files…"), clicked=section.import_csv_requested)
        )
        layout.addLayout(sessions_head)
        self.sessions = table(
            [tr("Session"), tr("Files"), tr("Sheets"), tr("Recordings"), tr("Imported")]
        )
        self.sessions.setMinimumHeight(140)
        self.sessions.itemActivated.connect(self._session_activated)
        layout.addWidget(self.sessions)
        layout.addWidget(
            label(
                tr(
                    "Double-click a session to see it in Data. A session "
                    "that was moved can be located again; one whose "
                    "files changed can be imported again."
                ),
                "caption",
                wrap=True,
            )
        )

        layout.addWidget(label(tr("Campaigns"), "heading"))
        self.campaigns = table(
            [tr("Campaign"), tr("Organism"), tr("Recordings"), tr("Links")]
        )
        self.campaigns.setMinimumHeight(90)
        layout.addWidget(self.campaigns)

        layout.addWidget(label(tr("Latest runs"), "heading"))
        self.runs = table(
            [tr("Started"), tr("Patch"), tr("Outcome"), tr("Nodes"), tr("Duration")]
        )
        self.runs.setMinimumHeight(120)
        layout.addWidget(self.runs)
        layout.addWidget(
            label(
                tr(
                    "Patches run in the Patch section, or from the terminal "
                    "with “trifola run”, appear here."
                ),
                "caption",
                wrap=True,
            )
        )
        layout.addStretch(1)
        self.checks: dict[str, SessionCheck] = {}

    def refresh(self) -> None:
        """Show the open project."""
        project = self.section.state.project
        if project is None:
            return
        theme = self.section.themes.theme
        self.title.setText(project.name)
        self.folder.setText(str(project.folder))
        if not self.description.hasFocus():
            self.description.setPlainText(project.description)
        self.sessions.clear()
        for entry in project.sessions():
            name = str(entry["name"])
            nodes = sorted(int(n) for n in entry.get("recordings", {}))
            sheets = [project.sheet(name, n) for n in nodes]
            reviewed = sum(1 for s in sheets if s is not None and s.reviewed)
            words, shape = (
                tr("{r} of {n} reviewed").format(r=reviewed, n=len(nodes)),
                "good" if reviewed == len(nodes) and nodes else "caution",
            )
            if any(s is not None and s.pending for s in sheets):
                words += (
                    " · "
                    + sheet_words(
                        next(s for s in sheets if s is not None and s.pending)
                    )[0]
                )
            item = QTreeWidgetItem(
                [
                    name,
                    "",
                    words,
                    ", ".join(map(str, nodes)),
                    iso_moment(entry.get("imported_at")),
                ]
            )
            item.setIcon(2, icons.icon(shape, theme))
            item.setData(0, ROLE, name)
            self._show_check(item, self.checks.get(name))
            self.sessions.addTopLevelItem(item)
        self.campaigns.clear()
        for campaign in project.campaigns().campaigns:
            confirmed = sum(1 for m in campaign.members if m.confirmed)
            item = QTreeWidgetItem(
                [
                    campaign.name,
                    campaign.organism,
                    str(len(campaign.members)),
                    tr("{c} of {n} confirmed").format(
                        c=confirmed, n=len(campaign.members)
                    ),
                ]
            )
            item.setIcon(
                3, icons.icon("good" if campaign.confirmed else "caution", theme)
            )
            self.campaigns.addTopLevelItem(item)
        self.runs.clear()
        for run in project.runs(limit=20):
            self.runs.addTopLevelItem(self._run_item(run))

    def _run_item(self, run: dict[str, Any]) -> QTreeWidgetItem:
        nodes = run.get("nodes") or []
        states = [str(n.get("state", "")) for n in nodes if isinstance(n, dict)]
        if run.get("ok"):
            outcome, shape = tr("completed"), "good"
        elif "Cancelled" in states:
            outcome, shape = tr("cancelled"), "caution"
        else:
            outcome, shape = tr("failed"), "problem"
        reused = sum(1 for s in states if s == "Cached")
        count = (
            tr("{n} ({r} reused)").format(n=len(states), r=reused)
            if reused
            else str(len(states))
        )
        seconds: float | None = None
        with contextlib.suppress(KeyError, ValueError):
            seconds = (
                datetime.fromisoformat(str(run["finished"]))
                - datetime.fromisoformat(str(run["started"]))
            ).total_seconds()
        item = QTreeWidgetItem(
            [
                iso_moment(run.get("started")),
                str(run.get("patch", "—")),
                outcome,
                count,
                duration(seconds),
            ]
        )
        item.setIcon(2, icons.icon(shape, self.section.themes.theme))
        item.setToolTip(0, str(run.get("path", "")))
        return item

    def _show_check(self, item: QTreeWidgetItem, check: SessionCheck | None) -> None:
        theme = self.section.themes.theme
        if check is None:
            item.setText(1, tr("checking…"))
            item.setIcon(1, icons.icon("dot", theme))
            return
        words, shape = {
            SessionStatus.FOUND: (tr("in place"), "good"),
            SessionStatus.MISSING: (tr("missing"), "problem"),
            SessionStatus.CHANGED: (tr("changed"), "caution"),
        }[check.status]
        item.setText(1, words)
        item.setIcon(1, icons.icon(shape, theme))
        item.setToolTip(
            1, str(check.folder) if not check.changed else ", ".join(check.changed)
        )

    def set_checks(self, checks: list[SessionCheck]) -> None:
        """Show the state of each session's files, once verified."""
        self.checks = {c.name: c for c in checks}
        for i in range(self.sessions.topLevelItemCount()):
            item = self.sessions.topLevelItem(i)
            if item is not None:
                self._show_check(item, self.checks.get(item.data(0, ROLE)))
        missing = [c for c in checks if c.status is SessionStatus.MISSING]
        changed = [c for c in checks if c.status is SessionStatus.CHANGED]
        if missing:
            first = missing[0]
            self.banner.show_message(
                tr(
                    "{n} session(s) not found where the project expects them, for "
                    "example {name}."
                ).format(n=len(missing), name=first.name),
                "problem",
                tr("Locate {name}…").format(name=first.name),
                lambda: self.section.locate(first.name),
            )
        elif changed:
            first = changed[0]
            self.banner.show_message(
                tr(
                    "The files of {n} session(s) changed since import, for example "
                    "{name}."
                ).format(n=len(changed), name=first.name),
                "caution",
                tr("Import {name} again").format(name=first.name),
                lambda: self.section.reimport(first),
            )
        else:
            self.banner.hide()

    def _save_description(self) -> None:
        project = self.section.state.project
        if project is not None:
            project.set_description(self.description.toPlainText())
            self.banner.show_message(tr("Description saved."), "good")

    def _session_activated(self, item: QTreeWidgetItem, _column: int) -> None:
        name = item.data(0, ROLE)
        check = self.checks.get(name)
        if check is not None and check.status is SessionStatus.MISSING:
            self.section.locate(name)
        elif check is not None and check.status is SessionStatus.CHANGED:
            self.section.reimport(check)
        else:
            self.section.show_session(name)


class ProjectSection(QWidget):
    """Welcome page without a project, overview with one."""

    def __init__(
        self,
        state: AppState,
        tasks: Tasks,
        themes: ThemeManager,
        data: Any,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.state = state
        self.tasks = tasks
        self.themes = themes
        self.data = data
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.pages = QStackedWidget()
        self.welcome = Welcome(self)
        self.overview = Overview(self)
        self.pages.addWidget(self.welcome)
        self.pages.addWidget(self.overview)
        self.problem = Banner()
        box = QVBoxLayout()
        box.setContentsMargins(24, 12, 24, 0)
        box.addWidget(self.problem)
        layout.addLayout(box)
        layout.addWidget(self.pages, 1)
        state.project_changed.connect(self.refresh)
        state.sessions_changed.connect(self.refresh)
        state.campaigns_changed.connect(self.refresh)
        state.sheet_changed.connect(lambda *_: self._refresh_overview(verify=False))
        state.runs_changed.connect(lambda: self._refresh_overview(verify=False))
        themes.changed.connect(lambda _t: self._refresh_overview(verify=False))
        self.refresh()

    def refresh(self) -> None:
        """Show the welcome page or the open project."""
        if self.state.project is None:
            self.welcome.refresh()
            self.pages.setCurrentWidget(self.welcome)
            return
        self.problem.hide()
        self.pages.setCurrentWidget(self.overview)
        self._refresh_overview(verify=True)

    def _refresh_overview(self, verify: bool) -> None:
        project = self.state.project
        if project is None:
            return
        if verify:
            self.overview.checks = {}
        self.overview.refresh()
        if verify:
            names = [str(e["name"]) for e in project.sessions()]
            self.tasks.run(
                tr("Checking session files"),
                lambda: [project.verify_session(n) for n in names],
                self._verified,
            )

    def _verified(self, checks: list[SessionCheck]) -> None:
        if self.state.project is not None:
            self.overview.set_checks(checks)

    # ------------------------------------------------------------ actions --

    def choose_create(self) -> None:
        """Ask for an empty folder and create a project in it."""
        folder = QFileDialog.getExistingDirectory(
            self, tr("Choose an empty folder for the new project")
        )
        if folder:
            self.create_folder(Path(folder))

    def create_folder(self, folder: Path) -> None:
        """Create a project in a folder."""
        try:
            self.state.create_project(folder)
        except (ProjectError, OSError) as problem:
            self.problem.show_message(str(problem), "problem")

    def choose_open(self) -> None:
        """Ask for a project folder and open it."""
        folder = QFileDialog.getExistingDirectory(self, tr("Choose a project folder"))
        if folder:
            self.open_folder(Path(folder))

    def open_folder(self, folder: Path) -> None:
        """Open a project folder."""
        try:
            self.state.open_project(folder)
        except (ProjectError, OSError) as problem:
            self.problem.show_message(str(problem), "problem")

    def import_requested(self) -> None:
        """Import a session; Data comes forward once a folder is chosen."""
        self.data.choose_import(lambda: self.state.navigate.emit("data"))

    def import_csv_requested(self) -> None:
        """Import a folder of CSV files; Data comes forward once accepted."""
        self.data.choose_csv_import(lambda: self.state.navigate.emit("data"))

    def locate(self, name: str) -> None:
        """Locate a session that was moved (the outcome shows in Data)."""
        self.state.navigate.emit("data")
        self.data.locate(name)

    def reimport(self, check: SessionCheck) -> None:
        """Import again a session whose files changed."""
        self.state.navigate.emit("data")
        self.data.import_again(check.name)

    def show_session(self, name: str) -> None:
        """Show the first recording of a session in Data."""
        project = self.state.project
        if project is None:
            return
        nodes = sorted(int(n) for n in project.entry(name).get("recordings", {}))
        self.state.navigate.emit("data")
        if nodes:
            self.data.select(name, nodes[0])
