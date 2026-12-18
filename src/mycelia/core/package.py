# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Reading an open package back: the sessions someone shared.

An open package (``docs/SHARING.md``, written by
:mod:`mycelia.engine.sharing`) describes itself: MYCELIA needs no input
structure to read it. A package may hold several sessions; each is imported
on its own, under its name in the package.

Before anything is read, every file is checked against its SHA-256: a
package that changed since it was written is refused, with the files that
differ. What the package says of each recording (its organism, position,
segments and the instrument's notes) is read as it is; the judgements of
the review sheets (``annotations.csv``, ``excluded_windows.csv``) are
handed to the project, which proposes them in the new sheets, saying where
they come from (:meth:`mycelia.core.project.Project.import_package`).
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from mycelia.core import revisions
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

IMPORTER = "package"
MARKER = "mycelia-package.json"
CHECKSUMS = "SHA256SUMS"
FORMAT_NAME = "mycelia-package"
TITLE = "an open package"


class PackageError(ValueError):
    """A folder that is not a package, or a package that cannot be read."""


def looks_like(folder: Path) -> bool:
    """Whether a folder is an open package MYCELIA wrote."""
    return (Path(folder) / MARKER).is_file()


def is_archive(path: Path) -> bool:
    """Whether a path is a ``.zip`` file, as packages are sent."""
    return Path(path).is_file() and Path(path).suffix.lower() == ".zip"


def marker(folder: Path) -> dict[str, Any]:
    """The package's ``mycelia-package.json``, checked.

    Raises:
        PackageError: If it is missing, not a package, or of a revision this
            build cannot read.
    """
    path = Path(folder) / MARKER
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as problem:
        raise PackageError(
            f"{folder} is not a package MYCELIA can open: {problem}"
        ) from None
    if document.get("format") != FORMAT_NAME:
        raise PackageError(f"{path} is not a MYCELIA package marker")
    found = Revision.parse(str(document.get("revision")))
    if not revisions.is_readable(found, revisions.PACKAGE):
        raise PackageError(
            f"the package is of revision {found}, which this build cannot read: "
            "update MYCELIA"
        )
    return dict(document)


def sessions_in(folder: Path) -> list[str]:
    """The names of the sessions a package holds, in order."""
    return [str(s["name"]) for s in marker(folder).get("sessions", [])]


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def check(folder: Path) -> None:
    """Refuse a package whose files are not those it was written with.

    Raises:
        PackageError: If ``SHA256SUMS`` is missing, or a file is missing or
            changed.
    """
    folder = Path(folder)
    listing = folder / CHECKSUMS
    if not listing.is_file():
        raise PackageError(f"{folder} has no {CHECKSUMS}: it cannot be checked")
    wrong, missing = [], []
    for line in listing.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, _, name = line.partition("  ")
        path = folder / name.strip()
        if not path.is_file():
            missing.append(name.strip())
        elif _sha256(path) != digest.strip():
            wrong.append(name.strip())
    if wrong or missing:
        parts = []
        if wrong:
            parts.append(f"changed since it was written: {', '.join(wrong)}")
        if missing:
            parts.append(f"missing: {', '.join(missing)}")
        raise PackageError(
            "the package is not as it was written (" + "; ".join(parts) + "): ask "
            "whoever shared it for a new copy"
        )


def unpack(archive: Path, into: Path, marker: str = MARKER) -> Path:
    """Unpack a package sent as a ``.zip`` into a new folder under ``into``.

    ``marker`` is the file that says what the package is (a catalogue's is
    ``catalogue.json``); the archive must hold exactly one.

    The package's own folder inside the archive keeps its name (``_2``,
    ``_3``… if one is already there, unless it is the same package, whose
    folder is used again). Nothing is written outside ``into``.

    Raises:
        PackageError: If the file is not a zip, holds no package, or names
            a file outside its own folder.
    """
    archive = Path(archive)
    try:
        opened = zipfile.ZipFile(archive)
    except (OSError, zipfile.BadZipFile) as problem:
        raise PackageError(f"{archive.name} is not a zip file: {problem}") from None
    with opened:
        names = [n for n in opened.namelist() if not n.endswith("/")]
        markers = [n for n in names if n.rsplit("/", 1)[-1] == marker]
        if len(markers) != 1:
            raise PackageError(
                f"{archive.name} holds no package MYCELIA can open"
                if not markers
                else f"{archive.name} holds {len(markers)} packages: unpack it by hand"
            )
        root = markers[0].rpartition("/")[0]
        prefix = f"{root}/" if root else ""
        for name in names:
            parts = Path(name).parts
            if name.startswith("/") or ".." in parts or not name.startswith(prefix):
                raise PackageError(
                    f"{archive.name} names a file outside its package ({name}): "
                    "it is not opened"
                )
        base = root.rsplit("/", 1)[-1] if root else archive.stem
        listing = (
            opened.read(prefix + CHECKSUMS) if prefix + CHECKSUMS in names else b""
        )
        target = Path(into) / base
        number = 2
        while target.exists():
            same = (target / CHECKSUMS).is_file() and (
                (target / CHECKSUMS).read_bytes() == listing
            )
            if same:
                return target
            target = Path(into) / f"{base}_{number}"
            number += 1
        target.mkdir(parents=True)
        for name in names:
            destination = target / name[len(prefix) :]
            destination.parent.mkdir(parents=True, exist_ok=True)
            with opened.open(name) as source, destination.open("wb") as written:
                while block := source.read(1 << 20):
                    written.write(block)
    return target


def _entry(folder: Path, name: str | None) -> dict[str, Any]:
    entries = marker(folder).get("sessions", [])
    if name is None:
        if len(entries) != 1:
            raise PackageError(
                f"the package holds {len(entries)} sessions: say which one "
                f"({', '.join(str(e['name']) for e in entries)})"
            )
        return dict(entries[0])
    for entry in entries:
        if entry["name"] == name:
            return dict(entry)
    raise PackageError(f"the package has no session {name!r}")


def _table(folder: Path, name: str) -> pd.DataFrame:
    return pd.read_csv(folder / name, keep_default_na=False, dtype=str)


@dataclass(frozen=True)
class _Described:
    """What the package's tables say of one session."""

    recordings: pd.DataFrame
    segments: pd.DataFrame
    environment: pd.DataFrame
    format: str


def _described(folder: Path, session: str) -> _Described:
    recordings = _table(folder, "recordings.csv")
    recordings = recordings[recordings["session"] == session]
    if recordings.empty:
        raise PackageError(f"the package describes no recording of session {session!r}")
    segments = _table(folder, "segments.csv")
    environment = _table(folder, "environment.csv")
    sessions = _table(folder, "sessions.csv")
    row = sessions[sessions["session"] == session]
    words = str(row["read_by_mycelia_as"].iloc[0]) if len(row) else ""
    return _Described(
        recordings,
        segments[segments["recording"].isin(recordings["recording"])],
        environment[environment["session"] == session],
        words,
    )


def _signal_file(row: pd.Series) -> str:
    files = str(row["files"]).split()
    csv = [f for f in files if f.endswith(".csv")]
    return (csv or files)[0]


def _read_signal(path: Path) -> pd.DataFrame:
    if path.suffix == ".parquet":
        frame = pd.read_parquet(path)
        return frame.drop(columns=["time_utc"], errors="ignore")
    return pd.read_csv(path, usecols=lambda c: c != "time_utc")


def _samples(frame: pd.DataFrame, segments: pd.DataFrame) -> pd.DataFrame:
    """A sample table, as MYCELIA keeps one, from a signal file."""
    n = len(frame)
    boots = dict(
        zip(segments["segment"].astype(int), segments["boot"].astype(int), strict=True)
    )
    segment = frame["segment"].to_numpy(dtype=np.int64)
    boot = np.array([boots.get(int(s), 0) for s in segment], dtype=np.int64)
    t_unix = frame["t_unix"].to_numpy(dtype=np.float64)
    value = frame["value_uv"].to_numpy(dtype=np.float64)
    clock = (
        frame[CLOCK_COLUMN].to_numpy(dtype=np.float64)
        if CLOCK_COLUMN in frame.columns
        else None
    )
    relative = clock if clock is not None else t_unix - (t_unix[0] if n else 0.0)
    table = pd.DataFrame(
        {
            "boot": boot,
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


def _segments(samples: pd.DataFrame, rows: pd.DataFrame) -> tuple[Segment, ...]:
    """The segments a package lists, placed on the sample table read."""
    found = []
    position = 0
    for _, row in rows.sort_values("segment", key=lambda c: c.astype(int)).iterrows():
        count = int(row["rows"])
        after = str(row["after"])
        rate = float(row["rate_sps"]) if row["rate_sps"] else None
        found.append(
            Segment(
                boot=int(row["boot"]),
                first_sample=position,
                last_sample=position + count - 1,
                start_t=float(row["start_t_unix"]),
                end_t=float(row["end_t_unix"]),
                rows=count,
                after=Interruption(after)
                if after in Interruption._value2member_map_
                else Interruption.UNDECLARED_GAP,
                measured_rate_sps=rate,
            )
        )
        position += count
    if position != len(samples):
        raise PackageError(
            f"the segments list {position} samples, the signal holds {len(samples)}"
        )
    return tuple(found)


def roles(folder: Path, session: str) -> dict[int, str]:
    """The role each recording of a session had, by node, as the package says."""
    annotations = _table(folder, "annotations.csv")
    prefix = f"{session}/node_"
    found = {}
    for _, row in annotations[annotations["field"] == "role"].iterrows():
        recording = str(row["recording"])
        if recording.startswith(prefix):
            found[int(recording.removeprefix(prefix))] = str(row["value"])
    return found


def _environment_file(folder: Path, slug: str, node: int) -> Path:
    """An environmental node's file: CSV if the package has one, else Parquet."""
    base = Path(folder) / "environment" / slug / f"node_{node:02d}"
    csv = base.with_suffix(".csv")
    return csv if csv.is_file() else base.with_suffix(".parquet")


def _read_environment(path: Path) -> pd.DataFrame:
    if path.suffix == ".parquet":
        data = pd.read_parquet(path).drop(columns=["time_utc"], errors="ignore")
    else:
        data = pd.read_csv(path, usecols=lambda c: c != "time_utc")
    data.insert(1, "t_node_us", np.zeros(len(data), dtype=np.int64))
    return data.reindex(columns=list(ENVIRONMENT_COLUMNS))


def files_of(folder: Path, session: str) -> list[str]:
    """The files of the package that make one session, and the tables."""
    described = _described(Path(folder), session)
    names = [_signal_file(row) for _, row in described.recordings.iterrows()]
    slug = str(_entry(Path(folder), session).get("folder", session))
    names += [
        _environment_file(Path(folder), slug, int(node)).relative_to(folder).as_posix()
        for node in described.environment["node"]
    ]
    return sorted(
        {*names, "recordings.csv", "segments.csv", "annotations.csv", "organisms.csv"}
    )


def document(folder: Path, session: str, format_words: str = "") -> dict[str, Any]:
    """What a project keeps of how a package session was read."""
    written = marker(folder)
    return {
        "package_session": session,
        "written_by": written.get("written_by", ""),
        "written_at": written.get("written_at", ""),
        "format": format_words,
    }


def read_package_session(
    folder: str | Path,
    name: str | None = None,
    samples: dict[int, pd.DataFrame] | None = None,
    readings: dict[int, pd.DataFrame] | None = None,
) -> Session:
    """One session of a package, checked against its fingerprints.

    ``samples`` and ``readings``, from a project's cache, spare reading the
    signal files again (the package is still checked).

    Raises:
        PackageError: If the folder is not a package, it changed since it was
            written, or it does not hold the session.
    """
    path = Path(folder)
    entry = _entry(path, name)
    session = str(entry["name"])
    if samples is None:
        check(path)
    described = _described(path, session)
    given_roles = roles(path, session)
    recordings: dict[int, Recording] = {}
    for _, row in described.recordings.iterrows():
        node = int(row["node"])
        rows = described.segments[described.segments["recording"] == row["recording"]]
        file = _signal_file(row)
        table = (
            samples[node]
            if samples is not None and node in samples
            else _samples(_read_signal(path / file), rows)
        )
        try:
            instrument = json.loads(str(row["instrument"]) or "{}")
        except json.JSONDecodeError:
            instrument = {}
        recordings[node] = Recording(
            node=node,
            organism=str(row["organism"]) or None,
            organism_reference=None,
            mac=None,
            point=str(row["point"]),
            display_unit="uV",
            samples=table,
            segments=_segments(table, rows),
            gaps=(),
            files=(file,),
            instrument=instrument,
            declared_role=given_roles.get(node),
        )
    environment: dict[int, EnvironmentSeries] = {}
    slug = str(entry.get("folder", session))
    for _, row in described.environment.iterrows():
        node = int(row["node"])
        if readings is not None and node in readings:
            data = readings[node]
        else:
            data = _read_environment(_environment_file(path, slug, node))
        environment[node] = EnvironmentSeries(
            node=node, sensors=tuple(str(row["sensors"]).split()), data=data
        )
    times = [r.samples["t_unix"] for r in recordings.values() if len(r.samples)]
    start = float(min(t.iloc[0] for t in times)) if times else 0.0
    end = float(max(t.iloc[-1] for t in times)) if times else None
    return Session(
        path=path,
        manifest=None,
        revision=revisions.PACKAGE,
        recordings=recordings,
        environment=environment,
        diary=(),
        notices=Notices(),
        origin=Origin(
            importer=IMPORTER,
            structure=IMPORTER,
            title=TITLE,
            document=document(path, session, described.format),
            start_t=start,
            end_t=end,
        ),
        title=session,
    )


def judgements(folder: Path, session: str) -> dict[int, dict[str, Any]]:
    """The judgements of each recording's sheet, by node, as the package says.

    Each node maps ``role``, ``transient_s``, ``note`` (when given) and
    ``excluded`` (a list of ``[start, end, reason]``, wall-clock seconds) to
    the values, ``said`` to who decided them and when, in words, and
    ``by_person`` to the fields a person decided.
    """
    folder = Path(folder)
    rows = _table(folder, "annotations.csv")
    windows = _table(folder, "excluded_windows.csv")
    prefix = f"{session}/node_"
    found: dict[int, dict[str, Any]] = {}
    for _, row in rows.iterrows():
        recording = str(row["recording"])
        if not recording.startswith(prefix):
            continue
        node = int(recording.removeprefix(prefix))
        values = found.setdefault(node, {"said": {}})
        field = str(row["field"])
        value: Any = str(row["value"])
        if field == "transient_s":
            value = float(value or 0.0)
        values[field] = value
        if row["decided_by"] == "person":
            values.setdefault("by_person", set()).add(field)
        who = "the automatic checks" if row["decided_by"] == "checks" else "a person"
        when = str(row["decided_at"])[:10]
        values["said"][field] = f"decided by {who} on {when}" + (
            f": {row['reason']}" if row["reason"] else ""
        )
    for _, row in windows.iterrows():
        recording = str(row["recording"])
        if not recording.startswith(prefix):
            continue
        node = int(recording.removeprefix(prefix))
        values = found.setdefault(node, {"said": {}})
        values.setdefault("excluded", []).append(
            [float(row["start_t_unix"]), float(row["end_t_unix"]), str(row["reason"])]
        )
        if row["decided_by"] == "person":
            values.setdefault("by_person", set()).add("excluded")
            values["said"]["excluded"] = "decided by a person"
    return found


def organisms(folder: Path) -> list[dict[str, str]]:
    """The package's ``organisms.csv``, one mapping per organism."""
    return [dict(row) for _, row in _table(Path(folder), "organisms.csv").iterrows()]
