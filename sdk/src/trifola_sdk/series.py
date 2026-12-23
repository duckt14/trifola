# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The data types of the analysis: recordings and what is computed from them.

Every type here is a table with a small JSON *meta* beside it. The table holds
the numbers, column by column; the meta holds what a number alone cannot say:
the unit, the band a filter kept, the threshold events were found at, the role
of the recording, the hours the review sheet discards. Guardrails read the
meta (design, section 5): two event tables found at different thresholds, or
two series filtered to different bands, are recognised as such.

Inside TRIFOLA every voltage is in microvolts; ``unit`` says so explicitly so
that a node never has to guess.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, ClassVar, Self

import numpy as np
import pyarrow as pa

RECORDING_COLUMNS: tuple[str, ...] = ("t", "value_uv", "segment", "quality")
"""Columns of a recording's sample table: time in seconds on the recording's
clock, value (µV), the index of its continuous segment, and the quality flags
of the source (0 if none).

The clock is named in the meta: ``clock`` is ``"unix"`` (seconds since 1970,
as USNEA writes ``t_unix``) or ``"node"`` (the electrode's own counter, as the
October recorder wrote it); ``t0_unix`` anchors the first sample to the wall
clock when it is known. Differences of times are what analyses use, and they
are exact on either clock."""

ROLES: tuple[str, ...] = (
    "living specimen",
    "shorted input",
    "inert substrate",
    "killed specimen",
    "environment",
    "other",
)
"""The roles of the review sheet (design, section 3)."""


def _table(frame: Any) -> pa.Table:
    if isinstance(frame, pa.Table):
        return frame
    if isinstance(frame, dict):
        return pa.table(frame)
    return pa.Table.from_pandas(frame, preserve_index=False)


@dataclass(frozen=True)
class Tabular:
    """A table of numbers and what they mean."""

    TYPE: ClassVar[str] = ""
    data: pa.Table
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def of(cls, frame: Any, **meta: Any) -> Self:
        """A value from a pandas data frame, a pyarrow table or a dict of columns."""
        return cls(_table(frame), dict(meta))

    def column(self, name: str) -> np.ndarray:
        """One column as a NumPy array (no copy when possible)."""
        return np.asarray(self.data.column(name).to_numpy(zero_copy_only=False))

    @property
    def label(self) -> str:
        """The name people use for it (usually the recording's)."""
        return str(self.meta.get("label", ""))

    def with_meta(self, **changes: Any) -> Self:
        """A copy with some meta changed."""
        return type(self)(self.data, {**self.meta, **changes})


@dataclass(frozen=True)
class Segment:
    """A continuous stretch of a recording: no reboot, no missing sample."""

    start_t: float
    end_t: float
    rows: int
    after: str = "start"

    def to_json(self) -> dict[str, Any]:
        """As plain JSON."""
        return {
            "start_t": self.start_t,
            "end_t": self.end_t,
            "rows": self.rows,
            "after": self.after,
        }

    @classmethod
    def from_json(cls, raw: dict[str, Any]) -> Segment:
        """Back from :meth:`to_json`."""
        return cls(
            float(raw["start_t"]),
            float(raw["end_t"]),
            int(raw["rows"]),
            str(raw.get("after", "start")),
        )


@dataclass(frozen=True)
class Recording(Tabular):
    """The samples of one electrode, with its review sheet.

    Meta keys: ``label``, ``role`` (one of :data:`ROLES`), ``organism``,
    ``campaign`` and ``taxon`` (the organism as described: ``kind``,
    ``genus``, ``species``, ``unidentified``, ``description``; empty if not),
    ``node``, ``point``, ``session``, ``unit`` (always ``"uV"``), ``clock``
    and ``t0_unix`` (see :data:`RECORDING_COLUMNS`),
    ``rate_sps`` (nominal), ``segments`` (list of :class:`Segment` as JSON),
    ``transient_s`` (seconds discarded at the start), ``excluded`` (list of
    ``[start_t, end_t, reason]``), ``reviewed`` and ``review_version``,
    ``source`` (where the samples came from).
    """

    TYPE: ClassVar[str] = "Recording"

    @property
    def role(self) -> str:
        """What the recording measures."""
        return str(self.meta.get("role", "other"))

    @property
    def segments(self) -> tuple[Segment, ...]:
        """Its continuous stretches, in order."""
        return tuple(Segment.from_json(s) for s in self.meta.get("segments", []))

    @property
    def transient_s(self) -> float:
        """Seconds the review sheet discards at the start."""
        return float(self.meta.get("transient_s", 0.0))

    @property
    def excluded(self) -> list[tuple[float, float, str]]:
        """Windows the review sheet excludes."""
        return [
            (float(a), float(b), str(r)) for a, b, r in self.meta.get("excluded", [])
        ]

    @property
    def reviewed(self) -> bool:
        """Whether its review sheet is confirmed."""
        return bool(self.meta.get("reviewed", False))

    def arrays(self) -> tuple[np.ndarray, np.ndarray]:
        """Times (s, on the recording's clock) and values (µV)."""
        return self.column("t"), self.column("value_uv")

    def subset(self, keep: np.ndarray, why: str = "excluded", **meta: Any) -> Recording:
        """The recording with only the samples where ``keep`` is true.

        Segments follow: a removed stretch inside a segment splits it, and
        the piece after the cut says ``why`` it begins there.
        """
        keep = np.asarray(keep, dtype=bool)
        old = self.column("segment")
        rows = np.flatnonzero(keep)
        segments: list[Segment] = []
        index = np.zeros(len(rows), dtype=np.int32)
        t = self.column("t")
        originals = self.segments
        start = 0
        for k in range(1, len(rows) + 1):
            boundary = k == len(rows) or (
                old[rows[k]] != old[rows[k - 1]] or rows[k] != rows[k - 1] + 1
            )
            if not boundary:
                continue
            first, last = rows[start], rows[k - 1]
            original = originals[int(old[first])] if originals else None
            begins_segment = first == 0 or old[first - 1] != old[first]
            after = original.after if (original is not None and begins_segment) else why
            segments.append(
                Segment(float(t[first]), float(t[last]), int(k - start), after)
            )
            index[start:k] = len(segments) - 1
            start = k
        data = self.data.take(pa.array(rows)).set_column(
            2, "segment", pa.array(index, type=pa.int32())
        )
        changed = {**self.meta, **meta, "segments": [g.to_json() for g in segments]}
        return Recording(data, changed)

    def usable_mask(self) -> np.ndarray:
        """Which samples the review sheet keeps (transient and windows out)."""
        t = self.column("t")
        if len(t) == 0:
            return np.zeros(0, dtype=bool)
        keep: np.ndarray = t >= t[0] + self.transient_s
        for start, end, _reason in self.excluded:
            keep &= ~((t >= start) & (t <= end))
        return keep


@dataclass(frozen=True)
class RecordingSet:
    """Several recordings, in order (a session, or a selection of it)."""

    TYPE: ClassVar[str] = "RecordingSet"
    recordings: tuple[Recording, ...]

    def by_role(self, role: str) -> list[Recording]:
        """The recordings with a role."""
        return [r for r in self.recordings if r.role == role]

    def __len__(self) -> int:
        return len(self.recordings)


@dataclass(frozen=True)
class TimeSeries(Tabular):
    """A series computed from a recording: columns ``t``, ``value``.

    Meta keys: ``label``, ``unit``, ``band`` (``[low_hz, high_hz]``, a filter's
    pass band; ``null`` ends mean open), ``source``.
    """

    TYPE: ClassVar[str] = "TimeSeries"


@dataclass(frozen=True)
class Events(Tabular):
    """Events found in a recording, one row each.

    Columns at least ``t_start``, ``t_end``, ``amplitude_uv``; often
    ``polarity`` (+1 or -1) and ``duration_s``. Meta keys: ``label``,
    ``threshold_uv`` (the amplitude they were found at), ``band``,
    ``method``, ``hours`` (the duration searched).
    """

    TYPE: ClassVar[str] = "Events"

    @property
    def threshold_uv(self) -> float | None:
        """The threshold the events were found at, if any."""
        value = self.meta.get("threshold_uv")
        return None if value is None else float(value)


@dataclass(frozen=True)
class AllanCurve(Tabular):
    """An Allan deviation curve: columns ``tau_s``, ``adev``, ``n``.

    Meta keys: ``label``, ``unit``, ``slope`` (log-log slope), ``source``.
    """

    TYPE: ClassVar[str] = "AllanCurve"


@dataclass(frozen=True)
class Spectrum(Tabular):
    """A spectrum: ``frequency_hz`` and one of ``asd`` or ``psd``.

    ``asd`` is the amplitude spectral density (µV/√Hz), ``psd`` the power
    spectral density (µV²/Hz). Meta keys: ``label``, ``unit``, ``method``,
    ``slope`` (log-log, over ``slope_band_hz``).
    """

    TYPE: ClassVar[str] = "Spectrum"


TABULAR_TYPES: dict[str, type[Tabular]] = {
    cls.TYPE: cls for cls in (Recording, TimeSeries, Events, AllanCurve, Spectrum)
}
"""The tabular types, by pin type."""


def recording_from_arrays(
    t: Any,
    value_uv: Any,
    segments: list[Segment] | None = None,
    quality: Any = None,
    **meta: Any,
) -> Recording:
    """A recording from arrays; one segment covering everything if none given."""
    t = np.asarray(t, dtype=np.float64)
    v = np.asarray(value_uv, dtype=np.float64)
    if len(t) != len(v):
        raise ValueError("t and value_uv differ in length")
    if segments is None:
        segments = [Segment(float(t[0]), float(t[-1]), len(t))] if len(t) else []
    index = np.zeros(len(t), dtype=np.int32)
    position = 0
    for number, segment in enumerate(segments):
        index[position : position + segment.rows] = number
        position += segment.rows
    if position != len(t):
        raise ValueError("the segments do not cover the samples exactly")
    flags = (
        np.zeros(len(t), dtype=np.int32)
        if quality is None
        else np.asarray(quality, np.int32)
    )
    data = pa.table({"t": t, "value_uv": v, "segment": index, "quality": flags})
    meta.setdefault("unit", "uV")
    meta.setdefault("clock", "unix")
    meta["segments"] = [s.to_json() for s in segments]
    return Recording(data, meta)


PREPARED = "session.json"
"""The file that describes a session made ready by the engine."""

ENVIRONMENT_PREPARED = "environment.json"
"""The file that describes a prepared session's environmental readings."""

ENVIRONMENT_COLUMNS: tuple[str, ...] = (
    "t",
    "temperature_c",
    "humidity_pct",
    "pressure_hpa",
    "light_lux",
)
"""Columns of a session's environment as the nodes receive it: wall-clock
seconds since 1970, then the readings (empty where a sensor is missing)."""


def load_session(value: Any) -> RecordingSet:
    """The recordings a ``session`` parameter stands for.

    The engine reads the session and its review sheets once, stores them in
    the kit's format, and hands the node ``{"name": ..., "folder": ...}``.
    """
    import json
    from pathlib import Path

    from trifola_sdk.problems import Problem
    from trifola_sdk.values import decode

    if not isinstance(value, dict) or "folder" not in value:
        raise Problem(
            "This node did not receive the session it should read.",
            why="The program prepares the session before the node runs; here it "
            "was run without it (outside the program, or from an old patch).",
            fix="Run the patch from TRIFOLA, with a session chosen in the node.",
        )
    folder = Path(value["folder"])
    descriptor = json.loads((folder / PREPARED).read_text(encoding="utf-8"))
    found = decode(descriptor, folder)
    if not isinstance(found, RecordingSet):
        raise Problem(
            f"The folder prepared for the session does not hold a session ({folder}).",
            why="The copy the program made of it is damaged or incomplete.",
            fix="Run the patch again: the program prepares the session afresh.",
        )
    return found


def load_environment(value: Any) -> Any:
    """The environmental readings of the session a ``session`` parameter names.

    Returns a :class:`~trifola_sdk.values.Table` with
    :data:`ENVIRONMENT_COLUMNS` (and ``node`` when the session has several
    environmental nodes), or ``None`` when the session has none.
    """
    import json
    from pathlib import Path

    from trifola_sdk.problems import Problem
    from trifola_sdk.values import Table, decode

    if not isinstance(value, dict) or "folder" not in value:
        raise Problem(
            "This node did not receive the session it should read.",
            why="The program prepares the session before the node runs; here it "
            "was run without it (outside the program, or from an old patch).",
            fix="Run the patch from TRIFOLA, with a session chosen in the node.",
        )
    path = Path(value["folder"]) / ENVIRONMENT_PREPARED
    if not path.is_file():
        raise Problem(
            "The session was prepared without its environmental readings.",
            why="It was prepared by an older version of the program.",
            fix="Run the patch again: the program prepares the session afresh.",
        )
    descriptor = json.loads(path.read_text(encoding="utf-8"))
    if descriptor.get("none"):
        return None
    found = decode(descriptor, path.parent)
    if not isinstance(found, Table):
        raise Problem(
            "The environmental readings prepared for the session are damaged.",
            why=f"{path} does not hold a table.",
            fix="Run the patch again: the program prepares the session afresh.",
        )
    return found
