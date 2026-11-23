"""What MYCELIA knows about a recording, once it has been read.

These are the objects every later stage works on. They are immutable: a
correction never edits a recording in place, it produces a new review sheet
(see :mod:`mycelia.core.review`) that says what to treat differently.

Sample tables use English column names. The reader maps the format's Italian
names onto them at the boundary, once.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

import pandas as pd

from mycelia.core.notices import Notices
from mycelia.core.revisions import Revision

if TYPE_CHECKING:
    # Only for annotations: importing the reader's package here would make
    # model and reader import each other.
    from mycelia.core.usnea.manifest import Manifest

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

``value_uv`` is the value MYCELIA uses: recomputed from ``code`` when the raw
code is present (full precision), otherwise the value written in the file.
``value_uv_written`` keeps what the file said, for comparison.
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


@dataclass(frozen=True, eq=False)
class Session:
    """A USNEA session as MYCELIA read it.

    Attributes:
        path: The session folder.
        manifest: The parsed ``sessione.json``.
        revision: The format revision the session declares.
        recordings: Organism nodes, by node number.
        environment: Environmental nodes, by node number.
        diary: The diary, in order.
        notices: Everything reading found worth saying.
    """

    path: Path
    manifest: Manifest
    revision: Revision
    recordings: dict[int, Recording]
    environment: dict[int, EnvironmentSeries]
    diary: tuple[DiaryEntry, ...]
    notices: Notices = field(default_factory=Notices)

    @property
    def name(self) -> str:
        """The session folder's name, for example ``sessione_2026-11-23_11-45-56``."""
        return self.path.name

    @property
    def start_t(self) -> float:
        """``inizio.t_unix`` from the manifest."""
        return self.manifest.start.t_unix

    @property
    def end_t(self) -> float | None:
        """``fine.t_unix``, or ``None`` if the session is open or interrupted."""
        return self.manifest.end.t_unix if self.manifest.end else None
