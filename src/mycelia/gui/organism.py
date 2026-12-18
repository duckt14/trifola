# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The window that describes what a campaign records.

What is needed to share (what it is, its name, the electrodes) comes first
and says so; what is welcome comes after, and says that too. Under every
field a grey line says what to write, with an example. The last line says,
as the user types, whether the description is ready for sharing or what it
still needs.
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from mycelia.core.organisms import KIND_TITLES, KINDS, MISSING_WORDS, Organism
from mycelia.gui.widgets import label


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("OrganismDialog", text)


ABOUT = {
    "kind": "Choose 'No organism: a control' for a shorted input, or for "
    "electrodes in the substrate without the organism.",
    "scientific_name": "Genus and species, as in a field guide: Schizophyllum "
    "commune. If you know only the genus, write it with sp.: Pleurotus sp.",
    "description": "What it looks like and where it grows: enough for someone "
    "else to recognise it, until it is identified.",
    "common_name": "The name it goes by: split gill, oyster mushroom.",
    "electrode_material": "Stainless-steel needles, silver wire, Ag/AgCl "
    "disc electrodes with gel…",
    "electrode_placement": "Which part they touch, how far apart, how deep, how "
    "they are held. For a control, what the input is: shorted at the "
    "connector; electrodes in the substrate, 2 cm apart.",
    "substrate": "What it grows on or in: dead sumac wood, potting soil, agar.",
    "origin": "Collected in a wood, grown from a kit, bought at a nursery.",
    "conditions": "Indoors or outdoors, light, watering, temperature.",
    "notes": "Anything that helps to understand the recordings. Notes are "
    "shared too: leave out what is private.",
}
"""What to write in each field, shown in grey under it."""


class OrganismDialog(QDialog):
    """Write or change the description of one campaign's organism."""

    def __init__(self, organism: Organism, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.organism = organism
        self.setWindowTitle(tr("Describe the organism"))
        self.resize(620, 720)
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        inner = QWidget()
        column = QVBoxLayout(inner)
        column.setContentsMargins(4, 4, 16, 4)
        column.addWidget(label(organism.campaign, "title"))
        column.addWidget(
            label(
                tr(
                    "This description goes with the recordings of this campaign "
                    "whenever you share them, so that whoever receives them knows "
                    "what was recorded. What is needed comes first; the rest is "
                    "welcome but never required."
                ),
                "muted",
                wrap=True,
            )
        )

        column.addWidget(label(tr("What it is · needed"), "heading"))
        form = self.what = self._form(column)
        self.kind = QComboBox()
        self.kind.addItem(tr("Choose…"), "")
        for kind in KINDS:
            self.kind.addItem(tr(KIND_TITLES[kind]), kind)
        self.kind.setCurrentIndex(max(0, self.kind.findData(organism.kind)))
        self._row(form, tr("What it is"), self.kind, "kind")
        self.scientific_name = QLineEdit(organism.scientific_name)
        self.scientific_name.setPlaceholderText("Schizophyllum commune")
        self.name_row = self._row(
            form, tr("Scientific name"), self.scientific_name, "scientific_name"
        )
        self.unidentified = QCheckBox(tr("Not identified yet"))
        self.unidentified.setChecked(organism.unidentified)
        form.addRow("", self.unidentified)
        self.description = QPlainTextEdit(organism.description)
        self.description.setFixedHeight(64)
        self.description_row = self._row(
            form, tr("Description"), self.description, "description"
        )
        self.common_name = QLineEdit(organism.common_name)
        self._row(form, tr("Common name"), self.common_name, "common_name")

        column.addWidget(label(tr("The electrodes · needed"), "heading"))
        form = self._form(column)
        self.electrode_material = QLineEdit(organism.electrode_material)
        self._row(form, tr("Made of"), self.electrode_material, "electrode_material")
        self.electrode_placement = QPlainTextEdit(organism.electrode_placement)
        self.electrode_placement.setFixedHeight(64)
        self._row(
            form, tr("Where and how"), self.electrode_placement, "electrode_placement"
        )

        column.addWidget(label(tr("Welcome, not required"), "heading"))
        form = self._form(column)
        self.substrate = QLineEdit(organism.substrate)
        self._row(form, tr("Substrate or medium"), self.substrate, "substrate")
        self.origin = QLineEdit(organism.origin)
        self._row(form, tr("Where it comes from"), self.origin, "origin")
        self.conditions = QPlainTextEdit(organism.conditions)
        self.conditions.setFixedHeight(56)
        self._row(form, tr("Conditions"), self.conditions, "conditions")
        self.notes = QPlainTextEdit(organism.notes)
        self.notes.setFixedHeight(56)
        self._row(form, tr("Notes"), self.notes, "notes")
        column.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

        self.state = label("", wrap=True)
        self.state.setObjectName("subheading")
        outer.addWidget(self.state)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)

        self.kind.currentIndexChanged.connect(self._changed)
        self.unidentified.toggled.connect(self._changed)
        for edit in (self.scientific_name, self.electrode_material):
            edit.textChanged.connect(self._changed)
        for text in (self.description, self.electrode_placement):
            text.textChanged.connect(self._changed)
        self._changed()

    @staticmethod
    def _form(column: QVBoxLayout) -> QFormLayout:
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        column.addLayout(form)
        return form

    @staticmethod
    def _row(form: QFormLayout, title: str, field: QWidget, name: str) -> QWidget:
        """A field with its grey line of advice under it, as one row."""
        holder = QWidget()
        box = QVBoxLayout(holder)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        box.addWidget(field)
        about = label(tr(ABOUT[name]), "caption", wrap=True)
        about.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        box.addWidget(about)
        form.addRow(QLabel(title), holder)
        return holder

    def values(self) -> dict[str, object]:
        """What the window holds, field by field."""
        return {
            "kind": str(self.kind.currentData() or ""),
            "scientific_name": self.scientific_name.text().strip(),
            "unidentified": self.unidentified.isChecked(),
            "description": self.description.toPlainText().strip(),
            "common_name": self.common_name.text().strip(),
            "electrode_material": self.electrode_material.text().strip(),
            "electrode_placement": self.electrode_placement.toPlainText().strip(),
            "substrate": self.substrate.text().strip(),
            "origin": self.origin.text().strip(),
            "conditions": self.conditions.toPlainText().strip(),
            "notes": self.notes.toPlainText().strip(),
        }

    def result_organism(self) -> Organism:
        """The description as written in the window (not yet saved)."""
        return self.organism.changed(**self.values())

    def _changed(self) -> None:
        control = self.kind.currentData() == "none"
        unknown = self.unidentified.isChecked()
        self.name_row.setEnabled(not control and not unknown)
        self.unidentified.setEnabled(not control)
        self.what.setRowVisible(self.description_row, unknown and not control)
        missing = self.result_organism().missing()
        if missing:
            self.state.setText(
                tr("Still needed to share: {what}.").format(
                    what="; ".join(tr(MISSING_WORDS[m]) for m in missing)
                )
            )
        else:
            self.state.setText(tr("Ready to share."))
