# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Stage 6a: the monitoring station's folders, read as the station wrote them.

The reference day (two hours of 1 December 2025) is read with its real
clock and units; made-up days check what one real day cannot show: a
missing day, a restart of the logger, a day with no environmental line,
and a project that imports, reopens and notices a new day.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pytest

from support.station import reference_week, write_day
from trifola.core import station
from trifola.core.model import CLOCK_COLUMN, Interruption
from trifola.core.project import Project, SessionStatus
from trifola.core.usnea.reader import SessionReadError

T0 = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
ROME = ZoneInfo("Europe/Rome")


def test_the_reference_day_is_read_with_its_clock_and_units(tmp_path: Path) -> None:
    week = reference_week(tmp_path)
    assert station.looks_like(week) and station.looks_like(week / "2025-12-01")
    session = station.read_station_session(week)
    assert session.importer == "station" and session.name == "01_week"
    assert "station" in session.described
    assert sorted(session.recordings) == [1, 2, 3, 4]
    first = session.recordings[1]
    assert first.point == "channel_0" and first.rows == 36119
    # the files hold about 5 samples a second, not the 20 the scripts declared
    [segment] = first.segments
    assert segment.measured_rate_sps == pytest.approx(5.016, abs=0.005)
    assert first.instrument["measured_rate_sps"] == pytest.approx(5.016, abs=0.01)
    # the day begins at midnight, Rome time, to within a second
    start = datetime.fromtimestamp(session.start_t, ROME)
    assert (start.date().isoformat(), start.hour) in (
        ("2025-11-30", 23),
        ("2025-12-01", 0),
    )
    assert abs((start.hour * 3600 + start.minute * 60 + start.second) % 86400) in (
        *range(86390, 86400),
        *range(0, 10),
    )
    # volts as written, stored in µV: every value a whole ADS1262 step
    values = first.samples["value_uv"].to_numpy()
    steps = values / (station.VOLT_STEP * 1e6)
    assert np.allclose(steps, np.round(steps), atol=1e-3)
    assert np.abs(values).max() < 2.5e6
    # wall-clock times, always forward, about 0.2 s apart
    t = first.samples["t_unix"].to_numpy()
    assert CLOCK_COLUMN not in first.samples and np.all(np.diff(t) > 0)
    assert np.median(np.diff(t)) == pytest.approx(0.1993, abs=0.001)
    # the environment on the same clock: inside the hours of the samples
    [series] = session.environment.values()
    times = series.data["t_unix"].to_numpy()
    assert len(series.data) == 121
    assert session.end_t is not None
    assert times[0] > session.start_t - 120 and times[-1] < session.end_t + 120
    assert series.data["temperature_c"].between(-20, 50).all()
    assert list(session.notices) == []


def test_days_restarts_and_missing_days_cut_segments(tmp_path: Path) -> None:
    week = tmp_path / "02_week"
    offset = 1_764_424_920.0
    write_day(week, "2025-12-08", 1000.0, offset, hours=0.5)
    # 9 December missing; on the 10th the logger had restarted: its clock is small
    write_day(week, "2025-12-10", 50.0, offset + 2 * 86400 - 50.0 + 1000.0, hours=0.5)
    session = station.read_station_session(week, name="week two")
    assert session.name == "week two"
    cuts = session.recordings[1].segments
    assert [s.after for s in cuts] == [Interruption.START, Interruption.REBOOT]
    assert [s.boot for s in cuts] == [0, 1]
    assert cuts[1].start_t - cuts[0].end_t > 86400
    boots = session.recordings[1].samples["boot"].to_numpy()
    assert boots[0] == 0 and boots[-1] == 1
    assert session.origin is not None
    assert session.origin.document["days"] == ["2025-12-08", "2025-12-10"]


def test_a_day_without_environment_takes_its_time_from_the_file_name(
    tmp_path: Path,
) -> None:
    week = tmp_path / "w"
    write_day(week, "2025-12-02", 500.0, None, hours=0.2, file_time="06-30-00")
    session = station.read_station_session(week)
    start = datetime.fromtimestamp(session.start_t, ROME)
    assert (start.hour, start.minute, start.second) == (6, 30, 0)
    assert [n.code for n in session.notices] == ["station.time-from-name"]
    assert session.environment == {}


def test_a_clock_that_jumps_against_the_sensors_is_said(tmp_path: Path) -> None:
    week = tmp_path / "w"
    day = write_day(week, "2025-12-03", 500.0, 1.7e9, hours=1.0)
    lines = (day / "ENV_2025-12-03.jsonl").read_text().splitlines()
    # half the lines say a wall clock 60 s later: the logger's clock jumped
    moved = []
    for i, line in enumerate(lines):
        item = json.loads(line)
        if i >= 30:
            item["epoch"] += 60
        moved.append(json.dumps(item))
    (day / "ENV_2025-12-03.jsonl").write_text("\n".join(moved) + "\n")
    session = station.read_station_session(week)
    assert "station.clock-jump" in [n.code for n in session.notices]


def test_what_is_not_a_station_folder_is_refused(tmp_path: Path) -> None:
    assert not station.looks_like(tmp_path)
    with pytest.raises(SessionReadError, match="no day folder"):
        station.read_station_session(tmp_path)
    with pytest.raises(SessionReadError, match="not a folder"):
        station.read_station_session(tmp_path / "missing")
    week = tmp_path / "w"
    write_day(week, "2025-12-02", 0.0, None, hours=0.05, file_time="no-time")
    (week / "2025-12-02" / "data_no-time.csv").rename(
        week / "2025-12-02" / "data_x.csv"
    )
    with pytest.raises(SessionReadError, match="no time in the file name"):
        station.read_station_session(week)
    with pytest.raises(SessionReadError, match="unknown time zone"):
        station.read_station_session(week, zone="Mars/Olympus")


def test_a_project_imports_reopens_and_notices_a_new_day(tmp_path: Path) -> None:
    project = Project.create(tmp_path / "project", when=T0)
    week = tmp_path / "03_week"
    write_day(week, "2025-12-15", 1000.0, 1.765e9, hours=0.3)
    report = project.import_session(week, when=T0)
    assert report.session.importer == "station"
    assert [r.node for r in report.recordings] == [1, 2, 3, 4]
    entry = project.entry("03_week")
    assert entry["importer"] == "station" and entry["structure"]["zone"]
    assert entry["environment"]
    # from the cache, the same session
    again = project.open_session("03_week")
    assert again.importer == "station" and again.recordings[2].rows == 5400
    # what the instrument declared survives the cache: the nodes need it
    assert again.recordings[2].instrument["declared_rate_sps"] == 20.0
    assert again.recordings[2].instrument["measured_rate_sps"] == pytest.approx(5.0)
    assert again.recordings[2].segments == report.session.recordings[2].segments
    assert len(again.environment[5].data) == len(report.session.environment[5].data)
    assert project.verify_session("03_week").status is SessionStatus.FOUND
    # a day more in the folder: the session has changed
    write_day(week, "2025-12-16", 90000.0, 1.765e9, hours=0.1)
    check = project.verify_session("03_week")
    assert check.status is SessionStatus.CHANGED
    assert any("2025-12-16" in name for name in check.changed)
    renewed = project.import_again("03_week", when=T0)
    assert renewed.session.origin is not None
    assert renewed.session.origin.document["days"] == ["2025-12-15", "2025-12-16"]
    assert project.verify_session("03_week").status is SessionStatus.FOUND


def test_a_restart_inside_a_day_gets_its_own_offset(tmp_path: Path) -> None:
    week = tmp_path / "w"
    offset = 1_765_000_000.0
    day = write_day(week, "2025-12-04", 5000.0, offset, hours=0.5)
    # the first run ends at clock 6800 s; the logger restarts, its clock back at
    # 20 s, on the wall clock 1020 s after the end of the first run
    later = write_day(tmp_path / "other", "2025-12-04", 20.0, offset + 7800.0)
    data = (later / "data_00-00-00.csv").read_text().splitlines()[1:]
    with (day / "data_00-00-00.csv").open("a") as out:
        out.write("\n".join(data) + "\n")
    env = (later / "ENV_2025-12-04.jsonl").read_text()
    with (day / "ENV_2025-12-04.jsonl").open("a") as out:
        out.write(env)
    session = station.read_station_session(week)
    cuts = session.recordings[1].segments
    assert [s.after for s in cuts] == [Interruption.START, Interruption.REBOOT]
    # each run on its own offset: the pause is where the sensors put it
    assert cuts[1].start_t - cuts[0].end_t == pytest.approx(1020.2, abs=1.0)
    assert "station.restart" in [n.code for n in session.notices]
    assert "station.clock-jump" not in [n.code for n in session.notices]
