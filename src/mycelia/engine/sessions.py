"""Sessions as node inputs: a session of the project, made ready for the kit.

A node that needs recordings declares a parameter of type ``session``; its
value is the name of a session linked to the project. Nodes run in the
Python environment the user chose, which has the kit but not MYCELIA, so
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
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa

from mycelia.core import fingerprint
from mycelia.core.model import Recording as CoreRecording
from mycelia.core.project import Project, ProjectError
from mycelia_sdk.series import PREPARED, Recording, RecordingSet, Segment
from mycelia_sdk.values import encode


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
    parts = [f"session {name}", f"revision {entry.get('revision')}"]
    parts += [f"file {k}={v}" for k, v in sorted(entry.get("files", {}).items())]
    for node in sorted(int(n) for n in entry.get("recordings", {})):
        sheet = project.sheet(name, node)
        if sheet is None:
            parts.append(f"sheet {node} none")
        else:
            parts.append(f"sheet {node} v{sheet.version} reviewed={sheet.reviewed}")
    return fingerprint.combine(parts)


def _segment_index(recording: CoreRecording) -> np.ndarray:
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
    rate = getattr(session.manifest, "rate_sps", None)
    recordings = []
    for node, core in sorted(session.recordings.items()):
        sheet = project.sheet(session_name, node)
        fields = sheet.current.fields if sheet is not None else {}

        def field(name: str, default: Any, fields: Any = fields) -> Any:
            return fields[name].value if name in fields else default

        index = _segment_index(core)
        order = np.lexsort(
            (core.samples["sample"].to_numpy(), core.samples["boot"].to_numpy())
        )
        samples = core.samples.iloc[order]
        segments = [
            Segment(s.start_t, s.end_t, s.rows, s.after.value) for s in core.segments
        ]
        label = core.point or core.organism or f"node {node}"
        meta = {
            "label": label,
            "role": field("role", "other"),
            "organism": core.organism,
            "node": node,
            "point": core.point,
            "mac": core.mac,
            "session": session_name,
            "unit": "uV",
            "clock": "unix",
            "t0_unix": float(samples["t_unix"].iloc[0]) if len(samples) else None,
            "rate_sps": rate,
            "segments": [s.to_json() for s in segments],
            "transient_s": float(field("transient_s", 0.0)),
            "excluded": [list(w) for w in field("excluded", [])],
            "note": field("note", ""),
            "reviewed": bool(sheet is not None and sheet.reviewed),
            "review_version": sheet.version if sheet is not None else None,
            "source": f"USNEA session {session_name}, node {node}",
        }
        data = pa.table(
            {
                "t": samples["t_unix"].to_numpy(dtype=np.float64),
                "value_uv": samples["value_uv"].to_numpy(dtype=np.float64),
                "segment": index[order],
                "quality": samples["quality"].to_numpy(dtype=np.int32),
            }
        )
        recordings.append(Recording(data, meta))
    return RecordingSet(tuple(recordings))


def prepare(project: Project, session_name: str, folder: Path) -> Path:
    """Make a session ready in ``folder`` (once: an existing one is reused)."""
    if (folder / PREPARED).is_file():
        return folder
    staging = folder.with_name(folder.name + ".staging")
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    value = to_kit(project, session_name)
    descriptor = encode("RecordingSet", value, staging, "recordings")
    (staging / PREPARED).write_text(json.dumps(descriptor, indent=1), encoding="utf-8")
    if folder.exists():
        shutil.rmtree(folder)
    staging.replace(folder)
    return folder
