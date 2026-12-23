# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Allow ``python -m trifola`` as a synonym of the ``trifola`` command."""

from trifola.cli.main import main

raise SystemExit(main())
