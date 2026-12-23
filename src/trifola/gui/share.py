# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The guided window that shares recordings as an open package.

One choice per step, each explained in plain words, in the order a person
thinks of them: what to share; what was recorded (every organism described);
who made the data and under which licence; where, and how precisely; every
name and note that would leave; the files; a last look at everything that
will leave; then the package is written and checked. Nothing is written
before the last step, and the window says, at every step, what is missing
before going on.

It does what ``trifola share create`` does (:mod:`trifola.engine.sharing`);
``docs/SHARING.md`` describes the package.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QRadioButton,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from trifola.core import settings
from trifola.core.organisms import MISSING_WORDS, Organism
from trifola.core.project import Project
from trifola.engine import sharing
from trifola.engine.sharing import (
    LICENCES,
    PLACE_LEVELS,
    PLACE_WORDS,
    Author,
    PackageReport,
    Place,
    SharedText,
    SharePlan,
)
from trifola.gui.organism import OrganismDialog
from trifola.gui.tasks import Tasks
from trifola.gui.widgets import StatusStrip, button, label

SETTINGS_KEY = "sharing"
"""Where the authors and the licence last chosen are remembered."""

STEPS = (
    "What to share",
    "Organisms",
    "Authors and licence",
    "Place",
    "Names and notes",
    "Files",
    "Review",
    "Writing",
)

PLACE_ABOUT = {
    "none": "Nothing about where the recordings were made leaves. The safest "
    "choice, and the default.",
    "words": "Only the words you write: a region or a country (Piedmont, "
    "Italy). No coordinates.",
    "10km": "Coordinates rounded to 0.1°: about 10 km, enough to say the "
    "climate, not to find a garden.",
    "1km": "Coordinates rounded to 0.01°: about 1 km, a part of a town.",
    "exact": "The coordinates as you write them. Think of who lives there "
    "before choosing this.",
}
"""What each level of the place shares, in words."""

FORMAT_ABOUT = {
    ("csv",): "CSV: opens in anything, a spreadsheet included. Larger files.",
    ("parquet",): "Parquet: compact and exact, but needs Python, R or a "
    "similar tool to open.",
    ("csv", "parquet"): "Both: CSV for everyone, Parquet for those who "
    "prefer it. Twice the space.",
}


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("ShareWindow", text)


class _Progress(QObject):
    """Carries what the writing says from its thread to the window."""

    said = Signal(str)


def _page(title: str, about: str) -> tuple[QWidget, QVBoxLayout]:
    """A step's page: its title, what it is for, and room for the rest."""
    page = QWidget()
    outer = QVBoxLayout(page)
    outer.setContentsMargins(0, 0, 0, 0)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QScrollArea.Shape.NoFrame)
    inner = QWidget()
    column = QVBoxLayout(inner)
    column.setContentsMargins(4, 0, 12, 0)
    column.addWidget(label(title, "title"))
    column.addWidget(label(about, "muted", wrap=True))
    column.addSpacing(6)
    scroll.setWidget(inner)
    outer.addWidget(scroll)
    return page, column


class ShareWindow(QDialog):
    """Share some of a project's recordings as an open package, step by step."""

    def __init__(
        self,
        project: Project,
        tasks: Tasks,
        parent: QWidget | None = None,
        described: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self.project = project
        self.tasks = tasks
        self.described = described or (lambda: None)
        """Called when an organism's description is saved from here."""
        self.report: PackageReport | None = None
        self.texts: list[SharedText] = []
        self._texts_for: tuple[str, ...] | None = None
        self.setWindowTitle(tr("Share recordings"))
        self.resize(920, 680)
        remembered = settings.get(SETTINGS_KEY) or {}

        outer = QVBoxLayout(self)
        body = QHBoxLayout()
        self.steps = QListWidget()
        self.steps.setFixedWidth(200)
        self.steps.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.steps.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for number, step in enumerate(STEPS, start=1):
            self.steps.addItem(QListWidgetItem(f"{number}. {tr(step)}"))
        body.addWidget(self.steps)
        self.pages = QStackedWidget()
        body.addWidget(self.pages, 1)
        outer.addLayout(body, 1)
        self.strip = StatusStrip()
        outer.addWidget(self.strip)
        row = QHBoxLayout()
        self.back_button = button(tr("Back"), clicked=self.back)
        row.addWidget(self.back_button)
        row.addStretch(1)
        self.close_button = button(tr("Cancel"), clicked=self.reject)
        row.addWidget(self.close_button)
        self.next_button = button(tr("Next"), primary=True, clicked=self.next)
        row.addWidget(self.next_button)
        outer.addLayout(row)

        self._what_page()
        self._organisms_page()
        self._authors_page(remembered)
        self._place_page()
        self._texts_page()
        self._files_page()
        self._review_page()
        self._writing_page()
        self.progress = _Progress(self)
        self.progress.said.connect(self._said)
        self.go(0)

    # ------------------------------------------------------------- pages --

    def _what_page(self) -> None:
        page, column = _page(
            tr("What to share"),
            tr(
                "Choose the sessions to share, and give the package a title. "
                "Whoever receives it will read the recordings without TRIFOLA "
                "and without knowing your instrument: in microvolts, with UTC "
                "times, in plain tables described in words."
            ),
        )
        column.addWidget(label(tr("Sessions"), "heading"))
        self.sessions = QListWidget()
        for entry in self.project.sessions():
            name = str(entry["name"])
            count = len(entry.get("recordings", {}))
            item = QListWidgetItem(
                tr("{name} · {n} recording(s)").format(name=name, n=count)
            )
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.sessions.addItem(item)
        self.sessions.setMaximumHeight(180)
        column.addWidget(self.sessions)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.title = QLineEdit(self.project.name)
        form.addRow(tr("Title"), self.title)
        self.description = QPlainTextEdit()
        self.description.setPlaceholderText(
            tr(
                "Left empty, TRIFOLA writes one from what was recorded: the "
                "organisms, the sessions, the dates."
            )
        )
        self.description.setFixedHeight(80)
        form.addRow(tr("Description (optional)"), self.description)
        self.keywords = QLineEdit()
        self.keywords.setPlaceholderText(tr("Separated by commas: mycelium, sound art"))
        form.addRow(tr("Keywords (optional)"), self.keywords)
        column.addLayout(form)
        column.addStretch(1)
        self.pages.addWidget(page)

    def _organisms_page(self) -> None:
        page, column = _page(
            tr("Organisms"),
            tr(
                "Whoever receives the recordings must know what was recorded: "
                "what each organism is, and how the electrodes touch it. Every "
                "organism of the sessions chosen must be described; describe "
                "here what is missing."
            ),
        )
        self.organisms = QTableWidget(0, 3)
        self.organisms.setHorizontalHeaderLabels(
            [tr("Organism"), tr("Description"), ""]
        )
        self.organisms.verticalHeader().hide()
        self.organisms.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.organisms.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        column.addWidget(self.organisms, 1)
        self.pages.addWidget(page)

    def _authors_page(self, remembered: dict[str, Any]) -> None:
        page, column = _page(
            tr("Authors and licence"),
            tr(
                "Who made the data, as they want to be credited, and what others "
                "may do with them. An ORCID (https://orcid.org/…) lets others find "
                "an author without doubt; it is optional."
            ),
        )
        column.addWidget(label(tr("Authors"), "heading"))
        self.authors = QTableWidget(0, 2)
        self.authors.setHorizontalHeaderLabels(
            [tr("Name"), tr("ORCID or link (optional)")]
        )
        self.authors.verticalHeader().hide()
        self.authors.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch
        )
        self.authors.setMaximumHeight(150)
        for name, identifier in remembered.get("authors", []) or [["", ""]]:
            self._add_author(str(name), str(identifier))
        column.addWidget(self.authors)
        row = QHBoxLayout()
        row.addWidget(
            button(tr("Add an author"), clicked=lambda: self._add_author("", ""))
        )
        row.addWidget(button(tr("Remove the selected"), clicked=self._remove_author))
        row.addStretch(1)
        column.addLayout(row)
        column.addWidget(label(tr("Licence"), "heading"))
        self.licences = QButtonGroup(self)
        chosen = str(remembered.get("licence", "cc-by-4.0"))
        for key, licence in LICENCES.items():
            choice = QRadioButton(licence.title)
            choice.setProperty("licence", key)
            choice.setChecked(key == chosen)
            self.licences.addButton(choice)
            column.addWidget(choice)
            about = label(licence.words, "caption", wrap=True)
            about.setContentsMargins(24, 0, 0, 6)
            column.addWidget(about)
        if self.licences.checkedButton() is None:
            self.licences.buttons()[0].setChecked(True)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://zenodo.org/records/…")
        form.addRow(tr("Where it will be published (optional)"), self.url)
        column.addLayout(form)
        column.addStretch(1)
        self.pages.addWidget(page)

    def _add_author(self, name: str, identifier: str) -> None:
        row = self.authors.rowCount()
        self.authors.insertRow(row)
        self.authors.setItem(row, 0, QTableWidgetItem(name))
        self.authors.setItem(row, 1, QTableWidgetItem(identifier))

    def _remove_author(self) -> None:
        rows = sorted({i.row() for i in self.authors.selectedIndexes()}, reverse=True)
        for row in rows:
            self.authors.removeRow(row)

    def _place_page(self) -> None:
        page, column = _page(
            tr("Place"),
            tr(
                "Where the recordings were made can say something about the "
                "organisms (the climate, the season), but also about you: it can "
                "lead to your home or garden. Choose how precisely to share it."
            ),
        )
        self.levels = QButtonGroup(self)
        for level in PLACE_LEVELS:
            choice = QRadioButton(tr(PLACE_WORDS[level]).capitalize())
            choice.setProperty("level", level)
            choice.setChecked(level == "none")
            self.levels.addButton(choice)
            column.addWidget(choice)
            about = label(tr(PLACE_ABOUT[level]), "caption", wrap=True)
            about.setContentsMargins(24, 0, 0, 6)
            column.addWidget(about)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.place_name = QLineEdit()
        self.place_name.setPlaceholderText(tr("Piedmont, Italy"))
        form.addRow(tr("In words"), self.place_name)
        self.latitude = QLineEdit()
        self.latitude.setPlaceholderText("45.0378")
        form.addRow(tr("Latitude, in degrees (north positive)"), self.latitude)
        self.longitude = QLineEdit()
        self.longitude.setPlaceholderText("7.5512")
        form.addRow(tr("Longitude, in degrees (east positive)"), self.longitude)
        column.addLayout(form)
        self.place_preview = label("", "subheading", wrap=True)
        column.addWidget(self.place_preview)
        column.addStretch(1)
        self.levels.buttonToggled.connect(lambda *_: self._place_changed())
        for edit in (self.place_name, self.latitude, self.longitude):
            edit.textChanged.connect(self._place_changed)
        self.pages.addWidget(page)

    def _texts_page(self) -> None:
        page, column = _page(
            tr("Names and notes"),
            tr(
                "Every name and note that would leave with the package: session "
                "and organism names, positions of the electrodes, descriptions, "
                "notes and reasons from the review sheets. Change what should "
                "leave differently, or tick Leave out: a note left out is "
                "removed, a name left out becomes a neutral one (session 1, "
                "organism 1)."
            ),
        )
        self.text_table = QTableWidget(0, 3)
        self.text_table.setHorizontalHeaderLabels(
            [tr("Where it appears"), tr("As it will leave"), tr("Leave out")]
        )
        self.text_table.verticalHeader().hide()
        self.text_table.setWordWrap(True)
        header = self.text_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.text_table.setColumnWidth(0, 260)
        column.addWidget(self.text_table, 1)
        row = QHBoxLayout()
        row.addWidget(button(tr("Restore every text"), clicked=self._fill_texts))
        row.addStretch(1)
        column.addLayout(row)
        self.pages.addWidget(page)

    def _files_page(self) -> None:
        page, column = _page(
            tr("Files"),
            tr("How the signals are written, what else goes with them, and where."),
        )
        column.addWidget(label(tr("The signals"), "heading"))
        self.formats = QButtonGroup(self)
        for formats, words in FORMAT_ABOUT.items():
            choice = QRadioButton(tr(words))
            choice.setProperty("formats", list(formats))
            choice.setChecked(formats == ("csv",))
            self.formats.addButton(choice)
            column.addWidget(choice)
        column.addWidget(label(tr("Also"), "heading"))
        self.originals = QCheckBox(
            tr("The original files, and the input structure that read them")
        )
        column.addWidget(self.originals)
        self.originals_about = label(
            tr(
                "They let others check that the tables are what the instrument "
                "recorded. They leave as they are: the names and notes in them "
                "are not changed by the previous step."
            ),
            "caption",
            wrap=True,
        )
        self.originals_about.setContentsMargins(24, 0, 0, 6)
        column.addWidget(self.originals_about)
        self.zipped = QCheckBox(tr("Also as one .zip file, easier to send"))
        self.zipped.setChecked(True)
        column.addWidget(self.zipped)
        column.addWidget(label(tr("Where"), "heading"))
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        where = QHBoxLayout()
        self.parent_folder = QLineEdit(str(Path.home()))
        where.addWidget(self.parent_folder, 1)
        where.addWidget(button(tr("Choose…"), clicked=self._choose_folder))
        form.addRow(tr("In the folder"), where)
        self.package_name = QLineEdit()
        form.addRow(tr("A new folder named"), self.package_name)
        column.addLayout(form)
        column.addStretch(1)
        self.pages.addWidget(page)

    def _choose_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, tr("Where to write the package"), self.parent_folder.text()
        )
        if chosen:
            self.parent_folder.setText(chosen)

    def _review_page(self) -> None:
        page, column = _page(
            tr("Review"),
            tr(
                "Everything that will leave, in one place. Nothing has been "
                "written yet: go back to change anything."
            ),
        )
        self.summary = label("", wrap=True, selectable=True)
        self.summary.setTextFormat(Qt.TextFormat.RichText)
        column.addWidget(self.summary)
        column.addStretch(1)
        self.pages.addWidget(page)

    def _writing_page(self) -> None:
        page, column = _page(
            tr("Writing"),
            tr(
                "The package is written, then every file is checked against "
                "its SHA-256."
            ),
        )
        self.outcome = label("", wrap=True, selectable=True)
        self.outcome.setTextFormat(Qt.TextFormat.RichText)
        column.addWidget(self.outcome)
        row = QHBoxLayout()
        self.show_button = button(tr("Show the package"), clicked=self._show_package)
        self.show_button.hide()
        row.addWidget(self.show_button)
        row.addStretch(1)
        column.addLayout(row)
        column.addStretch(1)
        self.pages.addWidget(page)

    # -------------------------------------------------------- navigation --

    @property
    def step(self) -> int:
        """The step shown, from 0."""
        return self.pages.currentIndex()

    def go(self, step: int) -> None:
        """Show a step, preparing what it needs."""
        self.pages.setCurrentIndex(step)
        for number in range(self.steps.count()):
            item = self.steps.item(number)
            font = item.font()
            font.setBold(number == step)
            item.setFont(font)
            item.setForeground(
                self.palette().text() if number <= step else self.palette().mid()
            )
        name = STEPS[step]
        if name == "Organisms":
            self._fill_organisms()
        elif name == "Place":
            self._place_changed()
        elif name == "Names and notes":
            chosen = self.chosen_sessions()
            if self._texts_for != chosen:
                self._fill_texts()
        elif name == "Files":
            if not self.package_name.text().strip():
                self.package_name.setText(self.free_name())
        elif name == "Review":
            self._fill_review()
        writing = name == "Writing"
        self.back_button.setEnabled(step > 0 and not writing)
        self.next_button.setVisible(not writing)
        self.next_button.setText(
            tr("Write the package") if name == "Review" else tr("Next")
        )
        if not writing:
            self.strip.idle()

    def back(self) -> None:
        """The previous step."""
        if self.step > 0:
            self.go(self.step - 1)

    def next(self) -> None:
        """The next step, if this one is complete; else say what is missing."""
        missing = self.missing()
        if missing:
            self.strip.show_message(missing, "caution")
            return
        if STEPS[self.step] == "Review":
            self._write()
        self.go(self.step + 1)

    def missing(self) -> str:
        """What the step shown still needs, in words (empty when nothing)."""
        name = STEPS[self.step]
        if name == "What to share":
            if not self.chosen_sessions():
                return tr("Choose at least one session.")
            if not self.title.text().strip():
                return tr("Give the package a title.")
        elif name == "Organisms":
            left = [o.campaign for o in self._organisms() if not o.complete]
            if left:
                return tr("Describe first: {names}.").format(names=", ".join(left))
        elif name == "Authors and licence":
            if not any(a.name for a in self.chosen_authors()):
                return tr("Name at least one author: the person who made the data.")
        elif name == "Place":
            problem = self._place_problem()
            if problem:
                return problem
        elif name == "Names and notes":
            if self._texts_for is None:
                return tr("The names and notes are still being read.")
        elif name == "Files":
            parent = Path(self.parent_folder.text().strip()).expanduser()
            target = self.target()
            if not parent.is_dir():
                return tr("Choose a folder that exists.")
            if not self.package_name.text().strip():
                return tr("Name the package's folder.")
            if target.exists() and any(target.iterdir()):
                return tr(
                    "{folder} exists and is not empty: choose another name."
                ).format(folder=target)
        elif name == "Review":
            problems = sharing.problems(self.project, self.plan())
            if problems:
                return " ".join(problems)
        return ""

    # ------------------------------------------------------------ choices --

    def chosen_sessions(self) -> tuple[str, ...]:
        """The sessions ticked, in the project's order."""
        return tuple(
            str(self.sessions.item(i).data(Qt.ItemDataRole.UserRole))
            for i in range(self.sessions.count())
            if self.sessions.item(i).checkState() == Qt.CheckState.Checked
        )

    def chosen_authors(self) -> tuple[Author, ...]:
        """The authors written, in order, without empty rows."""
        found = []
        for row in range(self.authors.rowCount()):
            name = self.authors.item(row, 0)
            identifier = self.authors.item(row, 1)
            text = name.text().strip() if name is not None else ""
            if text:
                found.append(
                    Author(text, identifier.text().strip() if identifier else "")
                )
        return tuple(found)

    def chosen_place(self) -> Place:
        """The place as chosen (not yet rounded)."""
        checked = self.levels.checkedButton()
        level = str(checked.property("level")) if checked is not None else "none"
        return Place(
            level,
            self.place_name.text().strip(),
            _degrees(self.latitude.text()),
            _degrees(self.longitude.text()),
        )

    def chosen_texts(self) -> dict[str, str]:
        """The names and notes changed or left out, by key."""
        found = {}
        for row, text in enumerate(self.texts):
            out = self.text_table.cellWidget(row, 2)
            item = self.text_table.item(row, 1)
            if isinstance(out, QCheckBox) and out.isChecked():
                found[text.key] = ""
            elif item is not None and item.text().strip() != text.text:
                found[text.key] = item.text().strip()
        return found

    def free_name(self) -> str:
        """A name for the package's folder: the title and today, not yet taken."""
        parent = Path(self.parent_folder.text().strip()).expanduser()
        base = (
            f"{sharing.slug(self.title.text())}_{datetime.now(UTC).date().isoformat()}"
        )
        name, number = base, 2
        while (parent / name).exists():
            name, number = f"{base}_{number}", number + 1
        return name

    def target(self) -> Path:
        """The new folder the package goes into."""
        return Path(self.parent_folder.text().strip()).expanduser() / (
            self.package_name.text().strip() or "package"
        )

    def plan(self) -> SharePlan:
        """Everything chosen so far, as the engine takes it."""
        checked = self.licences.checkedButton()
        formats = self.formats.checkedButton()
        return SharePlan(
            title=self.title.text().strip(),
            authors=self.chosen_authors(),
            licence=str(checked.property("licence")) if checked else "cc-by-4.0",
            sessions=self.chosen_sessions(),
            description=self.description.toPlainText().strip(),
            keywords=tuple(
                k.strip() for k in self.keywords.text().split(",") if k.strip()
            ),
            place=self.chosen_place(),
            texts=self.chosen_texts(),
            formats=tuple(formats.property("formats")) if formats else ("csv",),
            originals=self.originals.isChecked(),
            url=self.url.text().strip(),
        )

    # ------------------------------------------------------------ filling --

    def _organisms(self) -> list[Organism]:
        chosen = set(self.chosen_sessions())
        described = self.project.organisms()
        return [
            described.get(c.name)
            for c in self.project.campaigns().campaigns
            if any(m.session in chosen for m in c.members)
        ]

    def _fill_organisms(self) -> None:
        organisms = self._organisms()
        self.organisms.setRowCount(len(organisms))
        for row, organism in enumerate(organisms):
            self.organisms.setItem(row, 0, QTableWidgetItem(organism.campaign))
            missing = organism.missing()
            state = (
                tr("Ready: {title}").format(title=organism.title())
                if not missing
                else tr("Needed: {what}").format(
                    what="; ".join(tr(MISSING_WORDS[m]) for m in missing)
                )
            )
            self.organisms.setItem(row, 1, QTableWidgetItem(state))
            self.organisms.setCellWidget(
                row,
                2,
                button(
                    tr("Describe…") if missing else tr("Change…"),
                    clicked=_bound(self.describe, organism.campaign),
                ),
            )
        self.organisms.resizeRowsToContents()

    def describe_window(self, campaign: str) -> OrganismDialog:
        """The window that describes one organism (not yet shown)."""
        return OrganismDialog(self.project.organisms().get(campaign), self)

    def describe(self, campaign: str) -> None:
        """Describe an organism from here, and save it in the project."""
        window = self.describe_window(campaign)
        if window.exec() == QDialog.DialogCode.Accepted:
            self.save_organism(window.result_organism())

    def save_organism(self, organism: Organism) -> None:
        """Save a description written from here, and show it."""
        self.project.save_organisms(self.project.organisms().put(organism))
        self.described()
        self._fill_organisms()

    def _place_problem(self) -> str:
        place = self.chosen_place()
        if place.level == "words" and not place.name:
            return tr("Write the place in words: a region or a country.")
        if place.level in ("10km", "1km", "exact"):
            if place.latitude is None or place.longitude is None:
                return tr(
                    "Write the latitude and the longitude, in degrees with a "
                    "dot: 45.0378 and 7.5512."
                )
            if not (-90 <= place.latitude <= 90 and -180 <= place.longitude <= 180):
                return tr("The latitude lies within ±90°, the longitude within ±180°.")
        return ""

    def _place_changed(self) -> None:
        place = self.chosen_place()
        coordinates = place.level in ("10km", "1km", "exact")
        self.place_name.setEnabled(place.level != "none")
        self.latitude.setEnabled(coordinates)
        self.longitude.setEnabled(coordinates)
        self.place_preview.setText(
            tr("What leaves: {what}").format(what=_place_words(place))
        )

    def _fill_texts(self) -> None:
        """Read the names and notes in the background, then list them."""
        chosen = self.chosen_sessions()
        self._texts_for = None
        self.text_table.setRowCount(0)
        self.strip.show_message(tr("Reading the names and notes…"), "info")
        plan = SharePlan(title="", authors=(), sessions=chosen)
        self.tasks.run(
            tr("Reading the names and notes"),
            lambda: sharing.shared_texts(self.project, plan),
            lambda found: self._show_texts(chosen, found),
            lambda message, _trace: self.strip.show_message(message, "problem"),
        )

    def _show_texts(self, chosen: tuple[str, ...], found: list[SharedText]) -> None:
        self.texts = found
        self._texts_for = chosen
        self.text_table.setRowCount(len(found))
        for row, text in enumerate(found):
            where = QTableWidgetItem(text.where)
            where.setFlags(where.flags() & ~Qt.ItemFlag.ItemIsEditable)
            where.setToolTip(text.key)
            self.text_table.setItem(row, 0, where)
            self.text_table.setItem(row, 1, QTableWidgetItem(text.text))
            out = QCheckBox()
            out.setToolTip(
                tr("Removed")
                if text.kind == "note"
                else tr("Replaced by a neutral name")
            )
            self.text_table.setCellWidget(row, 2, out)
        self.text_table.resizeRowsToContents()
        if STEPS[self.step] == "Names and notes":
            self.strip.show_message(
                tr("{n} names and notes would leave.").format(n=len(found)), "info"
            )

    def _fill_review(self) -> None:
        plan = self.plan()
        licence = LICENCES[plan.licence]
        changed = sum(1 for v in plan.texts.values() if v)
        removed = sum(1 for v in plan.texts.values() if not v)
        organisms = self._organisms()
        lines = [
            f"<b>{_html(plan.title)}</b>",
            tr("Sessions: {names}.").format(names=_html(", ".join(plan.sessions))),
            tr("Organisms: {names}.").format(
                names=_html("; ".join(o.title() for o in organisms))
            ),
            tr("Authors: {names}.").format(
                names=_html(
                    ", ".join(
                        a.name + (f" ({a.identifier})" if a.identifier else "")
                        for a in plan.authors
                    )
                )
            ),
            tr("Licence: {title}. {words}").format(
                title=_html(licence.title), words=_html(licence.words)
            ),
            tr("Place: {what}").format(what=_html(_place_words(plan.place))),
            tr(
                "Names and notes: {changed} changed, {removed} left out, the "
                "others as they are."
            ).format(changed=changed, removed=removed),
            tr("Signals as {formats}.").format(
                formats=" and ".join(f.upper() for f in plan.formats)
            ),
            tr("Original files: {yes}.").format(
                yes=tr("yes, as they are") if plan.originals else tr("no")
            ),
            tr("Into: {folder}{zipped}").format(
                folder=_html(str(self.target())),
                zipped=tr(", and a .zip beside it") if self.zipped.isChecked() else "",
            ),
        ]
        problems = sharing.problems(self.project, plan)
        if problems:
            lines.append(
                "<br><b>"
                + tr("Before writing:")
                + "</b><br>"
                + "<br>".join(_html(p) for p in problems)
            )
        self.summary.setText("<br>".join(lines))

    # ------------------------------------------------------------ writing --

    def _write(self) -> None:
        plan = self.plan()
        target = self.target()
        zipped = self.zipped.isChecked()
        settings.put(
            SETTINGS_KEY,
            {
                "authors": [[a.name, a.identifier] for a in plan.authors],
                "licence": plan.licence,
            },
        )
        self.outcome.setText(tr("Writing…"))
        self.close_button.setEnabled(False)
        self.strip.show_message(tr("Writing the package…"), "info")

        def work() -> tuple[PackageReport, Path | None]:
            report = sharing.write_package(
                self.project,
                plan,
                target,
                when=datetime.now(UTC),
                progress=self.progress.said.emit,
            )
            return report, sharing.zip_package(target) if zipped else None

        self.tasks.run(tr("Writing the package"), work, self._written, self._failed)

    def _said(self, text: str) -> None:
        if self.report is None:
            self.outcome.setText(_html(text) + "…")

    def _written(self, result: tuple[PackageReport, Path | None]) -> None:
        report, zipped = result
        self.report = report
        lines = [
            "<b>"
            + tr(
                "Written: {n} recording(s) of {s} session(s), {f} files, {mb:.1f} MB."
            ).format(
                n=report.recordings,
                s=len(report.sessions),
                f=len(report.files),
                mb=report.size / 1e6,
            )
            + "</b>",
            tr("Every file checks against its SHA-256."),
            tr("In: {folder}").format(folder=_html(str(report.folder))),
        ]
        if zipped is not None:
            lines.append(tr("As one file: {file}").format(file=_html(str(zipped))))
        lines += [_html(w) for w in report.warnings]
        lines.append(
            tr(
                "README.md, inside, says what everything is; send the folder or "
                "the .zip as it is."
            )
        )
        self.outcome.setText("<br>".join(lines))
        self.show_button.show()
        self.close_button.setEnabled(True)
        self.close_button.setText(tr("Close"))
        self.strip.show_message(tr("The package is written and checked."), "good")

    def _failed(self, message: str, _trace: str) -> None:
        self.outcome.setText(
            tr("The package could not be written: {why}").format(why=_html(message))
        )
        self.close_button.setEnabled(True)
        self.back_button.setEnabled(True)
        self.strip.show_message(tr("Nothing usable was written."), "problem")

    def _show_package(self) -> None:
        if self.report is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.report.folder)))


def _bound(function: Callable[[str], None], value: str) -> Callable[[], None]:
    """``function`` with its argument fixed now, for a button."""
    return lambda: function(value)


def _degrees(text: str) -> float | None:
    try:
        return float(text.strip().replace(",", "."))
    except ValueError:
        return None


def _place_words(place: Place) -> str:
    shared = place.shared()
    if shared is None:
        return tr("nothing about the place.")
    parts = []
    if "name" in shared:
        parts.append(shared["name"])
    if "geo" in shared:
        parts.append(
            tr("latitude {lat}, longitude {lon}").format(
                lat=shared["geo"]["latitude"], lon=shared["geo"]["longitude"]
            )
        )
    if not parts:
        return tr("nothing yet: write what to share.")
    return "; ".join(parts) + f" ({tr(PLACE_WORDS[place.level])})."


def _html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
