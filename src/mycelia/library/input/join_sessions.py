# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Join several sessions of one campaign into one, recording by recording.

Long campaigns come in several sessions (a session a day, a week, a
restart of the recorder), and a question about the whole campaign (a
rhythm, a drift of phase, the environment over months) needs them as one
recording per electrode. Link here the recordings of every session (one
*Load session* each), and their environments if wanted.

Recordings are matched by their name (the point on the organism, or a
channel's name such as ``channel_0``): each
name becomes one recording, its sessions in time order. Between sessions
nothing is ever treated as continuous: every session begins a new segment
that says so (``session``). What each review sheet says is kept: the hours
it discards at the start of its session become an excluded window of the
joined recording, its excluded windows stay, and the result counts as
reviewed only if every sheet is confirmed.

Sessions must be on the wall clock (USNEA, the station, structures with a
wall-clock time): recordings on an instrument's own clock cannot be placed
one after the other, and stop the node. Two sessions that overlap in time
stop it too: they are not one campaign.
"""

from typing import Any

import numpy as np
import pandas as pd

from mycelia_sdk import Context, Problem, Recording, RecordingSet, Table
from mycelia_sdk import wording as plain
from mycelia_sdk.report import number, say
from mycelia_sdk.report import section as report_section
from mycelia_sdk.series import Segment, recording_from_arrays

NODE = {
    "id": "mycelia.input.join_sessions",
    "name": "Join sessions",
    "category": "Input",
    "summary": {
        "does": "Joins several sessions of one campaign, recording by recording.",
        "when": "When a long experiment was saved as several sessions.",
        "gives": (
            "One recording per channel over the whole campaign, and its environment."
        ),
    },
    "version": "1.0.0",
    "sdk": ">=0.1.dev0,<1",
    "inputs": {
        "recordings": {
            "type": "RecordingSet",
            "label": "Recordings of each session",
            "multiple": True,
            "description": (
                "The recordings of each session of the campaign, one link per session."
            ),
        },
        "environments": {
            "type": "Table",
            "label": "Environment of each session",
            "multiple": True,
            "optional": True,
            "description": "The environment of each session, one link per session.",
        },
    },
    "outputs": {
        "recordings": {
            "type": "RecordingSet",
            "label": "The campaign",
            "description": "One recording per channel, spanning the whole campaign.",
        },
        "environment": {
            "type": "Table",
            "label": "Its environment",
            "optional": True,
            "description": "The environment of the whole campaign, in one table.",
        },
        "section": {
            "type": "ReportSection",
            "optional": True,
            "label": "Report section",
        },
    },
    "params": {},
    "guardrails": ["segments.declared"],
    "example": "example",
}


def join(pieces: list[Recording]) -> Recording:
    """One recording from the same electrode's sessions, in time order."""
    pieces = sorted(pieces, key=lambda r: float(r.column("t")[0]))
    times: list[np.ndarray] = []
    values: list[np.ndarray] = []
    flags: list[np.ndarray] = []
    segments: list[Segment] = []
    excluded: list[list[Any]] = []
    for number_, piece in enumerate(pieces):
        t, v = piece.arrays()
        if number_ and t[0] <= times[-1][-1]:
            raise Problem(
                f"Session {piece.meta.get('session')} of {piece.label} begins "
                "before the one before it ends.",
                why="Sessions that overlap in time are not one campaign: one time "
                "would have two values.",
                fix="Join only sessions that follow one another; check their dates "
                "on the Sessions page.",
            )
        for k, segment in enumerate(piece.segments):
            after = "session" if number_ and k == 0 else segment.after
            segments.append(
                Segment(segment.start_t, segment.end_t, segment.rows, after)
            )
        if number_ and piece.transient_s > 0:
            excluded.append(
                [
                    float(t[0]),
                    float(t[0] + piece.transient_s),
                    f"settling at the start of {piece.meta.get('session')}",
                ]
            )
        excluded.extend([list(w) for w in piece.meta.get("excluded", [])])
        times.append(t)
        values.append(v)
        flags.append(piece.column("quality"))
    first = pieces[0]
    sessions = [str(p.meta.get("session", "")) for p in pieces]
    meta = {
        **{k: v for k, v in first.meta.items() if k != "segments"},
        "session": " + ".join(sessions),
        "sessions": sessions,
        "excluded": excluded,
        "reviewed": all(p.reviewed for p in pieces),
        "source": f"{first.label} over {len(pieces)} sessions",
    }
    return recording_from_arrays(
        np.concatenate(times),
        np.concatenate(values),
        segments,
        np.concatenate(flags),
        **meta,
    )


def run(inputs: dict[str, Any], params: dict[str, Any], ctx: Context) -> dict[str, Any]:
    """Join the sessions recording by recording, and their environments."""
    sets: list[RecordingSet] = list(inputs["recordings"] or [])
    if not sets:
        raise Problem(
            "No session is linked.",
            why="This node joins sessions into one campaign.",
            fix="Link the sessions to join (one Load session for each).",
        )
    by_name: dict[str, list[Recording]] = {}
    for found in sets:
        for recording in found.recordings:
            if recording.meta.get("clock", "unix") != "unix":
                raise Problem(
                    f"{recording.label} ({recording.meta.get('session')}) is on its "
                    "instrument's own clock.",
                    why="Sessions are joined on the wall clock: an instrument's own "
                    "count of seconds does not say when it started.",
                    fix="Import the session with its wall-clock time (Sessions page).",
                )
            by_name.setdefault(recording.label, []).append(recording)
    joined = []
    for name, pieces in by_name.items():
        roles = {p.role for p in pieces}
        if len(roles) > 1:
            ctx.warn(
                "join.roles",
                f"{name} has different roles in different sessions "
                f"({', '.join(sorted(roles))}); the first session's is kept",
            )
        if len(pieces) < len(sets):
            ctx.warn(
                "join.missing",
                f"{name} is in {len(pieces)} of the {len(sets)} sessions",
            )
        joined.append(join(pieces))
    out: dict[str, Any] = {"recordings": RecordingSet(tuple(joined))}
    environments: list[Table] = [
        e for e in (inputs.get("environments") or []) if e is not None
    ]
    if environments:
        frames = [e.data.to_pandas() for e in environments]
        whole = pd.concat(frames, ignore_index=True).sort_values("t", kind="stable")
        out["environment"] = Table.of(
            whole.reset_index(drop=True),
            environments[0].units,
            **{**environments[0].meta, "label": "environment of the campaign"},
        )
    unreviewed = [r.label for r in joined if not r.reviewed]
    if unreviewed:
        ctx.warn(
            "review.unreviewed",
            "some sessions' sheets are not confirmed: " + ", ".join(unreviewed),
        )
    t_all = [r.column("t") for r in joined]
    span_days = (max(t[-1] for t in t_all) - min(t[0] for t in t_all)) / 86400
    ctx.log(
        f"{len(sets)} sessions joined into {len(joined)} recording(s) over "
        f"{span_days:.1f} days"
    )
    ctx.headline(
        f"{plain.counted(len(sets), 'session')} joined into one campaign of "
        f"{plain.duration(span_days * 86400)}, "
        f"{plain.counted(len(joined), 'recording')}"
        + (" with the environment" if environments else "")
    )
    out["section"] = report_section(
        ctx,
        NODE,
        params,
        say("Campaign: {count} sessions", count=len(sets)),
        paragraphs=[
            say(
                "{count} sessions joined into {recordings} recording(s), over "
                "{days:.1f} days; between sessions nothing is treated as continuous.",
                count=len(sets),
                recordings=len(joined),
                days=span_days,
            )
        ],
        numbers=[
            number(
                say("Campaign: days from first to last sample"),
                say("{days:.1f}", days=span_days),
            )
        ],
        data={"sessions": len(sets), "days": span_days},
    )
    return out


def example(ctx: Context) -> tuple[dict[str, Any], dict[str, Any]]:
    """Two sessions of two channels each, a day apart."""
    sets = []
    for week, start in enumerate((1_764_543_600.0, 1_764_543_600.0 + 2 * 86400)):
        t = start + np.arange(0, 86400, 1.0)
        sets.append(
            RecordingSet(
                tuple(
                    recording_from_arrays(
                        t,
                        np.zeros(len(t)),
                        label=f"channel_{k}",
                        session=f"week {week + 1}",
                        transient_s=3600.0,
                        reviewed=True,
                    )
                    for k in range(2)
                )
            )
        )
    return {"recordings": sets}, {}
