"""The ``mycelia`` command.

``--version``, ``info`` and ``import`` do real work. The other commands
exist so that the shape of the command line is fixed from the start; each
says plainly in which stage of the development plan it arrives, instead of
failing in an obscure way.
"""

from __future__ import annotations

import argparse
import importlib.util
import platform
import sys
from collections.abc import Sequence
from pathlib import Path

import mycelia_sdk
from mycelia import __version__
from mycelia.cli.report import import_report, session_report
from mycelia.core import revisions
from mycelia.core.checks import Status, run_checks
from mycelia.core.project import Project, ProjectError
from mycelia.core.usnea import SessionReadError, read_session

EXIT_OK = 0
EXIT_CHECKS_FAILED = 1
"""The session was read, but at least one check failed."""
EXIT_NOT_YET = 2
"""Exit status of a command that is planned but not yet implemented."""
EXIT_REFUSED = 3
"""The session or the project could not be read at all."""

_PLANNED: dict[str, tuple[int, str]] = {
    "run": (2, "Run a patch without the interface."),
    "node": (2, "Check a node: declaration, example and power test."),
}
"""Planned commands: name -> (development stage, one-line description)."""


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mycelia",
        description=(
            "MYCELIA: post-hoc analysis of plant and fungal electrophysiology."
        ),
    )
    parser.add_argument("--version", action="version", version=f"MYCELIA {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="command")
    commands.add_parser(
        "info", help="Show versions, supported formats and the environment."
    )
    importer = commands.add_parser(
        "import",
        help="Read and check a USNEA session; with --project, link it to a project.",
        description=(
            "Read a USNEA session and run the automatic checks. Without --project "
            "nothing is written. With --project the session is linked to that "
            "project (created if the folder is empty or absent): the samples are "
            "cached, a review sheet is proposed for each recording, and each "
            "recording is proposed for a campaign. Nothing is confirmed for you."
        ),
    )
    importer.add_argument("session", type=Path, help="the session folder")
    importer.add_argument("--project", type=Path, help="the project folder")
    importer.add_argument(
        "--all-notices", action="store_true", help="also list informational notices"
    )
    for name, (stage, text) in _PLANNED.items():
        planned = commands.add_parser(name, help=f"{text} (stage {stage})")
        planned.add_argument("arguments", nargs=argparse.REMAINDER)
    return parser


def _info() -> str:
    gui = importlib.util.find_spec("PySide6") is not None
    lines = [
        f"MYCELIA          {__version__}",
        f"mycelia-sdk      {mycelia_sdk.__version__}",
        f"Python           {platform.python_version()}",
        f"Platform         {platform.system()} {platform.machine()}",
        f"Interface        {'available' if gui else 'not installed (extra: gui)'}",
        "",
        "Format revisions this build was written for:",
    ]
    width = max(len(name) for name in revisions.KNOWN)
    lines += [
        f"  {name:<{width}}  {revision}" for name, revision in revisions.KNOWN.items()
    ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``mycelia`` command.

    Args:
        argv: The arguments after the program name; ``None`` reads them from
            the command line.

    Returns:
        The exit status: 0 on success, 1 if a check failed, 2 for a command
        not yet available, 3 if the session or project cannot be read.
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
        return _import(arguments.session, arguments.project, arguments.all_notices)

    stage, _ = _PLANNED[arguments.command]
    print(
        f"'mycelia {arguments.command}' arrives in stage {stage} of the "
        "development plan; it is not available in this build.",
        file=sys.stderr,
    )
    return EXIT_NOT_YET


def _import(session: Path, project: Path | None, all_notices: bool) -> int:
    try:
        if project is None:
            read = read_session(session)
            checks = run_checks(read)
            print(session_report(read, checks, all_notices))
            failed = any(c.worst is Status.FAILED for c in checks.values())
        else:
            report = Project.open_or_create(project).import_session(session)
            print(import_report(report, project, all_notices))
            failed = any(r.checks.worst is Status.FAILED for r in report.recordings)
    except (SessionReadError, ProjectError) as problem:
        print(f"mycelia import: {problem}", file=sys.stderr)
        return EXIT_REFUSED
    return EXIT_CHECKS_FAILED if failed else EXIT_OK
