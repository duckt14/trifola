# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The ``trifola`` command.

``info`` shows versions and formats; ``import`` reads and checks a USNEA
session, or a folder of CSV files with an input structure; ``structure``
lists and checks input structures; ``organism`` describes what each
campaign records; ``run`` runs a patch with the engine;
``node check`` checks a node; ``env`` lists and checks the Python
environments that can run nodes.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import platform
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

import trifola_sdk
from trifola import __version__, licence
from trifola.cli import catalogue, commands, discovery, organisms, share
from trifola.cli.report import import_report, session_report
from trifola.core import package, revisions, structure
from trifola.core.checks import Status, run_checks
from trifola.core.project import Project, ProjectError
from trifola.core.structure import StructureError
from trifola.core.tables import read_table_session
from trifola.core.usnea import SessionReadError, read_session

EXIT_OK = 0
EXIT_CHECKS_FAILED = 1
"""The session was read, but at least one check failed."""
EXIT_REFUSED = 3
"""The session, the project or the patch could not be read at all."""
EXIT_CANCELLED = 130
"""The run was stopped with Ctrl-C."""


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="trifola",
        description=(
            "TRIFOLA: post-hoc analysis of plant and fungal electrophysiology."
        ),
    )
    parser.add_argument(
        "--version",
        action=_Notice,
        nargs=0,
        help="Show the version, the licence and where the source code is.",
    )
    commands = parser.add_subparsers(dest="command", metavar="command")
    commands.add_parser(
        "info", help="Show versions, supported formats and the environment."
    )
    importer = commands.add_parser(
        "import",
        help="Read and check a session; with --project, link it to a project.",
        description=(
            "Read a USNEA session, an open package someone shared (every session "
            "in it, checked against its fingerprints), or a folder of CSV files "
            "with --structure, and run the automatic checks. Without --project "
            "nothing is written. With --project the session is linked to that "
            "project (created if the folder is empty or absent): the samples "
            "are cached, a review sheet is proposed for each recording, and each "
            "recording is proposed for a campaign. Nothing is confirmed for you."
        ),
    )
    importer.add_argument(
        "session",
        type=Path,
        help="the session folder, or an open package (its folder or its .zip)",
    )
    importer.add_argument("--project", type=Path, help="the project folder")
    importer.add_argument(
        "--structure",
        help="read CSV files with this input structure (a name, or a .json file)",
    )
    importer.add_argument(
        "--name", help="the session's name in the project (default: the folder's)"
    )
    importer.add_argument(
        "--all-notices", action="store_true", help="also list informational notices"
    )
    runner = commands.add_parser(
        "run",
        help="Run a patch with the engine, without the interface.",
        description=(
            "Run a patch in a project. Results already computed with the same "
            "inputs are taken from the project's cache; reports are copied into "
            "results/. PATCH is a patch file or the name of a bundled patch "
            "(for example first_look)."
        ),
    )
    runner.add_argument("patch", help="patch file, or name of a bundled patch")
    runner.add_argument(
        "--project", type=Path, required=True, help="the project folder"
    )
    runner.add_argument(
        "--set",
        action="append",
        default=[],
        metavar="NODE.PARAM=VALUE",
        help="change a parameter for this run (repeatable)",
    )
    runner.add_argument(
        "--workers",
        type=int,
        default=None,
        help="nodes at the same time (default: fast cores minus one)",
    )
    runner.add_argument(
        "--force", action="store_true", help="recompute everything, ignoring the cache"
    )
    runner.add_argument("--quiet", action="store_true", help="only the final summary")
    structures = commands.add_parser(
        "structure", help="Input structures: how to read folders of CSV files."
    )
    structure_commands = structures.add_subparsers(
        dest="structure_command", metavar="action", required=True
    )
    shown = structure_commands.add_parser(
        "list", help="List the input structures of the project, yours and TRIFOLA's."
    )
    shown.add_argument(
        "--project",
        type=Path,
        default=None,
        help="the project folder, to list its own structures too",
    )
    validated = structure_commands.add_parser(
        "check", help="Check an input structure file."
    )
    validated.add_argument("file", type=Path, help="the input structure (.json)")
    proposed = structure_commands.add_parser(
        "propose",
        help="Propose an input structure for a folder of CSV files, with the reasons.",
    )
    proposed.add_argument("folder", type=Path, help="a folder of CSV files")
    organisms.add_parser(commands)
    share.add_parser(commands)
    catalogue.add_parser(commands)
    discovery.add_parser(commands)
    node = commands.add_parser("node", help="Work with node files.")
    node_commands = node.add_subparsers(
        dest="node_command", metavar="action", required=True
    )
    check = node_commands.add_parser(
        "check", help="Check a node: declaration, documentation, example, power test."
    )
    check.add_argument("file", type=Path, help="the node (.py)")
    check.add_argument("--python", help="check in this environment's interpreter")
    cited = node_commands.add_parser(
        "references",
        help="The published works nodes rest on: one node's, or every node's.",
    )
    cited.add_argument(
        "node_id",
        nargs="?",
        default=None,
        help="a node's id, such as trifola.states.recurrence (default: every node)",
    )
    cited.add_argument(
        "--project",
        type=Path,
        default=None,
        help="the project folder, to include its own nodes",
    )
    cited.add_argument(
        "--csl",
        action="store_true",
        help="print the works as CSL-JSON (for Zotero, Pandoc, Quarto)",
    )
    env = commands.add_parser("env", help="Python environments that can run nodes.")
    env_commands = env.add_subparsers(
        dest="env_command", metavar="action", required=True
    )
    listing = env_commands.add_parser("list", help="List the environments found.")
    listing.add_argument(
        "--project",
        type=Path,
        default=None,
        help="the project folder, to mark the environment it uses",
    )
    probe = env_commands.add_parser("check", help="Can this interpreter run nodes?")
    probe.add_argument("python", help="the Python interpreter to check")
    default = env_commands.add_parser("default", help="Set the general default.")
    default.add_argument(
        "python",
        nargs="?",
        default=None,
        help="the Python interpreter that runs nodes by default",
    )
    default.add_argument(
        "--clear", action="store_true", help="remove the general default"
    )
    return parser


class _Notice(argparse.Action):
    """Print the version with the notice of the GPL, line by line, and stop.

    argparse's own ``version`` action would reflow the lines into one.
    """

    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: object,
        option_string: str | None = None,
    ) -> None:
        print(licence.short_notice(__version__))
        parser.exit()


def _info() -> str:
    gui = importlib.util.find_spec("PySide6") is not None
    lines = [
        f"TRIFOLA          {__version__}",
        f"trifola-sdk      {trifola_sdk.__version__}",
        f"Python           {platform.python_version()}",
        f"Platform         {platform.system()} {platform.machine()}",
        f"Interface        {'available' if gui else 'not installed (extra: gui)'}",
        f"Licence          {licence.LICENCE} (free software, no warranty)",
        f"Source code      {licence.SOURCE_URL}",
        "",
        "Format revisions this build was written for:",
    ]
    width = max(len(name) for name in revisions.KNOWN)
    lines += [
        f"  {name:<{width}}  {revision}" for name, revision in revisions.KNOWN.items()
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``trifola`` command.

    Args:
        argv: The arguments after the program name; ``None`` reads them from
            the command line.

    Returns:
        The exit status: 0 on success; 1 if a check failed, a node failed or
        an environment cannot be used; 3 if the session, project or patch
        cannot be read; 130 if a run was stopped.
    """
    parser = _build_parser()
    arguments = parser.parse_args(argv)

    if arguments.command is None:
        parser.print_help()
        return EXIT_OK
    if arguments.command == "info":
        print(_info())
        return EXIT_OK
    if arguments.command == "import":
        return _import(
            arguments.session,
            arguments.project,
            arguments.all_notices,
            arguments.structure,
            arguments.name,
        )
    if arguments.command == "structure":
        if arguments.structure_command == "list":
            return _list_structures(arguments.project)
        if arguments.structure_command == "propose":
            return _propose_structure(arguments.folder)
        return _check_structure(arguments.file)
    if arguments.command == "run":
        return commands.run_patch(
            arguments.patch,
            arguments.project,
            arguments.set,
            arguments.workers,
            arguments.force,
            arguments.quiet,
        )
    if arguments.command == "share":
        return share.run(arguments)
    if arguments.command == "organism":
        return organisms.run(arguments)
    if arguments.command == "catalogue":
        return catalogue.run(arguments)
    if arguments.command == "discovery":
        return discovery.run(arguments)
    if arguments.command == "node" and arguments.node_command == "references":
        return commands.node_references(
            arguments.node_id, arguments.project, arguments.csl
        )
    if arguments.command == "node":
        return commands.check_node_file(arguments.file, arguments.python)
    if arguments.env_command == "list":
        return commands.list_environments(arguments.project)
    if arguments.env_command == "check":
        return commands.check_environment(arguments.python)
    if arguments.clear or arguments.python is None:
        return commands.set_default(None) if arguments.clear else _need_python()
    return commands.set_default(arguments.python)


def _need_python() -> int:
    print("trifola env default: give an interpreter, or --clear", file=sys.stderr)
    return EXIT_REFUSED


def _import(
    session: Path,
    project: Path | None,
    all_notices: bool,
    structure_name: str | None = None,
    name: str | None = None,
) -> int:
    try:
        found = (
            structure.find(structure_name, project)
            if structure_name is not None
            else None
        )
        if found is None and (
            package.looks_like(session) or package.is_archive(session)
        ):
            return _import_package(session, project, all_notices)
        if project is None:
            read = (
                read_session(session)
                if found is None
                else read_table_session(
                    session, found.structure, name, found.remarks, found.newer
                )
            )
            checks = run_checks(read)
            print(session_report(read, checks, all_notices))
            failed = any(c.worst is Status.FAILED for c in checks.values())
        else:
            report = Project.open_or_create(project).import_session(
                session, structure=found, name=name
            )
            print(import_report(report, project, all_notices))
            failed = any(r.checks.worst is Status.FAILED for r in report.recordings)
    except (SessionReadError, ProjectError, StructureError) as problem:
        print(f"trifola import: {problem}", file=sys.stderr)
        return EXIT_REFUSED
    return EXIT_CHECKS_FAILED if failed else EXIT_OK


def _import_package(folder: Path, project: Path | None, all_notices: bool) -> int:
    """Read (and with a project, import) every session of an open package.

    A ``.zip`` is unpacked into the project (``received``) or, without a
    project, into a temporary folder that goes away afterwards.
    """
    try:
        if project is None and package.is_archive(folder):
            with tempfile.TemporaryDirectory() as unpacked:
                return _import_package(
                    package.unpack(folder, Path(unpacked)), None, all_notices
                )
        if project is None:
            package.check(folder)
            failed = False
            for name in package.sessions_in(folder):
                read = package.read_package_session(folder, name)
                checks = run_checks(read)
                print(session_report(read, checks, all_notices))
                failed |= any(c.worst is Status.FAILED for c in checks.values())
        else:
            reports = Project.open_or_create(project).import_package(folder)
            for report in reports:
                print(import_report(report, project, all_notices))
            failed = any(
                r.checks.worst is Status.FAILED for t in reports for r in t.recordings
            )
            print(
                "What the package says of each recording (role, settling, windows, "
                "note) is proposed in its review sheet: confirm or change it in "
                "Data."
            )
    except (package.PackageError, ProjectError) as problem:
        print(f"trifola import: {problem}", file=sys.stderr)
        return EXIT_REFUSED
    return EXIT_CHECKS_FAILED if failed else EXIT_OK


def _list_structures(project: Path | None) -> int:
    found, problems = structure.available(project)
    if not found:
        print("No input structures found.")
    width = max((len(f.structure.name) for f in found), default=0)
    for item in found:
        print(
            f"{item.structure.name:<{width}}  {item.place.value:<7}  "
            f"{item.structure.title or ''}"
        )
    for problem in problems:
        print(f"cannot be used: {problem}", file=sys.stderr)
    return EXIT_OK


def _check_structure(path: Path) -> int:
    try:
        found = structure.load(path)
    except StructureError as problem:
        print(f"trifola structure check: {problem}", file=sys.stderr)
        return EXIT_REFUSED
    print(
        f"{found.structure.name}: a usable input structure, revision "
        f"{found.structure.revision}."
    )
    for remark in found.remarks:
        print(f"  note: {remark}")
    return EXIT_OK


def _propose_structure(folder: Path) -> int:
    from trifola.core import guess

    try:
        proposal = guess.propose(folder)
    except guess.ProposalError as problem:
        print(f"trifola structure propose: {problem}", file=sys.stderr)
        return EXIT_REFUSED
    print(f"Proposed for {folder.name} (lines marked ? are guesses to check):")
    print(guess.as_text(proposal))
    print(json.dumps(proposal.structure.document(), indent=2, ensure_ascii=False))
    return EXIT_OK
