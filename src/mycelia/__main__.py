# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Allow ``python -m mycelia`` as a synonym of the ``mycelia`` command."""

from mycelia.cli.main import main

raise SystemExit(main())
