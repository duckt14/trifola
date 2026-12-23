# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""A catalogue of motifs, written so that anyone can read and check it.

The package of a catalogue is the catalogue's own folder (``catalogue.json``,
one file per entry with all its versions, the sightings) with what makes it
readable without TRIFOLA, as for recordings (:mod:`trifola.engine.sharing`):
plain tables of the entries, their prototypes, their versions and their
sightings, a ``README.md`` in words, the licence, a Croissant 1.1
description and the SHA-256 of every file. ``docs/CATALOGUE.md`` describes
it; :func:`trifola.core.catalogue.receive` keeps one received.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from trifola import __version__
from trifola.core import catalogue as catalogues
from trifola.core.catalogue import Catalogue, Entry, credibility
from trifola.engine import sharing
from trifola.engine.sharing import (
    CHECKSUMS,
    CONFORMS_TO,
    CONTEXT,
    CROISSANT,
    LICENCES,
    Author,
    SharingError,
    WrittenFile,
)
from trifola_sdk.wording import counted

ENTRY_COLUMNS = (
    ("entry", "sc:Text", "The entry's id (its file is entries/<id>.json)."),
    ("name", "sc:Text", "Its name."),
    (
        "motif",
        "sc:Text",
        "shape (of a series) or rhythm (of intervals between events).",
    ),
    ("status", "sc:Text", "catalogued, or retired (kept, with the reason)."),
    ("retired_because", "sc:Text", "Why it was retired, if it was."),
    ("kind", "sc:Text", "The organism's kind: fungus, plant, lichen…"),
    ("genus", "sc:Text", "Its genus, if known."),
    ("species", "sc:Text", "Its specific epithet, if known."),
    ("unidentified", "sc:Text", "yes while the organism is not identified."),
    ("organism_description", "sc:Text", "What it looks like, if not identified."),
    (
        "method",
        "sc:Text",
        "How the motif was computed, as one key: equal keys compare.",
    ),
    ("node", "sc:Text", "The node that found it."),
    ("node_version", "sc:Text", "That node's major version."),
    ("compare", "sc:Text", "What counted as alike."),
    ("series", "sc:Text", "What it was found in."),
    ("points", "sc:Integer", "Points of the signature."),
    ("shortest_s", "sc:Float", "The shortest member, seconds."),
    ("median_s", "sc:Float", "The median member, seconds."),
    ("longest_s", "sc:Float", "The longest member, seconds."),
    ("members", "sc:Integer", "Motifs in the family."),
    ("occurrences", "sc:Integer", "Times they occur."),
    ("test", "sc:Text", "The test against chance."),
    ("outcome", "sc:Text", "Its outcome."),
    ("p", "sc:Float", "Its p value, if it gives one."),
    ("context", "sc:Text", "An hour or a condition the family prefers, if found."),
    ("author", "sc:Text", "Who found it."),
    ("found_at", "sc:Text", "When, ISO 8601 in UTC."),
    ("project", "sc:Text", "In which project."),
    ("organism", "sc:Text", "The organism's name there."),
    ("sessions", "sc:Text", "The sessions, separated by '; '."),
    ("package", "sc:Text", "Where the data can be had, if shared."),
    ("version", "sc:Integer", "The entry's version."),
    ("sightings", "sc:Integer", "Sightings recorded here."),
    ("credibility", "sc:Text", "How far it holds, in words."),
)
PROTOTYPE_COLUMNS = (
    ("entry", "sc:Text", "The entry."),
    ("position", "sc:Integer", "The point of the signature, from 0."),
    ("value", "sc:Float", "The prototype's value there."),
    ("spread", "sc:Float", "How far members lie from it there (empty if unknown)."),
)
VERSION_COLUMNS = (
    ("entry", "sc:Text", "The entry."),
    ("version", "sc:Integer", "Its version, from 1."),
    ("changed_at", "sc:Text", "When, ISO 8601 in UTC."),
    ("changed_because", "sc:Text", "Why."),
    ("name", "sc:Text", "Its name in that version."),
    ("status", "sc:Text", "Its status in that version."),
)
SIGHTING_COLUMNS = (
    ("sighting", "sc:Text", "The sighting's id."),
    ("entry", "sc:Text", "The entry seen again."),
    ("catalogue", "sc:Text", "The id of the entry's catalogue."),
    ("seen_at", "sc:Text", "When, ISO 8601 in UTC."),
    ("level", "sc:Text", "How closely the organisms agree: species, genus, kind."),
    ("taxon", "sc:Text", "The organism it was seen in."),
    ("distance", "sc:Float", "How far from the prototype."),
    ("p", "sc:Float", "How often chance would come as close."),
    ("author", "sc:Text", "Who saw it."),
    ("project", "sc:Text", "In which project."),
    ("organism", "sc:Text", "The organism's name there."),
    ("sessions", "sc:Text", "The sessions, separated by '; '."),
)
TABLES = {
    "entries.csv": ("One row per entry, as it is now.", ENTRY_COLUMNS),
    "prototypes.csv": (
        "The prototype of every entry, point by point.",
        PROTOTYPE_COLUMNS,
    ),
    "versions.csv": (
        "Every version of every entry, and why it changed.",
        VERSION_COLUMNS,
    ),
    "sightings.csv": ("Every sighting recorded in the catalogue.", SIGHTING_COLUMNS),
}


@dataclass(frozen=True)
class CatalogueReport:
    """What :func:`write_catalogue` wrote."""

    folder: Path
    name: str
    """The catalogue's name in the package."""
    entries: int
    sightings: int
    files: tuple[WrittenFile, ...]

    @property
    def size(self) -> int:
        """Bytes, every file together."""
        return sum(f.size for f in self.files)


def duration(seconds: float) -> str:
    """A duration for a person: ``2.0 h``, ``50 min`` or ``40 s``."""
    if seconds >= 3600:
        return f"{seconds / 3600:.1f} h"
    if seconds >= 60:
        return f"{seconds / 60:.0f} min"
    return f"{seconds:.0f} s"


def _entry_row(entry: Entry, sightings: int, credible: str) -> dict[str, Any]:
    taxon, method, proto, found = (
        entry.taxon,
        entry.method,
        entry.prototype,
        entry.provenance,
    )
    return {
        "entry": entry.id,
        "name": entry.name,
        "motif": entry.motif,
        "status": entry.status,
        "retired_because": entry.retired_because,
        "kind": taxon.kind,
        "genus": taxon.genus,
        "species": taxon.species,
        "unidentified": "yes" if taxon.unidentified else "no",
        "organism_description": taxon.description,
        "method": method.key(),
        "node": method.node,
        "node_version": method.version,
        "compare": method.compare,
        "series": method.series,
        "points": method.points,
        "shortest_s": proto.duration_s[0],
        "median_s": proto.duration_s[1],
        "longest_s": proto.duration_s[2],
        "members": proto.members,
        "occurrences": proto.occurrences,
        "test": entry.evidence.test,
        "outcome": entry.evidence.outcome,
        "p": "" if entry.evidence.p is None else entry.evidence.p,
        "context": entry.context,
        "author": found.author,
        "found_at": found.found_at,
        "project": found.project,
        "organism": found.organism,
        "sessions": "; ".join(found.sessions),
        "package": found.package,
        "version": entry.version,
        "sightings": sightings,
        "credibility": credible,
    }


def problems(
    catalogue: Catalogue, authors: tuple[Author, ...], licence: str
) -> list[str]:
    """What stops a catalogue from being written, in words; empty when ready."""
    found = []
    if not any(a.name.strip() for a in authors):
        found.append("Name at least one author: who kept the catalogue.")
    if licence not in LICENCES:
        found.append(f"Choose a licence: {', '.join(LICENCES)} (not {licence!r}).")
    if not catalogue.ids():
        found.append(f"The catalogue '{catalogue.name}' has no entry yet.")
    return found


def write_catalogue(
    catalogue: Catalogue,
    folder: Path,
    authors: tuple[Author, ...],
    licence: str = "cc-by-4.0",
    when: datetime | None = None,
    name: str = "",
) -> CatalogueReport:
    """Write a catalogue as a package into ``folder`` (new or empty), and check it.

    The package carries ``name`` (by default the catalogue's own; the user's
    catalogue, simply "My catalogue" at home, leaves as "Catalogue of" its
    authors) and who shared it, when.

    Raises:
        SharingError: If :func:`problems` finds anything, the folder is not
            empty, or what was written does not check.
    """
    found = problems(catalogue, authors, licence)
    if found:
        raise SharingError(" ".join(found))
    folder = Path(folder)
    if folder.exists() and any(folder.iterdir()):
        raise SharingError(f"{folder} is not empty: choose a new or empty folder")
    moment = (when or datetime.now(UTC)).astimezone(UTC).replace(microsecond=0)
    folder.mkdir(parents=True, exist_ok=True)
    document = json.loads(
        (catalogue.folder / catalogues.MARKER).read_text(encoding="utf-8")
    )
    shared_name = name or catalogue.name
    if shared_name == catalogues.MINE_NAME:
        shared_name = "Catalogue of " + ", ".join(a.name for a in authors if a.name)
    document["name"] = shared_name
    document["shared_by"] = [a.name for a in authors if a.name.strip()]
    document["shared_at"] = moment.isoformat()
    (folder / catalogues.MARKER).write_text(
        json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    for part in ("entries", "sightings", "reproductions"):
        source = catalogue.folder / part
        (folder / part).mkdir(exist_ok=True)
        for path in sorted(source.glob("*.json")) if source.is_dir() else []:
            shutil.copy2(path, folder / part / path.name)

    sightings = catalogue.sightings()
    known = catalogues.all_sightings()
    every = known + [s for s in sightings if s not in known]
    redone = catalogues.all_reproductions()
    redone += [r for r in catalogue.reproductions() if r not in redone]
    entries = catalogue.entries()
    rows = []
    prototypes = []
    versions = []
    for entry in entries:
        own = [s for s in sightings if s.entry == entry.id]
        rows.append(
            _entry_row(
                entry, len(own), credibility(entry, every, catalogue.id, redone).words
            )
        )
        spread = entry.prototype.spread
        for position, value in enumerate(entry.prototype.values):
            prototypes.append(
                {
                    "entry": entry.id,
                    "position": position,
                    "value": value,
                    "spread": spread[position] if position < len(spread) else "",
                }
            )
        for version in catalogue.versions(entry.id):
            versions.append(
                {
                    "entry": entry.id,
                    "version": version.version,
                    "changed_at": version.changed_at,
                    "changed_because": version.changed_because,
                    "name": version.name,
                    "status": version.status,
                }
            )
    seen = [
        {
            "sighting": s.id,
            "entry": s.entry,
            "catalogue": s.catalogue,
            "seen_at": s.seen_at,
            "level": s.level,
            "taxon": s.taxon.name(),
            "distance": s.distance,
            "p": "" if s.p is None else s.p,
            "author": s.provenance.author,
            "project": s.provenance.project,
            "organism": s.provenance.organism,
            "sessions": "; ".join(s.provenance.sessions),
        }
        for s in sightings
    ]
    for name, data in (
        ("entries.csv", rows),
        ("prototypes.csv", prototypes),
        ("versions.csv", versions),
        ("sightings.csv", seen),
    ):
        columns = [c for c, _, _ in TABLES[name][1]]
        pd.DataFrame(data, columns=columns).to_csv(
            folder / name, index=False, lineterminator="\n"
        )
    chosen = LICENCES[licence]
    (folder / "LICENSE.txt").write_text(
        f"{chosen.title}\n{chosen.url}\n\n{chosen.words}\n", encoding="utf-8"
    )
    (folder / "README.md").write_text(
        _readme(
            shared_name,
            catalogue,
            entries,
            sightings,
            authors,
            licence,
            moment,
            every,
            redone,
        ),
        encoding="utf-8",
    )
    listed = sorted(
        p.relative_to(folder).as_posix()
        for p in folder.rglob("*")
        if p.is_file() and p.name not in (CROISSANT, CHECKSUMS)
    )
    written = {
        name: WrittenFile(
            name, (folder / name).stat().st_size, sharing.sha256(folder / name)
        )
        for name in listed
    }
    (folder / CROISSANT).write_text(
        json.dumps(
            _croissant(
                shared_name, catalogue, authors, licence, moment, written, len(entries)
            ),
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    written[CROISSANT] = WrittenFile(
        CROISSANT,
        (folder / CROISSANT).stat().st_size,
        sharing.sha256(folder / CROISSANT),
    )
    (folder / CHECKSUMS).write_text(
        "".join(
            f"{w.sha256}  {w.path}\n"
            for w in sorted(written.values(), key=lambda w: w.path)
        ),
        encoding="utf-8",
    )
    check = sharing.verify_package(folder)
    if not check.ok:
        raise SharingError(
            f"the catalogue written does not check: {sharing.describe(check)}"
        )
    return CatalogueReport(
        folder,
        shared_name,
        len(entries),
        len(sightings),
        tuple(sorted(written.values(), key=lambda w: w.path)),
    )


def _readme(
    title: str,
    catalogue: Catalogue,
    entries: list[Entry],
    sightings: list[Any],
    authors: tuple[Author, ...],
    licence: str,
    moment: datetime,
    every: list[Any],
    redone: list[Any],
) -> str:
    chosen = LICENCES[licence]
    names = ", ".join(
        a.name + (f" ({a.identifier})" if a.identifier else "") for a in authors
    )
    count = counted(len(entries), "entry", "entries")
    lines = [
        f"# {title}",
        "",
        f"A catalogue of motifs: {count} "
        f"and {counted(len(sightings), 'sighting')}. Each entry is a family of "
        "motifs found beyond chance in the electrophysiological activity of an "
        "organism: its prototype, how much its members vary, the test that "
        "tells it from chance, and where it was found.",
        "",
        f"Kept by {names}. Shared on {moment.date().isoformat()} under "
        f"{chosen.title}: {chosen.words} ({chosen.url})",
        "",
        "## Entries",
        "",
    ]
    for entry in entries:
        state = f" Retired: {entry.retired_because}." if entry.retired else ""
        held = credibility(entry, every, catalogue.id, redone).words
        lines.append(
            f"- **{entry.title()}** (`{entry.id[:8]}`, version {entry.version}): "
            f"{counted(entry.prototype.members, 'motif')}, "
            f"{counted(entry.prototype.occurrences, 'occurrence')}, "
            f"typically {duration(entry.prototype.duration_s[1])}; "
            f"{entry.evidence.outcome}; {held}.{state}"
        )
        lines.append(f"  Method: {entry.method.words()}.")
    lines += [
        "",
        "## The files",
        "",
        "- `entries.csv`: one row per entry as it is now. Two entries can be "
        "compared only when their `method` is the same: it says how the motif "
        "was computed.",
        "- `prototypes.csv`: each entry's prototype, point by point, with the "
        "spread of its members.",
        "- `versions.csv`: every version of every entry, and why it changed. An "
        "entry is never overwritten, and a retired entry stays, with the reason.",
        "- `sightings.csv`: later matches of new motifs with entries, each with "
        "how close it came and how often chance would come as close.",
        "- `entries/<id>.json`, `sightings/<id>.json`, `catalogue.json`: the same, "
        "complete, as TRIFOLA keeps it; `reproductions/<id>.json`, if any: the "
        "analyses of entries done again by someone on the same data, from their "
        "discovery packages.",
        f"- `{CROISSANT}`: the description for machines (Croissant 1.1).",
        f"- `{CHECKSUMS}`: the SHA-256 of every file: `sha256sum -c {CHECKSUMS}`.",
        "",
        f"Written by TRIFOLA {__version__}.",
        "",
    ]
    return "\n".join(lines)


def _croissant(
    title: str,
    catalogue: Catalogue,
    authors: tuple[Author, ...],
    licence: str,
    moment: datetime,
    written: dict[str, WrittenFile],
    entries: int,
) -> dict[str, Any]:
    distribution = []
    for name, item in sorted(written.items()):
        about = TABLES.get(name, ("A file of the catalogue.", ()))[0]
        distribution.append(sharing._file_object(item, about))
    record_sets = []
    for name, (about, columns) in TABLES.items():
        record = name.removesuffix(".csv")
        record_sets.append(
            {
                "@type": "cr:RecordSet",
                "@id": record,
                "name": record,
                "description": about,
                "field": [
                    sharing._field(
                        record, column, kind, words, sharing._from_file(name, column)
                    )
                    for column, kind, words in columns
                ],
            }
        )
    return {
        "@context": CONTEXT,
        "@type": "sc:Dataset",
        "conformsTo": CONFORMS_TO,
        "name": title,
        "description": (
            f"A catalogue of {entries} motif famil{'y' if entries == 1 else 'ies'} "
            "found beyond chance in the electrophysiological activity of organisms, "
            "with their prototypes, versions and sightings."
        ),
        "license": LICENCES[licence].url,
        "url": "urn:trifola:catalogue:" + catalogue.id,
        "creator": [
            {
                "@type": "sc:Person",
                "name": a.name,
                **({"identifier": a.identifier} if a.identifier else {}),
            }
            for a in authors
            if a.name.strip()
        ],
        "datePublished": moment.date().isoformat(),
        "version": "1.0.0",
        "inLanguage": "en",
        "keywords": ["electrophysiology", "motifs", "catalogue"],
        "prov:wasGeneratedBy": {
            "@type": "prov:Activity",
            "prov:label": (
                f"Written by TRIFOLA {__version__} from a catalogue of motifs."
            ),
        },
        "distribution": distribution,
        "recordSet": record_sets,
    }
