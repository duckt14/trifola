# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Load a session of the project, with the review sheet of every recording.

The session is read by TRIFOLA once, as imported and reviewed in the Data
section, and handed on as a set of recordings: samples in microvolts, their
continuous segments, and what each review sheet says (role, hours discarded
at the start, excluded windows, whether the sheet is confirmed).

Recordings whose sheet is not confirmed are loaded too, as the design
allows, but the node says so: every result built on them is marked
*unreviewed* until the sheets are confirmed.
"""

from collections.abc import Sequence
from typing import Any

from trifola_sdk import Context, Recording
from trifola_sdk import wording as plain
from trifola_sdk.series import load_session

NODE = {
    "id": "trifola.input.load_session",
    "name": "Load session",
    "category": "Input",
    "summary": {
        "does": (
            "Loads a session of the project, every channel with its review sheet."
        ),
        "when": "At the start of nearly every patch.",
        "gives": "A set of recordings, ready for the nodes that follow.",
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {},
    "outputs": {
        "recordings": {
            "type": "RecordingSet",
            "label": "Recordings",
            "description": (
                "Every channel of the session, each with its role, gaps "
                "and review sheet, ready for the nodes that follow."
            ),
        }
    },
    "params": {
        "session": {
            "type": "session",
            "required": True,
            "label": "Session",
            "description": "The session of the project to read.",
        },
    },
    "guardrails": ["units.microvolts"],
}


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Hand on the session's recordings."""
    recordings = load_session(params["session"])
    for recording in recordings.recordings:
        ctx.guard(
            "units.microvolts",
            recording.meta.get("unit") == "uV",
            f"{recording.label} is in {recording.meta.get('unit')!r}",
        )
        ctx.log(
            f"{recording.label}: {recording.data.num_rows} samples, "
            f"{len(recording.segments)} segment(s), role {recording.role}"
        )
    unreviewed = [r.label for r in recordings.recordings if not r.reviewed]
    if unreviewed:
        ctx.warn(
            "review.unreviewed",
            "results built on these recordings are unreviewed until their sheets "
            "are confirmed: " + ", ".join(unreviewed),
        )
    ctx.headline(headline(recordings.recordings, unreviewed))
    return {"recordings": recordings}


def headline(recordings: Sequence[Recording], unreviewed: list[str]) -> str:
    """The result in a sentence: "4 recordings (living specimen), 5 days, no gaps"."""
    roles = plain.by_role(r.role for r in recordings)
    text = f"{plain.counted(len(recordings), 'recording')} ({roles})"
    segments = [s for r in recordings for s in r.segments]
    if segments:
        span = max(s.end_t for s in segments) - min(s.start_t for s in segments)
        gaps = sum(max(len(r.segments) - 1, 0) for r in recordings)
        text += f", {plain.duration(span)}"
        text += f", {plain.counted(gaps, 'gap')}" if gaps else ", no gaps"
    if unreviewed:
        text += f"; {plain.counted(len(unreviewed), 'sheet')} not yet confirmed"
    return text
