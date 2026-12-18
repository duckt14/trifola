# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Campaigns: one organism across sessions (design, section 3).

A single session is a campaign of one session. A campaign links the
recordings of the same organism through the sessions; MYCELIA proposes the
links from the organism's name and the node's MAC address in the manifests,
and the user confirms them. Between two sessions there is always a declared
gap, never an assumed continuity, even when the times meet.

On disk: ``campaigns.json``, ``"format": "mycelia-campaigns"``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from enum import StrEnum
from itertools import pairwise
from pathlib import Path
from typing import Any

from mycelia.core import revisions
from mycelia.core.model import Session
from mycelia.core.revisions import Revision

FORMAT_NAME = "mycelia-campaigns"


class CampaignError(ValueError):
    """A campaign file that cannot be read, or an invalid change."""


class Basis(StrEnum):
    """Why a recording is proposed for a campaign."""

    NAME_AND_MAC = "organism name and MAC address"
    NAME = "organism name only"
    MAC = "MAC address only"
    NEW = "no campaign matches"


@dataclass(frozen=True)
class Member:
    """A recording that is part of a campaign."""

    session: str
    node: int
    mac: str | None
    start_t: float
    end_t: float
    confirmed: bool = False


@dataclass(frozen=True)
class Campaign:
    """An organism followed across sessions, members in time order."""

    name: str
    organism: str
    members: tuple[Member, ...] = ()

    @property
    def macs(self) -> set[str]:
        """Every MAC address among the members."""
        return {m.mac for m in self.members if m.mac}

    @property
    def confirmed(self) -> bool:
        """Whether every member link is confirmed."""
        return all(m.confirmed for m in self.members)

    def gaps(self) -> list[tuple[Member, Member, float]]:
        """The declared gap between each pair of consecutive members, in seconds.

        A negative duration means the sessions overlap in time.
        """
        ordered = sorted(self.members, key=lambda m: m.start_t)
        return [(a, b, b.start_t - a.end_t) for a, b in pairwise(ordered)]


@dataclass(frozen=True)
class Match:
    """A proposal: put this recording in this campaign (or in a new one)."""

    member: Member
    organism: str
    campaign: str | None
    basis: Basis


def _same_name(a: str, b: str) -> bool:
    return " ".join(a.split()).casefold() == " ".join(b.split()).casefold()


@dataclass(frozen=True)
class Campaigns:
    """Every campaign of a project."""

    campaigns: tuple[Campaign, ...] = ()

    def get(self, name: str) -> Campaign | None:
        """A campaign by name."""
        return next((c for c in self.campaigns if c.name == name), None)

    def containing(self, session: str, node: int) -> Campaign | None:
        """The campaign that already holds this recording, if any."""
        return next(
            (
                c
                for c in self.campaigns
                if any(m.session == session and m.node == node for m in c.members)
            ),
            None,
        )

    def propose(self, session: Session) -> list[Match]:
        """A proposal for each recording of the session not yet in a campaign."""
        matches: list[Match] = []
        for number, recording in sorted(session.recordings.items()):
            if self.containing(session.name, number) is not None:
                continue
            organism = recording.organism or f"node {number}"
            samples = recording.samples
            member = Member(
                session=session.name,
                node=number,
                mac=recording.mac,
                start_t=float(samples["t_unix"].iloc[0])
                if len(samples)
                else session.start_t,
                end_t=float(samples["t_unix"].iloc[-1])
                if len(samples)
                else session.start_t,
            )
            by_name = [c for c in self.campaigns if _same_name(c.organism, organism)]
            by_mac = [
                c for c in self.campaigns if recording.mac and recording.mac in c.macs
            ]
            both = [c for c in by_name if c in by_mac]
            if both:
                chosen, basis = both[0], Basis.NAME_AND_MAC
            elif by_name:
                chosen, basis = by_name[0], Basis.NAME
            elif by_mac:
                chosen, basis = by_mac[0], Basis.MAC
            else:
                matches.append(Match(member, organism, None, Basis.NEW))
                continue
            matches.append(Match(member, organism, chosen.name, basis))
        return matches

    def apply(self, match: Match, confirmed: bool = False) -> Campaigns:
        """Add the proposed member, creating the campaign if needed."""
        member = replace(match.member, confirmed=confirmed)
        if self.containing(member.session, member.node) is not None:
            raise CampaignError(
                f"{member.session} node {member.node} is already in a campaign"
            )
        if match.campaign is None:
            name = self._free_name(match.organism)
            return replace(
                self,
                campaigns=(*self.campaigns, Campaign(name, match.organism, (member,))),
            )
        target = self.get(match.campaign)
        if target is None:
            raise CampaignError(f"there is no campaign {match.campaign!r}")
        members = tuple(sorted((*target.members, member), key=lambda m: m.start_t))
        return self._replace(target, replace(target, members=members))

    def confirm(self, session: str, node: int) -> Campaigns:
        """Confirm the link of one recording to its campaign."""
        target = self.containing(session, node)
        if target is None:
            raise CampaignError(f"{session} node {node} is in no campaign")
        members = tuple(
            replace(m, confirmed=True) if (m.session, m.node) == (session, node) else m
            for m in target.members
        )
        return self._replace(target, replace(target, members=members))

    def _replace(self, old: Campaign, new: Campaign) -> Campaigns:
        return replace(
            self, campaigns=tuple(new if c is old else c for c in self.campaigns)
        )

    def _free_name(self, organism: str) -> str:
        name, n = organism, 2
        while self.get(name) is not None:
            name, n = f"{organism} ({n})", n + 1
        return name

    # --------------------------------------------------------------- disk --

    def to_json(self) -> dict[str, Any]:
        """The campaigns as a JSON-serialisable mapping."""
        return {
            "format": FORMAT_NAME,
            "revision": str(revisions.CAMPAIGN),
            "campaigns": [
                {
                    "name": c.name,
                    "organism": c.organism,
                    "members": [
                        {
                            "session": m.session,
                            "node": m.node,
                            "mac": m.mac,
                            "start_t": m.start_t,
                            "end_t": m.end_t,
                            "confirmed": m.confirmed,
                        }
                        for m in c.members
                    ],
                }
                for c in self.campaigns
            ],
        }

    @classmethod
    def from_json(cls, document: dict[str, Any]) -> Campaigns:
        """Read what :meth:`to_json` wrote, by the rule of revisions."""
        if document.get("format") != FORMAT_NAME:
            raise CampaignError(
                f"not a campaigns file: format {document.get('format')!r}"
            )
        found = Revision.parse(str(document.get("revision")))
        if not revisions.is_readable(found, revisions.CAMPAIGN):
            raise CampaignError(
                f"campaigns revision {found} cannot be read by this build"
            )
        try:
            return cls(
                tuple(
                    Campaign(
                        name=str(c["name"]),
                        organism=str(c["organism"]),
                        members=tuple(
                            Member(
                                str(m["session"]),
                                int(m["node"]),
                                m.get("mac"),
                                float(m["start_t"]),
                                float(m["end_t"]),
                                bool(m["confirmed"]),
                            )
                            for m in c["members"]
                        ),
                    )
                    for c in document["campaigns"]
                )
            )
        except (KeyError, TypeError, ValueError) as problem:
            raise CampaignError(f"malformed campaigns file: {problem}") from None

    def save(self, path: Path) -> None:
        """Write atomically."""
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(self.to_json(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)

    @classmethod
    def load(cls, path: Path) -> Campaigns:
        """Read from disk; a missing file is an empty set of campaigns."""
        if not path.is_file():
            return cls()
        try:
            return cls.from_json(json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError) as problem:
            raise CampaignError(f"cannot read {path}: {problem}") from None
