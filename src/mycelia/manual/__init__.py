# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""What the manual takes from the program, written before Quarto renders it.

The manual lives in ``manual/`` at the top of the repository and is built
with Quarto. Before every render Quarto runs ``python -m mycelia.manual``
(``pre-render`` in ``manual/_quarto.yml``), which writes into that folder
what must never be typed by hand, so that the manual can never say
something the program does not:

- ``_variables.yml``: the version and the size of the library (nodes, patch
  templates, guardrails, works cited), used in the text as
  ``{{< var library.nodes >}}``;
- ``theme/assets/``: the Inter typeface and the logo, copied from the
  interface, which carries them;
- ``reference/``: the Reference, every page of it written from the program
  (:mod:`mycelia.manual.reference`).

Everything written here is ignored by git (``manual/.gitignore``).
"""

from mycelia.manual.generate import Facts, facts, find_manual, generate

__all__ = ["Facts", "facts", "find_manual", "generate"]
