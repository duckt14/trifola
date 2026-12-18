# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The gallery of patch templates: choose a question, then a session.

Each template (``engine/templates.py``) is shown as a card, grouped by
theme: the question it answers, what it needs, what it gives, how many
steps and nodes. Choosing one leads to a second, short step: the session
(or, for a campaign, the campaign) to analyse and, where the template
compares channels, the role of each one, with a warning when the session
falls short of what the template needs. The patch then opens filled in and
ready to run.
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from mycelia.engine.patch import Patch
from mycelia.engine.templates import (
    THEMES,
    SessionRoles,
    Template,
    campaign_roles,
    filled,
    has_environment,
    session_roles,
    templates,
)
from mycelia.gui.widgets import Banner, Card, button, label

__all__ = [
    "THEMES",
    "SessionRoles",
    "Template",
    "TemplateGallery",
    "campaign_roles",
    "filled",
    "has_environment",
    "needs_text",
    "session_roles",
    "short_names",
    "size_text",
    "templates",
]

NEEDS = {
    "session": "a session",
    "control": "a control channel",
    "channels": "several channels of the specimen",
    "campaign": "a campaign of several sessions",
    "environment": "environmental readings",
}
"""How the gallery says what a template needs."""

SLOT_TITLES = {
    "specimen": "Specimen",
    "control": "Control",
    "instrument": "Instrument",
    "substrate": "Substrate",
}

ROLES = (
    "living specimen",
    "shorted input",
    "inert substrate",
    "killed specimen",
    "environment",
    "other",
)
"""The roles a review sheet can give a recording."""


def tr(text: str) -> str:
    """Translate a text of this module."""
    return QCoreApplication.translate("TemplateGallery", text)


def needs_text(template: Template) -> str:
    """``a session and a control channel``."""
    needs = [n for n in template.needs if not (template.campaign and n == "session")]
    parts = [tr(NEEDS.get(n, n)) for n in needs]
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + tr(" and ") + parts[-1]


def size_text(template: Template) -> str:
    """``5 steps, 12 nodes``."""
    return tr("{steps} steps, {nodes} nodes").format(
        steps=template.steps, nodes=template.nodes
    )


def short_names(names: str) -> str:
    """A campaign's names, cut after two: ``a, b and 2 more``."""
    parts = names.split(", ")
    if len(parts) <= 3:
        return names
    return ", ".join(parts[:2]) + tr(" and {n} more").format(n=len(parts) - 2)


class TemplateCard(Card):
    """One template in the gallery."""

    def __init__(self, template: Template, gallery: TemplateGallery) -> None:
        super().__init__(spacing=4)
        self.template = template
        self.body.addWidget(label(template.title, "subheading"))
        question = label(str(template.card.get("question", "")), wrap=True)
        self.body.addWidget(question)
        gives = label(
            tr("Gives: {gives}").format(gives=template.card.get("gives", "")),
            "caption",
            wrap=True,
        )
        self.body.addWidget(gives)
        needs = label(
            tr("Needs {needs}. {size}.").format(
                needs=needs_text(template), size=size_text(template)
            ),
            "faint",
            wrap=True,
        )
        self.body.addWidget(needs)
        self.body.addStretch(1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.use = button(tr("Use…"), clicked=lambda: gallery.choose(template))
        row.addWidget(self.use)
        self.body.addLayout(row)


class TemplateGallery(QDialog):
    """Choose a template, then the session it analyses."""

    def __init__(
        self,
        found: list[Template],
        sessions: list[SessionRoles],
        parent: QWidget | None = None,
        campaigns: list[SessionRoles] | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Start from a template"))
        self.sessions = sessions
        self.campaigns = campaigns or []
        self.choices = sessions
        """What the first box offers: the sessions, or the campaigns."""
        self.chosen: Template | None = None
        self.cards: list[TemplateCard] = []
        layout = QVBoxLayout(self)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages)
        self.pages.addWidget(self._gallery_page(found))
        self.pages.addWidget(self._session_page())
        self.resize(820, 640)

    # ---------------------------------------------------------- gallery --

    def _gallery_page(self, found: list[Template]) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(label(tr("Start from a template"), "title"))
        column.addWidget(
            label(
                tr(
                    "Each template answers one question, step by step: its frames "
                    "say what each step does and why. Choose one, then the "
                    "session to analyse; the patch opens ready to run, and you "
                    "can change any of it."
                ),
                "muted",
                wrap=True,
            )
        )
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        inner = QWidget()
        groups = QVBoxLayout(inner)
        groups.setContentsMargins(0, 8, 12, 8)
        groups.setSpacing(8)
        theme = None
        grid: QGridLayout | None = None
        count = 0
        for template in found:
            if template.theme != theme or grid is None:
                theme = template.theme
                groups.addWidget(label(tr(theme) if theme else tr("Other"), "heading"))
                grid = QGridLayout()
                grid.setHorizontalSpacing(10)
                grid.setVerticalSpacing(10)
                grid.setColumnStretch(0, 1)
                grid.setColumnStretch(1, 1)
                groups.addLayout(grid)
                count = 0
            card = TemplateCard(template, self)
            self.cards.append(card)
            grid.addWidget(card, count // 2, count % 2)
            count += 1
        if not found:
            groups.addWidget(label(tr("No templates are installed."), "muted"))
        groups.addStretch(1)
        scroll.setWidget(inner)
        column.addWidget(scroll, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(button(tr("Cancel"), clicked=self.reject))
        column.addLayout(row)
        return page

    # ---------------------------------------------------------- session --

    def _session_page(self) -> QWidget:
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        self.chosen_title = label("", "title")
        column.addWidget(self.chosen_title)
        self.chosen_question = label("", "muted", wrap=True)
        column.addWidget(self.chosen_question)
        column.addSpacing(8)
        self.form = QFormLayout()
        self.form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.DontWrapRows)
        self.session = QComboBox()
        self._offer(self.sessions)
        self.session.currentIndexChanged.connect(self._session_changed)
        self.form.addRow(tr("Session"), self.session)
        self.role_boxes: dict[str, QComboBox] = {}
        column.addLayout(self.form)
        self.present = label("", "caption", wrap=True)
        column.addWidget(self.present)
        self.warning = Banner()
        column.addWidget(self.warning)
        column.addStretch(1)
        row = QHBoxLayout()
        row.addWidget(button(tr("Back"), clicked=self.back))
        row.addStretch(1)
        row.addWidget(button(tr("Cancel"), clicked=self.reject))
        self.open_button = button(tr("Open the patch"), primary=True)
        self.open_button.clicked.connect(self.accept)
        row.addWidget(self.open_button)
        column.addLayout(row)
        return page

    def _offer(self, choices: list[SessionRoles]) -> None:
        self.choices = choices
        self.session.blockSignals(True)
        self.session.clear()
        for entry in choices:
            self.session.addItem(
                tr("{name} ({count} sessions)").format(
                    name=short_names(entry.name), count=len(entry.sessions)
                )
                if entry.sessions
                else entry.name
            )
        self.session.blockSignals(False)

    def choose(self, template: Template) -> None:
        """Go on to the second step for ``template``."""
        if self.chosen is None or self.chosen.campaign != template.campaign:
            self._offer(self.campaigns if template.campaign else self.sessions)
        field = self.form.labelForField(self.session)
        if field is not None:
            field.setText(tr("Campaign") if template.campaign else tr("Session"))  # type: ignore[attr-defined]
        self.chosen = template
        self.chosen_title.setText(template.title)
        self.chosen_question.setText(str(template.card.get("question", "")))
        for box in self.role_boxes.values():
            self.form.removeRow(box)
        self.role_boxes = {}
        roles: dict[str, str] = template.card.get("roles") or {}
        for slot, role in roles.items():
            box = QComboBox()
            for name in ROLES:
                box.addItem(tr(name), name)
            box.setCurrentIndex(max(0, box.findData(role)))
            box.currentIndexChanged.connect(self._session_changed)
            self.role_boxes[slot] = box
            self.form.addRow(tr(SLOT_TITLES.get(slot, slot.capitalize())), box)
        self._session_changed()
        self.pages.setCurrentIndex(1)

    def back(self) -> None:
        """Back to the cards."""
        self.pages.setCurrentIndex(0)

    def _session_changed(self) -> None:
        entry = self.current_session()
        if entry is None:
            self.present.setText(
                tr(
                    "The project has no campaign of several sessions yet: link "
                    "the sessions of one organism in Data first."
                )
                if self.chosen is not None and self.chosen.campaign
                else tr("The project has no session yet: import one in Sessions first.")
            )
            self.warning.hide()
            self.open_button.setEnabled(False)
            return
        listed = [
            tr("{count}\u00a0{role}").format(count=n, role=tr(r))
            for r, n in sorted(entry.counts.items())
        ]
        self.present.setText(
            (
                tr("In its sessions: {roles}.")
                if entry.sessions
                else tr("In this session: {roles}.")
            ).format(roles=", ".join(listed) or "—")
            + " "
            + (
                tr("With environmental readings.")
                if entry.environment
                else tr("No environmental readings.")
            )
        )
        least: dict[str, int] = (
            (self.chosen.card.get("least") or {}) if self.chosen else {}
        )
        missing = []
        for slot, role in self.roles().items():
            need = int(least.get(slot, 1))
            have = entry.counts.get(role, 0)
            if have >= need:
                continue
            title = tr(SLOT_TITLES.get(slot, slot)).lower()
            missing.append(
                f"{title} ({tr(role)})"
                if need == 1
                else tr("{title} ({role}: {need} needed, {have} found)").format(
                    title=title, role=tr(role), need=need, have=have
                )
            )
        if self.chosen and "environment" in self.chosen.needs and not entry.environment:
            missing.append(tr("environmental readings"))
        if missing:
            self.warning.show_message(
                tr(
                    "This session lacks: {missing}. The patch opens, but the "
                    "nodes that need it will stop until you choose another "
                    "session or a role it has."
                ).format(missing=", ".join(missing))
            )
        else:
            self.warning.hide()
        self.open_button.setEnabled(True)

    def current_session(self) -> SessionRoles | None:
        """The session chosen, if the project has any."""
        index = self.session.currentIndex()
        return self.choices[index] if 0 <= index < len(self.choices) else None

    def roles(self) -> dict[str, str]:
        """The role chosen for each slot."""
        return {slot: str(box.currentData()) for slot, box in self.role_boxes.items()}

    def patch(self) -> Patch | None:
        """The patch, filled in, once the dialog was accepted."""
        entry = self.current_session()
        if self.chosen is None or entry is None:
            return None
        return filled(self.chosen, entry.name, self.roles(), entry.sessions)
