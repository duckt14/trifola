# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Shared by the event nodes: found events as the kit's ``Events`` table."""

from typing import Any

import numpy as np

from mycelia_sdk import Events, Recording


def to_events(recording: Recording, found: list[dict[str, Any]], **meta: Any) -> Events:
    """One row per event, times on the recording's clock.

    Columns: ``t_start`` and ``t_end`` (first and last sample of the event),
    ``t_peak``, ``amplitude_uv`` (signed), ``polarity`` (+1 or -1),
    ``duration_s`` and ``sigmas`` (the amplitude over the detector's scale).
    """
    t = recording.column("t")
    rows = {
        "t_start": np.array([t[e["first"]] for e in found], dtype=float),
        "t_end": np.array([t[e["last"]] for e in found], dtype=float),
        "t_peak": np.array([t[e["index"]] for e in found], dtype=float),
        "amplitude_uv": np.array([e["amplitude"] for e in found], dtype=float),
        "polarity": np.array(
            [1 if e["amplitude"] > 0 else -1 for e in found], dtype=np.int8
        ),
        "duration_s": np.array([e["duration_s"] for e in found], dtype=float),
        "sigmas": np.array([e["sigmas"] for e in found], dtype=float),
    }
    return Events.of(
        rows,
        label=recording.label,
        role=recording.role,
        organism=recording.meta.get("organism"),
        session=recording.meta.get("session"),
        discarded_s=recording.meta.get("discarded_s", 0.0),
        source=recording.meta.get("source", ""),
        **meta,
    )
