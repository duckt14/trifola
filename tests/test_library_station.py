# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Stage 6a: the station's quality nodes, reviewed.

Each node is checked on what it promises and on the mistake it corrects:
the rate is measured, filters are where they should be, gaps are never
crossed, the slowest activity is not removed with the drift.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from support.run_node import run_node
from trifola_sdk import Recording
from trifola_sdk.guardrails import GuardrailBlocked
from trifola_sdk.series import Segment, recording_from_arrays


def two_segments(
    rate: float, hours: float, wave: object, gap_s: float = 600.0
) -> Recording:
    n = int(hours * 3600 * rate)
    first = np.arange(n) / rate
    second = first[-1] + gap_s + np.arange(n) / rate
    t = np.concatenate([first, second])
    values = wave(t)  # type: ignore[operator]
    return recording_from_arrays(
        t,
        values,
        [
            Segment(float(first[0]), float(first[-1]), n),
            Segment(float(second[0]), float(second[-1]), n, "undeclared gap"),
        ],
        label="test",
        instrument={"declared_rate_sps": 20.0},
    )


# ---------------------------------------------------------------- resample --


def test_resampling_follows_the_measured_rate_and_keeps_the_gap() -> None:
    def wave(t: np.ndarray) -> np.ndarray:
        return 10 * np.sin(2 * np.pi * 0.05 * t)  # the fast family: 20 s

    recording = two_segments(5.0, 1.0, wave)
    out, ctx = run_node("quality/resample.py", {"recording": recording})
    result: Recording = out["recording"]
    t, v = result.arrays()
    assert result.meta["rate_sps"] == 1.0 and len(result.segments) == 2
    assert result.segments[1].after == "undeclared gap"
    assert np.allclose(np.diff(t[: result.segments[0].rows]), 1.0)
    # nothing invented inside the gap
    end_first = result.segments[0].end_t
    assert not np.any((t > end_first) & (t < result.segments[1].start_t))
    # 20 s waves pass the 0.4 Hz filter whole
    middle = v[200:3000]
    assert np.ptp(middle) == pytest.approx(20, rel=0.03)
    # the declared 20/s is said, and the filter follows the measured 5/s
    assert result.meta["resampled"]["measured_sps"] == pytest.approx(5.0)
    assert "guardrail.rate.measured" in [code for code, _ in ctx.warnings]
    assert out["section"].data["cutoff_hz"] == pytest.approx(0.4)


def test_without_the_filter_fast_noise_folds_into_the_band() -> None:
    def wave(t: np.ndarray) -> np.ndarray:
        return 10 * np.sin(2 * np.pi * 0.7 * t)  # above the new Nyquist (0.5 Hz)

    recording = two_segments(5.0, 0.5, wave)
    filtered, _ = run_node("quality/resample.py", {"recording": recording})
    folded, _ = run_node(
        "quality/resample.py", {"recording": recording}, {"anti_alias": False}
    )
    kept = np.std(filtered["recording"].arrays()[1][100:1500])
    aliased = np.std(folded["recording"].arrays()[1][100:1500])
    assert aliased > 5 and kept < 0.05 * aliased  # it would look like a 0.3 Hz rhythm


def test_resampling_never_invents_samples() -> None:
    recording = two_segments(1.0, 0.5, lambda t: t * 0)
    with pytest.raises(ValueError, match="invent samples"):
        run_node("quality/resample.py", {"recording": recording}, {"rate_sps": 2.0})


# ---------------------------------------------------------------- baseline --


def test_the_baseline_takes_the_drift_and_leaves_the_rhythm() -> None:
    out, ctx = run_node(
        "quality/remove_baseline.py",
        {"recording": run_node_example("quality/remove_baseline.py")},
    )
    corrected = out["recording"].arrays()[1]
    # the 10-minute rhythm of 30 µV stays, the 2000 µV drift goes
    inner = corrected[20000:66000]
    assert np.std(inner) == pytest.approx(30 / np.sqrt(2), rel=0.05)
    assert abs(np.median(inner)) < 1
    drift = out["baseline"]
    assert drift.meta["unit"] == "uV" and np.ptp(drift.column("value")) > 1000
    assert ctx.warnings == []


def test_a_short_window_is_said_and_gaps_are_not_crossed() -> None:
    def wave(t: np.ndarray) -> np.ndarray:
        level = np.where(t < 2000, 100.0, -300.0)
        result: np.ndarray = level + 5 * np.sin(2 * np.pi * t / 600)
        return result

    recording = two_segments(1.0, 0.5, wave)
    out, ctx = run_node(
        "quality/remove_baseline.py", {"recording": recording}, {"window_h": 0.5}
    )
    assert "guardrail.baseline.slow_family" in [code for code, _ in ctx.warnings]
    result = out["recording"]
    v = result.arrays()[1]
    first = result.column("segment") == 0
    # each segment on its own level: neither pulls the other's baseline
    assert abs(np.median(v[first])) < 1 and abs(np.median(v[~first])) < 1
    assert out["section"].data["shorter"] == 2


def run_node_example(relative: str) -> Recording:
    from trifola.cli.commands import LIBRARY
    from trifola_sdk import Context
    from trifola_sdk.loader import load_node

    module = load_node(LIBRARY / relative)
    inputs, _ = module.example(Context(Path(), 0))
    recording: Recording = inputs["recording"]
    return recording


def test_blocks_are_not_raised_by_the_two_nodes() -> None:
    # neither node has a block guardrail: nothing to override
    from trifola_sdk.guardrails import rule

    for rule_id in ("rate.measured", "baseline.slow_family"):
        assert rule(rule_id).grade == "warning"
    assert issubclass(GuardrailBlocked, RuntimeError)


# ------------------------------------------------------------ blocks, steps --


def test_blocks_tell_noise_from_artefacts() -> None:
    from trifola.library.quality import block_quality

    out, ctx = run_node(
        "quality/block_quality.py", {"recording": block_quality.synthetic()}
    )
    verdicts = out["blocks"].data.to_pandas()["verdict"].tolist()
    # a noisier hour is only noisy; an hour of contact steps is an artefact
    assert verdicts[2:4] == ["only noisy", "only noisy"]
    assert verdicts[6:8] == ["artefact", "artefact"]
    assert verdicts.count("good") == 8 and ctx.warnings == []
    # on denser samples the thresholds no longer hold: said
    noise = np.random.default_rng(0).normal(0, 10, 36000)
    dense = recording_from_arrays(np.arange(36000) * 0.2, noise, label="d")
    _, ctx = run_node("quality/block_quality.py", {"recording": dense})
    assert "blocks.rate" in [code for code, _ in ctx.warnings]


def test_good_stretches_carry_short_disturbances_and_end_at_faults() -> None:
    from trifola.library.quality import good_stretches
    from trifola_sdk import Context

    inputs, _ = good_stretches.example(Context(Path(), 0))
    out, _ = run_node("quality/good_stretches.py", inputs, {"min_hours": 2.0})
    found = out["stretches"].data.to_pandas()
    assert found["hours"].tolist() == [25.0, 20.0]
    assert found["bad_blocks"].tolist() == [3, 0]  # the fault's blocks trimmed
    assert "recording" not in out
    # with the recording: cut to the stretches, the carried blocks left out
    t = np.arange(0, 96 * 1800.0, 60.0)
    recording = recording_from_arrays(t, np.zeros(len(t)), label="r")
    inputs["recording"] = recording
    out, _ = run_node("quality/good_stretches.py", inputs, {"min_hours": 2.0})
    kept = out["recording"].column("t")
    assert not np.any((kept >= 18000) & (kept < 19800))  # block 10, carried
    assert not np.any((kept >= 90000) & (kept < 100800))  # the fault
    assert len(out["recording"].segments) >= 3


def test_continuity_separates_absent_from_discarded() -> None:
    from trifola.library.quality import block_quality, continuity
    from trifola_sdk import Context

    inputs, _ = continuity.example(Context(Path(), 0))
    out, _ = run_node("quality/continuity.py", inputs, {"zone": "Europe/Rome"})
    days = out["days"].data.to_pandas()
    assert days["day"].tolist() == ["2025-12-01", "2025-12-02"]
    assert days["coverage"].iloc[0] == pytest.approx(22 / 24, abs=1e-3)
    assert out["gaps"].data.num_rows == 1
    assert out["section"].data["gaps"] == 1
    blocks, _ = run_node(
        "quality/block_quality.py", {"recording": block_quality.synthetic()}
    )
    out, _ = run_node(
        "quality/continuity.py",
        {"recording": block_quality.synthetic(), "blocks": blocks["blocks"]},
    )
    discarded = out["section"].data["discarded_h"]
    assert discarded["only noisy"] == pytest.approx(1.0)
    assert discarded["artefact"] == pytest.approx(1.0)


def test_contact_steps_are_counted_and_a_threshold_proposed() -> None:
    from trifola.library.quality import contact_steps
    from trifola_sdk import Context

    inputs, params = contact_steps.example(Context(Path(), 0))
    out, _ = run_node(
        "quality/contact_steps.py", inputs, {**params, "zone": "Europe/Rome"}
    )
    data = out["section"].data
    assert 180 <= data["steps"] <= 192
    assert data["median_size_uv"] == pytest.approx(2000, rel=0.1)
    assert data["small_share"] == 0.0 and data["interval_cv"] > 1.5  # bursts
    assert set(data["per_day"]) == {"2025-12-01", "2025-12-02"}
    proposal = data["proposal"]
    assert 15 <= proposal["fewest_a_day"] <= proposal["most_a_day"] <= 25
    steps = out["steps"]
    assert steps.meta["method"] == "contact steps"
    assert set(np.unique(steps.column("polarity"))) <= {-1, 1}


def test_channels_are_averaged_only_when_recorded_together() -> None:
    from trifola.library.quality import average_channels
    from trifola_sdk import Context, RecordingSet

    inputs, _ = average_channels.example(Context(Path(), 0))
    out, _ = run_node("quality/average_channels.py", inputs)
    mean = out["recording"]
    assert mean.label == "mean of 4 channels" and len(mean.meta["averaged"]) == 4
    # independent noise falls by the square root of four
    residual = mean.column("value_uv") - 50 * np.sin(2 * np.pi * mean.column("t") / 120)
    assert np.std(residual) == pytest.approx(5.0, rel=0.1)
    shifted = recording_from_arrays(np.arange(10) + 0.5, np.zeros(10), label="late")
    other = recording_from_arrays(np.arange(10.0), np.zeros(10), label="first")
    with pytest.raises(ValueError, match="do not share"):
        run_node(
            "quality/average_channels.py",
            {"recordings": RecordingSet((other, shifted))},
        )


# ------------------------------------------------------------- environment --


def test_the_environment_is_joined_without_crossing_gaps() -> None:
    from trifola.library.environment import at_times
    from trifola_sdk import Context

    inputs, _ = at_times.example(Context(Path(), 0))
    out, _ = run_node("environment/at_times.py", inputs)
    joined = out["events"].data.to_pandas()
    inside_gap = (joined["t_start"] > 1_764_543_600 + 36000 + 900) & (
        joined["t_start"] < 1_764_543_600 + 39600 - 900
    )
    assert inside_gap.any() and joined.loc[inside_gap, "temperature_c"].isna().all()
    assert joined.loc[~inside_gap, "temperature_c"].notna().mean() > 0.9
    assert (joined["env_gap_s"] >= 0).all()


def test_instants_on_another_clock_stop_the_join() -> None:
    from trifola.library.environment import at_times
    from trifola_sdk import Context, Events

    inputs, _ = at_times.example(Context(Path(), 0))
    # the station's mistake: events on the logger's clock, a day and a half
    events = inputs["events"].data.to_pandas()
    events["t_start"] = events["t_start"] - 1_764_424_920
    inputs["events"] = Events.of(events, label="logger clock")
    with pytest.raises(GuardrailBlocked, match="same clock"):
        run_node("environment/at_times.py", inputs)


def test_sessions_join_into_a_campaign() -> None:
    from trifola.library.input import join_sessions
    from trifola_sdk import Context

    inputs, _ = join_sessions.example(Context(Path(), 0))
    out, _ = run_node("input/join_sessions.py", inputs)
    first = out["recordings"].recordings[0]
    assert [s.after for s in first.segments] == ["start", "session"]
    assert first.transient_s == 3600.0  # the first session's, as before
    assert first.excluded[0][2] == "settling at the start of week 2"
    assert first.reviewed and first.meta["sessions"] == ["week 1", "week 2"]
    # overlapping sessions are not a campaign
    later = inputs["recordings"][1]
    with pytest.raises(ValueError, match="overlap in time"):
        run_node("input/join_sessions.py", {"recordings": [later, later]})


def test_selection_bias_is_found_and_its_absence_bounded() -> None:
    from trifola.library.quality import selection_bias
    from trifola_sdk import Context, Table

    inputs, params = selection_bias.example(Context(Path(), 0))
    out, _ = run_node("quality/selection_bias.py", inputs, params)
    assert out["verdict"].outcome == "biased on humidity_pct"
    fair = selection_bias.blocks_with(0.0, 3, n=400)
    fair["steps_per_hour"] = 1.0
    out, _ = run_node(
        "quality/selection_bias.py",
        {"blocks": Table.of(fair, label="fair")},
        {"permutations": 0},
    )
    assert out["verdict"].outcome == "no bias found"
    assert "would have been seen" in out["section"].text
    assert selection_bias.power(Context(Path(), 0)).passed


# ------------------------------------------------------------ through engine --


def test_a_station_week_through_the_engine(tmp_path: Path) -> None:
    import json
    from datetime import UTC, datetime

    from support.station import reference_week
    from trifola.cli.commands import registry_for
    from trifola.core.project import Project
    from trifola.engine.patch import Link, Patch, PatchNode
    from trifola.engine.runner import Engine
    from trifola_sdk.values import decode

    week = reference_week(tmp_path / "data")
    project = Project.create(tmp_path / "project", "Station")
    project.import_session(week, when=datetime(2026, 11, 30, 12, tzinfo=UTC))
    nodes = (
        PatchNode(
            "load", "trifola.input.load_session", "1.0.0", {"session": "01_week"}
        ),
        PatchNode(
            "environment",
            "trifola.input.load_environment",
            "1.0.0",
            {"session": "01_week"},
        ),
        PatchNode("mean", "trifola.quality.average_channels", "1.0.0"),
        PatchNode("resample", "trifola.quality.resample", "1.0.0"),
        PatchNode("blocks", "trifola.quality.block_quality", "1.0.0"),
        PatchNode("weather", "trifola.environment.at_times", "1.0.0"),
        PatchNode(
            "stretches", "trifola.quality.good_stretches", "1.0.0", {"min_hours": 0.5}
        ),
        PatchNode("baseline", "trifola.quality.remove_baseline", "1.0.0"),
    )
    links = (
        Link("load", "recordings", "mean", "recordings"),
        Link("mean", "recording", "resample", "recording"),
        Link("resample", "recording", "blocks", "recording"),
        Link("blocks", "blocks", "weather", "table"),
        Link("environment", "environment", "weather", "environment"),
        Link("weather", "table", "stretches", "blocks"),
        Link("resample", "recording", "stretches", "recording"),
        Link("stretches", "recording", "baseline", "recording"),
    )
    engine = Engine(project.folder, registry_for(project.folder), workers=2)
    result = engine.run(engine.plan(Patch("station", nodes, links)))
    assert result.ok, {k: o.error for k, o in result.outcomes.items() if o.error}

    def output(key: str, pin: str) -> object:
        folder = result.outcomes[key].folder
        assert folder is not None
        stored = json.loads((folder / "outputs.json").read_text("utf-8"))
        return decode(stored[pin], folder)

    blocks = output("weather", "table").data.to_pandas()  # type: ignore[attr-defined]
    # two hours from midnight on half hours of the wall clock: the first block
    # holds only the last half second of 30 November
    assert len(blocks) == 5 and not blocks["complete"].iloc[0]
    assert blocks.loc[blocks["complete"], "temperature_c"].notna().all()
    resampled = output("resample", "recording")
    assert resampled.meta["rate_sps"] == 1.0  # type: ignore[attr-defined]
    assert result.outcomes["resample"].warnings  # declared 20/s, measured 5


def test_joining_the_environment_twice_replaces_it() -> None:
    from trifola.library.environment import at_times
    from trifola_sdk import Context

    inputs, _ = at_times.example(Context(Path(), 0))
    once, _ = run_node("environment/at_times.py", inputs)
    twice, _ = run_node("environment/at_times.py", {**inputs, "events": once["events"]})
    columns = list(twice["events"].data.column_names)
    assert columns.count("temperature_c") == 1 and columns.count("env_gap_s") == 1
