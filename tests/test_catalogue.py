# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Catalogues of motifs: entries, versions, sightings, sharing and receiving."""

from __future__ import annotations

import json
import zipfile
from dataclasses import replace
from pathlib import Path

import pandas as pd
import pytest

from mycelia.cli import catalogue as cli
from mycelia.cli.main import main
from mycelia.core import catalogue as catalogues
from mycelia.core.catalogue import (
    Catalogue,
    CatalogueError,
    Method,
    Owner,
    Taxon,
    credibility,
)
from mycelia.core.organisms import Organism
from mycelia.engine import catalogue_package, sharing
from mycelia.engine.sharing import Author, SharingError

FIRST = "11111111000000000000000000000001"
SECOND = "22222222000000000000000000000002"


def made(folder: Path) -> Catalogue:
    """A catalogue of the made-up entries, outside the user's library."""
    return cli.write_example(folder)


# ------------------------------------------------------------------ pieces --


def test_a_taxon_comes_from_an_organism_description() -> None:
    named = Organism("A", kind="fungus", scientific_name="Schizophyllum commune")
    assert Taxon.of(named) == Taxon("fungus", "Schizophyllum", "commune")
    assert Taxon.of(named).name() == "Schizophyllum commune"
    genus = Taxon.of(Organism("B", kind="fungus", scientific_name="Pleurotus sp."))
    assert (genus.genus, genus.species, genus.name()) == (
        "Pleurotus",
        "",
        "Pleurotus sp.",
    )
    unknown = Taxon.of(
        Organism("C", kind="lichen", unidentified=True, description="grey crust")
    )
    assert unknown.unidentified and unknown.description == "grey crust"
    assert unknown.name() == "lichen, not identified"


def test_taxa_agree_at_the_closest_level_they_share() -> None:
    commune = Taxon("fungus", "Schizophyllum", "commune")
    assert (
        commune.shared_level(Taxon("fungus", "schizophyllum", "Commune")) == "species"
    )
    assert commune.shared_level(Taxon("fungus", "Schizophyllum", "")) == "genus"
    assert commune.shared_level(Taxon("fungus", "Pleurotus", "ostreatus")) == "kind"
    assert commune.shared_level(Taxon("plant", "Mimosa", "pudica")) is None


def test_methods_compare_only_when_computed_the_same_way() -> None:
    shape = Method("mycelia.motifs.motif_search", "1", "shape", "activity index", 32)
    assert shape.comparable(replace(shape))
    assert not shape.comparable(replace(shape, series="state index"))
    assert not shape.comparable(replace(shape, version="2"))
    assert not shape.comparable(replace(shape, compare="raw"))
    assert not shape.comparable(replace(shape, points=16))


def test_an_entry_refuses_an_unknown_motif_or_status() -> None:
    entry = cli.example_entries()[0]
    with pytest.raises(CatalogueError, match="unknown motif"):
        replace(entry, motif="sound")
    with pytest.raises(CatalogueError, match="unknown status"):
        replace(entry, status="deleted")


def test_an_entry_reads_back_as_it_was_written() -> None:
    for entry in cli.example_entries():
        again = catalogues.Entry.from_json(json.loads(json.dumps(entry.to_json())))
        assert again == entry


def test_an_entry_from_a_later_minor_revision_still_reads() -> None:
    data = cli.example_entries()[0].to_json()
    data["colour"] = "blue"
    data["taxon"]["strain"] = "H4-8"
    assert catalogues.Entry.from_json(data) == cli.example_entries()[0]


# ---------------------------------------------------------------- versions --


def test_a_change_adds_a_version_and_keeps_the_earlier_ones(tmp_path: Path) -> None:
    catalogue = made(tmp_path / "c")
    entry = catalogue.entry(FIRST)
    renamed = entry.changed("a clearer name", name="Slow rise, quick fall")
    catalogue.update(renamed)
    retired = renamed.retire("the surrogates were too few")
    catalogue.update(retired)
    versions = catalogue.versions(FIRST)
    assert [v.version for v in versions] == [1, 2, 3]
    assert versions[0].name == "Example: slow rise and quick fall"
    assert versions[1].changed_because == "a clearer name"
    assert versions[2].retired and versions[2].retired_because == (
        "the surrogates were too few"
    )
    assert catalogue.entry(FIRST).name == "Slow rise, quick fall"
    assert [e.id for e in catalogue.entries(retired=False)] == [
        SECOND,
        "33333333000000000000000000000003",
    ]


def test_a_finding_cannot_be_changed_only_described(tmp_path: Path) -> None:
    entry = made(tmp_path / "c").entry(FIRST)
    with pytest.raises(CatalogueError, match="stays as it was found"):
        entry.changed("better", prototype=entry.prototype)
    with pytest.raises(CatalogueError, match="say why"):
        entry.changed("  ", name="x")
    with pytest.raises(CatalogueError, match="say why"):
        entry.retire("")
    moved = entry.changed("published", package="https://doi.org/10.0/example")
    assert moved.provenance.package == "https://doi.org/10.0/example"


def test_versions_must_follow_each_other(tmp_path: Path) -> None:
    catalogue = made(tmp_path / "c")
    entry = catalogue.entry(FIRST)
    with pytest.raises(CatalogueError, match="must be version 2"):
        catalogue.update(replace(entry, version=3))
    with pytest.raises(CatalogueError, match="already has an entry"):
        catalogue.add(entry)
    with pytest.raises(CatalogueError, match="starts at version 1"):
        catalogue.add(replace(entry, id="ff", version=2))


def test_a_received_catalogue_is_read_only(tmp_path: Path) -> None:
    source = made(tmp_path / "c")
    package = tmp_path / "package"
    catalogue_package.write_catalogue(source, package, (Author("Ada"),))
    received = catalogues.receive(package)
    assert received.read_only and received.received_from == "Ada"
    entry = received.entry(FIRST)
    with pytest.raises(CatalogueError, match="kept as it came"):
        received.update(entry.retire("no"))
    with pytest.raises(CatalogueError, match="kept as it came"):
        received.record(cli.example_sighting(received.id))


# --------------------------------------------------------------- sightings --


def test_credibility_is_said_in_words(tmp_path: Path) -> None:
    catalogue = made(tmp_path / "c")
    second = catalogue.entry(SECOND)
    assert credibility(second, []).words == "found once, not yet seen again"
    sighting = cli.example_sighting(catalogue.id)
    again = replace(
        sighting,
        id="s2",
        entry=SECOND,
        provenance=replace(sighting.provenance, organism="example fungus A"),
    )
    assert credibility(second, [again]).words.startswith(
        "found again in the same organism"
    )
    other = replace(again, id="s3", provenance=replace(again.provenance, author="Bo"))
    other = replace(other, provenance=replace(other.provenance, organism="theirs"))
    said = credibility(second, [again, other])
    assert (said.organisms, said.people, said.sightings) == (2, 2, 2)
    assert said.words == (
        "seen in 2 organisms of Schizophyllum commune, in 2 sessions, by 2 people"
    )


def test_only_close_sightings_count(tmp_path: Path) -> None:
    catalogue = made(tmp_path / "c")
    first = catalogue.entry(FIRST)
    far = replace(
        cli.example_sighting(catalogue.id),
        level="genus",
        taxon=Taxon("fungus", "Schizophyllum", ""),
    )
    assert credibility(first, [far]).sightings == 0
    elsewhere = replace(cli.example_sighting(catalogue.id), catalogue="another")
    assert credibility(first, [elsewhere], catalogue.id).sightings == 0
    assert credibility(first, [elsewhere]).sightings == 1


def test_sightings_add_up_and_never_repeat(tmp_path: Path) -> None:
    catalogue = made(tmp_path / "c")
    assert len(catalogue.sightings(FIRST)) == 1
    with pytest.raises(CatalogueError, match="already recorded"):
        catalogue.record(cli.example_sighting(catalogue.id))
    catalogue.record(replace(cli.example_sighting(catalogue.id), id="s2"))
    assert [s.id for s in catalogue.sightings()] == [
        "50000000000000000000000000000001",
        "s2",
    ]
    assert catalogue.entry(FIRST).version == 1


# --------------------------------------------------------------- the files --


def test_files_say_what_they_are_and_their_revision(tmp_path: Path) -> None:
    catalogue = made(tmp_path / "c")
    document = json.loads((catalogue.folder / "catalogue.json").read_text())
    assert document["format"] == "mycelia-catalogue"
    entry = json.loads((catalogue.folder / "entries" / f"{FIRST}.json").read_text())
    assert entry["format"] == "mycelia-catalogue-entry"
    assert entry["revision"] == "1.0"
    later = dict(document, revision="2.0")
    (catalogue.folder / "catalogue.json").write_text(json.dumps(later))
    with pytest.raises(CatalogueError, match="update MYCELIA"):
        Catalogue(catalogue.folder)
    (catalogue.folder / "catalogue.json").write_text('{"format": "other"}')
    with pytest.raises(CatalogueError, match="is not a mycelia-catalogue"):
        Catalogue(catalogue.folder)


def test_a_catalogue_is_not_made_twice(tmp_path: Path) -> None:
    made(tmp_path / "c")
    with pytest.raises(CatalogueError, match="already holds"):
        Catalogue.create(tmp_path / "c", "again")


def test_the_library_lives_beside_the_settings(private_settings: Path) -> None:
    assert catalogues.catalogues_folder() == private_settings.parent / "catalogues"
    assert catalogues.every() == []
    own = catalogues.mine(Owner("Ada"))
    assert own.name == "My catalogue" and own.owner.name == "Ada"
    assert catalogues.mine().id == own.id
    assert [c.id for c in catalogues.every()] == [own.id]
    assert catalogues.find("mine").id == own.id
    with pytest.raises(CatalogueError, match="no catalogue"):
        catalogues.find("nobody's")


# ------------------------------------------------------- sharing, receiving --


def test_a_catalogue_package_is_complete_and_checks(tmp_path: Path) -> None:
    catalogue = made(tmp_path / "c")
    catalogue.update(catalogue.entry(SECOND).retire("an example"))
    report = catalogue_package.write_catalogue(
        catalogue, tmp_path / "p", (Author("Ada", "https://orcid.org/0000"),)
    )
    folder = report.folder
    names = {f.path for f in report.files}
    for name in (
        "catalogue.json",
        f"entries/{FIRST}.json",
        f"sightings/{FIRST}.json",
        "entries.csv",
        "prototypes.csv",
        "versions.csv",
        "sightings.csv",
        "README.md",
        "LICENSE.txt",
        "croissant.json",
    ):
        assert name in names, name
    assert sharing.verify_package(folder).ok
    assert (report.entries, report.sightings) == (3, 1)
    readme = (folder / "README.md").read_text()
    assert "Retired: an example." in readme
    assert "typically 2.0 h" in readme

    entries = pd.read_csv(folder / "entries.csv")
    assert list(entries["status"]) == ["catalogued", "retired", "catalogued"]
    assert str(entries.loc[0, "credibility"]).startswith("seen in 2 organisms")
    versions = pd.read_csv(folder / "versions.csv")
    assert len(versions) == 4
    prototypes = pd.read_csv(folder / "prototypes.csv", dtype={"entry": str})
    assert len(prototypes[prototypes["entry"] == FIRST]) == 32
    croissant = json.loads((folder / "croissant.json").read_text())
    assert croissant["conformsTo"] == sharing.CONFORMS_TO
    assert {r["@id"] for r in croissant["recordSet"]} == {
        "entries",
        "prototypes",
        "versions",
        "sightings",
    }


def test_a_catalogue_package_refuses_what_is_missing(tmp_path: Path) -> None:
    catalogue = made(tmp_path / "c")
    with pytest.raises(SharingError, match="at least one author"):
        catalogue_package.write_catalogue(catalogue, tmp_path / "p", ())
    with pytest.raises(SharingError, match="Choose a licence"):
        catalogue_package.write_catalogue(
            catalogue, tmp_path / "p", (Author("Ada"),), "all-rights-reserved"
        )
    empty = Catalogue.create(tmp_path / "e", "empty")
    with pytest.raises(SharingError, match="no entry yet"):
        catalogue_package.write_catalogue(empty, tmp_path / "p", (Author("Ada"),))
    (tmp_path / "busy").mkdir()
    (tmp_path / "busy" / "x").write_text("x")
    with pytest.raises(SharingError, match="not empty"):
        catalogue_package.write_catalogue(catalogue, tmp_path / "busy", (Author("A"),))


def test_my_catalogue_leaves_with_its_authors_name(private_settings: Path) -> None:
    own = catalogues.mine()
    for entry in cli.example_entries():
        own.add(entry)
    report = catalogue_package.write_catalogue(
        own, private_settings.parent / "p", (Author("Ada"), Author("Bo"))
    )
    assert report.name == "Catalogue of Ada, Bo"
    document = json.loads((report.folder / "catalogue.json").read_text())
    assert document["shared_by"] == ["Ada", "Bo"]
    assert (
        json.loads((own.folder / "catalogue.json").read_text())["name"]
        == "My catalogue"
    )


def test_receiving_keeps_provenance_and_replaces_an_earlier_copy(
    tmp_path: Path,
) -> None:
    source = made(tmp_path / "c")
    report = catalogue_package.write_catalogue(source, tmp_path / "p", (Author("Ada"),))
    archive = sharing.zip_package(report.folder)
    first = catalogues.receive(archive)
    assert first.id == source.id and len(first.ids()) == 3
    document = json.loads((first.folder / "catalogue.json").read_text())
    assert document["received_from"] == "Ada" and document["received_at"]
    again = catalogues.receive(report.folder)
    assert [c.id for c in catalogues.received()] == [again.id]
    assert not any(
        p.name.startswith(".incoming")
        for p in (catalogues.catalogues_folder() / "received").iterdir()
    )


def test_a_changed_package_is_not_received(tmp_path: Path) -> None:
    source = made(tmp_path / "c")
    report = catalogue_package.write_catalogue(source, tmp_path / "p", (Author("Ada"),))
    (report.folder / "entries.csv").write_text("changed\n")
    with pytest.raises(CatalogueError, match="not as it was written"):
        catalogues.receive(report.folder)
    assert catalogues.received() == []


def test_a_zip_without_a_catalogue_is_not_received(tmp_path: Path) -> None:
    archive = tmp_path / "x.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("x/mycelia-package.json", "{}")
    with pytest.raises(CatalogueError, match="no package"):
        catalogues.receive(archive)


def test_my_own_catalogue_is_not_received_again(private_settings: Path) -> None:
    own = catalogues.mine()
    own.add(cli.example_entries()[0])
    report = catalogue_package.write_catalogue(
        own, private_settings.parent / "p", (Author("Ada"),)
    )
    with pytest.raises(CatalogueError, match="your own catalogue"):
        catalogues.receive(report.folder)


def test_an_entry_is_found_by_the_start_of_its_id(tmp_path: Path) -> None:
    source = made(tmp_path / "c")
    catalogue_package.write_catalogue(source, tmp_path / "p", (Author("Ada"),))
    catalogues.receive(tmp_path / "p")
    found, entry = catalogues.find_entry("22222222")
    assert entry.id == SECOND and found.read_only
    own = catalogues.mine()
    own.add(cli.example_entries()[1])
    with pytest.raises(CatalogueError, match="names 2 entries"):
        catalogues.find_entry("22222222")
    assert catalogues.find_entry("22222222", "mine")[0].id == own.id
    with pytest.raises(CatalogueError, match="no entry"):
        catalogues.find_entry("99", "mine")


# --------------------------------------------------------------- commands --


def test_the_commands_try_a_made_up_catalogue(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["catalogue", "list"]) == 0
    assert "No catalogue yet" in capsys.readouterr().out
    out = tmp_path / "example"
    assert main(["catalogue", "example", "--out", str(out)]) == 0
    assert "made-up catalogue (3 entries)" in capsys.readouterr().out
    assert main(["catalogue", "import", str(out.with_suffix(".zip"))]) == 0
    assert "kept read-only" in capsys.readouterr().out
    assert main(["catalogue", "list"]) == 0
    listed = capsys.readouterr().out
    assert "Example catalogue (made up) (received from Example author" in listed
    assert "seen in 2 organisms of Schizophyllum commune" in listed
    assert main(["catalogue", "show", "11111111"]) == 0
    shown = capsys.readouterr().out
    assert "Sightings (1)" in shown and "Versions" in shown
    assert "▁" in shown and "█" in shown
    assert main(["catalogue", "retire", "11111111", "--because", "x"]) == 3
    assert "no entry" in capsys.readouterr().err

    assert main(["catalogue", "example", "--mine"]) == 0
    capsys.readouterr()
    assert main(["catalogue", "show", "11111111"]) == 3
    assert "--catalogue" in capsys.readouterr().err
    assert main(["catalogue", "retire", "22222222", "--because", "an example"]) == 0
    assert "it stays" in capsys.readouterr().out
    assert main(["catalogue", "retire", "22222222", "--because", "again"]) == 3
    assert "already retired" in capsys.readouterr().err
    assert main(["catalogue", "list", "--catalogue", "mine"]) == 0
    listed = capsys.readouterr().out
    assert "1 retired entry not shown" in listed and "double hump" not in listed
    assert main(["catalogue", "list", "--catalogue", "mine", "--retired"]) == 0
    assert "[retired]" in capsys.readouterr().out

    shared = tmp_path / "mine"
    assert (
        main(["catalogue", "export", "--out", str(shared), "--author", "Ada", "--zip"])
        == 0
    )
    said = capsys.readouterr().out
    assert "'Catalogue of Ada' (3 entries, 1 sighting" in said
    assert shared.with_suffix(".zip").is_file()
    assert main(["share", "verify", str(shared)]) == 0
    assert main(["catalogue", "import", str(shared)]) == 3
    assert "your own catalogue" in capsys.readouterr().err


def test_the_prototype_is_drawn_in_eight_heights() -> None:
    assert cli.sparkline((0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0)) == cli.BARS
    assert cli.sparkline((1.0, 1.0)) == "▁▁"
    assert cli.sparkline((float("nan"), 0.0, 1.0)) == " ▁█"
    assert cli.sparkline(()) == ""
