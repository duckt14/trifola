"""The October 2026 recordings, read for the tests only (design, decision 5).

Before USNEA, the recorder wrote folders of ``data_*.csv`` files with a time
in nanoseconds and the channels in volts. MYCELIA itself never reads that
format: the program reads USNEA sessions, and other formats will come
through importers. The regression tests need the October recordings as the
kit's ``Recording`` values, read exactly as the October scripts read them:
files in name order, rows sorted by ``timestamp_ns``, the channels averaged
and multiplied by a million (volts to microvolts).

Times are the recorder's own clock, ``timestamp_ns / 1e9``, as the scripts
used them (``clock`` is ``"node"``; ``t0_unix`` keeps the wall-clock time of
the first sample from the ``t`` column). Shifting them onto the wall clock
would round every difference and change the last digits of the results.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from mycelia_sdk import Recording, RecordingSet
from mycelia_sdk.series import Segment, recording_from_arrays

FOLDERS = {
    "carpoforo": ("raw_data", "living specimen", "Fruiting body"),
    "cortocircuito": ("raw_data_corto", "shorted input", "Shorted input"),
    "elettrodi": ("raw_data_elettrodi", "inert substrate", "Electrodes in water"),
}
"""October name -> (folder, role, label)."""

GAP_FACTOR = 5.0
"""A pause longer than this many median steps starts a new segment."""


def read_folder(folder: Path, **meta: object) -> Recording:
    """One October recording folder as a ``Recording``."""
    pieces = []
    for path in sorted(folder.rglob("data_*.csv")):
        frame = pd.read_csv(path)
        channels = [c for c in frame.columns if c.lower().startswith("channel")]
        if not channels or "timestamp_ns" not in frame.columns:
            continue
        pieces.append(frame[["timestamp_ns", *channels]])
    if not pieces:
        raise FileNotFoundError(f"no readable data_*.csv under {folder}")
    everything = pd.concat(pieces, ignore_index=True).sort_values("timestamp_ns")
    t0_unix = float(
        pd.read_csv(sorted(folder.rglob("data_*.csv"))[0], nrows=1)["t"].iloc[0]
    )
    channels = [c for c in everything.columns if c.lower().startswith("channel")]
    t = everything["timestamp_ns"].to_numpy(dtype=np.float64) / 1e9
    value = everything[channels].to_numpy(dtype=np.float64).mean(axis=1) * 1e6
    step = float(np.median(np.diff(t))) if len(t) > 1 else 0.0
    breaks: list[int] = (
        [int(b) for b in np.flatnonzero(np.diff(t) > GAP_FACTOR * step) + 1]
        if step > 0
        else []
    )
    starts = [0, *breaks]
    ends = [*breaks, len(t)]
    segments = [
        Segment(float(t[a]), float(t[b - 1]), b - a, "start" if i == 0 else "gap")
        for i, (a, b) in enumerate(zip(starts, ends, strict=True))
    ]
    rate = 1.0 / step if step > 0 else None
    return recording_from_arrays(
        t,
        value,
        segments,
        rate_sps=rate,
        clock="node",
        t0_unix=t0_unix,
        reviewed=True,
        source=f"October 2026 folder {folder.name}",
        **meta,
    )


def read_october(root: Path) -> RecordingSet:
    """The three October recordings under ``root``, in a fixed order."""
    found = []
    for name, (folder, role, label) in FOLDERS.items():
        found.append(read_folder(root / folder, label=label, role=role, october=name))
    return RecordingSet(tuple(found))
