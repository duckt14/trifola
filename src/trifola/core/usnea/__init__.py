# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Reading sessions written by USNEA (format ``usnea-sessione``).

The format's Italian names are read here, at the boundary, and nowhere else:
everything this package returns uses TRIFOLA's English names.
"""

from trifola.core.usnea.reader import (
    READER_VERSION,
    SessionReadError,
    read_session,
    reopen_session,
)

__all__ = ["READER_VERSION", "SessionReadError", "read_session", "reopen_session"]
