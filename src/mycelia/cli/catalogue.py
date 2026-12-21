# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""``mycelia catalogue``: the catalogues of motifs, from the command line.

``list`` shows every catalogue (the user's own and those received) and its
entries; ``show`` prints one entry with its versions and sightings;
``export`` writes a catalogue as a package anyone can read; ``import``
keeps a catalogue someone shared, read-only; ``retire`` retires an entry of
the user's own catalogue, with the reason. ``example`` writes a made-up
catalogue to try all this before anything is catalogued.

What runs propose waits in the project: ``proposals`` lists it;
``accept`` catalogues a proposed family with a name, ``record`` records a
proposed sighting, ``decline`` declines either, with the reason.
``docs/CATALOGUE.md`` describes catalogues.
"""

from __future__ import annotations

import argparse
import math
import sys
import tempfile
from pathlib import Path

from mycelia.core import catalogue as catalogues
from mycelia.core.catalogue import (
    Catalogue,
    CatalogueError,
    Entry,
    Evidence,
    Method,
    Owner,
    Prototype,
    Provenance,
    Reproduction,
    Sighting,
    Taxon,
    credibility,
)
from mycelia.engine import catalogue_package, catalogue_proposals, sharing
from mycelia.engine.catalogue_package import duration
from mycelia.engine.sharing import LICENCES, Author, SharingError
from mycelia_sdk.wording import counted

EXIT_OK = 0
EXIT_REFUSED = 3

EXAMPLE_NAME = "Example catalogue (made up)"
BARS = "▁▂▃▄▅▆▇█"


def add_parser(commands: argparse._SubParsersAction) -> None:  # type: ignore[type-arg]
    """Add ``catalogue`` and its actions to the command line."""
    catalogue = commands.add_parser(
        "catalogue", help="The catalogues of motifs: list, show, share, receive."
    )
    actions = catalogue.add_subparsers(
        dest="catalogue_command", metavar="action", required=True
    )
    listing = actions.add_parser(
        "list", help="Every catalogue, yours and those received, and its entries."
    )
    listing.add_argument("--catalogue", help="only this one (its name or id)")
    listing.add_argument(
        "--retired", action="store_true", help="also the retired entries"
    )
    shown = actions.add_parser(
        "show", help="One entry: its finding, versions, sightings."
    )
    shown.add_argument("entry", help="its id, or its first 8 characters")
    shown.add_argument("--catalogue", default="", help="look only in this one")

    export = actions.add_parser(
        "export",
        help="Write a catalogue as a package anyone can read.",
        description=(
            "Write a catalogue (yours unless --catalogue names another) as a "
            "package: its entries as MYCELIA keeps them, plain tables, a README, "
            "the licence, a Croissant 1.1 description and a SHA-256 for every file."
        ),
    )
    export.add_argument("--out", type=Path, required=True, help="a new or empty folder")
    export.add_argument(
        "--catalogue",
        default=catalogues.MINE,
        help="the catalogue to write (default: yours)",
    )
    export.add_argument(
        "--author",
        action="append",
        default=[],
        required=True,
        help='"Name" or "Name <https://orcid.org/...>"; repeat for several',
    )
    export.add_argument(
        "--licence",
        choices=list(LICENCES),
        default="cc-by-4.0",
        help="cc-by-4.0: users must credit you (default); cc0-1.0: no condition",
    )
    export.add_argument("--zip", action="store_true", help="also write a .zip of it")

    received = actions.add_parser(
        "import",
        help="Keep a catalogue someone shared (its folder or .zip), read-only.",
    )
    received.add_argument("package", type=Path, help="its folder, or its .zip")

    retire = actions.add_parser(
        "retire",
        help="Retire an entry of your catalogue: it stays, marked, with the reason.",
    )
    retire.add_argument("entry", help="its id, or its first 8 characters")
    retire.add_argument("--because", required=True, help="why, in words")

    proposals = actions.add_parser(
        "proposals", help="What runs of a project propose for the catalogue."
    )
    proposals.add_argument(
        "--project", type=Path, required=True, help="the project folder"
    )
    proposals.add_argument(
        "--all", action="store_true", help="also those already decided"
    )

    accept = actions.add_parser(
        "accept", help="Catalogue a proposed family in your catalogue, named."
    )
    accept.add_argument("proposal", help="its id, or its first 8 characters")
    accept.add_argument(
        "--project", type=Path, required=True, help="the project folder"
    )
    accept.add_argument("--name", required=True, help="the entry's name")
    accept.add_argument(
        "--author",
        default="",
        help='"Name" or "Name <https://orcid.org/...>" (default: your '
        "catalogue's keeper, or the author you share with)",
    )
    accept.add_argument("--notes", default="", help="a note kept with the entry")

    recorded = actions.add_parser(
        "record", help="Record a proposed sighting in your catalogue."
    )
    recorded.add_argument("proposal", help="its id, or its first 8 characters")
    recorded.add_argument(
        "--project", type=Path, required=True, help="the project folder"
    )
    recorded.add_argument("--author", default="", help="who saw it (as for accept)")
    recorded.add_argument("--notes", default="", help="a note kept with the sighting")

    declined = actions.add_parser(
        "decline", help="Decline a proposal, with the reason: it stays, marked."
    )
    declined.add_argument("proposal", help="its id, or its first 8 characters")
    declined.add_argument(
        "--project", type=Path, required=True, help="the project folder"
    )
    declined.add_argument("--because", required=True, help="why, in words")

    example = actions.add_parser(
        "example",
        help="Write a made-up catalogue, to try the catalogue commands.",
        description=(
            "Write a catalogue of made-up entries, named as an example: as a "
            "package in --out (to try import), or into your own catalogue with "
            "--mine (to try retire). Its entries are invented: do not use them as "
            "findings."
        ),
    )
    where = example.add_mutually_exclusive_group(required=True)
    where.add_argument("--out", type=Path, help="a new or empty folder")
    where.add_argument(
        "--mine", action="store_true", help="add the made-up entries to yours"
    )


def run(arguments: argparse.Namespace) -> int:
    """Carry out a ``catalogue`` action."""
    try:
        action = arguments.catalogue_command
        if action == "list":
            return _list(arguments.catalogue, arguments.retired)
        if action == "show":
            return _show(arguments.entry, arguments.catalogue)
        if action == "export":
            return _export(arguments)
        if action == "import":
            got = catalogues.receive(arguments.package)
            print(
                f"Received '{got.name}' "
                f"({counted(len(got.ids()), 'entry', 'entries')}), "
                f"kept read-only in {got.folder}."
            )
            return EXIT_OK
        if action == "retire":
            return _retire(arguments.entry, arguments.because)
        if action in ("proposals", "accept", "record", "decline"):
            return _proposals(action, arguments)
        return _example(arguments.out, arguments.mine)
    except (CatalogueError, SharingError, OSError, ValueError) as problem:
        print(f"mycelia catalogue: {problem}", file=sys.stderr)
        return EXIT_REFUSED


def _list(only: str | None, retired: bool) -> int:
    shown = [catalogues.find(only)] if only else catalogues.every()
    if not shown:
        print(
            "No catalogue yet: yours is made when the first family is catalogued; "
            "others' arrive with mycelia catalogue import."
        )
        return EXIT_OK
    seen = catalogues.all_sightings()
    redone = catalogues.all_reproductions()
    for catalogue in shown:
        print(heading(catalogue))
        entries = catalogue.entries(retired=retired)
        hidden = len(catalogue.ids()) - len(entries)
        if not entries:
            print("  (no entries)")
        for entry in entries:
            state = "  [retired]" if entry.retired else ""
            print(f"  {entry.id[:8]}  {entry.title()}{state}")
            held = credibility(entry, seen, catalogue.id, redone)
            print(f"            {held.words}")
        if hidden:
            print(
                f"  ({counted(hidden, 'retired entry', 'retired entries')} not shown: "
                "add --retired)"
            )
        print()
    return EXIT_OK


def heading(catalogue: Catalogue) -> str:
    """``My catalogue: 3 entries`` or ``Theirs, received from …, read-only: …``."""
    entries = counted(len(catalogue.ids()), "entry", "entries")
    if catalogue.read_only:
        return (
            f"{catalogue.name} (received from {catalogue.received_from}, "
            f"read-only): {entries}"
        )
    return f"{catalogue.name} (yours): {entries}"


def sparkline(values: tuple[float, ...]) -> str:
    """The prototype drawn with eight heights of bar."""
    finite = [v for v in values if math.isfinite(v)]
    if not finite:
        return ""
    low, high = min(finite), max(finite)
    span = high - low or 1.0
    return "".join(
        BARS[round((v - low) / span * (len(BARS) - 1))] if math.isfinite(v) else " "
        for v in values
    )


def describe(
    catalogue: Catalogue,
    entry: Entry,
    sightings: list[Sighting],
    reproductions: list[Reproduction] | tuple[()] = (),
) -> str:
    """An entry in full: finding, method, evidence, provenance, versions, sightings."""
    found = entry.provenance
    proto = entry.prototype
    shortest, median, longest = proto.duration_s
    lines = [
        entry.title(),
        f"  Entry         {entry.id}  (version {entry.version}, {entry.status})",
        f"  Catalogue     {heading(catalogue)}",
        f"  Organism      {entry.taxon.name()}"
        + (f": {entry.taxon.description}" if entry.taxon.description else ""),
        f"  Prototype     {sparkline(proto.values)}",
        f"  Members       {counted(proto.members, 'motif')}, "
        f"{counted(proto.occurrences, 'occurrence')}",
        f"  Duration      {duration(shortest)} to {duration(longest)}, "
        f"typically {duration(median)}",
        f"  Method        {entry.method.words()}",
        f"  Against chance {entry.evidence.test}: {entry.evidence.outcome}"
        + (f" (p = {entry.evidence.p:.3g})" if entry.evidence.p is not None else ""),
    ]
    if entry.evidence.words:
        lines.append(f"                {entry.evidence.words}")
    if entry.context:
        lines.append(f"  Context       {entry.context}")
    lines += [
        f"  Found by      {found.author}"
        + (f" <{found.author_identifier}>" if found.author_identifier else "")
        + f", {found.found_at}",
        f"  Where         project {found.project or '—'}, organism "
        f"{found.organism or '—'}, sessions {', '.join(found.sessions) or '—'}",
    ]
    if found.package:
        lines.append(f"  Data          {found.package}")
    if entry.retired:
        lines.append(f"  Retired       {entry.retired_because}")
    if entry.notes:
        lines.append(f"  Notes         {entry.notes}")
    held = credibility(entry, sightings, catalogue.id, reproductions)
    lines.append(f"  Holds         {held.words}")
    lines += ["", "Versions"]
    for version in catalogue.versions(entry.id):
        lines.append(
            f"  {version.version}  {version.changed_at}  {version.changed_because}"
        )
    own = [s for s in sightings if (s.entry, s.catalogue) == (entry.id, catalogue.id)]
    lines += ["", f"Sightings ({len(own)})"]
    for s in own:
        p = f", p = {s.p:.3g}" if s.p is not None else ""
        lines.append(
            f"  {s.seen_at}  {s.taxon.name()} ({s.level}), organism "
            f"{s.provenance.organism or '—'}, distance {s.distance:.3g}{p}, "
            f"by {s.provenance.author}"
        )
    if not own:
        lines.append("  none yet")
    redone = [
        r for r in reproductions if (r.entry, r.catalogue) == (entry.id, catalogue.id)
    ]
    if redone:
        lines += ["", f"Reproductions ({len(redone)})"]
        for r in redone:
            state = "held" if r.held else "did NOT hold"
            lines.append(
                f"  {r.at}  {r.level}, {state}, by {r.author} "
                f"(discovery {r.discovery[:8]}, version {r.discovery_version})"
            )
    return "\n".join(lines)


def _show(entry_id: str, within: str) -> int:
    catalogue, entry = catalogues.find_entry(entry_id, within)
    print(
        describe(
            catalogue,
            entry,
            catalogues.all_sightings(),
            catalogues.all_reproductions(),
        )
    )
    return EXIT_OK


def _export(arguments: argparse.Namespace) -> int:
    catalogue = catalogues.find(arguments.catalogue)
    authors = tuple(Author.parse(a) for a in arguments.author)
    report = catalogue_package.write_catalogue(
        catalogue, arguments.out, authors, arguments.licence
    )
    print(
        f"Wrote '{report.name}' ({counted(report.entries, 'entry', 'entries')}, "
        f"{counted(report.sightings, 'sighting')}, "
        f"{counted(len(report.files), 'file')}) to {report.folder}."
    )
    if arguments.zip:
        print(f"And as one file: {sharing.zip_package(report.folder)}")
    return EXIT_OK


def _retire(entry_id: str, because: str) -> int:
    catalogue, entry = catalogues.find_entry(entry_id, catalogues.MINE)
    if entry.retired:
        raise CatalogueError(f"entry {entry.id[:8]} is already retired")
    catalogue.update(entry.retire(because))
    print(f"Retired {entry.id[:8]} ({entry.name}): it stays, marked, with the reason.")
    return EXIT_OK


# -------------------------------------------------------------- proposals --


def _author(given: str) -> tuple[str, str]:
    if given.strip():
        author = Author.parse(given)
        return author.name, author.identifier
    return catalogue_proposals.default_author()


def _proposals(action: str, arguments: argparse.Namespace) -> int:
    project = arguments.project
    if not project.is_dir():
        raise CatalogueError(f"there is no project in {project}")
    if action == "proposals":
        shown = [
            p
            for p in catalogue_proposals.load(project)
            if arguments.all or p.state == "open"
        ]
        if not shown:
            print(
                "Nothing waits: run a patch with Catalogue propose or Catalogue match."
                if not arguments.all
                else "No proposal yet."
            )
            return EXIT_OK
        for p in shown:
            state = "" if p.state == "open" else f"  [{p.state}]"
            print(f"{p.id[:8]}  {p.title()}{state}")
            print(f"          from {p.patch} / {p.node}, {p.found_at}")
            if p.needs and p.state == "open":
                print(f"          cannot be accepted yet: {p.needs}")
            if p.reason:
                print(f"          declined: {p.reason}")
        return EXIT_OK
    if action == "decline":
        done = catalogue_proposals.decline(
            project, arguments.proposal, arguments.because
        )
        print(
            f"Declined {done.id[:8]}: it stays in the project, marked, with the reason."
        )
        return EXIT_OK
    name, identifier = _author(arguments.author)
    if action == "accept":
        entry = catalogue_proposals.accept(
            project,
            arguments.proposal,
            arguments.name,
            name,
            identifier,
            arguments.notes,
        )
        print(f"Catalogued {entry.id[:8]}: {entry.title()}.")
        return EXIT_OK
    sighting = catalogue_proposals.record(
        project, arguments.proposal, name, arguments.notes
    )
    print(
        f"Recorded the sighting of {sighting.entry[:8]} in {sighting.taxon.name()} "
        f"(same {sighting.level})."
    )
    return EXIT_OK


# ---------------------------------------------------------------- example --


def _wave(points: int, rise: float, fall: float) -> tuple[float, ...]:
    """A made-up shape: a rise then a fall, standardised."""
    values = []
    for i in range(points):
        x = i / (points - 1)
        values.append(
            math.exp(-((x - rise) ** 2) / 0.02)
            - fall * math.exp(-((x - 0.8) ** 2) / 0.01)
        )
    mean = sum(values) / points
    spread = math.sqrt(sum((v - mean) ** 2 for v in values) / points) or 1.0
    return tuple(round((v - mean) / spread, 4) for v in values)


def example_entries() -> list[Entry]:
    """Three made-up entries, named and noted as examples."""
    shape = Method(
        "mycelia.motifs.motif_search",
        "1",
        "shape",
        "dispersion (MAD), windows of 600 s",
        32,
    )
    rhythm = Method(
        "mycelia.motifs.event_sequence_motifs", "1", "ratios", "spike events", 4
    )
    note = "Made up to try the catalogue commands: not a finding."
    common = {"author": "Example author", "project": "example", "written_by": "MYCELIA"}
    return [
        Entry(
            id="11111111000000000000000000000001",
            name="Example: slow rise and quick fall",
            motif="shape",
            taxon=Taxon("fungus", "Schizophyllum", "commune"),
            method=shape,
            prototype=Prototype(
                _wave(32, 0.35, 0.6),
                tuple(0.2 for _ in range(32)),
                (5400.0, 7200.0, 9000.0),
                9,
                41,
            ),
            evidence=Evidence(
                "family against shuffled surrogates", "beyond chance", 0.004, 999
            ),
            provenance=Provenance(
                **common,
                found_at="2026-01-10T09:00:00+00:00",
                sessions=("example session 1", "example session 2"),
                organism="example fungus A",
            ),
            context="more often between 02:00 and 05:00",
            notes=note,
            changed_at="2026-01-10T09:00:00+00:00",
        ),
        Entry(
            id="22222222000000000000000000000002",
            name="Example: double hump",
            motif="shape",
            taxon=Taxon("fungus", "Schizophyllum", "commune"),
            method=shape,
            prototype=Prototype(
                _wave(32, 0.2, -0.8), (), (3000.0, 3600.0, 4800.0), 6, 18
            ),
            evidence=Evidence(
                "family against shuffled surrogates", "beyond chance", 0.03, 999
            ),
            provenance=Provenance(
                **common,
                found_at="2026-01-11T09:00:00+00:00",
                sessions=("example session 1",),
                organism="example fungus A",
            ),
            notes=note,
            changed_at="2026-01-11T09:00:00+00:00",
        ),
        Entry(
            id="33333333000000000000000000000003",
            name="Example: short-short-long",
            motif="rhythm",
            taxon=Taxon("lichen", unidentified=True, description="grey crust on bark"),
            method=rhythm,
            prototype=Prototype((1.0, 1.0, 2.5, 1.0), (), (40.0, 55.0, 70.0), 5, 23),
            evidence=Evidence(
                "sequences against shuffled intervals", "beyond chance", 0.01, 499
            ),
            provenance=Provenance(
                **common,
                found_at="2026-01-12T09:00:00+00:00",
                sessions=("example session 3",),
                organism="example lichen",
            ),
            notes=note,
            changed_at="2026-01-12T09:00:00+00:00",
        ),
    ]


def example_sighting(catalogue_id: str) -> Sighting:
    """A made-up sighting of the first example entry in another organism."""
    return Sighting(
        entry="11111111000000000000000000000001",
        catalogue=catalogue_id,
        id="50000000000000000000000000000001",
        seen_at="2026-02-01T09:00:00+00:00",
        taxon=Taxon("fungus", "Schizophyllum", "commune"),
        level="species",
        distance=0.21,
        p=0.008,
        provenance=Provenance(
            "Example author",
            project="example",
            sessions=("example session 4",),
            organism="example fungus B",
            found_at="2026-02-01T09:00:00+00:00",
        ),
        notes="Made up to try the catalogue commands: not a finding.",
    )


def write_example(folder: Path) -> Catalogue:
    """A made-up catalogue in ``folder``, with its entries and one sighting."""
    made = Catalogue.create(folder, EXAMPLE_NAME, Owner("Example author"))
    for entry in example_entries():
        made.add(entry)
    made.record(example_sighting(made.id))
    return made


def _example(out: Path | None, mine: bool) -> int:
    if mine:
        own = catalogues.mine()
        for entry in example_entries():
            own.add(entry)
        own.record(example_sighting(own.id))
        print(
            f"Added {len(example_entries())} made-up entries to '{own.name}' "
            f"({own.folder}). They are examples, not findings: retire them when done."
        )
        return EXIT_OK
    assert out is not None
    with tempfile.TemporaryDirectory() as scratch:
        made = write_example(Path(scratch) / "example")
        report = catalogue_package.write_catalogue(
            made, out, (Author("Example author"),), "cc0-1.0"
        )
    archive = sharing.zip_package(report.folder)
    print(
        f"Wrote a made-up catalogue ({counted(report.entries, 'entry', 'entries')}) "
        f"to {report.folder} "
        f"and {archive}. Try: mycelia catalogue import {archive}"
    )
    return EXIT_OK
