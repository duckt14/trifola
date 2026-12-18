# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Stage 6e.2: change points, recurrence, latent oscillator.

Each node is checked on synthetic cases with a known answer: a step of level
on its day and a change of weather on the same day, a repertoire of
episodes that recurs, a hidden oscillator that wanders; and on what must
not be found in each (red noise, relaxation alone).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from mycelia_sdk import Context, Table
from mycelia_sdk.activity import Activity, series_of
from support.run_node import run_node

CTX = Context(Path(), 0)


# ------------------------------------------------------------ the grid --


def test_coarser_blocks_keep_the_grid_and_the_segments() -> None:
    from mycelia.library.states._grid import coarser

    values = np.arange(12, dtype=float)
    values[4:6] = np.nan
    segment = np.array([0] * 4 + [-1] * 2 + [1] * 6)
    series = Activity("c", 10.0 * np.arange(12), values, segment, 10.0)
    out = coarser(series, 3)
    assert out.step == 30.0
    assert np.allclose(np.diff(out.t), 30.0)
    # the block [3, nan, nan] has one window of three: left empty
    assert np.isnan(out.values[1]) and out.segment[1] == -1
    assert out.values[0] == 1.0 and out.segment[2] == 1


def test_ranked_surrogate_keeps_values_holes_and_spectrum() -> None:
    from mycelia.library.states._grid import ranked_surrogate

    rng = np.random.default_rng(0)
    x = np.exp(np.convolve(rng.normal(0, 1, 2000), np.ones(20) / 5, "same"))
    x[500:540] = np.nan
    copy = ranked_surrogate(x, rng)
    assert np.array_equal(np.isnan(copy), np.isnan(x))
    known = np.isfinite(x)
    # the same values in another order (the bridge over the hole adds a few)
    assert np.allclose(np.sort(copy[known])[::50], np.sort(x[known])[::50], rtol=0.05)
    assert not np.allclose(copy[known], x[known])


# ---------------------------------------------------------- change points --


def test_the_best_split_is_the_step() -> None:
    from mycelia.library.states.change_points import best_split, scores

    x = np.r_[np.zeros(60), np.ones(40)] + np.random.default_rng(0).normal(0, 0.1, 100)
    k, score = best_split(x, 10)
    assert k == 60 and score > 50
    assert scores(x, 10)[:10].max() == 0  # no split shorter than allowed


def test_a_step_is_found_on_its_day_and_red_noise_has_none() -> None:
    from mycelia.library.states import change_points

    params = {"shortest_h": 48.0, "max_changes": 2, "surrogates": 39, "alpha": 0.05}
    series = series_of(change_points.synthetic(2.0, 1))[0]
    table, levels = change_points.changes_of(series, params, np.random.default_rng(0))
    days = (table["t"] - series.t[0]) / 86400
    assert (abs(days - 17) < 1).any()
    row = table[abs(days - 17) < 1].iloc[0]
    assert row["level_after"] - row["level_before"] > 1.4
    assert not row["between_segments"]
    assert np.isfinite(levels).sum() == np.isfinite(series.values).sum()
    quiet = series_of(change_points.synthetic(0.0, 1))[0]
    table, _ = change_points.changes_of(quiet, params, np.random.default_rng(0))
    assert len(table) == 0


def test_a_change_between_segments_is_marked() -> None:
    from mycelia.library.states import change_points

    frame = change_points.synthetic(0.0, 2).data.to_pandas()
    frame.loc[frame["segment"] == 1, "activity"] += 3.0
    out, _ = run_node(
        "states/change_points.py",
        {"activity": Table.of(frame, step_s=1800.0)},
        {"surrogates": 39},
    )
    changes = out["changes"].data.to_pandas()
    assert changes["between_segments"].any()
    assert "some changes fall between segments" in out["verdict"].caveats


def test_a_change_of_weather_on_the_same_day_coincides() -> None:
    from mycelia.library.states import change_points

    activity = change_points.synthetic(2.0, 1)
    t0 = activity.data.to_pandas()["t"].min()
    t = t0 + 600 * np.arange(40 * 144)
    hours = (t - t0) / 3600
    rng = np.random.default_rng(3)
    swing = np.where(hours < 17 * 24 + 3, 1.5, 9.0)
    readings = pd.DataFrame(
        {
            "t": t,
            "temperature_c": 8 + swing * np.sin(2 * np.pi * hours / 24),
            "humidity_pct": 80
            - 2 * swing * np.sin(2 * np.pi * hours / 24)
            + rng.normal(0, 2, len(t)),
        }
    )
    out, _ = run_node(
        "states/change_points.py",
        {"activity": activity, "environment": Table.of(readings)},
        {"surrogates": 99},
    )
    outside = out["environment_changes"].data.to_pandas()
    assert "temperature_c range" in set(outside["variable"])
    changes = out["changes"].data.to_pandas()
    assert changes["distance_days"].min() < 1
    cell = out["changes"].meta["coincidence"][0]
    assert cell["distance_days"] == 0
    # one change on forty days cannot reach 0.05: the node says so
    assert cell["p_floor"] > 0.02
    assert out["verdict"].outcome == "1 change of level"


def test_change_power_holds() -> None:
    from mycelia.library.states import change_points

    assert change_points.power(CTX).passed


# ------------------------------------------------------------- recurrence --


def test_lines_do_not_step_across_a_gap() -> None:
    from mycelia.library.states.recurrence import quantify

    n = 8
    matrix = np.zeros((n, n), dtype=bool)
    for i in range(4):  # one diagonal of four, from (0, 4) to (3, 7)
        matrix[i, i + 4] = matrix[i + 4, i] = True
    where = np.arange(n)
    piece = np.zeros(n, dtype=int)
    whole = quantify(matrix, where, piece, 3)
    assert whole["determinism"] == 1.0 and whole["mean_diagonal"] == 4.0
    broken = where.copy()
    broken[6:] += 10  # a gap between windows 5 and 6: the line is cut
    cut = quantify(matrix, broken, piece, 3)
    assert cut["mean_diagonal"] == 0.0 and cut["determinism"] == 0.0


def test_episodes_recur_and_red_noise_does_not() -> None:
    from mycelia.library.states import recurrence

    params = {
        "remove_period_h": 24.0,
        "rate": 0.05,
        "shortest_line": 3,
        "max_points": 800,
        "surrogates": 19,
        "alpha": 0.05,
    }
    episodes = series_of(recurrence.synthetic("episodes", 0))[0]
    results = dict(recurrence.examine(episodes, params, np.random.default_rng(0)))
    assert set(results) == {"whole", "without the rhythm"}
    found = results["without the rhythm"]
    assert found is not None and found["recurrent"]
    ratio = found["table"].set_index("measure").loc["determinism", "ratio"]
    assert ratio > 1.5
    noise = series_of(recurrence.synthetic("noise", 0))[0]
    quiet = recurrence.examine(noise, params, np.random.default_rng(0))[-1][1]
    assert quiet is not None and not quiet["recurrent"]
    # the copies resemble the noise: no effect thresholds are needed
    ratio = quiet["table"].set_index("measure").loc["determinism", "ratio"]
    assert 0.7 < ratio < 1.3


def test_recurrence_node_reports_both_analyses() -> None:
    from mycelia.library.states import recurrence

    out, _ = run_node(
        "states/recurrence.py",
        {"activity": recurrence.synthetic("episodes", 1)},
        {"surrogates": 19, "max_points": 600},
    )
    measures = out["measures"].data.to_pandas()
    assert set(measures["target"]) == {"whole", "without the rhythm"}
    assert len(measures) == 10
    assert out["verdict"].outcome == "recurrent trajectories"
    assert out["measures"].meta["embedding"][0]["dimension"] >= 2


def test_recurrence_power_holds() -> None:
    from mycelia.library.states import recurrence

    assert recurrence.power(CTX).passed


# ------------------------------------------------------- latent oscillator --


def test_the_period_interval_closes_only_inside_the_range() -> None:
    from mycelia.library.states.latent_oscillator import interval_of

    periods = np.linspace(20, 28, 9)
    peaked = -2.0 * (periods - 24.2) ** 2
    best, low, high = interval_of(periods, peaked)
    assert best == pytest.approx(24.2, abs=0.05)
    assert 22.5 < low < 24.2 < high < 26
    flat = -0.1 * (periods - 24) ** 2
    assert np.isnan(interval_of(periods, flat)[1])
    edge = -periods
    assert np.isnan(interval_of(periods, edge)[1])  # best at the edge


def test_a_wandering_oscillator_is_found_and_relaxation_alone_is_not() -> None:
    from mycelia.library.states import latent_oscillator

    params = {
        "period_min_h": 20.0,
        "period_max_h": 28.0,
        "profile_points": 9,
        "max_points": 3000,
    }
    series = series_of(latent_oscillator.synthetic(1.5, 1))[0]
    cell, profile, components = latent_oscillator.examine(series, params)
    assert cell["latent_oscillator"]
    assert cell["period_low_h"] < 24 < cell["period_high_h"]
    assert cell["innovation_max_acf"] <= 0.1
    assert len(profile) == 9 and profile["relative"].max() == 0
    assert {"fitted", "oscillator", "amplitude", "level"} <= set(components.columns)
    quiet = series_of(latent_oscillator.synthetic(0.0, 0))[0]
    cell, _, _ = latent_oscillator.examine(quiet, params)
    assert not cell["latent_oscillator"]
    assert not cell["identified"]


def test_a_grid_too_coarse_for_the_periods_is_refused() -> None:
    from mycelia.library.states import latent_oscillator

    with pytest.raises(ValueError, match="too coarse"):
        run_node(
            "states/latent_oscillator.py",
            {"activity": latent_oscillator.synthetic(1.5, 1)},
            {"preset": "custom", "period_min_h": 2.0, "period_max_h": 6.0},
        )


def test_latent_oscillator_node_runs() -> None:
    from mycelia.library.states import latent_oscillator

    inputs, params = latent_oscillator.example(CTX)
    out, _ = run_node("states/latent_oscillator.py", inputs, params)
    assert out["verdict"].outcome == "a latent oscillator"
    assert out["parameters"].data.to_pandas()["period_h"].iloc[0] == pytest.approx(
        24, abs=1
    )


def test_latent_power_holds() -> None:
    from mycelia.library.states import latent_oscillator

    assert latent_oscillator.power(CTX).passed
