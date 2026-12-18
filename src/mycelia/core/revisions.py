# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Revision numbers of the file formats MYCELIA reads and writes.

Every format MYCELIA touches carries a revision of the form ``major.minor``
and follows the rule of the USNEA session format (FORMATO_DATI.md, section 2):

* a **minor** increase only adds things -- new columns, keys, files or flag
  bits -- so a reader must ignore what it does not know and keep working;
* a **major** increase changes a meaning or removes something, so a reader
  must refuse a major it does not know rather than misread it.

This module is the single place where those rules are written down. A file
from the future is never guessed at: it is either readable by the rule above
or refused with a message that says why.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

_PATTERN = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)$")


class RevisionError(ValueError):
    """A revision string that does not have the form ``major.minor``."""


@dataclass(frozen=True, order=True, slots=True)
class Revision:
    """A format revision, ``major.minor``.

    Revisions compare numerically, so ``1.10`` is newer than ``1.9``.

    Attributes:
        major: Changes when a meaning changes or something is removed.
        minor: Changes when something is only added.
    """

    major: int
    minor: int

    def __post_init__(self) -> None:
        if self.major < 0 or self.minor < 0:
            raise RevisionError(
                f"revision numbers cannot be negative: {self.major}.{self.minor}"
            )

    @classmethod
    def parse(cls, text: str) -> Revision:
        """Read a revision written as ``"major.minor"``.

        Args:
            text: The revision as it appears in a file, for example ``"1.0"``.

        Returns:
            The parsed revision.

        Raises:
            RevisionError: If the text is not two non-negative integers
                separated by a dot, without leading zeros or spaces.
        """
        match = _PATTERN.match(text)
        if match is None:
            raise RevisionError(f"not a revision of the form 'major.minor': {text!r}")
        return cls(int(match.group(1)), int(match.group(2)))

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}"


class Readability(StrEnum):
    """How a reader that knows one revision stands towards a file's revision."""

    SAME = "same"
    """Exactly the revision the reader was written for."""

    OLDER_MINOR = "older minor"
    """An earlier minor revision: everything in it is known."""

    NEWER_MINOR = "newer minor"
    """A later minor revision: readable, unknown additions are ignored."""

    UNKNOWN_MAJOR = "unknown major"
    """A different major revision: must be refused."""


def readability(found: Revision, known: Revision) -> Readability:
    """Decide whether a file can be read, by the rule of the formats.

    Args:
        found: The revision written in the file.
        known: The newest revision this reader was written for.

    Returns:
        Where the file stands. Only :attr:`Readability.UNKNOWN_MAJOR` means
        the file must not be read.
    """
    if found.major != known.major:
        return Readability.UNKNOWN_MAJOR
    if found.minor == known.minor:
        return Readability.SAME
    if found.minor < known.minor:
        return Readability.OLDER_MINOR
    return Readability.NEWER_MINOR


def is_readable(found: Revision, known: Revision) -> bool:
    """Return whether a file of revision ``found`` may be read at all."""
    return readability(found, known) is not Readability.UNKNOWN_MAJOR


# ---------------------------------------------------------------- formats --
# The newest revision of each format this build of MYCELIA was written for.
# Raising a minor here is a change to MYCELIA; raising a major needs a new
# reader and, for MYCELIA's own files, a migration with its test.

USNEA_SESSION = Revision(1, 2)
"""The USNEA session format (``"formato": "usnea-sessione"``), read only."""

PROJECT = Revision(1, 0)
"""MYCELIA's ``project.json``."""

PATCH = Revision(1, 2)
"""A MYCELIA patch file.

1.1 adds a node's ``comment`` (a short line shown above it) and notes in
the ``view`` (``view["notes"]``); 1.2 adds routers and viewers, nodes that
compute nothing (``mycelia.patch.router``, ``mycelia.patch.viewer``). None
of these changes what the patch computes."""

PRESET = Revision(1, 0)
"""A MYCELIA preset file."""

REVIEW = Revision(1, 0)
"""A MYCELIA review sheet (*scheda di verifica*)."""

CAMPAIGN = Revision(1, 0)
"""MYCELIA's ``campaigns.json``."""

ORGANISMS = Revision(1, 0)
"""MYCELIA's ``organisms.json``: what each campaign records."""

CATALOGUE = Revision(1, 0)
"""A catalogue of motifs: ``catalogue.json``, its entries and sightings."""

DISCOVERY = Revision(1, 1)
"""A discovery package and a project's record of its versions.

1.1 adds each node's ``references`` in ``method/run.json`` and the works
they cite, in ``method/nodes/references.json`` (CSL-JSON)."""

PACKAGE = Revision(1, 0)
"""An open package's ``mycelia-package.json`` (``docs/SHARING.md``)."""

SESSIONS = Revision(1, 1)
"""MYCELIA's ``sessions.json``: the sessions a project links to.

1.1 adds ``importer`` and, for a session read with an input structure, the
whole ``structure``; an entry without ``importer`` is a USNEA session."""

IMPORT = Revision(1, 0)
"""MYCELIA's import record: notices and checks of one session's import."""

STRUCTURE = Revision(1, 0)
"""An input structure: how to read a folder of CSV files as a session."""

KNOWN: dict[str, Revision] = {
    "usnea-sessione": USNEA_SESSION,
    "mycelia-project": PROJECT,
    "mycelia-patch": PATCH,
    "mycelia-preset": PRESET,
    "mycelia-review": REVIEW,
    "mycelia-campaigns": CAMPAIGN,
    "mycelia-organisms": ORGANISMS,
    "mycelia-package": PACKAGE,
    "mycelia-catalogue": CATALOGUE,
    "mycelia-discovery": DISCOVERY,
    "mycelia-discovery-ledger": DISCOVERY,
    "mycelia-catalogue-entry": CATALOGUE,
    "mycelia-catalogue-sightings": CATALOGUE,
    "mycelia-catalogue-reproductions": CATALOGUE,
    "mycelia-sessions": SESSIONS,
    "mycelia-import": IMPORT,
    "mycelia-input-structure": STRUCTURE,
}
"""Every format by the name written in its ``format`` (or ``formato``) key."""
