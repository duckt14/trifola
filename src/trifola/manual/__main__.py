# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""``python -m trifola.manual [MANUAL]``: prepare the manual for Quarto."""

from __future__ import annotations

import sys

from trifola.manual.generate import main

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
