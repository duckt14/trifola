# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""TRIFOLA: post-hoc analysis of plant and fungal electrophysiology.

TRIFOLA reads sessions recorded by USNEA, checks them, analyses them with
typed node patches and produces reproducible tables, figures and reports.

The package is organised in layers that never reach upwards:

* :mod:`trifola.core` -- data model, pin types, the USNEA reader, revisions;
* :mod:`trifola.engine` -- graph, fingerprints, cache, worker processes;
* :mod:`trifola.library` -- the standard nodes and presets;
* :mod:`trifola.cli` -- the command line;
* :mod:`trifola.gui` -- the graphical interface.

The rules are enforced by ``tests/test_architecture.py``.
"""

from trifola._version import __version__

__all__ = ["__version__"]
