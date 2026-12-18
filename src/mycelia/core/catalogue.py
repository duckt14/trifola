# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Catalogues of motifs: what an organism repeats, kept across projects.

A *catalogue* is a folder of entries, outside every project: what is found
in one project is compared with what was found in others, by its author or
by other people. The user's own catalogue is written by them; catalogues
received from others are kept as they came, read-only, with their
provenance, and are consulted alongside it.

An **entry** is a family of motifs found beyond chance: its prototype (the
shape, or the pattern of intervals) and how much its members vary around
it, with everything needed to understand it and to compare it fairly:

* the **taxon** of the organism it was found in (kind, genus, species, or
  *not identified yet* with a description), from its campaign's
  description (:mod:`mycelia.core.organisms`);
* the **method**: how the motif was computed (the node and its major
  version, the comparison, the series it was found in, the signature's
  points). Two entries are compared only when their methods are the same:
  a shape found in a state index and one found in an activity index are
  not the same kind of thing;
* the **evidence** that it is not chance, its **context** (an hour it
  prefers), the **detector** a device can run, and its **provenance**
  (who, when, from which project, sessions and, if shared, which package).

An entry is never overwritten: a change (a new name, a note, retiring it)
adds a version, and every version stays in its file. Retiring an entry keeps
it, marked, with the reason.

A **sighting** is a later match of a new motif with an entry: when, in which
organism and sessions, how close, and how likely such a closeness is by
chance. Sightings never change the entry; they add up, and say how far it
holds (:func:`credibility`): found once, found again in the same organism,
seen in other organisms of the species, seen by other people.

On disk (``docs/CATALOGUE.md``)::

    catalogues/
      mine/                       the user's own catalogue
        catalogue.json            "format": "mycelia-catalogue"
        entries/<id>.json         one entry and all its versions
        sightings/<id>.json       the sightings of an entry, any catalogue's
      received/<name>/            catalogues received, as they came
"""

from __future__ import annotations

import json
import shutil
import uuid
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from mycelia.core import package, revisions, settings
from mycelia.core.organisms import KIND_TITLES, Organism
from mycelia.core.revisions import Revision

FORMAT_NAME = "mycelia-catalogue"
ENTRY_FORMAT = "mycelia-catalogue-entry"
SIGHTINGS_FORMAT = "mycelia-catalogue-sightings"
REPRODUCTIONS_FORMAT = "mycelia-catalogue-reproductions"
MARKER = "catalogue.json"
MINE = "mine"
MINE_NAME = "My catalogue"
RECEIVED = "received"

MOTIF_KINDS = ("shape", "rhythm")
"""What an entry holds: a ``shape`` of the signal or of its activity, or a
``rhythm``, a pattern of intervals between events."""

MOTIF_KIND_WORDS = {"shape": "a shape", "rhythm": "a rhythm of pulses"}

STATUSES = ("catalogued", "retired")
"""An entry is catalogued, or retired (kept, marked, with the reason)."""

LEVELS = ("species", "genus", "kind")
"""How closely two taxa agree, from the closest."""


class CatalogueError(ValueError):
    """A catalogue or an entry that cannot be read or written."""


def now() -> str:
    """The moment, in UTC, as entries record it."""
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def catalogues_folder() -> Path:
    """Where the catalogues live: beside the user's settings, outside projects."""
    return settings.settings_path().parent / "catalogues"


# ----------------------------------------------------------------- pieces --


@dataclass(frozen=True)
class Taxon:
    """What kind of organism a motif was found in, as closely as known."""

    kind: str = ""
    """As in organism descriptions: fungus, plant, lichen, … or none."""
    genus: str = ""
    species: str = ""
    """The specific epithet (``commune`` of *Schizophyllum commune*)."""
    unidentified: bool = False
    description: str = ""

    @classmethod
    def of(cls, organism: Organism) -> Taxon:
        """The taxon an organism's description gives.

        ``Schizophyllum commune`` gives genus and species; ``Pleurotus sp.``
        the genus only; an organism not identified yet, its description.
        """
        if organism.unidentified or organism.is_control:
            return cls(
                organism.kind, unidentified=True, description=organism.description
            )
        words = organism.scientific_name.split()
        genus = words[0] if words else ""
        species = ""
        if len(words) > 1 and words[1].lower().rstrip(".") not in ("sp", "spp", "cf"):
            species = words[1]
        return cls(organism.kind, genus, species)

    def name(self) -> str:
        """``Schizophyllum commune``, ``Pleurotus sp.``, ``fungus, not identified``."""
        if self.genus and self.species:
            return f"{self.genus} {self.species}"
        if self.genus:
            return f"{self.genus} sp."
        kind = KIND_TITLES.get(self.kind, "an organism").lower()
        return f"{kind}, not identified"

    def shared_level(self, other: Taxon) -> str | None:
        """The closest level two taxa share, or ``None``."""
        if not self.kind or self.kind != other.kind:
            return None
        if self.genus and self.genus.lower() == other.genus.lower():
            if self.species and self.species.lower() == other.species.lower():
                return "species"
            return "genus"
        return "kind"


@dataclass(frozen=True)
class Method:
    """How a motif was computed: what makes two entries comparable."""

    node: str
    """The node that found it: ``mycelia.motifs.motif_search``."""
    version: str
    """The node's major version: methods differ when it changes."""
    compare: str
    """What counts as alike: ``shape``, ``centred`` or ``raw``."""
    series: str
    """What it was found in, as the search names it.

    For example ``dispersion (MAD), windows of 600 s``.
    """
    points: int
    """Points of the signature."""

    def key(self) -> str:
        """One line that is equal for, and only for, comparable methods."""
        return f"{self.node}@{self.version}|{self.compare}|{self.series}|{self.points}"

    def comparable(self, other: Method) -> bool:
        """Whether motifs computed this way and the other can be compared."""
        return self.key() == other.key()

    def words(self) -> str:
        """The method in a sentence."""
        return (
            f"found by {self.node} (version {self.version}) in {self.series}, "
            f"compared by {self.compare}, signature of {self.points} points"
        )


@dataclass(frozen=True)
class Prototype:
    """The family's typical motif, and how much its members vary."""

    values: tuple[float, ...]
    """The signature of the family's typical member (its medoid)."""
    spread: tuple[float, ...] = ()
    """How far members lie from it, point by point (empty if unknown)."""
    duration_s: tuple[float, float, float] = (0.0, 0.0, 0.0)
    """Shortest, median and longest member, in seconds."""
    members: int = 0
    """Motifs in the family."""
    occurrences: int = 0
    """Times the family's motifs occur."""


@dataclass(frozen=True)
class Evidence:
    """Why the family is not chance."""

    test: str
    outcome: str
    p: float | None = None
    surrogates: int = 0
    words: str = ""
    """The verdict as the node said it."""


@dataclass(frozen=True)
class Provenance:
    """Who found the motif, when, and where it comes from."""

    author: str
    author_identifier: str = ""
    found_at: str = ""
    project: str = ""
    sessions: tuple[str, ...] = ()
    organism: str = ""
    """The organism's name in its project (its campaign)."""
    package: str = ""
    """Where the data can be had: a published package's address, if shared."""
    written_by: str = ""
    """``MYCELIA 0.x``."""


@dataclass(frozen=True)
class Entry:
    """One version of a catalogue entry."""

    id: str
    name: str
    motif: str
    taxon: Taxon
    method: Method
    prototype: Prototype
    evidence: Evidence
    provenance: Provenance
    context: str = ""
    """An hour or a condition the family prefers, in words, if found."""
    detector: dict[str, Any] = field(default_factory=dict)
    """What *Motif detector export* gives a device for this family."""
    status: str = "catalogued"
    retired_because: str = ""
    notes: str = ""
    version: int = 1
    changed_at: str = ""
    changed_because: str = "found"

    def __post_init__(self) -> None:
        if self.motif not in MOTIF_KINDS:
            raise CatalogueError(
                f"unknown motif {self.motif!r}: {', '.join(MOTIF_KINDS)}"
            )
        if self.status not in STATUSES:
            raise CatalogueError(
                f"unknown status {self.status!r}: {', '.join(STATUSES)}"
            )

    @property
    def retired(self) -> bool:
        """Whether the entry is retired."""
        return self.status == "retired"

    def title(self) -> str:
        """``Rise and slow fall, a shape of Schizophyllum commune``."""
        return f"{self.name}, {MOTIF_KIND_WORDS[self.motif]} of {self.taxon.name()}"

    def changed(self, because: str, when: str | None = None, **values: Any) -> Entry:
        """The next version, with some fields changed and the reason.

        Only what a person may change is accepted: the name, the notes, the
        context, the package's address, retiring and its reason.
        """
        allowed = {"name", "notes", "context", "status", "retired_because", "package"}
        unknown = set(values) - allowed
        if unknown:
            raise CatalogueError(
                f"cannot change {', '.join(sorted(unknown))}: an entry's finding stays "
                "as it was found; catalogue a new entry instead"
            )
        if not because.strip():
            raise CatalogueError("say why the entry changes")
        provenance = self.provenance
        if "package" in values:
            provenance = replace(provenance, package=str(values.pop("package")))
        return replace(
            self,
            **values,
            provenance=provenance,
            version=self.version + 1,
            changed_at=when or now(),
            changed_because=because.strip(),
        )

    def retire(self, because: str, when: str | None = None) -> Entry:
        """The next version, retired, with the reason (kept in the catalogue)."""
        if not because.strip():
            raise CatalogueError("say why the entry is retired")
        return self.changed(
            f"retired: {because.strip()}",
            when,
            status="retired",
            retired_because=because.strip(),
        )

    def to_json(self) -> dict[str, Any]:
        """The version as a JSON-serialisable mapping."""
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Entry:
        """Read what :meth:`to_json` wrote.

        Fields this build does not know (from a later minor revision) are
        skipped.
        """
        try:
            parts: dict[str, Any] = {
                "taxon": _known(Taxon, data["taxon"]),
                "method": _known(Method, data["method"]),
                "prototype": _known(Prototype, data["prototype"]),
                "evidence": _known(Evidence, data["evidence"]),
                "provenance": _known(Provenance, data["provenance"]),
            }
            for name in ("values", "spread", "duration_s"):
                parts["prototype"] = replace(
                    parts["prototype"],
                    **{
                        name: tuple(float(v) for v in getattr(parts["prototype"], name))
                    },
                )
            parts["provenance"] = replace(
                parts["provenance"], sessions=tuple(parts["provenance"].sessions)
            )
            simple = {
                k: v
                for k, v in data.items()
                if k in {f.name for f in fields(cls)} and k not in parts
            }
            return cls(**simple, **parts)
        except (KeyError, TypeError) as problem:
            raise CatalogueError(f"malformed entry: {problem}") from None


def _known(kind: type, data: dict[str, Any]) -> Any:
    names = {f.name for f in fields(kind)}
    return kind(**{k: v for k, v in data.items() if k in names})


@dataclass(frozen=True)
class Sighting:
    """A later match of a motif with an entry."""

    entry: str
    """The entry's id."""
    catalogue: str
    """The id of the catalogue the entry belongs to."""
    id: str
    seen_at: str
    taxon: Taxon
    level: str
    """How closely its taxon agrees with the entry's: species, genus, kind."""
    distance: float
    """How far the motif lies from the prototype, as the method measures."""
    p: float | None
    """How often a motif made by chance would come as close."""
    provenance: Provenance
    entry_version: int = 1
    notes: str = ""

    def to_json(self) -> dict[str, Any]:
        """The sighting as a JSON-serialisable mapping."""
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Sighting:
        """Read what :meth:`to_json` wrote."""
        try:
            provenance = _known(Provenance, data["provenance"])
            provenance = replace(provenance, sessions=tuple(provenance.sessions))
            simple = {
                k: v
                for k, v in data.items()
                if k in {f.name for f in fields(cls)}
                and k not in ("taxon", "provenance")
            }
            return cls(
                **simple, taxon=_known(Taxon, data["taxon"]), provenance=provenance
            )
        except (KeyError, TypeError) as problem:
            raise CatalogueError(f"malformed sighting: {problem}") from None


@dataclass(frozen=True)
class Reproduction:
    """The analysis an entry rests on, done again by someone on the same data.

    A sighting finds the same phenomenon in new data; a reproduction does the
    same calculation on the same data (from a discovery package, see
    :mod:`mycelia.engine.reproduction`), and checks the work. ``level`` is
    how close it came: ``identical``, ``equivalent``, ``confirmed`` or
    ``different``; ``held`` whether the claim resting on the entry held.
    """

    entry: str
    catalogue: str
    id: str
    at: str
    level: str
    held: bool
    discovery: str
    """The discovery's id."""
    discovery_version: int
    author: str
    author_identifier: str = ""
    notes: str = ""

    def to_json(self) -> dict[str, Any]:
        """The reproduction as JSON."""
        return asdict(self)

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Reproduction:
        """Read what :meth:`to_json` wrote."""
        try:
            return _known(cls, data)  # type: ignore[no-any-return]
        except TypeError as problem:
            raise CatalogueError(f"malformed reproduction: {problem}") from None


@dataclass(frozen=True)
class Credibility:
    """How far an entry holds, counted from its finding and its sightings."""

    organisms: int
    sessions: int
    people: int
    sightings: int
    words: str
    reproduced: int = 0
    """People who did the analysis again and found the claim held."""
    unconfirmed: int = 0
    """Reproductions in which it did not hold."""


def credibility(
    entry: Entry,
    sightings: Iterable[Sighting],
    catalogue: str = "",
    reproductions: Iterable[Reproduction] = (),
) -> Credibility:
    """Count the organisms, sessions and people an entry was seen in, and say it.

    ``catalogue``, the id of the entry's catalogue, keeps only the sightings
    (and reproductions) of that catalogue's entry (an empty one keeps every
    one of the id). Reproductions are said apart: people who did the same
    analysis on the same data and found that it held, and how many times it
    did not.

    Only sightings at the level of the species (or of the genus, for an
    entry known only by its genus) count as the same organism kind; the
    others are reported, not counted.
    """
    found = entry.provenance
    organisms = {(found.author, found.project, found.organism)}
    sessions = {(found.project, s) for s in found.sessions}
    people = {found.author}
    counted = 0
    close = "species" if entry.taxon.species else "genus"
    for sighting in sightings:
        if sighting.entry != entry.id:
            continue
        if catalogue and sighting.catalogue != catalogue:
            continue
        if LEVELS.index(sighting.level) > LEVELS.index(close):
            continue
        counted += 1
        seen = sighting.provenance
        organisms.add((seen.author, seen.project, seen.organism))
        sessions.update((seen.project, s) for s in seen.sessions)
        people.add(seen.author)
    o, s, p = len(organisms), len(sessions), len(people)
    if counted == 0:
        words = "found once, not yet seen again"
    elif o == 1:
        words = f"found again in the same organism ({s} sessions)"
    else:
        where = entry.taxon.name()
        words = f"seen in {o} organisms of {where}, in {s} sessions"
    if p > 1:
        words += f", by {p} people"
    mine = [
        r
        for r in reproductions
        if r.entry == entry.id and (not catalogue or r.catalogue == catalogue)
    ]
    held = len({r.author for r in mine if r.held})
    failed = sum(1 for r in mine if not r.held)
    if held:
        words += f"; reproduced by {held} {'person' if held == 1 else 'people'}"
    if failed:
        words += (
            f"; {failed} reproduction{'' if failed == 1 else 's'} did not confirm it"
        )
    return Credibility(o, s, p, counted, words, held, failed)


# -------------------------------------------------------------- catalogue --


@dataclass(frozen=True)
class Owner:
    """Who keeps a catalogue."""

    name: str = ""
    identifier: str = ""


class Catalogue:
    """One catalogue on disk: its entries, every version, and the sightings."""

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        document = self._document()
        self.id = str(document["id"])
        self.name = str(document.get("name", self.folder.name))
        owner = document.get("owner") or {}
        self.owner = Owner(str(owner.get("name", "")), str(owner.get("identifier", "")))
        self.created_at = str(document.get("created_at", ""))
        self.received_from = str(document.get("received_from", ""))
        self.read_only = bool(document.get("read_only", False))

    @classmethod
    def create(
        cls,
        folder: Path,
        name: str,
        owner: Owner | None = None,
        read_only: bool = False,
    ) -> Catalogue:
        """A new, empty catalogue in ``folder``."""
        folder = Path(folder)
        if (folder / MARKER).exists():
            raise CatalogueError(f"{folder} already holds a catalogue")
        (folder / "entries").mkdir(parents=True, exist_ok=True)
        (folder / "sightings").mkdir(exist_ok=True)
        _write(
            folder / MARKER,
            {
                "format": FORMAT_NAME,
                "revision": str(revisions.CATALOGUE),
                "id": uuid.uuid4().hex,
                "name": name,
                "owner": asdict(owner or Owner()),
                "created_at": now(),
                "read_only": read_only,
            },
        )
        return cls(folder)

    def _document(self) -> dict[str, Any]:
        document = _read(self.folder / MARKER, FORMAT_NAME)
        if "id" not in document:
            raise CatalogueError(f"{self.folder / MARKER} has no id")
        return document

    def _writable(self) -> None:
        if self.read_only:
            raise CatalogueError(
                f"the catalogue '{self.name}' was received from someone else: it is "
                "kept as it came; record your own findings in yours"
            )

    # entries

    def ids(self) -> list[str]:
        """Every entry's id, in the order they were found."""
        found = []
        for path in (self.folder / "entries").glob("*.json"):
            found.append((self.versions(path.stem)[0].provenance.found_at, path.stem))
        return [i for _, i in sorted(found)]

    def versions(self, entry_id: str) -> list[Entry]:
        """Every version of an entry, oldest first."""
        path = self.folder / "entries" / f"{entry_id}.json"
        if not path.is_file():
            raise CatalogueError(f"the catalogue '{self.name}' has no entry {entry_id}")
        document = _read(path, ENTRY_FORMAT)
        return [Entry.from_json(v) for v in document.get("versions", [])]

    def entry(self, entry_id: str) -> Entry:
        """An entry as it is now (its last version)."""
        return self.versions(entry_id)[-1]

    def entries(self, retired: bool = True) -> list[Entry]:
        """Every entry as it is now; without the retired ones if asked."""
        found = [self.entry(i) for i in self.ids()]
        return found if retired else [e for e in found if not e.retired]

    def add(self, entry: Entry) -> Entry:
        """Catalogue a new entry (its first version)."""
        self._writable()
        path = self.folder / "entries" / f"{entry.id}.json"
        if path.exists():
            raise CatalogueError(f"the catalogue already has an entry {entry.id}")
        if entry.version != 1:
            raise CatalogueError("a new entry starts at version 1")
        first = entry if entry.changed_at else replace(entry, changed_at=now())
        _write(path, _entry_document([first]))
        return first

    def update(self, entry: Entry) -> Entry:
        """Keep a new version of an entry: it must follow the last one."""
        self._writable()
        versions = self.versions(entry.id)
        if entry.version != versions[-1].version + 1:
            raise CatalogueError(
                f"entry {entry.id} is at version {versions[-1].version}: a change "
                f"must be version {versions[-1].version + 1}"
            )
        _write(
            self.folder / "entries" / f"{entry.id}.json",
            _entry_document([*versions, entry]),
        )
        return entry

    # sightings

    def sightings(self, entry_id: str | None = None) -> list[Sighting]:
        """The sightings recorded in this catalogue, of one entry or all."""
        found: list[Sighting] = []
        paths = (
            [self.folder / "sightings" / f"{entry_id}.json"]
            if entry_id
            else sorted((self.folder / "sightings").glob("*.json"))
        )
        for path in paths:
            if path.is_file():
                document = _read(path, SIGHTINGS_FORMAT)
                found.extend(
                    Sighting.from_json(s) for s in document.get("sightings", [])
                )
        return found

    def reproductions(self, entry_id: str | None = None) -> list[Reproduction]:
        """The reproductions recorded in this catalogue, of one entry or all."""
        folder = self.folder / "reproductions"
        paths = (
            [folder / f"{entry_id}.json"]
            if entry_id
            else sorted(folder.glob("*.json"))
            if folder.is_dir()
            else []
        )
        found: list[Reproduction] = []
        for path in paths:
            if path.is_file():
                document = _read(path, REPRODUCTIONS_FORMAT)
                found += [
                    Reproduction.from_json(r) for r in document.get("reproductions", [])
                ]
        return found

    def record_reproduction(self, reproduction: Reproduction) -> Reproduction:
        """Record a reproduction (of an entry of any catalogue)."""
        self._writable()
        known = self.reproductions(reproduction.entry)
        if any(r.id == reproduction.id for r in known):
            raise CatalogueError(
                f"reproduction {reproduction.id[:8]} is already recorded"
            )
        _write(
            self.folder / "reproductions" / f"{reproduction.entry}.json",
            {
                "format": REPRODUCTIONS_FORMAT,
                "revision": str(revisions.CATALOGUE),
                "entry": reproduction.entry,
                "catalogue": reproduction.catalogue,
                "reproductions": [r.to_json() for r in [*known, reproduction]],
            },
        )
        return reproduction

    def record(self, sighting: Sighting) -> Sighting:
        """Record a sighting (of an entry of any catalogue)."""
        self._writable()
        path = self.folder / "sightings" / f"{sighting.entry}.json"
        known = self.sightings(sighting.entry)
        if any(s.id == sighting.id for s in known):
            raise CatalogueError(f"sighting {sighting.id} is already recorded")
        _write(
            path,
            {
                "format": SIGHTINGS_FORMAT,
                "revision": str(revisions.CATALOGUE),
                "entry": sighting.entry,
                "catalogue": sighting.catalogue,
                "sightings": [s.to_json() for s in [*known, sighting]],
            },
        )
        return sighting


def _entry_document(versions: list[Entry]) -> dict[str, Any]:
    return {
        "format": ENTRY_FORMAT,
        "revision": str(revisions.CATALOGUE),
        "id": versions[-1].id,
        "versions": [v.to_json() for v in versions],
    }


def _write(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def _read(path: Path, kind: str) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as problem:
        raise CatalogueError(f"cannot read {path}: {problem}") from None
    if document.get("format") != kind:
        raise CatalogueError(f"{path} is not a {kind} file")
    found = Revision.parse(str(document.get("revision")))
    if not revisions.is_readable(found, revisions.CATALOGUE):
        raise CatalogueError(
            f"{path} is of revision {found}, which this build cannot read: "
            "update MYCELIA"
        )
    return dict(document)


# ---------------------------------------------------------- the library --


def mine(owner: Owner | None = None) -> Catalogue:
    """The user's own catalogue, made the first time it is asked for."""
    folder = catalogues_folder() / MINE
    if (folder / MARKER).is_file():
        return Catalogue(folder)
    return Catalogue.create(folder, MINE_NAME, owner)


def received() -> list[Catalogue]:
    """The catalogues received from others, by name."""
    base = catalogues_folder() / RECEIVED
    if not base.is_dir():
        return []
    found = []
    for folder in sorted(base.iterdir()):
        if (folder / MARKER).is_file():
            found.append(Catalogue(folder))
    return found


def every() -> list[Catalogue]:
    """The user's catalogue (if it exists yet), then those received."""
    own = catalogues_folder() / MINE
    first = [Catalogue(own)] if (own / MARKER).is_file() else []
    return first + received()


def find(name_or_id: str) -> Catalogue:
    """A catalogue by its name, its folder's name or its id."""
    if name_or_id == MINE:
        return mine()
    for catalogue in every():
        if name_or_id in (catalogue.name, catalogue.folder.name, catalogue.id):
            return catalogue
    raise CatalogueError(f"there is no catalogue {name_or_id!r}")


def find_entry(entry_id: str, within: str = "") -> tuple[Catalogue, Entry]:
    """An entry by its id or the start of it (8 characters do).

    ``within`` names the catalogue to look in (its name or id); every
    catalogue is searched when it is empty.
    """
    searched = [find(within)] if within else every()
    matches = [
        (c, i)
        for c in searched
        for i in c.ids()
        if i == entry_id or i.startswith(entry_id)
    ]
    if not matches:
        if within:
            raise CatalogueError(
                f"the catalogue '{searched[0].name}' has no entry {entry_id!r}"
            )
        raise CatalogueError(f"no catalogue has an entry {entry_id!r}")
    if len(matches) > 1:
        names = sorted({c.name for c, _ in matches})
        raise CatalogueError(
            f"{entry_id!r} names {len(matches)} entries (in {', '.join(names)}): "
            "give more of the id, or name the catalogue with --catalogue"
        )
    catalogue, found = matches[0]
    return catalogue, catalogue.entry(found)


def all_sightings() -> list[Sighting]:
    """Every sighting in every catalogue."""
    return [s for c in every() for s in c.sightings()]


def all_reproductions() -> list[Reproduction]:
    """Every reproduction in every catalogue."""
    return [r for c in every() for r in c.reproductions()]


def receive(path: Path) -> Catalogue:
    """Keep a catalogue someone shared (its folder or its ``.zip``), read-only.

    Every file is checked against its SHA-256 first. A catalogue received
    again (the same id) replaces the copy received before; the user's own
    catalogue is never replaced.

    Raises:
        CatalogueError: If it is not a catalogue, changed since it was
            written, or is the user's own.
    """
    path = Path(path)
    base = catalogues_folder() / RECEIVED
    base.mkdir(parents=True, exist_ok=True)
    try:
        with _Staging(base) as staging:
            folder = (
                package.unpack(path, staging, marker=MARKER)
                if package.is_archive(path)
                else path
            )
            package.check(folder)
            incoming = Catalogue(folder)
            own = catalogues_folder() / MINE
            if (own / MARKER).is_file() and Catalogue(own).id == incoming.id:
                raise CatalogueError(
                    "this is your own catalogue: it is not received again"
                )
            target = base / package_name(incoming)
            for other in received():
                if other.id == incoming.id:
                    shutil.rmtree(other.folder)
            if target.exists():
                target = base / f"{target.name}_{incoming.id[:8]}"
            shutil.copytree(folder, target)
    except package.PackageError as problem:
        raise CatalogueError(str(problem)) from None
    document = json.loads((target / MARKER).read_text(encoding="utf-8"))
    document["read_only"] = True
    document["received_from"] = (
        document.get("received_from")
        or ", ".join(document.get("shared_by") or [])
        or incoming.owner.name
        or path.name
    )
    document["received_at"] = now()
    _write(target / MARKER, document)
    return Catalogue(target)


def package_name(catalogue: Catalogue) -> str:
    """A folder name for a catalogue: its name, letters and digits only."""
    cleaned = "".join(c if c.isalnum() or c in "-_" else "_" for c in catalogue.name)
    return cleaned.strip("_") or catalogue.id[:8]


class _Staging:
    """A folder that goes away afterwards, beside where catalogues are kept."""

    def __init__(self, base: Path) -> None:
        self.path = base / f".incoming-{uuid.uuid4().hex[:8]}"

    def __enter__(self) -> Path:
        self.path.mkdir(parents=True)
        return self.path

    def __exit__(self, *_: object) -> None:
        shutil.rmtree(self.path, ignore_errors=True)


def new_id() -> str:
    """An id for a new entry or sighting."""
    return uuid.uuid4().hex
