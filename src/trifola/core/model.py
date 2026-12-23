# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""What TRIFOLA knows about a recording, once it has been read.

These are the objects every later stage works on. They are immutable: a
correction never edits a recording in place, it produces a new review sheet
(see :mod:`trifola.core.review`) that says what to treat differently.

Sample tables use English column names. The reader maps the format's Italian
names onto them at the boundary, once.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pandas as pd

from trifola.core.notices import Notices
from trifola.core.revisions import Revision

if TYPE_CHECKING:
    # Only for annotations: importing the reader's package here would make
    # model and reader import each other.
    from trifola.core.usnea.manifest import Manifest

SAMPLE_COLUMNS: tuple[str, ...] = (
    "boot",
    "sample",
    "t_unix",
    "t_node_us",
    "value_uv",
    "value_uv_written",
    "code",
    "adc_status",
    "config_word",
    "quality",
)
"""Columns of a recording's sample table, in order.

``value_uv`` is the value TRIFOLA uses: recomputed from ``code`` when the raw
code is present (full precision), otherwise the value written in the file.
``value_uv_written`` keeps what the file said, for comparison.

A recording read with an input structure whose time is counted by the
instrument (not the wall clock) has one more column, :data:`CLOCK_COLUMN`.
"""

CLOCK_COLUMN = "t_clock"
"""Seconds on the instrument's own clock, when that is not the wall clock.

Analyses use differences of times. Moving an instrument's clock onto the wall
clock (adding some 1.8e9 s) would round every difference, so the instrument's
own seconds are kept beside ``t_unix`` and handed to the nodes as they are.
"""

ENVIRONMENT_COLUMNS: tuple[str, ...] = (
    "t_unix",
    "t_node_us",
    "temperature_c",
    "humidity_pct",
    "pressure_hpa",
    "light_lux",
)
"""Columns of an environmental series."""


class Interruption(StrEnum):
    """Why a segment begins where it does."""

    START = "start"
    """First segment of the recording or of a node that appeared later."""

    REBOOT = "reboot"
    """The node restarted: a new ``boot``."""

    GAP = "gap"
    """Samples are missing and ``buchi.csv`` declares them."""

    UNDECLARED_GAP = "undeclared gap"
    """Samples are missing and nothing declares them."""

    SESSION = "session"
    """A new session of a campaign: never treated as continuous."""


@dataclass(frozen=True, slots=True)
class Segment:
    """A continuous stretch of samples: no reboot, no missing sample inside.

    Attributes:
        boot: The node's boot this segment belongs to.
        first_sample: Number of the first sample.
        last_sample: Number of the last sample.
        start_t: ``t_unix`` of the first sample.
        end_t: ``t_unix`` of the last sample.
        rows: Number of samples.
        after: Why the segment begins here.
        measured_rate_sps: Rate measured from the node's own clock, or
            ``None`` when the segment is too short to measure.
    """

    boot: int
    first_sample: int
    last_sample: int
    start_t: float
    end_t: float
    rows: int
    after: Interruption
    measured_rate_sps: float | None

    @property
    def duration_s(self) -> float:
        """Time from the first to the last sample."""
        return self.end_t - self.start_t


@dataclass(frozen=True, slots=True)
class Gap:
    """A row of ``buchi.csv`` (format, section 7)."""

    node: int
    boot: int
    first: int
    count: int
    t_unix: float | None
    duration_s: float | None
    kind: str
    reason: str
    recovered: int
    lost: int
    outcome: str

    @property
    def paused(self) -> int:
        """Samples missing because of a declared pause."""
        return self.count - self.recovered - self.lost

    @property
    def last(self) -> int:
        """Number of the last sample the gap covers."""
        return self.first + self.count - 1


@dataclass(frozen=True, eq=False)
class Recording:
    """The samples of one organism node in one session.

    Attributes:
        node: Node number.
        organism: Name of the organism it belongs to, if known.
        organism_reference: Reference node of that organism.
        mac: Node address.
        point: Where the node sits on the organism (empty if it is the whole
            organism).
        display_unit: ``"uV"`` or ``"mV"``: display only, values are in µV.
        samples: The sample table, columns :data:`SAMPLE_COLUMNS`, sorted by
            ``boot`` then ``sample``.
        segments: The continuous stretches, in order.
        gaps: The node's rows of ``buchi.csv`` that belong to the recording.
        files: The node's sample files, relative to the session folder.
        instrument: What the instrument says about how it recorded: gain,
            rate, filter, its configurations (empty when nothing is known).
        declared_role: The role an input structure proposes for it, if any.
    """

    node: int
    organism: str | None
    organism_reference: int | None
    mac: str | None
    point: str
    display_unit: str | None
    samples: pd.DataFrame
    segments: tuple[Segment, ...]
    gaps: tuple[Gap, ...]
    files: tuple[str, ...]
    instrument: dict[str, Any] = field(default_factory=dict)
    declared_role: str | None = None

    @property
    def rows(self) -> int:
        """Number of samples."""
        return len(self.samples)


@dataclass(frozen=True, eq=False)
class EnvironmentSeries:
    """The readings of one environmental node."""

    node: int
    sensors: tuple[str, ...]
    data: pd.DataFrame


@dataclass(frozen=True, slots=True)
class DiaryEntry:
    """A line of ``diario.jsonl``. ``text`` is for people, never parsed."""

    t_unix: float
    time: str
    category: str
    level: int
    node: int | None
    text: str


@dataclass(frozen=True, slots=True)
class Origin:
    """How a session that is not a USNEA session was read.

    Attributes:
        importer: The importer that read it (``"csv"``).
        structure: The input structure's name.
        title: The input structure's title, for people.
        document: The whole input structure, as it was used.
        start_t: Wall-clock time of the first sample.
        end_t: Wall-clock time of the last sample.
    """

    importer: str
    structure: str
    title: str
    document: dict[str, Any]
    start_t: float
    end_t: float | None


@dataclass(frozen=True, eq=False)
class Session:
    """A session as TRIFOLA read it: from USNEA, or with an input structure.

    Attributes:
        path: The session folder.
        manifest: The parsed ``sessione.json`` of a USNEA session; ``None``
            for a session read with an input structure.
        revision: The revision of the format read: the USNEA session's, or
            the input structure's.
        recordings: Organism nodes, by node number.
        environment: Environmental nodes, by node number.
        diary: The diary, in order.
        notices: Everything reading found worth saying.
        origin: For a session read with an input structure, how.
        title: The session's name, when it is not the folder's name.
    """

    path: Path
    manifest: Manifest | None
    revision: Revision
    recordings: dict[int, Recording]
    environment: dict[int, EnvironmentSeries]
    diary: tuple[DiaryEntry, ...]
    notices: Notices = field(default_factory=Notices)
    origin: Origin | None = None
    title: str | None = None

    @property
    def name(self) -> str:
        """The session's name: given at import, or the folder's.

        For example ``sessione_2026-11-23_11-45-56``.
        """
        return self.title or self.path.name

    @property
    def importer(self) -> str:
        """``"usnea"``, or the importer named in :attr:`origin`."""
        return self.origin.importer if self.origin is not None else "usnea"

    @property
    def described(self) -> str:
        """The format, in words: what the session is and what wrote it."""
        if self.origin is not None and self.origin.importer == "station":
            return (
                f"{self.origin.title}: its day folders, read as the station wrote them"
            )
        if self.origin is not None and self.origin.importer == "package":
            written = self.origin.document.get("written_by", "")
            first = self.origin.document.get("format", "")
            return (
                "an open package"
                + (f" written by {written}" if written else "")
                + (f"; originally {first}" if first else "")
            )
        if self.origin is not None:
            return (
                f"CSV files read with the input structure '{self.origin.title}' "
                f"(revision {self.revision})"
            )
        program = self.manifest.program if self.manifest else None
        made_by = (
            f", {program.name} {program.version}" if program and program.name else ""
        )
        return f"USNEA session, revision {self.revision}{made_by}"

    @property
    def start_t(self) -> float:
        """``inizio.t_unix`` from the manifest, or the first sample's time."""
        if self.manifest is not None:
            return self.manifest.start.t_unix
        assert self.origin is not None
        return self.origin.start_t

    @property
    def end_t(self) -> float | None:
        """``fine.t_unix``, or ``None`` if the session is open or interrupted."""
        if self.manifest is not None:
            return self.manifest.end.t_unix if self.manifest.end else None
        assert self.origin is not None
        return self.origin.end_t
