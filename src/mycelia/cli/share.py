# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""``mycelia share``: write an open package anyone can read, and check one.

``texts`` lists every name and note that would leave, each with the key a
replacement takes; ``create`` writes the package (refusing, in words, while
something is missing); ``verify`` checks a package's files against their
SHA-256. ``docs/SHARING.md`` describes the package; the Data section's
guided window does the same as ``create``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from mycelia.core.project import Project, ProjectError
from mycelia.engine import sharing
from mycelia.engine.sharing import (
    LICENCES,
    PLACE_LEVELS,
    PLACE_WORDS,
    Author,
    Place,
    SharePlan,
    SharingError,
)

EXIT_OK = 0
EXIT_CHANGED = 1
EXIT_REFUSED = 3


def add_parser(commands: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    """Add ``share`` and its actions to the command line."""
    share = commands.add_parser(
        "share",
        help="Write an open package of recordings anyone can read, or check one.",
    )
    actions = share.add_subparsers(
        dest="share_command", metavar="action", required=True
    )
    texts = actions.add_parser(
        "texts",
        help="List every name and note that would leave, with its key.",
        description=(
            "Every name (sessions, organisms, electrode positions) and note "
            "(descriptions, review notes and reasons, windows' reasons) that "
            "would leave with the package. To change or remove some, write a "
            "JSON file {key: new text} (an empty text removes a note, and gives a "
            "neutral name to a name) and pass it to create with --texts. "
            "--template writes that file with every text as it is."
        ),
    )
    texts.add_argument("--project", type=Path, required=True, help="the project folder")
    texts.add_argument("--session", action="append", default=[], help="only these")
    texts.add_argument("--template", type=Path, help="write the texts as a JSON file")

    create = actions.add_parser(
        "create",
        help="Write an open package.",
        description=(
            "Write the recordings of a project as an open package: signals in "
            "microvolts, tables, a Croissant 1.1 description, a README and a "
            "SHA-256 for every file. Every organism must be described first "
            "(mycelia organism). The place is not shared unless --place says so."
        ),
    )
    create.add_argument(
        "--project", type=Path, required=True, help="the project folder"
    )
    create.add_argument("--out", type=Path, required=True, help="a new or empty folder")
    create.add_argument("--title", required=True, help="the package's title")
    create.add_argument(
        "--author",
        action="append",
        default=[],
        required=True,
        help='"Name" or "Name <https://orcid.org/...>"; repeat for several',
    )
    create.add_argument(
        "--licence",
        choices=list(LICENCES),
        default="cc-by-4.0",
        help="cc-by-4.0: users must credit you (default); cc0-1.0: no condition",
    )
    create.add_argument("--session", action="append", default=[], help="only these")
    create.add_argument(
        "--description", default="", help="what the package holds, in a few sentences"
    )
    create.add_argument(
        "--keyword", action="append", default=[], help="a keyword (repeat for several)"
    )
    create.add_argument(
        "--place",
        choices=PLACE_LEVELS,
        default="none",
        help="how precisely to share the place: "
        + "; ".join(f"{k}: {v}" for k, v in PLACE_WORDS.items()),
    )
    create.add_argument("--place-name", default="", help="the place in words")
    create.add_argument("--latitude", type=float, help="in decimal degrees")
    create.add_argument("--longitude", type=float, help="in decimal degrees")
    create.add_argument("--texts", type=Path, help="replacements, as from texts")
    create.add_argument(
        "--format",
        choices=("csv", "parquet", "both"),
        default="csv",
        help="how to write the signals (default csv, which opens anywhere)",
    )
    create.add_argument(
        "--with-originals",
        action="store_true",
        help="add the original files and the input structure, as they are",
    )
    create.add_argument("--url", default="", help="where it will be published")
    create.add_argument("--zip", action="store_true", help="also write a .zip of it")

    verify = actions.add_parser(
        "verify", help="Check a package's files against their SHA-256."
    )
    verify.add_argument("package", type=Path, help="the package's folder")


def run(arguments: argparse.Namespace) -> int:
    """Carry out ``share texts``, ``create`` or ``verify``."""
    try:
        if arguments.share_command == "verify":
            check = sharing.verify_package(arguments.package)
            said = sharing.describe(check)
            print(said[:1].upper() + said[1:] + ".")
            return EXIT_OK if check.ok else EXIT_CHANGED
        project = Project.open(arguments.project)
        if arguments.share_command == "texts":
            return _texts(project, arguments)
        return _create(project, arguments)
    except (ProjectError, SharingError, OSError, ValueError) as problem:
        print(f"mycelia share: {problem}", file=sys.stderr)
        return EXIT_REFUSED


def _texts(project: Project, arguments: argparse.Namespace) -> int:
    plan = SharePlan(title="", authors=(), sessions=tuple(arguments.session))
    found = sharing.shared_texts(project, plan)
    for text in found:
        print(f"{text.key}\n    {text.where}: {text.text}")
    if arguments.template is not None:
        arguments.template.write_text(
            json.dumps({t.key: t.text for t in found}, indent=2, ensure_ascii=False)
            + "\n",
            encoding="utf-8",
        )
        print(f"Written to {arguments.template}: change or empty what must not leave.")
    return EXIT_OK


def _create(project: Project, arguments: argparse.Namespace) -> int:
    texts = {}
    if arguments.texts is not None:
        texts = json.loads(arguments.texts.read_text(encoding="utf-8"))
        if not isinstance(texts, dict):
            raise SharingError(f"{arguments.texts} must hold an object {{key: text}}")
    formats = ("csv", "parquet") if arguments.format == "both" else (arguments.format,)
    plan = SharePlan(
        title=arguments.title,
        authors=tuple(Author.parse(a) for a in arguments.author),
        licence=arguments.licence,
        sessions=tuple(arguments.session),
        description=arguments.description,
        keywords=tuple(arguments.keyword),
        place=Place(
            arguments.place,
            arguments.place_name,
            arguments.latitude,
            arguments.longitude,
        ),
        texts={str(k): str(v) for k, v in texts.items()},
        formats=formats,
        originals=arguments.with_originals,
        url=arguments.url,
    )
    found = sharing.problems(project, plan)
    if found:
        print("The package cannot be written yet:", file=sys.stderr)
        for problem in found:
            print(f"  - {problem}", file=sys.stderr)
        return EXIT_REFUSED
    report = sharing.write_package(
        project, plan, arguments.out, progress=lambda text: print(f"  {text}…")
    )
    print(
        f"Written: {report.recordings} recording(s) of {len(report.sessions)} "
        f"session(s), {len(report.files)} files, {report.size / 1e6:.1f} MB, in "
        f"{report.folder}. Every file checks against its SHA-256."
    )
    for warning in report.warnings:
        print(f"Note: {warning}")
    if arguments.zip:
        print(f"Also as one file: {sharing.zip_package(report.folder)}")
    return EXIT_OK
