# SPDX-FileCopyrightText: 2026 Enrico Turletti
# SPDX-License-Identifier: GPL-3.0-or-later

"""The engine: patches, registry, plans, fingerprints, cache and workers."""

from __future__ import annotations

import json
import shutil
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from trifola.engine.patch import Link, Patch, PatchError, PatchNode
from trifola.engine.plan import PlanError, canonical_params, clear_code_cache
from trifola.engine.registry import Registry, RegistryError
from trifola.engine.runner import Engine, NodeEvent, State, default_workers

NODES = Path(__file__).parent / "support" / "nodes"


@pytest.fixture
def registry() -> Registry:
    return Registry([NODES])


def node(key: str, name: str, version: str = "1.0.0", **params: Any) -> PatchNode:
    return PatchNode(key, f"tests.basic.{name}", version, params)


def link(source: str, source_pin: str, target: str, target_pin: str) -> Link:
    return Link(source, source_pin, target, target_pin)


SUM = Patch(
    "sum",
    (
        node("a", "constant", value=2.0),
        node("b", "constant", value=5.0),
        node("add", "add"),
        node("triple", "triple"),
    ),
    (
        link("a", "value", "add", "a"),
        link("b", "value", "add", "b"),
        link("add", "total", "triple", "value"),
    ),
)


# ----------------------------------------------------------------- patch --


def test_a_patch_survives_the_disk(tmp_path: Path) -> None:
    path = tmp_path / "p.json"
    SUM.save(path)
    document = json.loads(path.read_text())
    assert (document["format"], document["revision"]) == ("trifola-patch", "1.2")
    assert Patch.load(path) == SUM


@pytest.mark.parametrize(
    ("document", "problem"),
    [
        ({"format": "other"}, "not a TRIFOLA patch"),
        ({"format": "trifola-patch", "revision": "2.0", "nodes": []}, "cannot be read"),
        ({"format": "trifola-patch", "revision": "x", "nodes": []}, "major.minor"),
        ({"format": "trifola-patch", "revision": "1.0"}, "malformed"),
        (
            {
                "format": "trifola-patch",
                "revision": "1.0",
                "nodes": [{"key": "a", "node": "x", "version": "1.0.0"}] * 2,
            },
            "used twice",
        ),
    ],
)
def test_unreadable_patches(document: dict[str, Any], problem: str) -> None:
    with pytest.raises(PatchError, match=problem):
        Patch.from_json(document)


def test_a_newer_minor_patch_is_read(tmp_path: Path) -> None:
    document = {**SUM.to_json(), "revision": "1.5", "future": {"x": 1}}
    assert Patch.from_json(document).nodes == SUM.nodes
    (tmp_path / "bad.json").write_text("{")
    with pytest.raises(PatchError, match="cannot read"):
        Patch.load(tmp_path / "bad.json")


def test_parameters_can_be_changed(tmp_path: Path) -> None:
    changed = SUM.with_params("a", value=9.0)
    assert changed.node("a").params == {"value": 9.0}  # type: ignore[union-attr]
    with pytest.raises(PatchError, match="no node"):
        SUM.with_params("zz", value=1)


# -------------------------------------------------------------- registry --


def test_the_registry_finds_nodes_and_resolves_versions(registry: Registry) -> None:
    assert "tests.basic.add" in registry and not registry.problems
    assert registry.resolve("tests.basic.add", "1.2.0").note == ""
    assert "newer 1.2.0" in registry.resolve("tests.basic.add", "1.0.0").note
    assert "older 1.2.0" in registry.resolve("tests.basic.add", "1.9.0").note
    with pytest.raises(RegistryError, match="different major"):
        registry.resolve("tests.basic.add", "2.0.0")
    with pytest.raises(RegistryError, match="no node"):
        registry.resolve("tests.basic.nothing", "1.0.0")
    with pytest.raises(RegistryError, match="not a node version"):
        registry.resolve("tests.basic.add", "one")


def test_private_files_and_bad_nodes(tmp_path: Path) -> None:
    shutil.copy(NODES / "constant.py", tmp_path / "constant.py")
    shutil.copy(NODES / "constant.py", tmp_path / "copy.py")
    (tmp_path / "_private.py").write_text("NODE = {}\n")
    (tmp_path / "broken.py").write_text("NODE = {'id': 'x'}\n")
    (tmp_path / "plain.py").write_text("x = 1\n")
    found = Registry([tmp_path, tmp_path / "absent"])
    assert list(found.nodes) == ["tests.basic.constant"]
    problems = " ".join(str(p) for p in found.problems)
    assert "broken.py" in problems and "also declared" in problems
    assert "_private.py" not in problems


# ------------------------------------------------------------------ plan --


def plan_problems(registry: Registry, patch: Patch, base: Path) -> str:
    with pytest.raises(PlanError) as raised:
        Engine(base, registry).plan(patch)
    return " | ".join(raised.value.problems)


def test_a_plan_orders_the_graph(registry: Registry, tmp_path: Path) -> None:
    plan = Engine(tmp_path, registry).plan(SUM)
    assert plan.order == ["a", "b", "add", "triple"]
    assert plan.downstream("a") == {"add", "triple"}
    assert plan.notes == ["add: saved with 1.0.0, running the newer 1.2.0"]


@pytest.mark.parametrize(
    ("patch", "problem"),
    [
        (Patch("p", (node("t", "triple"),)), "required input 'value' is not linked"),
        (
            Patch(
                "p",
                (node("a", "constant"), node("t", "collect")),
                (link("a", "value", "t", "table"),),
            ),
            "has no input 'table'",
        ),
        (
            Patch(
                "p",
                (node("a", "constant"), node("t", "triple")),
                (link("a", "nothing", "t", "value"),),
            ),
            "has no output 'nothing'",
        ),
        (
            Patch(
                "p",
                (node("a", "collect"), node("t", "triple")),
                (link("a", "table", "t", "value"),),
            ),
            "'table' gives a table, but 'value' takes a number",
        ),
        (
            Patch(
                "p",
                (node("a", "constant"), node("b", "constant"), node("t", "triple")),
                (link("a", "value", "t", "value"), link("b", "value", "t", "value")),
            ),
            "takes one link only",
        ),
        (
            Patch(
                "p",
                (node("a", "triple"), node("b", "triple")),
                (link("a", "value", "b", "value"), link("b", "value", "a", "value")),
            ),
            "cycle",
        ),
        (
            Patch("p", (node("a", "constant"),), (link("a", "value", "x", "value"),)),
            "unknown node",
        ),
        (Patch("p", (node("a", "constant", value="high"),)), "must be a number"),
        (Patch("p", (node("a", "nothing"),)), "no node"),
        (Patch("p", (node("r", "read_file", path="absent.txt"),)), "does not exist"),
    ],
)
def test_plan_problems(
    registry: Registry, tmp_path: Path, patch: Patch, problem: str
) -> None:
    assert problem in plan_problems(registry, patch, tmp_path)


def fingerprints(registry: Registry, patch: Patch, base: Path) -> dict[str, str]:
    plan = Engine(base, registry).plan(patch)
    return {k: n.fingerprint for k, n in plan.nodes.items()}


def test_fingerprints_follow_inputs_parameters_and_code(
    registry: Registry, tmp_path: Path
) -> None:
    before = fingerprints(registry, SUM, tmp_path)
    assert before == fingerprints(registry, SUM, tmp_path)  # stable
    changed = fingerprints(registry, SUM.with_params("b", value=6.0), tmp_path)
    assert changed["a"] == before["a"]
    assert all(changed[k] != before[k] for k in ("b", "add", "triple"))
    moved = Patch(
        SUM.name,
        tuple(
            PatchNode(n.key, n.node, n.version, n.params, (99.0, 99.0))
            for n in SUM.nodes
        ),
        SUM.links,
    )
    assert fingerprints(registry, moved, tmp_path) == before  # position is not meaning
    reviewed = Engine(tmp_path, registry).plan(SUM, {"s/1": 2})
    assert reviewed.nodes["a"].fingerprint != before["a"]


def test_helpers_of_a_node_package_enter_its_fingerprint(tmp_path: Path) -> None:
    copy = tmp_path / "nodes"
    shutil.copytree(NODES, copy)
    patch = Patch(
        "p",
        (node("a", "constant"), node("t", "triple")),
        (link("a", "value", "t", "value"),),
    )
    before = fingerprints(Registry([copy]), patch, tmp_path)
    (copy / "pkg" / "_helper.py").write_text("FACTOR = 4.0\n")
    clear_code_cache()
    after = fingerprints(Registry([copy]), patch, tmp_path)
    assert after["a"] == before["a"] and after["t"] != before["t"]


def test_sources_enter_the_fingerprint_by_content(
    registry: Registry, tmp_path: Path
) -> None:
    data = tmp_path / "data.txt"
    data.write_text("abc")
    patch = Patch("p", (node("r", "read_file", path="data.txt"),))
    first = fingerprints(registry, patch, tmp_path)["r"]
    data.write_text("abc")
    assert fingerprints(registry, patch, tmp_path)["r"] == first
    data.write_text("abcd")
    assert fingerprints(registry, patch, tmp_path)["r"] != first


values = st.dictionaries(
    st.text(min_size=1, max_size=5),
    st.one_of(
        st.integers(-1000, 1000),
        st.floats(allow_nan=False),
        st.text(max_size=5),
        st.booleans(),
    ),
    max_size=6,
)


# A pause of the whole process (the collector clearing what earlier tests left)
# can land while examples are drawn: that says nothing about the property.
@given(values)
@settings(max_examples=60, suppress_health_check=[HealthCheck.too_slow])
def test_parameter_order_never_changes_the_fingerprint(params: dict[str, Any]) -> None:
    reversed_params = dict(reversed(list(params.items())))
    assert canonical_params(params) == canonical_params(reversed_params)


def test_whole_floats_and_integers_are_the_same_parameter() -> None:
    assert canonical_params({"x": 1.0}) == canonical_params({"x": 1})
    assert canonical_params({"x": 0.1}) != canonical_params({"x": 0.1000001})


# ------------------------------------------------------------------- run --


def test_a_run_computes_then_reuses(registry: Registry, tmp_path: Path) -> None:
    engine = Engine(tmp_path, registry, workers=2)
    events: list[NodeEvent] = []
    first = engine.run(SUM, events.append)
    assert first.ok and first.output("triple", "value").value == 21.0
    assert {o.state for o in first.outcomes.values()} == {State.DONE}
    assert any(e.fraction == 0.5 and e.phase == "choosing" for e in events)
    assert any("adding" in line for line in first.outcomes["add"].log)
    assert first.log_path is not None and first.log_path.is_file()
    record = json.loads(first.log_path.read_text())
    assert record["ok"] and len(record["nodes"]) == 4
    second = engine.run(SUM)
    assert {o.state for o in second.outcomes.values()} == {State.CACHED}
    assert engine.states(engine.plan(SUM)) == {k: State.CACHED for k in SUM_KEYS}
    forced = engine.run(SUM, force=True)
    assert {o.state for o in forced.outcomes.values()} == {State.DONE}
    edited = engine.run(SUM.with_params("b", value=1.0))
    states = {k: o.state for k, o in edited.outcomes.items()}
    assert states == {
        "a": State.CACHED,
        "b": State.DONE,
        "add": State.DONE,
        "triple": State.DONE,
    }
    assert edited.output("triple", "value").value == 9.0
    assert not list((tmp_path / "cache" / "results").glob(".staging-*"))


SUM_KEYS = ("a", "b", "add", "triple")


def test_warnings_and_multiple_inputs(registry: Registry, tmp_path: Path) -> None:
    patch = Patch(
        "p",
        (
            node("a", "constant", value=1.0),
            node("b", "constant", value=2.0),
            node("add", "add", warn=True),
            node("all", "collect"),
        ),
        (
            link("a", "value", "add", "a"),
            link("a", "value", "all", "values"),
            link("b", "value", "all", "values"),
        ),
    )
    result = Engine(tmp_path, registry, workers=2).run(patch)
    assert result.outcomes["add"].state is State.WARNING
    assert result.outcomes["add"].warnings == [("tests.warned", "asked to warn")]
    assert result.output("all", "table").data.to_pydict() == {"value": [1.0, 2.0]}
    assert result.output("add", "total").value == 1.0  # optional input absent
    cached = Engine(tmp_path, registry).run(patch).outcomes["add"]
    assert cached.state is State.CACHED and cached.warnings == [
        ("tests.warned", "asked to warn")
    ]
    with pytest.raises(LookupError, match="produced no"):
        result.output("add", "nothing")


def test_a_failure_stops_only_what_depends_on_it(
    registry: Registry, tmp_path: Path
) -> None:
    patch = Patch(
        "p",
        (
            node("bad", "fail"),
            node("after", "triple"),
            node("good", "constant"),
            node("other", "triple"),
        ),
        (
            link("bad", "value", "after", "value"),
            link("good", "value", "other", "value"),
        ),
    )
    result = Engine(tmp_path, registry, workers=2).run(patch)
    states = {k: o.state for k, o in result.outcomes.items()}
    assert states == {
        "bad": State.FAILED,
        "after": State.BLOCKED,
        "good": State.DONE,
        "other": State.DONE,
    }
    assert result.outcomes["bad"].fault
    assert "always fails" in result.outcomes["bad"].why
    assert "RuntimeError" in result.outcomes["bad"].traceback
    assert "bad" in result.outcomes["after"].error
    assert not result.ok
    with pytest.raises(LookupError, match="no result"):
        result.output("after", "value")
    assert Engine(tmp_path, registry).run(patch).outcomes["bad"].state is State.FAILED


def test_a_crashing_worker_fails_one_node_and_the_run_goes_on(
    registry: Registry, tmp_path: Path
) -> None:
    patch = Patch(
        "p",
        (node("crash", "crash"), node("good", "constant"), node("after", "triple")),
        (link("good", "value", "after", "value"),),
    )
    result = Engine(tmp_path, registry, workers=1).run(patch)
    crash = result.outcomes["crash"]
    assert crash.state is State.FAILED and "exit code 3" in crash.error
    assert result.outcomes["after"].state is State.DONE


def test_a_run_can_be_cancelled(registry: Registry, tmp_path: Path) -> None:
    patch = Patch(
        "p",
        (
            node("slow", "slow", seconds=60.0),
            node("next", "triple"),
            node("other", "constant"),
        ),
        (link("slow", "value", "next", "value"),),
    )
    cancel = threading.Event()
    engine = Engine(tmp_path, registry, workers=1)

    def stop_when_running(event: NodeEvent) -> None:
        if event.key == "slow" and event.state is State.RUNNING:
            cancel.set()

    began = time.monotonic()
    result = engine.run(patch, stop_when_running, cancel=cancel)
    assert time.monotonic() - began < 30
    states = {k: o.state for k, o in result.outcomes.items()}
    assert states["slow"] is State.CANCELLED and states["next"] is State.CANCELLED
    assert result.cancelled and not result.ok
    assert not (tmp_path / "cache" / "results" / "outputs.json").exists()


def test_a_node_that_ignores_cancellation_is_stopped(
    registry: Registry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("trifola.engine.runner.CANCEL_GRACE_S", 0.5)
    patch = Patch("p", (node("slow", "slow", seconds=60.0, ignore_cancel=True),))
    cancel = threading.Event()
    cancel.set()
    began = time.monotonic()
    # Cancelled before dispatch: nothing runs at all.
    result = Engine(tmp_path, registry, workers=1).run(patch, cancel=cancel)
    assert result.outcomes["slow"].state is State.CANCELLED
    assert time.monotonic() - began < 10

    late = threading.Event()

    def stop(event: NodeEvent) -> None:
        if event.state is State.RUNNING:
            late.set()

    result = Engine(tmp_path, registry, workers=1).run(patch, stop, cancel=late)
    assert result.outcomes["slow"].state is State.CANCELLED
    assert "did not end in time" in result.outcomes["slow"].error


def test_an_environment_that_cannot_start_fails_its_nodes(
    registry: Registry, tmp_path: Path
) -> None:
    patch = Patch(
        "p",
        (
            PatchNode(
                "a",
                "tests.basic.constant",
                "1.0.0",
                {},
                environment=str(tmp_path / "no-python"),
            ),
            node("b", "constant"),
        ),
    )
    result = Engine(tmp_path, registry, workers=1).run(patch)
    assert result.outcomes["a"].state is State.FAILED
    assert "cannot start" in result.outcomes["a"].why
    assert result.outcomes["b"].state is State.DONE


def test_an_environment_without_the_kit(registry: Registry, tmp_path: Path) -> None:
    fake = tmp_path / "python"
    fake.write_text(
        f"#!/bin/sh\nexec {sys.executable} -S -c 'import sys; sys.exit(2)'\n"
    )
    fake.chmod(0o755)
    result = Engine(tmp_path, registry, workers=1, project_environment=str(fake)).run(
        Patch("p", (node("a", "constant"),))
    )
    assert result.outcomes["a"].state is State.FAILED
    assert "trifola-sdk installed" in result.outcomes["a"].why


def test_default_workers_is_at_least_one() -> None:
    assert default_workers() >= 1


# --------------------------------------------------------- R4.1: problems --


def test_a_problem_is_explained_and_a_fault_is_called_one(
    registry: Registry, tmp_path: Path
) -> None:
    patch = Patch(
        "problems",
        (
            node("problem", "problem", how="problem"),
            node("own", "problem", how="own"),
            node("library", "problem", how="library"),
            node("fine", "problem", how="headline"),
            node("after", "triple"),
        ),
        (link("library", "value", "after", "value"),),
    )
    result = Engine(tmp_path, registry, workers=2).run(patch)
    problem = result.outcomes["problem"]
    assert problem.state is State.FAILED and not problem.fault
    assert problem.error == "The series has 46 windows."
    assert problem.why == "A lag of 24 h needs pairs that far apart."
    assert problem.fix == "Lower Longest lag fitted below 11 h."
    # a ValueError raised by the node's own code is still a problem
    own = result.outcomes["own"]
    assert not own.fault and own.error == "the node's own words"
    # one raised inside a library is a fault of the node, said as such
    library = result.outcomes["library"]
    assert library.fault
    assert "not because of your data" in library.error
    assert "broadcast" in library.why
    assert "Traceback" in library.traceback
    blocked = result.outcomes["after"]
    assert blocked.state is State.BLOCKED
    assert blocked.error == "Not run, because library did not finish."
    assert blocked.fix.startswith("Select it")
    # a headline, said by the node, kept in the cache
    assert result.outcomes["fine"].headline == "42 things found"
    again = Engine(tmp_path, registry).run(patch)
    assert again.outcomes["fine"].state is State.CACHED
    assert again.outcomes["fine"].headline == "42 things found"


def test_a_verdict_is_a_headline_and_a_last_line_stands_in() -> None:
    from trifola_sdk import Verdict
    from trifola_sdk.worker import headline_of

    verdict = Verdict(test="t", outcome="no motif beyond chance")
    assert headline_of({"verdict": verdict, "other": 1}) == "no motif beyond chance"
    assert headline_of({"other": 1}) == ""
