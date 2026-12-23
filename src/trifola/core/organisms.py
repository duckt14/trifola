# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Organisms: what each campaign records, described once for every export.

A campaign follows one organism (or one control) across sessions. Its
description says what the organism is, how the electrodes touch it and,
if the user wants, where it comes from and how it lives. It is written
once, in the project, and goes with the recordings whenever they are
shared: someone who receives them should not have to guess what was
recorded.

What is needed to share, and what is only welcome:

* **What it is** (needed): the kind (a fungus, a plant, ... or no
  organism, for a control) and, for an organism, its scientific name, or
  the words *not identified yet* with a description.
* **The electrodes** (needed): what they are made of, and where and how
  they touch the organism (or, for a control, what the input is).
* The common name, the substrate or medium, where the organism comes from,
  the conditions it lives in, and notes: welcome, never required.

On disk: ``organisms.json``, ``"format": "trifola-organisms"``, one entry
per campaign, keyed by the campaign's name.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trifola.core import revisions
from trifola.core.revisions import Revision

FORMAT_NAME = "trifola-organisms"

KINDS = (
    "fungus",
    "plant",
    "lichen",
    "protist",
    "bacterium",
    "animal",
    "other",
    "none",
)
"""What a campaign records. ``protist`` covers slime moulds; ``none`` is a
control without an organism (a shorted input, electrodes in the substrate)."""

KIND_TITLES = {
    "fungus": "Fungus",
    "plant": "Plant",
    "lichen": "Lichen",
    "protist": "Slime mould or other protist",
    "bacterium": "Bacterium",
    "animal": "Animal",
    "other": "Another organism",
    "none": "No organism: a control",
}
"""How each kind is named to the user."""

NEEDED = ("kind", "name", "electrode_material", "electrode_placement")
"""What must be written before the campaign's recordings can be shared.
``name`` stands for the scientific name or, if not identified yet, the
description."""

WELCOME = ("common_name", "substrate", "origin", "conditions", "notes")
"""What is welcome but never required."""


class OrganismError(ValueError):
    """An organisms file that cannot be read, or an invalid description."""


@dataclass(frozen=True)
class Organism:
    """The description of what one campaign records."""

    campaign: str
    kind: str = ""
    scientific_name: str = ""
    unidentified: bool = False
    """True while the organism is not identified: ``description`` says what
    it looks like instead of a scientific name."""
    description: str = ""
    common_name: str = ""
    electrode_material: str = ""
    electrode_placement: str = ""
    substrate: str = ""
    origin: str = ""
    conditions: str = ""
    notes: str = ""
    updated_at: str = ""

    def __post_init__(self) -> None:
        if self.kind and self.kind not in KINDS:
            raise OrganismError(
                f"unknown kind {self.kind!r}; the kinds are {', '.join(KINDS)}"
            )

    @property
    def is_control(self) -> bool:
        """Whether the campaign records no organism."""
        return self.kind == "none"

    def missing(self) -> tuple[str, ...]:
        """What is still needed before sharing, in :data:`NEEDED` order."""
        absent = []
        if not self.kind:
            absent.append("kind")
        if not self.is_control:
            named = (
                self.description.strip()
                if self.unidentified
                else self.scientific_name.strip()
            )
            if not named:
                absent.append("name")
        if not self.electrode_material.strip():
            absent.append("electrode_material")
        if not self.electrode_placement.strip():
            absent.append("electrode_placement")
        return tuple(absent)

    @property
    def complete(self) -> bool:
        """Whether everything needed is written."""
        return not self.missing()

    def title(self) -> str:
        """``Schizophyllum commune (fungus)``, as a person would say it."""
        kind = KIND_TITLES.get(self.kind, "").lower()
        if self.is_control:
            return KIND_TITLES["none"]
        if self.unidentified:
            name = "not identified yet"
        else:
            name = self.scientific_name.strip() or "no name yet"
        return f"{name} ({kind})" if kind else name

    def changed(self, **values: Any) -> Organism:
        """A copy with some fields changed, dated now."""
        known = {f.name for f in fields(self)} - {"campaign", "updated_at"}
        unknown = set(values) - known
        if unknown:
            raise OrganismError(
                f"unknown field(s) {', '.join(sorted(unknown))}; the fields are "
                f"{', '.join(sorted(known))}"
            )
        cleaned: dict[str, Any] = {
            k: (v.strip() if isinstance(v, str) else v) for k, v in values.items()
        }
        cleaned["updated_at"] = _now()
        return replace(self, **cleaned)


MISSING_WORDS = {
    "kind": "what it is",
    "name": "the scientific name (or a description, if not identified yet)",
    "electrode_material": "what the electrodes are made of",
    "electrode_placement": "where the electrodes touch it",
}
"""How a missing field is named to the user."""


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


@dataclass(frozen=True)
class Organisms:
    """Every description of a project, by campaign."""

    entries: tuple[Organism, ...] = field(default_factory=tuple)

    def get(self, campaign: str) -> Organism:
        """The description of a campaign (empty if none was written)."""
        return next(
            (o for o in self.entries if o.campaign == campaign), Organism(campaign)
        )

    def has(self, campaign: str) -> bool:
        """Whether a description was written for a campaign."""
        return any(o.campaign == campaign for o in self.entries)

    def put(self, organism: Organism) -> Organisms:
        """The descriptions with this one written (replacing the old one)."""
        others = tuple(o for o in self.entries if o.campaign != organism.campaign)
        return replace(
            self,
            entries=tuple(sorted((*others, organism), key=lambda o: o.campaign)),
        )

    def renamed(self, old: str, new: str) -> Organisms:
        """The descriptions after a campaign was renamed."""
        if not self.has(old):
            return self
        moved = replace(self.get(old), campaign=new)
        rest = Organisms(tuple(o for o in self.entries if o.campaign != old))
        return rest.put(moved)

    # --------------------------------------------------------------- disk --

    def to_json(self) -> dict[str, Any]:
        """The descriptions as a JSON-serialisable mapping."""
        return {
            "format": FORMAT_NAME,
            "revision": str(revisions.ORGANISMS),
            "organisms": [asdict(o) for o in self.entries],
        }

    @classmethod
    def from_json(cls, document: dict[str, Any]) -> Organisms:
        """Read what :meth:`to_json` wrote, by the rule of revisions."""
        if document.get("format") != FORMAT_NAME:
            raise OrganismError(
                f"not an organisms file: format {document.get('format')!r}"
            )
        found = Revision.parse(str(document.get("revision")))
        if not revisions.is_readable(found, revisions.ORGANISMS):
            raise OrganismError(
                f"organisms revision {found} cannot be read by this build"
            )
        known = {f.name for f in fields(Organism)}
        try:
            return cls(
                tuple(
                    Organism(**{k: v for k, v in entry.items() if k in known})
                    for entry in document["organisms"]
                )
            )
        except (KeyError, TypeError) as problem:
            raise OrganismError(f"malformed organisms file: {problem}") from None

    def save(self, path: Path) -> None:
        """Write atomically."""
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(self.to_json(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)

    @classmethod
    def load(cls, path: Path) -> Organisms:
        """Read from disk; a missing file holds no description yet."""
        if not path.is_file():
            return cls()
        try:
            return cls.from_json(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError) as problem:
            raise OrganismError(f"cannot read {path}: {problem}") from None
