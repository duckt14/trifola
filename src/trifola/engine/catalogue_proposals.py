# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""What runs propose for the catalogue, waiting in the project for a person.

*Catalogue propose* and *Catalogue match* only propose: an entry (a family
found beyond chance) or a sighting (a family that matches a catalogued
entry). After every run, the engine gathers their proposals into the
project's ``catalogue/proposals.json`` (``trifola-catalogue-proposals``
1.0); a person then accepts an entry (with a name of their own), records a
sighting, or declines either with a reason. Nothing reaches the user's
catalogue without that decision (``docs/CATALOGUE.md``).

A proposal is known by its id, the same whenever the same thing is
proposed again: running a patch twice does not propose twice, and a
decision stays.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trifola import __version__
from trifola.core import catalogue as catalogues
from trifola.core import revisions
from trifola.core.catalogue import CatalogueError, Entry, Sighting
from trifola.core.revisions import Revision

FORMAT_NAME = "trifola-catalogue-proposals"
FOLDER = "catalogue"
FILE = "proposals.json"
KINDS = ("entry", "sighting")
STATES = ("open", "accepted", "recorded", "declined")


@dataclass(frozen=True)
class Proposal:
    """An entry or a sighting a run proposed."""

    id: str
    kind: str
    draft: dict[str, Any]
    patch: str
    node: str
    found_at: str
    project: str
    needs: str = ""
    """Why it cannot be accepted as it is (empty when it can)."""
    state: str = "open"
    decided_at: str = ""
    reason: str = ""
    name: str = ""
    """The name it was catalogued with, once accepted."""
    extra: dict[str, Any] = field(default_factory=dict)
    """For a sighting: the entry's name and catalogue's name, q."""
    fingerprint: str = ""
    """The proposing node's fingerprint in that run: the same result, run
    again from the cache, is known by it."""

    def title(self) -> str:
        """A line for a list."""
        if self.kind == "entry":
            prototype = self.draft.get("prototype") or {}
            from trifola_sdk.catalogue import taxon_name

            organism = (
                taxon_name(self.draft["taxon"])
                if self.draft.get("taxon")
                else "organism not described"
            )
            return (
                f"new entry: {self.name or self.draft.get('name', '')} "
                f"({organism}, {prototype.get('members', 0)} motifs)"
            )
        return (
            f"sighting of '{self.extra.get('entry_name', '')}' "
            f"({self.extra.get('catalogue_name', '')}, same {self.draft.get('level')}, "
            f"q = {float(self.extra.get('q', 0)):.3g})"
        )


def path_of(project: Path) -> Path:
    """Where a project keeps its proposals."""
    return Path(project) / FOLDER / FILE


def load(project: Path) -> list[Proposal]:
    """Every proposal of a project, oldest first."""
    path = path_of(project)
    if not path.is_file():
        return []
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as problem:
        raise CatalogueError(f"cannot read {path}: {problem}") from None
    if document.get("format") != FORMAT_NAME:
        raise CatalogueError(f"{path} is not a {FORMAT_NAME} file")
    found = Revision.parse(str(document.get("revision")))
    if not revisions.is_readable(found, revisions.CATALOGUE):
        raise CatalogueError(f"{path} is of revision {found}: update TRIFOLA")
    names = {f.name for f in Proposal.__dataclass_fields__.values()}
    return [
        Proposal(**{k: v for k, v in p.items() if k in names})
        for p in document.get("proposals", [])
    ]


def save(project: Path, proposals: list[Proposal]) -> None:
    """Write a project's proposals."""
    path = path_of(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(
            {
                "format": FORMAT_NAME,
                "revision": str(revisions.CATALOGUE),
                "proposals": [p.__dict__ for p in proposals],
            },
            indent=1,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def collect(result: Any, project: Path) -> list[Proposal]:
    """Gather what a run proposed; return the proposals that are new.

    A proposal already there keeps its decision; an open one takes the
    newest draft.
    """
    from trifola.engine.runner import FINISHED_OK

    known = {p.id: p for p in load(project)}
    order = list(known)
    new: list[Proposal] = []
    started = result.started.astimezone(UTC).replace(microsecond=0).isoformat()
    for key, planned in result.plan.nodes.items():
        if result.outcomes[key].state not in FINISHED_OK:
            continue
        for pin, spec in planned.declaration.outputs.items():
            if spec.type != "Table":
                continue
            try:
                table = result.output(key, pin)
            except LookupError:
                continue
            kind = {"proposals": "entry", "sightings": "sighting"}.get(
                str(table.meta.get("catalogue", ""))
            )
            if kind is None:
                continue
            for row in table.data.to_pylist():
                column = "entry" if kind == "entry" else "sighting_json"
                draft = json.loads(row[column])
                proposal = Proposal(
                    id=str(draft["id"]),
                    kind=kind,
                    draft=draft,
                    patch=result.plan.patch.name,
                    node=key,
                    found_at=started,
                    project=Path(project).name,
                    fingerprint=str(getattr(planned, "fingerprint", "") or ""),
                    needs=str(row.get("needs") or ""),
                    extra={
                        k: row[k]
                        for k in ("entry_name", "catalogue_name", "q", "family")
                        if k in row
                    },
                )
                earlier = known.get(proposal.id)
                if earlier is None:
                    known[proposal.id] = proposal
                    order.append(proposal.id)
                    new.append(proposal)
                elif earlier.state == "open":
                    known[proposal.id] = replace(
                        earlier, draft=draft, needs=proposal.needs, extra=proposal.extra
                    )
    if new or known:
        save(project, [known[i] for i in order])
    return new


def find(project: Path, proposal_id: str) -> tuple[list[Proposal], int]:
    """All proposals and the position of one, by its id or the start of it."""
    proposals = load(project)
    matches = [i for i, p in enumerate(proposals) if p.id.startswith(proposal_id)]
    if not matches:
        raise CatalogueError(f"the project has no proposal {proposal_id!r}")
    if len(matches) > 1:
        raise CatalogueError(
            f"{proposal_id!r} names {len(matches)} proposals: give more"
        )
    return proposals, matches[0]


def default_author() -> tuple[str, str]:
    """Who to credit when nobody is named.

    The keeper of the user's catalogue, or else the first author remembered
    for sharing; empty when neither is known.
    """
    from trifola.core import settings

    own = catalogues.catalogues_folder() / catalogues.MINE
    if (own / catalogues.MARKER).is_file():
        owner = catalogues.Catalogue(own).owner
        if owner.name:
            return owner.name, owner.identifier
    remembered = (settings.get("sharing") or {}).get("authors") or []
    if remembered and remembered[0] and remembered[0][0]:
        first = remembered[0]
        return str(first[0]), str(first[1] if len(first) > 1 else "")
    return "", ""


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _open(proposal: Proposal) -> None:
    if proposal.state != "open":
        raise CatalogueError(
            f"proposal {proposal.id[:8]} was already {proposal.state} on "
            f"{proposal.decided_at[:10]}"
        )


def accept(
    project: Path,
    proposal_id: str,
    name: str,
    author: str,
    author_identifier: str = "",
    notes: str = "",
) -> Entry:
    """Catalogue a proposed entry in the user's catalogue, with its name.

    Raises:
        CatalogueError: If it is not an open entry proposal, cannot be
            accepted as it is, or nobody is named as its author.
    """
    proposals, at = find(project, proposal_id)
    proposal = proposals[at]
    if proposal.kind != "entry":
        raise CatalogueError("this is a sighting: record it (trifola catalogue record)")
    _open(proposal)
    if proposal.needs:
        raise CatalogueError(f"it cannot be accepted yet: {proposal.needs}")
    if not name.strip():
        raise CatalogueError("give the entry a name")
    if not author.strip():
        raise CatalogueError("say who found it (--author)")
    draft = json.loads(json.dumps(proposal.draft))
    draft["name"] = name.strip()
    draft["notes"] = notes.strip()
    draft["changed_at"] = _now()
    draft["provenance"] = {
        **draft.get("provenance", {}),
        "author": author.strip(),
        "author_identifier": author_identifier.strip(),
        "found_at": proposal.found_at,
        "project": proposal.project,
        "written_by": f"TRIFOLA {__version__}",
    }
    entry = Entry.from_json(draft)
    own = catalogues.mine(catalogues.Owner(author.strip(), author_identifier.strip()))
    own.add(entry)
    proposals[at] = replace(
        proposal, state="accepted", decided_at=draft["changed_at"], name=entry.name
    )
    save(project, proposals)
    return entry


def record(
    project: Path,
    proposal_id: str,
    author: str,
    notes: str = "",
) -> Sighting:
    """Record a proposed sighting in the user's catalogue.

    Raises:
        CatalogueError: If it is not an open sighting, or nobody is named.
    """
    proposals, at = find(project, proposal_id)
    proposal = proposals[at]
    if proposal.kind != "sighting":
        raise CatalogueError(
            "this is a new entry: accept it (trifola catalogue accept)"
        )
    _open(proposal)
    if not author.strip():
        raise CatalogueError("say who saw it (--author)")
    draft = json.loads(json.dumps(proposal.draft))
    draft["seen_at"] = proposal.found_at
    draft["notes"] = notes.strip()
    draft["provenance"] = {
        **draft.get("provenance", {}),
        "author": author.strip(),
        "found_at": proposal.found_at,
        "project": proposal.project,
        "written_by": f"TRIFOLA {__version__}",
    }
    sighting = Sighting.from_json(draft)
    catalogues.mine().record(sighting)
    proposals[at] = replace(proposal, state="recorded", decided_at=_now())
    save(project, proposals)
    return sighting


def decline(project: Path, proposal_id: str, because: str) -> Proposal:
    """Decline a proposal, with the reason; it stays, marked."""
    proposals, at = find(project, proposal_id)
    proposal = proposals[at]
    _open(proposal)
    if not because.strip():
        raise CatalogueError("say why it is declined (--because)")
    proposals[at] = replace(
        proposal, state="declined", decided_at=_now(), reason=because.strip()
    )
    save(project, proposals)
    return proposals[at]
