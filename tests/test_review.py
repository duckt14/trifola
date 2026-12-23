# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The review sheet: propose, look, correct, confirm, version, revert."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trifola.core.checks import RecordingChecks, run_checks
from trifola.core.review import FORMAT_NAME, Origin, ReviewError, ReviewSheet
from trifola.core.usnea import read_session

FIXTURE = (
    Path(__file__).parent / "fixtures" / "sessions" / "sessione_2026-11-23_11-45-56"
)
T0 = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def checks() -> RecordingChecks:
    return run_checks(read_session(FIXTURE))[1]


@pytest.fixture
def sheet(checks: RecordingChecks) -> ReviewSheet:
    return ReviewSheet.propose(FIXTURE.name, "blake2b:00", checks, T0)


def later(minutes: int) -> datetime:
    return T0 + timedelta(minutes=minutes)


def test_a_proposed_sheet_is_unreviewed_with_auto_fields(sheet: ReviewSheet) -> None:
    assert not sheet.reviewed and sheet.version == 1
    role = sheet.current.fields["role"]
    assert (role.value, role.origin) == ("living specimen", Origin.AUTO)
    assert "organismo" in role.evidence
    assert sheet.pending == ["role", "transient_s"]
    assert sheet.checks["transient"] == "not applicable"


def test_uncertain_fields_must_be_looked_at_first(sheet: ReviewSheet) -> None:
    with pytest.raises(ReviewError, match="role, transient_s"):
        sheet.confirm(later(1))
    looked = sheet.accept("role").accept("transient_s")
    confirmed = looked.confirm(later(2))
    assert confirmed.reviewed and confirmed.version == 1
    assert (
        confirmed.current.fields["role"].origin is Origin.AUTO
    )  # accepted, not changed
    with pytest.raises(ReviewError, match="already confirmed"):
        confirmed.confirm(later(3))


def test_a_correction_is_manual_with_date_and_reason(sheet: ReviewSheet) -> None:
    corrected = sheet.correct(
        "role", "inert substrate", "wet cotton, control", later(5)
    )
    field = corrected.current.fields["role"]
    assert (field.value, field.origin, field.reason) == (
        "inert substrate",
        Origin.MANUAL,
        "wet cotton, control",
    )
    assert field.decided_at == "2026-11-23T12:05:00+00:00"
    assert corrected.version == 1  # still the draft


def test_a_correction_after_confirmation_opens_a_new_version(
    sheet: ReviewSheet,
) -> None:
    confirmed = sheet.accept("role").accept("transient_s").confirm(later(1))
    changed = confirmed.correct("transient_s", 7200, "electrodes moved", later(10))
    assert changed.version == 2 and not changed.reviewed
    assert changed.versions[0].confirmed  # the confirmed one is untouched
    assert changed.versions[0].fields["transient_s"].value == 0.0
    assert changed.current.fields["transient_s"].value == 7200.0


@pytest.mark.parametrize("role", ["other", "killed specimen"])
def test_some_roles_need_a_note(sheet: ReviewSheet, role: str) -> None:
    draft = sheet.correct("role", role).accept("transient_s")
    with pytest.raises(ReviewError, match="needs a note"):
        draft.confirm()
    assert draft.correct("note", "boiled for ten minutes").confirm().reviewed


def test_revert_keeps_the_history(sheet: ReviewSheet) -> None:
    v1 = sheet.accept("role").accept("transient_s").confirm(later(1))
    v2 = v1.correct("role", "inert substrate", when=later(2)).confirm(later(3))
    back = v2.revert(1, later(4))
    assert [v.number for v in back.versions] == [1, 2, 3]
    assert back.current.reverted_from == 1
    assert back.current.fields["role"].value == "living specimen"
    with pytest.raises(ReviewError, match="no version 9"):
        back.revert(9)


def test_invalid_values_are_refused(sheet: ReviewSheet) -> None:
    with pytest.raises(ValueError):
        sheet.correct("role", "plant")
    with pytest.raises(ReviewError, match="negative"):
        sheet.correct("transient_s", -1)
    with pytest.raises(ReviewError, match="window"):
        sheet.correct("excluded", [[2.0, 1.0, "backwards"]])
    with pytest.raises(ReviewError, match="unknown field"):
        sheet.accept("colour")
    with pytest.raises(ReviewError, match="time zone"):
        sheet.correct("note", "x", when=datetime(2026, 1, 1))


def test_excluded_windows(sheet: ReviewSheet) -> None:
    edited = sheet.correct("excluded", [(10, 20.5, "watering")])
    assert edited.current.fields["excluded"].value == [[10.0, 20.5, "watering"]]


def test_a_sheet_survives_the_disk(tmp_path: Path, sheet: ReviewSheet) -> None:
    sheet = (
        sheet.accept("role")
        .accept("transient_s")
        .confirm(later(1))
        .correct("note", "ok", when=later(2))
    )
    path = tmp_path / "reviews" / "s" / "node_01.json"
    sheet.save(path)
    document = json.loads(path.read_text())
    assert (document["format"], document["revision"]) == (FORMAT_NAME, "1.0")
    assert ReviewSheet.load(path) == sheet


def test_unreadable_sheets_are_refused(tmp_path: Path, sheet: ReviewSheet) -> None:
    document = sheet.to_json()
    with pytest.raises(ReviewError, match="cannot be read"):
        ReviewSheet.from_json({**document, "revision": "2.0"})
    with pytest.raises(ReviewError, match="not a review sheet"):
        ReviewSheet.from_json({**document, "format": "x"})
    with pytest.raises(ReviewError, match="malformed"):
        ReviewSheet.from_json({**document, "versions": [{"number": 1}]})
    with pytest.raises(ReviewError, match="at least one"):
        ReviewSheet.from_json({**document, "versions": []})
    (tmp_path / "bad.json").write_text("{")
    with pytest.raises(ReviewError, match="cannot read"):
        ReviewSheet.load(tmp_path / "bad.json")
    newer = {**document, "revision": "1.4", "future": True}
    assert ReviewSheet.from_json(newer) == sheet
