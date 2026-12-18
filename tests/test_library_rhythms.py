# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Stage 6d.1: rhythm search, rhythm fit, average cycle, harmonic or independent.

Every node is checked on synthetic series with a known rhythm (it must
find it, at its period, with its shape) and without one (it must find
nothing), with gaps; and on the mistakes of the station's scripts it
corrects. None depends on 24 hours or on an organism.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from mycelia_sdk import Context, Table
from mycelia_sdk.activity import Activity, activity_of_recording, series_of
from mycelia_sdk.declaration import read_declaration
from mycelia_sdk.series import recording_from_arrays
from support.run_node import run_node

CTX = Context(Path(), 0)
LIBRARY = Path(__file__).parents[1] / "src" / "mycelia" / "library"


def red(n: int, seed: int, phi: float = 0.9) -> np.ndarray:
    rng = np.random.default_rng(seed)
    out = np.zeros(n)
    shocks = rng.normal(0, 1, n)
    for i in range(1, n):
        out[i] = phi * out[i - 1] + shocks[i]
    return out


def activity(values: np.ndarray, step: float = 600.0, name: str = "c") -> Table:
    t = 1_764_547_200.0 + step / 2 + step * np.arange(len(values))
    segment = np.where(np.isfinite(values), 0, -1)
    frame = pd.DataFrame(
        {"t": t, "activity": values, "segment": segment, "channel": name}
    )
    return Table.of(frame, {"activity": "µV"}, label=name, step_s=step)


# ------------------------------------------------------------------ nulls --


def test_the_continuum_null_keeps_the_shape_and_drops_the_line() -> None:
    from mycelia.library.rhythms._spectra import (
        background,
        continuum_surrogate,
        periodogram,
    )

    n = 4032
    t = np.arange(n) * 600.0
    values = red(n, 1) + 8 * np.sin(2 * np.pi * t / 86400)
    series = series_of(activity(values))[0]
    rng = np.random.default_rng(0)
    data = periodogram(series)
    surrogate = continuum_surrogate(series, rng)
    copy = Activity("c", series.t, surrogate, series.segment, 600.0)
    other = periodogram(copy)
    daily = np.argmin(np.abs(1 / data.frequency - 86400))
    assert data.power[daily] / background(data.frequency, data.power)[daily] > 50
    assert other.power[daily] / background(other.frequency, other.power)[daily] < 15
    # the continuum's shape is kept: red, about as red
    slow, fast = data.frequency < 1 / 86400 / 3, data.frequency > 1 / 3600
    ratio_data = np.median(data.power[slow]) / np.median(data.power[fast])
    ratio_copy = np.median(other.power[slow]) / np.median(other.power[fast])
    assert 0.3 < ratio_copy / ratio_data < 3


def test_recordings_are_read_as_series_only_when_evenly_sampled() -> None:
    t = np.arange(1000.0)
    series = activity_of_recording(recording_from_arrays(t, np.ones(1000), label="r"))
    assert series.step == 1.0 and series.unit == "µV"
    uneven = np.cumsum(np.random.default_rng(0).uniform(0.5, 1.5, 1000))
    with pytest.raises(ValueError, match="Resample"):
        activity_of_recording(recording_from_arrays(uneven, np.ones(1000), label="u"))


# ----------------------------------------------------------------- search --


def test_search_finds_the_rhythm_and_nothing_in_noise() -> None:
    from mycelia.library.rhythms import rhythm_search

    inputs, params = rhythm_search.example(CTX)
    out, _ = run_node("rhythms/rhythm_search.py", inputs, params)
    peaks = out["peaks"].data.to_pandas()
    found = peaks[peaks["rhythm"]]
    assert len(found) >= 1
    top = found.sort_values("q").iloc[0]
    assert abs(top["period_h"] - 24) <= top["resolution_h"] and top["near"] == "24 h"
    assert out["verdict"].outcome.endswith("in 1 of 1 channel(s)")
    assert len(out["spectrum"].data.to_pandas()) > 100
    quiet, _ = run_node(
        "rhythms/rhythm_search.py",
        {"activity": rhythm_search.synthetic(0.0, 4)},
        {"surrogates": 60},
    )
    assert quiet["verdict"].outcome == (
        "a rhythm beyond the continuum in 0 of 1 channel(s)"
    )


def test_search_stops_at_three_cycles_and_flags_the_gaps_own_peaks() -> None:
    n = 2016
    t = np.arange(n) * 600.0
    values = red(n, 2, 0.5) + 3 * np.sin(2 * np.pi * t / (5 * 3600))
    hours = np.mod(t / 3600, 24)
    values[(hours >= 18) | (hours < 2)] = np.nan  # off every night
    out, ctx = run_node(
        "rhythms/rhythm_search.py",
        {"activity": activity(values)},
        {"min_period_h": 2.0, "max_period_h": 200.0, "surrogates": 30},
    )
    assert "guardrail.rhythm.cycles" in [c for c, _ in ctx.warnings]
    peaks = out["peaks"].data.to_pandas()
    assert peaks["period_h"].max() <= 14 * 24 / 3 + 1e-6
    five = peaks.loc[(peaks["period_h"] - 5).abs() < 0.2].iloc[0]
    assert five["rhythm"] and not five["alias"]
    window = out["spectrum"].data.to_pandas()
    daily = window.loc[(window["period_h"] - 24).abs().idxmin(), "window"]
    assert daily > 0.25  # the nightly gaps make a 24-hour peak of their own
    with pytest.raises(ValueError, match="no period under"):
        run_node(
            "rhythms/rhythm_search.py",
            {"activity": activity(values)},
            {"min_period_h": 0.01, "max_period_h": 0.2, "surrogates": 1},
        )


def test_search_presets_fill_the_range() -> None:
    declared = read_declaration(LIBRARY / "rhythms" / "rhythm_search.py")
    fills = declared.params["preset"].fills
    assert fills["circadian"] == {"min_period_h": 20.0, "max_period_h": 28.0}
    assert fills["S. commune, slow (Adamatzky 2023)"]["max_period_h"] == 2.0
    for values in fills.values():
        assert values["min_period_h"] < values["max_period_h"]


# -------------------------------------------------------------------- fit --


def test_fit_measures_the_period_from_short_pieces_with_a_common_phase() -> None:
    from mycelia.library.rhythms import rhythm_fit

    inputs, params = rhythm_fit.example(CTX)
    out, _ = run_node("rhythms/rhythm_fit.py", inputs, params)
    row = out["channels"].data.to_pandas().iloc[0]
    assert row["rhythm"] and not row["at_edge"]
    assert row["period_h"] == pytest.approx(24.3, abs=0.35)
    assert row["period_low_h"] <= row["period_h"] <= row["period_high_h"]
    assert row["peak_to_trough"] == pytest.approx(4.0, rel=0.35)
    # the maximum of cos(2π (t - start - 15 h) / P): 15 h after the start, in UTC
    assert row["clock_hour_of_maximum"] == pytest.approx(15.0, abs=1.5)
    fixed, _ = run_node(
        "rhythms/rhythm_fit.py", inputs, {**params, "search_h": 0.0, "bootstrap": 0}
    )
    assert fixed["channels"].data.to_pandas().iloc[0]["period_h"] == 24.0


def test_a_best_period_at_the_edge_is_not_an_estimate() -> None:
    from mycelia.library.rhythms import rhythm_fit

    out, _ = run_node(
        "rhythms/rhythm_fit.py",
        {"activity": rhythm_fit.synthetic(26.0, 3.0, 2)},
        {"period_h": 24.0, "search_h": 1.0, "surrogates": 5, "bootstrap": 0},
    )
    row = out["channels"].data.to_pandas().iloc[0]
    assert row["at_edge"] and np.isnan(row["period_h"])


# ------------------------------------------------------------------ cycle --


def test_the_average_cycle_has_its_shape_and_its_place_in_the_day() -> None:
    from mycelia.library.rhythms import average_cycle

    inputs, params = average_cycle.example(CTX)
    periods = Table.of(pd.DataFrame({"channel": ["channel"], "period_h": [24.0]}))
    out, _ = run_node(
        "rhythms/average_cycle.py", {**inputs, "periods": periods}, params
    )
    row = out["channels"].data.to_pandas().iloc[0]
    assert row["cycle"] and row["non_sinusoidal"]
    assert row["rise_fraction"] < 0.35  # a fifth of the day rising
    cycle = out["cycle"].data.to_pandas()
    peak_hour = cycle.loc[cycle["median"].idxmax(), "hour"]
    assert peak_hour == pytest.approx(4.8, abs=1.6)  # the sawtooth tops at 0.2 day
    assert (cycle["chance_high"] > cycle["chance_low"]).all()
    sine = 3 * np.sin(2 * np.pi * np.arange(2016) * 600.0 / 86400) + red(2016, 3, 0.5)
    out, _ = run_node(
        "rhythms/average_cycle.py",
        {"activity": activity(sine)},
        {"surrogates": 60, "zone": "UTC"},
    )
    row = out["channels"].data.to_pandas().iloc[0]
    assert row["cycle"] and not row["non_sinusoidal"]


# --------------------------------------------------------------- harmonic --


def test_a_harmonic_is_told_from_an_independent_rhythm() -> None:
    from mycelia.library.rhythms import harmonic_test

    params = {"surrogates": 40, "power_realisations": 6}
    out, _ = run_node(
        "rhythms/harmonic_test.py",
        {"activity": harmonic_test.synthetic("harmonic", 2)},
        params,
    )
    row = out["channels"].data.to_pandas().iloc[0]
    assert row["verdict"] == "harmonic" and row["order"] == 3 and row["exact"]
    out, _ = run_node(
        "rhythms/harmonic_test.py",
        {"activity": harmonic_test.synthetic("independent", 2)},
        params,
    )
    row = out["channels"].data.to_pandas().iloc[0]
    assert row["verdict"] == "independent" and row["survives"]
    with pytest.raises(ValueError, match="shorter than the fundamental"):
        run_node(
            "rhythms/harmonic_test.py",
            {"activity": harmonic_test.synthetic("harmonic", 2)},
            {"candidate_h": 30.0},
        )


def test_without_power_a_missing_lock_proves_nothing() -> None:
    n = 5760
    noise = red(n, 5, 0.7) * 3
    t = np.arange(n) * 600.0
    weak = noise + 0.3 * np.cos(2 * np.pi * t / 86400)
    out, _ = run_node(
        "rhythms/harmonic_test.py",
        {"activity": activity(weak)},
        {"surrogates": 20, "power_realisations": 6},
    )
    row = out["channels"].data.to_pandas().iloc[0]
    assert row["verdict"] == "undetermined"


# ------------------------------------------------------------------ power --


@pytest.mark.parametrize(
    "name", ["rhythm_search", "rhythm_fit", "average_cycle", "harmonic_test"]
)
def test_power_checks_hold(name: str) -> None:
    import importlib

    module = importlib.import_module(f"mycelia.library.rhythms.{name}")
    assert module.power(CTX).passed
