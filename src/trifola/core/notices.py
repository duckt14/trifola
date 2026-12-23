# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Notices: what reading and checking a session found worth saying.

A notice is never printed and forgotten. It is collected, carried with the
session it concerns, shown in the import report and, later, in the review
sheet and in every report built on that session. Its ``code`` is stable, so
tests and the interface can refer to it; its ``message`` is for people.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from enum import StrEnum


class Severity(StrEnum):
    """How much a notice matters."""

    INFO = "info"
    """Worth knowing; nothing is wrong."""

    WARNING = "warning"
    """Something does not match the format or expectations; data is usable."""

    ERROR = "error"
    """Part of the session cannot be trusted or read."""


@dataclass(frozen=True, slots=True)
class Notice:
    """One finding about a session.

    Attributes:
        code: Stable identifier, dotted, for example ``"counts.rows"``.
        severity: How much it matters.
        message: One or two sentences in British English, for people.
        node: The node it concerns, if any.
        file: The file it concerns, relative to the session folder, if any.
        rule: The paragraph of the USNEA format it refers to, if any.
    """

    code: str
    severity: Severity
    message: str
    node: int | None = None
    file: str | None = None
    rule: str | None = None


class Notices:
    """An ordered collection of notices, with helpers to add and query."""

    def __init__(self) -> None:
        self._items: list[Notice] = []

    def add(
        self,
        code: str,
        severity: Severity,
        message: str,
        *,
        node: int | None = None,
        file: str | None = None,
        rule: str | None = None,
    ) -> Notice:
        """Record a notice and return it."""
        notice = Notice(code, severity, message, node, file, rule)
        self._items.append(notice)
        return notice

    def info(
        self,
        code: str,
        message: str,
        *,
        node: int | None = None,
        file: str | None = None,
        rule: str | None = None,
    ) -> Notice:
        """Record an informational notice."""
        return self.add(code, Severity.INFO, message, node=node, file=file, rule=rule)

    def warning(
        self,
        code: str,
        message: str,
        *,
        node: int | None = None,
        file: str | None = None,
        rule: str | None = None,
    ) -> Notice:
        """Record a warning."""
        return self.add(
            code, Severity.WARNING, message, node=node, file=file, rule=rule
        )

    def error(
        self,
        code: str,
        message: str,
        *,
        node: int | None = None,
        file: str | None = None,
        rule: str | None = None,
    ) -> Notice:
        """Record an error."""
        return self.add(code, Severity.ERROR, message, node=node, file=file, rule=rule)

    def extend(self, other: Iterable[Notice]) -> None:
        """Append every notice of ``other``, in order."""
        self._items.extend(other)

    def __iter__(self) -> Iterator[Notice]:
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def codes(self) -> list[str]:
        """Every code, in order, repeated as often as it occurs."""
        return [n.code for n in self._items]

    def with_code(self, code: str) -> list[Notice]:
        """Every notice with exactly this code."""
        return [n for n in self._items if n.code == code]

    def at_least(self, severity: Severity) -> list[Notice]:
        """Every notice at or above ``severity``."""
        order = [Severity.INFO, Severity.WARNING, Severity.ERROR]
        floor = order.index(severity)
        return [n for n in self._items if order.index(n.severity) >= floor]

    @property
    def has_errors(self) -> bool:
        """Whether any notice is an error."""
        return any(n.severity is Severity.ERROR for n in self._items)
