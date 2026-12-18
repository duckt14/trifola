# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The windows of discovery packages: making one, and doing one again.

**Make a discovery package** (from a report in the Results section) asks,
one step at a time: what the discovery is about; which claims it makes (each
drafted from a verdict or a catalogued entry, its kind and words open to
change, and descriptions of one's own); who made it and under which
licence; where the data go and with which notes; whether it is a new
discovery or a new version of one already written; the folder; then a last
look before it is written and checked. It does what ``mycelia discovery
create`` does.

**Open a discovery package** shows what a discovery claims and whether its
files and data are as they were written, then does it again in a new
project (``mycelia discovery rerun``) and shows how close it came, claim by
claim, with the receipt to send back or to record in the catalogue of
motifs.

``docs/DISCOVERY.md`` describes both.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QRadioButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mycelia.core import settings
from mycelia.core.project import Project
from mycelia.engine import discovery, reproduction, sharing
from mycelia.engine.discovery import (
    EMBED_LIMIT,
    KIND_WORDS,
    KINDS,
    Claim,
    DiscoveryPlan,
    DiscoveryReport,
)
from mycelia.engine.reproduction import LEVEL_WORDS, Reproduced
from mycelia.engine.runner import RunResult
from mycelia.engine.sharing import LICENCES, Author
from mycelia.gui import rich
from mycelia.gui.rich import RichView
from mycelia.gui.share import SETTINGS_KEY, _html, _page, _Progress
from mycelia.gui.tasks import Tasks
from mycelia.gui.theme import Theme
from mycelia.gui.widgets import StatusStrip, button, guarded, label

STEPS = (
    "What it is",
    "Claims",
    "Authors and licence",
    "The data",
    "Version",
    "Folder",
    "Review",
    "Writing",
)
EMBED_ABOUT = {
    "auto": "Inside when they are small enough (up to the limit below), "
    "beside it otherwise: the usual choice.",
    "always": "Always inside: the most robust, as one folder, however large.",
    "never": "Always beside it, in a folder of their own: for data you will "
    "publish apart (on Zenodo, say) and refer to.",
}
NOTES_KEPT, NOTES_LEFT = "kept", "left"
LEVEL_KIND = {
    "identical": "good",
    "equivalent": "good",
    "confirmed": "caution",
    "different": "problem",
}


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("DiscoveryWindow", text)


def kind_words(kind: str) -> str:
    """A claim's kind for people."""
    return {
        "positive": tr("found"),
        "negative": tr("not found"),
        "descriptive": tr("described"),
    }[kind]


def support_words(claim: Claim) -> str:
    """What supports a claim, in a few words."""
    parts = []
    if claim.entry:
        parts.append(tr("a catalogued entry"))
    elif claim.node_name:
        parts.append(claim.node_name)
    if claim.p is not None:
        parts.append(f"p = {claim.p:.3g}")
    if claim.power_checked:
        parts.append(tr("power checked"))
    return " · ".join(parts) or tr("your own words")


# ------------------------------------------------------------------- make --


class DiscoveryWindow(QDialog):
    """Make a discovery package from a run, step by step."""

    def __init__(
        self,
        project: Project,
        result: RunResult,
        tasks: Tasks,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.project = project
        self.run_result = result
        self.tasks = tasks
        self.report: DiscoveryReport | None = None
        self.drafted = discovery.drafted_claims(result, project.folder)
        self.setWindowTitle(tr("Make a discovery package"))
        self.resize(960, 700)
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
        self._claims_page()
        self._authors_page(remembered)
        self._data_page()
        self._version_page()
        self._folder_page()
        self._review_page()
        self._writing_page()
        self.progress = _Progress(self)
        self.progress.said.connect(self._said)
        self.go(0)

    # ------------------------------------------------------------- pages --

    def _what_page(self) -> None:
        page, column = _page(
            tr("What it is"),
            tr(
                "A discovery is a run with its claims, and everything another "
                "person needs to check them: the data, the patch as it ran, the "
                "nodes' code, the environment and the results expected. Give it a "
                "title that says what it is about."
            ),
        )
        column.addWidget(
            label(
                tr("Made from the run of '{patch}' of {when}.").format(
                    patch=self.run_result.plan.patch.name,
                    when=self.run_result.started.astimezone().strftime(
                        "%d %b %Y, %H:%M"
                    ),
                ),
                "muted",
                wrap=True,
            )
        )
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.title = QLineEdit()
        self.title.setPlaceholderText(tr("A daily rhythm in Schizophyllum commune"))
        form.addRow(tr("Title"), self.title)
        self.description = QPlainTextEdit()
        self.description.setPlaceholderText(
            tr("Optional: what was recorded, why, and what the claims mean.")
        )
        self.description.setFixedHeight(90)
        form.addRow(tr("Description (optional)"), self.description)
        self.keywords = QLineEdit()
        self.keywords.setPlaceholderText(tr("Separated by commas: rhythm, mycelium"))
        form.addRow(tr("Keywords (optional)"), self.keywords)
        column.addLayout(form)
        column.addStretch(1)
        self.pages.addWidget(page)

    def _claims_page(self) -> None:
        page, column = _page(
            tr("Claims"),
            tr(
                "What the run found, or did not find. Each verdict of the run is "
                "drafted as a claim; keep those you make, choose their kind, say "
                "them in your own words if you like, and add descriptions of your "
                "own. A negative result counts as much as a positive one, when "
                "the test could have found what it did not find."
            ),
        )
        self.claims = QTableWidget(0, 4)
        self.claims.setHorizontalHeaderLabels(
            [tr("Keep"), tr("Kind"), tr("The claim, in words"), tr("Rests on")]
        )
        self.claims.verticalHeader().hide()
        header = self.claims.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.claims.setColumnWidth(1, 150)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.claims.setColumnWidth(3, 230)
        self.claims.setWordWrap(True)
        for claim in self.drafted:
            self._add_claim(claim, keep=True)
        column.addWidget(self.claims, 1)
        if not self.drafted:
            column.addWidget(
                label(
                    tr(
                        "This run gave no verdict: add descriptions of your own, "
                        "or make the discovery from a run with tests."
                    ),
                    "caution",
                    wrap=True,
                )
            )
        row = QHBoxLayout()
        row.addWidget(
            button(tr("Add a description of your own"), clicked=self.add_description)
        )
        row.addStretch(1)
        column.addLayout(row)
        self.pages.addWidget(page)

    def _add_claim(self, claim: Claim, keep: bool) -> None:
        row = self.claims.rowCount()
        self.claims.insertRow(row)
        kept = QTableWidgetItem()
        kept.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
        kept.setCheckState(Qt.CheckState.Checked if keep else Qt.CheckState.Unchecked)
        kept.setData(Qt.ItemDataRole.UserRole, claim.id)
        self.claims.setItem(row, 0, kept)
        kind = QComboBox()
        for name in KINDS:
            kind.addItem(kind_words(name), name)
        kind.setCurrentIndex(KINDS.index(claim.kind))
        kind.setMinimumWidth(136)
        guarded(kind)
        holder = QWidget()
        holder_layout = QVBoxLayout(holder)
        holder_layout.setContentsMargins(4, 0, 4, 0)
        holder_layout.addStretch(1)
        holder_layout.addWidget(kind)
        holder_layout.addStretch(1)
        self.claims.setCellWidget(row, 1, holder)
        words = QTableWidgetItem(claim.words)
        words.setToolTip(claim.words)
        self.claims.setItem(row, 2, words)
        support = QTableWidgetItem(support_words(claim))
        support.setFlags(Qt.ItemFlag.ItemIsEnabled)
        support.setToolTip(claim.test)
        self.claims.setItem(row, 3, support)
        self.claims.resizeRowToContents(row)

    def add_description(self, words: str = "") -> None:
        """A claim of one's own, describing what was seen."""
        number = 1 + sum(
            1
            for row in range(self.claims.rowCount())
            if str(self._cell_id(row)).startswith("statement-")
        )
        self._add_claim(
            Claim(
                f"statement-{number}", "descriptive", words or tr("Describe it here.")
            ),
            keep=True,
        )
        written = self.claims.item(self.claims.rowCount() - 1, 2)
        if written is not None and self.isVisible():
            self.claims.editItem(written)

    def _cell_id(self, row: int) -> str:
        item = self.claims.item(row, 0)
        return str(item.data(Qt.ItemDataRole.UserRole)) if item is not None else ""

    def _authors_page(self, remembered: dict[str, Any]) -> None:
        page, column = _page(
            tr("Authors and licence"),
            tr(
                "Who made the discovery, as they want to be credited, and what "
                "others may do with it. An ORCID (https://orcid.org/…) lets others "
                "find an author without doubt; it is optional."
            ),
        )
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
        column.addStretch(1)
        self.pages.addWidget(page)

    def _add_author(self, name: str, identifier: str) -> None:
        row = self.authors.rowCount()
        self.authors.insertRow(row)
        self.authors.setItem(row, 0, QTableWidgetItem(name))
        self.authors.setItem(row, 1, QTableWidgetItem(identifier))

    def _data_page(self) -> None:
        sessions = discovery.sessions_of(self.run_result)
        page, column = _page(
            tr("The data"),
            tr(
                "The sessions the run read ({names}), with their review, leave as "
                "an open package anyone can read. Small, they travel inside the "
                "discovery; large, beside it, and the discovery refers to them by "
                "their fingerprint and, once published, their address."
            ).format(names=", ".join(sessions)),
        )
        self.embeds = QButtonGroup(self)
        for key in ("auto", "always", "never"):
            words = {
                "auto": tr("Inside if small enough"),
                "always": tr("Always inside"),
                "never": tr("Always beside it"),
            }[key]
            choice = QRadioButton(words)
            choice.setProperty("embed", key)
            choice.setChecked(key == "auto")
            self.embeds.addButton(choice)
            column.addWidget(choice)
            about = label(tr(EMBED_ABOUT[key]), "caption", wrap=True)
            about.setContentsMargins(24, 0, 0, 6)
            column.addWidget(about)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.limit = QDoubleSpinBox()
        self.limit.setRange(1, 50_000)
        self.limit.setDecimals(0)
        self.limit.setSuffix(" MB")
        self.limit.setValue(EMBED_LIMIT / 1e6)
        guarded(self.limit)
        form.addRow(tr("Inside up to"), self.limit)
        self.data_url = QLineEdit()
        self.data_url.setPlaceholderText("https://doi.org/10.5281/zenodo.…")
        form.addRow(
            tr("Where the data are, or will be, published (optional)"), self.data_url
        )
        column.addLayout(form)
        column.addWidget(label(tr("Notes"), "heading"))
        self.notes = QButtonGroup(self)
        for key, words in (
            (NOTES_KEPT, tr("Notes leave as written (the review's, the organisms')")),
            (NOTES_LEFT, tr("Notes are left out")),
        ):
            choice = QRadioButton(words)
            choice.setProperty("notes", key)
            choice.setChecked(key == NOTES_KEPT)
            self.notes.addButton(choice)
            column.addWidget(choice)
        column.addWidget(
            label(
                tr(
                    "Names stay as they are: they are in the results. To change "
                    "one, rename it in the project and run again."
                ),
                "caption",
                wrap=True,
            )
        )
        column.addStretch(1)
        self.pages.addWidget(page)

    def _version_page(self) -> None:
        page, column = _page(
            tr("Version"),
            tr(
                "A new discovery, or a new version of one already written from "
                "this project (after a correction, say). A version keeps the "
                "discovery's identity and lists the versions before it; data "
                "that did not change and travelled beside it are not written "
                "again."
            ),
        )
        self.versions = QButtonGroup(self)
        self.new_one = QRadioButton(tr("A new discovery"))
        self.new_one.setChecked(True)
        self.another = QRadioButton(tr("A new version of:"))
        for choice in (self.new_one, self.another):
            self.versions.addButton(choice)
            column.addWidget(choice)
        self.earlier = QComboBox()
        for ledger in discovery.ledgers(self.project.folder):
            last = ledger["versions"][-1]["version"] if ledger.get("versions") else 0
            self.earlier.addItem(
                tr("{title} (version {n})").format(title=ledger["title"], n=last),
                ledger["id"],
            )
        guarded(self.earlier)
        column.addWidget(self.earlier)
        self.another.setEnabled(self.earlier.count() > 0)
        self.earlier.setEnabled(self.earlier.count() > 0)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.changes = QLineEdit()
        self.changes.setPlaceholderText(tr("What changed since the version before"))
        form.addRow(tr("Changes"), self.changes)
        column.addLayout(form)
        column.addStretch(1)
        self.pages.addWidget(page)

    def _folder_page(self) -> None:
        page, column = _page(
            tr("Folder"),
            tr(
                "Where to write the discovery: a folder of its own is made in the "
                "folder you choose (data written beside it go in a folder of "
                "their own next to it)."
            ),
        )
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        row = QHBoxLayout()
        self.parent_folder = QLineEdit(str(Path.home()))
        row.addWidget(self.parent_folder, 1)
        row.addWidget(button(tr("Choose…"), clicked=self._choose_folder))
        holder = QWidget()
        holder.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        form.addRow(tr("In"), holder)
        self.folder_name = QLineEdit()
        form.addRow(tr("The discovery's folder"), self.folder_name)
        column.addLayout(form)
        self.zipped = QCheckBox(
            tr("Also write it as one .zip file, to send or deposit")
        )
        self.zipped.setChecked(True)
        column.addWidget(self.zipped)
        column.addStretch(1)
        self.pages.addWidget(page)

    def _choose_folder(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, tr("Where to write the discovery"), self.parent_folder.text()
        )
        if chosen:
            self.parent_folder.setText(chosen)

    def _review_page(self) -> None:
        page, column = _page(
            tr("Review"),
            tr("A last look at what the discovery will say and hold."),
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
                "The discovery is written, then every file is checked against "
                "its SHA-256."
            ),
        )
        self.outcome = label("", wrap=True, selectable=True)
        self.outcome.setTextFormat(Qt.TextFormat.RichText)
        column.addWidget(self.outcome)
        row = QHBoxLayout()
        self.show_button = button(tr("Show the discovery"), clicked=self._show)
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
        name = STEPS[step]
        if name == "Folder" and not self.folder_name.text().strip():
            self.folder_name.setText(self.free_name())
        elif name == "Review":
            self._fill_review()
        writing = name == "Writing"
        self.back_button.setEnabled(step > 0 and not writing)
        self.next_button.setVisible(not writing)
        self.next_button.setText(
            tr("Write the discovery") if name == "Review" else tr("Next")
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
        if name == "What it is" and not self.title.text().strip():
            return tr("Give the discovery a title.")
        if name == "Claims":
            if not self.chosen_claims():
                return tr("Keep at least one claim, or add a description.")
            empty = [c for c in self.chosen_claims() if not c.words.strip()]
            if empty:
                return tr("Every claim kept needs its words.")
        if name == "Authors and licence" and not self.chosen_authors():
            return tr("Name at least one author.")
        if (
            name == "Version"
            and self.another.isChecked()
            and not self.changes.text().strip()
        ):
            return tr("Say what changed since the version before.")
        if name == "Folder":
            parent = Path(self.parent_folder.text().strip()).expanduser()
            if not parent.is_dir():
                return tr("Choose a folder that exists.")
            if not self.folder_name.text().strip():
                return tr("Name the discovery's folder.")
            target = self.target()
            if target.exists() and any(target.iterdir()):
                return tr("That folder is not empty: choose another name.")
        if name == "Review":
            problems = discovery.problems(self.project, self.run_result, self.plan())
            if problems:
                return problems[0]
        return ""

    # ----------------------------------------------------------- choices --

    def chosen_claims(self) -> tuple[Claim, ...]:
        """The claims kept, with their kinds and words."""
        by_id = {c.id: c for c in self.drafted}
        kept = []
        for row in range(self.claims.rowCount()):
            item = self.claims.item(row, 0)
            if item is None or item.checkState() != Qt.CheckState.Checked:
                continue
            claim_id = self._cell_id(row)
            holder = self.claims.cellWidget(row, 1)
            kind_box = holder.findChild(QComboBox) if holder is not None else None
            kind = (
                str(kind_box.currentData())
                if isinstance(kind_box, QComboBox)
                else "descriptive"
            )
            words_item = self.claims.item(row, 2)
            words = words_item.text().strip() if words_item is not None else ""
            base = by_id.get(claim_id) or Claim(claim_id, "descriptive", words)
            kept.append(Claim(**{**base.to_json(), "kind": kind, "words": words}))
        return tuple(kept)

    def chosen_authors(self) -> tuple[Author, ...]:
        """The authors written."""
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

    def chosen_licence(self) -> str:
        """The licence chosen."""
        checked = self.licences.checkedButton()
        return str(checked.property("licence")) if checked else "cc-by-4.0"

    def chosen_embed(self) -> str:
        """Where the data go."""
        checked = self.embeds.checkedButton()
        return str(checked.property("embed")) if checked else "auto"

    def chosen_texts(self) -> dict[str, str]:
        """The notes to leave out, if they are left out."""
        checked = self.notes.checkedButton()
        if checked is None or checked.property("notes") != NOTES_LEFT:
            return {}
        share = sharing.SharePlan(
            title=self.title.text() or "x",
            authors=self.chosen_authors() or (Author("x"),),
            sessions=tuple(discovery.sessions_of(self.run_result)),
        )
        return {
            t.key: ""
            for t in sharing.shared_texts(self.project, share)
            if t.kind != "name"
        }

    def free_name(self) -> str:
        """A folder name not used yet, from the title."""
        base = sharing.slug(self.title.text().strip() or "discovery")
        parent = Path(self.parent_folder.text().strip()).expanduser()
        name, number = base, 2
        while (parent / name).exists():
            name, number = f"{base}_{number}", number + 1
        return name

    def target(self) -> Path:
        """Where the discovery will be written."""
        parent = Path(self.parent_folder.text().strip()).expanduser()
        return parent / self.folder_name.text().strip()

    def plan(self) -> DiscoveryPlan:
        """Everything chosen, as the engine takes it."""
        keywords = tuple(
            k.strip() for k in self.keywords.text().split(",") if k.strip()
        )
        version_of = (
            str(self.earlier.currentData() or "") if self.another.isChecked() else ""
        )
        return DiscoveryPlan(
            title=self.title.text().strip(),
            authors=self.chosen_authors(),
            claims=self.chosen_claims(),
            licence=self.chosen_licence(),
            description=self.description.toPlainText().strip(),
            keywords=keywords,
            texts=self.chosen_texts(),
            embed=self.chosen_embed(),
            limit=int(self.limit.value() * 1e6),
            data_url=self.data_url.text().strip(),
            version_of=version_of,
            changes=self.changes.text().strip() if version_of else "",
        )

    def _fill_review(self) -> None:
        plan = self.plan()
        lines = [
            f"<b>{_html(plan.title)}</b>",
            _html(
                tr("By {authors}, under {licence}.").format(
                    authors=", ".join(a.name for a in plan.authors),
                    licence=LICENCES[plan.licence].title,
                )
            ),
            "",
            "<b>" + _html(tr("Claims")) + "</b>",
        ]
        for claim in plan.claims:
            lines.append(f"[{_html(kind_words(claim.kind))}] {_html(claim.words)}")
        lines += [
            "",
            _html(
                tr("The data: {where}; notes {notes}.").format(
                    where={
                        "auto": tr("inside if small enough"),
                        "always": tr("inside"),
                        "never": tr("beside it"),
                    }[plan.embed],
                    notes=tr("left out") if plan.texts else tr("as written"),
                )
            ),
            _html(tr("Written in: {folder}").format(folder=self.target())),
        ]
        if plan.version_of:
            lines.append(
                _html(tr("A new version: {changes}").format(changes=plan.changes))
            )
        problems = discovery.problems(self.project, self.run_result, plan)
        if problems:
            lines += [
                "",
                "<b>" + _html(tr("Before it can be written:")) + "</b>",
                *(_html(p) for p in problems),
            ]
        self.summary.setText("<br>".join(lines))

    # ------------------------------------------------------------ writing --

    def _write(self) -> None:
        plan = self.plan()
        target = self.target()
        zipped = self.zipped.isChecked()
        remembered = settings.get(SETTINGS_KEY) or {}
        settings.put(
            SETTINGS_KEY,
            {
                **remembered,
                "authors": [[a.name, a.identifier] for a in plan.authors],
                "licence": plan.licence,
            },
        )
        self.outcome.setText(tr("Writing…"))
        self.close_button.setEnabled(False)
        self.strip.show_message(tr("Writing the discovery…"), "info")

        def work() -> tuple[DiscoveryReport, Path | None]:
            return self.write(plan, target, zipped)

        self.tasks.run(tr("Writing the discovery"), work, self._written, self._failed)

    def write(
        self, plan: DiscoveryPlan, target: Path, zipped: bool
    ) -> tuple[DiscoveryReport, Path | None]:
        """Write the discovery (and its .zip): what the window's task does."""
        report = discovery.write_discovery(
            self.project,
            self.run_result,
            plan,
            target,
            progress=self.progress.said.emit,
        )
        return report, sharing.zip_package(report.folder) if zipped else None

    def _said(self, text: str) -> None:
        if self.report is None:
            self.outcome.setText(_html(text) + "…")

    def _written(self, result: tuple[DiscoveryReport, Path | None]) -> None:
        report, zipped = result
        self.report = report
        where = (
            tr("inside")
            if report.data_embedded
            else tr("beside it, in {folder}").format(folder=report.data_folder)
            if not report.data_reused
            else tr("referred to, as for the version before")
        )
        lines = [
            "<b>"
            + _html(
                tr("Written: version {v}, {c} claim(s), {f} files.").format(
                    v=report.version, c=report.claims, f=len(report.files)
                )
            )
            + "</b>",
            _html(
                tr("The data ({mb:.1f} MB) are {where}.").format(
                    mb=report.data_size / 1e6, where=where
                )
            ),
            _html(tr("Every file checks against its SHA-256.")),
            _html(tr("In: {folder}").format(folder=report.folder)),
        ]
        if zipped is not None:
            lines.append(_html(tr("As one file: {file}").format(file=zipped)))
        lines += [_html(w) for w in report.warnings]
        lines.append(
            _html(
                tr(
                    "README.md, inside, says what it claims and how to check it. "
                    "Whoever receives it can do it again: Results, Open a "
                    "discovery package."
                )
            )
        )
        self.outcome.setText("<br>".join(lines))
        self.show_button.show()
        self.close_button.setEnabled(True)
        self.close_button.setText(tr("Close"))
        self.strip.show_message(tr("The discovery is written and checked."), "good")

    def _failed(self, message: str, _trace: str) -> None:
        self.outcome.setText(
            _html(tr("The discovery could not be written: {why}").format(why=message))
        )
        self.close_button.setEnabled(True)
        self.back_button.setEnabled(True)
        self.strip.show_message(tr("Nothing usable was written."), "problem")

    def _show(self) -> None:
        if self.report is not None:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.report.folder)))


# ------------------------------------------------------------------- open --


def discovery_page(theme: Theme, document: dict[str, Any], words: str, ok: bool) -> str:
    """A discovery as it came: what it claims, and whether it is intact."""
    page = rich.Html(theme)
    authors = ", ".join(a["name"] for a in document["authors"])
    page.heading(
        document["title"],
        2,
        rich.esc(
            tr("version {v}, {when}, by {authors}").format(
                v=document["version"], when=document["written_at"][:10], authors=authors
            )
        ),
    )
    page.callout(
        "good" if ok else "caution",
        tr("As it was written") if ok else tr("Not ready to be done again"),
        words[:1].upper() + words[1:] + ".",
    )
    if document.get("description"):
        page.para(document["description"])
    page.heading(tr("Claims"), 3)
    page.table(
        [tr("Kind"), tr("Claim"), "p"],
        [
            [
                kind_words(c["kind"]),
                c["words"],
                "—" if c.get("p") is None else f"{float(c['p']):.3g}",
            ]
            for c in document["claims"]
        ],
    )
    data = document["data"]
    page.facts(
        [
            (tr("Patch"), document["run"]["patch"]),
            (tr("Run on"), document["run"]["started"][:16].replace("T", " ") + " UTC"),
            (tr("Sessions"), ", ".join(data["sessions"])),
            (
                tr("Data"),
                tr("inside ({mb:.1f} MB)").format(mb=data["size"] / 1e6)
                if data["embedded"]
                else tr("apart ({mb:.1f} MB): {where}").format(
                    mb=data["size"] / 1e6,
                    where=data.get("url") or data.get("folder") or "—",
                ),
            ),
            (tr("Licence"), LICENCES[document["licence"]].title),
            (tr("Identity"), document["id"]),
        ]
    )
    return page.text()


def comparison_page(theme: Theme, receipt: dict[str, Any]) -> str:
    """How close doing it again came, claim by claim."""
    page = rich.Html(theme)
    level = receipt["level"]
    page.heading(tr("Done again"), 2, rich.esc(receipt["discovery"]["title"]))
    page.callout(
        LEVEL_KIND[level],
        {
            "identical": tr("Identical"),
            "equivalent": tr("Equivalent"),
            "confirmed": tr("Conclusions confirmed"),
            "different": tr("Different"),
        }[level],
        LEVEL_WORDS[level].split(": ", 1)[-1][:1].upper()
        + LEVEL_WORDS[level].split(": ", 1)[-1][1:]
        + ".",
    )
    page.heading(tr("Claims"), 3)
    page.table(
        [tr("Claim"), tr("Held"), tr("Expected"), tr("Came")],
        [
            [
                c["words"],
                {True: tr("yes"), False: tr("NO"), None: tr("not tested")}[c["held"]],
                c["expected"] or "—",
                c["obtained"] or "—",
            ]
            for c in receipt["claims"]
        ],
    )
    if receipt["differences"]:
        page.heading(tr("Differences"), 3)
        for difference in receipt["differences"]:
            page.para(difference)
    if receipt["notes"]:
        page.heading(tr("Notes"), 3)
        for note in receipt["notes"]:
            page.para(note, "muted")
    environment = receipt["environment"]
    page.para(
        tr("Python {python} on {system} ({machine}){rebuilt}.").format(
            python=environment.get("python"),
            system=environment.get("system"),
            machine=environment.get("machine"),
            rebuilt=tr(", in the environment rebuilt from the discovery's list")
            if environment.get("rebuilt")
            else "",
        ),
        "muted",
    )
    return page.text()


class OpenDiscoveryWindow(QDialog):
    """Read a discovery, check it, and do it again in a new project."""

    def __init__(
        self,
        folder: Path,
        tasks: Tasks,
        theme: Theme,
        open_project: Callable[[Path], None],
        installed: Callable[[Path], Any] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.folder = Path(folder)
        self.tasks = tasks
        self.theme = theme
        self.open_project = open_project
        self.installed = installed
        self.reproduced: Reproduced | None = None
        self.document = discovery.read(self.folder)
        self.setWindowTitle(tr("A discovery package"))
        self.resize(900, 720)
        layout = QVBoxLayout(self)
        self.page = RichView(theme)
        layout.addWidget(self.page, 1)
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        self.data_row = QWidget()
        data_layout = QHBoxLayout(self.data_row)
        data_layout.setContentsMargins(0, 0, 0, 0)
        self.data = QLineEdit()
        self.data.setPlaceholderText(tr("The folder of its data package"))
        self.data.editingFinished.connect(self.check)
        data_layout.addWidget(self.data, 1)
        data_layout.addWidget(button(tr("Choose…"), clicked=self._choose_data))
        form.addRow(tr("Its data (they travel apart)"), self.data_row)
        self.form = form
        into_row = QWidget()
        into_layout = QHBoxLayout(into_row)
        into_layout.setContentsMargins(0, 0, 0, 0)
        self.into = QLineEdit(str(self.free_into()))
        into_layout.addWidget(self.into, 1)
        into_layout.addWidget(button(tr("Choose…"), clicked=self._choose_into))
        form.addRow(tr("Do it again in a new project, in"), into_row)
        self.author = QLineEdit(self._remembered_author())
        self.author.setPlaceholderText("Name <https://orcid.org/…>")
        form.addRow(tr("Done again by"), self.author)
        self.rebuild = QCheckBox(
            tr(
                "Rebuild its environment (its libraries at their versions; needs "
                "the network and some room)"
            )
        )
        form.addRow("", self.rebuild)
        layout.addLayout(form)
        self.strip = StatusStrip()
        layout.addWidget(self.strip)
        row = QHBoxLayout()
        self.again_button = button(tr("Do it again"), primary=True, clicked=self.again)
        self.project_button = button(
            tr("Open the new project"), clicked=self._open_project
        )
        self.receipt_button = button(tr("Show the receipt"), clicked=self._show_receipt)
        self.record_button = button(tr("Record in my catalogue"), clicked=self.record)
        self.record_button.setToolTip(
            tr("Keep the reproduction beside the sightings of the entries it rests on")
        )
        for widget in (self.project_button, self.receipt_button, self.record_button):
            widget.hide()
        row.addWidget(self.again_button)
        row.addWidget(self.project_button)
        row.addWidget(self.receipt_button)
        row.addWidget(self.record_button)
        row.addStretch(1)
        row.addWidget(button(tr("Close"), clicked=self.accept))
        layout.addLayout(row)
        form.setRowVisible(self.data_row, not self.document["data"]["embedded"])
        if not self.document["data"]["embedded"]:
            beside = self.folder.parent / str(self.document["data"].get("folder") or "")
            if beside.is_dir() and beside != self.folder.parent:
                self.data.setText(str(beside))
        self.check()

    def _remembered_author(self) -> str:
        remembered = (settings.get(SETTINGS_KEY) or {}).get("authors") or []
        if remembered and remembered[0] and remembered[0][0]:
            name, identifier = (
                remembered[0][0],
                remembered[0][1] if len(remembered[0]) > 1 else "",
            )
            return f"{name} <{identifier}>" if identifier else str(name)
        return ""

    def free_into(self) -> Path:
        """A new folder beside the discovery for the project."""
        base = self.folder.parent / f"{self.folder.name}_again"
        found, number = base, 2
        while found.exists():
            found, number = base.with_name(f"{base.name}_{number}"), number + 1
        return found

    def data_folder(self) -> Path | None:
        """The data package written, when it travels apart."""
        text = self.data.text().strip()
        return Path(text).expanduser() if text else None

    def check(self) -> bool:
        """Check the files and the data, and show the discovery."""
        result = discovery.verify_discovery(self.folder, self.data_folder())
        ready = result.files.ok and result.data is not None and result.ok
        self.page.show_html(
            discovery_page(self.theme, self.document, result.words, ready)
        )
        self.again_button.setEnabled(ready and self.reproduced is None)
        if not ready:
            self.strip.show_message(
                tr("Give the folder of its data package to do it again.")
                if result.files.ok and result.data is None
                else tr("It cannot be done again as it is."),
                "caution",
            )
        else:
            self.strip.idle()
        return ready

    def _choose_data(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, tr("The data package's folder"))
        if chosen:
            self.data.setText(chosen)
            self.check()

    def _choose_into(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, tr("Where to make the new project")
        )
        if chosen:
            self.into.setText(str(Path(chosen) / self.free_into().name))

    def again(self) -> None:
        """Do the discovery again, in the background."""
        into = Path(self.into.text().strip()).expanduser()
        if into.exists() and any(into.iterdir()):
            self.strip.show_message(tr("Choose a new or empty folder."), "caution")
            return
        author = (
            Author.parse(self.author.text()) if self.author.text().strip() else None
        )
        rebuild = self.rebuild.isChecked()
        data = self.data_folder()
        self.again_button.setEnabled(False)
        self.strip.show_message(tr("Doing it again…"), "info")
        progress = _Progress(self)
        progress.said.connect(lambda text: self.strip.show_message(text + "…", "info"))

        def work() -> Reproduced:
            return reproduction.rerun(
                self.folder,
                into,
                data,
                author,
                rebuild,
                progress=progress.said.emit,
                installed=self.installed,
            )

        self.tasks.run(
            tr("Doing a discovery again"), work, self.show_done, self._failed
        )

    def show_done(self, done: Reproduced) -> None:
        """Show how close it came."""
        self.reproduced = done
        self.again_button.setEnabled(False)
        self.again_button.hide()
        for field in (self.data, self.into, self.author, self.rebuild):
            field.setEnabled(False)
        receipt = reproduction.read_receipt(done.receipt)
        self.page.show_html(comparison_page(self.theme, receipt))
        for widget in (self.project_button, self.receipt_button):
            widget.show()
        self.record_button.setVisible(any(c.get("entry") for c in receipt["claims"]))
        self.strip.show_message(
            tr("Done again: the receipt is in the new project, reproduction.json."),
            LEVEL_KIND[done.comparison.level],
        )

    def _failed(self, message: str, _trace: str) -> None:
        self.again_button.setEnabled(True)
        self.strip.show_message(
            tr("It could not be done again: {why}").format(why=message), "problem"
        )

    def _open_project(self) -> None:
        if self.reproduced is not None:
            self.open_project(self.reproduced.project.folder)
            self.accept()

    def _show_receipt(self) -> None:
        if self.reproduced is not None:
            QDesktopServices.openUrl(
                QUrl.fromLocalFile(str(self.reproduced.receipt.parent))
            )

    def record(self) -> int:
        """Record the receipt in the user's catalogue; how many were recorded."""
        if self.reproduced is None:
            return 0
        try:
            recorded = reproduction.record_receipt(self.reproduced.receipt)
        except reproduction.ReproductionError as problem:
            self.strip.show_message(str(problem), "problem")
            return 0
        self.strip.show_message(
            tr("Recorded in your catalogue: {n} reproduction(s).").format(
                n=len(recorded)
            ),
            "good",
        )
        self.record_button.setEnabled(False)
        return len(recorded)


__all__ = ["KIND_WORDS", "DiscoveryWindow", "OpenDiscoveryWindow"]
