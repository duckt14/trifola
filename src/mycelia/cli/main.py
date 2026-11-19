"""The ``mycelia`` command.

At this stage only ``--version`` and ``info`` do real work. The other
commands exist so that the shape of the command line is fixed from the
start; each says plainly in which stage of the development plan it arrives,
instead of failing in an obscure way.
"""

from __future__ import annotations

import argparse
import importlib.util
import platform
import sys
from collections.abc import Sequence

import mycelia_sdk
from mycelia import __version__
from mycelia.core import revisions

EXIT_OK = 0
EXIT_NOT_YET = 2
"""Exit status of a command that is planned but not yet implemented."""

_PLANNED: dict[str, tuple[int, str]] = {
    "import": (1, "Import and check a USNEA session."),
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
        The exit status: 0 on success, 2 for a command not yet available.
    """
    parser = _build_parser()
    arguments = parser.parse_args(argv)

    if arguments.command is None:
        parser.print_help()
        return EXIT_OK
    if arguments.command == "info":
        print(_info())
        return EXIT_OK

    stage, _ = _PLANNED[arguments.command]
    print(
        f"'mycelia {arguments.command}' arrives in stage {stage} of the "
        "development plan; it is not available in this build.",
        file=sys.stderr,
    )
    return EXIT_NOT_YET
