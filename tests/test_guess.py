# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Stage 4c.2: proposing an input structure from a folder, and previewing it.

The proposal must read the October folders exactly as the bundled structure
does, and say for every part what it rests on; small folders written here
cover the forms of files met in practice (Italian Excel, files without a
header, metadata lines, raw converter codes, no time column).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from mycelia.core import guess, structure, tables
from mycelia.core.structure import Place, StructureError
from support.regression import ARCHIVE, unpack

october_data = pytest.mark.skipif(
    not ARCHIVE.is_file(), reason="the October recordings are not here"
)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def october(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return unpack(tmp_path_factory.mktemp("october"))


@october_data
def test_october_is_proposed_as_the_bundled_structure_reads_it(october: Path) -> None:
    proposal = guess.propose(october)
    s = proposal.structure
    assert (s.files.pattern, s.files.recursive, s.files.delimiter) == (
        "data_*.csv",
        True,
        ",",
    )
    assert s.time.kind == "elapsed" and s.time.column == "timestamp_ns"
    assert s.time.unit == "ns" and s.time.wall_clock is not None
    assert (s.time.wall_clock.column, s.time.wall_clock.unit) == ("t", "s")
    assert s.signal.columns == ("channel_0",) and s.signal.unit == "V"
    assert s.recordings.split == "subfolder"
    assert proposal.pending == []
    assert proposal.columns == ("t", "timestamp_ns", "channel_0")
    assert "the instrument's own clock" in guess.as_text(proposal)
    # read with the proposal, the samples are the bundled structure's, exactly
    bundled = structure.find("october_2026_recorder").structure
    ours = tables.read_table_session(october, s)
    theirs = tables.read_table_session(october, bundled)
    for number in (1, 2, 3):
        a = ours.recordings[number].samples
        b = theirs.recordings[number].samples
        assert np.array_equal(a["value_uv"].to_numpy(), b["value_uv"].to_numpy())
        assert np.array_equal(a["t_clock"].to_numpy(), b["t_clock"].to_numpy())
    assert [f.structure.name for f in guess.fitting(october)] == [
        "october_2026_recorder"
    ]


@october_data
def test_a_preview_reads_the_first_files_quickly(october: Path) -> None:
    bundled = structure.find("october_2026_recorder").structure
    quick = guess.preview(october, bundled)
    assert quick.partial
    assert [r.label for r in quick.recordings] == [
        "Fruiting body",
        "Shorted input",
        "Electrodes in water",
    ]
    assert [r.role for r in quick.recordings] == [
        "living specimen",
        "shorted input",
        "inert substrate",
    ]
    first = quick.recordings[0]
    assert first.files == 12 and first.rate_sps == pytest.approx(4.99, abs=0.01)
    assert len(first.t) <= guess.POINTS and first.low_uv <= first.median_uv
    whole = guess.preview(october, bundled, max_files=None)
    assert not whole.partial and whole.recordings[0].rows == 201737


def italian_excel(folder: Path) -> Path:
    for name, amplitude in (("plant_a", 2.5), ("control", 0.3)):
        rows = ["Date;CH1 (mV);Temp;RH"]
        for i in range(200):
            value = f"{amplitude * np.sin(i / 20):.4f}".replace(".", ",")
            rows.append(f"2026-11-20 00:{i // 60:02d}:{i % 60:02d};{value};20,5;55,0")
        write(folder / name / "log_20261120.csv", "\n".join(rows) + "\n")
    return folder


def test_italian_excel_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", "Europe/Rome")
    proposal = guess.propose(italian_excel(tmp_path / "garden"))
    s = proposal.structure
    assert (s.files.delimiter, s.files.decimal, s.files.header) == (";", ",", True)
    assert s.files.pattern == "log_*.csv"
    assert (s.time.kind, s.time.column, s.time.zone) == (
        "datetime",
        "Date",
        "Europe/Rome",
    )
    assert s.signal.columns == ("CH1 (mV)",) and s.signal.unit == "mV"
    readings = s.environment.readings()
    assert readings["temperature_c"].column == "Temp"
    assert readings["humidity_pct"].column == "RH"
    assert s.recordings.split == "subfolder"
    assert set(proposal.pending) == {"time", "environment"}
    session = tables.read_table_session(tmp_path / "garden", s)
    assert session.recordings[2].samples["value_uv"].abs().max() == pytest.approx(
        2500, rel=0.01
    )
    assert session.environment[3].data["temperature_c"].iloc[0] == 20.5


def test_files_without_a_header_in_milliseconds(tmp_path: Path) -> None:
    rows = [f"{1_790_000_000_000 + i * 100},{12.5 + i % 3}" for i in range(50)]
    write(tmp_path / "l" / "one.txt", "\n".join(rows) + "\n")
    proposal = guess.propose(tmp_path / "l")
    s = proposal.structure
    assert not s.files.header and proposal.columns == ("1", "2")
    assert (s.time.kind, s.time.column, s.time.unit) == ("unix", "1", "ms")
    assert s.signal.columns == ("2",) and s.signal.unit == "mV"
    assert {"signal", "unit"} <= set(proposal.pending)
    assert s.recordings.split == "folder"


def test_metadata_lines_raw_codes_and_no_time(tmp_path: Path) -> None:
    lines = ["Logger 3000", "serial 42", "adc,ref"] + [
        f"{8_000_000 + (i * 997) % 5000},{i % 5}" for i in range(40)
    ]
    write(tmp_path / "m" / "a.csv", "\n".join(lines) + "\n")
    proposal = guess.propose(tmp_path / "m")
    s = proposal.structure
    assert s.files.skip_rows == 2 and proposal.columns == ("adc", "ref")
    assert s.time.kind == "rate" and "time" in proposal.pending
    assert s.signal.columns == ("adc",) and s.signal.unit == "uV"
    assert "raw converter codes" in guess.as_text(proposal)


def test_several_signal_columns_share_a_pattern(tmp_path: Path) -> None:
    rows = ["time,ch_1,ch_2,ch_3"] + [
        f"{1_790_000_000 + i},{i * 1e-5:.6f},{-i * 1e-5:.6f},0.0001" for i in range(30)
    ]
    write(tmp_path / "p" / "a.csv", "\n".join(rows) + "\n")
    s = guess.propose(tmp_path / "p").structure
    assert s.signal.pattern == "ch_*" and s.signal.combine == "separate"
    assert len(tables.plan(tmp_path / "p", s)) == 3


def test_nothing_to_propose_is_said(tmp_path: Path) -> None:
    (tmp_path / "e").mkdir()
    with pytest.raises(guess.ProposalError, match="looks like a table"):
        guess.propose(tmp_path / "e")
    write(tmp_path / "t" / "notes.txt", "hello\nworld\n")
    with pytest.raises(guess.ProposalError):
        guess.propose(tmp_path / "t")


def test_local_zone_and_rates_in_words(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", "Asia/Tokyo")
    assert guess.local_zone() == "Asia/Tokyo"
    assert guess.describe_rate(20.0) == "20 sps"
    assert guess.describe_rate(0.2) == "1 every 5 s"
    assert guess.describe_rate(None) == "—"


# ------------------------------------------------------------- management --


def make(name: str = "logger") -> structure.Structure:
    parsed, _, _ = structure.parse(
        {
            "format": "mycelia-input-structure",
            "revision": "1.0",
            "name": name,
            "title": "Logger",
            "time": {"kind": "unix", "column": "time"},
            "signal": {"columns": ["v"]},
        }
    )
    return parsed


def test_structures_are_stored_copied_renamed_and_removed(tmp_path: Path) -> None:
    project = tmp_path / "project"
    stored = structure.store(make(), Place.PROJECT, project)
    assert stored.path == project / "structures" / "logger.json"
    with pytest.raises(StructureError, match="already there"):
        structure.store(make(), Place.PROJECT, project)
    first = structure.duplicate(stored, Place.PROJECT, project)
    second = structure.duplicate(stored, Place.PROJECT, project)
    assert (first.structure.name, second.structure.name) == (
        "logger_copy",
        "logger_copy_2",
    )
    mine = structure.duplicate(stored, Place.USER, project)
    assert mine.path is not None and mine.path.parent == structure.user_folder()
    renamed = structure.rename(first, "garden", "Garden")
    assert (
        renamed.structure.title == "Garden"
        and not (project / "structures" / "logger_copy.json").exists()
    )
    with pytest.raises(StructureError, match="already there"):
        structure.rename(renamed, "logger")
    with pytest.raises(StructureError, match="lower-case"):
        structure.rename(renamed, "Not Valid")
    bundled = structure.find("october_2026_recorder")
    for change in (structure.remove, lambda f: structure.rename(f, "x")):
        with pytest.raises(StructureError, match="cannot be changed"):
            change(bundled)
    copy = structure.duplicate(bundled, Place.PROJECT, project)
    assert copy.structure.name == "october_2026_recorder_copy"
    exported = structure.export(renamed, tmp_path / "shared.json")
    assert json.loads(exported.read_text())["name"] == "garden"
    structure.remove(renamed)
    assert renamed.path is not None and not renamed.path.exists()
    with pytest.raises(StructureError, match="no project"):
        structure.folder_of(Place.PROJECT, None)


def test_the_command_line_proposes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from mycelia.cli.main import EXIT_OK, EXIT_REFUSED, main

    rows = ["time,ch_1"] + [f"{1_790_000_000 + i},{i * 1e-5:.6f}" for i in range(30)]
    write(tmp_path / "p" / "a.csv", "\n".join(rows) + "\n")
    assert main(["structure", "propose", str(tmp_path / "p")]) == EXIT_OK
    out = capsys.readouterr().out
    assert "Proposed for p" in out and '"format": "mycelia-input-structure"' in out
    (tmp_path / "e").mkdir()
    assert main(["structure", "propose", str(tmp_path / "e")]) == EXIT_REFUSED
