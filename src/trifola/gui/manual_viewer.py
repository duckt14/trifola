# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The manual's window: a web view, in a process of its own.

``python -m trifola.gui.manual_viewer --folder MANUAL --page PAGE`` serves the
rendered manual to this computer only and shows it; ``--online`` shows the
manual online instead, and says so. TRIFOLA starts it (see
:class:`trifola.gui.manual_window.Manual`) and then writes lines on its input:

- ``page <path>``: show that page of the manual, and come to the front;
- ``theme <system|light|dark>``: follow the program's theme.

When its input closes (TRIFOLA quits), the window closes too.
"""

from __future__ import annotations

import argparse
import os
import sys
import threading
from pathlib import Path
from typing import TextIO

from PySide6.QtCore import QCoreApplication, QObject, Qt, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QIcon, QKeySequence
from PySide6.QtWidgets import QApplication, QMainWindow, QToolBar, QVBoxLayout, QWidget

from trifola.gui.manual_window import ONLINE, LocalServer
from trifola.gui.theme import LOGO, Mode, ThemeManager
from trifola.gui.widgets import Banner


def tr(text: str) -> str:
    """Translate interface text (context ``ManualWindow``)."""
    return QCoreApplication.translate("ManualWindow", text)


def outside(url: QUrl, base: str) -> bool:
    """Whether a link leaves the manual (to the website, GitHub, a paper…)."""
    return url.scheme() in ("http", "https") and not url.toString().startswith(base)


class ManualWindow(QMainWindow):
    """A window that shows the manual, with its own back, forward and contents."""

    def __init__(self, base: str, online: bool) -> None:
        super().__init__()
        from PySide6.QtWebEngineCore import QWebEnginePage
        from PySide6.QtWebEngineWidgets import QWebEngineView

        class Page(QWebEnginePage):
            """Links that leave the manual open in the browser, not here."""

            def acceptNavigationRequest(  # noqa: N802 - Qt's name
                self, url: QUrl | str, kind: QWebEnginePage.NavigationType, main: bool
            ) -> bool:
                target = QUrl(url)
                if main and outside(target, base):
                    QDesktopServices.openUrl(target)
                    return False
                return super().acceptNavigationRequest(url, kind, main)

        self.base = base
        self.online = online
        self.setWindowTitle(tr("TRIFOLA manual"))
        self.setWindowIcon(QIcon(str(LOGO)))
        self.resize(1180, 860)
        self.view = QWebEngineView(self)
        self.view.setPage(Page(self.view))
        bar = QToolBar(tr("Navigation"))
        bar.setMovable(False)
        self.addToolBar(bar)
        self.back = QAction(tr("Back"), self)
        self.back.setShortcut(QKeySequence.StandardKey.Back)
        self.back.triggered.connect(self.view.back)
        self.forward = QAction(tr("Forward"), self)
        self.forward.setShortcut(QKeySequence.StandardKey.Forward)
        self.forward.triggered.connect(self.view.forward)
        contents = QAction(tr("Contents"), self)
        contents.triggered.connect(lambda _checked=False: self.open_page(""))
        outside = QAction(tr("Open in the browser"), self)
        outside.triggered.connect(
            lambda _checked=False: QDesktopServices.openUrl(self.view.url())
        )
        for action in (self.back, self.forward, contents, outside):
            bar.addAction(action)
        self.view.urlChanged.connect(self._moved)
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.banner = Banner()
        layout.addWidget(self.banner)
        layout.addWidget(self.view, 1)
        self.setCentralWidget(holder)
        if online:
            self.banner.show_message(
                tr(
                    "The manual that comes with TRIFOLA is not on this computer: "
                    "this is the manual online, which needs a connection."
                ),
                "info",
            )
        self._moved()

    def open_page(self, page: str) -> None:
        """Show a page of the manual (``""`` for its contents), and come forward."""
        self.view.setUrl(QUrl(self.base + page))
        self.show()
        self.raise_()
        self.activateWindow()

    def _moved(self, *_: object) -> None:
        history = self.view.history()
        self.back.setEnabled(history.canGoBack())
        self.forward.setEnabled(history.canGoForward())


class Input(QObject):
    """The lines TRIFOLA writes, read in a thread of their own.

    A thread rather than a socket notifier: on Windows a notifier watches
    sockets only, and on macOS it did not see the end of a pipe. Each line
    reaches the window's thread as ``line``; the end of the input as ``""``.
    """

    line = Signal(str)

    def follow(self, stream: TextIO) -> None:
        """Start reading ``stream``, to its end."""

        def read() -> None:
            for line in iter(stream.readline, ""):
                self.line.emit(line)
            self.line.emit("")

        threading.Thread(target=read, daemon=True, name="trifola-input").start()


def main(argv: list[str] | None = None) -> int:
    """Open the manual's window and follow the lines TRIFOLA sends."""
    parser = argparse.ArgumentParser(prog="python -m trifola.gui.manual_viewer")
    where = parser.add_mutually_exclusive_group(required=True)
    where.add_argument("--folder", type=Path, help="the rendered manual's folder")
    where.add_argument("--online", action="store_true", help="the manual online")
    parser.add_argument(
        "--theme", default="system", choices=[m.value for m in Mode], help="the theme"
    )
    parser.add_argument("--page", default="", help="the page to open first")
    arguments = parser.parse_args(sys.argv[1:] if argv is None else argv)

    if hasattr(os, "geteuid") and os.geteuid() == 0:
        # the web engine will not run its sandbox as the administrator
        os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    application = QApplication(sys.argv[:1])
    application.setApplicationName("TRIFOLA")
    # no event filter on the application: the web view cannot live with one
    themes = ThemeManager(application, Mode(arguments.theme), fields=False)
    themes.apply()
    server = LocalServer(arguments.folder) if arguments.folder else None
    window = ManualWindow(server.base if server else ONLINE, server is None)
    window.open_page(arguments.page)

    def follow(line: str) -> None:
        if not line:  # TRIFOLA has gone: so does its manual
            window.close()
            application.quit()
            return
        word, _, rest = line.rstrip("\n").partition(" ")
        if word == "page":
            window.open_page(rest)
        elif word == "theme" and rest in {m.value for m in Mode}:
            themes.apply(Mode(rest))

    lines = Input()
    if not sys.stdin.isatty():
        lines.line.connect(follow)
        lines.follow(sys.stdin)
    code = application.exec()
    if server is not None:
        server.stop()
    return code


if __name__ == "__main__":
    sys.exit(main())
