"""The gallery of patch templates: choose a question, then a session.

Each bundled patch that carries a card in ``view["template"]`` is shown as a
card, grouped by theme: the question it answers, what it needs, what it
gives, how many steps and nodes. Choosing one leads to a second, short step:
the session to analyse and, where the template compares channels, the role
of each one, with a warning when the session has no channel of that role.
The patch then opens filled in and ready to run.

The card's ``slots`` say which parameters the choices fill: ``session`` the
session, every other slot the role chosen for it. ``least`` gives the fewest
recordings a slot's role must have, and a ``needs`` of ``environment`` asks
for environmental readings: the gallery warns when the session falls short.

A ``needs`` of ``campaign`` asks for a campaign instead of a session: the
nodes named in ``repeat`` (a session's loading) are copied once for each
session of the campaign, in time order, with their links.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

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

from mycelia.core.project import Project
from mycelia.engine import editing
from mycelia.engine.patch import Link, Patch
from mycelia.gui.widgets import Banner, Card, button, label

THEMES = (
    "The recording",
    "Events",
    "Surroundings",
    "Rhythms",
    "States",
    "Motifs",
    "Long campaigns",
)
"""The order of the gallery's groups; a theme not listed comes after them."""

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


@dataclass(frozen=True)
class Template:
    """A bundled patch with a card: what the gallery shows of it."""

    name: str
    path: Path
    card: dict[str, Any]
    steps: int
    nodes: int

    @property
    def title(self) -> str:
        """The card's title, or the patch's name."""
        return str(self.card.get("title") or self.name)

    @property
    def theme(self) -> str:
        """The group the card goes in."""
        return str(self.card.get("theme") or "")

    @property
    def needs(self) -> list[str]:
        """What the template needs: always a session, perhaps more."""
        return list(self.card.get("needs") or ["session"])

    @property
    def campaign(self) -> bool:
        """Whether the template joins the sessions of a campaign."""
        return "campaign" in self.needs

    def needs_text(self) -> str:
        """``a session and a control channel``."""
        needs = [n for n in self.needs if not (self.campaign and n == "session")]
        parts = [tr(NEEDS.get(n, n)) for n in needs]
        if len(parts) <= 1:
            return "".join(parts)
        return ", ".join(parts[:-1]) + tr(" and ") + parts[-1]

    def size_text(self) -> str:
        """``5 steps, 12 nodes``."""
        return tr("{steps} steps, {nodes} nodes").format(
            steps=self.steps, nodes=self.nodes
        )


def templates(bundled: dict[str, Path]) -> list[Template]:
    """The bundled patches that are templates, in the gallery's order."""
    found = []
    for name, path in bundled.items():
        try:
            document = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        view = document.get("view") or {}
        card = view.get("template")
        if not isinstance(card, dict):
            continue
        found.append(
            Template(
                name,
                path,
                card,
                steps=len(view.get("frames") or []),
                nodes=len(document.get("nodes") or []),
            )
        )

    def place(t: Template) -> tuple[int, int, str]:
        theme = THEMES.index(t.theme) if t.theme in THEMES else len(THEMES)
        return theme, int(t.card.get("order", 0)), t.title

    return sorted(found, key=place)


@dataclass
class SessionRoles:
    """The roles present in a session, with how many recordings have each."""

    name: str
    counts: dict[str, int] = field(default_factory=dict)
    environment: bool = False
    sessions: tuple[str, ...] = ()
    """For a campaign, its sessions in time order (empty for a session)."""


def session_roles(project: Project) -> list[SessionRoles]:
    """Every session of the project, with the roles its sheets give."""
    found = []
    for entry in project.sessions():
        name = str(entry.get("name", ""))
        if not name:
            continue
        counts: dict[str, int] = {}
        for node in sorted(int(n) for n in entry.get("recordings", {})):
            sheet = project.sheet(name, node)
            role = "other"
            if sheet is not None and "role" in sheet.current.fields:
                role = str(sheet.current.fields["role"].value)
            counts[role] = counts.get(role, 0) + 1
        found.append(SessionRoles(name, counts, has_environment(entry)))
    return found


def campaign_roles(
    project: Project, sessions: list[SessionRoles]
) -> list[SessionRoles]:
    """Every campaign of more than one session, with the roles of them all.

    Campaigns through the same sessions (the electrodes of one organism, or
    organisms recorded together) are offered once, under all their names:
    the template joins whole sessions.
    """
    known = {s.name: s for s in sessions}
    found: list[SessionRoles] = []
    for campaign in project.campaigns().campaigns:
        names: list[str] = []
        for member in sorted(campaign.members, key=lambda m: m.start_t):
            if member.session not in names:
                names.append(member.session)
        if len(names) < 2:
            continue
        counts: dict[str, int] = {}
        for name in names:
            for role, n in known.get(name, SessionRoles(name)).counts.items():
                counts[role] = max(counts.get(role, 0), n)
        same = next((f for f in found if f.sessions == tuple(names)), None)
        if same is not None:  # electrodes followed through the same sessions
            same.name = f"{same.name}, {campaign.name}"
            continue
        found.append(
            SessionRoles(
                campaign.name,
                counts,
                all(known.get(n, SessionRoles(n)).environment for n in names),
                tuple(names),
            )
        )
    for entry in found:
        parts = entry.name.split(", ")
        if len(parts) > 3:
            entry.name = ", ".join(parts[:2]) + tr(" and {n} more").format(
                n=len(parts) - 2
            )
    return found


def has_environment(entry: dict[str, Any]) -> bool:
    """Whether a session was imported with environmental readings."""
    if entry.get("environment"):
        return True  # read by an input structure, or the station's
    return any(Path(name).name == "ambiente.csv" for name in entry.get("files", {}))


def filled(
    template: Template,
    session: str,
    roles: dict[str, str],
    sessions: tuple[str, ...] = (),
) -> Patch:
    """The template's patch with the choices written into its slots.

    ``sessions``, for a campaign, are its sessions: the first is ``session``,
    and the template's ``repeat`` nodes are copied for each of the others.
    """
    patch = Patch.load(template.path)
    if sessions:
        patch = repeated(patch, template.card, sessions)
        session = sessions[0]
    slots: dict[str, list[list[str]]] = template.card.get("slots") or {}
    for slot, places in slots.items():
        value = session if slot == "session" else roles.get(slot)
        if value is None:
            continue
        for key, param in places:
            patch = patch.with_params(key, **{param: value})
    return patch


ROW_STEP = 150.0
"""How far below each other the copies of a session's loading are put."""


def repeated(patch: Patch, card: dict[str, Any], sessions: tuple[str, ...]) -> Patch:
    """The ``repeat`` nodes once for each session, each loading its own."""
    keys: list[str] = list(card.get("repeat") or [])
    originals = {n.key: n for n in patch.nodes if n.key in keys}
    nodes = list(patch.nodes)
    links = list(patch.links)
    for k, session in enumerate(sessions[1:], start=2):
        for key, node in originals.items():
            x, y = node.position
            params = {**node.params, "session": session}
            nodes.append(
                replace(
                    node,
                    key=f"{key}_{k}",
                    params=params,
                    position=(x, y + ROW_STEP * (k - 1)),
                )
            )
        for link in patch.links:
            if link.source in originals and link.target not in originals:
                links.append(
                    Link(
                        f"{link.source}_{k}",
                        link.source_pin,
                        link.target,
                        link.target_pin,
                    )
                )
    grown = replace(patch, nodes=tuple(nodes), links=tuple(links))
    lowest = max((n.position[1] for n in nodes), default=0.0) + ROW_STEP
    shown = editing.frames(grown)
    bottom = max((f.rect[1] + f.rect[3] for f in shown), default=lowest)
    extra = max(0.0, lowest - bottom)  # frames grow only if the copies need it
    for frame in shown:
        x, y, w, h = frame.rect
        grown = editing.change_frame(grown, frame.id, rect=(x, y, w, h + extra))
    return grown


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
                needs=template.needs_text(), size=template.size_text()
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
                    name=entry.name, count=len(entry.sessions)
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
