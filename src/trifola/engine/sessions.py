# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Sessions as node inputs: a session of the project, made ready for the kit.

A node that needs recordings declares a parameter of type ``session``; its
value is the name of a session linked to the project. Nodes run in the
Python environment the user chose, which has the kit but not TRIFOLA, so
they cannot read USNEA files themselves. The engine does it for them, once:
it turns the session, with the review sheet of every recording, into a
``RecordingSet`` stored in the kit's own format, under
``cache/sessions/<token>/``, and hands the node that folder.

The *token* is what the node's fingerprint sees: the fingerprints of the
session's files and the version and state of every review sheet. Correcting
or confirming a sheet changes it, so every result built on the recording
becomes stale; moving the project does not.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa

from trifola.core import fingerprint
from trifola.core.model import CLOCK_COLUMN, Session
from trifola.core.model import Recording as CoreRecording
from trifola.core.project import Project, ProjectError
from trifola_sdk.series import (
    ENVIRONMENT_COLUMNS,
    ENVIRONMENT_PREPARED,
    PREPARED,
    Recording,
    RecordingSet,
    Segment,
)
from trifola_sdk.values import Table, encode


class SessionInputError(ValueError):
    """A session parameter that cannot be resolved, with the reason."""


def session_token(project: Project, name: str) -> str:
    """What identifies a session's content and reviews, for fingerprints.

    Raises:
        SessionInputError: If the project has no such session.
    """
    try:
        entry = project.entry(name)
    except ProjectError as problem:
        raise SessionInputError(str(problem)) from None
    parts = [
        f"prepared {PREPARATION}",
        f"session {name}",
        f"revision {entry.get('revision')}",
    ]
    parts += [f"file {k}={v}" for k, v in sorted(entry.get("files", {}).items())]
    # what was read from the files: it changes with the input structure too,
    # when a session is read again with a corrected one
    parts.append(f"content {session_content(project, name)}")
    for node in sorted(int(n) for n in entry.get("recordings", {})):
        campaign, taxon = organism_of(project, name, node)
        parts.append(f"organism {node}={campaign}|{json.dumps(taxon, sort_keys=True)}")
        sheet = project.sheet(name, node)
        if sheet is None:
            parts.append(f"sheet {node} none")
        else:
            parts.append(f"sheet {node} v{sheet.version} reviewed={sheet.reviewed}")
    return fingerprint.combine(parts)


def session_content(project: Project, name: str) -> str | None:
    """What identifies a session's content as read, without its reviews.

    It changes when the session is imported again and reads differently (its
    files changed, or it was read with another structure); unlike
    :func:`session_token`, a review alone leaves it as it is. ``None`` if the
    project has no such session.
    """
    try:
        entry = project.entry(name)
    except ProjectError:
        return None
    parts = [f"session {name}", f"revision {entry.get('revision')}"]
    parts += [
        f"recording {k}={v}" for k, v in sorted(entry.get("recordings", {}).items())
    ]
    parts += [
        f"environment {k}={v}" for k, v in sorted(entry.get("environment", {}).items())
    ]
    return fingerprint.combine(parts)


PREPARATION = "3"
"""Version of how a session is made ready for the kit. It enters the token:
raise it whenever :func:`to_kit` can hand the nodes something different for
the same session (2: the instrument's configuration and its own clock; 3:
each recording's campaign and organism)."""


def organism_of(
    project: Project, session: str, node: int
) -> tuple[str, dict[str, Any]]:
    """The campaign a recording belongs to, and its organism as a taxon.

    The taxon (``kind``, ``genus``, ``species``, ``unidentified``,
    ``description``) comes from the campaign's description; it is empty while
    the campaign is not described (no kind given).
    """
    from trifola.core.catalogue import Taxon

    found = project.campaigns().containing(session, node)
    if found is None:
        return "", {}
    organism = project.organisms().get(found.name)
    if not organism.kind:
        return found.name, {}
    return found.name, asdict(Taxon.of(organism))


def instrument_of(session: Session, core: CoreRecording) -> dict[str, Any]:
    """What the instrument says about how a recording was made.

    For a USNEA session, from the manifest: the node's firmware and every
    configuration it recorded with (the first one's gain, rate, chopper,
    filter and noise test also at the top, for convenience). For a folder
    read with an input structure, what the structure declares.
    """
    if session.manifest is None:
        return dict(core.instrument)
    node = session.manifest.node(core.node)
    program = session.manifest.program
    found: dict[str, Any] = {
        "program": f"{program.name} {program.version}".strip()
        if program and program.name
        else None,
        "firmware": node.firmware if node else None,
    }
    configurations = [
        {
            "boot": c.boot,
            "sample": c.sample,
            "t_unix": c.t_unix,
            "word": c.word,
            "gain": c.gain,
            "rate_sps": c.rate_sps,
            "chopper": c.chopper,
            "filter": c.filter,
            "noise_test": c.noise_test,
        }
        for c in (node.configurations if node else ())
    ]
    if configurations:
        first = configurations[0]
        found.update(
            {
                k: first[k]
                for k in ("gain", "rate_sps", "chopper", "filter", "noise_test")
            }
        )
    found["configurations"] = configurations
    return {k: v for k, v in found.items() if v is not None}


def segment_index(recording: CoreRecording) -> np.ndarray:
    """The segment each sample belongs to, by its position in the table.

    Raises:
        SessionInputError: If a sample belongs to no segment.
    """
    samples = recording.samples
    boot = samples["boot"].to_numpy()
    number = samples["sample"].to_numpy()
    index = np.full(len(samples), -1, dtype=np.int32)
    for position, segment in enumerate(recording.segments):
        inside = (
            (boot == segment.boot)
            & (number >= segment.first_sample)
            & (number <= segment.last_sample)
        )
        index[inside] = position
    if (index < 0).any():
        lost = int((index < 0).sum())
        raise SessionInputError(
            f"node {recording.node}: {lost} samples belong to no segment"
        )
    return index


def to_kit(project: Project, session_name: str) -> RecordingSet:
    """A linked session, with its review sheets, as the kit's ``RecordingSet``."""
    session = project.open_session(session_name)
    recordings = []
    for node, core in sorted(session.recordings.items()):
        sheet = project.sheet(session_name, node)
        fields = sheet.current.fields if sheet is not None else {}

        def field(name: str, default: Any, fields: Any = fields) -> Any:
            return fields[name].value if name in fields else default

        index = segment_index(core)
        order = np.lexsort(
            (core.samples["sample"].to_numpy(), core.samples["boot"].to_numpy())
        )
        samples = core.samples.iloc[order]
        on_clock = CLOCK_COLUMN in samples.columns
        t = samples[CLOCK_COLUMN if on_clock else "t_unix"].to_numpy(dtype=np.float64)
        position = index[order]
        # Each segment's first and last time on the clock the nodes receive.
        numbers, first = np.unique(position, return_index=True)
        _, last_reversed = np.unique(position[::-1], return_index=True)
        last = len(position) - 1 - last_reversed
        bounds = {
            int(n): (float(t[a]), float(t[b]))
            for n, a, b in zip(numbers, first, last, strict=True)
        }
        segments = [
            Segment(*bounds.get(i, (s.start_t, s.end_t)), s.rows, s.after.value)
            for i, s in enumerate(core.segments)
        ]
        # Sheets keep windows on the wall clock, as drawn on the plot: the
        # nodes receive them on the recording's own clock.
        shift = (
            float(t[0]) - float(samples["t_unix"].iloc[0])
            if on_clock and len(t)
            else 0.0
        )
        excluded = [
            [float(w[0]) + shift, float(w[1]) + shift, *w[2:]]
            for w in field("excluded", [])
        ]
        instrument = instrument_of(session, core)
        rate = instrument.get("rate_sps")
        if rate is None and session.manifest is None and len(t) > 1:
            step = float(np.median(np.diff(t)))
            rate = 1.0 / step if step > 0 else None
        label = core.point or core.organism or f"node {node}"
        campaign, taxon = organism_of(project, session_name, node)
        meta = {
            "label": label,
            "role": field("role", "other"),
            "organism": core.organism,
            "campaign": campaign,
            "taxon": taxon,
            "node": node,
            "point": core.point,
            "mac": core.mac,
            "session": session_name,
            "unit": "uV",
            "clock": "node" if on_clock else "unix",
            "t0_unix": float(samples["t_unix"].iloc[0]) if len(samples) else None,
            "rate_sps": rate,
            "instrument": instrument,
            "segments": [s.to_json() for s in segments],
            "transient_s": float(field("transient_s", 0.0)),
            "excluded": excluded,
            "note": field("note", ""),
            "reviewed": bool(sheet is not None and sheet.reviewed),
            "review_version": sheet.version if sheet is not None else None,
            "source": f"USNEA session {session_name}, node {node}",
        }
        if session.origin is not None and session.importer in ("station", "package"):
            meta["source"] = f"session {session_name} ({label}), {session.described}"
        elif session.origin is not None:
            meta["source"] = (
                f"session {session_name} ({label}), CSV files read with the input "
                f"structure '{session.origin.title}'"
            )
        data = pa.table(
            {
                "t": t,
                "value_uv": samples["value_uv"].to_numpy(dtype=np.float64),
                "segment": position,
                "quality": samples["quality"].to_numpy(dtype=np.int32),
            }
        )
        recordings.append(Recording(data, meta))
    return RecordingSet(tuple(recordings))


def environment_to_kit(session: Session, session_name: str) -> Table | None:
    """A session's environmental readings, as the kit's ``Table``; ``None`` if none.

    Every environmental node's readings, in time order, on the wall clock;
    a ``node`` column says which node when there are several.
    """
    frames = []
    for node, series in sorted(session.environment.items()):
        data = series.data
        if data is None or not len(data):
            continue
        frame = pd.DataFrame({"t": data["t_unix"].to_numpy(dtype=np.float64)})
        for column in ENVIRONMENT_COLUMNS[1:]:
            frame[column] = (
                pd.to_numeric(data[column], errors="coerce").to_numpy(dtype=np.float64)
                if column in data
                else np.full(len(data), np.nan)
            )
        frame["node"] = node
        frames.append(frame)
    if not frames:
        return None
    whole = pd.concat(frames, ignore_index=True).sort_values("t", kind="stable")
    if whole["node"].nunique() == 1:
        whole = whole.drop(columns="node")
    return Table.of(
        whole.reset_index(drop=True),
        {
            "t": "s",
            "temperature_c": "°C",
            "humidity_pct": "%",
            "pressure_hpa": "hPa",
            "light_lux": "lx",
        },
        label=f"environment of {session_name}",
        session=session_name,
        clock="unix",
    )


def _write_environment(project: Project, session_name: str, folder: Path) -> None:
    session = project.open_session(session_name)
    table = environment_to_kit(session, session_name)
    descriptor = (
        {"none": True}
        if table is None
        else encode("Table", table, folder, "environment")
    )
    target = folder / ENVIRONMENT_PREPARED
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(descriptor, indent=1), encoding="utf-8")
    temporary.replace(target)


def prepare(project: Project, session_name: str, folder: Path) -> Path:
    """Make a session ready in ``folder`` (once: an existing one is reused).

    A folder prepared before the environment was handed to nodes gets it
    added: it comes from the same files, so the token does not change.
    """
    if (folder / PREPARED).is_file():
        if not (folder / ENVIRONMENT_PREPARED).is_file():
            _write_environment(project, session_name, folder)
        return folder
    staging = folder.with_name(folder.name + ".staging")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    value = to_kit(project, session_name)
    descriptor = encode("RecordingSet", value, staging, "recordings")
    (staging / PREPARED).write_text(json.dumps(descriptor, indent=1), encoding="utf-8")
    _write_environment(project, session_name, staging)
    if folder.exists():
        shutil.rmtree(folder)
    staging.replace(folder)
    return folder
