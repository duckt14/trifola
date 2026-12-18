# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Stage 4c: folders of CSV files read as sessions, by an input structure.

The October recordings are the exactness proof: read with the bundled
structure, every time and every value is bit for bit what the October scripts
read. Small folders written here cover every form of time, unit, layout and
fault the structure format allows.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest

from mycelia.cli.main import EXIT_OK, EXIT_REFUSED, main
from mycelia.core import fingerprint, structure, tables
from mycelia.core.checks import Status, run_checks
from mycelia.core.model import CLOCK_COLUMN, Interruption
from mycelia.core.project import Project, SessionStatus
from mycelia.core.structure import Place, StructureError
from mycelia.core.usnea import SessionReadError
from mycelia.engine.sessions import session_token, to_kit
from support.regression import ARCHIVE, HERE, NAMES, unpack

october_data = pytest.mark.skipif(
    not ARCHIVE.is_file(), reason="the October recordings are not here"
)


def document(**changes: Any) -> dict[str, Any]:
    """A structure document: unix seconds, one µV column, one folder."""
    found: dict[str, Any] = {
        "format": "mycelia-input-structure",
        "revision": "1.0",
        "name": "test",
        "title": "Test logger",
        "time": {"kind": "unix", "column": "time"},
        "signal": {"columns": ["v"], "unit": "uV"},
    }
    for key, value in changes.items():
        if isinstance(value, dict) and isinstance(found.get(key), dict):
            found[key] = {**found[key], **value}
        else:
            found[key] = value
    return found


def make(**changes: Any) -> structure.Structure:
    parsed, _, _ = structure.parse(document(**changes))
    return parsed


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def steady(n: int, start: float = 1_790_000_000.0, step: float = 0.2) -> str:
    rows = [f"{start + i * step:.1f},{i * 0.5:.2f}" for i in range(n)]
    return "time,v\n" + "\n".join(rows) + "\n"


# ----------------------------------------------------- October, exactly --


@pytest.fixture(scope="module")
def october(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return unpack(tmp_path_factory.mktemp("october"))


def as_the_scripts_read(folder: Path) -> tuple[np.ndarray, np.ndarray, float]:
    """Time, µV and wall-clock start exactly as the October scripts read them."""
    files = sorted(folder.rglob("data_*.csv"))
    frame = pd.concat([pd.read_csv(p) for p in files], ignore_index=True)
    frame = frame.sort_values("timestamp_ns")
    channels = [c for c in frame.columns if c.lower().startswith("channel")]
    t = frame["timestamp_ns"].to_numpy(dtype=np.float64) / 1e9
    v = frame[channels].to_numpy(dtype=np.float64).mean(axis=1) * 1e6
    return t, v, float(pd.read_csv(files[0], nrows=1)["t"].iloc[0])


@october_data
def test_october_reads_bit_for_bit_as_the_scripts(
    october: Path, tmp_path: Path
) -> None:
    project = Project.create(tmp_path / "project", "October")
    found = structure.find("october_2026_recorder")
    assert found.place is Place.BUNDLED
    report = project.import_session(october, structure=found, name="october")
    session = report.session
    assert session.name == "october" and session.importer == "csv"
    assert [r.point for r in session.recordings.values()] == [
        "Fruiting body",
        "Shorted input",
        "Electrodes in water",
    ]
    roles = [r.sheet.current.fields["role"].value for r in report.recordings]
    assert roles == ["living specimen", "shorted input", "inert substrate"]
    kit = to_kit(project, "october").recordings
    folders = ["raw_data", "raw_data_corto", "raw_data_elettrodi"]
    for name, position in NAMES.items():
        t, v, start = as_the_scripts_read(october / folders[position])
        recording = kit[position]
        ours_t, ours_v = recording.arrays()
        assert np.array_equal(ours_t, t), name
        assert np.array_equal(ours_v, v), name
        assert recording.meta["clock"] == "node"
        assert recording.meta["t0_unix"] == start
        # the reference counts of the October inspection and integrity check
        reference = HERE / "reference" / "riepiloghi"
        inspected = json.loads((reference / f"ispeziona_{name}.json").read_text())
        integrity = json.loads((reference / f"integrita_{name}.json").read_text())
        assert recording.data.num_rows == inspected["righe"], name
        assert int(np.sum(t - t[0] >= 3600.0)) == integrity["campioni"], name
        assert sum(s.rows for s in recording.segments) == recording.data.num_rows


@october_data
def test_october_checks_say_what_does_not_apply(october: Path) -> None:
    found = structure.find("october_2026_recorder")
    session = tables.read_table_session(october, found.structure, "october")
    checks = run_checks(session)
    first = checks[1]
    assert first.result("values").status is Status.NOT_APPLICABLE
    assert first.result("quality").status is Status.NOT_APPLICABLE
    assert "input structure 'October 2026 recorder'" in first.result("format").summary
    assert "deduced from pauses" in first.result("boots-gaps").summary
    assert first.proposal.role.value == "living specimen"
    assert "the input structure proposes it" in first.proposal.role_evidence
    assert checks[2].proposal.role.value == "shorted input"


# --------------------------------------------------- forms of the files --


def test_semicolons_decimal_commas_millivolts_and_separate_columns(
    tmp_path: Path,
) -> None:
    rows = ["when;a;b"] + [f"{1_790_000_000 + i};{i},5;{-i},25" for i in range(30)]
    write(tmp_path / "logger" / "day1.txt", "\n".join(rows) + "\n")
    found = make(
        files={"pattern": "*.txt", "delimiter": ";", "decimal": ","},
        time={"column": "when"},
        signal={"columns": ["a", "b"], "unit": "mV", "combine": "separate"},
        recordings={"names": {"a": "Leaf", "b": "Stem"}},
    )
    session = tables.read_table_session(tmp_path / "logger", found)
    assert [r.point for r in session.recordings.values()] == ["Leaf", "Stem"]
    leaf, stem = session.recordings[1], session.recordings[2]
    assert leaf.samples["value_uv"].iloc[3] == 3500.0  # 3,5 mV
    assert stem.samples["value_uv"].iloc[3] == -3250.0
    assert CLOCK_COLUMN not in leaf.samples.columns  # unix time: no own clock
    assert len(leaf.segments) == 1 and leaf.segments[0].measured_rate_sps == 1.0


def test_a_difference_scaled_with_dates_and_a_zone(tmp_path: Path) -> None:
    rows = ["date,plus,minus"] + [
        f"2026-03-29 01:59:{s:02d},{0.002 + s * 1e-4:.6f},0.001" for s in range(20)
    ]
    write(tmp_path / "d" / "x.csv", "\n".join(rows) + "\n")
    found = make(
        time={"kind": "datetime", "column": "date", "zone": "Europe/Rome"},
        signal={
            "columns": ["plus", "minus"],
            "unit": "V",
            "scale": 0.5,
            "combine": "difference",
        },
    )
    session = tables.read_table_session(tmp_path / "d", found)
    samples = session.recordings[1].samples
    # 01:59:00 in Rome, winter time, is 00:59:00 UTC
    assert samples["t_unix"].iloc[0] == pd.Timestamp("2026-03-29 00:59:00Z").timestamp()
    assert samples["value_uv"].iloc[0] == pytest.approx(500.0)  # (2 - 1) mV, halved


def test_dates_without_a_zone_are_read_as_utc_and_said(tmp_path: Path) -> None:
    write(
        tmp_path / "d" / "x.csv",
        "date,v\n2026-01-01T00:00:00,1\n2026-01-01T00:00:01,2\n",
    )
    found = make(time={"kind": "datetime", "column": "date"})
    session = tables.read_table_session(tmp_path / "d", found)
    assert session.recordings[1].samples["t_unix"].iloc[0] == 1_767_225_600.0
    assert "time.zone-assumed" in [n.code for n in session.notices]


def test_a_rate_without_a_time_column(tmp_path: Path) -> None:
    write(tmp_path / "r" / "a.csv", "v\n" + "\n".join(str(i) for i in range(40)))
    found = make(
        time={
            "kind": "rate",
            "column": None,
            "rate_sps": 4.0,
            "start": "2026-11-01T10:00:00",
            "zone": "Europe/Rome",
        },
        instrument={"rate_sps": 4.0, "gain": 32},
    )
    session = tables.read_table_session(tmp_path / "r", found)
    samples = session.recordings[1].samples
    assert np.array_equal(samples[CLOCK_COLUMN].to_numpy(), np.arange(40) / 4.0)
    assert samples["t_unix"].iloc[0] == pd.Timestamp("2026-11-01 09:00:00Z").timestamp()
    check = run_checks(session)[1].result("configurations")
    assert check.status is Status.PASSED and "as declared" in check.summary


def test_elapsed_time_without_a_wall_clock_is_said(tmp_path: Path) -> None:
    write(
        tmp_path / "e" / "a.csv",
        "ms,v\n" + "\n".join(f"{i * 50},{i}" for i in range(30)),
    )
    found = make(time={"kind": "elapsed", "column": "ms", "unit": "ms"})
    session = tables.read_table_session(tmp_path / "e", found)
    samples = session.recordings[1].samples
    assert samples[CLOCK_COLUMN].iloc[1] == 0.05
    assert "time.no-wall-clock" in [n.code for n in session.notices]


def test_files_split_by_file_with_environment_readings(tmp_path: Path) -> None:
    header = "time,v,temp,press\n"
    for name, base in (("north", 1_790_000_000), ("south", 1_790_000_100)):
        rows = [f"{base + i},{i},{68 + i % 2},{101300}" for i in range(20)]
        write(tmp_path / "f" / f"{name}.csv", header + "\n".join(rows) + "\n")
    found = make(
        recordings={"split": "file"},
        environment={
            "temperature_c": {"column": "temp", "unit": "F"},
            "pressure_hpa": {"column": "press", "unit": "Pa"},
        },
    )
    session = tables.read_table_session(tmp_path / "f", found)
    assert [r.point for r in session.recordings.values()] == ["north", "south"]
    assert sorted(session.environment) == [3, 4]
    readings = session.environment[3].data
    assert readings["temperature_c"].iloc[0] == pytest.approx(20.0)
    assert readings["pressure_hpa"].iloc[0] == pytest.approx(1013.0)
    assert readings["light_lux"].isna().all()
    # through the project and its cache, the same readings
    project = Project.create(tmp_path / "project", "Files")
    project.import_session(tmp_path / "f", structure=found)
    again = project.open_session("f")
    assert again.environment[3].data.equals(readings)
    assert again.environment[3].sensors == ("temperature_c", "pressure_hpa")


def test_faults_are_said_and_the_rest_is_read(tmp_path: Path) -> None:
    folder = tmp_path / "faults"
    good = ["time,v"] + [f"{1_790_000_000 + i},{i}" for i in range(20)]
    # the second file comes first in time, repeats a time, has a bad value
    # and a pause of a minute
    early = ["time,v", "1789999990,0", "1789999990,9", "1789999991,x"]
    write(folder / "b.csv", "\n".join(good) + "\n")
    write(folder / "a.csv", "\n".join(early) + "\n")
    write(folder / "c.csv", "other,v\n1,2\n")  # no time column
    write(folder / ".hidden.csv", "time,v\n1,1\n")
    found = make()
    session = tables.read_table_session(folder, found)
    codes = {n.code for n in session.notices}
    assert {
        "table.missing-columns",
        "table.duplicate-times",
        "table.dropped-rows",
    } <= codes
    recording = session.recordings[1]
    assert recording.files == ("a.csv", "b.csv", "c.csv")
    t = recording.samples["t_unix"].to_numpy()
    assert np.all(np.diff(t) > 0) and len(t) == 21  # one of a.csv, all of b.csv
    assert recording.samples["value_uv"].iloc[0] == 0.0  # the first of the twins
    # ten seconds between the files against steps of one: a deduced gap
    assert [s.after for s in recording.segments] == [
        Interruption.START,
        Interruption.UNDECLARED_GAP,
    ]
    checks = run_checks(session)[1]
    assert checks.result("completeness").status is Status.FAILED
    assert checks.result("order").status is Status.WARNING


def test_subfolders_and_what_lies_outside_them(tmp_path: Path) -> None:
    folder = tmp_path / "s"
    write(folder / "plant" / "1.csv", steady(20))
    write(folder / "control" / "1.csv", steady(20))
    write(folder / "loose.csv", steady(5))
    found = make(
        recordings={"split": "subfolder", "roles": {"control": "inert substrate"}}
    )
    session = tables.read_table_session(folder, found)
    assert [r.point for r in session.recordings.values()] == ["control", "plant"]
    assert "table.outside-subfolders" in {n.code for n in session.notices}
    checks = run_checks(session)
    assert checks[1].proposal.role.value == "inert substrate"
    assert checks[2].proposal.role.value == "living specimen"
    assert "proposes no role" in checks[2].proposal.role_evidence


def test_nothing_to_read_is_refused(tmp_path: Path) -> None:
    (tmp_path / "empty").mkdir()
    with pytest.raises(SessionReadError, match="matches"):
        tables.read_table_session(tmp_path / "empty", make())
    write(tmp_path / "bad" / "x.csv", "a,b\n1,2\n")
    with pytest.raises(SessionReadError, match="could be read"):
        tables.read_table_session(tmp_path / "bad", make())
    with pytest.raises(SessionReadError, match="not a folder"):
        tables.read_table_session(tmp_path / "none", make())


# -------------------------------------------------------- the structure --


@pytest.mark.parametrize(
    ("changes", "words"),
    [
        ({"name": "Bad Name"}, "lower-case"),
        ({"recordings": {"roles": {"a": "tree"}}}, "unknown role"),
        ({"time": {"kind": "unix", "column": None}}, "needs a column"),
        ({"time": {"kind": "rate", "column": None}}, "needs rate_sps"),
        ({"signal": {"columns": ["v"], "pattern": "c*"}}, "not both"),
        ({"signal": {"columns": ["a"], "combine": "difference"}}, "exactly two"),
        ({"signal": {"columns": ["v"], "scale": 0}}, "erase"),
        ({"environment": {"light_lux": {"column": "l", "unit": "W"}}}, "not one of"),
        (
            {"time": {"kind": "unix", "column": "t", "wall_clock": {"column": "w"}}},
            "elapsed",
        ),
        ({"format": "something-else"}, "not 'mycelia-input-structure'"),
        ({"revision": "2.0"}, "major revision 1 only"),
        ({"revision": "one"}, "major.minor"),
    ],
)
def test_a_wrong_structure_is_refused_in_words(
    changes: dict[str, Any], words: str
) -> None:
    with pytest.raises(StructureError, match=words):
        structure.parse(document(**changes))


def test_unknown_keys_are_remarked_not_refused() -> None:
    _, remarks, newer = structure.parse(document(colour="red", files={"sep": ";"}))
    assert remarks == [
        "'colour' is not part of revision 1.0 and is ignored",
        "'files.sep' is not part of revision 1.0 and is ignored",
    ]
    assert not newer
    _, remarks, newer = structure.parse(document(revision="1.3", extra=1))
    assert newer and remarks


def test_structures_are_found_project_first(
    tmp_path: Path, private_settings: Path
) -> None:
    project = tmp_path / "project"
    mine = make(name="october_2026_recorder", title="My own")
    structure.save(mine, structure.user_folder())
    assert structure.find("october_2026_recorder").place is Place.USER
    structure.save(
        make(name="october_2026_recorder", title="Project's"), project / "structures"
    )
    found = structure.find("october_2026_recorder", project)
    assert found.place is Place.PROJECT and found.structure.title == "Project's"
    write(project / "structures" / "broken.json", "{")
    listed, problems = structure.available(project)
    assert [f.structure.name for f in listed] == ["october_2026_recorder"]
    assert problems and "not valid JSON" in problems[0]
    path = structure.save(make(name="by_path"), tmp_path / "elsewhere")
    assert structure.find(str(path)).place is Place.FILE
    with pytest.raises(StructureError, match="no input structure named"):
        structure.find("nothing", project)
    assert private_settings.parent in structure.user_folder().parents


def test_the_fingerprint_follows_what_the_structure_says() -> None:
    a, b = make(), make(title="Another title")
    assert a.fingerprint == make().fingerprint
    assert a.fingerprint != b.fingerprint


# ------------------------------------------------------------ the project --


@pytest.fixture
def logger(tmp_path: Path) -> Path:
    folder = tmp_path / "logger"
    write(folder / "plant" / "a.csv", steady(40))
    write(folder / "plant" / "b.csv", steady(40, start=1_790_000_060.0))
    write(folder / "soil" / "a.csv", steady(40))
    return folder


def test_import_open_verify_and_relink(tmp_path: Path, logger: Path) -> None:
    found = make(recordings={"split": "subfolder"})
    project = Project.create(tmp_path / "project", "Logger")
    report = project.import_session(logger, structure=found)
    assert report.first_import and len(report.recordings) == 2
    entry = project.entry("logger")
    assert entry["importer"] == "csv" and entry["structure"]["name"] == "test"
    assert sorted(entry["files"]) == ["plant/a.csv", "plant/b.csv", "soil/a.csv"]
    # from the cache, the same session
    reopened = project.open_session("logger")
    first = report.session.recordings[1]
    assert reopened.recordings[1].samples.equals(first.samples)
    assert reopened.recordings[1].segments == first.segments
    # the cache can go: the files are read again
    shutil.rmtree(project.folder / "cache")
    assert project.open_session("logger").recordings[1].samples.equals(first.samples)
    assert project.verify_session("logger").status is SessionStatus.FOUND
    # a file the structure would now read counts as a change
    write(logger / "soil" / "c.csv", steady(3))
    check = project.verify_session("logger")
    assert check.status is SessionStatus.CHANGED and check.changed == ("soil/c.csv",)
    (logger / "soil" / "c.csv").unlink()
    # moved: relinked by content
    moved = tmp_path / "moved"
    shutil.copytree(logger, moved)
    shutil.rmtree(logger)
    assert project.verify_session("logger").status is SessionStatus.MISSING
    project.relink_session("logger", moved)
    assert project.verify_session("logger").status is SessionStatus.FOUND
    # imported again, unchanged: the sheets are kept
    again = project.import_session(moved, structure=found, name="logger")
    assert not again.first_import
    assert {r.sheet_state.value for r in again.recordings} == {"kept"}


def test_editing_the_structure_later_changes_nothing(
    tmp_path: Path, logger: Path
) -> None:
    project = Project.create(tmp_path / "project", "Logger")
    folder = project.folder / "structures"
    path = structure.save(make(recordings={"split": "subfolder"}), folder)
    project.import_session(logger, structure=structure.find("test", project.folder))
    before = project.open_session("logger")
    path.write_text(json.dumps(document(signal={"unit": "mV"})), encoding="utf-8")
    shutil.rmtree(project.folder / "cache")  # read again, from the files
    after = project.open_session("logger")
    assert after.recordings[1].samples.equals(before.recordings[1].samples)


def test_the_nodes_receive_the_instrument_and_its_clock(tmp_path: Path) -> None:
    folder = tmp_path / "clocked"
    rows = ["t,ns,v"] + [
        f"{1_790_000_000.25 + i * 0.2:.2f},{5_000_000_000 + i * 200_000_000},{i}"
        for i in range(50)
    ]
    write(folder / "a.csv", "\n".join(rows) + "\n")
    found = make(
        time={
            "kind": "elapsed",
            "column": "ns",
            "unit": "ns",
            "wall_clock": {"column": "t"},
        },
        instrument={"name": "Logger 3000", "gain": 8},
    )
    project = Project.create(tmp_path / "project", "Clock")
    project.import_session(folder, structure=found)
    sheet = project.sheet("clocked", 1)
    assert sheet is not None
    start = 1_790_000_000.25
    sheet = sheet.correct("excluded", [[start + 2.0, start + 3.0, "touched"]])
    project.save_sheet(sheet)
    recording = to_kit(project, "clocked").recordings[0]
    t, _ = recording.arrays()
    assert t[0] == 5.0 and recording.meta["clock"] == "node"
    assert recording.meta["t0_unix"] == start
    assert recording.meta["instrument"] == {"name": "Logger 3000", "gain": 8}
    assert recording.meta["rate_sps"] == pytest.approx(5.0)
    # the window drawn on the wall clock arrives on the instrument's clock
    assert recording.meta["excluded"] == [[7.0, 8.0, "touched"]]
    assert "input structure 'Test logger'" in recording.meta["source"]
    assert session_token(project, "clocked").startswith(fingerprint.PREFIX)


def test_the_command_line_reads_lists_and_checks(
    tmp_path: Path, logger: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = structure.save(make(recordings={"split": "subfolder"}), tmp_path / "s")
    assert main(["import", str(logger), "--structure", str(path)]) == EXIT_OK
    out = capsys.readouterr().out
    assert "CSV files read with the input structure 'Test logger'" in out
    assert "Node 1 · plant" in out
    project = tmp_path / "project"
    assert (
        main(
            [
                "import",
                str(logger),
                "--structure",
                str(path),
                "--project",
                str(project),
                "--name",
                "garden",
            ]
        )
        == EXIT_OK
    )
    assert Project.open(project).entry("garden")["importer"] == "csv"
    assert main(["import", str(logger), "--structure", "nothing"]) == EXIT_REFUSED
    assert "no input structure named" in capsys.readouterr().err
    assert main(["structure", "list", "--project", str(project)]) == EXIT_OK
    assert "october_2026_recorder  bundled" in capsys.readouterr().out
    assert main(["structure", "check", str(path)]) == EXIT_OK
    assert "a usable input structure" in capsys.readouterr().out
    broken = write(tmp_path / "broken.json", json.dumps(document(name="X")))
    assert main(["structure", "check", str(broken)]) == EXIT_REFUSED
