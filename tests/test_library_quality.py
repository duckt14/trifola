# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""Quality and noise nodes on known data, and through the engine."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pytest

from support.run_node import run_node
from trifola.cli.commands import LIBRARY, registry_for
from trifola.core.project import Project
from trifola.engine.patch import Link, Patch, PatchNode
from trifola.engine.runner import Engine, State
from trifola_sdk import AllanCurve, Context, RecordingSet, Spectrum
from trifola_sdk.check import check_node
from trifola_sdk.series import Segment, recording_from_arrays
from trifola_sdk.values import decode

FIXTURE = (
    Path(__file__).parent / "fixtures" / "sessions" / "sessione_2026-11-23_11-45-56"
)


def test_subset_splits_segments_and_says_why() -> None:
    t = np.arange(20) * 1.0
    recording = recording_from_arrays(
        t, np.zeros(20), [Segment(0, 9, 10), Segment(10, 19, 10, "gap")]
    )
    keep = np.ones(20, dtype=bool)
    keep[3:5] = False  # a window inside the first segment
    keep[10:12] = False  # the start of the second
    cut = recording.subset(keep, "excluded")
    assert [(s.rows, s.after) for s in cut.segments] == [
        (3, "start"),
        (5, "excluded"),
        (8, "excluded"),
    ]
    assert cut.column("segment").tolist() == [0] * 3 + [1] * 5 + [2] * 8
    whole = recording.subset(np.ones(20, dtype=bool))
    assert [(s.rows, s.after) for s in whole.segments] == [(10, "start"), (10, "gap")]


def test_discard_from_the_sheet_and_exclude_windows() -> None:
    t = np.arange(36000) * 0.2
    recording = recording_from_arrays(
        t, np.zeros(len(t)), transient_s=600.0, excluded=[[2000.0, 2100.0, "watered"]]
    )
    out, _ = run_node("quality/discard_transient.py", {"recording": recording})
    kept = out["recording"]
    assert kept.column("t")[0] == 600.0 and kept.transient_s == 0.0
    assert kept.meta["discarded_s"] == 600.0
    out, _ = run_node("quality/exclude_windows.py", {"recording": kept})
    windows = out["recording"]
    assert not ((windows.column("t") >= 2000) & (windows.column("t") <= 2100)).any()
    assert [s.after for s in windows.segments] == ["transient", "excluded"]
    with pytest.raises(ValueError, match="leaves"):
        run_node(
            "quality/discard_transient.py",
            {"recording": recording},
            {"from_sheet": False, "hours": 10.0},
        )
    out, _ = run_node("quality/segments.py", {"recording": windows})
    assert out["segments"].data.num_rows == 2


def test_discard_and_exclude_on_a_set_follow_each_sheet() -> None:
    t = np.arange(36000) * 0.2
    first = recording_from_arrays(t, np.zeros(len(t)), label="a", transient_s=600.0)
    second = recording_from_arrays(
        t,
        np.zeros(len(t)),
        label="b",
        transient_s=1200.0,
        excluded=[[3000.0, 3100.0, "watered"]],
    )
    both = RecordingSet((first, second))
    # by default the set keeps sharing its sample times: the latest start,
    # every window from every recording
    out, ctx = run_node("quality/discard_transient.py", {"recordings": both})
    a, b = out["recordings"].recordings
    assert "recording" not in out
    assert (a.column("t")[0], b.column("t")[0]) == (1200.0, 1200.0)
    assert ctx.headline_text.startswith("2 recordings start together")
    out, ctx = run_node("quality/exclude_windows.py", {"recordings": out["recordings"]})
    a, b = out["recordings"].recordings
    assert np.array_equal(a.column("t"), b.column("t"))
    assert [s.after for s in a.segments][-1] == "excluded"
    assert ctx.headline_text.startswith("1 window excluded from all 2 recordings")
    # each on its own sheet
    out, ctx = run_node(
        "quality/discard_transient.py", {"recordings": both}, {"same_start": False}
    )
    a, b = out["recordings"].recordings
    assert (a.column("t")[0], b.column("t")[0]) == (600.0, 1200.0)
    assert "from 2 recordings" in ctx.headline_text
    out, ctx = run_node(
        "quality/exclude_windows.py", {"recordings": both}, {"together": False}
    )
    a, b = out["recordings"].recordings
    assert len(a.segments) == 1 and [s.after for s in b.segments][-1] == "excluded"
    assert ctx.headline_text.startswith("1 window excluded from 1 of 2 recordings")
    for node in ("quality/discard_transient.py", "quality/exclude_windows.py"):
        with pytest.raises(ValueError, match="one recording or one set"):
            run_node(node, {"recording": first, "recordings": both})
        with pytest.raises(ValueError, match="Nothing is linked"):
            run_node(node, {})


def test_power_checks_do_not_pass_by_accident(tmp_path: Path) -> None:
    from trifola_sdk.loader import load_node

    stationarity = load_node(LIBRARY / "noise" / "hourly_stationarity.py")
    rng = np.random.default_rng(10)
    t = np.arange(int(4 * 3600 * 4.99)) / 4.99
    calm = stationarity.assess(t, rng.normal(0, 1, len(t)))
    assert calm["stationary"] is True  # stationary noise is not flagged
    integrity = load_node(LIBRARY / "quality" / "integrity.py")
    scattered = integrity.analyse(*integrity.synthetic("scattered"))
    at_edges = integrity.analyse(*integrity.synthetic("at edges"))
    assert scattered["nearness"]["p"] >= 0.05 > at_edges["nearness"]["p"]
    ctx = Context(tmp_path, 0)
    assert integrity.power(ctx).found == 2


def test_every_new_node_passes_its_check() -> None:
    for folder in ("quality", "noise"):
        for path in sorted((LIBRARY / folder).glob("*.py")):
            if path.name.startswith("_"):  # the package's own helpers
                continue
            report = check_node(path)
            assert report.errors == [], (path.name, report.errors)
            assert report.example in ("ran", "not declared"), path.name


def test_the_nodes_through_the_engine(tmp_path: Path) -> None:
    session = tmp_path / "sessions" / FIXTURE.name
    shutil.copytree(FIXTURE, session)
    project = Project.create(tmp_path / "project", "Noise")
    project.import_session(session, when=datetime(2026, 11, 23, 12, tzinfo=UTC))
    nodes = (
        PatchNode(
            "load", "trifola.input.load_session", "1.0.0", {"session": FIXTURE.name}
        ),
        PatchNode("pick", "trifola.input.select_recordings", "1.0.0"),
        PatchNode("windows", "trifola.quality.exclude_windows", "1.0.0"),
        PatchNode(
            "integrity", "trifola.quality.integrity", "1.0.0", {"check_power": False}
        ),
        PatchNode(
            "allan", "trifola.noise.allan_deviation", "1.0.0", {"minimum_samples": 1000}
        ),
        PatchNode("spectrum", "trifola.noise.spectral_density", "1.0.0"),
    )
    links = (
        Link("load", "recordings", "pick", "recordings"),
        Link("pick", "first", "windows", "recording"),
        Link("windows", "recording", "integrity", "recording"),
        Link("windows", "recording", "allan", "recording"),
        Link("windows", "recording", "spectrum", "recording"),
        Link("allan", "curve", "spectrum", "curve"),
    )
    engine = Engine(project.folder, registry_for(project.folder), workers=2)
    result = engine.run(engine.plan(Patch("noise", nodes, links)))
    assert result.ok, {k: o.error for k, o in result.outcomes.items() if o.error}
    assert result.outcomes["integrity"].state in (State.DONE, State.WARNING)
    folder = result.outcomes["spectrum"].folder
    assert folder is not None
    stored = json.loads((folder / "outputs.json").read_text("utf-8"))
    spectrum = decode(stored["spectrum"], folder)
    assert isinstance(spectrum, Spectrum) and spectrum.data.num_rows > 10
    folder = result.outcomes["allan"].folder
    assert folder is not None
    curve = decode(
        json.loads((folder / "outputs.json").read_text("utf-8"))["curve"], folder
    )
    assert isinstance(curve, AllanCurve) and np.isfinite(curve.meta["slope"])
