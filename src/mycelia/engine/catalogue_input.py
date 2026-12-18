# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Catalogues handed to nodes: the ``catalogue`` parameter.

A node that compares new motifs with catalogued ones declares a parameter of
type ``catalogue``, whose value is ``all`` (the user's catalogue and every
one received), ``mine``, or one catalogue's name (or, to do a discovery
again, ``copy:`` and the folder of the copies it was made with). Before the
node runs, the engine copies those catalogues (their description and
entries) into the project's cache, and the node reads the copy
(:func:`mycelia_sdk.catalogue.load_catalogues`). The copy's token, made from
the entries' content, enters the node's fingerprint: when a catalogue
changes (an entry added, renamed or retired), the result is stale.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from mycelia.core import catalogue as catalogues
from mycelia.core import fingerprint
from mycelia.core.catalogue import Catalogue, CatalogueError

ALL = "all"
COPY = "copy:"
"""A value naming a folder of catalogues as a node received them (``copy:``
and the folder): how a discovery is done again with the catalogues it was
made with, not the ones the person has now."""
COPIED = "copied.txt"
COPY_VERSION = "1"


def chosen(choice: str) -> list[Catalogue]:
    """The catalogues a parameter's value names (possibly none yet).

    Raises:
        CatalogueError: If it names a catalogue that does not exist.
    """
    choice = (choice or ALL).strip()
    if choice.startswith(COPY):
        folder = Path(choice[len(COPY) :])
        if not folder.is_dir():
            raise CatalogueError(f"there is no copy of catalogues in {folder}")
        return [
            Catalogue(part)
            for part in sorted(folder.iterdir())
            if (part / catalogues.MARKER).is_file()
        ]
    if choice == ALL:
        return catalogues.every()
    if choice == catalogues.MINE:
        own = catalogues.catalogues_folder() / catalogues.MINE
        return [Catalogue(own)] if (own / catalogues.MARKER).is_file() else []
    return [catalogues.find(choice)]


def _files(catalogue: Catalogue) -> list[Path]:
    entries = sorted((catalogue.folder / "entries").glob("*.json"))
    return [catalogue.folder / catalogues.MARKER, *entries]


def token(found: list[Catalogue]) -> str:
    """What identifies the content of these catalogues, for fingerprints."""
    parts = [f"catalogue copy {COPY_VERSION}"]
    for catalogue in found:
        parts.append(f"catalogue {catalogue.id}")
        for path in _files(catalogue):
            parts.append(
                f"{path.relative_to(catalogue.folder).as_posix()}="
                f"{fingerprint.of_file(path)}"
            )
    return fingerprint.combine(parts)


def prepare(choice: str, found: list[Catalogue], folder: Path) -> dict[str, Any]:
    """Copy the catalogues into ``folder`` (once) and say what a node receives."""
    if not (folder / COPIED).is_file():
        staging = folder.with_name(folder.name + ".staging")
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir(parents=True)
        for number, catalogue in enumerate(found):
            target = staging / f"{number:02d}"
            (target / "entries").mkdir(parents=True)
            for path in _files(catalogue):
                shutil.copy2(path, target / path.relative_to(catalogue.folder))
        (staging / COPIED).write_text(
            "\n".join(c.name for c in found) + "\n", encoding="utf-8"
        )
        if folder.exists():
            shutil.rmtree(folder)
        staging.replace(folder)
    return {
        "choice": choice,
        "catalogues": [
            {
                "id": c.id,
                "name": c.name,
                "read_only": c.read_only,
                "folder": str(folder / f"{number:02d}"),
            }
            for number, c in enumerate(found)
        ],
    }


__all__ = ["ALL", "CatalogueError", "chosen", "prepare", "token"]
