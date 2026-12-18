# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""What the Motif catalogue section shows and asks: pages, prototypes, dialogs.

The section itself is :mod:`mycelia.gui.sections.motif_catalogue`; this
module holds what it draws (an entry's or a proposal's page, a prototype as
a chart) and the small windows it opens to accept, record, decline, edit,
retire and share. Each window only gathers what a person decides; the
section writes it, through :mod:`mycelia.engine.catalogue_proposals` and
:mod:`mycelia.core.catalogue`.

The motif catalogue is not the index of nodes (:mod:`mycelia.gui.node_index`,
shown in the Library section): it keeps families of motifs, found beyond
chance in an organism's activity.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from mycelia.core.catalogue import (
    MOTIF_KINDS,
    Catalogue,
    Entry,
    Reproduction,
    Sighting,
    credibility,
)
from mycelia.engine.catalogue_proposals import Proposal
from mycelia.engine.sharing import LICENCES, Author
from mycelia.gui import rich
from mycelia.gui.theme import Theme
from mycelia.gui.widgets import Banner, Paragraph, button, duration, guarded, label
from mycelia_sdk.catalogue import taxon_name
from mycelia_sdk.charts import Chart, Panel, Series


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("MotifCatalogue", text)


def kind_words(motif: str) -> str:
    """``a shape`` or ``a rhythm of pulses``, translated."""
    return tr("a shape") if motif == MOTIF_KINDS[0] else tr("a rhythm of pulses")


def level_words(level: str) -> str:
    """How closely two organisms agree, for people."""
    return {
        "species": tr("the same species"),
        "genus": tr("the same genus"),
        "kind": tr("the same kind of organism only"),
    }.get(level, level)


def when(moment: str) -> str:
    """An ISO moment for people, in local time: '27 Nov 2026, 11:31'."""
    if not moment:
        return tr("unknown time")
    try:
        return datetime.fromisoformat(moment).astimezone().strftime("%d %b %Y, %H:%M")
    except ValueError:
        return moment


def author_text(name: str, identifier: str = "") -> str:
    """``Name <https://orcid.org/…>``, as the author fields take it."""
    return f"{name} <{identifier}>" if identifier else name


# ------------------------------------------------------------- prototypes --


def prototype_chart(
    title: str,
    motif: str,
    compare: str,
    values: list[float] | tuple[float, ...],
    spread: list[float] | tuple[float, ...] = (),
    median_s: float = 0.0,
) -> Chart:
    """A prototype as a chart: its line, and the band its members lie in.

    A shape is drawn over its typical duration; a rhythm, interval by
    interval.
    """
    y = np.asarray(values, dtype=float)
    width = np.asarray(spread, dtype=float) if len(spread) == len(y) else None
    if motif == MOTIF_KINDS[0] and median_s > 0:
        hours = median_s >= 3600
        span = median_s / 3600 if hours else median_s / 60
        x = np.linspace(0.0, span, len(y))
        x_label = (
            tr("hours from the motif's start")
            if hours
            else tr("minutes from the motif's start")
        )
    else:
        x = np.arange(1, len(y) + 1, dtype=float)
        x_label = tr("interval") if motif != MOTIF_KINDS[0] else tr("point")
    y_label = {
        "shape": tr("standardised value"),
        "centred": tr("value about its mean"),
        "raw": tr("value"),
    }.get(compare, tr("value"))
    series: list[Series] = []
    if width is not None and np.any(width > 0):
        outline_x = np.concatenate([x, x[::-1]])
        outline_y = np.concatenate([y + width, (y - width)[::-1]])
        series.append(
            Series(
                "area",
                outline_x,
                outline_y,
                label=tr("where its members lie"),
                colour="series0",
                alpha=0.22,
                order=1.0,
            )
        )
    series.append(
        Series(
            "line",
            x,
            y,
            label=tr("prototype"),
            colour="series0",
            width=1.8,
            marker="o" if motif != MOTIF_KINDS[0] else "",
        )
    )
    return Chart(
        title=title,
        footer=tr(
            "The band: how far the family's members lie from the prototype, "
            "point by point (root mean square)."
        )
        if width is not None and np.any(width > 0)
        else "",
        panels=(
            Panel(
                0,
                0,
                x_label=x_label,
                y_label=y_label,
                series=tuple(series),
                legend=width is not None,
            ),
        ),
    )


def entry_chart(entry: Entry) -> Chart:
    """An entry's prototype as a chart."""
    prototype = entry.prototype
    return prototype_chart(
        entry.name,
        entry.motif,
        entry.method.compare,
        prototype.values,
        prototype.spread,
        prototype.duration_s[1],
    )


def proposal_chart(proposal: Proposal) -> Chart | None:
    """A proposed entry's prototype as a chart (a sighting has none of its own)."""
    if proposal.kind != "entry":
        return None
    draft = proposal.draft
    prototype = draft.get("prototype") or {}
    durations = prototype.get("duration_s") or [0.0, 0.0, 0.0]
    return prototype_chart(
        str(draft.get("name", "")),
        str(draft.get("motif", MOTIF_KINDS[0])),
        str((draft.get("method") or {}).get("compare", "shape")),
        prototype.get("values") or [],
        prototype.get("spread") or [],
        float(durations[1]),
    )


# ------------------------------------------------------------------ pages --


def _durations(values: tuple[float, float, float] | list[float]) -> str:
    shortest, median, longest = values
    return tr("{low} to {high}, typically {median}").format(
        low=duration(shortest), high=duration(longest), median=duration(median)
    )


def _chance(test: str, outcome: str, p: Any) -> str:
    words = f"{test}: {outcome}" if test else outcome or tr("not recorded")
    if isinstance(p, int | float):
        words += f" (p = {p:.3g})"
    return words


def entry_page(
    theme: Theme,
    catalogue: Catalogue,
    entry: Entry,
    sightings: list[Sighting],
    reproductions: list[Reproduction] | tuple[()] = (),
) -> str:
    """An entry in full: what was found, how, by whom, how far it holds."""
    page = rich.Html(theme)
    found = entry.provenance
    held = credibility(entry, sightings, catalogue.id, reproductions)
    page.heading(
        entry.name, 2, rich.esc(kind_words(entry.motif) + " · " + entry.taxon.name())
    )
    if entry.retired:
        page.callout("caution", tr("Retired: {why}").format(why=entry.retired_because))
    page.callout("info", tr("How far it holds"), held.words)
    rows = [
        (tr("Organism"), entry.taxon.name()),
        (
            tr("Members"),
            tr("{m} motifs, {o} occurrences").format(
                m=entry.prototype.members, o=entry.prototype.occurrences
            ),
        ),
        (tr("Duration"), _durations(entry.prototype.duration_s)),
        (tr("Found in"), entry.method.series),
        (tr("Compared by"), entry.method.compare),
        (tr("Found by the node"), f"{entry.method.node} ({entry.method.version})"),
        (
            tr("Against chance"),
            _chance(entry.evidence.test, entry.evidence.outcome, entry.evidence.p),
        ),
    ]
    if entry.taxon.description:
        rows.insert(1, (tr("What it looks like"), entry.taxon.description))
    if entry.context:
        rows.append((tr("Context"), entry.context))
    rows += [
        (
            tr("Found by"),
            author_text(found.author, found.author_identifier) or tr("not recorded"),
        ),
        (tr("Found on"), when(found.found_at)),
        (tr("Project"), found.project or "—"),
        (tr("Organism there"), found.organism or "—"),
        (tr("Sessions"), ", ".join(found.sessions) or "—"),
    ]
    if found.package:
        rows.append((tr("Data"), found.package))
    if entry.notes:
        rows.append((tr("Notes"), entry.notes))
    rows += [
        (tr("Catalogue"), catalogue.name),
        (tr("Entry"), f"{entry.id} · " + tr("version {n}").format(n=entry.version)),
    ]
    page.facts(rows)
    page.heading(tr("Versions"), 3)
    page.table(
        [tr("Version"), tr("When"), tr("Why")],
        [
            [str(v.version), when(v.changed_at), v.changed_because]
            for v in catalogue.versions(entry.id)
        ],
    )
    own = [s for s in sightings if (s.entry, s.catalogue) == (entry.id, catalogue.id)]
    page.heading(tr("Sightings"), 3)
    if own:
        page.table(
            [
                tr("Seen on"),
                tr("Organism"),
                tr("Agreement"),
                tr("Distance"),
                "p",
                tr("By"),
            ],
            [
                [
                    when(s.seen_at),
                    f"{s.taxon.name()} ({s.provenance.organism or '—'})",
                    level_words(s.level),
                    f"{s.distance:.3g}",
                    "—" if s.p is None else f"{s.p:.3g}",
                    s.provenance.author or "—",
                ]
                for s in own
            ],
        )
    else:
        page.para(tr("Not seen again yet."), "muted")
    redone = [
        r for r in reproductions if (r.entry, r.catalogue) == (entry.id, catalogue.id)
    ]
    if redone:
        page.heading(tr("Reproductions"), 3)
        page.table(
            [tr("Done on"), tr("Level"), tr("The claim"), tr("By"), tr("Discovery")],
            [
                [
                    when(r.at),
                    r.level,
                    tr("held") if r.held else tr("did not hold"),
                    r.author,
                    f"{r.discovery[:8]} · "
                    + tr("version {n}").format(n=r.discovery_version),
                ]
                for r in redone
            ],
        )
    return page.text()


def proposal_page(theme: Theme, proposal: Proposal) -> str:
    """What a run proposes, for a person to decide."""
    page = rich.Html(theme)
    draft = proposal.draft
    run = tr("{patch} · {node}, run on {when}").format(
        patch=proposal.patch, node=proposal.node, when=when(proposal.found_at)
    )
    state = {
        "accepted": tr("Accepted as '{name}' on {when}"),
        "recorded": tr("Recorded on {when}"),
        "declined": tr("Declined on {when}"),
    }.get(proposal.state)
    if proposal.kind == "entry":
        prototype = draft.get("prototype") or {}
        evidence = draft.get("evidence") or {}
        method = draft.get("method") or {}
        taxon = draft.get("taxon") or {}
        page.heading(
            tr("A new entry"),
            2,
            rich.esc(
                kind_words(str(draft.get("motif", "shape")))
                + " · "
                + (taxon_name(taxon) if taxon else tr("organism not described"))
            ),
        )
        if state:
            page.callout(
                "good" if proposal.state == "accepted" else "caution",
                state.format(name=proposal.name, when=when(proposal.decided_at)),
                proposal.reason,
            )
        elif proposal.needs:
            page.callout(
                "caution",
                tr("It cannot be accepted yet"),
                proposal.needs[:1].upper() + proposal.needs[1:] + ".",
            )
        else:
            page.callout(
                "info",
                tr("A family found beyond chance"),
                tr(
                    "Accept it to keep it in your catalogue, with a name of your own; "
                    "later runs will then tell when it is seen again."
                ),
            )
        page.facts(
            [
                (tr("Suggested name"), str(draft.get("name", ""))),
                (
                    tr("Organism"),
                    taxon_name(taxon) if taxon else tr("not described"),
                ),
                (
                    tr("Members"),
                    tr("{m} motifs, {o} occurrences").format(
                        m=prototype.get("members", 0), o=prototype.get("occurrences", 0)
                    ),
                ),
                (
                    tr("Duration"),
                    _durations(prototype.get("duration_s") or [0.0, 0.0, 0.0]),
                ),
                (tr("Found in"), str(method.get("series", ""))),
                (tr("Compared by"), str(method.get("compare", ""))),
                (
                    tr("Against chance"),
                    _chance(
                        str(evidence.get("test", "")),
                        str(evidence.get("outcome", "")),
                        evidence.get("p"),
                    ),
                ),
                (
                    tr("Sessions"),
                    ", ".join((draft.get("provenance") or {}).get("sessions") or [])
                    or "—",
                ),
                (tr("Proposed by"), run),
            ]
        )
        return page.text()
    extra = proposal.extra
    page.heading(
        tr("Seen before"),
        2,
        rich.esc(
            tr("a sighting of '{entry}'").format(entry=extra.get("entry_name", ""))
        ),
    )
    if state:
        page.callout(
            "good" if proposal.state == "recorded" else "caution",
            state.format(name="", when=when(proposal.decided_at)),
            proposal.reason,
        )
    else:
        page.callout(
            "info",
            tr("A family matches a catalogued entry beyond chance"),
            tr(
                "Record it to keep the sighting in your catalogue: the entry itself "
                "does not change, and sightings add up to say how far it holds."
            ),
        )
    q = extra.get("q")
    page.facts(
        [
            (tr("Entry"), str(extra.get("entry_name", ""))),
            (tr("Catalogue"), str(extra.get("catalogue_name", ""))),
            (tr("Organisms agree at"), level_words(str(draft.get("level", "")))),
            (tr("Distance"), f"{float(draft.get('distance', 0)):.3g}"),
            ("p", f"{float(draft.get('p') or 0):.3g}"),
            ("q", "—" if q is None else f"{float(q):.3g}"),
            (
                tr("Organism"),
                taxon_name(draft.get("taxon") or {})
                + f" ({(draft.get('provenance') or {}).get('organism', '')})",
            ),
            (
                tr("Sessions"),
                ", ".join((draft.get("provenance") or {}).get("sessions") or []) or "—",
            ),
            (tr("Proposed by"), run),
        ]
    )
    return page.text()


# ---------------------------------------------------------------- windows --


class FieldsDialog(QDialog):
    """A small window of a few fields, with a sentence saying what it does."""

    def __init__(
        self, title: str, words: str, accept: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.addWidget(Paragraph(words, "muted", width=460))
        self.form = QFormLayout()
        layout.addLayout(self.form)
        self.problem = Banner()
        layout.addWidget(self.problem)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.accept_button = self.buttons.addButton(
            accept, QDialogButtonBox.ButtonRole.AcceptRole
        )
        self.accept_button.setObjectName("primary")
        self.buttons.accepted.connect(self._check)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def line(self, name: str, value: str = "", hint: str = "") -> QLineEdit:
        """Add a one-line field."""
        field = QLineEdit(value)
        field.setPlaceholderText(hint)
        self.form.addRow(name, field)
        return field

    def text(self, name: str, value: str = "", hint: str = "") -> QPlainTextEdit:
        """Add a field of a few lines."""
        field = QPlainTextEdit(value)
        field.setPlaceholderText(hint)
        field.setFixedHeight(84)
        self.form.addRow(name, field)
        return field

    def missing(self) -> str:
        """What stops the window from being accepted (empty when nothing)."""
        return ""

    def _check(self) -> None:
        problem = self.missing()
        if problem:
            self.problem.show_message(problem, "problem")
        else:
            self.problem.hide()
            self.accept()


AUTHOR_HINT = "Name  or  Name <https://orcid.org/0000-0000-0000-0000>"


class AcceptDialog(FieldsDialog):
    """Accept a proposed family into your catalogue, with a name."""

    def __init__(self, proposal: Proposal, author: str, parent: QWidget | None = None):
        super().__init__(
            tr("Accept into your catalogue"),
            tr(
                "The family becomes an entry of your catalogue. Give it a name that "
                "says what it is (for example what its shape looks like); the name "
                "and the notes can be changed later, the finding cannot."
            ),
            tr("Accept"),
            parent,
        )
        self.name = self.line(
            tr("Name"), str(proposal.draft.get("name", "")), tr("a name of your own")
        )
        self.name.selectAll()
        self.author = self.line(tr("Found by"), author, AUTHOR_HINT)
        self.notes = self.text(tr("Notes"), "", tr("optional"))

    def missing(self) -> str:
        """A name and an author are needed."""
        if not self.name.text().strip():
            return tr("Give the entry a name.")
        if not self.author.text().strip():
            return tr("Say who found it.")
        return ""

    def chosen(self) -> tuple[str, Author, str]:
        """The name, the author and the notes."""
        return (
            self.name.text().strip(),
            Author.parse(self.author.text()),
            self.notes.toPlainText().strip(),
        )


class RecordDialog(FieldsDialog):
    """Record a proposed sighting in your catalogue."""

    def __init__(self, author: str, parent: QWidget | None = None) -> None:
        super().__init__(
            tr("Record the sighting"),
            tr(
                "The sighting is kept in your catalogue, beside the entry it matches; "
                "the entry itself does not change."
            ),
            tr("Record"),
            parent,
        )
        self.author = self.line(tr("Seen by"), author, AUTHOR_HINT)
        self.notes = self.text(tr("Notes"), "", tr("optional"))

    def missing(self) -> str:
        """An author is needed."""
        return "" if self.author.text().strip() else tr("Say who saw it.")

    def chosen(self) -> tuple[Author, str]:
        """The author and the notes."""
        return Author.parse(self.author.text()), self.notes.toPlainText().strip()


class ReasonDialog(FieldsDialog):
    """Ask why: to decline a proposal, or to retire an entry."""

    def __init__(
        self, title: str, words: str, accept: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(title, words, accept, parent)
        self.reason = self.text(tr("Why"), "", tr("in a few words"))

    def missing(self) -> str:
        """A reason is needed."""
        return "" if self.reason.toPlainText().strip() else tr("Say why.")

    def chosen(self) -> str:
        """The reason."""
        return self.reason.toPlainText().strip()


class EditDialog(FieldsDialog):
    """Change what a person may change of an entry: a new version, with why."""

    def __init__(self, entry: Entry, parent: QWidget | None = None) -> None:
        super().__init__(
            tr("Edit the entry"),
            tr(
                "Changing an entry keeps every earlier version. Only its name, notes, "
                "context and the address of its data can change: what was found "
                "stays as it was found."
            ),
            tr("Save a new version"),
            parent,
        )
        self.entry = entry
        self.name = self.line(tr("Name"), entry.name)
        self.context = self.line(
            tr("Context"), entry.context, tr("an hour or a condition it prefers")
        )
        self.package = self.line(
            tr("Data"),
            entry.provenance.package,
            tr("where its recordings can be had: a package's address"),
        )
        self.notes = self.text(tr("Notes"), entry.notes)
        self.reason = self.line(tr("Why"), "", tr("why it changes"))

    def changes(self) -> dict[str, str]:
        """The fields that differ from the entry's."""
        values = {
            "name": self.name.text().strip(),
            "context": self.context.text().strip(),
            "package": self.package.text().strip(),
            "notes": self.notes.toPlainText().strip(),
        }
        now = {
            "name": self.entry.name,
            "context": self.entry.context,
            "package": self.entry.provenance.package,
            "notes": self.entry.notes,
        }
        return {k: v for k, v in values.items() if v != now[k]}

    def missing(self) -> str:
        """Something must change, the name stay, and a reason be given."""
        if not self.name.text().strip():
            return tr("The entry needs a name.")
        if not self.changes():
            return tr("Nothing has changed.")
        if not self.reason.text().strip():
            return tr("Say why it changes.")
        return ""


class ShareCatalogueDialog(FieldsDialog):
    """Write a catalogue as a package anyone can read."""

    def __init__(
        self,
        catalogue: Catalogue,
        authors: list[str],
        licence: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(
            tr("Share a catalogue"),
            tr(
                "The catalogue is written as an open package: its entries as MYCELIA "
                "keeps them, plain tables anyone can read, a README, the licence, a "
                "machine description (Croissant) and a fingerprint of every file. "
                'Your catalogue leaves as "Catalogue of" its authors.'
            ),
            tr("Write the package"),
            parent,
        )
        self.form.addRow(tr("Catalogue"), label(catalogue.name))
        self.authors = self.text(
            tr("Authors"), "\n".join(authors), tr("one per line: ") + AUTHOR_HINT
        )
        self.licence = QComboBox()
        for key, chosen in LICENCES.items():
            self.licence.addItem(f"{chosen.title}: {chosen.words}", key)
        self.licence.setCurrentIndex(max(0, self.licence.findData(licence)))
        guarded(self.licence)
        self.form.addRow(tr("Licence"), self.licence)
        row = QHBoxLayout()
        self.folder = QLineEdit()
        self.folder.setPlaceholderText(tr("a new or empty folder"))
        row.addWidget(self.folder, 1)
        row.addWidget(button(tr("Choose…"), clicked=self._choose))
        holder = QWidget()
        holder.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        self.form.addRow(tr("Folder"), holder)
        self.zip = QCheckBox(tr("Also write it as one .zip file, to send"))
        self.zip.setChecked(True)
        self.form.addRow("", self.zip)

    def _choose(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, tr("Where to write it"))
        if chosen:
            self.folder.setText(chosen)

    def author_list(self) -> tuple[Author, ...]:
        """The authors written, one per line."""
        lines = self.authors.toPlainText().splitlines()
        return tuple(Author.parse(line) for line in lines if line.strip())

    def missing(self) -> str:
        """An author and a folder are needed."""
        if not self.author_list():
            return tr("Name at least one author.")
        if not self.folder.text().strip():
            return tr("Choose the folder to write it in.")
        folder = Path(self.folder.text().strip()).expanduser()
        if folder.exists() and any(folder.iterdir()):
            return tr("The folder is not empty: choose a new or empty one.")
        return ""

    def chosen(self) -> tuple[Path, tuple[Author, ...], str, bool]:
        """The folder, the authors, the licence and whether to zip."""
        return (
            Path(self.folder.text().strip()).expanduser(),
            self.author_list(),
            str(self.licence.currentData()),
            self.zip.isChecked(),
        )
