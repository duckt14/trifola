# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The run context ``ctx``: everything a node may ask of its surroundings.

A node receives a context in ``run(inputs, params, ctx)`` and in its power
check. Through it, and only through it, the node reports progress, writes to
the log, raises method warnings, learns that it should stop, finds the one
folder it may write into, and gets the seed for its random numbers (design,
section 6).

The context does not know where its messages go: the worker passes a sender
that writes them to the engine; tests and ``trifola node check`` pass one
that collects them.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

Sender = Callable[[dict[str, Any]], None]

LOG_LEVELS = ("debug", "info", "warning", "error")


class Cancelled(Exception):  # noqa: N818 - a signal, not an error
    """Raised by :meth:`Context.check_cancelled` when the user asked to stop."""


@dataclass(frozen=True)
class PowerResult:
    """The outcome of a power check (design, section 13).

    A test that finds nothing is worth something only if it has shown it can
    find what it looks for: ``found`` of ``expected`` known effects, at least
    ``minimum`` of them needed.
    """

    expected: int
    found: int
    minimum: int
    detail: str = ""

    @property
    def passed(self) -> bool:
        """Whether enough known effects were found."""
        return self.found >= self.minimum


class Context:
    """The context of one run of one node.

    Args:
        workdir: The only folder the node may write files into.
        seed: The seed for every random number of the run.
        send: Where messages go.
        cancel: Set when the user asks to stop.
    """

    def __init__(
        self,
        workdir: Path,
        seed: int,
        send: Sender | None = None,
        cancel: threading.Event | None = None,
        overrides: dict[str, str] | None = None,
        missing: list[dict[str, str]] | None = None,
    ) -> None:
        self.workdir = workdir
        self.seed = seed
        self._send = send or (lambda message: None)
        self._cancel = cancel or threading.Event()
        self.warnings: list[tuple[str, str]] = []
        self.overrides: dict[str, str] = dict(overrides or {})
        """Guardrails overridden on this node, with the reason given."""
        self.missing: list[dict[str, str]] = list(missing or [])
        """What a tolerant input did not receive: ``node``, ``pin``, ``error``."""
        self.headline_text = ""
        """The node's result in one line (see :meth:`headline`)."""

    def progress(self, fraction: float, phase: str = "") -> None:
        """Report progress, from 0 to 1, with a short phrase."""
        fraction = min(1.0, max(0.0, float(fraction)))
        self._send({"type": "progress", "fraction": fraction, "phase": phase})

    def log(self, text: str, level: str = "info") -> None:
        """Write a line to the run's log."""
        if level not in LOG_LEVELS:
            level = "info"
        self._send({"type": "log", "level": level, "text": str(text)})

    def headline(self, text: str) -> None:
        """Say the node's result in one plain sentence, shown on the node.

        The headline is what a person most wants to know, written for
        someone who may not know the method: "1 432 pulses on 4 channels",
        "A daily rhythm in all 4 channels, stronger than chance would give".
        It covers every channel, never just the last one, and it is not a
        line of the log: the log keeps the details. :mod:`trifola_sdk.wording`
        helps with plurals, durations and shares.

        A node that does not call it shows the outcome of the first
        :class:`~trifola_sdk.values.Verdict` it returns, if any, and
        otherwise no result line at all.
        """
        self.headline_text = " ".join(str(text).split())

    def warn(self, code: str, text: str) -> None:
        """Raise a method warning: it marks the node and reaches the report."""
        self.warnings.append((code, text))
        self._send({"type": "warn", "code": code, "text": text})

    def guard(self, rule_id: str, ok: bool, detail: str) -> bool:
        """Apply a guardrail: ``ok`` says whether the rule is respected.

        Returns ``True`` when it is. Otherwise, by the rule's grade: a
        ``block`` raises :class:`~trifola_sdk.guardrails.GuardrailBlocked`
        unless overridden on this node (then it warns, with the reason); a
        ``warning`` warns; a ``note`` writes to the log. In those cases it
        returns ``False``, so the node can say more if it wants.
        """
        from trifola_sdk.guardrails import GuardrailBlocked, rule

        if ok:
            return True
        found = rule(rule_id)
        code = f"guardrail.{found.id}"
        if found.grade == "block":
            reason = self.overrides.get(found.id)
            if reason is None:
                raise GuardrailBlocked(found, detail)
            self.warn(code, f"{found.title}: overridden ({reason}). {detail}")
        elif found.grade == "warning":
            self.warn(code, f"{found.title}: {detail}")
        else:
            self.log(f"Note — {found.title}: {detail}")
        return False

    def cancelled(self) -> bool:
        """Whether the user asked to stop: the node should return soon."""
        return self._cancel.is_set()

    def check_cancelled(self) -> None:
        """Raise :class:`Cancelled` if the user asked to stop."""
        if self._cancel.is_set():
            raise Cancelled

    def power_result(
        self, expected: int, found: int, minimum: int | None = None, detail: str = ""
    ) -> PowerResult:
        """The outcome of a power check; by default every effect must be found."""
        return PowerResult(
            int(expected),
            int(found),
            int(expected if minimum is None else minimum),
            detail,
        )
