# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The state the sections share: the open project, and what changed in it."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal

from mycelia.core import settings
from mycelia.core.model import Session
from mycelia.core.project import Project
from mycelia.core.review import ReviewSheet


class AppState(QObject):
    """The open project and the signals that keep the sections in step."""

    project_changed = Signal()
    sessions_changed = Signal()
    sheet_changed = Signal(str, int)
    campaigns_changed = Signal()
    runs_changed = Signal()  # a run ended: its record is in logs/
    results_changed = Signal()  # reports were added to results/
    catalogue_changed = Signal()  # an entry, a sighting or a catalogue changed
    navigate = Signal(str)  # name of a section to show

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.project: Project | None = None
        self.sessions: dict[str, Session] = {}

    def open_project(self, folder: Path) -> Project:
        """Open a project and make it the current one."""
        project = Project.open(folder)
        self._set(project)
        return project

    def create_project(self, folder: Path, name: str | None = None) -> Project:
        """Create a project and make it the current one."""
        project = Project.create(folder, name or folder.name)
        self._set(project)
        return project

    def close_project(self) -> None:
        """Close the current project."""
        self.project = None
        self.sessions.clear()
        self.project_changed.emit()

    def _set(self, project: Project) -> None:
        self.project = project
        self.sessions.clear()
        settings.add_recent_project(project.folder)
        self.project_changed.emit()

    def save_sheet(self, sheet: ReviewSheet) -> None:
        """Save a review sheet and tell the sections."""
        if self.project is None:
            return
        self.project.save_sheet(sheet)
        self.sheet_changed.emit(sheet.session, sheet.node)
