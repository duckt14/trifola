# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Stage 6b: events by band, common mode, shapes, coincidence, propagation.

Each node is checked on known synthetic cases (it must find what was put
in, and nothing in noise), on the mistakes of the station's scripts it
corrects, and on recordings of any kind: none of them depends on the
station, its organism or its instrument.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from support.run_node import run_node
from trifola_sdk import Context, Events, RecordingSet
from trifola_sdk.declaration import (
    DeclarationError,
    parse_declaration,
    read_declaration,
)
from trifola_sdk.guardrails import GuardrailBlocked
from trifola_sdk.series import Segment, recording_from_arrays

LIBRARY = Path(__file__).parents[1] / "src" / "trifola" / "library"


# ----------------------------------------------------------------- presets --


def test_presets_agree_with_their_source_and_are_checked() -> None:
    from trifola.library.events._bands import PRESET_FILLS

    for name in ("band_events", "propagation"):
        declared = read_declaration(LIBRARY / "events" / f"{name}.py").params["preset"]
        for choice, fills in declared.fills.items():
            expected = {k: v for k, v in PRESET_FILLS[choice].items() if k in fills}
            assert fills == pytest.approx(expected), (name, choice)
    base = {
        "id": "x.y",
        "name": "X",
        "category": "Test",
        "version": "1.0.0",
        "sdk": ">=0.1.dev0,<1",
        "inputs": {},
        "outputs": {},
    }
    wrong = {
        **base,
        "params": {
            "preset": {
                "type": "choice",
                "default": "a",
                "choices": ["a", "b"],
                "fills": {"b": {"missing": 1.0}, "c": {}},
            }
        },
    }
    with pytest.raises(DeclarationError, match="not another parameter") as problem:
        parse_declaration(wrong, "", Path("x.py"))
    assert "'c', not a choice" in str(problem.value)


# --------------------------------------------------------------- band events --


def test_band_events_find_events_and_leave_noise() -> None:
    from trifola.library.events import band_events

    out, _ = run_node(
        "events/band_events.py",
        {"recording": band_events.synthetic(40, 1)},
        {"surrogates": 60},
    )
    cell = out["channels"].data.to_pandas().iloc[0]
    assert out["verdict"].outcome == "beyond noise in 1 of 1 channel(s)"
    assert cell["amplitudes"] == "a population above it"
    assert 30 <= cell["events"] <= 60
    events = out["events"].data.to_pandas()
    assert set(events["polarity"]) <= {-1, 1}
    assert events["duration_s"].between(120, 3600).all()  # derived from the band
    assert len(out["filtered"].recordings) == 1
    noise, _ = run_node(
        "events/band_events.py",
        {"recording": band_events.synthetic(0, 103)},
        {"surrogates": 60},
    )
    assert noise["verdict"].outcome == "beyond noise in 0 of 1 channel(s)"


def test_a_band_the_recording_cannot_hold_is_set_aside() -> None:
    from trifola.library.events import band_events

    short = band_events.synthetic(5, 2, hours=3.0)
    out, ctx = run_node(
        "events/band_events.py",
        {"recording": short},
        {"f_low_hz": 1 / 86400, "f_high_hz": 1 / 3600, "surrogates": 5},
    )
    cell = out["channels"].data.to_pandas().iloc[0]
    assert cell["raised"] and cell["underdetermined"]
    assert "guardrail.band.underdetermined" in [c for c, _ in ctx.warnings]
    assert out["verdict"].outcome == "not tested"


def test_several_channels_are_corrected_together_unless_overridden() -> None:
    from trifola.library.events import band_events

    channels = RecordingSet(
        (band_events.synthetic(40, 1), band_events.synthetic(0, 103))
    )
    out, _ = run_node(
        "events/band_events.py", {"recordings": channels}, {"surrogates": 30}
    )
    table = out["channels"].data.to_pandas()
    assert (table["q"] >= table["p"]).all() and out["verdict"].correction
    with pytest.raises(GuardrailBlocked, match="Many tests"):
        run_node(
            "events/band_events.py",
            {"recordings": channels},
            {"surrogates": 5, "fdr": False},
        )


def test_uneven_samples_are_refused() -> None:
    t = np.cumsum(np.random.default_rng(0).uniform(0.5, 1.5, 5000))
    recording = recording_from_arrays(t, np.zeros(len(t)), label="uneven")
    with pytest.raises(ValueError, match="Resample"):
        run_node("events/band_events.py", {"recording": recording}, {"surrogates": 1})


# ---------------------------------------------------------------- common mode --


def test_the_common_mode_goes_and_the_local_event_stays() -> None:
    from trifola.library.quality import common_mode

    inputs, _ = common_mode.example(Context(Path(), 0))
    out, _ = run_node("quality/common_mode.py", inputs)
    component = out["component"]
    assert component.meta["kind"] == "concordant: a common mode"
    assert component.meta["explained"] > 0.9
    cleaned = out["recordings"].recordings
    # the shared 40 µV wave is gone; most of the local 25 µV event remains
    assert np.std(cleaned[0].column("value_uv")) < 4
    assert cleaned[2].column("value_uv")[3600] > 12
    # alternating loadings: crosstalk
    t = np.arange(4000.0)
    wave = 30 * np.sin(2 * np.pi * t / 200)
    rng = np.random.default_rng(1)
    alternating = RecordingSet(
        tuple(
            recording_from_arrays(
                t, (-1) ** k * wave + rng.normal(0, 1, len(t)), label=f"c{k}"
            )
            for k in range(4)
        )
    )
    out, _ = run_node("quality/common_mode.py", {"recordings": alternating})
    assert out["component"].meta["kind"] == "alternating: crosstalk"


# --------------------------------------------------------------------- shapes --


def test_shapes_are_measured_against_the_line_between_the_ends() -> None:
    from trifola.library.events import event_shapes

    inputs, _ = event_shapes.example(Context(Path(), 0))
    out, _ = run_node("events/event_shapes.py", inputs)
    shapes = out["events"].data.to_pandas()
    assert (shapes["shape_status"] == "ok").all()
    assert shapes["peak_uv"].to_numpy() == pytest.approx(30.0)
    assert shapes["area_net_uv_s"].to_numpy() == pytest.approx(1500.0)  # ½·30·100
    assert shapes["symmetry"].to_numpy() == pytest.approx(0.2)
    assert np.isnan(shapes["isi_prev_s"].iloc[0])  # missing, never -1
    assert shapes["isi_prev_s"].iloc[1:].to_numpy() == pytest.approx(3400.0)


def test_intervals_across_gaps_are_flagged() -> None:
    first = np.arange(0, 5000.0)
    second = np.arange(8000, 13000.0)
    t = np.concatenate([first, second])
    recording = recording_from_arrays(
        t,
        np.sin(t / 50) * 10,
        [Segment(0, 4999, 5000), Segment(8000, 12999, 5000, "undeclared gap")],
        label="r",
    )
    events = Events.of(
        {
            "t_start": [1000.0, 3000.0, 9000.0, 4990.0],
            "t_end": [1100.0, 3100.0, 9100.0, 8010.0],
            "amplitude_uv": [1.0] * 4,
        },
        label="e",
    )
    out, _ = run_node(
        "events/event_shapes.py", {"events": events, "recording": recording}
    )
    shapes = out["events"].data.to_pandas().set_index("t_start")
    assert shapes.loc[4990.0, "shape_status"] == "crosses a gap"
    assert bool(shapes.loc[9000.0, "isi_crosses_unmeasured"])


# ---------------------------------------------------------------- coincidence --


def test_coincidence_finds_shared_events_and_their_delay() -> None:
    from trifola.library.events import coincidence

    out, _ = run_node(
        "events/coincidence.py",
        {"events": coincidence.events_of(2, True)},
        {"tolerance_s": 300.0, "permutations": 200},
    )
    pairs = out["pairs"].data.to_pandas()
    assert pairs["together"].all()
    assert pairs.loc[pairs["second"] == "ch2", "median_delay_s"].iloc[
        0
    ] == pytest.approx(240.0)
    out, _ = run_node(
        "events/coincidence.py",
        {"events": coincidence.events_of(2, False)},
        {"tolerance_s": 300.0, "permutations": 200},
    )
    assert out["verdict"].outcome == "no pair together more than chance"
    single = Events.of(
        pd.DataFrame(
            {"t_start": [1.0], "t_end": [2.0], "amplitude_uv": [1.0], "channel": ["a"]}
        )
    )
    with pytest.raises(ValueError, match="two channels"):
        run_node("events/coincidence.py", {"events": single})


# ---------------------------------------------------------------- propagation --


def test_propagation_finds_the_delay_its_sign_and_the_speed() -> None:
    from trifola.library.events import propagation

    inputs, params = propagation.example(Context(Path(), 0))
    out, _ = run_node("events/propagation.py", inputs, params)
    pairs = out["pairs"].data.to_pandas().set_index(["first", "second"])
    assert pairs.loc[("ch0", "ch1"), "lag_s"] == pytest.approx(300.0, abs=3)
    assert pairs.loc[("ch0", "ch2"), "lag_s"] == pytest.approx(600.0, abs=3)
    assert pairs["delayed"].all() and (pairs["asymmetry"] > 0.5).all()
    assert pairs["speed_cm_min"].to_numpy() == pytest.approx(0.6, rel=0.02)
    assert out["verdict"].outcome == "delayed coupling in 3 of 3 pair(s)"
    with pytest.raises(ValueError, match="positions are given"):
        run_node("events/propagation.py", inputs, {**params, "positions": "0,0; 1,1"})


def test_propagation_power_holds() -> None:
    from trifola.library.events import propagation

    assert propagation.power(Context(Path(), 0)).passed


# --------------------------------------------------------------- universality --


def test_quality_nodes_assume_nothing_about_the_instrument() -> None:
    from trifola.library.quality import block_quality

    plain = recording_from_arrays(
        np.arange(7200.0), np.random.default_rng(0).normal(0, 5, 7200), label="any"
    )
    assert block_quality.full_scale_uv(plain) is None  # unknown: not guessed
    usnea_like = plain.with_meta(instrument={"gain": 16, "configurations": [{}]})
    assert block_quality.full_scale_uv(usnea_like) == pytest.approx(2.5e6 / 16)
    assert block_quality.full_scale_uv(plain, 1e6) == 1e6
    out, ctx = run_node("quality/block_quality.py", {"recording": plain})
    assert out["blocks"].data.num_rows == 4
    # the slowest activity to keep is the user's, not S. commune's
    _, ctx = run_node(
        "quality/remove_baseline.py",
        {"recording": plain},
        {"window_h": 0.5, "slowest_activity_h": 0.1},
    )
    assert ctx.warnings == []


def test_shapes_follow_band_events_and_refuse_a_channel_linked_twice() -> None:
    from trifola.library.events import band_events

    recording = band_events.synthetic(40, 1)
    found, _ = run_node(
        "events/band_events.py", {"recording": recording}, {"surrogates": 5}
    )
    # Band events' own symmetry is measured again, not duplicated
    out, _ = run_node(
        "events/event_shapes.py",
        {"events": found["events"], "recordings": found["filtered"]},
    )
    columns = list(out["events"].data.column_names)
    assert columns.count("symmetry") == 1 and "prominence_uv" in columns
    with pytest.raises(ValueError, match="linked twice"):
        run_node(
            "events/event_shapes.py",
            {
                "events": found["events"],
                "recording": recording,
                "recordings": found["filtered"],
            },
        )
