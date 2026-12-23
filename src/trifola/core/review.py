# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The review sheet (*scheda di verifica*) of one recording (design, section 4).

The checks propose; a person confirms or corrects. A sheet keeps every
version: a correction after confirmation never edits the confirmed version,
it opens a new one, and the version number enters the fingerprint of every
computation, so results built on an older version become *stale*.

Each field says who decided it: ``auto``, with the evidence, or ``manual``,
with the date and an optional reason. Uncertain fields must be looked at one
by one before the sheet can be confirmed.

On disk a sheet is JSON with ``"format": "trifola-review"`` and the revision
of :data:`trifola.core.revisions.REVIEW`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from trifola.core import revisions
from trifola.core.checks import RecordingChecks, Role
from trifola.core.revisions import Revision

FORMAT_NAME = "trifola-review"

FIELDS = ("role", "transient_s", "excluded", "note")
"""The fields of a sheet, in display order."""

ROLES_NEEDING_NOTE = frozenset({Role.OTHER, Role.KILLED_SPECIMEN})


class Origin(StrEnum):
    """Who decided a field."""

    AUTO = "auto"
    MANUAL = "manual"


class ReviewError(ValueError):
    """An operation the sheet does not allow, or a file it cannot read."""


@dataclass(frozen=True)
class Field:
    """One field of a sheet version.

    Attributes:
        value: The value, JSON-serialisable.
        origin: Who decided it.
        evidence: For ``auto``: why the checks propose it.
        decided_at: For ``manual``: when, ISO 8601 in UTC.
        reason: For ``manual``: why, if given.
        uncertain: Whether a person must look at it before confirming.
        seen: Whether a person has looked at it.
    """

    value: Any
    origin: Origin
    evidence: str = ""
    decided_at: str | None = None
    reason: str = ""
    uncertain: bool = False
    seen: bool = False


@dataclass(frozen=True)
class Version:
    """One version of a sheet."""

    number: int
    created_at: str
    fields: dict[str, Field]
    confirmed_at: str | None = None
    reverted_from: int | None = None

    @property
    def confirmed(self) -> bool:
        """Whether this version was confirmed."""
        return self.confirmed_at is not None


def _now(when: datetime | None) -> str:
    moment = when or datetime.now(UTC)
    if moment.tzinfo is None:
        raise ReviewError("times must carry a time zone")
    return moment.astimezone(UTC).isoformat(timespec="seconds")


@dataclass(frozen=True)
class ReviewSheet:
    """Every version of the review of one recording.

    Attributes:
        session: The session folder's name.
        node: The node number.
        fingerprint: The fingerprint of the samples the sheet was made for.
        checks: The status of each check when the sheet was proposed.
        versions: Every version, oldest first. The last is the current one.
    """

    session: str
    node: int
    fingerprint: str
    checks: dict[str, str]
    versions: tuple[Version, ...]

    # ------------------------------------------------------------ create --

    @classmethod
    def propose(
        cls,
        session: str,
        fingerprint: str,
        checks: RecordingChecks,
        when: datetime | None = None,
    ) -> ReviewSheet:
        """The first, unconfirmed version, as the checks propose it."""
        p = checks.proposal
        transient_check = checks.result("transient")
        fields = {
            "role": Field(
                p.role.value, Origin.AUTO, p.role_evidence, uncertain=p.role_uncertain
            ),
            "transient_s": Field(
                p.transient_s,
                Origin.AUTO,
                p.transient_evidence,
                uncertain=p.transient_confidence.value in ("low", "medium")
                or transient_check.status.value == "not applicable",
            ),
            "excluded": Field(
                [list(w) for w in p.excluded],
                Origin.AUTO,
                "noise-test stretches" if p.excluded else "nothing to exclude",
                uncertain=bool(p.excluded),
            ),
            "note": Field("", Origin.AUTO, ""),
        }
        return cls(
            session=session,
            node=checks.node,
            fingerprint=fingerprint,
            checks={r.check: r.status.value for r in checks.results},
            versions=(Version(1, _now(when), fields),),
        )

    # ----------------------------------------------------------- inspect --

    @property
    def current(self) -> Version:
        """The newest version."""
        return self.versions[-1]

    @property
    def version(self) -> int:
        """The number of the newest version: it enters every fingerprint."""
        return self.current.number

    @property
    def reviewed(self) -> bool:
        """Whether the newest version is confirmed. Otherwise: *unreviewed*."""
        return self.current.confirmed

    @property
    def pending(self) -> list[str]:
        """Uncertain fields of the current version nobody has looked at yet."""
        return [n for n, f in self.current.fields.items() if f.uncertain and not f.seen]

    # ----------------------------------------------------------- change --

    def _editable(self, when: datetime | None) -> tuple[ReviewSheet, Version]:
        """The sheet with an unconfirmed current version to change."""
        if not self.current.confirmed:
            return self, self.current
        draft = Version(self.current.number + 1, _now(when), dict(self.current.fields))
        return replace(self, versions=(*self.versions, draft)), draft

    def _with_field(self, version: Version, name: str, value: Field) -> ReviewSheet:
        changed = replace(version, fields={**version.fields, name: value})
        return replace(self, versions=(*self.versions[:-1], changed))

    def accept(self, name: str, when: datetime | None = None) -> ReviewSheet:
        """Mark a field as looked at, keeping its value."""
        sheet, version = self._editable(when)
        field = _known(version, name)
        return sheet._with_field(version, name, replace(field, seen=True))

    def correct(
        self, name: str, value: Any, reason: str = "", when: datetime | None = None
    ) -> ReviewSheet:
        """Set a field by hand. After confirmation this opens a new version."""
        if name == "role":
            value = Role(value).value
        elif name == "transient_s":
            value = float(value)
            if value < 0:
                raise ReviewError("the transient cannot be negative")
        elif name == "excluded":
            value = [_window(w) for w in value]
        elif name == "note":
            value = str(value)
        sheet, version = self._editable(when)
        _known(version, name)
        manual = Field(
            value,
            Origin.MANUAL,
            decided_at=_now(when),
            reason=reason,
            uncertain=False,
            seen=True,
        )
        return sheet._with_field(version, name, manual)

    def confirm(self, when: datetime | None = None) -> ReviewSheet:
        """Fix the current version.

        Raises:
            ReviewError: If it is already confirmed, an uncertain field has not
                been looked at, or the role needs a note and has none.
        """
        version = self.current
        if version.confirmed:
            raise ReviewError(f"version {version.number} is already confirmed")
        if self.pending:
            raise ReviewError(f"look at these fields first: {', '.join(self.pending)}")
        role = Role(version.fields["role"].value)
        if role in ROLES_NEEDING_NOTE and not str(version.fields["note"].value).strip():
            raise ReviewError(f"the role '{role.value}' needs a note")
        confirmed = replace(version, confirmed_at=_now(when))
        return replace(self, versions=(*self.versions[:-1], confirmed))

    def revert(self, number: int, when: datetime | None = None) -> ReviewSheet:
        """A new, unconfirmed version with the fields of an earlier one.

        History is never deleted: the versions after ``number`` stay.
        """
        source = next((v for v in self.versions if v.number == number), None)
        if source is None:
            raise ReviewError(f"there is no version {number}")
        base = self.versions if self.current.confirmed else self.versions[:-1]
        if not base:
            raise ReviewError("there is no confirmed version to go back from")
        draft = Version(
            base[-1].number + 1, _now(when), dict(source.fields), reverted_from=number
        )
        return replace(self, versions=(*base, draft))

    # --------------------------------------------------------------- disk --

    def to_json(self) -> dict[str, Any]:
        """The sheet as a JSON-serialisable mapping."""
        return {
            "format": FORMAT_NAME,
            "revision": str(revisions.REVIEW),
            "session": self.session,
            "node": self.node,
            "fingerprint": self.fingerprint,
            "checks": dict(self.checks),
            "versions": [
                {
                    "number": v.number,
                    "created_at": v.created_at,
                    "confirmed_at": v.confirmed_at,
                    "reverted_from": v.reverted_from,
                    "fields": {
                        name: {
                            "value": f.value,
                            "origin": f.origin.value,
                            "evidence": f.evidence,
                            "decided_at": f.decided_at,
                            "reason": f.reason,
                            "uncertain": f.uncertain,
                            "seen": f.seen,
                        }
                        for name, f in v.fields.items()
                    },
                }
                for v in self.versions
            ],
        }

    @classmethod
    def from_json(cls, document: dict[str, Any]) -> ReviewSheet:
        """Read a sheet written by :meth:`to_json`, by the rule of revisions."""
        if document.get("format") != FORMAT_NAME:
            raise ReviewError(f"not a review sheet: format {document.get('format')!r}")
        found = Revision.parse(str(document.get("revision")))
        if not revisions.is_readable(found, revisions.REVIEW):
            raise ReviewError(
                f"review sheet revision {found} cannot be read by this build"
            )
        try:
            versions = tuple(
                Version(
                    number=int(v["number"]),
                    created_at=str(v["created_at"]),
                    confirmed_at=v.get("confirmed_at"),
                    reverted_from=v.get("reverted_from"),
                    fields={
                        name: Field(
                            value=f["value"],
                            origin=Origin(f["origin"]),
                            evidence=f.get("evidence", ""),
                            decided_at=f.get("decided_at"),
                            reason=f.get("reason", ""),
                            uncertain=bool(f.get("uncertain")),
                            seen=bool(f.get("seen")),
                        )
                        for name, f in v["fields"].items()
                    },
                )
                for v in document["versions"]
            )
            sheet = cls(
                session=str(document["session"]),
                node=int(document["node"]),
                fingerprint=str(document["fingerprint"]),
                checks=dict(document.get("checks", {})),
                versions=versions,
            )
        except (KeyError, TypeError, ValueError) as problem:
            raise ReviewError(f"malformed review sheet: {problem}") from None
        if not versions:
            raise ReviewError("a review sheet needs at least one version")
        return sheet

    def save(self, path: Path) -> None:
        """Write the sheet atomically."""
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(self.to_json(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)

    @classmethod
    def load(cls, path: Path) -> ReviewSheet:
        """Read a sheet from disk."""
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as problem:
            raise ReviewError(f"cannot read {path}: {problem}") from None
        return cls.from_json(document)


def _known(version: Version, name: str) -> Field:
    if name not in version.fields:
        raise ReviewError(f"unknown field {name!r}; the fields are {', '.join(FIELDS)}")
    return version.fields[name]


def _window(window: Any) -> list[Any]:
    try:
        start, end, reason = float(window[0]), float(window[1]), str(window[2])
    except (TypeError, ValueError, IndexError):
        raise ReviewError(f"a window is [start_t, end_t, reason]: {window!r}") from None
    if end < start:
        raise ReviewError(f"a window cannot end before it starts: {window!r}")
    return [start, end, reason]
