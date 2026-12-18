# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Reading a folder of CSV files as a session, by an input structure.

:func:`read_table_session` turns the files into the same
:class:`~mycelia.core.model.Session` the USNEA reader returns, so everything
after the import (checks, review sheets, campaigns, the cache, the nodes) is
the same whatever wrote the files.

What the reader does, in order, for each recording the structure describes:

1. it reads the files in name order, refusing none silently: a file that
   cannot be read, or lacks a column, is left out with an error notice;
2. it orders the rows by time (a stable sort, so equal times keep the order
   of the files) and keeps the first of rows with the same time;
3. it leaves out rows whose time or signal is missing or not a number, and
   says how many;
4. it combines the signal columns as the structure says, then turns them
   into µV;
5. it cuts the recording into continuous stretches where a pause is longer
   than ``pause_factor`` times the typical step. Those gaps are *deduced*:
   nothing in the files declares them (design, section 2).

Times counted by the instrument are kept on its own clock beside the wall
clock (:data:`~mycelia.core.model.CLOCK_COLUMN`): the differences, which
analyses use, then stay exactly as the instrument wrote them.
"""

from __future__ import annotations

import fnmatch
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np
import pandas as pd

from mycelia.core.model import (
    CLOCK_COLUMN,
    ENVIRONMENT_COLUMNS,
    SAMPLE_COLUMNS,
    EnvironmentSeries,
    Interruption,
    Origin,
    Recording,
    Segment,
    Session,
)
from mycelia.core.notices import Notices
from mycelia.core.revisions import Revision
from mycelia.core.structure import TIME_UNITS, Signal, Structure
from mycelia.core.usnea.reader import SessionReadError

READER_VERSION = "1.0"
"""Version of this reader. It enters every fingerprint: raise it whenever
what :func:`read_table_session` returns for the same files can change."""

MIN_ROWS_FOR_RATE = 16
"""Shortest stretch whose rate is measured."""


@dataclass(frozen=True)
class Part:
    """One recording the structure makes of the files.

    Attributes:
        key: Identifies it in the structure: the subfolder, the file (without
            its suffix), or ``""`` for the whole folder; with ``:column``
            when separate columns make separate recordings.
        group: The subfolder or file it comes from (``""`` for the folder).
        column: The signal column, when each column is a recording.
        files: Its files, relative to the session folder.
    """

    key: str
    group: str
    column: str | None
    files: tuple[str, ...]


# ------------------------------------------------------------------ files --


def matching_files(folder: Path, structure: Structure) -> list[str]:
    """The files the structure reads, relative to the folder, in name order."""
    return files_like(folder, structure.files.pattern, structure.files.recursive)


def files_like(folder: Path, pattern: str, recursive: bool = True) -> list[str]:
    """Files matching a pattern, relative to the folder, in name order."""
    found = folder.rglob(pattern) if recursive else folder.glob(pattern)
    relative = []
    for path in found:
        if not path.is_file():
            continue
        parts = path.relative_to(folder).parts
        if any(p.startswith(".") for p in parts):
            continue  # hidden files and folders are never data
        relative.append(Path(*parts).as_posix())
    return sorted(relative)


def _groups(
    files: Sequence[str], structure: Structure, notices: Notices
) -> dict[str, list[str]]:
    split = structure.recordings.split
    groups: dict[str, list[str]] = {}
    outside: list[str] = []
    for name in files:
        parts = name.split("/")
        if split == "folder":
            key = ""
        elif split == "subfolder":
            if len(parts) < 2:
                outside.append(name)
                continue
            key = parts[0]
        else:
            key = name.rsplit(".", 1)[0] if "." in parts[-1] else name
        groups.setdefault(key, []).append(name)
    if outside:
        notices.warning(
            "table.outside-subfolders",
            f"{len(outside)} file(s) sit directly in the folder, not in a subfolder: "
            f"each subfolder is a recording, so they are left out ({outside[0]}"
            + (", …)" if len(outside) > 1 else ")"),
        )
    return dict(sorted(groups.items()))


def signal_columns(columns: Sequence[str], structure: Structure) -> list[str]:
    """The columns the structure takes as the signal.

    Listed columns come in the order listed; a pattern keeps the file's order.
    """
    return columns_of(columns, structure.signal)


def columns_of(columns: Sequence[str], spec: Signal) -> list[str]:
    """The columns a signal specification takes, among those of a file."""
    if spec.columns:
        return [c for c in spec.columns if c in columns]
    assert spec.pattern is not None
    pattern = spec.pattern.lower()
    return [c for c in columns if fnmatch.fnmatchcase(c.lower(), pattern)]


def plan(
    folder: Path, structure: Structure, notices: Notices | None = None
) -> list[Part]:
    """The recordings the structure makes of a folder, before reading values.

    Separate columns are known only once a file is read, so for
    ``combine == "separate"`` the first readable file of each group is
    looked at for its columns.

    Raises:
        SessionReadError: If no file matches the structure.
    """
    notices = notices if notices is not None else Notices()
    files = matching_files(folder, structure)
    if not files:
        raise SessionReadError(
            f"no file in {folder} matches '{structure.files.pattern}' "
            f"(input structure '{structure.label}')"
        )
    parts: list[Part] = []
    for group, names in _groups(files, structure, notices).items():
        columns: list[str | None] = [None]
        if structure.signal.combine == "separate":
            header = _header(folder, names, structure)
            found = signal_columns(header, structure) if header else []
            if len(found) > 1:
                columns = list(found)
        for column in columns:
            key = (
                group if column is None else (f"{group}:{column}" if group else column)
            )
            parts.append(Part(key, group, column, tuple(names)))
    return parts


def _read_options(structure: Structure) -> dict[str, object]:
    spec = structure.files
    return {
        "sep": spec.delimiter,
        "decimal": spec.decimal,
        "encoding": spec.encoding,
        "skiprows": spec.skip_rows,
        "comment": spec.comment,
        "header": 0 if spec.header else None,
    }


def _named(frame: pd.DataFrame, structure: Structure) -> pd.DataFrame:
    if structure.files.header:
        frame.columns = [str(c).strip() for c in frame.columns]
    else:
        frame.columns = [str(i + 1) for i in range(len(frame.columns))]
    return frame


def _header(folder: Path, names: Sequence[str], structure: Structure) -> list[str]:
    for name in names:
        try:
            frame = pd.read_csv(folder / name, nrows=0, **_read_options(structure))  # type: ignore[call-overload]
        except (OSError, ValueError, UnicodeDecodeError):
            continue
        return list(_named(frame, structure).columns)
    return []


def _read_files(
    folder: Path,
    names: Sequence[str],
    structure: Structure,
    node: int,
    notices: Notices,
) -> pd.DataFrame | None:
    """The group's files, one after another; unreadable ones left out, said."""
    required = structure.required_columns()
    pieces: list[pd.DataFrame] = []
    for name in names:
        try:
            frame = pd.read_csv(folder / name, **_read_options(structure))  # type: ignore[call-overload]
        except (OSError, ValueError, UnicodeDecodeError) as problem:
            notices.error(
                "table.unreadable",
                f"{name} cannot be read as the structure describes it "
                f"({str(problem).splitlines()[0]}); it is left out.",
                node=node,
                file=name,
            )
            continue
        frame = _named(frame, structure)
        missing = [c for c in required if c not in frame.columns]
        if missing:
            notices.error(
                "table.missing-columns",
                f"{name} lacks the column(s) {', '.join(missing)}; it is left out.",
                node=node,
                file=name,
            )
            continue
        if not signal_columns(list(frame.columns), structure):
            notices.error(
                "table.no-signal",
                f"{name} has no column matching the signal "
                f"('{structure.signal.pattern}'); it is left out.",
                node=node,
                file=name,
            )
            continue
        pieces.append(frame)
    if not pieces:
        return None
    return pd.concat(pieces, ignore_index=True) if len(pieces) > 1 else pieces[0]


# ------------------------------------------------------------------- time --


def _zone(name: str | None, notices: Notices, node: int) -> ZoneInfo:
    if name is None:
        notices.warning(
            "time.zone-assumed",
            "The times carry no time zone and the structure names none: they are "
            "read as UTC.",
            node=node,
        )
        return ZoneInfo("UTC")
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise SessionReadError(f"unknown time zone {name!r} in the structure") from None


def _numbers(series: pd.Series) -> pd.Series:
    if pd.api.types.is_numeric_dtype(series):
        return series
    return pd.to_numeric(series, errors="coerce")


def _datetimes(
    series: pd.Series, form: str | None, zone: str | None, notices: Notices, node: int
) -> np.ndarray:
    """Seconds since 1970 of text dates and times; NaN where unreadable."""
    parsed = pd.to_datetime(series, format=form or "ISO8601", errors="coerce")
    if parsed.dt.tz is None:
        parsed = parsed.dt.tz_localize(
            _zone(zone, notices, node), ambiguous="NaT", nonexistent="NaT"
        )
    parsed = parsed.dt.tz_convert("UTC")
    values = parsed.to_numpy(dtype="datetime64[ns]").astype("int64").astype(np.float64)
    values[parsed.isna().to_numpy()] = np.nan
    return values / 1e9


def _start(text: str, zone: str | None, notices: Notices, node: int) -> float:
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise SessionReadError(
            f"the structure's start {text!r} is not an ISO 8601 date and time"
        ) from None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_zone(zone, notices, node))
    return moment.astimezone(UTC).timestamp()


@dataclass(frozen=True)
class Times:
    """The time of every row, and how to order them."""

    sort_key: np.ndarray
    clock: np.ndarray | None
    """Seconds on the instrument's clock, or ``None`` for wall-clock times."""
    unix: np.ndarray | None
    """Wall-clock seconds, for ``unix`` and ``datetime`` times."""


def _times(
    frame: pd.DataFrame, structure: Structure, notices: Notices, node: int
) -> Times:
    spec = structure.time
    if spec.kind == "rate":
        assert spec.rate_sps is not None
        clock = np.arange(len(frame), dtype=np.float64) / spec.rate_sps
        return Times(clock, clock, None)
    assert spec.column is not None
    if spec.kind == "datetime":
        unix = _datetimes(frame[spec.column], spec.format, spec.zone, notices, node)
        return Times(unix, None, unix)
    raw = _numbers(frame[spec.column])
    key = raw.to_numpy()
    seconds = raw.to_numpy(dtype=np.float64)
    if spec.unit != "s":
        seconds = seconds / TIME_UNITS[spec.unit]
    if spec.kind == "unix":
        return Times(key, None, seconds)
    return Times(key, seconds, None)


def _anchor(
    frame: pd.DataFrame,
    first: int,
    structure: Structure,
    notices: Notices,
    node: int,
) -> float:
    """Wall-clock time of the first sample of an instrument-clock recording."""
    spec = structure.time
    wall = spec.wall_clock
    if wall is not None:
        cell = frame[wall.column].iloc[[first]]
        if wall.kind == "datetime":
            value = float(_datetimes(cell, wall.format, wall.zone, notices, node)[0])
        else:
            value = float(_numbers(cell).iloc[0])
            if wall.unit != "s":
                value /= TIME_UNITS[wall.unit]
        if np.isfinite(value):
            return value
        notices.warning(
            "time.no-wall-clock",
            f"The wall-clock column '{wall.column}' is empty at the first sample.",
            node=node,
        )
    if spec.start is not None:
        return _start(spec.start, spec.zone, notices, node)
    notices.warning(
        "time.no-wall-clock",
        "The structure gives no wall clock (no wall_clock column, no start): times "
        "count from the first sample, and dates are not known.",
        node=node,
    )
    return 0.0


# --------------------------------------------------------------- segments --


def build_segments(
    t_unix: np.ndarray, clock: np.ndarray, factor: float
) -> tuple[Segment, ...]:
    """Continuous stretches: a pause longer than ``factor`` typical steps cuts."""
    n = len(clock)
    if n == 0:
        return ()
    step = float(np.median(np.diff(clock))) if n > 1 else 0.0
    breaks = (
        [int(b) for b in np.flatnonzero(np.diff(clock) > factor * step) + 1]
        if step > 0
        else []
    )
    starts, ends = [0, *breaks], [*breaks, n]
    segments = []
    for i, (a, b) in enumerate(zip(starts, ends, strict=True)):
        rows = b - a
        span = float(clock[b - 1] - clock[a])
        rate = (rows - 1) / span if rows >= MIN_ROWS_FOR_RATE and span > 0 else None
        segments.append(
            Segment(
                boot=0,
                first_sample=a,
                last_sample=b - 1,
                start_t=float(t_unix[a]),
                end_t=float(t_unix[b - 1]),
                rows=rows,
                after=Interruption.START if i == 0 else Interruption.UNDECLARED_GAP,
                measured_rate_sps=rate,
            )
        )
    return tuple(segments)


def _sample_table(
    t_unix: np.ndarray, clock: np.ndarray | None, value: np.ndarray
) -> pd.DataFrame:
    n = len(value)
    relative = clock if clock is not None else t_unix - t_unix[0]
    table = pd.DataFrame(
        {
            "boot": np.zeros(n, dtype=np.int64),
            "sample": np.arange(n, dtype=np.int64),
            "t_unix": t_unix,
            "t_node_us": np.round((relative - relative[0]) * 1e6).astype(np.int64)
            if n
            else np.zeros(0, dtype=np.int64),
            "value_uv": value,
            "value_uv_written": value,
            "code": np.full(n, np.nan),
            "adc_status": np.full(n, np.nan),
            "config_word": np.full(n, np.nan),
            "quality": np.zeros(n, dtype=np.int64),
        },
        columns=list(SAMPLE_COLUMNS),
    )
    if clock is not None:
        table[CLOCK_COLUMN] = clock
    return table


def segments_of(samples: pd.DataFrame, structure: Structure) -> tuple[Segment, ...]:
    """The continuous stretches of a sample table this reader made."""
    t_unix = samples["t_unix"].to_numpy(dtype=np.float64)
    clock = (
        samples[CLOCK_COLUMN].to_numpy(dtype=np.float64)
        if CLOCK_COLUMN in samples.columns
        else t_unix
    )
    return build_segments(t_unix, clock, structure.segments.pause_factor)


# ------------------------------------------------------------ environment --


def _convert(name: str, unit: str, values: np.ndarray) -> np.ndarray:
    if name == "temperature_c":
        if unit in ("F", "°F"):
            return (values - 32.0) * 5.0 / 9.0
        if unit == "K":
            return values - 273.15
    if name == "pressure_hpa":
        if unit == "Pa":
            return values / 100.0
        if unit == "kPa":
            return values * 10.0
    return values


def _environment(
    frame: pd.DataFrame, order: np.ndarray, t_unix: np.ndarray, structure: Structure
) -> pd.DataFrame | None:
    readings = structure.environment.readings()
    present = {n: r for n, r in readings.items() if r.column in frame.columns}
    if not present:
        return None
    data = {
        "t_unix": t_unix,
        "t_node_us": np.zeros(len(t_unix), dtype=np.int64),
    }
    for name in ENVIRONMENT_COLUMNS[2:]:
        reading = present.get(name)
        if reading is None:
            data[name] = np.full(len(t_unix), np.nan)
        else:
            values = _numbers(frame[reading.column]).to_numpy(dtype=np.float64)[order]
            data[name] = _convert(name, reading.unit, values)
    return pd.DataFrame(data, columns=list(ENVIRONMENT_COLUMNS))


# ---------------------------------------------------------------- reading --


def _label(part: Part, structure: Structure, folder: Path) -> str:
    names = structure.recordings.names
    if part.key in names:  # "" names the one recording of a whole folder
        return names[part.key]
    for candidate in (part.group, part.column):
        if candidate and candidate in names:
            return names[candidate]
    if part.column and part.group:
        return f"{part.group} {part.column}"
    return part.column or part.group or folder.name


def proposed_role(part: Part, structure: Structure) -> str | None:
    """The role the structure proposes for a recording, if any."""
    roles = structure.recordings.roles
    if part.key in roles:
        return roles[part.key]
    for candidate in (part.group, part.column):
        if candidate and candidate in roles:
            return roles[candidate]
    return None


def _values(frame: pd.DataFrame, part: Part, structure: Structure) -> np.ndarray:
    spec = structure.signal
    columns = (
        [part.column]
        if part.column is not None
        else signal_columns(list(frame.columns), structure)
    )
    numbers = np.column_stack(
        [_numbers(frame[c]).to_numpy(dtype=np.float64) for c in columns]
    )
    if spec.combine == "difference":
        combined = numbers[:, 0] - numbers[:, 1]
    elif spec.combine == "mean" or numbers.shape[1] == 1:
        combined = numbers.mean(axis=1)
    else:
        combined = numbers[:, 0]  # separate, but only one column was found
    result: np.ndarray = combined * spec.factor
    return result


@dataclass(frozen=True)
class ReadPart:
    """A recording as read, before it is put into the session."""

    part: Part
    samples: pd.DataFrame
    environment: pd.DataFrame | None


def read_part(
    folder: Path, part: Part, structure: Structure, node: int, notices: Notices
) -> ReadPart | None:
    """One recording's samples (and environment), or ``None`` if nothing is usable."""
    frame = _read_files(folder, part.files, structure, node, notices)
    if frame is None:
        notices.error(
            "table.none",
            f"{part.key or folder.name}: no file could be read; it is left out.",
            node=node,
        )
        return None
    times = _times(frame, structure, notices, node)
    value = _values(frame, part, structure)
    if structure.time.kind == "rate":
        order = np.arange(len(frame))
    else:
        order = np.argsort(times.sort_key, kind="stable")
        if len(order) > 1 and np.any(order[1:] < order[:-1]):
            notices.info(
                "table.unsorted",
                "The rows were not in time order across the files; they were sorted.",
                node=node,
            )
    seconds = times.clock if times.clock is not None else times.unix
    assert seconds is not None
    seconds, value = seconds[order], value[order]
    sort_key = times.sort_key[order]
    usable = np.isfinite(seconds) & np.isfinite(value)
    dropped = int((~usable).sum())
    if dropped:
        notices.warning(
            "table.dropped-rows",
            f"{dropped} row(s) have no readable time or signal; they are left out.",
            node=node,
        )
    order, seconds, value, sort_key = (
        order[usable],
        seconds[usable],
        value[usable],
        sort_key[usable],
    )
    if len(sort_key) > 1:
        repeated = np.concatenate(([False], sort_key[1:] == sort_key[:-1]))
        if repeated.any():
            notices.warning(
                "table.duplicate-times",
                f"{int(repeated.sum())} row(s) repeat the time of the row before; "
                "the first of each is kept.",
                node=node,
            )
            keep = ~repeated
            order, seconds, value = order[keep], seconds[keep], value[keep]
    if len(value) == 0:
        notices.error(
            "table.empty",
            f"{part.key or folder.name}: no usable row; it is left out.",
            node=node,
        )
        return None
    if times.clock is not None:
        anchor = _anchor(frame, int(order[0]), structure, notices, node)
        t_unix = anchor + (seconds - seconds[0])
        clock: np.ndarray | None = seconds
    else:
        t_unix, clock = seconds, None
    samples = _sample_table(t_unix, clock, value)
    environment = _environment(frame, order, t_unix, structure)
    return ReadPart(part, samples, environment)


def _recording(
    folder: Path, part: Part, node: int, samples: pd.DataFrame, structure: Structure
) -> Recording:
    return Recording(
        node=node,
        organism=structure.recordings.organism,
        organism_reference=None,
        mac=None,
        point=_label(part, structure, folder),
        display_unit=None,
        samples=samples,
        segments=segments_of(samples, structure),
        gaps=(),
        files=part.files,
        instrument=dict(structure.instrument),
        declared_role=proposed_role(part, structure),
    )


def _session(
    folder: Path,
    structure: Structure,
    name: str | None,
    recordings: dict[int, Recording],
    environment: dict[int, EnvironmentSeries],
    notices: Notices,
) -> Session:
    starts = [float(r.samples["t_unix"].iloc[0]) for r in recordings.values()]
    ends = [float(r.samples["t_unix"].iloc[-1]) for r in recordings.values()]
    origin = Origin(
        importer="csv",
        structure=structure.name,
        title=structure.label,
        document=structure.document(),
        start_t=min(starts) if starts else 0.0,
        end_t=max(ends) if ends else None,
    )
    return Session(
        path=folder,
        manifest=None,
        revision=Revision.parse(structure.revision),
        recordings=recordings,
        environment=environment,
        diary=(),
        notices=notices,
        origin=origin,
        title=name,
    )


def _environment_series(
    number: int, data: pd.DataFrame, structure: Structure
) -> EnvironmentSeries:
    return EnvironmentSeries(
        node=number,
        sensors=tuple(structure.environment.readings()),
        data=data,
    )


def read_table_session(
    folder: str | Path,
    structure: Structure,
    name: str | None = None,
    remarks: Sequence[str] = (),
    newer: bool = False,
    max_files: int | None = None,
) -> Session:
    """Read a folder of CSV files with an input structure.

    Args:
        folder: The folder the structure is applied to.
        structure: How to read it.
        name: The session's name in the project; the folder's name if not given.
        remarks: What reading the structure noticed (unknown keys).
        newer: Whether the structure is of a newer minor revision.
        max_files: Read only the first files of each recording, for a quick
            preview; ``None`` reads them all (an import always does).

    Raises:
        SessionReadError: If no file matches, or no recording can be read.
    """
    path = Path(folder)
    if not path.is_dir():
        raise SessionReadError(f"{path} is not a folder")
    notices = Notices()
    for remark in remarks:
        (notices.info if newer else notices.warning)("structure.unknown-key", remark)
    parts = plan(path, structure, notices)
    if max_files is not None:
        parts = [replace(p, files=p.files[:max_files]) for p in parts]
    recordings: dict[int, Recording] = {}
    environment: dict[int, EnvironmentSeries] = {}
    read: list[ReadPart] = []
    for number, part in enumerate(parts, start=1):
        found = read_part(path, part, structure, number, notices)
        if found is not None:
            read.append(found)
            recordings[number] = _recording(
                path, part, number, found.samples, structure
            )
    if not recordings:
        raise SessionReadError(
            f"nothing in {path} could be read with the input structure "
            f"'{structure.label}'"
        )
    groups_done: set[str] = set()
    next_number = len(parts) + 1
    for item in read:
        if item.environment is None or item.part.group in groups_done:
            continue
        groups_done.add(item.part.group)
        environment[next_number] = _environment_series(
            next_number, item.environment, structure
        )
        next_number += 1
    return _session(path, structure, name, recordings, environment, notices)


def reopen_table_session(
    folder: str | Path,
    structure: Structure,
    name: str | None,
    samples: dict[int, pd.DataFrame],
    environment: dict[int, pd.DataFrame],
) -> Session:
    """A session already read once, from the project's cache.

    The parts are planned again from the files (cheap: only headers are
    read), the samples and environmental readings come from the cache, and
    the segments are rebuilt exactly as :func:`read_table_session` builds
    them. The caller knows the cached tables still match the files.

    Raises:
        SessionReadError: If the plan no longer has a recording the cache has.
    """
    path = Path(folder)
    parts = plan(path, structure)
    recordings: dict[int, Recording] = {}
    for number, part in enumerate(parts, start=1):
        table = samples.get(number)
        if table is not None:
            recordings[number] = _recording(path, part, number, table, structure)
    if set(recordings) != set(samples):
        raise SessionReadError(f"{path} no longer holds the recordings it held")
    series = {
        number: _environment_series(number, data, structure)
        for number, data in sorted(environment.items())
    }
    return _session(path, structure, name, recordings, series, Notices())
