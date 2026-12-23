# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Catalogues of motifs, as nodes read them.

A ``catalogue`` parameter names catalogues of motifs: ``all`` (the user's
own and every one received), ``mine``, or one catalogue's name. The engine
copies those catalogues before the node runs and hands it
``{"choice": ..., "catalogues": [{"id", "name", "read_only", "folder"}]}``;
:func:`load_catalogues` reads them. TRIFOLA's own module
(``trifola.core.catalogue``) writes catalogues; this one only reads what a
node needs: every entry as it is now, without the retired ones.

The *method key* says how a motif was computed; two entries, or a new
family and an entry, are compared only when their keys are equal.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from trifola_sdk.problems import Problem

LEVELS = ("species", "genus", "kind")
"""How closely two organisms agree, the closest first."""


def method_key(method: dict[str, Any]) -> str:
    """One line, equal for (and only for) motifs computed the same way.

    ``method`` holds ``node``, ``version`` (major), ``compare``, ``series``
    and ``points``, as an entry's method does.
    """
    return (
        f"{method.get('node', '')}@{method.get('version', '')}|"
        f"{method.get('compare', '')}|{method.get('series', '')}|"
        f"{method.get('points', '')}"
    )


def taxon_name(taxon: dict[str, Any]) -> str:
    """``Schizophyllum commune``, ``Pleurotus sp.`` or ``fungus, not identified``."""
    genus, species = str(taxon.get("genus") or ""), str(taxon.get("species") or "")
    if genus and species:
        return f"{genus} {species}"
    if genus:
        return f"{genus} sp."
    kind = str(taxon.get("kind") or "")
    return f"{kind}, not identified" if kind else "an organism not described"


def shared_level(a: dict[str, Any], b: dict[str, Any]) -> str | None:
    """The closest level two organisms share (species, genus, kind), or ``None``."""
    kind = str(a.get("kind") or "")
    if not kind or kind != str(b.get("kind") or ""):
        return None
    genus = str(a.get("genus") or "").lower()
    if genus and genus == str(b.get("genus") or "").lower():
        species = str(a.get("species") or "").lower()
        if species and species == str(b.get("species") or "").lower():
            return "species"
        return "genus"
    return "kind"


@dataclass(frozen=True)
class CatalogueCopy:
    """A catalogue handed to a node: its entries as they are now."""

    id: str
    name: str
    read_only: bool
    entries: tuple[dict[str, Any], ...]
    """Each entry's last version, as stored; retired entries left out."""


def read_catalogue(folder: Path) -> CatalogueCopy:
    """One catalogue folder, as a node reads it."""
    try:
        document = json.loads((folder / "catalogue.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise Problem(
            f"The copy of a catalogue is damaged ({folder.name}).",
            why="The program copies the catalogues before the node runs.",
            fix="Run the patch again: the copy is made afresh.",
        ) from None
    entries = []
    for path in sorted((folder / "entries").glob("*.json")):
        stored = json.loads(path.read_text(encoding="utf-8"))
        versions = stored.get("versions") or []
        if versions and versions[-1].get("status") != "retired":
            entries.append(versions[-1])
    return CatalogueCopy(
        str(document.get("id", "")),
        str(document.get("name", folder.name)),
        bool(document.get("read_only", False)),
        tuple(entries),
    )


def load_catalogues(value: Any) -> list[CatalogueCopy]:
    """The catalogues a ``catalogue`` parameter stands for (possibly none)."""
    if not isinstance(value, dict) or "catalogues" not in value:
        raise Problem(
            "This node did not receive the catalogues it should read.",
            why="The program copies the catalogues before the node runs; here it "
            "was run without them (outside the program, or from an old patch).",
            fix="Run the patch from TRIFOLA.",
        )
    return [read_catalogue(Path(c["folder"])) for c in value["catalogues"]]
