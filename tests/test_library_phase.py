# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Stage 6d.2: phase over time, anchors, period by condition, amplitude, tracker.

Each node is checked on synthetic cases with a known answer: a drift and its
own period, a jump, a rhythm that follows sunset, a period that changes with
warmth, a modulation of amplitude told from a broadband effect, a rhythm
followed moment by moment; and on what must not be found in each.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from mycelia_sdk import Context, Table
from support.run_node import run_node

CTX = Context(Path(), 0)


# ---------------------------------------------------------------- circular --


def test_circular_helpers_are_right() -> None:
    from mycelia.library.rhythms._phase import (
        best_drift,
        change_point,
        rayleigh_p,
        resultant,
        slopes_for,
    )

    assert resultant(np.zeros(10)) == pytest.approx(1.0)
    assert resultant(np.array([0.0, np.pi])) == pytest.approx(0.0, abs=1e-12)
    assert rayleigh_p(0.3, 30) == pytest.approx(np.exp(-30 * 0.09), rel=0.05)
    # a phase falling 10 minutes behind every day: an own period of 24.1667 h
    day = 86400.0
    t = np.arange(60) * day
    angles = np.mod(2 * np.pi * (t / day) * (10 / 1440), 2 * np.pi)
    drift = best_drift(t, angles, np.ones(60), slopes_for(day, 3600, t[-1]), day)
    assert drift.own_period_s / 3600 == pytest.approx(24 + 1 / 6, abs=0.005)
    assert drift.coherence > 0.99 > drift.still
    jump = np.r_[np.zeros(20), np.full(20, 2.0)]
    split, gain = change_point(jump, np.ones(40), 3)
    assert split == 20 and gain > 0.4


# -------------------------------------------------------------- over time --


def test_phase_over_time_tells_drift_jump_and_steadiness() -> None:
    from mycelia.library.rhythms import phase_over_time as pot

    inputs, params = pot.example(CTX)
    out, _ = run_node("rhythms/phase_over_time.py", inputs, params)
    row = out["channels"].data.to_pandas().iloc[0]
    assert row["movement"] == "drift"
    assert row["own_period_h"] == pytest.approx(24.15, abs=0.05)
    assert row["own_period_low_h"] <= 24.15 <= row["own_period_high_h"] + 0.01
    cycles = out["cycles"].data.to_pandas()
    assert {"t_max", "phase", "amplitude", "period_h"} <= set(cycles.columns)
    assert len(out["windows"].data.to_pandas()) >= 8
    jumping, _ = run_node(
        "rhythms/phase_over_time.py",
        {"activity": pot.synthetic(24.0, 2.0, 3, jump_h=5.0)},
        params,
    )
    row = jumping["channels"].data.to_pandas().iloc[0]
    assert row["movement"] == "jump" and row["jump_h"] == pytest.approx(5.0, abs=1.5)
    steady, _ = run_node(
        "rhythms/phase_over_time.py",
        {"activity": pot.synthetic(24.0, 2.0, 3)},
        params,
    )
    assert steady["channels"].data.to_pandas().iloc[0]["movement"] == "steady"
    noise, _ = run_node(
        "rhythms/phase_over_time.py",
        {"activity": pot.synthetic(24.0, 0.0, 3)},
        params,
    )
    assert noise["channels"].data.to_pandas().iloc[0]["movement"] == ""


# ---------------------------------------------------------------- anchors --


def test_anchors_find_sunset_and_refuse_other_periods() -> None:
    from mycelia.library.rhythms import phase_anchors

    inputs, params = phase_anchors.example(CTX)
    out, _ = run_node("rhythms/phase_anchors.py", inputs, params)
    table = out["anchors"].data.to_pandas().set_index("reference")
    assert table.loc["sunset", "anchor"]
    assert table.loc["sunset", "offset_h"] == pytest.approx(2.0, abs=0.5)
    assert not table.loc["sunrise", "beyond_chance"]
    frame = inputs["cycles"].data.to_pandas()
    frame["period_h"] = 12.0
    with pytest.raises(ValueError, match="20 to 28 hours"):
        run_node("rhythms/phase_anchors.py", {"cycles": Table.of(frame)}, params)


def test_anchors_use_a_variables_daily_peak() -> None:
    from mycelia.library.rhythms import phase_anchors

    cycles, _ = phase_anchors.synthetic(False, 4)
    frame = cycles.data.to_pandas()
    t = np.arange(frame["t_start"].min(), frame["t_end"].max(), 600.0)
    hours = np.mod(t / 3600, 24)
    readings = pd.DataFrame(
        {"t": t, "temperature_c": 10 + 5 * np.cos(2 * np.pi * (hours - 14) / 24)}
    )
    out, _ = run_node(
        "rhythms/phase_anchors.py",
        {"cycles": cycles, "environment": Table.of(readings)},
        {"permutations": 200, "zone": "UTC"},
    )
    references = set(out["anchors"].data.to_pandas()["reference"])
    assert references == {"clock", "peak of temperature_c"}


# -------------------------------------------------------------- condition --


def test_period_by_temperature_and_its_q10() -> None:
    from mycelia.library.rhythms import period_by_condition as pbc

    inputs, params = pbc.example(CTX)
    out, _ = run_node("rhythms/period_by_condition.py", inputs, params)
    row = out["channels"].data.to_pandas().iloc[0]
    assert row["depends"]
    assert row["slope_h_per_unit"] == pytest.approx(0.5 / 18, rel=0.4)
    assert row["q10"] == pytest.approx((23.8 / 24.3) ** (10 / 18), abs=0.01)
    bands = out["bands"].data.to_pandas()
    assert bands["own_period_h"].is_monotonic_increasing
    cycles, environment = pbc.synthetic(True, 3)
    out, _ = run_node(
        "rhythms/period_by_condition.py",
        {"cycles": cycles, "condition": environment},
        params,
    )
    assert not out["channels"].data.to_pandas().iloc[0]["depends"]


def test_period_by_a_value_per_day() -> None:
    from mycelia.library.rhythms import period_by_condition as pbc

    cycles, _ = pbc.synthetic(True, 3)
    frame = cycles.data.to_pandas()
    days = pd.to_datetime(frame["t_max"], unit="s", utc=True).dt.strftime("%Y-%m-%d")
    lengths = pd.DataFrame({"day": days, "day_length_h": np.linspace(9, 15, len(days))})
    out, _ = run_node(
        "rhythms/period_by_condition.py",
        {"cycles": cycles, "condition": Table.of(lengths)},
        {
            "variable": "day_length_h",
            "permutations": 100,
            "bootstrap": 0,
            "zone": "UTC",
        },
    )
    row = out["channels"].data.to_pandas().iloc[0]
    assert np.isnan(row["q10"])  # Q10 only for temperature
    assert row["pairs"] > 100


# -------------------------------------------------------------- amplitude --


def test_amplitude_coupling_tells_modulation_from_broadband() -> None:
    from mycelia.library.rhythms import amplitude_coupling as ac

    inputs, params = ac.example(CTX)
    out, _ = run_node("rhythms/amplitude_coupling.py", inputs, params)
    row = out["channels"].data.to_pandas().iloc[0]
    assert row["coupled"] and row["kind"] == "specific to the rhythm"
    activity, environment = ac.synthetic("contaminated", 0)
    out, _ = run_node(
        "rhythms/amplitude_coupling.py",
        {"activity": activity, "environment": environment},
        {},
    )
    assert out["channels"].data.to_pandas().iloc[0]["kind"].startswith("broadband")
    activity, environment = ac.synthetic("independent", 0)
    out, _ = run_node(
        "rhythms/amplitude_coupling.py",
        {"activity": activity, "environment": environment},
        {},
    )
    row = out["channels"].data.to_pandas().iloc[0]
    assert not row["coupled"]  # the shared seasonal growth is not a coupling
    assert ac.controls_of("", 24.0) == [18.96, 30.0]


# ---------------------------------------------------------------- tracker --


def test_the_tracker_follows_the_rhythm_and_its_fading() -> None:
    from mycelia.library.rhythms import phase_tracker

    inputs, params = phase_tracker.example(CTX)
    out, _ = run_node("rhythms/phase_tracker.py", inputs, params)
    row = out["channels"].data.to_pandas().iloc[0]
    assert row["tracked"] and row["above_chance_share"] > 0.5
    assert abs(row["drift_h_per_day"]) < 0.1
    track = out["track"].data.to_pandas()
    seen = track[track["observed"]]
    assert np.median(seen["peak_h"]) == pytest.approx(15.0, abs=1.0)
    # the envelope 0.6 + 0.4 sin(2π t / 20 days): strongest near day 5
    days = (seen["t"] - seen["t"].iloc[0]) / 86400
    strong = seen.loc[days.between(3, 7), "amplitude"].median()
    weak = seen.loc[days.between(13, 17), "amplitude"].median()
    assert strong > 1.5 * weak
    assert (track["amplitude_high"] >= track["amplitude"]).all()


# ------------------------------------------------------------------ power --


@pytest.mark.parametrize(
    "name",
    [
        "phase_over_time",
        "phase_anchors",
        "period_by_condition",
        "amplitude_coupling",
        "phase_tracker",
    ],
)
def test_power_checks_hold(name: str) -> None:
    import importlib

    module = importlib.import_module(f"mycelia.library.rhythms.{name}")
    assert module.power(CTX).passed
