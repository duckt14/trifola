# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Patch templates: the bundled patches that answer one question each.

A template is a bundled patch whose ``view["template"]`` is its card: the
title, theme and order it is shown with, the question it answers, what it
needs and gives, the roles it starts from, and the parameters the choices
fill (``slots``): ``session`` the session, every other slot the role chosen
for it. ``least`` gives the fewest recordings a slot's role must have, and a
``needs`` of ``environment`` asks for environmental readings.

A ``needs`` of ``campaign`` asks for a campaign instead of a session: the
nodes named in ``repeat`` (a session's loading) are copied once for each
session of the campaign, in time order, with their links.

Nothing here needs the interface: the gallery (``gui/patch/gallery.py``)
shows these, and the tests run the templates without it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from mycelia.core.project import Project
from mycelia.engine import editing
from mycelia.engine.patch import Link, Patch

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
