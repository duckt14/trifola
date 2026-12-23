# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The eleven automatic checks and the proposals they make (design, section 4)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from support.usnea import START_T, SessionBuilder
from trifola.core.checks import CHECKS, Confidence, Role, Status, run_checks
from trifola.core.usnea import read_session
from trifola.core.usnea.words import Quality

FIXTURE = (
    Path(__file__).parent / "fixtures" / "sessions" / "sessione_2026-11-23_11-45-56"
)
UV_PER_CODE_GAIN_16 = 2.5e6 / 16 / 2**31


def add_noise(builder: SessionBuilder, sigma_uv: float, seed: int = 1) -> None:
    rng = np.random.default_rng(seed)
    for row in builder.nodes[1].rows:
        assert row.code is not None
        row.code += int(rng.normal(0, sigma_uv) / UV_PER_CODE_GAIN_16)


def quiet(tmp_path: Path, samples: int, word: int = 804) -> SessionBuilder:
    builder = SessionBuilder(tmp_path)
    builder.organism(1)
    builder.node(1)
    builder.run(1, 0, 1, samples, word=word, amplitude=0, start_t=START_T)
    return builder


def test_the_real_session_passes_and_proposes_a_living_specimen() -> None:
    checks = run_checks(read_session(FIXTURE))[1]
    assert [r.check for r in checks.results] == [c for c, _ in CHECKS]
    assert len(checks.results) == 11
    statuses = {r.check: r.status for r in checks.results}
    assert statuses.pop("transient") is Status.NOT_APPLICABLE  # 11 minutes
    assert statuses.pop("gap-edges") is Status.NOT_APPLICABLE  # one segment
    assert set(statuses.values()) == {Status.PASSED}
    assert checks.worst is Status.PASSED
    assert checks.proposal.role is Role.LIVING_SPECIMEN
    assert checks.proposal.role_uncertain  # inert or killed look the same
    assert checks.result("quality").evidence["counts"]["redundancy"] == 64  # type: ignore[index]


def test_format_findings_are_grouped_under_their_check(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.drop(1, 0, 300, 304)
    builder.row(1, 0, 150).written = 1.0
    checks = run_checks(read_session(builder.build()))[1]
    assert checks.result("boots-gaps").status is Status.WARNING
    assert "gaps.undeclared" in checks.result("boots-gaps").notices
    assert checks.result("values").status is Status.WARNING
    assert checks.result("order").status is Status.PASSED


def test_measured_rate_against_nominal(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    for row in builder.nodes[1].rows:  # the node's clock says 5% too fast
        row.t_node_us = int(row.t_node_us / 1.05)
    result = run_checks(read_session(builder.build()))[1].result("configurations")
    assert result.status is Status.WARNING and "5.0%" in result.summary


def test_saturation_zones(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    for first, last in ((150, 160), (300, 302)):
        for sample in range(first, last + 1):
            row = builder.row(1, 0, sample)
            row.quality |= Quality.SATURATION
            row.status = 64 | 0b10
    result = run_checks(read_session(builder.build()))[1].result("quality")
    assert result.status is Status.WARNING
    assert len(result.evidence["saturation_zones"]) == 2  # type: ignore[arg-type]


def test_noise_test_stretches_are_proposed_for_exclusion(tmp_path: Path) -> None:
    builder = SessionBuilder.simple(tmp_path)
    builder.run(1, 0, 501, 40, word=804 | 1 << 11, quality=Quality.NOISE_TEST)
    builder.run(1, 0, 541, 100)
    checks = run_checks(read_session(builder.build()))[1]
    assert checks.proposal.role is Role.LIVING_SPECIMEN
    assert len(checks.proposal.excluded) == 1
    start, end, reason = checks.proposal.excluded[0]
    assert reason == "noise test" and end - start == pytest.approx(39 / 20)
    assert checks.result("role").status is Status.WARNING


def test_a_shorted_input_is_recognised(tmp_path: Path) -> None:
    builder = quiet(tmp_path, 300, word=804 | 1 << 11)
    builder.flag(1, 0, 1, 300, Quality.NOISE_TEST)
    checks = run_checks(read_session(builder.build()))[1]
    assert checks.proposal.role is Role.SHORTED_INPUT


def test_no_transient_is_proposed_for_a_short_recording(tmp_path: Path) -> None:
    checks = run_checks(read_session(SessionBuilder.simple(tmp_path).build()))[1]
    assert checks.proposal.transient_s == 0
    assert checks.proposal.transient_confidence is Confidence.NONE


SLOW = 4  # gain 16, 2.5 samples per second


def test_the_settling_of_the_electrodes_is_found(tmp_path: Path) -> None:
    builder = quiet(tmp_path, int(8 * 3600 * 2.5), word=SLOW)
    add_noise(builder, 5.0)
    for row in builder.nodes[1].rows:  # settles with a 15-minute time constant
        assert row.code is not None
        elapsed = row.t_unix - START_T
        row.code += int(2000 * np.exp(-elapsed / 900) / UV_PER_CODE_GAIN_16)
    checks = run_checks(read_session(builder.build()))[1]
    hours = checks.proposal.transient_s / 3600
    assert 1 <= hours <= 3
    assert checks.proposal.transient_confidence is Confidence.HIGH


def test_a_settled_recording_needs_no_discard(tmp_path: Path) -> None:
    builder = quiet(tmp_path, int(8 * 3600 * 2.5), word=SLOW)
    add_noise(builder, 5.0)
    checks = run_checks(read_session(builder.build()))[1]
    assert checks.proposal.transient_s == 0
    assert checks.result("transient").status is Status.PASSED


def gapped(tmp_path: Path, jump_at_edges: bool) -> SessionBuilder:
    builder = quiet(tmp_path, 6000)  # 5 minutes, so the edges cover a third of it
    add_noise(builder, 2.0)
    for k in range(5):
        first = 1000 + k * 1000
        builder.drop(1, 0, first, first + 9)
        builder.gap(1, 0, first, 10)
        # A resumption artefact: a step a few samples after the gap.
        shift_from = first + 13 if jump_at_edges else first + 500
        for row in builder.nodes[1].rows:
            if row.sample >= shift_from:
                assert row.code is not None
                row.code += int(500 / UV_PER_CODE_GAIN_16)
    return builder


def test_jumps_crowding_at_gap_edges_are_resumptions(tmp_path: Path) -> None:
    result = run_checks(read_session(gapped(tmp_path, True).build()))[1].result(
        "gap-edges"
    )
    assert result.status is Status.WARNING
    assert result.evidence["jumps_at_edges"] == 5


def test_jumps_away_from_gaps_are_not_blamed_on_them(tmp_path: Path) -> None:
    result = run_checks(read_session(gapped(tmp_path, False).build()))[1].result(
        "gap-edges"
    )
    assert result.status is Status.PASSED


def test_plausibility_near_full_scale(tmp_path: Path) -> None:
    builder = SessionBuilder(tmp_path)
    builder.organism(1)
    builder.node(1)
    builder.run(1, 0, 1, 200, amplitude=0, offset=int(0.9 * 2**31), start_t=START_T)
    result = run_checks(read_session(builder.build()))[1].result("plausibility")
    assert result.status is Status.WARNING and "full scale" in result.summary


def test_plausibility_of_the_display_unit(tmp_path: Path) -> None:
    builder = SessionBuilder(tmp_path)
    builder.organism(1, unit="mV")
    builder.node(1).unit = "mV"
    builder.run(1, 0, 1, 200, amplitude=0, offset=10_000, start_t=START_T)
    result = run_checks(read_session(builder.build()))[1].result("plausibility")
    assert result.status is Status.WARNING and "mV" in result.summary
