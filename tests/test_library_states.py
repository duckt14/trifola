# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Stage 6e.1: state features, state index, state classes, relaxation dynamics.

Each node is checked on synthetic cases with a known answer: two states
whose energy lies at different time scales, an index whose weights hold or
change, recurring states told from a continuum and from seasons, and an
Ornstein-Uhlenbeck process measured through its noise.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from mycelia_sdk import Context, Table
from mycelia_sdk.guardrails import RULES
from support.run_node import run_node

CTX = Context(Path(), 0)


# ---------------------------------------------------------------- features --


def test_bands_are_read_and_checked() -> None:
    from mycelia.library.states._features import bands_of

    bands = bands_of("very slow: 1800-86400; slow: 120-7200")
    assert [b.key for b in bands] == ["very_slow", "slow"]
    assert bands[1].longest_s == 7200
    with pytest.raises(ValueError, match="name: shortest-longest"):
        bands_of("slow 120 to 7200")
    with pytest.raises(ValueError, match="not a band"):
        bands_of("slow: 7200-120")
    with pytest.raises(ValueError, match="same name"):
        bands_of("a: 1-2; A: 3-4")


def test_features_tell_the_two_states_apart_and_skip_the_gap() -> None:
    from mycelia.library.states import state_features

    inputs, params = state_features.example(CTX)
    out, ctx = run_node("states/state_features.py", inputs, params)
    frame = out["features"].data.to_pandas()
    assert ctx.warnings == []
    hours = (frame["t_start"] - frame["t_start"].min()) / 3600
    assert not ((hours > 29) & (hours < 31)).any()  # nothing across the gap
    state = (np.floor((frame["t"] - frame["t"].min() + 1800) / 3600 / 6) % 2).astype(
        int
    )
    by_state = frame.groupby(state)["frac_hours"].median()
    assert by_state[1] > 0.5 > by_state[0]
    assert np.allclose(frame["frac_hours"] + frame["frac_minutes"], 1.0)
    assert {"spectral_alpha", "stationarity_cv", "days_since_start"} <= set(
        frame.columns
    )
    assert "frac_hours" in out["features"].meta["features"]


def test_features_take_the_environment_apart() -> None:
    from mycelia.library.states import state_features

    recording = state_features.synthetic(0, days=1.0)
    t = recording.arrays()[0]
    readings = Table.of(
        pd.DataFrame(
            {"t": t[::120], "temperature_c": np.linspace(5, 15, len(t[::120]))}
        )
    )
    out, _ = run_node(
        "states/state_features.py",
        {"recording": recording, "environment": readings},
        {"bands": "hours: 1800-14400; minutes: 30-600"},
    )
    frame = out["features"].data.to_pandas()
    assert frame["env_temperature_c"].is_monotonic_increasing
    assert "env_temperature_c" not in out["features"].meta["features"]


# ------------------------------------------------------------------- index --


def test_the_index_follows_the_states_and_exports_for_a_device(tmp_path: Path) -> None:
    from mycelia.library.states import state_index

    inputs, params = state_index.example(CTX)
    out, ctx = run_node(
        "states/state_index.py",
        inputs,
        {**params, "export_folder": str(tmp_path), "export_name": "lights"},
        tmp_path,
    )
    assert ctx.warnings == []
    index = out["index"].data.to_pandas()
    assert index["activity"].between(0, 1).all()
    state = (np.floor((index["t"] - index["t"].min() + 1800) / 3600 / 6) % 2).astype(
        int
    )
    medians = index.groupby(state)["activity"].median()
    assert abs(medians[1] - medians[0]) > 0.3
    weights = out["weights"].data.to_pandas()
    assert (weights["agreement"] > 0.9).all()
    exported = json.loads((tmp_path / "lights.json").read_text())
    assert exported["format"] == "mycelia-state-index"
    assert len(exported["features"][0]["thresholds"]) == 31
    assert exported["bands"] == []  # the example's features carry no bands
    # the index is an activity: rhythm and environment nodes read it
    from mycelia_sdk.activity import activity_of

    assert activity_of(out["index"])[0].step == 1800.0


def test_weights_that_change_between_periods_are_flagged(tmp_path: Path) -> None:
    rng = np.random.default_rng(0)
    n = 300
    a, b, c = rng.normal(0, 1, (3, n))
    first = n // 2
    # first half: a and b move together; second half: a and c
    b[:first] += 2 * a[:first]
    c[first:] += 2 * a[first:]
    frame = pd.DataFrame(
        {
            "channel": "x",
            "t": 1800.0 * np.arange(n),
            "t_start": 0.0,
            "t_end": 0.0,
            "segment": 0,
            "frac_a": a,
            "frac_b": b,
            "frac_c": c,
        }
    )
    _, ctx = run_node(
        "states/state_index.py",
        {"features": Table.of(frame, step_s=1800.0)},
        {"periods": 2, "shuffles": 10},
        tmp_path,
    )
    assert "guardrail.state.weights_unstable" in [code for code, _ in ctx.warnings]
    assert "state.weights_unstable" in RULES


# ----------------------------------------------------------------- classes --


def test_classes_are_found_only_when_they_recur() -> None:
    from mycelia.library.states import state_classes

    params = {"resamplings": 10, "null_clouds": 15, "k_max": 4}
    out, _ = run_node(
        "states/state_classes.py",
        {"features": state_classes.synthetic("states", 2)},
        params,
    )
    assert out["verdict"].outcome == "3 recurrent states"
    assert len(out["profiles"].data.to_pandas()) == 3
    for kind in ("continuum", "seasons"):
        out, _ = run_node(
            "states/state_classes.py",
            {"features": state_classes.synthetic(kind, 2)},
            params,
        )
        assert out["verdict"].outcome == "a continuum, not classes", kind
    seasons = out["partitions"].data.to_pandas()
    assert not seasons["recurrent"].any()


def test_outliers_split_from_a_cloud_are_suspicious() -> None:
    rng = np.random.default_rng(1)
    x = rng.normal(0, 1, (400, 3))
    x[:12] += 25
    frame = pd.DataFrame(
        {
            "channel": "x",
            "t": 1800.0 * np.arange(400),
            "frac_a": x[:, 0],
            "frac_b": x[:, 1],
            "kurtosis": x[:, 2],
        }
    )
    from mycelia.library.states._features import normal_scores
    from mycelia.library.states.state_classes import kmeans
    from mycelia_sdk.clusters import adjusted_rand

    # on raw values two classes isolate the outliers, perfectly stable
    labels, _, _ = kmeans(x, 2, rng)
    assert min(np.bincount(labels)) == 12
    # on normal scores no tail dominates: the outliers do not make a class
    scores = normal_scores(frame[["frac_a", "frac_b", "kurtosis"]].to_numpy())
    labels, _, _ = kmeans(scores, 2, rng)
    assert min(np.bincount(labels)) > 40
    assert adjusted_rand(np.r_[0, 0, 1, 1], np.r_[1, 1, 0, 0]) == pytest.approx(1.0)


# -------------------------------------------------------------- relaxation --


def test_relaxation_is_measured_through_the_noise() -> None:
    from mycelia.library.states import relaxation_dynamics

    inputs, params = relaxation_dynamics.example(CTX)
    out, _ = run_node("states/relaxation_dynamics.py", inputs, params)
    row = out["parameters"].data.to_pandas().iloc[0]
    assert row["tau_h"] == pytest.approx(3.0, rel=0.35)
    assert row["naive_tau_h"] < 0.5  # what the noise would have made of it
    assert row["signal_share"] == pytest.approx(0.5, abs=0.12)
    assert row["model"] == "one relaxation"
    assert row["tau_low_h"] < row["tau_h"] < row["tau_high_h"]


def test_two_time_scales_and_groups_by_a_variable() -> None:
    from mycelia.library.states import relaxation_dynamics

    rng = np.random.default_rng(0)
    n = 4320
    fast, slow = np.zeros(n), np.zeros(n)
    for i in range(1, n):
        fast[i] = np.exp(-600 / 1800) * fast[i - 1] + rng.normal(0, 0.5)
        slow[i] = np.exp(-600 / 43200) * slow[i - 1] + rng.normal(0, 0.1)
    t = 1_764_547_200.0 + 600 * np.arange(n)
    frame = pd.DataFrame(
        {"t": t, "activity": fast + slow, "segment": 0, "channel": "c"}
    )
    out, _ = run_node(
        "states/relaxation_dynamics.py",
        {"activity": Table.of(frame, step_s=600.0)},
        {"bootstrap": 0},
    )
    assert out["parameters"].data.to_pandas().iloc[0]["model"] == "two time scales"
    readings = Table.of(pd.DataFrame({"t": t, "temperature_c": np.sin(t / 86400)}))
    out, _ = run_node(
        "states/relaxation_dynamics.py",
        {
            "activity": relaxation_dynamics.synthetic(3.0, 1.0, 1),
            "environment": readings,
        },
        {"compare": "variable", "bands": 2, "bootstrap": 0},
    )
    groups = out["parameters"].data.to_pandas()["group"].tolist()
    assert len(groups) == 2 and groups[0].startswith("temperature_c")


def test_class_power_holds() -> None:
    from mycelia.library.states import state_classes

    assert state_classes.power(CTX).passed


def test_a_short_index_is_described_without_failing() -> None:
    """Fewer windows than lags: the longest lags are dropped, not miscounted.

    Reported by Enrico: a State index of 46 windows, with the environment
    linked, stopped the node (lags longer than the series).
    """
    rng = np.random.default_rng(0)
    t = 1_764_547_200.0 + 1800 * np.arange(46)
    frame = pd.DataFrame(
        {
            "t": t,
            "activity": rng.normal(0, 1, 46).cumsum(),
            "segment": 0,
            "channel": "index",
        }
    )
    readings = Table.of(pd.DataFrame({"t": t, "temperature_c": np.linspace(5, 15, 46)}))
    for compare in ("none", "periods", "variable"):
        out, _ = run_node(
            "states/relaxation_dynamics.py",
            {"activity": Table.of(frame, step_s=1800.0), "environment": readings},
            {"compare": compare, "bootstrap": 10},
        )
        table = out["parameters"].data.to_pandas()
        estimated = np.isfinite(table["tau_h"])
        assert (
            table.loc[~estimated, "model"] == "not estimated: too few pairs of windows"
        ).all()
        if compare == "none":
            assert estimated.all()
