# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The monitoring station's recordings, from before the USNEA format.

From late 2025 to the summer of 2026 a station recorded *Schizophyllum
commune* on four electrodes with an ADS1262, and the environment beside it.
Its folders hold one folder per day, named by the date::

    01_week/
        2025-12-01/
            data_00-00-00.csv      timestamp_ns, channel_0 … channel_3
            ENV_2025-12-01.jsonl   temperature, pressure, humidity, light
            misc_2025-12-01.jsonl  the logger's own messages
            AS7265X_… AS7343_…     spectral sensors (not read: decision of 2026-11-19)

Three facts about these files decide how they are read.

**Time.** ``timestamp_ns`` is not a date: it counts nanoseconds on the
logging computer's monotonic clock, from when it started. Each line of
``ENV_*.jsonl`` carries both the sensor's ``epoch`` (wall clock, whole
seconds) and ``_recv_ns``, the arrival on that same monotonic clock. Their
difference is the offset from the logger's clock to the wall clock; its
median over the lines of a stretch is good to well under a second (the
epoch's own rounding). Each stretch between two restarts of the logger
(its clock going back) gets its own offset. A day with no environmental
line falls back on the time in its file name (local time of ``zone``),
with a warning. The recordings carry the wall-clock times: continuous
across restarts, which the logger's own clock is not, and precise to a
fraction of a microsecond at these magnitudes, far below the 0.2 s between
samples.

**Units.** The values are volts: every value is a whole multiple of
2.5 V / 2³¹, the ADS1262's step with a 2.5 V reference and gain 1, i.e. the
logger converted codes with gain 1. They are read as volts and stored in µV.
If the station's amplifier ran at another gain, every amplitude must be
divided by it (the session's instrument notes say so).

**Rate.** The station's scripts declared 20 samples per second; the files
hold about 5. The rate is measured from the clock, segment by segment, and
never assumed.

A session is the folder chosen: a week (its day folders) or a single day.
The four channels are four recordings spanning every day read; a stretch
with no sample for longer than :data:`GAP_FACTOR` typical steps, a day
missing, or the clock going back (the logger restarted) cuts a segment.
"""

from __future__ import annotations

import itertools
import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np
import pandas as pd

from trifola.core import fingerprint
from trifola.core.model import (
    ENVIRONMENT_COLUMNS,
    EnvironmentSeries,
    Interruption,
    Origin,
    Recording,
    Segment,
    Session,
)
from trifola.core.notices import Notices
from trifola.core.revisions import Revision
from trifola.core.tables import MIN_ROWS_FOR_RATE, _sample_table
from trifola.core.usnea.reader import SessionReadError

IMPORTER = "station"
TITLE = "HAUSTORIUM station (before USNEA)"
REVISION = Revision.parse("1.0")
"""Revision of this reading of the station's files (not a format of its own)."""

DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SAMPLE_FILES = ("data_*.csv", "ADS1262*.csv")
ENV_FILE = "ENV_*.jsonl"
CHANNEL = re.compile(r"^channel_(\d+)$")
FILE_TIME = re.compile(r"(\d{2})-(\d{2})-(\d{2})")

VOLT_STEP = 2.5 / 2**31
"""The step of every value in the files: one ADS1262 code, 2.5 V reference, gain 1."""

GAP_FACTOR = 5.0
"""A pause longer than this many typical steps cuts a segment."""

OFFSET_SPREAD_LIMIT_S = 5.0

RESTART_S = 1.0
"""The logger's clock going back by more than this is a restart."""

LINE_MARGIN_S = 120.0
"""Environmental lines that arrived this close to a run of samples belong to it
(the sensors write one a minute)."""
"""Above this spread in a day's clock offsets, the logger's clock jumped."""

DEFAULT_ZONE = "Europe/Rome"


@dataclass(frozen=True)
class Run:
    """Samples written in one stretch of the logger's clock (no restart inside)."""

    clock: np.ndarray
    values_uv: np.ndarray


@dataclass(frozen=True)
class DayRead:
    """One day: its runs set on the wall clock, and its environment."""

    name: str
    files: tuple[str, ...]
    runs: tuple[tuple[np.ndarray, np.ndarray, np.ndarray], ...]
    """Each run's logger clock, wall clock and values (µV)."""
    channels: tuple[str, ...]
    environment: pd.DataFrame | None
    offset_source: str


def day_folders(folder: Path) -> list[Path]:
    """The day folders under ``folder`` (itself if it is a day), in date order."""
    if _samples_in(folder):
        return [folder]
    found = [
        p
        for p in folder.rglob("*")
        if p.is_dir() and DAY.match(p.name) and _samples_in(p)
    ]
    return sorted(found, key=lambda p: (p.name, str(p)))


def looks_like(folder: Path) -> bool:
    """Whether ``folder`` holds the station's day folders (or is one)."""
    return folder.is_dir() and bool(day_folders(folder))


def _samples_in(folder: Path) -> list[Path]:
    files: list[Path] = []
    for pattern in SAMPLE_FILES:
        files.extend(sorted(folder.glob(pattern)))
    return files


def files_of(folder: Path) -> list[str]:
    """Every file the importer reads, relative to ``folder``."""
    names = []
    for day in day_folders(folder):
        for path in [*_samples_in(day), *sorted(day.glob(ENV_FILE))]:
            names.append(path.relative_to(folder).as_posix())
    return names


# ------------------------------------------------------------------ reading --


def _runs(stamps: np.ndarray) -> list[slice]:
    """Stretches of rows between two restarts: the clock going back by over 1 s."""
    back = np.flatnonzero(np.diff(stamps) < -RESTART_S) + 1
    edges = [0, *back.tolist(), len(stamps)]
    return [slice(a, b) for a, b in itertools.pairwise(edges) if b > a]


def _read_samples(
    paths: list[Path], notices: Notices, label: str
) -> tuple[list[Run], tuple[str, ...]]:
    frames = []
    channels: tuple[str, ...] | None = None
    for path in paths:
        frame = pd.read_csv(path, engine="c")
        if "timestamp_ns" not in frame.columns:
            raise SessionReadError(f"{path.name}: no 'timestamp_ns' column")
        names = tuple(
            sorted(
                (c for c in frame.columns if CHANNEL.match(str(c))),
                key=lambda c: int(CHANNEL.match(c).group(1)),  # type: ignore[union-attr]
            )
        )
        if not names:
            raise SessionReadError(f"{path.name}: no channel_N column")
        if channels is None:
            channels = names
        elif names != channels:
            raise SessionReadError(
                f"{label}: {path.name} has channels {', '.join(names)}, the day's "
                f"first file {', '.join(channels)}"
            )
        frames.append(frame)
    assert channels is not None
    whole = pd.concat(frames, ignore_index=True)
    stamps = pd.to_numeric(whole["timestamp_ns"], errors="coerce").to_numpy()
    values = whole[list(channels)].apply(pd.to_numeric, errors="coerce").to_numpy()
    usable = np.isfinite(stamps) & np.all(np.isfinite(values), axis=1)
    if not usable.all():
        notices.warning(
            "station.unreadable-rows",
            f"{label}: {int((~usable).sum())} row(s) without a time or a value are "
            "left out.",
        )
    seconds, values = stamps[usable].astype(np.int64) / 1e9, values[usable] * 1e6
    runs = []
    repeated_rows = 0
    for part in _runs(seconds):
        clock, run_values = seconds[part], values[part]
        order = np.argsort(clock, kind="stable")
        clock, run_values = clock[order], run_values[order]
        repeated = np.concatenate([[False], np.diff(clock) == 0])
        repeated_rows += int(repeated.sum())
        runs.append(Run(clock[~repeated], run_values[~repeated]))
    if repeated_rows:
        notices.warning(
            "station.repeated-rows",
            f"{label}: {repeated_rows} row(s) repeat the time of the row before; "
            "the first is kept.",
        )
    if len(runs) > 1:
        notices.info(
            "station.restart",
            f"{label}: the logger restarted {len(runs) - 1} time(s) during the day; "
            "each stretch is set on the wall clock on its own.",
        )
    return runs, channels


def _read_environment(paths: list[Path], notices: Notices, label: str) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for path in paths:
        for number, line in enumerate(
            path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1
        ):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
                data = item["data"]
                rows.append(
                    {
                        "epoch": float(item["epoch"]),
                        "recv": float(item["_recv_ns"]) / 1e9
                        if "_recv_ns" in item
                        else np.nan,
                        "temperature_c": data.get("temperature_C"),
                        "humidity_pct": data.get("humidity_%"),
                        "pressure_hpa": data.get("pressure_hPa"),
                        "light_lux": data.get("lux"),
                    }
                )
            except (ValueError, KeyError, TypeError):
                notices.warning(
                    "station.environment-line",
                    f"{label}: line {number} of {path.name} cannot be read; it is "
                    "left out.",
                )
    frame = pd.DataFrame(rows)
    for column in ("temperature_c", "humidity_pct", "pressure_hpa", "light_lux"):
        if column in frame:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return frame


def _file_start(day: Path, path: Path, zone: ZoneInfo) -> float | None:
    found = FILE_TIME.search(path.stem)
    if found is None:
        return None
    hour, minute, second = (int(v) for v in found.groups())
    moment = datetime.fromisoformat(day.name).replace(
        hour=hour, minute=minute, second=second, tzinfo=zone
    )
    return moment.timestamp()


def _line_runs(environment: pd.DataFrame | None) -> list[np.ndarray]:
    """The environmental lines of each stretch of the logger's clock, in file order."""
    if environment is None or not len(environment):
        return []
    recv = environment["recv"].to_numpy()
    known = np.flatnonzero(np.isfinite(recv))
    if not len(known):
        return []
    back = np.flatnonzero(np.diff(recv[known]) < -RESTART_S) + 1
    edges = [0, *back.tolist(), len(known)]
    return [known[a:b] for a, b in itertools.pairwise(edges) if b > a]


def _lines_for(
    runs: list[Run], line_runs: list[np.ndarray], recv: np.ndarray
) -> list[np.ndarray | None]:
    """The environmental lines that arrived during each run of samples.

    As many stretches of lines as of samples: paired in order. Otherwise each
    run takes the stretch of lines with most arrivals inside its clock range.
    """
    if not line_runs:
        return [None] * len(runs)
    if len(line_runs) == len(runs):
        return list(line_runs)
    chosen: list[np.ndarray | None] = []
    for run in runs:
        counts = [
            int(
                np.sum(
                    (recv[lines] >= run.clock[0] - LINE_MARGIN_S)
                    & (recv[lines] <= run.clock[-1] + LINE_MARGIN_S)
                )
            )
            for lines in line_runs
        ]
        best = int(np.argmax(counts))
        chosen.append(line_runs[best] if counts[best] else None)
    return chosen


def _offset(
    lines: np.ndarray | None, environment: pd.DataFrame, label: str, notices: Notices
) -> float | None:
    """Wall clock minus logger clock, from the lines of one stretch."""
    if lines is None or not len(lines):
        return None
    offsets = (
        environment["epoch"].to_numpy()[lines] - environment["recv"].to_numpy()[lines]
    )
    spread = float(np.percentile(offsets, 99) - np.percentile(offsets, 1))
    if spread > OFFSET_SPREAD_LIMIT_S:
        notices.warning(
            "station.clock-jump",
            f"{label}: the logger's clock moved by {spread:.0f} s against the "
            "sensors' during the day; times may be off by as much.",
        )
    return float(np.median(offsets))


def read_day(day: Path, base: Path, zone: ZoneInfo, notices: Notices) -> DayRead:
    """Read one day folder: each run set on the wall clock, and the environment."""
    label = day.name
    sample_paths = _samples_in(day)
    runs, channels = _read_samples(sample_paths, notices, label)
    env_paths = sorted(day.glob(ENV_FILE))
    environment = _read_environment(env_paths, notices, label) if env_paths else None
    line_runs = _line_runs(environment)
    recv = (
        environment["recv"].to_numpy()
        if environment is not None and len(environment)
        else np.array([])
    )
    pairs = _lines_for(runs, line_runs, recv)
    placed: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []
    line_offsets: list[tuple[np.ndarray, float]] = []
    sources: list[str] = []
    for number, (run, lines) in enumerate(zip(runs, pairs, strict=True)):
        offset = (
            _offset(lines, environment, label, notices)
            if environment is not None
            else None
        )
        if offset is not None:
            sources.append("environment")
            assert lines is not None
            line_offsets.append((lines, offset))
        elif number == 0:
            start = _file_start(day, sample_paths[0], zone)
            if start is None:
                raise SessionReadError(
                    f"{label}: no environmental line to set the clock and no time "
                    f"in the file name {sample_paths[0].name}"
                )
            offset = start - float(run.clock[0])
            sources.append("file name")
            notices.warning(
                "station.time-from-name",
                f"{label}: no environmental line with an arrival time; the time "
                f"comes from the file name {sample_paths[0].name} ({zone.key}), "
                "to the second.",
            )
        else:
            notices.warning(
                "station.run-without-time",
                f"{label}: {len(run.clock)} samples written after a restart have no "
                "environmental line to set their time; they are left out.",
            )
            continue
        placed.append((run.clock, run.clock + offset, run.values_uv))
    if environment is not None and len(environment):
        # lines on the same clock as the samples; the others keep their epoch
        t_unix = environment["epoch"].to_numpy(dtype=np.float64).copy()
        for lines, offset in line_offsets:
            t_unix[lines] = recv[lines] + offset
        environment = pd.DataFrame(
            {
                "t_unix": t_unix,
                "t_node_us": np.zeros(len(environment), dtype=np.int64),
                "temperature_c": environment["temperature_c"],
                "humidity_pct": environment["humidity_pct"],
                "pressure_hpa": environment["pressure_hpa"],
                "light_lux": environment["light_lux"],
            },
            columns=list(ENVIRONMENT_COLUMNS),
        ).sort_values("t_unix", kind="stable", ignore_index=True)
    return DayRead(
        name=label,
        files=tuple(
            p.relative_to(base).as_posix() for p in [*sample_paths, *env_paths]
        ),
        runs=tuple(placed),
        channels=channels,
        environment=environment,
        offset_source=", ".join(sorted(set(sources))),
    )


# ----------------------------------------------------------------- segments --


def segments(t_unix: np.ndarray, boot: np.ndarray) -> tuple[Segment, ...]:
    """Continuous stretches across days.

    A restart of the logger (a new ``boot``), or a pause longer than
    :data:`GAP_FACTOR` typical steps, cuts.
    """
    n = len(t_unix)
    if n == 0:
        return ()
    steps = np.diff(t_unix)
    positive = steps[steps > 0]
    typical = float(np.median(positive)) if len(positive) else 0.0
    restart = np.diff(boot) != 0
    pause = steps > GAP_FACTOR * typical if typical > 0 else np.zeros(n - 1, bool)
    breaks = np.flatnonzero(restart | pause) + 1
    starts, ends = [0, *breaks.tolist()], [*breaks.tolist(), n]
    found = []
    for i, (a, b) in enumerate(zip(starts, ends, strict=True)):
        rows = b - a
        span = float(t_unix[b - 1] - t_unix[a])
        rate = (rows - 1) / span if rows >= MIN_ROWS_FOR_RATE and span > 0 else None
        after = (
            Interruption.START
            if i == 0
            else Interruption.REBOOT
            if restart[a - 1]
            else Interruption.UNDECLARED_GAP
        )
        found.append(
            Segment(
                boot=int(boot[a]),
                first_sample=a,
                last_sample=b - 1,
                start_t=float(t_unix[a]),
                end_t=float(t_unix[b - 1]),
                rows=rows,
                after=after,
                measured_rate_sps=rate,
            )
        )
    return tuple(found)


# ------------------------------------------------------------------ session --


def instrument_notes(rates: list[float]) -> dict[str, Any]:
    """What is known of how the station recorded, with the rates measured."""
    return {
        "converter": "ADS1262",
        "values": "volts as written by the logger (codes x 2.5 V / 2^31, gain 1)",
        "if_gain_differs": "divide every amplitude by the amplifier's gain",
        "declared_rate_sps": 20.0,
        "measured_rate_sps": round(float(np.median(rates)), 3) if rates else None,
        "time": "logger's monotonic clock, set on the wall clock with the "
        "environmental sensors' arrival times",
    }


def document(zone: str, days: list[DayRead] | None = None) -> dict[str, Any]:
    """What is stored in the project to read the session again the same way."""
    return {
        "importer": IMPORTER,
        "revision": str(REVISION),
        "zone": zone,
        **({"days": [d.name for d in days]} if days is not None else {}),
    }


def read_station_session(
    folder: str | Path, name: str | None = None, zone: str = DEFAULT_ZONE
) -> Session:
    """Read a station folder: a week of day folders, or one day.

    Raises:
        SessionReadError: If nothing in the folder can be read.
    """
    path = Path(folder)
    if not path.is_dir():
        raise SessionReadError(f"{path} is not a folder")
    try:
        where = ZoneInfo(zone)
    except ZoneInfoNotFoundError:
        raise SessionReadError(f"unknown time zone '{zone}'") from None
    folders = day_folders(path)
    if not folders:
        raise SessionReadError(
            f"{path} holds no day folder with the station's files (data_*.csv)"
        )
    notices = Notices()
    days = [read_day(day, path, where, notices) for day in folders]
    channels = days[0].channels
    for day in days[1:]:
        if day.channels != channels:
            raise SessionReadError(
                f"{day.name} has channels {', '.join(day.channels)}, "
                f"{days[0].name} {', '.join(channels)}"
            )
    # one boot per run; a new day continues the boot when the clock goes on
    walls, values_parts, boots = [], [], []
    boot, last_clock = -1, None
    for day in days:
        for clock, wall, run_values in day.runs:
            if last_clock is None or clock[0] < last_clock:
                boot += 1
            last_clock = float(clock[-1])
            walls.append(wall)
            values_parts.append(run_values)
            boots.append(np.full(len(wall), boot, dtype=np.int64))
    if not walls:
        raise SessionReadError(f"nothing in {path} could be set on the wall clock")
    unix = np.concatenate(walls)
    values = np.concatenate(values_parts)
    boot_of = np.concatenate(boots)
    if np.any(np.diff(unix) <= 0):
        notices.warning(
            "station.overlap",
            "two stretches of the recording claim the same times; they are put in "
            "time order, but their clocks deserve a look.",
        )
        order = np.argsort(unix, kind="stable")
        unix, values, boot_of = unix[order], values[order], boot_of[order]
    cuts = segments(unix, boot_of)
    files = tuple(f for d in days for f in d.files)
    notes = instrument_notes(
        [g.measured_rate_sps for g in cuts if g.measured_rate_sps is not None]
    )
    recordings: dict[int, Recording] = {}
    for index, channel in enumerate(channels):
        samples = _sample_table(unix, None, values[:, index])
        samples["boot"] = boot_of
        recordings[index + 1] = Recording(
            node=index + 1,
            organism=None,
            organism_reference=None,
            mac=None,
            point=channel,
            display_unit="mV",
            samples=samples,
            segments=cuts,
            gaps=(),
            files=files,
            instrument=notes,
            declared_role=None,
        )
    environment: dict[int, EnvironmentSeries] = {}
    readings = [d.environment for d in days if d.environment is not None]
    if readings:
        number = len(channels) + 1
        environment[number] = EnvironmentSeries(
            node=number,
            sensors=("temperature_c", "humidity_pct", "pressure_hpa", "light_lux"),
            data=pd.concat(readings, ignore_index=True),
        )
    return Session(
        path=path,
        manifest=None,
        revision=REVISION,
        recordings=recordings,
        environment=environment,
        diary=(),
        notices=notices,
        origin=Origin(
            importer=IMPORTER,
            structure=IMPORTER,
            title=TITLE,
            document=document(zone, days),
            start_t=float(unix[0]),
            end_t=float(unix[-1]),
        ),
        title=name,
    )


def reopen_station_session(
    folder: str | Path,
    name: str | None,
    zone: str,
    samples: dict[int, pd.DataFrame],
    environment: dict[int, pd.DataFrame],
) -> Session:
    """A station session already read once, its tables from the project's cache."""
    path = Path(folder)
    if not samples:
        raise SessionReadError(f"{path}: nothing cached")
    first = next(iter(samples.values()))
    unix = first["t_unix"].to_numpy()
    cuts = segments(unix, first["boot"].to_numpy())
    files = tuple(files_of(path))
    notes = instrument_notes(
        [g.measured_rate_sps for g in cuts if g.measured_rate_sps is not None]
    )
    recordings = {
        node: Recording(
            node=node,
            organism=None,
            organism_reference=None,
            mac=None,
            point=f"channel_{node - 1}",
            display_unit="mV",
            samples=table,
            segments=cuts,
            gaps=(),
            files=files,
            instrument=notes,
            declared_role=None,
        )
        for node, table in sorted(samples.items())
    }
    series = {
        node: EnvironmentSeries(
            node=node,
            sensors=("temperature_c", "humidity_pct", "pressure_hpa", "light_lux"),
            data=data,
        )
        for node, data in sorted(environment.items())
    }
    return Session(
        path=path,
        manifest=None,
        revision=REVISION,
        recordings=recordings,
        environment=series,
        diary=(),
        notices=Notices(),
        origin=Origin(
            importer=IMPORTER,
            structure=IMPORTER,
            title=TITLE,
            document=document(zone),
            start_t=float(unix[0]),
            end_t=float(unix[-1]),
        ),
        title=name,
    )


def file_fingerprints(folder: Path) -> dict[str, str]:
    """The fingerprint of every file the importer reads."""
    return {name: fingerprint.of_file(folder / name) for name in files_of(folder)}


__all__ = [
    "IMPORTER",
    "TITLE",
    "VOLT_STEP",
    "day_folders",
    "files_of",
    "looks_like",
    "read_station_session",
    "reopen_station_session",
]
