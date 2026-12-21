# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""``mycelia organism``: describe what each campaign records.

``list`` shows every campaign with what its description still needs before
its recordings can be shared; ``show`` prints one description; ``set``
writes some of its fields. The same descriptions are edited in the Data
section of the interface.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from mycelia.core.organisms import (
    KIND_TITLES,
    KINDS,
    MISSING_WORDS,
    Organism,
    OrganismError,
)
from mycelia.core.project import Project, ProjectError

EXIT_OK = 0
EXIT_REFUSED = 3

FIELDS = (
    ("kind", "What it is"),
    ("scientific_name", "Scientific name"),
    ("unidentified", "Not identified yet"),
    ("description", "Description"),
    ("common_name", "Common name"),
    ("electrode_material", "Electrodes made of"),
    ("electrode_placement", "Electrodes placed"),
    ("substrate", "Substrate or medium"),
    ("origin", "Where it comes from"),
    ("conditions", "Conditions"),
    ("notes", "Notes"),
    ("updated_at", "Last changed"),
)
"""Every field, in the order it is shown, with its title."""

OPTIONS = (
    "scientific_name",
    "description",
    "common_name",
    "electrode_material",
    "electrode_placement",
    "substrate",
    "origin",
    "conditions",
    "notes",
)
"""The text fields ``set`` takes as ``--scientific-name`` and the like."""

OPTION_WORDS = {
    "scientific_name": "the scientific name, for example Schizophyllum commune",
    "description": "what it looks like, while it is not identified",
    "common_name": "its common name",
    "electrode_material": "what the electrodes are made of",
    "electrode_placement": "where the electrodes touch it",
    "substrate": "what it grows on or in",
    "origin": "where it comes from",
    "conditions": "the conditions it is kept in",
    "notes": "anything else worth knowing",
}
"""What each text field holds, for ``--help`` and the manual."""


def add_parser(commands: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    """Add ``organism`` and its actions to the command line."""
    organism = commands.add_parser(
        "organism", help="Describe what each campaign records, for sharing."
    )
    actions = organism.add_subparsers(
        dest="organism_command", metavar="action", required=True
    )
    listing = actions.add_parser(
        "list", help="Every campaign, and what its description still needs."
    )
    listing.add_argument(
        "--project", type=Path, required=True, help="the project folder"
    )
    shown = actions.add_parser("show", help="Show one campaign's description.")
    shown.add_argument("campaign", help="the campaign's name")
    shown.add_argument("--project", type=Path, required=True, help="the project folder")
    written = actions.add_parser(
        "set",
        help="Write some fields of a campaign's description.",
        description=(
            "Needed before sharing: --kind; --scientific-name (or --unidentified "
            "with --description); --electrode-material; --electrode-placement. "
            "For a control without an organism, use --kind none."
        ),
    )
    written.add_argument("campaign", help="the campaign's name")
    written.add_argument(
        "--project", type=Path, required=True, help="the project folder"
    )
    written.add_argument("--kind", choices=KINDS, help="what it is")
    identified = written.add_mutually_exclusive_group()
    identified.add_argument(
        "--unidentified",
        dest="unidentified",
        action="store_const",
        const=True,
        help="not identified yet: describe it with --description",
    )
    identified.add_argument(
        "--identified",
        dest="unidentified",
        action="store_const",
        const=False,
        help="identified: give --scientific-name",
    )
    for name in OPTIONS:
        written.add_argument(
            "--" + name.replace("_", "-"), dest=name, help=OPTION_WORDS[name]
        )


def run(arguments: argparse.Namespace) -> int:
    """Carry out ``organism list``, ``show`` or ``set``."""
    try:
        project = Project.open(arguments.project)
        if arguments.organism_command == "list":
            return _list(project)
        if arguments.organism_command == "show":
            return _show(project, arguments.campaign)
        values = {
            name: getattr(arguments, name)
            for name in ("kind", "unidentified", *OPTIONS)
            if getattr(arguments, name) is not None
        }
        if not values:
            print("mycelia organism set: nothing to write", file=sys.stderr)
            return EXIT_REFUSED
        organism = project.describe(arguments.campaign, **values)
        print(describe(organism))
    except (ProjectError, OrganismError) as problem:
        print(f"mycelia organism: {problem}", file=sys.stderr)
        return EXIT_REFUSED
    return EXIT_OK


def needs(organism: Organism) -> str:
    """``ready to share`` or ``needs: what it is, ...``."""
    missing = organism.missing()
    if not missing:
        return "ready to share"
    return "needs: " + "; ".join(MISSING_WORDS[m] for m in missing)


def _list(project: Project) -> int:
    organisms = project.organisms()
    campaigns = project.campaigns().campaigns
    if not campaigns:
        print("No campaigns yet: import a session first.")
        return EXIT_OK
    width = max(len(c.name) for c in campaigns)
    for campaign in campaigns:
        organism = organisms.get(campaign.name)
        print(f"{campaign.name:<{width}}  {organism.title():<40}  {needs(organism)}")
    return EXIT_OK


def _show(project: Project, campaign: str) -> int:
    if project.campaigns().get(campaign) is None:
        raise OrganismError(f"there is no campaign {campaign!r}")
    print(describe(project.organisms().get(campaign)))
    return EXIT_OK


def describe(organism: Organism) -> str:
    """Every field of a description, one per line, then what it needs."""
    width = max(len(title) for _, title in FIELDS)
    lines = [f"Campaign {organism.campaign}"]
    for name, title in FIELDS:
        value = getattr(organism, name)
        if name == "kind":
            value = KIND_TITLES.get(value, "")
        elif name == "unidentified":
            value = "yes" if value else "no"
        lines.append(f"  {title:<{width}}  {value or '—'}")
    lines.append("")
    text = needs(organism)
    lines.append(text[:1].upper() + text[1:] + ".")
    return "\n".join(lines)
