# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The analysis types on disk, and the guardrails in the context."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from mycelia_sdk import (
    AllanCurve,
    Context,
    Events,
    Recording,
    RecordingSet,
    Segment,
    Spectrum,
    TimeSeries,
)
from mycelia_sdk.declaration import DeclarationError, parse_declaration
from mycelia_sdk.guardrails import RULES, GuardrailBlocked, rule
from mycelia_sdk.series import ROLES, recording_from_arrays
from mycelia_sdk.values import StorageError, check, decode, encode, type_of


def a_recording(label: str = "specimen", role: str = "living specimen") -> Recording:
    t = 1_700_000_000.0 + np.arange(10) * 0.5
    v = np.linspace(-1.0, 1.0, 10)
    return recording_from_arrays(
        t,
        v,
        [Segment(t[0], t[5], 6), Segment(t[6], t[9], 4, "gap")],
        label=label,
        role=role,
        transient_s=1.0,
        excluded=[[t[7], t[8], "touched"]],
        reviewed=True,
    )


def test_a_recording_keeps_its_segments_and_sheet(tmp_path: Path) -> None:
    recording = a_recording()
    assert recording.role in ROLES and recording.reviewed
    assert [s.rows for s in recording.segments] == [6, 4]
    assert recording.column("segment").tolist() == [0] * 6 + [1] * 4
    keep = recording.usable_mask()
    assert keep.tolist() == [False, False] + [True] * 5 + [False, False, True]
    descriptor = encode("Recording", recording, tmp_path, "rec")
    again = decode(descriptor, tmp_path)
    assert isinstance(again, Recording)
    assert again.meta == recording.meta and again.data.equals(recording.data)
    with pytest.raises(ValueError, match="cover"):
        recording_from_arrays([0.0, 1.0], [1.0, 2.0], [Segment(0, 0, 1)])
    with pytest.raises(ValueError, match="length"):
        recording_from_arrays([0.0, 1.0], [1.0])


def test_sets_and_derived_types_round_trip(tmp_path: Path) -> None:
    several = RecordingSet((a_recording("a"), a_recording("b", "shorted input")))
    descriptor = encode("RecordingSet", several, tmp_path, "set")
    again = decode(descriptor, tmp_path)
    assert isinstance(again, RecordingSet) and len(again) == 2
    assert [r.label for r in again.by_role("shorted input")] == ["b"]
    values = {
        "TimeSeries": TimeSeries.of(
            {"t": [0.0, 1.0], "value": [2.0, 3.0]}, band=[None, 1.0]
        ),
        "Events": Events.of(
            {"t_start": [0.0], "t_end": [0.4], "amplitude_uv": [5.0]}, threshold_uv=4.75
        ),
        "AllanCurve": AllanCurve.of(
            {"tau_s": [5.0], "adev": [0.01], "n": [100]}, slope=-0.5
        ),
        "Spectrum": Spectrum.of({"frequency_hz": [0.1], "psd": [1.0]}, method="welch"),
    }
    for type_name, value in values.items():
        assert type_of(value) == type_name
        back = decode(encode(type_name, value, tmp_path, type_name.lower()), tmp_path)
        assert type(back) is type(value) and back.meta == value.meta
    events = values["Events"]
    assert isinstance(events, Events) and events.threshold_uv == 4.75
    assert events.with_meta(label="x").label == "x"
    with pytest.raises(StorageError):
        check("Events", values["Spectrum"])


def test_guardrails_block_warn_note_and_override(tmp_path: Path) -> None:
    messages: list[dict[str, object]] = []
    ctx = Context(tmp_path, 1, messages.append)
    assert ctx.guard("threshold.common", True, "same threshold")
    with pytest.raises(GuardrailBlocked, match="Counts compared at the same threshold"):
        ctx.guard("threshold.common", False, "4.75 µV against 0.19 µV")
    assert not ctx.guard("band.same", False, "0-0.1 Hz against 0-1 Hz")
    assert ctx.warnings[-1][0] == "guardrail.band.same"
    assert not ctx.guard("spectrogram.log_bands", False, "linear bins asked")
    assert messages[-1]["type"] == "log" and "Note" in str(messages[-1]["text"])
    overridden = Context(
        tmp_path, 1, overrides={"threshold.common": "same band upstream"}
    )
    assert not overridden.guard("threshold.common", False, "different thresholds")
    assert "overridden (same band upstream)" in overridden.warnings[-1][1]
    with pytest.raises(KeyError, match="known"):
        rule("nothing.like.this")
    assert {r.grade for r in RULES.values()} == {"block", "warning", "note"}


def test_nodes_declare_the_guardrails_they_apply() -> None:
    base = {
        "id": "tests.sdk.guarded",
        "name": "Guarded",
        "category": "Tests",
        "version": "1.0.0",
        "sdk": ">=0.1.dev0,<1",
        "inputs": {},
        "outputs": {},
    }
    declaration = parse_declaration({**base, "guardrails": ["threshold.common"]})
    assert declaration.guardrails == ("threshold.common",)
    with pytest.raises(DeclarationError, match="unknown guardrails"):
        parse_declaration({**base, "guardrails": ["made.up"]})
    with pytest.raises(DeclarationError, match="list"):
        parse_declaration({**base, "guardrails": "threshold.common"})
