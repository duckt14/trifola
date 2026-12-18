# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""MYCELIA: post-hoc analysis of plant and fungal electrophysiology.

MYCELIA reads sessions recorded by USNEA, checks them, analyses them with
typed node patches and produces reproducible tables, figures and reports.

The package is organised in layers that never reach upwards:

* :mod:`mycelia.core` -- data model, pin types, the USNEA reader, revisions;
* :mod:`mycelia.engine` -- graph, fingerprints, cache, worker processes;
* :mod:`mycelia.library` -- the standard nodes and presets;
* :mod:`mycelia.cli` -- the command line;
* :mod:`mycelia.gui` -- the graphical interface.

The rules are enforced by ``tests/test_architecture.py``.
"""

from mycelia._version import __version__

__all__ = ["__version__"]
