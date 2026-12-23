# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Stage 6c: channels by name, activity, and the environment.

Each node is checked on synthetic cases with a known answer (it must find
what was put in, and not what was not), on the mistakes of the station's
scripts it corrects, and on inputs of any kind: none depends on the
station, its sensors or its organism.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from support.run_node import run_node
from trifola_sdk import Context, Events, RecordingSet, Table
from trifola_sdk.guardrails import RULES, GuardrailBlocked
from trifola_sdk.series import recording_from_arrays

CTX = Context(Path(), 0)


def channels(names: list[str], n: int = 600) -> RecordingSet:
    t = np.arange(float(n))
    return RecordingSet(
        tuple(recording_from_arrays(t, np.zeros(n), label=name) for name in names)
    )


# ------------------------------------------------------------ by name, gather --


def test_recordings_are_chosen_by_their_exact_names_in_the_order_written() -> None:
    session = channels(["channel_0", "channel_1", "channel_10"])
    out, _ = run_node(
        "input/select_recordings.py",
        {"recordings": session},
        {"names": "channel_10, channel_1"},
    )
    assert [r.label for r in out["selected"].recordings] == ["channel_10", "channel_1"]
    assert out["first"].label == "channel_10"
    with pytest.raises(ValueError, match=r"did you mean channel_1\?.*channel_0"):
        run_node(
            "input/select_recordings.py",
            {"recordings": session},
            {"names": "Channel_1"},
        )
    pointed = RecordingSet(
        (
            recording_from_arrays(np.arange(5.0), np.zeros(5), label="n1 A", point="A"),
            recording_from_arrays(np.arange(5.0), np.zeros(5), label="n1 B", point="B"),
        )
    )
    out, _ = run_node(
        "input/select_recordings.py", {"recordings": pointed}, {"names": "B"}
    )
    assert out["first"].label == "n1 B"


def test_gathered_recordings_keep_their_order_and_refuse_a_shared_name() -> None:
    from trifola.library.input import gather_recordings

    inputs, _ = gather_recordings.example(CTX)
    out, _ = run_node("input/gather_recordings.py", inputs)
    assert [r.label for r in out["recordings"].recordings] == [
        "channel_0",
        "channel_1",
        "channel_2",
    ]
    zero = inputs["recording"][0]
    twice, _ = run_node(
        "input/gather_recordings.py",
        {"recording": [zero], "recordings": [RecordingSet((zero,))]},
    )
    assert len(twice["recordings"]) == 1
    other = recording_from_arrays(np.arange(10.0), np.ones(10), label="channel_0")
    with pytest.raises(ValueError, match="Two different recordings"):
        run_node("input/gather_recordings.py", {"recording": [zero, other]})
    with pytest.raises(ValueError, match="at least one"):
        run_node("input/gather_recordings.py", {})


def test_pulse_shapes_keep_the_pulses_of_their_own_channel() -> None:
    from trifola.library.figures.pulse_shapes import own_channel

    zero = recording_from_arrays(np.arange(10.0), np.zeros(10), label="channel_0")
    pulses = Events.of(
        {
            "t_start": [1.0, 2.0, 3.0],
            "t_end": [1.5, 2.5, 3.5],
            "amplitude_uv": [5.0, -5.0, 5.0],
            "channel": ["channel_0", "channel_1", "channel_0"],
        },
        label="all",
    )
    mine = own_channel(pulses, zero)
    assert mine.data.num_rows == 2 and mine.label == "all · channel_0"
    third = zero.with_meta(label="channel_3")
    with pytest.raises(ValueError, match="belong to channel_0, channel_1"):
        own_channel(pulses, third)


# ---------------------------------------------------------------- activity --


def test_activity_lies_on_the_clock_grid_and_never_across_a_gap() -> None:
    from trifola.library.activity import activity_index

    inputs, _ = activity_index.example(CTX)
    out, _ = run_node("activity/activity_index.py", inputs)
    frame = out["activity"].data.to_pandas()
    assert np.allclose(np.mod(frame["t_start"], 600.0), 0)  # multiples of the step
    gap = (frame["t_end"] > 1_764_547_200 + 40000) & (
        frame["t_start"] < 1_764_547_200 + 43600
    )
    assert frame.loc[gap, "activity"].isna().all()
    assert (frame.loc[gap, "segment"] == -1).all()
    # livelier at midday (sin peak at 6 h) than at 18 h; the drift is not activity
    hours = (frame["t"] - 1_764_547_200) / 3600
    assert (
        frame.loc[hours.between(5, 7), "activity"].mean()
        > 2 * frame.loc[hours.between(17, 19), "activity"].mean()
    )
    assert out["activity"].units["activity"] == "µV"


def test_activity_counts_events_per_hour_observed_and_shares_the_grid() -> None:
    t = 1_764_547_200.0 + np.arange(7200.0)
    one = recording_from_arrays(t, np.zeros(len(t)), label="a")
    two = recording_from_arrays(t[100:], np.zeros(len(t) - 100), label="b")
    events = Events.of(
        {
            "t_start": t[[10, 20, 4000]],
            "t_end": t[[11, 21, 4001]],
            "amplitude_uv": [1.0, 1.0, 1.0],
            "channel": ["a", "a", "b"],
        }
    )
    out, _ = run_node(
        "activity/activity_index.py",
        {"recordings": RecordingSet((one, two)), "events": events},
        {"measure": "events per hour", "window_s": 3600.0, "step_s": 3600.0},
    )
    frame = out["activity"].data.to_pandas()
    a = frame[frame["channel"] == "a"]
    b = frame[frame["channel"] == "b"]
    assert list(a["t"]) == list(b["t"])  # one grid for every channel
    assert a["activity"].tolist() == [2.0, 0.0]
    assert np.isnan(b["activity"].iloc[0]) or b["activity"].iloc[0] == 0.0
    assert b["activity"].iloc[1] == 1.0
    with pytest.raises(ValueError, match="not the signal they were found in"):
        run_node(
            "activity/activity_index.py",
            {"recording": one},
            {"measure": "events per hour"},
        )


def test_activity_leaves_out_what_the_review_sheet_sets_aside() -> None:
    t = np.arange(7200.0)
    recording = recording_from_arrays(
        t, np.random.default_rng(0).normal(0, 1, 7200), label="r", transient_s=3600.0
    )
    out, _ = run_node(
        "activity/activity_index.py", {"recording": recording}, {"window_s": 1800.0}
    )
    frame = out["activity"].data.to_pandas()
    assert frame.loc[frame["t_end"] <= 3600, "activity"].isna().all()
    assert frame.loc[frame["t_start"] >= 3600, "activity"].notna().all()


# ----------------------------------------------------------------- sensors --


def test_a_saturated_or_constant_sensor_is_left_out_but_a_dark_night_is_not() -> None:
    from trifola.library.environment import sensor_check

    inputs, _ = sensor_check.example(CTX)
    out, ctx = run_node("environment/sensor_check.py", inputs)
    table = out["sensors"].data.to_pandas().set_index("variable")
    assert not table.loc["humidity_pct", "usable"]
    assert table.loc["humidity_pct", "reason"].startswith("saturated")
    assert table.loc["light_lux", "usable"]  # zero all night is a reading
    assert table.loc["temperature_c", "resolution"] == pytest.approx(0.01)
    assert [c for c, _ in ctx.warnings] == ["guardrail.environment.saturated"]
    flat = Table.of(
        pd.DataFrame(
            {"t": np.arange(100.0), "pressure_hpa": 1000 + np.arange(100) % 2 * 0.1}
        )
    )
    out, _ = run_node("environment/sensor_check.py", {"environment": flat})
    row = out["sensors"].data.to_pandas().iloc[0]
    assert not row["usable"] and row["reason"].startswith("nearly constant")
    assert "environment.saturated" in RULES


def test_two_environmental_nodes_are_never_averaged() -> None:
    frame = pd.DataFrame(
        {
            "t": np.arange(40.0),
            "temperature_c": np.arange(40.0),
            "node": [1, 2] * 20,
        }
    )
    with pytest.raises(ValueError, match="nodes 1, 2"):
        run_node("environment/sensor_check.py", {"environment": Table.of(frame)})
    out, _ = run_node(
        "environment/sensor_check.py",
        {"environment": Table.of(frame)},
        {"environment_node": 2},
    )
    assert out["sensors"].data.to_pandas().iloc[0]["readings"] == 20


# ----------------------------------------------------------------- derived --


def test_vapour_quantities_have_their_textbook_values() -> None:
    from trifola.library.environment import derived_environment as d

    t, rh = np.array([20.0, 0.0]), np.array([50.0, 100.0])
    assert d.saturation_kpa(t) == pytest.approx([2.338, 0.6108], abs=0.002)
    assert d.vapour_pressure_deficit(t, rh) == pytest.approx([1.169, 0.0], abs=0.002)
    assert d.dew_point(t, rh) == pytest.approx([9.26, 0.0], abs=0.05)
    assert d.absolute_humidity(t[:1], rh[:1]) == pytest.approx([8.64], abs=0.05)


def test_the_sun_rises_and_sets_where_the_almanac_says() -> None:
    from trifola.library.environment import derived_environment as d

    inputs, params = d.example(CTX)
    out, _ = run_node("environment/derived_environment.py", inputs, params)
    days = out["days"].data.to_pandas()
    local = pd.to_datetime(days["sunrise"], unit="s", utc=True).dt.tz_convert(
        "Europe/Rome"
    )
    # 45.07° N, 7.69° E, 21 June: sunrise 05:41, sunset 21:20 (local summer time)
    assert abs((local.iloc[1].hour * 60 + local.iloc[1].minute) - 341) <= 3
    sunset = pd.to_datetime(days["sunset"], unit="s", utc=True).dt.tz_convert(
        "Europe/Rome"
    )
    assert abs((sunset.iloc[1].hour * 60 + sunset.iloc[1].minute) - 1280) <= 3
    assert days["day_length_h"].iloc[1] == pytest.approx(15.6, abs=0.1)
    # the equator at the equinox: twelve hours and a few minutes
    equinox = pd.Timestamp("2026-03-20", tz="UTC").timestamp()
    sky = d.astronomical_days(["2026-03-20"], "UTC", 0.0, 0.0)
    assert sky["day_length_h"].iloc[0] == pytest.approx(12.1, abs=0.1)
    assert abs(sky["sunrise"].iloc[0] - equinox - 6 * 3600) < 15 * 60
    environment = out["environment"].data.to_pandas()
    assert {"vpd_kpa", "dew_point_c", "temperature_c_per_h", "light_on"} <= set(
        environment.columns
    )


def test_rates_are_never_taken_across_a_gap() -> None:
    t = np.concatenate([np.arange(0, 7200, 60.0), np.arange(14400, 21600, 60.0)])
    temperature = np.where(t < 10000, 10.0, 20.0) + t / 3600
    frame = Table.of(pd.DataFrame({"t": t, "temperature_c": temperature}))
    out, _ = run_node(
        "environment/derived_environment.py",
        {"environment": frame},
        {"rates": "temperature_c", "rate_span_s": 600.0},
    )
    rates = out["environment"].data.to_pandas()["temperature_c_per_h"]
    assert rates.dropna().to_numpy() == pytest.approx(1.0)  # never the jump of 10
    assert rates.isna().sum() >= 4  # the readings beside the gap


# ---------------------------------------------------------------- coupling --


def test_the_lagged_correlation_is_exact_over_the_pairs_present() -> None:
    from trifola.library.environment._shared import LaggedPair

    rng = np.random.default_rng(3)
    a, e = rng.normal(0, 1, 300), rng.normal(0, 1, 300)
    a[50:80] = np.nan
    e[200:210] = np.nan
    r = LaggedPair.of(np.isfinite(a), e).r(a)
    lags = np.arange(-299, 300)
    for lag in (0, 5, -7):
        x, y = (a[lag:], e[: len(e) - lag]) if lag >= 0 else (a[:lag], e[-lag:])
        keep = np.isfinite(x) & np.isfinite(y)
        assert r[lags == lag][0] == pytest.approx(np.corrcoef(x[keep], y[keep])[0, 1])


def test_coupling_finds_the_delay_and_a_shared_period_is_not_a_coupling() -> None:
    from trifola.library.environment import environmental_coupling as ec

    activity, environment = ec.synthetic(True, 4)
    out, _ = run_node(
        "environment/environmental_coupling.py",
        {"activity": activity, "environment": environment},
        {"surrogates": 99},
    )
    pair = out["pairs"].data.to_pandas().iloc[0]
    assert pair["coupled"] and pair["lag_h"] == pytest.approx(2.0, abs=0.34)
    assert pair["environment_leads"]
    assert len(out["profiles"].data.to_pandas()) > 100
    activity, environment = ec.synthetic(False, 4)
    out, _ = run_node(
        "environment/environmental_coupling.py",
        {"activity": activity, "environment": environment},
        {"surrogates": 99},
    )
    assert out["verdict"].outcome == (
        "coupled beyond the autocorrelated null in 0 of 1 pair(s)"
    )


def test_a_peak_at_the_edge_is_not_an_estimate_of_delay() -> None:
    from trifola.library.environment import environmental_coupling as ec

    activity, environment = ec.synthetic(True, 0)
    out, _ = run_node(
        "environment/environmental_coupling.py",
        {"activity": activity, "environment": environment},
        {"surrogates": 0, "max_lag_h": 1.0},
    )
    pair = out["pairs"].data.to_pandas().iloc[0]
    assert pair["at_edge"] and np.isnan(pair["lag_h"])


def test_coupling_leaves_out_a_saturated_variable_and_needs_one_clock() -> None:
    from trifola.library.environment import environmental_coupling as ec

    activity, environment = ec.synthetic(True, 0)
    frame = environment.data.to_pandas()
    frame["humidity_pct"] = 99.99
    out, ctx = run_node(
        "environment/environmental_coupling.py",
        {"activity": activity, "environment": Table.of(frame)},
        {"surrogates": 5},
    )
    assert list(out["pairs"].data.to_pandas()["variable"]) == ["temperature_c"]
    assert "guardrail.environment.saturated" in [c for c, _ in ctx.warnings]
    frame["t"] = frame["t"] - 1e9  # another clock
    with pytest.raises(GuardrailBlocked, match="same clock"):
        run_node(
            "environment/environmental_coupling.py",
            {"activity": activity, "environment": Table.of(frame)},
            {"surrogates": 5},
        )


# -------------------------------------------------------------- regression --


def test_regression_tells_an_own_share_from_a_borrowed_one() -> None:
    from trifola.library.environment import joint_regression

    inputs, _ = joint_regression.example(CTX)
    out, _ = run_node("environment/joint_regression.py", inputs, {"surrogates": 99})
    table = out["variables"].data.to_pandas().set_index("variable")
    assert table.loc["temperature_c", "own_information"]
    assert table.loc["temperature_c", "partial_r"] > 0.3
    assert not table.loc["humidity_pct", "own_information"]
    assert table.loc["humidity_pct", "unique_r2"] < 0.03
    # a copy of temperature is predicted by it entirely: collinear, said so
    frame = inputs["environment"].data.to_pandas()
    frame["twin_c"] = frame["temperature_c"] + np.random.default_rng(0).normal(
        0, 0.05, len(frame)
    )
    out, _ = run_node(
        "environment/joint_regression.py",
        {"activity": inputs["activity"], "environment": Table.of(frame)},
        {"surrogates": 5, "variables": "temperature_c, twin_c"},
    )
    table = out["variables"].data.to_pandas().set_index("variable")
    assert table["collinear"].all()
    with pytest.raises(ValueError, match="not numbers"):
        run_node(
            "environment/joint_regression.py",
            inputs,
            {"lags_h": "0, one", "surrogates": 1},
        )


# ------------------------------------------------------------- transitions --


def test_transitions_absorb_flickers_and_never_cross_a_gap() -> None:
    from trifola.library.environment import environmental_transitions as et

    inputs, _ = et.example(CTX)
    out, _ = run_node("environment/environmental_transitions.py", inputs)
    events = out["events"].data.to_pandas()
    hours = (events["t_start"] - 1_764_547_200.0) / 3600
    expected = [7.048, 18.952, 31.048, 42.952, 55.048, 66.952, 79.048, 90.952]
    assert hours.to_numpy() == pytest.approx(expected, abs=0.02)  # no cloud
    assert list(events["direction"]) == [1, -1] * 4
    assert (events["strength"] * events["direction"] > 0).all()
    raw, _ = run_node(
        "environment/environmental_transitions.py",
        inputs,
        {"min_state_s": 0.0, "hysteresis": 0.0},
    )
    assert raw["events"].data.num_rows == 10  # the cloud, both ways
    # a state change hidden in a gap is not a transition
    frame = inputs["environment"].data.to_pandas()
    cut = frame[
        (frame["t"] < 1_764_547_200 + 6 * 3600)
        | (frame["t"] > 1_764_547_200 + 8 * 3600)
    ]
    gapped, _ = run_node(
        "environment/environmental_transitions.py", {"environment": Table.of(cut)}
    )
    first = (gapped["events"].column("t_start")[0] - 1_764_547_200.0) / 3600
    assert first == pytest.approx(18.952, abs=0.02)
    with pytest.raises(ValueError, match="Derived environment"):
        run_node(
            "environment/environmental_transitions.py",
            inputs,
            {"variable": "sun_elevation_deg"},
        )


# ---------------------------------------------------------------- response --


def test_response_is_found_with_its_asymmetry_and_dose() -> None:
    from trifola.library.environment import response_around_events as rae

    rng = np.random.default_rng(2)
    step, start = 600.0, 1_764_547_200.0
    t = start + step / 2 + step * np.arange(2016)
    values = rng.normal(0, 0.2, len(t))
    when = start + 3600 * (6 + 11 * np.arange(30))
    direction = np.where(np.arange(30) % 2 == 0, 1, -1)
    strength = rng.uniform(1, 3, 30)
    for x, d, s in zip(when, direction, strength, strict=True):
        after = (t > x) & (t <= x + 7200)
        values[after] += 0.6 * s if d > 0 else -0.15 * s
    frame = pd.DataFrame({"t": t, "activity": values, "segment": 0, "channel": "c"})
    events = Events.of(
        {"t_start": when, "t_end": when, "direction": direction, "strength": strength}
    )
    out, _ = run_node(
        "environment/response_around_events.py",
        {"activity": Table.of(frame, step_s=600.0), "events": events},
        {"draws": 300, "null": "same hour, other days"},
    )
    row = out["responses"].data.to_pandas().iloc[0]
    assert row["responds"]
    assert row["response_up"] > 0.5 > -row["response_down"] > 0
    assert row["asymmetry_p"] < 0.05
    assert row["dose_rho"] > 0.3
    curves = out["curves"].data.to_pandas()
    assert set(curves["events"]) == {"all", "upward", "downward"}
    nothing, chance = rae.synthetic(0.0, 5)
    out, _ = run_node(
        "environment/response_around_events.py",
        {"activity": nothing, "events": chance},
        {"draws": 300},
    )
    assert out["verdict"].outcome == "a response beyond chance in 0 of 1 channel(s)"


# ------------------------------------------------------------------ remove --


def test_removing_the_environment_keeps_the_organisms_own_rhythm() -> None:
    from trifola.library.environment import remove_environment

    inputs, params = remove_environment.example(CTX)
    out, _ = run_node("environment/remove_environment.py", inputs, params)
    frame = out["activity"].data.to_pandas()
    environment = inputs["environment"].data.to_pandas()
    keep = frame["activity"].notna()
    temperature = np.interp(
        frame.loc[keep, "t"] - 7200, environment["t"], environment["temperature_c"]
    )
    assert abs(np.corrcoef(frame.loc[keep, "activity"], temperature)[0, 1]) < 0.1
    hours = (frame.loc[keep, "t"] - 1_764_547_200.0) / 3600
    own = 0.8 * np.sin(2 * np.pi * (hours - 5) / 15)
    assert np.corrcoef(frame.loc[keep, "activity"], own)[0, 1] > 0.9
    assert frame.loc[keep, "activity"].mean() == pytest.approx(
        inputs["activity"].data.to_pandas()["activity"].mean(), abs=0.2
    )
    # the residual is an activity like any other
    again, _ = run_node(
        "environment/environmental_coupling.py",
        {"activity": out["activity"], "environment": inputs["environment"]},
        {"surrogates": 20},
    )
    assert again["pairs"].data.num_rows == 1


# ------------------------------------------------------------------- power --


@pytest.mark.parametrize(
    "name", ["environmental_coupling", "joint_regression", "response_around_events"]
)
def test_power_checks_hold(name: str) -> None:
    import importlib

    module = importlib.import_module(f"trifola.library.environment.{name}")
    assert module.power(CTX).passed


def test_every_environment_node_declares_what_it_guards() -> None:
    from trifola_sdk.declaration import read_declaration

    folder = Path(__file__).parents[1] / "src" / "trifola" / "library" / "environment"
    for path in sorted(folder.glob("[!_]*.py")):
        declaration = read_declaration(path)
        for rule_id in declaration.guardrails:
            assert rule_id in RULES, (path.name, rule_id)


# ------------------------------------------------------- figures of events --


def test_pulse_shapes_accept_another_version_of_the_same_channel() -> None:
    from trifola.library.figures.pulse_shapes import peaks

    t = np.arange(0.0, 100.0, 0.05)  # 20 samples a second
    recording = recording_from_arrays(t, np.zeros(len(t)), label="channel_0")
    pulses = Events.of(
        {
            "t_start": [10.0, 20.0],
            "t_end": [10.2, 20.2],
            "t_peak": [10.013, 20.2],  # found on a resampled copy
            "amplitude_uv": [5.0, 5.0],
        },
        label="resampled",
    )
    assert list(peaks(recording, pulses)) == [200, 404]
    other_clock = Events.of(
        {"t_start": [1e9], "t_end": [1e9], "t_peak": [1e9], "amplitude_uv": [1.0]},
        label="elsewhere",
    )
    with pytest.raises(ValueError, match="fall outside channel_0"):
        peaks(recording, other_clock)


def test_pulse_shapes_warn_that_long_events_need_event_figures(tmp_path: Path) -> None:
    from trifola.library.events import band_events

    recording = band_events.synthetic(30, 1)
    found, _ = run_node(
        "events/band_events.py", {"recording": recording}, {"surrogates": 2}
    )
    out, ctx = run_node(
        "figures/pulse_shapes.py",
        {"specimen": recording, "specimen_pulses": found["events"]},
        {"dpi": 50},
        workdir=tmp_path,
    )
    assert out["figure"].path.is_file()
    assert [c for c, _ in ctx.warnings] == ["figure.window_short"]


def test_event_figures_show_each_direction_at_the_events_scale(tmp_path: Path) -> None:
    from trifola.library.figures import event_figures

    inputs, params = event_figures.example(Context(tmp_path, 0))
    out, ctx = run_node("figures/event_figures.py", inputs, params, workdir=tmp_path)
    assert out["figure"].path.is_file() and ctx.warnings == []
    shapes = out["shapes"].data.to_pandas()
    peak = shapes.groupby(["channel", "direction"])["median_uv"].agg(["max", "min"])
    assert peak.loc[("channel_0", 1), "max"] == pytest.approx(30, abs=3)
    assert peak.loc[("channel_0", -1), "min"] == pytest.approx(-15, abs=3)
    assert peak.loc[("channel_1", -1), "min"] == pytest.approx(-30, abs=3)
    # 1.5 median durations (40 min) each side
    assert shapes["offset_s"].max() == pytest.approx(3600, abs=1)
    # band events on their filtered channels, matched by name
    from trifola.library.events import band_events

    found, _ = run_node(
        "events/band_events.py",
        {"recording": band_events.synthetic(30, 1)},
        {"surrogates": 2},
    )
    out, _ = run_node(
        "figures/event_figures.py",
        {"events": found["events"], "recordings": found["filtered"]},
        {"dpi": 50, "zero": "none"},
        workdir=tmp_path,
    )
    assert set(out["shapes"].data.to_pandas()["direction"]) <= {-1, 1}
    with pytest.raises(ValueError, match="no duration"):
        instants = Events.of({"t_start": [100.0], "t_end": [100.0]}, label="i")
        run_node(
            "figures/event_figures.py",
            {"events": instants, "recording": inputs["recordings"].recordings[0]},
            {"dpi": 50},
            workdir=tmp_path,
        )
