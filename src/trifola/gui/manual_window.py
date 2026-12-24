# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The manual, inside TRIFOLA: the copy that came with it, readable offline.

The manual is the same website as at https://trifola.org/manual/, rendered
by Quarto. TRIFOLA looks for a copy on this computer (:func:`find_manual`)
and shows it in a window of its own (:mod:`trifola.gui.manual_viewer`),
served by a small web server that only this computer can reach, so that its
search works as it does online. Without a copy, the window shows the manual
online and says so.

The window is a web view, and runs in a process of its own: a fault in the
web engine can never take the open project with it, and the engine's memory
is used only while the manual is open. :class:`Manual` starts that process
once and then tells it, one line at a time on its input, which page to show.

The ``?`` of a node in the Inspector opens the node's section of the
Reference, through the map ``reference/nodes.json`` the manual carries.
"""

from __future__ import annotations

import json
import os
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QProcess

ONLINE = "https://trifola.org/manual/"
"""The manual online, for when no copy is on this computer."""

ENVIRONMENT = "TRIFOLA_MANUAL"
"""A folder holding a rendered manual, to use instead of the one found."""

NODE_PAGES = "reference/nodes.json"

RESOURCES = Path(__file__).resolve().parent / "resources" / "manual"
"""Where the installers put the rendered manual, next to the interface."""

REPOSITORY_COPY = Path(__file__).resolve().parents[3] / "manual" / "_site"
"""Where ``quarto render manual`` leaves it, when TRIFOLA runs from its source."""


def find_manual() -> Path | None:
    """The folder of the rendered manual on this computer, if there is one.

    In order: the folder named by ``TRIFOLA_MANUAL``; the copy the installers
    put next to the interface; the copy Quarto renders in the repository.
    """
    named = os.environ.get(ENVIRONMENT)
    for folder in (Path(named) if named else None, RESOURCES, REPOSITORY_COPY):
        if folder is not None and (folder / "index.html").is_file():
            return folder
    return None


def node_page(manual: Path | None, node_id: str) -> str | None:
    """The page and section of a node in the Reference, if the manual has it."""
    if manual is None:
        return None
    try:
        pages = json.loads((manual / NODE_PAGES).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    found = pages.get(node_id) if isinstance(pages, dict) else None
    return f"reference/{found}" if isinstance(found, str) else None


class _Quiet(SimpleHTTPRequestHandler):
    """Serves files without writing a line for every request."""

    def log_message(self, format: str, *args: Any) -> None:
        """Say nothing."""


class LocalServer:
    """The manual's files, served at ``http://127.0.0.1:<port>/`` to this computer only.

    A port the system chooses, a thread of its own, stopped with the window.
    """

    def __init__(self, folder: Path) -> None:
        handler = partial(_Quiet, directory=str(folder))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(
            target=self.server.serve_forever, name="manual", daemon=True
        )
        self.thread.start()

    @property
    def base(self) -> str:
        """The address the manual starts at, ending in ``/``."""
        host, port = self.server.server_address[:2]
        return f"http://{host!s}:{port}/"

    def stop(self) -> None:
        """Stop serving."""
        self.server.shutdown()
        self.server.server_close()


class Manual(QObject):
    """The manual of a running TRIFOLA: found once, one window, in its own process."""

    def __init__(self, mode: str = "system", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.mode = mode
        """The theme of the window: ``system``, ``light`` or ``dark``."""
        self.folder = find_manual()
        self.process: QProcess | None = None

    @property
    def offline(self) -> bool:
        """Whether a copy is on this computer."""
        return self.folder is not None

    def command(self, page: str) -> list[str]:
        """The program and arguments that open the window at ``page``."""
        where = ["--folder", str(self.folder)] if self.folder else ["--online"]
        return [
            sys.executable,
            "-m",
            "trifola.gui.manual_viewer",
            *where,
            "--theme",
            self.mode,
            "--page",
            page,
        ]

    def running(self) -> bool:
        """Whether the window's process is there."""
        return (
            self.process is not None
            and self.process.state() != QProcess.ProcessState.NotRunning
        )

    def show(self, page: str = "") -> None:
        """Open the manual at ``page`` (``""``: its contents)."""
        if self.running():
            assert self.process is not None
            self.process.write(f"page {page}\n".encode())
            return
        program, *arguments = self.command(page)
        self.process = QProcess(self)
        self.process.setProcessChannelMode(
            QProcess.ProcessChannelMode.ForwardedErrorChannel
        )
        self.process.start(program, arguments)

    def show_node(self, node_id: str) -> None:
        """Open the Reference at a node's section (its contents if unknown)."""
        self.show(node_page(self.folder, node_id) or "reference/index.html")

    def set_mode(self, mode: str) -> None:
        """Follow the program's theme."""
        self.mode = mode
        if self.running():
            assert self.process is not None
            self.process.write(f"theme {mode}\n".encode())

    def close(self) -> None:
        """Close the window."""
        if self.running():
            assert self.process is not None
            self.process.closeWriteChannel()  # the window closes when its input does
            if not self.process.waitForFinished(3000):
                self.process.kill()
                self.process.waitForFinished(1000)
