# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The application object and the main window.

The interface is written in British English. Every text goes through Qt's
translation system: a file ``translations/mycelia_<language>.qm`` matching
the system's language, if present, is loaded at start, so a translation can
be added later without touching the code.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QLocale, QTranslator
from PySide6.QtWidgets import QApplication, QMainWindow

from mycelia import __version__
from mycelia.core import settings

APPLICATION_NAME = "MYCELIA"
ORGANISATION_NAME = "MYCELIA"
TRANSLATIONS = Path(__file__).resolve().parent / "translations"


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
    application.setApplicationDisplayName(APPLICATION_NAME)
    application.setOrganizationName(ORGANISATION_NAME)
    application.setApplicationVersion(__version__)
    install_translation(application)
    return application


def install_translation(
    application: QApplication, locale: QLocale | None = None
) -> bool:
    """Load the translation for the system's language, if one exists.

    Returns:
        Whether a translation was installed.
    """
    translator = QTranslator(application)
    if translator.load(locale or QLocale(), "mycelia", "_", str(TRANSLATIONS)):
        application.installTranslator(translator)
        return True
    return False


def create_main_window() -> QMainWindow:
    """Build the main window, with the theme from the settings.

    Requires an application object to exist.
    """
    from mycelia.gui.theme import Mode, ThemeManager
    from mycelia.gui.window import MainWindow

    application = create_application()
    try:
        mode = Mode(settings.get("theme", Mode.SYSTEM.value))
    except ValueError:
        mode = Mode.SYSTEM
    themes = ThemeManager(application, mode)
    themes.apply()
    return MainWindow(themes)


def main() -> int:
    """Start the graphical interface and return its exit status."""
    application = create_application()
    window = create_main_window()
    window.show()
    return application.exec()
