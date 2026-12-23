# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Motif catalogue: deciding what runs propose, and keeping the catalogues.

Families of motifs found beyond chance are kept in catalogues outside
projects (``docs/CATALOGUE.md``): the user's own, and those received from
other people, read-only. This section has two tabs.

**To decide** lists what the runs of the open project propose (*Catalogue
propose* and *Catalogue match*): a new entry is accepted into the user's
catalogue with a name of their own, a sighting is recorded, and either can
be declined with the reason. Nothing reaches a catalogue otherwise.

**Catalogues** lists every catalogue and its entries; an entry shows its
prototype drawn, how far it holds, every version and its sightings. Entries
of the user's catalogue can be edited (a new version, with the reason) or
retired; a catalogue can be shared as an open package, and one received
from someone else kept.

This is not the Library section, which lists the nodes.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from trifola.core import catalogue as catalogues
from trifola.core import settings
from trifola.core.catalogue import Catalogue, CatalogueError, Entry
from trifola.engine import catalogue_package, catalogue_proposals, sharing
from trifola.engine.catalogue_proposals import Proposal
from trifola.engine.sharing import SharingError
from trifola.gui import motif_catalogue as shown
from trifola.gui.charts import ChartView
from trifola.gui.motif_catalogue import (
    AcceptDialog,
    EditDialog,
    ReasonDialog,
    RecordDialog,
    ShareCatalogueDialog,
    author_text,
)
from trifola.gui.rich import RichView
from trifola.gui.share import SETTINGS_KEY
from trifola.gui.state import AppState
from trifola.gui.theme import Theme, ThemeManager
from trifola.gui.widgets import EmptyState, StatusStrip, button, label
from trifola_sdk.catalogue import taxon_name
from trifola_sdk.charts import Chart

ROLE = Qt.ItemDataRole.UserRole


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("MotifCatalogueSection", text)


class Detail(QWidget):
    """A prototype drawn above a page of words."""

    def __init__(self, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Vertical)
        self.chart = ChartView(theme)
        self.page = RichView(theme)
        split.addWidget(self.chart)
        split.addWidget(self.page)
        split.setSizes([280, 420])
        layout.addWidget(split, 1)

    def show(self, page: str, chart: Chart | None) -> None:  # type: ignore[override]
        """Show a page, and the chart above it if there is one."""
        self.page.show_html(page)
        if chart is None:
            self.chart.clear()
            self.chart.hide()
        else:
            self.chart.show_chart(chart)
            self.chart.setVisible(True)

    def clear(self) -> None:
        """Show nothing."""
        self.page.clear()
        self.chart.clear()
        self.chart.hide()

    def set_theme(self, theme: Theme) -> None:
        """Draw in other colours."""
        self.page.set_theme(theme)
        self.chart.set_theme(theme)


class MotifCatalogueSection(QWidget):
    """The proposals of the open project, and the catalogues of motifs."""

    def __init__(
        self,
        state: AppState,
        themes: ThemeManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.state = state
        self.themes = themes
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.strip = StatusStrip(
            tr(
                "Families of motifs found beyond chance, kept to be compared: "
                "nothing enters a catalogue without your decision."
            )
        )
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(self.strip)
        self.tabs.addTab(self._decide_tab(), tr("To decide"))
        self.tabs.addTab(self._catalogues_tab(), tr("Catalogues"))
        state.project_changed.connect(self.refresh)
        state.runs_changed.connect(self.refresh)
        state.catalogue_changed.connect(self.refresh)
        themes.changed.connect(self._theme_changed)
        self.refresh()

    # ------------------------------------------------------------ layout --

    def _decide_tab(self) -> QWidget:
        self.decide_stack = QStackedWidget()
        self.no_project = EmptyState(
            tr("No project open"),
            tr(
                "Open a project: what its runs propose for the catalogue waits "
                "here for you to decide."
            ),
        )
        self.decide_stack.addWidget(self.no_project)
        split = QSplitter(Qt.Orientation.Horizontal)
        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(12, 12, 6, 12)
        side_layout.addWidget(label(tr("To decide"), "title"))
        side_layout.addWidget(
            label(
                tr(
                    "What the runs of this project propose: new entries (families "
                    "found beyond chance) and sightings (families seen before)."
                ),
                "muted",
                wrap=True,
            )
        )
        self.decided = QCheckBox(tr("Show those already decided"))
        self.decided.toggled.connect(self.refresh_proposals)
        side_layout.addWidget(self.decided)
        self.proposals = QTreeWidget()
        self.proposals.setHeaderLabels([tr("Proposal"), tr("Kind"), tr("State")])
        self.proposals.setRootIsDecorated(False)
        self.proposals.setTextElideMode(Qt.TextElideMode.ElideRight)
        header = self.proposals.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.proposals.setAccessibleName(tr("Proposals"))
        self.proposals.currentItemChanged.connect(self._proposal_selected)
        side_layout.addWidget(self.proposals, 1)
        split.addWidget(side)

        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(16, 12, 16, 12)
        actions = QHBoxLayout()
        self.accept_button = button(tr("Accept…"), primary=True, clicked=self._accept)
        self.accept_button.setToolTip(
            tr("Keep this family in your catalogue, with a name of your own")
        )
        self.record_button = button(tr("Record…"), primary=True, clicked=self._record)
        self.record_button.setToolTip(tr("Keep this sighting in your catalogue"))
        self.decline_button = button(tr("Decline…"), clicked=self._decline)
        self.decline_button.setToolTip(
            tr("Do not keep it: it stays in the project, marked, with your reason")
        )
        self.describe_button = button(
            tr("Describe the organism"),
            clicked=lambda: self.state.navigate.emit("data"),
        )
        self.describe_button.setToolTip(
            tr("The organism is described in the Data section, for each campaign")
        )
        for widget in (
            self.accept_button,
            self.record_button,
            self.decline_button,
            self.describe_button,
        ):
            actions.addWidget(widget)
        actions.addStretch(1)
        page_layout.addLayout(actions)
        self.proposal_detail = Detail(self.themes.theme)
        page_layout.addWidget(self.proposal_detail, 1)
        split.addWidget(page)
        split.setStretchFactor(1, 1)
        split.setSizes([400, 800])
        self.decide_stack.addWidget(split)
        return self.decide_stack

    def _catalogues_tab(self) -> QWidget:
        split = QSplitter(Qt.Orientation.Horizontal)
        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(12, 12, 6, 12)
        head = QHBoxLayout()
        head.addWidget(label(tr("Catalogues"), "title"))
        head.addStretch(1)
        side_layout.addLayout(head)
        side_layout.addWidget(
            label(
                tr(
                    "Yours, and those received from other people (read-only). "
                    "Choose an entry to see it."
                ),
                "muted",
                wrap=True,
            )
        )
        self.retired = QCheckBox(tr("Show retired entries"))
        self.retired.toggled.connect(self.refresh_catalogues)
        side_layout.addWidget(self.retired)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setAccessibleName(tr("Catalogues and their entries"))
        self.tree.currentItemChanged.connect(self._entry_selected)
        side_layout.addWidget(self.tree, 1)
        row = QHBoxLayout()
        self.share_button = button(tr("Share…"), clicked=self._share)
        self.share_button.setToolTip(
            tr("Write the chosen catalogue as an open package, to send or publish")
        )
        self.receive_button = button(tr("Receive…"), clicked=self._receive)
        self.receive_button.setToolTip(
            tr("Keep a catalogue someone shared with you (its .zip or folder)")
        )
        self.reproduction_button = button(
            tr("Record a reproduction…"), clicked=self._choose_receipt
        )
        self.reproduction_button.setToolTip(
            tr(
                "Someone did your discovery again: keep their receipt "
                "(reproduction.json) beside the sightings"
            )
        )
        row.addWidget(self.share_button)
        row.addWidget(self.receive_button)
        row.addStretch(1)
        side_layout.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(self.reproduction_button)
        row.addStretch(1)
        side_layout.addLayout(row)
        split.addWidget(side)

        page = QWidget()
        page_layout = QVBoxLayout(page)
        page_layout.setContentsMargins(16, 12, 16, 12)
        actions = QHBoxLayout()
        self.edit_button = button(tr("Edit…"), clicked=self._edit)
        self.edit_button.setToolTip(
            tr("Change its name, notes, context or data address: a new version")
        )
        self.retire_button = button(tr("Retire…"), clicked=self._retire)
        self.retire_button.setToolTip(
            tr("It stays in the catalogue, marked, with your reason")
        )
        actions.addWidget(self.edit_button)
        actions.addWidget(self.retire_button)
        self.read_only_note = label(
            tr("Received: kept as it came, read-only."), "muted"
        )
        actions.addWidget(self.read_only_note)
        actions.addStretch(1)
        page_layout.addLayout(actions)
        self.empty = EmptyState(
            tr("No catalogue yet"),
            tr(
                "Your catalogue is made when you accept the first family a run "
                "proposes (the templates Motifs in the signal and Motifs in trains "
                "of pulses propose them). Catalogues of other people arrive with "
                "Receive."
            ),
        )
        self.entry_detail = Detail(self.themes.theme)
        self.entry_stack = QStackedWidget()
        self.entry_stack.addWidget(self.empty)
        self.entry_stack.addWidget(self.entry_detail)
        page_layout.addWidget(self.entry_stack, 1)
        split.addWidget(page)
        split.setStretchFactor(1, 1)
        split.setSizes([400, 800])
        return split

    def _theme_changed(self, theme: Theme) -> None:
        self.proposal_detail.set_theme(theme)
        self.entry_detail.set_theme(theme)
        self.refresh()

    # ----------------------------------------------------------- refresh --

    def refresh(self) -> None:
        """Read the proposals and the catalogues again."""
        self.refresh_proposals()
        self.refresh_catalogues()

    def project_folder(self) -> Path | None:
        """The open project's folder."""
        project = self.state.project
        return project.folder if project is not None else None

    def _load_proposals(self) -> list[Proposal]:
        folder = self.project_folder()
        if folder is None:
            return []
        try:
            return catalogue_proposals.load(folder)
        except CatalogueError as problem:
            self.strip.show_message(str(problem), "problem")
            return []

    def open_proposals(self) -> list[Proposal]:
        """What waits to be decided in the open project."""
        return [p for p in self._load_proposals() if p.state == "open"]

    def refresh_proposals(self) -> None:
        """List the proposals again, keeping the one chosen."""
        folder = self.project_folder()
        self.decide_stack.setCurrentIndex(0 if folder is None else 1)
        keep = self.current_proposal()
        keep_id = keep.id if keep is not None else None
        self.proposals.blockSignals(True)
        self.proposals.clear()
        everything = self._load_proposals()
        waiting = sum(1 for p in everything if p.state == "open")
        chosen: QTreeWidgetItem | None = None
        for proposal in everything:
            if proposal.state != "open" and not self.decided.isChecked():
                continue
            item = QTreeWidgetItem(
                [
                    self._proposal_line(proposal),
                    tr("new entry") if proposal.kind == "entry" else tr("seen before"),
                    self._state_words(proposal),
                ]
            )
            item.setData(0, ROLE, proposal.id)
            item.setToolTip(
                0,
                f"{item.text(0)}\n{self._organism(proposal)}\n{shown.when(proposal.found_at)}",
            )
            self.proposals.addTopLevelItem(item)
            if proposal.id == keep_id or chosen is None:
                chosen = item
        self.proposals.blockSignals(False)
        title = tr("To decide")
        self.tabs.setTabText(0, f"{title} ({waiting})" if waiting else title)
        if chosen is not None:
            self.proposals.setCurrentItem(chosen)
        self._proposal_selected()

    @staticmethod
    def _proposal_line(proposal: Proposal) -> str:
        if proposal.kind == "entry":
            return str(proposal.name or proposal.draft.get("name", ""))
        return tr("'{entry}' again").format(entry=proposal.extra.get("entry_name", ""))

    @staticmethod
    def _organism(proposal: Proposal) -> str:
        taxon = proposal.draft.get("taxon") or {}
        return taxon_name(taxon) if taxon else tr("not described")

    @staticmethod
    def _state_words(proposal: Proposal) -> str:
        if proposal.state == "open":
            return tr("cannot be accepted yet") if proposal.needs else tr("to decide")
        return {
            "accepted": tr("accepted"),
            "recorded": tr("recorded"),
            "declined": tr("declined"),
        }[proposal.state]

    def current_proposal(self) -> Proposal | None:
        """The proposal chosen in the list."""
        item = self.proposals.currentItem() if hasattr(self, "proposals") else None
        if item is None:
            return None
        wanted = item.data(0, ROLE)
        return next((p for p in self._load_proposals() if p.id == wanted), None)

    def _proposal_selected(self, *_: object) -> None:
        proposal = self.current_proposal()
        is_open = proposal is not None and proposal.state == "open"
        entry = proposal is not None and proposal.kind == "entry"
        self.accept_button.setVisible(proposal is None or entry)
        self.record_button.setVisible(proposal is not None and not entry)
        self.accept_button.setEnabled(is_open and entry and not proposal.needs)  # type: ignore[union-attr]
        self.record_button.setEnabled(is_open and not entry)
        self.decline_button.setEnabled(is_open)
        self.describe_button.setVisible(
            is_open and bool(proposal.needs) and "organism" in proposal.needs  # type: ignore[union-attr]
        )
        if proposal is None:
            self.proposal_detail.show(
                rich_empty(
                    self.themes.theme,
                    tr("Nothing to decide"),
                    tr(
                        "Run a patch with Catalogue propose or Catalogue match (the "
                        "templates Motifs in the signal and Motifs in trains of "
                        "pulses have both): what they propose appears here."
                    ),
                ),
                None,
            )
            return
        chart = shown.proposal_chart(proposal)
        if chart is None:
            chart = self._entry_chart_of(proposal)
        self.proposal_detail.show(
            shown.proposal_page(self.themes.theme, proposal), chart
        )

    def _entry_chart_of(self, proposal: Proposal) -> Chart | None:
        """The prototype of the entry a sighting matches, if it is still there."""
        wanted = (proposal.draft.get("catalogue"), proposal.draft.get("entry"))
        try:
            for catalogue in catalogues.every():
                if catalogue.id == wanted[0] and wanted[1] in catalogue.ids():
                    return shown.entry_chart(catalogue.entry(str(wanted[1])))
        except CatalogueError:
            return None
        return None

    def refresh_catalogues(self) -> None:
        """List the catalogues and their entries again, keeping the one chosen."""
        keep = self.current_entry()
        keep_key = (keep[0].id, keep[1].id) if keep is not None else None
        self.tree.blockSignals(True)
        self.tree.clear()
        try:
            found = catalogues.every()
            self.sightings = catalogues.all_sightings()
            self.reproductions = catalogues.all_reproductions()
        except CatalogueError as problem:
            self.strip.show_message(str(problem), "problem")
            found, self.sightings, self.reproductions = [], [], []
        self.by_id = {c.id: c for c in found}
        chosen: QTreeWidgetItem | None = None
        for catalogue in found:
            if catalogue.read_only:
                words = tr("{name} · received from {who}, read-only").format(
                    name=catalogue.name, who=catalogue.received_from or "?"
                )
            else:
                words = tr("{name} · yours").format(name=catalogue.name)
            top = QTreeWidgetItem([words])
            top.setData(0, ROLE, (catalogue.id, ""))
            font = top.font(0)
            font.setBold(True)
            top.setFont(0, font)
            self.tree.addTopLevelItem(top)
            entries = catalogue.entries(retired=self.retired.isChecked())
            for entry in entries:
                line = f"{entry.name} — {entry.taxon.name()}"
                if entry.retired:
                    line += " " + tr("(retired)")
                item = QTreeWidgetItem([line])
                item.setData(0, ROLE, (catalogue.id, entry.id))
                item.setToolTip(0, entry.title())
                top.addChild(item)
                if (catalogue.id, entry.id) == keep_key or chosen is None:
                    chosen = item
            if not entries:
                empty = QTreeWidgetItem([tr("no entries")])
                empty.setFlags(Qt.ItemFlag.NoItemFlags)
                top.addChild(empty)
            top.setExpanded(True)
        self.tree.blockSignals(False)
        self.entry_stack.setCurrentIndex(1 if found else 0)
        if chosen is not None:
            self.tree.setCurrentItem(chosen)
        elif found and (first := self.tree.topLevelItem(0)) is not None:
            self.tree.setCurrentItem(first)
        self._entry_selected()

    def current_catalogue(self) -> Catalogue | None:
        """The catalogue chosen (or the one of the entry chosen)."""
        item = self.tree.currentItem()
        if item is None or not item.data(0, ROLE):
            return None
        catalogue_id, _entry = item.data(0, ROLE)
        return self.by_id.get(catalogue_id)

    def current_entry(self) -> tuple[Catalogue, Entry] | None:
        """The entry chosen, and its catalogue."""
        if not hasattr(self, "tree"):
            return None
        item = self.tree.currentItem()
        if item is None or not item.data(0, ROLE):
            return None
        catalogue_id, entry_id = item.data(0, ROLE)
        catalogue = self.by_id.get(catalogue_id)
        if catalogue is None or not entry_id:
            return None
        try:
            return catalogue, catalogue.entry(entry_id)
        except CatalogueError:
            return None

    def _entry_selected(self, *_: object) -> None:
        chosen = self.current_entry()
        catalogue = self.current_catalogue()
        mine = chosen is not None and not chosen[0].read_only
        self.edit_button.setEnabled(mine)
        self.read_only_note.setVisible(catalogue is not None and catalogue.read_only)
        self.retire_button.setEnabled(mine and not chosen[1].retired)  # type: ignore[index]
        self.share_button.setEnabled(catalogue is not None and bool(catalogue.ids()))
        if chosen is None:
            if catalogue is None:
                self.entry_detail.clear()
                return
            self.entry_detail.show(self._catalogue_page(catalogue), None)
            return
        owner, entry = chosen
        self.entry_detail.show(
            shown.entry_page(
                self.themes.theme, owner, entry, self.sightings, self.reproductions
            ),
            shown.entry_chart(entry),
        )

    def _catalogue_page(self, catalogue: Catalogue) -> str:
        from trifola.gui import rich

        page = rich.Html(self.themes.theme)
        entries = catalogue.entries()
        retired = sum(1 for e in entries if e.retired)
        page.heading(catalogue.name, 2)
        rows = [
            (tr("Entries"), str(len(entries) - retired)),
            (tr("Retired"), str(retired)),
            (
                tr("Sightings recorded here"),
                str(len(catalogue.sightings())),
            ),
            (
                tr("Kept by"),
                author_text(catalogue.owner.name, catalogue.owner.identifier) or "—",
            ),
            (tr("Made on"), shown.when(catalogue.created_at)),
            (tr("Folder"), str(catalogue.folder)),
        ]
        if catalogue.read_only:
            rows.insert(0, (tr("Received from"), catalogue.received_from or "?"))
        page.facts(rows)
        if catalogue.read_only:
            page.callout(
                "info",
                tr("Received: read-only"),
                tr(
                    "It is kept exactly as it came. Its entries are compared with "
                    "your new motifs when Catalogue match chooses all catalogues or "
                    "this one; sightings of them are recorded in your catalogue."
                ),
            )
        return page.text()

    # ----------------------------------------------------------- authors --

    def default_author(self) -> str:
        """Who to credit, as the author fields take it."""
        return author_text(*catalogue_proposals.default_author())

    # --------------------------------------------------------- decisions --

    def accept_dialog(self) -> AcceptDialog | None:
        """The window that accepts the chosen proposal (not yet shown)."""
        proposal = self.current_proposal()
        if proposal is None or proposal.kind != "entry" or proposal.state != "open":
            return None
        return AcceptDialog(proposal, self.default_author(), self)

    def _accept(self) -> None:
        dialog = self.accept_dialog()
        if dialog is not None and dialog.exec() == QDialog.DialogCode.Accepted:
            self.apply_accept(dialog)

    def apply_accept(self, dialog: AcceptDialog) -> None:
        """Catalogue the chosen proposal as the window says."""
        proposal, folder = self.current_proposal(), self.project_folder()
        if proposal is None or folder is None:
            return
        name, author, notes = dialog.chosen()
        try:
            entry = catalogue_proposals.accept(
                folder, proposal.id, name, author.name, author.identifier, notes
            )
        except CatalogueError as problem:
            self.strip.show_message(str(problem), "problem")
            return
        self.strip.show_message(
            tr("'{name}' is in your catalogue.").format(name=entry.name),
            "good",
            tr("Show it"),
            lambda: self.show_entry(entry.id),
        )
        self.state.catalogue_changed.emit()

    def record_dialog(self) -> RecordDialog | None:
        """The window that records the chosen sighting (not yet shown)."""
        proposal = self.current_proposal()
        if proposal is None or proposal.kind != "sighting" or proposal.state != "open":
            return None
        return RecordDialog(self.default_author(), self)

    def _record(self) -> None:
        dialog = self.record_dialog()
        if dialog is not None and dialog.exec() == QDialog.DialogCode.Accepted:
            self.apply_record(dialog)

    def apply_record(self, dialog: RecordDialog) -> None:
        """Record the chosen sighting as the window says."""
        proposal, folder = self.current_proposal(), self.project_folder()
        if proposal is None or folder is None:
            return
        author, notes = dialog.chosen()
        try:
            catalogue_proposals.record(folder, proposal.id, author.name, notes)
        except CatalogueError as problem:
            self.strip.show_message(str(problem), "problem")
            return
        self.strip.show_message(
            tr("The sighting of '{entry}' is recorded in your catalogue.").format(
                entry=proposal.extra.get("entry_name", "")
            ),
            "good",
        )
        self.state.catalogue_changed.emit()

    def decline_dialog(self) -> ReasonDialog | None:
        """The window that declines the chosen proposal (not yet shown)."""
        proposal = self.current_proposal()
        if proposal is None or proposal.state != "open":
            return None
        return ReasonDialog(
            tr("Decline the proposal"),
            tr(
                "It is not kept in your catalogue. It stays in the project, marked "
                "as declined, with your reason, and is not proposed again."
            ),
            tr("Decline"),
            self,
        )

    def _decline(self) -> None:
        dialog = self.decline_dialog()
        if dialog is not None and dialog.exec() == QDialog.DialogCode.Accepted:
            self.apply_decline(dialog.chosen())

    def apply_decline(self, because: str) -> None:
        """Decline the chosen proposal, with the reason."""
        proposal, folder = self.current_proposal(), self.project_folder()
        if proposal is None or folder is None:
            return
        try:
            catalogue_proposals.decline(folder, proposal.id, because)
        except CatalogueError as problem:
            self.strip.show_message(str(problem), "problem")
            return
        self.strip.show_message(tr("Declined, with your reason."), "info")
        self.refresh()

    # ----------------------------------------------------------- entries --

    def show_entry(self, entry_id: str) -> None:
        """Choose an entry in the Catalogues tab."""
        self.tabs.setCurrentIndex(1)
        for i in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(i)
            for j in range(top.childCount() if top is not None else 0):
                item = top.child(j) if top is not None else None
                data = item.data(0, ROLE) if item is not None else None
                if item is not None and data and data[1] == entry_id:
                    self.tree.setCurrentItem(item)
                    return

    def edit_dialog(self) -> EditDialog | None:
        """The window that edits the chosen entry (not yet shown)."""
        chosen = self.current_entry()
        if chosen is None or chosen[0].read_only:
            return None
        return EditDialog(chosen[1], self)

    def _edit(self) -> None:
        dialog = self.edit_dialog()
        if dialog is not None and dialog.exec() == QDialog.DialogCode.Accepted:
            self.apply_edit(dialog.changes(), dialog.reason.text().strip())

    def apply_edit(self, changes: dict[str, str], because: str) -> None:
        """Keep a new version of the chosen entry."""
        chosen = self.current_entry()
        if chosen is None or not changes:
            return
        catalogue, entry = chosen
        try:
            catalogue.update(entry.changed(because, **changes))
        except CatalogueError as problem:
            self.strip.show_message(str(problem), "problem")
            return
        self.strip.show_message(
            tr("Version {n} kept; the earlier ones stay.").format(n=entry.version + 1),
            "good",
        )
        self.refresh_catalogues()

    def retire_dialog(self) -> ReasonDialog | None:
        """The window that retires the chosen entry (not yet shown)."""
        chosen = self.current_entry()
        if chosen is None or chosen[0].read_only or chosen[1].retired:
            return None
        return ReasonDialog(
            tr("Retire the entry"),
            tr(
                "A retired entry stays in your catalogue, marked, with your reason "
                "and every version; it is no longer compared with new motifs."
            ),
            tr("Retire"),
            self,
        )

    def _retire(self) -> None:
        dialog = self.retire_dialog()
        if dialog is not None and dialog.exec() == QDialog.DialogCode.Accepted:
            self.apply_retire(dialog.chosen())

    def apply_retire(self, because: str) -> None:
        """Retire the chosen entry, with the reason."""
        chosen = self.current_entry()
        if chosen is None:
            return
        catalogue, entry = chosen
        try:
            catalogue.update(entry.retire(because))
        except CatalogueError as problem:
            self.strip.show_message(str(problem), "problem")
            return
        self.strip.show_message(
            tr("'{name}' is retired; it stays, marked.").format(name=entry.name),
            "info",
        )
        self.refresh_catalogues()

    # ---------------------------------------------------- share, receive --

    def share_dialog(self) -> ShareCatalogueDialog | None:
        """The window that shares the chosen catalogue (not yet shown)."""
        catalogue = self.current_catalogue()
        if catalogue is None:
            return None
        remembered = settings.get(SETTINGS_KEY) or {}
        authors = [author_text(*pair) for pair in remembered.get("authors") or []]
        if not authors:
            default = self.default_author()
            authors = [default] if default else []
        return ShareCatalogueDialog(
            catalogue, authors, str(remembered.get("licence") or "cc-by-4.0"), self
        )

    def _share(self) -> None:
        dialog = self.share_dialog()
        if dialog is not None and dialog.exec() == QDialog.DialogCode.Accepted:
            self.apply_share(*dialog.chosen())

    def apply_share(
        self,
        folder: Path,
        authors: tuple[sharing.Author, ...],
        licence: str,
        archive: bool,
    ) -> Path | None:
        """Write the chosen catalogue as a package; the folder (or the zip)."""
        catalogue = self.current_catalogue()
        if catalogue is None:
            return None
        try:
            report = catalogue_package.write_catalogue(
                catalogue, folder, authors, licence
            )
            written = sharing.zip_package(report.folder) if archive else report.folder
        except (SharingError, CatalogueError, OSError) as problem:
            self.strip.show_message(str(problem), "problem")
            return None
        remembered = settings.get(SETTINGS_KEY) or {}
        settings.put(
            SETTINGS_KEY,
            {
                **remembered,
                "authors": [[a.name, a.identifier] for a in authors],
                "licence": licence,
            },
        )
        self.strip.show_message(
            tr("'{name}' written: {path}").format(name=report.name, path=written),
            "good",
        )
        return written

    def _receive(self) -> None:
        chosen, _kind = QFileDialog.getOpenFileName(
            self,
            tr("Choose a shared catalogue: its .zip, or catalogue.json in its folder"),
            "",
            tr("Shared catalogues (*.zip catalogue.json)"),
        )
        if chosen:
            path = Path(chosen)
            self.receive(path.parent if path.name == catalogues.MARKER else path)

    def _choose_receipt(self) -> None:
        chosen, _kind = QFileDialog.getOpenFileName(
            self,
            tr("Choose a receipt of reproduction"),
            "",
            tr("Receipts (reproduction.json *.json)"),
        )
        if chosen:
            self.record_receipt(Path(chosen))

    def record_receipt(self, path: Path) -> int:
        """Keep a receipt's reproductions in the user's catalogue; how many."""
        from trifola.engine import reproduction

        try:
            recorded = reproduction.record_receipt(path)
        except reproduction.ReproductionError as problem:
            self.strip.show_message(str(problem), "problem")
            return 0
        held = sum(1 for r in recorded if r.held)
        self.strip.show_message(
            tr("{n} reproduction(s) recorded; the claim held in {held}.").format(
                n=len(recorded), held=held
            ),
            "good" if held == len(recorded) else "caution",
        )
        self.state.catalogue_changed.emit()
        return len(recorded)

    def receive(self, path: Path) -> Catalogue | None:
        """Keep a catalogue someone shared, read-only, and show it."""
        try:
            got = catalogues.receive(path)
        except CatalogueError as problem:
            self.strip.show_message(str(problem), "problem")
            return None
        self.strip.show_message(
            tr("'{name}' received: {n} entries, kept read-only.").format(
                name=got.name, n=len(got.ids())
            ),
            "good",
        )
        self.state.catalogue_changed.emit()
        self.tabs.setCurrentIndex(1)
        return got


def rich_empty(theme: Theme, title: str, words: str) -> str:
    """A quiet page saying there is nothing to show yet."""
    from trifola.gui import rich

    page = rich.Html(theme)
    page.heading(title, 2)
    page.para(words, "muted")
    return page.text()


__all__ = ["MotifCatalogueSection"]
