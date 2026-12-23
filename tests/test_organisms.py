# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""What each campaign records: descriptions written once, needed to share.

A description is complete when it says what was recorded (a kind and a
scientific name, or *not identified yet* with a description; a control
needs no name) and how the electrodes touch it. It lives in the project's
``organisms.json``, one entry per campaign, and is written from the Data
section or with ``trifola organism``.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from trifola.cli.main import main
from trifola.core import revisions
from trifola.core.organisms import (
    KINDS,
    NEEDED,
    Organism,
    OrganismError,
    Organisms,
)
from trifola.core.project import Project

FIXTURE = (
    Path(__file__).parent / "fixtures" / "sessions" / "sessione_2026-11-23_11-45-56"
)


@pytest.fixture
def project(tmp_path: Path) -> Project:
    copy = tmp_path / "sessions" / FIXTURE.name
    shutil.copytree(FIXTURE, copy)
    made = Project.create(tmp_path / "project")
    made.import_session(copy)
    return made


def test_an_empty_description_needs_everything() -> None:
    assert Organism("Monstera").missing() == NEEDED
    assert not Organism("Monstera").complete
    assert Organism("Monstera").title() == "no name yet"


def test_what_completes_a_description() -> None:
    fungus = Organism(
        "Sommacco",
        kind="fungus",
        scientific_name="Schizophyllum commune",
        electrode_material="stainless-steel needles",
        electrode_placement="two needles in the fruiting bodies, 2 cm apart",
    )
    assert fungus.complete
    assert fungus.title() == "Schizophyllum commune (fungus)"
    # not identified: a description stands in for the name
    unknown = Organism("Bosco", kind="fungus", unidentified=True)
    assert "name" in unknown.missing()
    unknown = unknown.changed(description="white crust on oak bark")
    assert "name" not in unknown.missing()
    assert unknown.title() == "not identified yet (fungus)"
    # a control has no organism to name, but still has an input to describe
    control = Organism("Cortocircuito", kind="none")
    assert control.missing() == ("electrode_material", "electrode_placement")
    assert control.title() == "No organism: a control"


def test_changes_are_checked_and_dated() -> None:
    changed = Organism("A").changed(kind="plant", common_name="  monstera ")
    assert changed.common_name == "monstera" and changed.updated_at
    with pytest.raises(OrganismError, match="unknown kind 'tree'"):
        Organism("A").changed(kind="tree")
    with pytest.raises(OrganismError, match="unknown field"):
        Organism("A").changed(species="x")
    with pytest.raises(OrganismError, match="unknown kind"):
        Organism("A", kind="mushroom")
    assert set(KINDS) >= {"fungus", "plant", "none"}


def test_descriptions_are_kept_by_campaign(tmp_path: Path) -> None:
    organisms = Organisms().put(Organism("B", kind="plant"))
    organisms = organisms.put(Organism("A", kind="fungus"))
    organisms = organisms.put(Organism("B", kind="lichen"))
    assert [o.campaign for o in organisms.entries] == ["A", "B"]
    assert organisms.get("B").kind == "lichen"
    assert organisms.get("C") == Organism("C") and not organisms.has("C")
    moved = organisms.renamed("A", "Z")
    assert moved.get("Z").kind == "fungus" and not moved.has("A")
    assert organisms.renamed("nobody", "Y") is organisms
    path = tmp_path / "organisms.json"
    organisms.save(path)
    document = json.loads(path.read_text("utf-8"))
    assert document["format"] == "trifola-organisms"
    assert document["revision"] == str(revisions.ORGANISMS)
    assert Organisms.load(path) == organisms
    assert Organisms.load(tmp_path / "absent.json") == Organisms()


def test_unreadable_files_say_why(tmp_path: Path) -> None:
    path = tmp_path / "organisms.json"
    path.write_text('{"format": "something else"}', "utf-8")
    with pytest.raises(OrganismError, match="not an organisms file"):
        Organisms.load(path)
    path.write_text('{"format": "trifola-organisms", "revision": "9.0"}', "utf-8")
    with pytest.raises(OrganismError, match="cannot be read by this build"):
        Organisms.load(path)
    path.write_text("{", "utf-8")
    with pytest.raises(OrganismError, match="cannot read"):
        Organisms.load(path)
    # a field this build does not know (from a later minor revision) is skipped
    path.write_text(
        json.dumps(
            {
                "format": "trifola-organisms",
                "revision": "1.0",
                "organisms": [{"campaign": "A", "kind": "plant", "later": 1}],
            }
        ),
        "utf-8",
    )
    assert Organisms.load(path).get("A").kind == "plant"


def test_a_project_describes_its_campaigns(project: Project) -> None:
    assert project.organisms() == Organisms()  # no file until the first one
    assert not (project.folder / "organisms.json").exists()
    organism = project.describe(
        "Monstera", kind="plant", scientific_name="Monstera deliciosa"
    )
    assert organism.missing() == ("electrode_material", "electrode_placement")
    assert project.organisms().get("Monstera").scientific_name == "Monstera deliciosa"
    with pytest.raises(OrganismError, match="there is no campaign 'Nobody'"):
        project.describe("Nobody", kind="plant")


def test_the_command_line_lists_shows_and_sets(
    project: Project, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = str(project.folder)
    assert main(["organism", "list", "--project", folder]) == 0
    listed = capsys.readouterr().out
    assert "Monstera" in listed and "needs: what it is" in listed
    status = main(
        [
            "organism",
            "set",
            "Monstera",
            "--project",
            folder,
            "--kind",
            "plant",
            "--scientific-name",
            "Monstera deliciosa",
            "--electrode-material",
            "Ag/AgCl discs",
            "--electrode-placement",
            "two discs on one leaf, 3 cm apart",
        ]
    )
    shown = capsys.readouterr().out
    assert status == 0 and "Ready to share." in shown
    assert "Monstera deliciosa" in shown
    assert main(["organism", "show", "Monstera", "--project", folder]) == 0
    assert "Ag/AgCl discs" in capsys.readouterr().out
    assert main(["organism", "list", "--project", folder]) == 0
    assert "ready to share" in capsys.readouterr().out
    # refusals
    assert main(["organism", "set", "Monstera", "--project", folder]) == 3
    assert "nothing to write" in capsys.readouterr().err
    assert main(["organism", "show", "Nobody", "--project", folder]) == 3
    assert "there is no campaign" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["organism", "set", "Monstera", "--project", folder, "--kind", "tree"])
    capsys.readouterr()
    status = main(
        ["organism", "set", "Monstera", "--project", folder, "--unidentified"]
    )
    assert status == 0 and "Needs: the scientific name" in capsys.readouterr().out
