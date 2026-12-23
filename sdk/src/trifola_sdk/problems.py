# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Problems a node explains to the person running it.

A node stops for one of two reasons, and the person must be told which:

* **a problem** with the data or the settings: something the person can
  change. The node raises :class:`Problem` with three parts, each a plain
  sentence: *what* happened, *why*, and *what to do*. The program shows them
  as such, without any trace of Python.
* **a fault** of the node itself (a bug): nothing the person did. Any other
  exception counts as one, and the program says so: "this is not your
  error", with the technical details kept aside for whoever reports it.

:class:`Problem` is a :class:`ValueError`, so code (and tests) that expect a
``ValueError`` for bad input keep working.

Example::

    raise Problem(
        "The series has 46 windows, about 23 hours.",
        why="A return time of up to 24 h needs pairs of windows that far apart.",
        fix="Lower Longest lag fitted below 11 h, or use a longer recording.",
    )
"""

from __future__ import annotations


class Problem(ValueError):  # noqa: N818 - it is a problem, not a fault
    """Something about the data or the settings stops the node.

    Attributes:
        what: What happened, in one plain sentence.
        why: Why it stops the node (may be empty when obvious).
        fix: What the person can do about it (may be empty when nothing can).
    """

    def __init__(self, what: str, why: str = "", fix: str = "") -> None:
        self.what = what.strip()
        self.why = why.strip()
        self.fix = fix.strip()
        super().__init__(" ".join(p for p in (self.what, self.why, self.fix) if p))

    def parts(self) -> dict[str, str]:
        """The three parts, as the worker sends them."""
        return {"what": self.what, "why": self.why, "fix": self.fix}


__all__ = ["Problem"]
