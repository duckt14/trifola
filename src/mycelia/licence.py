# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""MYCELIA's licence, and the licences of what it is built on.

MYCELIA is free software under the GNU General Public License, version 3 or
any later version. The GPL asks an interactive program to show its notice
(copyright, no warranty, where to read the licence): the interface shows it
in *About MYCELIA*, the command line in ``mycelia info`` and ``--version``.
The words live here, once, so that both say the same.
"""

from __future__ import annotations

import importlib.metadata
from dataclasses import dataclass
from pathlib import Path

COPYRIGHT = "Copyright © 2026 Enrico Turletti"
LICENCE = "GPL-3.0-or-later"
LICENCE_NAME = "GNU General Public License, version 3 or any later version"
LICENCE_URL = "https://www.gnu.org/licenses/gpl-3.0.html"
SOURCE_URL = "https://github.com/duckt14/mycelia"
SITE_URL = "https://duckt14.github.io/mycelia/"

NOTICE = (
    "MYCELIA is free software: you can redistribute it and/or modify it under "
    "the terms of the GNU General Public License as published by the Free "
    "Software Foundation, either version 3 of the License, or (at your "
    "option) any later version."
)
WARRANTY = (
    "MYCELIA is distributed in the hope that it will be useful, but WITHOUT "
    "ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or "
    "FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License for "
    "more details."
)


@dataclass(frozen=True)
class Component:
    """A work MYCELIA is built on, and the licence it comes under."""

    name: str
    licence: str
    distribution: str = ""
    """The installed distribution its version is read from; empty when it
    travels inside MYCELIA itself."""
    note: str = ""


COMPONENTS: tuple[Component, ...] = (
    Component("Qt, through PySide6", "LGPL-3.0-only", "PySide6"),
    Component("NumPy", "BSD-3-Clause", "numpy"),
    Component("SciPy", "BSD-3-Clause", "scipy"),
    Component("pandas", "BSD-3-Clause", "pandas"),
    Component("Apache Arrow (pyarrow)", "Apache-2.0", "pyarrow"),
    Component("Matplotlib", "PSF-based Matplotlib licence", "matplotlib"),
    Component("pyqtgraph", "MIT", "pyqtgraph"),
    Component("Pydantic", "MIT", "pydantic"),
    Component("markdown-it-py", "MIT", "markdown-it-py"),
    Component(
        "Inter typeface",
        "OFL-1.1",
        note="© 2016 The Inter Project Authors; carried with the interface",
    ),
)
"""The direct dependencies of the program and its interface; each one's own
dependencies come under licences compatible with the GPL as well."""


def version_of(distribution: str) -> str:
    """The installed version of a distribution, or an empty string."""
    if not distribution:
        return ""
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return ""


def licence_file() -> Path | None:
    """The full text of the licence as installed with MYCELIA, if found.

    A wheel carries it in its metadata (``licenses/LICENSE``); a checkout
    of the source has it at the top of the repository.
    """
    try:
        files = importlib.metadata.distribution("mycelia").files or []
    except importlib.metadata.PackageNotFoundError:
        files = []
    for file in files:
        if file.name == "LICENSE":
            located = Path(str(file.locate()))
            if located.is_file():
                return located
    checkout = Path(__file__).resolve().parents[2] / "LICENSE"
    return checkout if checkout.is_file() else None


def short_notice(version: str) -> str:
    """The notice for the command line, in the words of the GPL."""
    return "\n".join(
        [
            f"MYCELIA {version}",
            COPYRIGHT,
            f"Licence: {LICENCE} ({LICENCE_NAME}), <{LICENCE_URL}>.",
            "This is free software: you are free to change and redistribute it.",
            "There is NO WARRANTY, to the extent permitted by law.",
            f"Source code: <{SOURCE_URL}>",
        ]
    )
