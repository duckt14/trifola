"""The ``mycelia`` command.

``info`` shows versions and formats; ``import`` reads and checks a USNEA
session; ``run`` runs a patch with the engine; ``node check`` checks a node;
``env`` lists and checks the Python environments that can run nodes.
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
from mycelia.cli import commands
from mycelia.cli.report import import_report, session_report
from mycelia.core import revisions
from mycelia.core.checks import Status, run_checks
from mycelia.core.project import Project, ProjectError
from mycelia.core.usnea import SessionReadError, read_session

EXIT_OK = 0
EXIT_CHECKS_FAILED = 1
"""The session was read, but at least one check failed."""
EXIT_REFUSED = 3
"""The session, the project or the patch could not be read at all."""
EXIT_CANCELLED = 130
"""The run was stopped with Ctrl-C."""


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
    runner = commands.add_parser(
        "run",
        help="Run a patch with the engine, without the interface.",
        description=(
            "Run a patch in a project. Results already computed with the same "
            "inputs are taken from the project's cache; reports are copied into "
            "results/. PATCH is a patch file or the name of a bundled patch "
            "(for example analisi_completa)."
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
    node = commands.add_parser("node", help="Work with node files.")
    node_commands = node.add_subparsers(
        dest="node_command", metavar="action", required=True
    )
    check = node_commands.add_parser(
        "check", help="Check a node: declaration, documentation, example, power test."
    )
    check.add_argument("file", type=Path)
    check.add_argument("--python", help="check in this environment's interpreter")
    env = commands.add_parser("env", help="Python environments that can run nodes.")
    env_commands = env.add_subparsers(
        dest="env_command", metavar="action", required=True
    )
    listing = env_commands.add_parser("list", help="List the environments found.")
    listing.add_argument("--project", type=Path, default=None)
    probe = env_commands.add_parser("check", help="Can this interpreter run nodes?")
    probe.add_argument("python")
    default = env_commands.add_parser("default", help="Set the general default.")
    default.add_argument("python", nargs="?", default=None)
    default.add_argument("--clear", action="store_true")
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
        return _import(arguments.session, arguments.project, arguments.all_notices)
    if arguments.command == "run":
        return commands.run_patch(
            arguments.patch,
            arguments.project,
            arguments.set,
            arguments.workers,
            arguments.force,
            arguments.quiet,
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
    print("mycelia env default: give an interpreter, or --clear", file=sys.stderr)
    return EXIT_REFUSED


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
