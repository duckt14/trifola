"""The application object and the main window.

At this stage the window is empty: it exists to prove, on every platform the
continuous integration covers, that the Qt stack starts, opens a window and
closes cleanly. The six sections arrive in stage 3.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication, QMainWindow

from mycelia import __version__

APPLICATION_NAME = "MYCELIA"
ORGANISATION_NAME = "MYCELIA"


def create_application(argv: Sequence[str] | None = None) -> QApplication:
    """Return the running application, creating it if needed.

    Qt allows one application object per process; asking twice returns the
    same one instead of failing.

    Args:
        argv: Command-line arguments for Qt; ``None`` uses ``sys.argv``.

    Returns:
        The application object.
    """
    existing = QCoreApplication.instance()
    if isinstance(existing, QApplication):
        return existing
    application = QApplication(list(sys.argv if argv is None else argv))
    application.setApplicationName(APPLICATION_NAME)
    application.setOrganizationName(ORGANISATION_NAME)
    application.setApplicationVersion(__version__)
    return application


def create_main_window() -> QMainWindow:
    """Build the main window. Requires an application object to exist."""
    window = QMainWindow()
    window.setWindowTitle(APPLICATION_NAME)
    window.resize(1280, 800)
    return window


def main() -> int:
    """Start the graphical interface and return its exit status."""
    application = create_application()
    window = create_main_window()
    window.show()
    return application.exec()
