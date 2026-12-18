# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Open packages: written so that anyone can read them, read back unchanged.

A package holds the signals in microvolts, plain tables, a Croissant 1.1
description, a README and a SHA-256 for every file. What leaves is the
person's choice: the licence, how precisely the place is said, every name
and note. The organisms must be described. MYCELIA reads a package back
without any input structure, after checking every file, and proposes what
the package says of each recording in the new review sheets.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from mycelia.cli.main import main
from mycelia.core import package
from mycelia.core.organisms import Organism
from mycelia.core.project import Project, ProjectError, SheetState
from mycelia.engine import sharing
from mycelia.engine.sessions import to_kit
from mycelia.engine.sharing import Author, Place, SharePlan, SharingError
from support.regression import ARCHIVE, october_project
from support.station import reference_week

FIXTURE = (
    Path(__file__).parent / "fixtures" / "sessions" / "sessione_2026-11-23_11-45-56"
)
SESSION = FIXTURE.name
WHEN = datetime(2026, 12, 12, 10, tzinfo=UTC)
ADA = Author.parse("Ada Lovelace <https://orcid.org/0000-0002-1825-0097>")


def describe_all(project: Project) -> None:
    for campaign in project.campaigns().campaigns:
        project.describe(
            campaign.name,
            kind="plant",
            scientific_name="Monstera deliciosa",
            electrode_material="Ag/AgCl discs",
            electrode_placement="two discs on one leaf, 3 cm apart",
            notes="kept by the window of Ada's kitchen",
        )


@pytest.fixture
def project(tmp_path: Path) -> Project:
    copy = tmp_path / "sessions" / SESSION
    shutil.copytree(FIXTURE, copy)
    made = Project.create(tmp_path / "project")
    made.import_session(copy, when=WHEN)
    return made


def plan(**changes: object) -> SharePlan:
    values: dict[str, object] = {"title": "A Monstera's day", "authors": (ADA,)}
    values.update(changes)
    return SharePlan(**values)  # type: ignore[arg-type]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ------------------------------------------------------- what must be said --


def test_nothing_leaves_while_something_is_missing(project: Project) -> None:
    found = sharing.problems(project, SharePlan(title=" ", authors=()))
    assert "The package needs a title." in found
    assert "Name at least one author: the person who made the data." in found
    assert any(
        p.startswith(
            "Describe the organism 'Monstera' (Data, its campaign): what it is"
        )
        for p in found
    )
    describe_all(project)
    assert sharing.problems(project, plan()) == []
    # the place, at each level, needs what that level says
    assert sharing.problems(project, plan(place=Place("words"))) == [
        "To share the place in words, write it (a region or a country)."
    ]
    assert sharing.problems(project, plan(place=Place("1km", "Piedmont"))) == [
        "To share the place in coordinates, give its latitude and longitude."
    ]
    assert (
        "within ±90°"
        in sharing.problems(
            project, plan(place=Place("exact", latitude=95.0, longitude=7.0))
        )[0]
    )
    assert "Choose a licence" in sharing.problems(project, plan(licence="mit"))[0]
    assert sharing.problems(project, plan(sessions=("nowhere",))) == [
        "The project has no session nowhere."
    ]
    # a needed field emptied on the way out counts as missing
    emptied = plan(texts={"organism/Monstera/electrode_material": ""})
    assert sharing.problems(project, emptied) == [
        "Describe the organism 'Monstera' (Data, its campaign): what the "
        "electrodes are made of."
    ]
    with pytest.raises(SharingError, match="The package needs a title"):
        sharing.write_package(project, plan(title=""), project.folder.parent / "out")


def test_every_name_and_note_that_leaves_is_listed(project: Project) -> None:
    describe_all(project)
    sheet = project.sheet(SESSION, 1)
    assert sheet is not None
    sheet = sheet.correct("note", "watered at noon by Ada", reason="I was there")
    sheet = sheet.correct("excluded", [[1795430800.0, 1795430810.0, "Ada's knock"]])
    project.save_sheet(sheet)
    found = {t.key: t for t in sharing.shared_texts(project, plan())}
    assert found[f"session/{SESSION}"].kind == "name"
    assert found["organism/Monstera"].text == "Monstera"
    assert (
        found["organism/Monstera/notes"].text == "kept by the window of Ada's kitchen"
    )
    assert found[f"note/{SESSION}/1"].text == "watered at noon by Ada"
    assert found[f"reason/{SESSION}/1/note"].text == "I was there"
    assert found[f"window/{SESSION}/1/0"].text == "Ada's knock"
    assert all(t.where for t in found.values())


def test_the_place_is_rounded_as_chosen() -> None:
    assert Place().shared() is None
    assert Place("words", "Piedmont, Italy", 45.03, 7.55).shared() == {
        "@type": "sc:Place",
        "name": "Piedmont, Italy",
    }
    near = Place("10km", "", 45.0378, 7.5512).shared()
    assert near is not None and near["geo"]["latitude"] == 45.0
    assert near["geo"]["longitude"] == 7.6 and "name" not in near
    close = Place("1km", "", 45.0378, 7.5512).shared()
    assert close is not None and close["geo"]["latitude"] == 45.04
    # half written (a latitude, no longitude yet): no coordinates leave
    halfway = Place("10km", "", 45.05, 7.55).shared()
    assert halfway is not None and halfway["geo"]["latitude"] == 45.1
    assert halfway["geo"]["longitude"] == 7.6  # as people round, not as floats do
    assert Place("1km", "Piedmont", 45.0, None).shared() == {
        "@type": "sc:Place",
        "name": "Piedmont",
    }
    exact = Place("exact", "", 45.0378, 7.5512).shared()
    assert exact is not None and exact["geo"]["longitude"] == 7.5512
    assert Author.parse("Ada Lovelace") == Author("Ada Lovelace", "")
    assert Author.parse(" Ada <https://orcid.org/x> ") == Author(
        "Ada", "https://orcid.org/x"
    )


# ------------------------------------------------------------- the package --


def test_a_package_describes_and_fingerprints_itself(
    project: Project, tmp_path: Path
) -> None:
    describe_all(project)
    out = tmp_path / "package"
    said: list[str] = []
    report = sharing.write_package(
        project,
        plan(
            place=Place("1km", "Piedmont, Italy", 45.0378, 7.5512),
            formats=("csv", "parquet"),
        ),
        out,
        when=WHEN,
        progress=said.append,
    )
    assert (
        said[0] == f"Reading session {SESSION}" and said[-1] == "Checking the package"
    )
    names = {f.path for f in report.files}
    for name in (
        "README.md",
        "LICENSE.txt",
        "croissant.json",
        "mycelia-package.json",
        "sessions.csv",
        "recordings.csv",
        "segments.csv",
        "organisms.csv",
        "annotations.csv",
        "excluded_windows.csv",
        "environment.csv",
        f"signals/{SESSION}/node_01.csv",
        f"signals/{SESSION}/node_01.parquet",
        f"environment/{SESSION}/node_100.csv",
    ):
        assert name in names, name
    assert report.recordings == 1 and report.sessions == (SESSION,)
    assert report.warnings == ()
    # the checksums list every file but themselves, as sha256sum writes them
    listed = (out / "SHA256SUMS").read_text("utf-8").splitlines()
    assert len(listed) == len(names)
    for line in listed:
        digest, name = line.split("  ")
        assert sha(out / name) == digest
    # the signal, in microvolts and UTC, as the project reads it
    signal = pd.read_csv(out / "signals" / SESSION / "node_01.csv")
    assert list(signal.columns) == ["t_unix", "time_utc", "value_uv", "segment"]
    samples = project.open_session(SESSION).recordings[1].samples
    assert np.array_equal(signal["value_uv"].to_numpy(), samples["value_uv"].to_numpy())
    assert signal["time_utc"].iloc[0] == "2026-11-23T10:45:56.597228Z"
    parquet = pd.read_parquet(out / "signals" / SESSION / "node_01.parquet")
    assert np.array_equal(parquet["value_uv"].to_numpy(), signal["value_uv"].to_numpy())
    assert str(parquet["time_utc"].dtype) == "datetime64[ns, UTC]"
    # Croissant 1.1: what it requires, and a fingerprint for every file
    croissant = json.loads((out / "croissant.json").read_text("utf-8"))
    assert croissant["conformsTo"] == "http://mlcommons.org/croissant/1.1"
    assert croissant["@type"] == "sc:Dataset"
    for key in ("name", "description", "license", "url", "creator", "datePublished"):
        assert croissant[key], key
    assert croissant["license"] == "https://creativecommons.org/licenses/by/4.0/"
    assert croissant["creator"] == [
        {
            "@type": "sc:Person",
            "name": "Ada Lovelace",
            "identifier": "https://orcid.org/0000-0002-1825-0097",
        }
    ]
    assert croissant["spatialCoverage"]["geo"] == {
        "@type": "sc:GeoCoordinates",
        "latitude": 45.04,
        "longitude": 7.55,
    }
    files = {
        d["@id"]: d for d in croissant["distribution"] if d["@type"] == "cr:FileObject"
    }
    assert set(files) == names - {"croissant.json"}
    for name, item in files.items():
        assert item["sha256"] == sha(out / name), name
    sets = {r["@id"] for r in croissant["recordSet"]}
    assert {"recordings", "organisms", "annotations", "signals_csv"} <= sets
    signals = next(r for r in croissant["recordSet"] if r["@id"] == "signals_csv")
    assert [f["name"] for f in signals["field"]] == [
        "file",
        "t_unix",
        "time_utc",
        "value_uv",
        "segment",
    ]
    # the README says it all in words
    readme = (out / "README.md").read_text("utf-8")
    assert readme.startswith("# A Monstera's day\n")
    assert "Monstera deliciosa" in readme and "Ag/AgCl discs" in readme
    assert "shared to about 1 km" in readme and "CC BY 4.0" in readme
    assert "sha256sum -c SHA256SUMS" in readme
    assert "Ada Lovelace (2026). A Monstera's day [data set]." in readme
    # a folder that is not empty is refused
    with pytest.raises(SharingError, match="is not empty"):
        sharing.write_package(project, plan(), out)


def test_the_place_and_the_licence_leave_as_chosen(
    project: Project, tmp_path: Path
) -> None:
    describe_all(project)
    out = tmp_path / "package"
    sharing.write_package(project, plan(licence="cc0-1.0"), out, when=WHEN)
    croissant = json.loads((out / "croissant.json").read_text("utf-8"))
    assert "spatialCoverage" not in croissant
    assert croissant["license"] == "https://creativecommons.org/publicdomain/zero/1.0/"
    assert "The place is not shared." in (out / "README.md").read_text("utf-8")
    assert "public domain" in (out / "LICENSE.txt").read_text("utf-8")


def test_names_and_notes_leave_only_as_allowed(
    project: Project, tmp_path: Path
) -> None:
    describe_all(project)
    sheet = project.sheet(SESSION, 1)
    assert sheet is not None
    sheet = sheet.correct("note", "watered at noon by Ada", reason="I was there")
    project.save_sheet(sheet)
    out = tmp_path / "package"
    sharing.write_package(
        project,
        plan(
            texts={
                f"session/{SESSION}": "kitchen day",
                "organism/Monstera": "",
                "organism/Monstera/notes": "",
                f"note/{SESSION}/1": "watered at noon",
                f"reason/{SESSION}/1/note": "",
            }
        ),
        out,
        when=WHEN,
    )
    everything = "\n".join(
        p.read_text("utf-8", errors="replace") for p in out.rglob("*") if p.is_file()
    )
    assert "Ada's kitchen" not in everything and "by Ada" not in everything
    assert "I was there" not in everything and SESSION not in everything
    recordings = pd.read_csv(out / "recordings.csv", keep_default_na=False)
    assert recordings["recording"].tolist() == ["kitchen day/node_01"]
    assert recordings["organism"].tolist() == ["organism 1"]
    assert (out / "signals" / "kitchen_day" / "node_01.csv").is_file()
    annotations = pd.read_csv(out / "annotations.csv", keep_default_na=False)
    note = annotations[annotations["field"] == "note"].iloc[0]
    assert (note["value"], note["decided_by"], note["reason"]) == (
        "watered at noon",
        "person",
        "",
    )


def test_the_originals_leave_only_when_asked(project: Project, tmp_path: Path) -> None:
    describe_all(project)
    out = tmp_path / "package"
    report = sharing.write_package(project, plan(originals=True), out, when=WHEN)
    assert (out / "provenance" / SESSION / "files" / "sessione.json").is_file()
    assert report.warnings == (
        f"The 5 original file(s) of session '{SESSION}' are shared as they are: the "
        "names and notes in them were not changed.",
    )
    assert "## Notes on this package" in (out / "README.md").read_text("utf-8")


def test_a_package_that_changed_is_noticed(project: Project, tmp_path: Path) -> None:
    describe_all(project)
    out = tmp_path / "package"
    sharing.write_package(project, plan(), out, when=WHEN)
    assert sharing.verify_package(out).ok
    with (out / "organisms.csv").open("a", encoding="utf-8") as handle:
        handle.write("x\n")
    (out / "README.md").unlink()
    (out / "added.txt").write_text("not ours", "utf-8")
    found = sharing.verify_package(out)
    assert not found.ok
    assert (found.wrong, found.missing, found.unlisted) == (
        ("organisms.csv",),
        ("README.md",),
        ("added.txt",),
    )
    assert sharing.describe(found) == (
        "changed since it was written: organisms.csv; missing: README.md; not part "
        "of the package: added.txt"
    )
    with pytest.raises(SharingError, match="is not a package"):
        sharing.verify_package(tmp_path)
    other = Project.create(tmp_path / "other")
    with pytest.raises(
        ProjectError, match=r"changed since it was written: organisms\.csv"
    ):
        other.import_package(out)
    zipped = sharing.zip_package(out)
    with zipfile.ZipFile(zipped) as archive:
        assert "package/croissant.json" in archive.namelist()


# ---------------------------------------------------------- read back in --


def test_a_package_reads_back_as_it_left(project: Project, tmp_path: Path) -> None:
    describe_all(project)
    sheet = project.sheet(SESSION, 1)
    assert sheet is not None
    window = [1795430800.0, 1795430810.0, "knocked"]
    sheet = sheet.correct("role", "other", reason="a leaf cut off")
    sheet = sheet.correct("note", "a cut leaf in water")
    sheet = sheet.correct("excluded", [window])
    project.save_sheet(sheet.accept("transient_s").confirm(WHEN))
    out = tmp_path / "package"
    sharing.write_package(project, plan(), out, when=WHEN)

    other = Project.create(tmp_path / "other")
    [report] = other.import_package(out, when=WHEN)
    assert report.session.name == SESSION and report.session.importer == "package"
    entry = other.entry(SESSION)
    assert entry["importer"] == "package"
    assert entry["structure"]["package_session"] == SESSION
    # the samples, unchanged
    mine = project.open_session(SESSION).recordings[1]
    theirs = other.open_session(SESSION).recordings[1]
    for column in ("t_unix", "value_uv"):
        assert np.array_equal(
            theirs.samples[column].to_numpy(), mine.samples[column].to_numpy()
        )
    assert [s.rows for s in theirs.segments] == [s.rows for s in mine.segments]
    assert theirs.organism == "Monstera"
    assert set(other.open_session(SESSION).environment) == {100}
    # the judgements, proposed with where they come from, not confirmed
    received = other.sheet(SESSION, 1)
    assert received is not None and not received.current.confirmed
    role = received.current.fields["role"]
    assert role.value == "other" and role.origin.value == "manual"
    assert role.reason.startswith(
        "as in the shared package, decided by a person on "
    ) and role.reason.endswith(": a leaf cut off")
    assert received.current.fields["note"].value == "a cut leaf in water"
    assert received.current.fields["excluded"].value == [window]
    # the organism comes too
    organism = other.organisms().get("Monstera")
    assert organism.complete and organism.scientific_name == "Monstera deliciosa"
    # the kit says where the recording comes from
    kit = to_kit(other, SESSION).recordings[0]
    assert "an open package written by MYCELIA" in kit.meta["source"]
    # the session is checked like any other, and imports again keeping the sheets
    assert other.verify_session(SESSION).status.value == "found"
    [again] = other.import_package(out, when=WHEN)
    assert again.recordings[0].sheet_state is SheetState.KEPT


def test_a_description_already_written_is_kept(
    project: Project, tmp_path: Path
) -> None:
    describe_all(project)
    out = tmp_path / "package"
    sharing.write_package(project, plan(), out, when=WHEN)
    other = Project.create(tmp_path / "other")
    other.save_organisms(
        other.organisms().put(
            Organism(
                "Monstera",
                kind="plant",
                scientific_name="Monstera adansonii",
                electrode_material="needles",
                electrode_placement="in the stem",
            )
        )
    )
    other.import_package(out)
    assert other.organisms().get("Monstera").scientific_name == "Monstera adansonii"


def test_a_session_of_the_same_name_from_elsewhere_is_refused(
    project: Project, tmp_path: Path
) -> None:
    describe_all(project)
    out = tmp_path / "package"
    sharing.write_package(project, plan(), out, when=WHEN)
    with pytest.raises(ProjectError, match="already has a session named"):
        project.import_package(out)
    with pytest.raises(ProjectError, match="not a package MYCELIA can open"):
        project.import_package(tmp_path)


def test_several_recordings_and_their_environment(tmp_path: Path) -> None:
    week = reference_week(tmp_path / "station")
    project = Project.create(tmp_path / "project")
    project.import_session(week, when=WHEN)
    for campaign in project.campaigns().campaigns:
        project.describe(
            campaign.name,
            kind="fungus",
            unidentified=True,
            description="white crust on oak bark",
            electrode_material="stainless-steel needles",
            electrode_placement="one needle per channel, 2 cm apart",
        )
    out = tmp_path / "package"
    report = sharing.write_package(project, plan(), out, when=WHEN)
    assert report.recordings == 4
    organisms = pd.read_csv(out / "organisms.csv", keep_default_na=False)
    assert organisms["unidentified"].tolist() == ["yes"] * 4
    readme = (out / "README.md").read_text("utf-8")
    assert "not identified yet: white crust on oak bark" in readme
    other = Project.create(tmp_path / "other")
    [read] = other.import_package(out)
    session = other.open_session(read.session.name)
    original = project.open_session(read.session.name)
    assert sorted(session.recordings) == sorted(original.recordings)
    for node, recording in original.recordings.items():
        assert np.array_equal(
            session.recordings[node].samples["value_uv"].to_numpy(),
            recording.samples.sort_values(["boot", "sample"])["value_uv"].to_numpy(),
        )
    env = pd.read_csv(next((out / "environment").rglob("*.csv")))
    assert list(env.columns) == [
        "t_unix",
        "time_utc",
        "temperature_c",
        "humidity_pct",
        "pressure_hpa",
        "light_lux",
    ]


@pytest.mark.skipif(not ARCHIVE.is_file(), reason="the October recordings are not here")
def test_the_instrument_s_clock_and_structure_travel(tmp_path: Path) -> None:
    project = october_project(tmp_path / "october", {"carpoforo": 3600.0})
    for campaign in project.campaigns().campaigns:
        project.describe(
            campaign.name,
            kind="fungus" if campaign.name != "cortocircuito" else "none",
            scientific_name="Schizophyllum commune",
            electrode_material="stainless-steel needles",
            electrode_placement="two needles, 1 cm apart",
        )
    out = tmp_path / "package"
    sharing.write_package(project, plan(originals=True), out, when=WHEN)
    name = project.sessions()[0]["name"]
    slug = sharing.slug(name)
    assert (out / "provenance" / slug / "input_structure.json").is_file()
    signal = pd.read_csv(next((out / "signals" / slug).glob("*.csv")), nrows=3)
    assert list(signal.columns) == [
        "t_unix",
        "time_utc",
        "value_uv",
        "segment",
        "t_clock",
    ]
    other = Project.create(tmp_path / "other")
    other.import_package(out)
    a = project.open_session(name).recordings[1].samples
    b = other.open_session(name).recordings[1].samples
    assert np.array_equal(a["t_clock"].to_numpy(), b["t_clock"].to_numpy())
    roles = {r.meta["role"] for r in to_kit(other, name).recordings}
    assert roles == {r.meta["role"] for r in to_kit(project, name).recordings}


def test_a_description_croissant_tools_accept(project: Project, tmp_path: Path) -> None:
    mlcroissant = pytest.importorskip("mlcroissant")
    describe_all(project)
    out = tmp_path / "package"
    sharing.write_package(project, plan(), out, when=WHEN)
    dataset = mlcroissant.Dataset(jsonld=str(out / "croissant.json"))
    [first] = list(dataset.records(record_set="organisms"))
    assert first["organisms/scientific_name"] == b"Monstera deliciosa"


# ------------------------------------------------------------ command line --


def test_the_command_line_shares_and_checks(
    project: Project, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    folder = str(project.folder)
    out = tmp_path / "package"
    base = ["share", "create", "--project", folder, "--out", str(out), "--title", "T"]
    assert main([*base, "--author", "Ada"]) == 3
    assert "Describe the organism 'Monstera'" in capsys.readouterr().err
    describe_all(project)
    template = tmp_path / "texts.json"
    assert (
        main(["share", "texts", "--project", folder, "--template", str(template)]) == 0
    )
    assert "organism/Monstera/notes" in capsys.readouterr().out
    texts = json.loads(template.read_text("utf-8"))
    texts["organism/Monstera/notes"] = ""
    template.write_text(json.dumps(texts), "utf-8")
    status = main(
        [
            *base,
            "--author",
            "Ada Lovelace <https://orcid.org/0000-0002-1825-0097>",
            "--place",
            "words",
            "--place-name",
            "Piedmont, Italy",
            "--texts",
            str(template),
            "--format",
            "both",
            "--zip",
        ]
    )
    said = capsys.readouterr().out
    assert status == 0 and "Every file checks against its SHA-256." in said
    assert out.with_suffix(".zip").is_file()
    assert "kitchen" not in (out / "organisms.csv").read_text("utf-8")
    assert main(["share", "verify", str(out)]) == 0
    assert capsys.readouterr().out.startswith("All ")
    (out / "README.md").write_text("changed", "utf-8")
    assert main(["share", "verify", str(out)]) == 1
    assert "Changed since it was written: README.md." in capsys.readouterr().out
    assert main(["import", str(out), "--project", str(tmp_path / "other")]) == 3
    assert "is not as it was written" in capsys.readouterr().err


def test_the_command_line_imports_a_package(
    project: Project, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    describe_all(project)
    out = tmp_path / "package"
    sharing.write_package(project, plan(), out, when=WHEN)
    assert main(["import", str(out)]) in (0, 2)
    assert SESSION in capsys.readouterr().out
    status = main(["import", str(out), "--project", str(tmp_path / "other")])
    assert status in (0, 2)
    assert "is proposed in its review sheet" in capsys.readouterr().out
    assert package.sessions_in(out) == [SESSION]


def test_a_package_of_parquet_only_reads_back(project: Project, tmp_path: Path) -> None:
    describe_all(project)
    out = tmp_path / "package"
    sharing.write_package(project, plan(formats=("parquet",)), out, when=WHEN)
    assert all(p.parent == out for p in out.rglob("*.csv"))  # only the tables
    other = Project.create(tmp_path / "other")
    other.import_package(out)
    session = other.open_session(SESSION)
    original = project.open_session(SESSION)
    assert np.array_equal(
        session.recordings[1].samples["value_uv"].to_numpy(),
        original.recordings[1].samples["value_uv"].to_numpy(),
    )
    assert np.allclose(
        session.environment[100].data["temperature_c"].to_numpy(dtype=float),
        original.environment[100].data["temperature_c"].to_numpy(dtype=float),
        equal_nan=True,
    )
    assert f"environment/{SESSION}/node_100.parquet" in package.files_of(out, SESSION)


def test_a_package_received_as_a_zip(project: Project, tmp_path: Path) -> None:
    describe_all(project)
    out = tmp_path / "sent" / "package"
    sharing.write_package(project, plan(), out, when=WHEN)
    archive = sharing.zip_package(out)
    other = Project.create(tmp_path / "other")
    [report] = other.import_package(archive)
    unpacked = other.folder / "received" / "package"
    assert report.session.path == unpacked and sharing.verify_package(unpacked).ok
    # the same zip again: the same folder, the sheets kept
    [again] = other.import_package(archive)
    assert again.session.path == unpacked
    assert not (other.folder / "received" / "package_2").exists()
    # a zip that holds no package, or names a file outside its folder
    stray = tmp_path / "stray.zip"
    with zipfile.ZipFile(stray, "w") as written:
        written.writestr("notes.txt", "nothing")
    with pytest.raises(ProjectError, match="holds no package MYCELIA can open"):
        other.import_package(stray)
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as written:
        written.writestr("pkg/mycelia-package.json", "{}")
        written.writestr("pkg/../../outside.txt", "no")
    with pytest.raises(ProjectError, match="names a file outside its package"):
        other.import_package(evil)
    assert not (tmp_path / "outside.txt").exists()
    broken = tmp_path / "broken.zip"
    broken.write_text("not a zip", "utf-8")
    with pytest.raises(ProjectError, match="is not a zip file"):
        other.import_package(broken)


def test_the_command_line_reads_a_zip(
    project: Project, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    describe_all(project)
    out = tmp_path / "package"
    sharing.write_package(project, plan(), out, when=WHEN)
    archive = sharing.zip_package(out)
    assert main(["import", str(archive)]) in (0, 2)
    assert SESSION in capsys.readouterr().out
    status = main(["import", str(archive), "--project", str(tmp_path / "other")])
    assert status in (0, 2)
    assert (tmp_path / "other" / "received" / "package" / "SHA256SUMS").is_file()


def test_where_the_electrodes_sit_leaves_as_chosen(tmp_path: Path) -> None:
    week = reference_week(tmp_path / "station")
    project = Project.create(tmp_path / "project")
    project.import_session(week, when=WHEN)
    describe_all(project)
    kept = sharing.write_package(project, plan(), tmp_path / "kept", when=WHEN)
    points = pd.read_csv(kept.folder / "recordings.csv", keep_default_na=False)
    assert points["point"].tolist() == [f"channel_{n}" for n in range(4)]
    texts = {f"point/{week.name}/1": "", f"point/{week.name}/2": "on the cap"}
    changed = sharing.write_package(
        project, plan(texts=texts), tmp_path / "changed", when=WHEN
    )
    points = pd.read_csv(changed.folder / "recordings.csv", keep_default_na=False)
    assert points["point"].tolist()[:3] == ["position 1", "on the cap", "channel_2"]
