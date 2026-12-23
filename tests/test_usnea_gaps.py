# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""buchi.csv against the sample numbers (format, section 7)."""

from __future__ import annotations

from pathlib import Path

import pytest

from support.usnea import START_T, SessionBuilder, covers
from trifola.core.model import Interruption
from trifola.core.notices import Severity
from trifola.core.usnea import read_session
from trifola.core.usnea.segments import covered
from trifola.core.usnea.words import Quality


def build_with_gap(
    tmp_path: Path,
    recovered: int,
    lost: int,
    outcome: str,
    kind: str = "perdita",
    reason: str = "",
) -> Path:
    """Samples 200-219 missing live; ``recovered`` of them came back later."""
    builder = SessionBuilder.simple(tmp_path)
    builder.gap(
        1,
        0,
        200,
        20,
        kind=kind,
        reason=reason,
        recovered=recovered,
        lost=lost,
        outcome=outcome,
    )
    builder.drop(1, 0, 200 + recovered, 219)
    builder.flag(1, 0, 200, 199 + recovered, Quality.RECOVERED)
    return builder.build()


@covers("7-outcomes")
@pytest.mark.parametrize(
    ("recovered", "lost", "outcome"),
    [
        (20, 0, "recuperato"),
        (12, 8, "parziale"),
        (0, 20, "irrecuperabile"),
        (5, 15, "interrotto"),
        (0, 20, "non_richiesto"),
    ],
)
def test_every_outcome_of_a_loss(
    tmp_path: Path, recovered: int, lost: int, outcome: str
) -> None:
    session = read_session(build_with_gap(tmp_path, recovered, lost, outcome))
    assert not session.notices.at_least(Severity.WARNING), session.notices.codes()
    recording = session.recordings[1]
    assert recording.gaps[0].outcome == outcome
    expected = [Interruption.START] + ([Interruption.GAP] if lost else [])
    assert [s.after for s in recording.segments] == expected


@covers("7-pause", "7-outcomes")
def test_a_declared_pause(tmp_path: Path) -> None:
    path = build_with_gap(tmp_path, 0, 0, "pausa", kind="pausa", reason="autotest")
    session = read_session(path)
    assert not session.notices.at_least(Severity.WARNING), session.notices.codes()
    gap = session.recordings[1].gaps[0]
    assert (gap.kind, gap.reason, gap.paused) == ("pausa", "autotest", 20)
    assert session.manifest is not None
    manifest = session.manifest.node(1)
    assert manifest is not None and manifest.samples is not None
    assert manifest.samples.paused == 20 and manifest.samples.lost == 0


@covers("7-mixed")
def test_a_gap_with_a_loss_and_a_pause(tmp_path: Path) -> None:
    # A packet lost right before a self-test: tipo perdita, motivo of the pause.
    path = build_with_gap(
        tmp_path, 0, 4, "irrecuperabile", kind="perdita", reason="autotest"
    )
    session = read_session(path)
    assert not session.notices.at_least(Severity.WARNING), session.notices.codes()
    gap = session.recordings[1].gaps[0]
    assert (gap.lost, gap.paused) == (4, 16)


@covers("7-undeclared")
def test_undeclared_missing_samples_are_reported(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.drop(1, 0, 300, 304)
    session = read_session(builder.build())
    notice = session.notices.with_code("gaps.undeclared")[0]
    assert notice.severity is Severity.WARNING and "5 samples" in notice.message
    assert session.recordings[1].segments[1].after is Interruption.UNDECLARED_GAP


@covers("7-overlap-live")
def test_a_gap_covering_live_samples_is_reported(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.gap(1, 0, 200, 5)  # but samples 200-204 are present, not recovered
    session = read_session(builder.build())
    assert session.notices.with_code("gaps.overlaps-live")
    assert session.notices.with_code("gaps.recovered-mismatch") == []


def test_recovered_samples_must_match_the_gap(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.gap(1, 0, 200, 10, recovered=10, lost=0, outcome="recuperato")
    builder.flag(1, 0, 200, 205, Quality.RECOVERED)  # only 6 flagged
    session = read_session(builder.build())
    assert session.notices.with_code("gaps.recovered-mismatch")


@covers("7-time")
def test_the_time_of_a_gap_is_the_sample_before_it(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.drop(1, 0, 200, 209)
    builder.gap(1, 0, 200, 10, t_unix=START_T + 100)
    session = read_session(builder.build())
    assert session.notices.with_code("gaps.time")[0].severity is Severity.WARNING


@covers("7-organisms-only", "2-1.2-strict")
@pytest.mark.parametrize(("revision", "reported"), [("1.0", False), ("1.2", True)])
def test_gap_rows_for_environmental_nodes(
    tmp_path: Path, revision: str, reported: bool
) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.revision = revision
    builder.gaps.append(
        {
            "nodo": 100,
            "avvio": 0,
            "primo": 3,
            "campioni": 1,
            "t_unix": START_T,
            "durata_s": 5,
            "tipo": "perdita",
            "motivo": "",
            "recuperati": 0,
            "persi": 1,
            "esito": "non_richiesto",
        }
    )
    session = read_session(builder.build())
    assert bool(session.notices.with_code("gaps.environment-node")) is reported
    assert session.recordings[1].gaps == ()


def test_gap_rows_for_unknown_nodes_and_bad_rows(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.gap(1, 0, 600, 3)  # fine by itself, after the end
    builder.gaps.append({**builder.gaps[0], "nodo": 7})
    builder.gaps.append(
        {
            **builder.gaps[0],
            "tipo": "sconosciuto",
            "esito": "boh",
            "motivo": "nuovo",
            "recuperati": 9,
        }
    )
    builder.patch_bytes(
        "buchi.csv", lambda b: b + b"1,0,x,3,,,perdita,,0,3,irrecuperabile\n"
    )
    session = read_session(builder.build())
    codes = session.notices.codes()
    for code in (
        "gaps.unknown-node",
        "gaps.unknown-kind",
        "gaps.unknown-outcome",
        "gaps.unknown-reason",
        "gaps.counts",
        "gaps.malformed-row",
    ):
        assert code in codes, code


def test_coverage_of_a_missing_run_by_several_gap_rows() -> None:
    from trifola.core.model import Gap

    def gap(first: int, count: int) -> Gap:
        return Gap(
            1, 0, first, count, None, None, "perdita", "", 0, count, "irrecuperabile"
        )

    assert covered(0, 10, 19, [gap(10, 5), gap(15, 5)])
    assert not covered(0, 10, 19, [gap(10, 5), gap(16, 4)])
    assert not covered(1, 10, 19, [gap(10, 10)])
