# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The catalogue's nodes: proposing entries, matching new motifs, and deciding."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd
import pytest

from support.station import reference_week
from trifola.cli import catalogue as cli
from trifola.cli.main import main
from trifola.core import catalogue as catalogues
from trifola.core.catalogue import (
    Catalogue,
    CatalogueError,
    Entry,
    Evidence,
    Method,
    Prototype,
    Provenance,
    Taxon,
)
from trifola.core.project import Project
from trifola.engine import catalogue_input, catalogue_proposals
from trifola.engine.runner import State
from trifola.engine.sessions import session_token, to_kit
from trifola.library.motifs import catalogue_match as match
from trifola.library.motifs import catalogue_propose as propose
from trifola_sdk import Context, Table
from trifola_sdk.catalogue import method_key, shared_level, taxon_name
from trifola_sdk.series import recording_from_arrays

COMMUNE = {
    "kind": "fungus",
    "genus": "Schizophyllum",
    "species": "commune",
    "unidentified": False,
    "description": "",
}
PROPOSE = {"least_members": 2}
MATCH = {"catalogues": "all", "surrogates": 99, "duration_factor": 2.0, "alpha": 0.05}


def context(tmp_path: Path) -> Context:
    folder = tmp_path / "work"
    folder.mkdir(exist_ok=True)
    return Context(folder, seed=0)


def recording(taxon: dict[str, Any], campaign: str = "A", session: str = "s1") -> Any:
    t = np.arange(0, 3600, 60.0)
    return recording_from_arrays(
        t, np.zeros(len(t)), label="c0", session=session, campaign=campaign, taxon=taxon
    )


# ---------------------------------------------------------------- the kit --


def test_the_kit_reads_methods_and_organisms_as_the_catalogue_does() -> None:
    method = Method("trifola.motifs.motif_search", "1", "shape", "a series", 32)
    assert method_key(method.__dict__) == method.key()
    for taxon in (
        Taxon("fungus", "Schizophyllum", "commune"),
        Taxon("fungus", "Pleurotus"),
        Taxon("lichen", unidentified=True, description="grey"),
    ):
        assert taxon_name(taxon.__dict__) == taxon.name()
    a, b = Taxon("fungus", "Schizophyllum", "commune"), Taxon("fungus", "Schizophyllum")
    assert shared_level(a.__dict__, b.__dict__) == a.shared_level(b) == "genus"


# ---------------------------------------------------------------- propose --


def test_families_beyond_chance_are_proposed(tmp_path: Path) -> None:
    ctx = context(tmp_path)
    inputs, _ = propose.example(ctx)
    out = propose.run(inputs, PROPOSE, ctx)
    rows = out["proposals"].data.to_pandas()
    assert out["proposals"].meta["catalogue"] == "proposals"
    assert len(rows) == 3 and rows["ready"].all()
    assert set(rows["organism"]) == {"Schizophyllum commune"}
    draft = json.loads(rows["entry"].iloc[0])
    assert draft["id"] == rows["proposal"].iloc[0]
    assert len(draft["prototype"]["values"]) == 32
    low, middle, high = draft["prototype"]["duration_s"]
    assert low <= middle <= high
    assert draft["provenance"]["sessions"] == ["example"]
    assert draft["method"]["series"] == "dispersion (MAD), windows of 600 s"
    entry = Entry.from_json(
        {**draft, "provenance": {**draft["provenance"], "author": "Ada"}}
    )
    assert entry.prototype.members == 8 and entry.taxon.species == "commune"
    prototypes = out["prototypes"].data.to_pandas()
    assert len(prototypes) == 3 * 32
    again = propose.run(inputs, PROPOSE, ctx)["proposals"].data.to_pandas()
    assert list(again["proposal"]) == list(rows["proposal"])


def test_no_proposal_without_families(tmp_path: Path) -> None:
    ctx = context(tmp_path)
    inputs, _ = propose.example(ctx)
    families = inputs["families"]
    inputs["families"] = Table(
        families.data, families.units, {**families.meta, "valid": False}
    )
    out = propose.run(inputs, PROPOSE, ctx)
    assert out["proposals"].data.num_rows == 0
    assert "none was found beyond chance" in ctx.headline_text
    inputs["families"] = families
    assert (
        propose.run(inputs, {"least_members": 9}, ctx)["proposals"].data.num_rows == 0
    )


def test_a_proposal_needs_its_organism(tmp_path: Path) -> None:
    ctx = context(tmp_path)
    inputs, _ = propose.example(ctx)
    inputs["recordings"] = [recording({})]
    rows = propose.run(inputs, PROPOSE, ctx)["proposals"].data.to_pandas()
    assert not rows["ready"].any()
    assert rows["needs"].iloc[0].startswith("describe the organism")
    inputs["recordings"] = [
        recording(COMMUNE),
        recording({**COMMUNE, "species": "other"}, "B"),
    ]
    rows = propose.run(inputs, PROPOSE, ctx)["proposals"].data.to_pandas()
    assert "different organisms" in rows["needs"].iloc[0]


def test_families_without_a_method_are_refused(tmp_path: Path) -> None:
    ctx = context(tmp_path)
    inputs, _ = propose.example(ctx)
    families = inputs["families"]
    inputs["families"] = Table(
        families.data, families.units, {**families.meta, "method": {}}
    )
    with pytest.raises(Exception, match="do not say how their motifs were found"):
        propose.run(inputs, PROPOSE, ctx)


# ------------------------------------------------------------------ match --


def catalogue_with(folder: Path, values: list[float], **provenance: Any) -> Catalogue:
    made = Catalogue.create(folder, "made up")
    made.add(
        Entry(
            id="e1",
            name="rise and fall",
            motif="shape",
            taxon=Taxon("fungus", "Schizophyllum", "commune"),
            method=Method(
                str(match.METHOD["node"]),
                str(match.METHOD["version"]),
                str(match.METHOD["compare"]),
                str(match.METHOD["series"]),
                int(str(match.METHOD["points"])),
            ),
            prototype=Prototype(tuple(values), (), (5400.0, 7200.0, 9000.0), 5, 9),
            evidence=Evidence("t", "beyond chance", 0.01),
            provenance=Provenance("Ada", **provenance),
        )
    )
    return made


def matching(
    tmp_path: Path, same: bool, **provenance: Any
) -> tuple[dict[str, Any], dict[str, Any], Context]:
    ctx = context(tmp_path)
    families, signatures, copy = match.made_up(1, same)
    made = catalogue_with(
        tmp_path / "catalogue",
        list(copy.entries[0]["prototype"]["values"]),
        **provenance,
    )
    given = catalogue_input.prepare("all", [made], tmp_path / "copy")
    shapes = Table.of(
        match._shapes(list(signatures.values()), [7000.0, 7400.0]),
        kind="series",
        compare="shape",
        method=match.METHOD,
    )
    inputs = {
        "families": Table.of(families, label="new", method=match.METHOD, kind="series"),
        "shapes": [shapes],
        "recordings": [recording(COMMUNE)],
    }
    return inputs, {**MATCH, "catalogues": given}, ctx


def test_a_family_like_a_catalogued_one_is_a_sighting(tmp_path: Path) -> None:
    inputs, params, ctx = matching(tmp_path, True)
    out = match.run(inputs, params, ctx)
    seen = out["sightings"].data.to_pandas()
    assert out["sightings"].meta["catalogue"] == "sightings"
    assert list(seen["entry"]) == ["e1"] and list(seen["level"]) == ["species"]
    sighting = json.loads(seen["sighting_json"].iloc[0])
    assert sighting["entry"] == "e1" and sighting["provenance"]["sessions"] == ["s1"]
    assert out["verdict"].outcome == "1 families seen before"


def test_a_different_form_is_not(tmp_path: Path) -> None:
    inputs, params, ctx = matching(tmp_path, False)
    out = match.run(inputs, params, ctx)
    assert out["sightings"].data.num_rows == 0
    assert out["comparisons"].data.num_rows == 1
    assert out["verdict"].outcome == "nothing seen before"


def test_a_motif_is_not_a_sighting_of_itself(tmp_path: Path) -> None:
    inputs, params, ctx = matching(tmp_path, True, organism="A", sessions=("s1",))
    out = match.run(inputs, params, ctx)
    assert out["comparisons"].data.num_rows == 0
    assert any("not a sighting of itself" in c for c in out["verdict"].caveats)


def test_only_motifs_found_the_same_way_are_compared(tmp_path: Path) -> None:
    inputs, params, ctx = matching(tmp_path, True)
    other = {**match.METHOD, "series": "level (median), windows of 600 s"}
    families = inputs["families"]
    inputs["families"] = Table(
        families.data, families.units, {**families.meta, "method": other}
    )
    out = match.run(inputs, params, ctx)
    assert out["comparisons"].data.num_rows == 0
    assert "found the same way" in out["verdict"].caveats[0]


def test_an_organism_not_described_is_not_compared(tmp_path: Path) -> None:
    inputs, params, ctx = matching(tmp_path, True)
    inputs["recordings"] = [recording({})]
    out = match.run(inputs, params, ctx)
    assert out["verdict"].outcome == "not compared"
    assert ctx.headline_text.startswith("Not compared with the catalogue")


def test_an_empty_choice_of_catalogues_says_so(tmp_path: Path) -> None:
    inputs, params, ctx = matching(tmp_path, True)
    params["catalogues"] = catalogue_input.prepare("all", [], tmp_path / "none")
    out = match.run(inputs, params, ctx)
    assert out["verdict"].caveats == ("the catalogues chosen hold no entry yet",)


# ------------------------------------------------------- engine: catalogues --


def test_catalogues_are_chosen_and_fingerprinted(tmp_path: Path) -> None:
    assert catalogue_input.chosen("all") == []
    assert catalogue_input.chosen("mine") == []
    with pytest.raises(CatalogueError):
        catalogue_input.chosen("nobody's")
    own = catalogues.mine()
    own.add(cli.example_entries()[0])
    assert [c.id for c in catalogue_input.chosen("all")] == [own.id]
    before = catalogue_input.token(catalogue_input.chosen("mine"))
    own.update(own.entry(cli.example_entries()[0].id).retire("a test"))
    after = catalogue_input.token(catalogue_input.chosen("mine"))
    assert before != after
    given = catalogue_input.prepare("mine", [own], tmp_path / "copy")
    [copied] = given["catalogues"]
    assert copied["name"] == "My catalogue"
    assert (Path(copied["folder"]) / "entries").is_dir()
    assert not (Path(copied["folder"]) / "sightings").exists()


def test_recordings_carry_their_campaign_and_organism(tmp_path: Path) -> None:
    week = reference_week(tmp_path / "station")
    project = Project.create(tmp_path / "project", "Station")
    project.import_session(week, when=datetime(2026, 1, 1, tzinfo=UTC))
    before = session_token(project, week.name)
    first = to_kit(project, week.name).recordings[0]
    assert first.meta["campaign"] and first.meta["taxon"] == {}
    for campaign in project.campaigns().campaigns:
        project.describe(campaign.name, kind="fungus", scientific_name="Pleurotus sp.")
    assert session_token(project, week.name) != before
    described = to_kit(project, week.name).recordings[0]
    assert described.meta["taxon"]["genus"] == "Pleurotus"
    assert described.meta["taxon"]["species"] == ""


# --------------------------------------------------------- the decisions --


def run_of(outputs: dict[str, Table], key: str = "propose") -> Any:
    """A stand-in for a run whose node ``key`` gave ``outputs``."""
    declaration = SimpleNamespace(
        outputs={name: SimpleNamespace(type="Table") for name in outputs}
    )
    return SimpleNamespace(
        plan=SimpleNamespace(
            nodes={key: SimpleNamespace(declaration=declaration)},
            patch=SimpleNamespace(name="signal_motifs"),
        ),
        outcomes={key: SimpleNamespace(state=State.DONE)},
        output=lambda node, pin: outputs[pin],
        started=datetime(2026, 3, 1, 9, tzinfo=UTC),
    )


def proposed(tmp_path: Path) -> tuple[Path, list[Any]]:
    ctx = context(tmp_path)
    inputs, _ = propose.example(ctx)
    out = propose.run(inputs, PROPOSE, ctx)
    project = tmp_path / "project"
    project.mkdir()
    new = catalogue_proposals.collect(run_of(dict(out)), project)
    return project, new


def test_proposals_wait_once_in_the_project(tmp_path: Path) -> None:
    project, new = proposed(tmp_path)
    assert len(new) == 3 and {p.state for p in new} == {"open"}
    ctx = context(tmp_path)
    inputs, _ = propose.example(ctx)
    again = catalogue_proposals.collect(
        run_of(dict(propose.run(inputs, PROPOSE, ctx))), project
    )
    assert again == []
    assert len(catalogue_proposals.load(project)) == 3
    document = json.loads((project / "catalogue" / "proposals.json").read_text())
    assert document["format"] == "trifola-catalogue-proposals"


def test_a_person_accepts_records_or_declines(tmp_path: Path) -> None:
    project, new = proposed(tmp_path)
    first, second, third = (p.id for p in new)
    with pytest.raises(CatalogueError, match="say who found it"):
        catalogue_proposals.accept(project, first[:8], "Slow rise", "")
    entry = catalogue_proposals.accept(project, first[:8], "Slow rise", "Ada")
    assert entry.name == "Slow rise" and entry.provenance.author == "Ada"
    assert entry.provenance.found_at == "2026-03-01T09:00:00+00:00"
    assert entry.provenance.project == "project"
    own = catalogues.mine()
    assert own.entry(first).name == "Slow rise" and own.owner.name == "Ada"
    with pytest.raises(CatalogueError, match="already accepted"):
        catalogue_proposals.accept(project, first, "Again", "Ada")
    with pytest.raises(CatalogueError, match="say why"):
        catalogue_proposals.decline(project, second, " ")
    catalogue_proposals.decline(project, second, "too few occurrences")
    states = {p.id: p.state for p in catalogue_proposals.load(project)}
    assert states == {first: "accepted", second: "declined", third: "open"}
    assert catalogue_proposals.default_author() == ("Ada", "")


def test_a_proposal_that_needs_its_organism_is_not_accepted(tmp_path: Path) -> None:
    ctx = context(tmp_path)
    inputs, _ = propose.example(ctx)
    inputs["recordings"] = [recording({})]
    out = propose.run(inputs, PROPOSE, ctx)
    project = tmp_path / "project"
    project.mkdir()
    [first, *_] = catalogue_proposals.collect(run_of(dict(out)), project)
    with pytest.raises(CatalogueError, match="describe the organism"):
        catalogue_proposals.accept(project, first.id, "x", "Ada")


def test_a_sighting_is_recorded_in_my_catalogue(tmp_path: Path) -> None:
    inputs, params, ctx = matching(tmp_path, True)
    out = match.run(inputs, params, ctx)
    project = tmp_path / "project"
    project.mkdir()
    [sighting] = catalogue_proposals.collect(
        run_of(
            {"sightings": out["sightings"], "comparisons": out["comparisons"]}, "match"
        ),
        project,
    )
    assert sighting.kind == "sighting"
    assert "rise and fall" in sighting.title()
    with pytest.raises(CatalogueError, match="record it"):
        catalogue_proposals.accept(project, sighting.id, "x", "Ada")
    recorded = catalogue_proposals.record(project, sighting.id, "Bo")
    assert recorded.provenance.author == "Bo" and recorded.level == "species"
    assert [s.id for s in catalogues.mine().sightings("e1")] == [sighting.id]


def test_the_commands_decide(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    project, new = proposed(tmp_path)
    folder = str(project)
    assert main(["catalogue", "proposals", "--project", folder]) == 0
    listed = capsys.readouterr().out
    assert listed.count("new entry:") == 3 and "Schizophyllum commune" in listed
    first, second = new[0].id[:8], new[1].id[:8]
    assert (
        main(
            [
                "catalogue",
                "accept",
                first,
                "--project",
                folder,
                "--name",
                "Slow rise",
                "--author",
                "Ada <https://orcid.org/0000>",
            ]
        )
        == 0
    )
    assert "Catalogued" in capsys.readouterr().out
    assert catalogues.mine().owner.identifier == "https://orcid.org/0000"
    args = ["catalogue", "decline", second, "--project", folder, "--because", "no"]
    assert main(args) == 0
    assert main(["catalogue", "proposals", "--project", folder]) == 0
    assert capsys.readouterr().out.count("new entry:") == 1
    assert main(["catalogue", "proposals", "--project", folder, "--all"]) == 0
    shown = capsys.readouterr().out
    assert "[accepted]" in shown and "declined: no" in shown
    assert main(["catalogue", "record", first, "--project", folder]) == 3
    assert "accept it" in capsys.readouterr().err
    assert main(["catalogue", "proposals", "--project", str(tmp_path / "x")]) == 3


def test_proposals_from_an_unknown_revision_are_refused(tmp_path: Path) -> None:
    project, _ = proposed(tmp_path)
    path = project / "catalogue" / "proposals.json"
    document = json.loads(path.read_text())
    path.write_text(json.dumps({**document, "revision": "2.0"}))
    with pytest.raises(CatalogueError, match="update TRIFOLA"):
        catalogue_proposals.load(project)


def test_an_entry_proposed_reads_back_with_every_field(tmp_path: Path) -> None:
    project, new = proposed(tmp_path)
    entry = catalogue_proposals.accept(project, new[2].id, "Third", "Ada", notes="n")
    again = catalogues.mine().entry(entry.id)
    assert again == entry and again.notes == "n"
    assert replace(again, name="x").name == "x"
    assert pd.notna(again.evidence.p)
